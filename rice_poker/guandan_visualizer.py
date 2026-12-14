"""PyQt replay visualizer for Guandan games.

The GUI can load either a single hand JSON or a match summary JSON containing
``handFiles``.  Replay state is calculated without Qt so it can be tested
independently from the desktop window.
"""

from __future__ import annotations

import argparse
import copy
import datetime as dt
import io
import json
import queue
import re
import sys
import threading
import time
import webbrowser
from collections import Counter, deque
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from .guandan_agent import leaks_private_emotion
from .guandan_llm_match import (
    DEFAULT_FLASH_MODEL,
    DEFAULT_OUTPUT_DIR,
    build_agents,
    hand_filename,
    iter_four_agent_hand_events,
    level_text,
    write_json,
)
from .guandan_referee import RANKS, TYPE_NAMES, deck_counter, extract_game as read_hand, normalize_card, validate_game
from .guandan_replay_agent import analyze_replay, write_html_report
from .guandan_table import DEFAULT_PLAYERS, player_ids as simulator_player_ids, sorted_cards


SUIT_SYMBOLS = {"H": "♥", "S": "♠", "C": "♣", "D": "♦"}
PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CARD_ASSET_DIR = PROJECT_ROOT / "assets" / "poker_cards"
DEFAULT_ROLE_ASSET_DIR = PROJECT_ROOT / "assets" / "roles"
DEFAULT_VISUALIZER_REPLAY_DIR = PROJECT_ROOT / "out" / "visualizer_reviews"
CARD_SIZE = (82, 116)
ROLE_SIZE = 86


@dataclass(frozen=True)
class HandReplay:
    label: str
    source_path: Path | None
    game: dict[str, Any]


@dataclass(frozen=True)
class ReplaySnapshot:
    step: int
    hands: dict[str, list[str]]
    played_cards: Counter[str]
    current_round: dict[str, Any] | None
    next_round: dict[str, Any] | None
    visible_trick_index: int
    visible_trick_rounds: list[dict[str, Any]]


def extract_game(data: dict[str, Any]) -> dict[str, Any]:
    game = read_hand(data)
    # Only the referee can infer a legacy ruleset. Never trust imported trick numbers.
    if sum(map(len, game["initialHands"].values())) != 108:
        return game  # A partial table can be displayed but cannot pass formal review.
    checked = validate_game(game)
    if not checked["ok"]:
        raise ValueError(f"invalid replay: {checked['errors'][:3]}")
    rounds = [
        {**raw, "action": row["action"], "player": row["player"], "trickIndex": row["trickIndex"]}
        for raw, row in zip(game.get("rounds", []), checked["rounds"], strict=True)
    ]
    return {**game, "rounds": rounds}


def hand_label(path: Path | None, data: dict[str, Any], index: int = 0) -> str:
    if path:
        return path.stem
    game = data.get("game") if isinstance(data.get("game"), dict) else data
    game_id = game.get("gameId") if isinstance(game, dict) else None
    return str(game_id or f"hand_{index + 1:03d}")


def resolve_hand_path(summary_path: Path, raw_path: str) -> Path:
    value = Path(raw_path)
    candidates = [
        value,
        summary_path.parent / value,
        Path.cwd() / value,
        summary_path.parent / value.name,
    ]
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return value


def load_replays(path: str | Path) -> list[HandReplay]:
    source = Path(path)
    if source.is_dir():
        summary_path = source / "match_summary.json"
        if summary_path.exists():
            return load_replays(summary_path)
        hand_paths = sorted(source.glob("hand_*.json"))
        if not hand_paths:
            raise ValueError(f"directory has no match_summary.json or hand_*.json files: {source}")
        replays: list[HandReplay] = []
        for index, hand_path in enumerate(hand_paths):
            hand_data = json.loads(hand_path.read_text(encoding="utf-8"))
            replays.append(HandReplay(hand_label(hand_path, hand_data, index), hand_path, extract_game(hand_data)))
        return replays
    data = json.loads(source.read_text(encoding="utf-8"))
    if isinstance(data, dict) and isinstance(data.get("hands"), list):
        if not data["hands"]:
            raise ValueError("empty match")
        return [
            HandReplay(hand_label(None, hand, index), source, extract_game(hand))
            for index, hand in enumerate(data["hands"])
        ]
    if isinstance(data, dict) and isinstance(data.get("handFiles"), list):
        replays: list[HandReplay] = []
        for index, item in enumerate(data["handFiles"]):
            hand_path = resolve_hand_path(source, str(item))
            hand_data = json.loads(hand_path.read_text(encoding="utf-8"))
            replays.append(HandReplay(hand_label(hand_path, hand_data, index), hand_path, extract_game(hand_data)))
        if not replays:
            raise ValueError("match summary has no handFiles")
        return replays
    return [HandReplay(hand_label(source, data), source, extract_game(data))]


def player_ids(game: dict[str, Any]) -> list[str]:
    players = game.get("players") or []
    ids = [str(player.get("uid")) for player in players if player.get("uid") is not None]
    if ids:
        return ids
    return list((game.get("initialHands") or {}).keys())


def available_review_players(game: dict[str, Any]) -> list[str]:
    return player_ids(game)


def safe_output_token(value: Any) -> str:
    token = re.sub(r"[^A-Za-z0-9_-]+", "-", str(value)).strip("-")
    return token or "unknown"


def replay_game_finished(game: dict[str, Any]) -> bool:
    validation = validate_game(game)
    return validation["ok"] and validation["result"].get("status") == "finished"


def replay_report_output_path(
    replay: HandReplay,
    focus_player: str,
    *,
    mode: str = "current",
    output_dir: str | Path = DEFAULT_VISUALIZER_REPLAY_DIR,
) -> Path:
    game = replay.game
    source = replay.label if replay.source_path else (game.get("gameId") or replay.label)
    timestamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = (
        f"{safe_output_token(source)}_{safe_output_token(mode)}_"
        f"focus-{safe_output_token(focus_player)}_{timestamp}.html"
    )
    return Path(output_dir) / filename


def player_positions(game: dict[str, Any]) -> dict[str, str]:
    seat_to_position = {
        "N": "top",
        "NORTH": "top",
        "TOP": "top",
        "S": "bottom",
        "SOUTH": "bottom",
        "BOTTOM": "bottom",
        "W": "left",
        "WEST": "left",
        "LEFT": "left",
        "E": "right",
        "EAST": "right",
        "RIGHT": "right",
    }
    positions: dict[str, str] = {}
    used: set[str] = set()
    for player in game.get("players") or []:
        uid_value = player.get("uid")
        if uid_value is None:
            continue
        uid = str(uid_value)
        seat = str(player.get("seat", "")).strip().upper()
        position = seat_to_position.get(seat)
        if position and position not in used:
            positions[uid] = position
            used.add(position)

    fallback_positions = ["bottom", "left", "top", "right"]
    fallback_iter = (position for position in fallback_positions if position not in used)
    for uid in player_ids(game):
        if uid in positions:
            continue
        try:
            positions[uid] = next(fallback_iter)
        except StopIteration:
            break
    return positions


def player_display(player: dict[str, Any]) -> str:
    uid = str(player.get("uid", ""))
    seat = player.get("seat")
    team = player.get("teamId") or player.get("side")
    parts = [uid]
    if seat:
        parts.append(f"seat {seat}")
    if team:
        parts.append(f"team {team}")
    return " / ".join(parts)


def uid_number(uid: str) -> int | None:
    match = re.search(r"(\d+)$", str(uid))
    return int(match.group(1)) if match else None


def player_number_map(game: dict[str, Any]) -> dict[str, int]:
    numbers: dict[str, int] = {}
    used: set[int] = set()
    for uid in player_ids(game):
        number = uid_number(uid)
        if number is not None and number not in used:
            numbers[uid] = number
            used.add(number)
    next_number = 1
    for uid in player_ids(game):
        if uid in numbers:
            continue
        while next_number in used:
            next_number += 1
        numbers[uid] = next_number
        used.add(next_number)
    return numbers


def seat_display(seat: str) -> str:
    return {
        "N": "北",
        "NORTH": "北",
        "TOP": "北",
        "S": "南",
        "SOUTH": "南",
        "BOTTOM": "南",
        "W": "西",
        "WEST": "西",
        "LEFT": "西",
        "E": "东",
        "EAST": "东",
        "RIGHT": "东",
    }.get(str(seat).strip().upper(), str(seat).strip())


def player_meta(game: dict[str, Any], uid: str) -> dict[str, str]:
    for player in game.get("players") or []:
        if str(player.get("uid", "")) == uid:
            return {
                "team": str(player.get("teamId") or player.get("side") or ""),
                "seat": str(player.get("seat") or ""),
            }
    return {"team": "", "seat": ""}


def compact_player_label(game: dict[str, Any], uid: str) -> str:
    numbers = player_number_map(game)
    meta = player_meta(game, uid)
    parts = [f"{numbers.get(uid, 0) or uid}号"]
    if meta["team"]:
        parts.append(f"{meta['team']}队")
    if meta["seat"]:
        parts.append(f"{seat_display(meta['seat'])}位")
    return " ".join(parts)


def role_status_label(game: dict[str, Any], uid: str, remain_count: int | None = None) -> str:
    label = compact_player_label(game, uid)
    if remain_count is not None:
        label = f"{label} 剩{remain_count}"
    return label


def player_labels(game: dict[str, Any]) -> dict[str, str]:
    labels = {}
    for player in game.get("players") or []:
        uid = str(player.get("uid", ""))
        if uid:
            labels[uid] = compact_player_label(game, uid)
    for uid in player_ids(game):
        labels.setdefault(uid, uid)
    return labels


def declared_type_label(round_item: dict[str, Any]) -> str:
    play = ((round_item.get("agentOutput") or {}).get("Play") or {})
    type_name = play.get("typeName")
    if type_name:
        return str(type_name)
    declared = round_item.get("declaredType") or round_item.get("type")
    if not declared:
        return "-"
    return TYPE_NAMES.get(str(declared), str(declared))


def active_players(hands: dict[str, list[str]], finish_order: list[str]) -> list[str]:
    finished = set(finish_order)
    return [uid for uid, cards in hands.items() if uid not in finished and cards]


def remove_cards_once(hand: list[str], cards: list[str]) -> None:
    for raw_card in cards:
        card = normalize_card(raw_card)
        try:
            hand.remove(card)
        except ValueError:
            continue


def snapshot_for_step(game: dict[str, Any], step: int, previous: ReplaySnapshot | None = None) -> ReplaySnapshot:
    rounds = game.get("rounds") or []
    if rounds and "trickIndex" not in rounds[0] and sum(map(len, game["initialHands"].values())) == 108:
        rounds = extract_game(game)["rounds"]
    bounded_step = max(0, min(int(step), len(rounds)))
    resume = (previous is not None and previous.step <= bounded_step and rounds
              and "trickIndex" in rounds[0])
    start = previous.step if resume else 0
    if resume:
        hands = {uid: cards.copy() for uid, cards in previous.hands.items()}
        played = previous.played_cards.copy()
    else:
        hands = {str(uid): sorted_cards(cards) for uid, cards in game["initialHands"].items()}
        played = Counter()
    ids = player_ids(game)
    finish_order: list[str] = []
    trick_index = 0
    visible_trick_index = previous.visible_trick_index if resume else 0
    visible_trick_rounds = previous.visible_trick_rounds.copy() if resume else []
    current_trick: dict[str, Any] | None = None

    def current_active() -> list[str]:
        return [
            uid
            for uid in ids
            if uid not in finish_order and hands.get(uid) and len(hands.get(uid, [])) > 0
        ]

    for round_item in rounds[start:bounded_step]:
        action = str(round_item.get("action", "play")).lower()
        cards = [normalize_card(card) for card in round_item.get("cards") or []]
        if action == "play":
            uid = str(round_item.get("player"))
            remove_cards_once(hands.setdefault(uid, []), cards)
            played.update(cards)
        if "trickIndex" in round_item:
            if visible_trick_index != round_item["trickIndex"]:
                visible_trick_index = round_item["trickIndex"]
                visible_trick_rounds = []
            visible_trick_rounds.append(round_item)
            continue
        # Partial tables do not have enough cards for a referee trace.
        if action == "play":
            if not hands.get(uid) and uid not in finish_order:
                finish_order.append(uid)
            if current_trick is None:
                trick_index += 1
                current_trick = {"lastPlayer": uid, "passes": [], "rounds": []}
            current_trick["lastPlayer"] = uid
            current_trick["passes"] = []
            current_trick["rounds"].append(round_item)
            visible_trick_index = trick_index
            visible_trick_rounds = list(current_trick["rounds"])
        elif action == "pass" and current_trick is not None:
            uid = str(round_item.get("player"))
            current_trick["passes"].append(uid)
            current_trick["rounds"].append(round_item)
            visible_trick_index = trick_index
            visible_trick_rounds = list(current_trick["rounds"])
            last_player = str(current_trick["lastPlayer"])
            active = current_active()
            required_passes = len([active_uid for active_uid in active if active_uid != last_player])
            if last_player not in active:
                required_passes = len(active)
            if len(current_trick["passes"]) >= required_passes:
                current_trick = None
    return ReplaySnapshot(
        step=bounded_step,
        hands=hands,
        played_cards=played,
        current_round=rounds[bounded_step - 1] if bounded_step else None,
        next_round=rounds[bounded_step] if bounded_step < len(rounds) else None,
        visible_trick_index=visible_trick_index,
        visible_trick_rounds=visible_trick_rounds,
    )


def rank_recorder_counts(played_cards: Counter[str], level_rank: str) -> list[dict[str, Any]]:
    remaining = deck_counter()
    remaining.subtract(played_cards)
    rank_counts: Counter[str] = Counter()
    for card, count in remaining.items():
        if count <= 0:
            continue
        code = normalize_card(card)
        key = code if code in {"SJ", "BJ"} else code[:-1]
        rank_counts[key] += count

    rows: list[dict[str, Any]] = []
    for rank in RANKS:
        rows.append(
            {
                "label": f"级{rank}" if rank == level_rank else rank,
                "rank": rank,
                "count": max(0, rank_counts[rank]),
                "isLevel": rank == level_rank,
            }
        )
        if rank == level_rank:
            heart_level_card = normalize_card(f"{rank}H")
            rows.append(
                {
                    "label": f"红桃{rank}",
                    "rank": heart_level_card,
                    "count": max(0, remaining[heart_level_card]),
                    "isLevel": True,
                    "isHeartLevel": True,
                }
            )
    rows.append({"label": "小王", "rank": "SJ", "count": max(0, rank_counts["SJ"]), "isLevel": False})
    rows.append({"label": "大王", "rank": "BJ", "count": max(0, rank_counts["BJ"]), "isLevel": False})
    return rows


def format_card(card: str) -> str:
    code = normalize_card(card)
    if code == "SJ":
        return "小王"
    if code == "BJ":
        return "大王"
    return f"{code[:-1]}{SUIT_SYMBOLS.get(code[-1], code[-1])}"


def is_red_card(card: str) -> bool:
    code = normalize_card(card)
    return code not in {"SJ", "BJ"} and code[-1] in {"H", "D"}


def card_image_path(card: str, asset_dir: str | Path = DEFAULT_CARD_ASSET_DIR) -> Path:
    return Path(asset_dir) / f"{normalize_card(card)}.jpg"


def role_asset_paths(asset_dir: str | Path = DEFAULT_ROLE_ASSET_DIR) -> list[Path]:
    return sorted(Path(asset_dir).glob("player*.png"))


@lru_cache(maxsize=16)
def transparent_role_png_bytes(path: str | Path, max_side: int = ROLE_SIZE * 3) -> bytes | None:
    try:
        from PIL import Image
    except ImportError:
        return None

    image = Image.open(path).convert("RGBA")
    if max(image.size) > max_side:
        resampling = getattr(getattr(Image, "Resampling", Image), "LANCZOS")
        image.thumbnail((max_side, max_side), resampling)
    alpha = image.getchannel("A")
    if alpha.getextrema()[0] < 255:
        output = io.BytesIO()
        image.save(output, format="PNG")
        return output.getvalue()

    width, height = image.size
    pixels = image.load()
    border_samples = []
    step = max(1, min(width, height) // 80)
    for x in range(0, width, step):
        border_samples.append(pixels[x, 0][:3])
        border_samples.append(pixels[x, height - 1][:3])
    for y in range(0, height, step):
        border_samples.append(pixels[0, y][:3])
        border_samples.append(pixels[width - 1, y][:3])
    bg_colors = [color for color, _ in Counter(border_samples).most_common(8)]

    def is_bg(color: tuple[int, int, int]) -> bool:
        return any(sum(abs(color[index] - bg[index]) for index in range(3)) <= 42 for bg in bg_colors)

    queue: deque[tuple[int, int]] = deque()
    seen: set[tuple[int, int]] = set()
    for x in range(width):
        queue.append((x, 0))
        queue.append((x, height - 1))
    for y in range(height):
        queue.append((0, y))
        queue.append((width - 1, y))

    while queue:
        x, y = queue.popleft()
        if (x, y) in seen or x < 0 or y < 0 or x >= width or y >= height:
            continue
        seen.add((x, y))
        red, green, blue, _ = pixels[x, y]
        if not is_bg((red, green, blue)):
            continue
        pixels[x, y] = (red, green, blue, 0)
        queue.extend(((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)))

    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def role_pixmap(qt: dict[str, Any], path: str | Path, size: int):
    pixmap = qt["QPixmap"]()
    transparent_bytes = transparent_role_png_bytes(path)
    if transparent_bytes:
        pixmap.loadFromData(transparent_bytes, "PNG")
    if pixmap.isNull():
        pixmap = qt["QPixmap"](str(path))
    if pixmap.isNull():
        return pixmap
    return pixmap.scaled(size, size, qt["Qt"].KeepAspectRatio, qt["Qt"].SmoothTransformation)


def corner_for_position(position: str) -> str:
    return {
        "top": "top_left",
        "right": "top_right",
        "bottom": "bottom_right",
        "left": "bottom_left",
    }.get(position, "bottom_right")


def emotional_expression(round_item: dict[str, Any] | None) -> str:
    if not round_item:
        return ""
    agent_output = round_item.get("agentOutput")
    if not isinstance(agent_output, dict):
        return ""
    value = agent_output.get("EmotionalExpression")
    text = str(value).strip() if value else ""
    if not text:
        return ""
    agent_input = round_item.get("agentInput")
    private_cards = agent_input.get("hand") if isinstance(agent_input, dict) else None
    return "" if leaks_private_emotion(text, private_cards) else text


class CardImageCache:
    def __init__(self, qt: dict[str, Any], asset_dir: str | Path = DEFAULT_CARD_ASSET_DIR):
        self.qt = qt
        self.asset_dir = Path(asset_dir)
        self._cache: dict[tuple[str, tuple[int, int], int], Any] = {}

    def pixmap(self, card: str, size: tuple[int, int], rotation_degrees: int = 0):
        code = normalize_card(card)
        rotation = rotation_degrees % 360
        key = (code, size, rotation)
        if key in self._cache:
            return self._cache[key]
        path = card_image_path(code, self.asset_dir)
        pixmap = self.qt["QPixmap"](str(path))
        if pixmap.isNull():
            return None
        scaled = pixmap.scaled(size[0], size[1], self.qt["Qt"].KeepAspectRatio, self.qt["Qt"].SmoothTransformation)
        if rotation:
            transform = self.qt["QTransform"]().rotate(rotation)
            scaled = scaled.transformed(transform, self.qt["Qt"].SmoothTransformation)
        if len(self._cache) >= 320:
            # Dynamic window sizes should not keep every intermediate resolution.
            self._cache.pop(next(iter(self._cache)))
        self._cache[key] = scaled
        return scaled


def import_qt():
    try:
        from PyQt5.QtCore import Qt, QTimer
        from PyQt5.QtGui import QPixmap, QTransform
        from PyQt5.QtWidgets import (
            QApplication, QFileDialog, QLabel, QMainWindow, QMessageBox, QSizePolicy, QVBoxLayout, QWidget,
        )
    except ImportError:
        from PySide6.QtCore import Qt, QTimer
        from PySide6.QtGui import QPixmap, QTransform
        from PySide6.QtWidgets import (
            QApplication, QFileDialog, QLabel, QMainWindow, QMessageBox, QSizePolicy, QVBoxLayout, QWidget,
        )
    return locals()


def card_style(card: str, level_rank: str, *, image: bool = False) -> str:
    if image:
        return "QLabel { background: transparent; border: 0px; padding: 0px; margin: 0px; }"
    code = normalize_card(card)
    color = "#b91c1c" if is_red_card(code) else "#111827"
    if code in {"SJ", "BJ"}:
        color = "#1d4ed8" if code == "SJ" else "#7c3aed"
    border = "#f59e0b" if code not in {"SJ", "BJ"} and code[:-1] == level_rank else "#9ca3af"
    background = "#ffffff" if not image else "#f8fafc"
    return (
        "QLabel {"
        f"background: {background};"
        f"color: {color};"
        f"border: 2px solid {border};"
        "border-radius: 6px;"
        "padding: 2px;"
        "font-weight: 700;"
        "}"
    )


def make_card_label(
    qt: dict[str, Any],
    card: str,
    level_rank: str,
    cache: CardImageCache | None = None,
    size: tuple[int, int] = CARD_SIZE,
    rotation_degrees: int = 0,
):
    label = qt["QLabel"]()
    label.setAlignment(qt["Qt"].AlignCenter)
    display_size = (size[1], size[0]) if rotation_degrees % 180 else size
    label.setFixedSize(display_size[0], display_size[1])
    pixmap = cache.pixmap(card, size, rotation_degrees) if cache else None
    if pixmap is not None:
        label.setPixmap(pixmap)
        label.setStyleSheet(card_style(card, level_rank, image=True))
        label.setToolTip(format_card(card))
    else:
        label.setText(format_card(card))
        label.setStyleSheet(card_style(card, level_rank))
    return label


def build_main_window_class(qt: dict[str, Any]):
    from .guandan_ui import (
        CONTROL, DIM, GOLD, HEART, IVORY, LINE, MUTED, PANEL, STYLE, Combo, QColor,
        QPainter, QRectF, QSlider, TableArt, bar, box, brand, button, label, size_window, sprig, text,
    )
    Qt = qt["Qt"]

    class ReplayTable(qt["QWidget"]):
        """Fit all four hands to a single canvas without shrinking the controls."""
        def __init__(self, cache):
            super().__init__()
            self.setMinimumSize(916, 448)
            self.art = TableArt(cache)
            self.snapshot = None
            self.setAccessibleName("四家手牌与记牌器")

        def display(self, game, snapshot):
            self.snapshot = snapshot
            self.game = game
            if snapshot:
                self.positions = player_positions(game)
                self.labels = player_labels(game)
                self.rows = rank_recorder_counts(snapshot.played_cards, str(game.get("levelRank", "2")))
                self.setAccessibleDescription("，".join(
                    role_status_label(game, uid, len(cards)) for uid, cards in snapshot.hands.items()
                ))
            else:
                self.setAccessibleDescription("打开 JSON 或开始人机对局")
            self.update()

        def paintEvent(self, event):
            p = QPainter(self)
            p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
            h = self.height()
            side = min(224, max(172, self.width() // 6)) if self.snapshot else 0
            w = self.width() - side
            self.art.cloth(p, QRectF(0, 0, w, h), 10)
            if self.snapshot:
                self.draw_hands(p, w, h)
                self.draw_recorder(p, w, side, h)
            else:
                sprig(p, w/2, h/2-52, 1.6, GOLD)
                text(p, w/2, h/2+2, 440, 44, "牌局回放", IVORY, 28, True)
                text(p, w/2, h/2+46, 600, 28, "打开单副或整场 JSON，或从人机对局开始", MUTED)
            p.end()

        def draw_hands(self, p, w, h):
            snap = self.snapshot
            current = snap.current_round or {}
            cw = max(42, min(84, int(h * .112)))
            ch = round(cw * 696 / 492)
            # Each seat faces inward. The same corner stays exposed after rotation.
            axes = {"top": (w/2, ch/2+16, 180), "bottom": (w/2, h-ch/2-16, 0),
                    "left": (ch/2+16, h/2, 90), "right": (w-ch/2-16, h/2, -90)}
            for uid, pos in self.positions.items():
                cards = snap.hands.get(uid, [])
                x, y, angle = axes[pos]
                vertical = pos in ("left", "right")
                available = h - 154 if vertical else w - 308
                span = min(cw + 2, (available - cw) // max(1, len(cards) - 1))
                span = max(1, span)
                start = -(cw + span*(len(cards)-1)) / 2
                p.save()
                p.translate(round(x), round(y))
                p.rotate(angle)
                for i, code in enumerate(cards):
                    rect = QRectF(round(start + i * span), -ch//2, cw, ch)
                    if i + 1 < len(cards) and span < cw * .82:
                        self.art.index(p, code, rect, span, False, None, compact=True)
                    else:
                        self.art.card(p, code, rect)
                p.restore()
                left = pos in ("top", "left")
                ax = 46 if left else w - 46
                ay = 46 if pos in ("top", "right") else h-46
                active = current.get("player") == uid
                self.art.portrait(p, pos, ax, ay, 42, active)
                tx = ax + (64 if left else -64)
                meta = player_meta(self.game, uid)
                seat = seat_display(meta["seat"]) or {"top":"北", "left":"西", "right":"东", "bottom":"南"}[pos]
                title = f"{seat}位  {meta['team']}队" if meta["team"] else f"{seat}位"
                text(p, tx, ay-10, 84, 22, title, GOLD if active else IVORY, 14, True)
                text(p, tx, ay+11, 84, 20, f"余 {len(cards)} 张", MUTED, 13)
            self.draw_trick(p, w, h, ch)

        def draw_trick(self, p, w, h, ch):
            snap = self.snapshot
            current = snap.current_round
            last = {}
            for row in snap.visible_trick_rounds:
                last[row["player"]] = row
            cw = min(65, int((h - 2*ch - 155) / 2.85))
            height = round(cw * 696 / 492)
            for uid, row in last.items():
                pos = self.positions.get(uid)
                if not pos:
                    continue
                y1 = ch + 30 + height/2
                x, y = {"top": (w/2, y1), "bottom": (w/2, h-y1-19),
                        "left": (w*.248, h/2-8), "right": (w*.752, h/2-8)}[pos]
                cards = row.get("cards") or []
                if not cards:
                    text(p, x, y, 98, 28, "过牌", MUTED, 15, True)
                    continue
                step = min(cw*.52, (w*.23 - cw) / max(1, len(cards)-1))
                start = x - (cw + step*(len(cards)-1))/2
                for i, code in enumerate(cards):
                    rect = QRectF(round(start+i*step), round(y-height/2), cw, height)
                    self.art.card(p, code, rect)
                text(p, x, y+height/2+12, 140, 21, declared_type_label(row), IVORY, 13)
            if current:
                title = f"第 {snap.visible_trick_index} 轮   ·   第 {snap.step} 手"
                action = "过牌" if current.get("action") == "pass" else declared_type_label(current)
                detail = f"{self.labels.get(current['player'], current['player'])}   {action}"
            else:
                title = "开局"
                detail = self.labels.get(self.game.get("starter"), "") + "  领出"
            text(p, w/2, h/2-14, 228, 32, title, GOLD, 18 if w < 890 else 21, True)
            text(p, w/2, h/2+13, 208, 24, detail, IVORY, 14)

        def draw_recorder(self, p, start, side, h):
            p.save()
            p.translate(start, 0)
            p.fillRect(QRectF(0, 0, side, h), QColor(PANEL))
            text(p, 47, 28, 74, 28, "记牌器", IVORY, 16, True)
            left = sum(item["count"] for item in self.rows if not item.get("isHeartLevel"))
            text(p, side-40, 28, 75, 24, f"余 {left}", MUTED, 13)
            row_h = (h-62) / len(self.rows)
            for i, item in enumerate(self.rows):
                y = 52 + (i+.5)*row_h
                special = item.get("isHeartLevel")
                count = item["count"]
                color = HEART if special else GOLD if item["isLevel"] else MUTED
                if item["isLevel"]:
                    box(p, QRectF(8, y-row_h/2+1, side-16, row_h-2), CONTROL, 5)
                text(p, 36, y, 56, 23, item["label"], color if count else DIM, 13, True)
                slots = 2 if special or item["rank"] in ("SJ", "BJ") else 8
                unit = (side-106)/8
                for s in range(slots):
                    box(p, QRectF(62+s*unit, y-4, unit-2, 8), color if count>s else LINE, 2)
                text(p, side-24, y, 24, 22, count, IVORY if count else DIM, 14, True)
            p.restore()

    class VisualizerWindow(qt["QMainWindow"]):
        def __init__(self, initial_path: str | None = None):
            super().__init__()
            self.replays: list[HandReplay] = []
            self.replay_index = 0
            self.step = 0
            self.setWindowTitle("RicePoker   ·   掼蛋牌桌与回放")
            self.human_window = None
            size_window(self, 1260, 812)
            root = qt["QWidget"]()
            root.setObjectName("main")
            self.setCentralWidget(root)
            self.setFocusPolicy(Qt.StrongFocus)
            self.setFocus()
            layout = qt["QVBoxLayout"](root)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(0)
            root.setStyleSheet(STYLE)
            self.card_cache = CardImageCache(qt)
            self.live_queue: queue.Queue[dict[str, Any]] = queue.Queue()
            self.live_thread: threading.Thread | None = None
            self.live_run_id = 0
            self.live_stop_requested = False
            self.live_hand_indices: dict[int, int] = {}
            self.live_output_dir: Path | None = None
            self.review_queue: queue.Queue[dict[str, Any]] = queue.Queue()
            self.review_thread: threading.Thread | None = None
            self.pending_postgame_review: dict[str, Any] | None = None
            self.live_timer = qt["QTimer"](self)
            self.live_timer.setInterval(80)
            self.live_timer.timeout.connect(self.poll_live_events)
            self.review_timer = qt["QTimer"](self)
            self.review_timer.setInterval(120)
            self.review_timer.timeout.connect(self.poll_review_events)

            header = bar(layout, "header", 10)
            brand(self, header, "牌局回放")
            header.addStretch()
            self.score = label(header, "score")
            self.level_label = label(header, "level")
            self.level_label.hide()
            header.addStretch()
            self.human_button = button(header, "人机对局", self.open_human_table)
            self.open_button = button(header, "打开 JSON", self.open_file)
            self.live_button = button(header, "实时对局", self.start_live_match,
                                      tip="启动四 Agent 对局，默认读取 .env")
            self.stop_live_button = button(header, "停止实时", self.stop_live_match)
            self.stop_live_button.setEnabled(False)
            self.table_area = ReplayTable(self.card_cache)
            layout.addWidget(self.table_area, 1)

            self.playback = qt["QTimer"](self)
            self.playback.setInterval(950)
            self.playback.timeout.connect(self.next_step)
            controls = bar(layout, pad=8)
            self.hand_combo = Combo("选择牌局")
            self.hand_combo.setFixedWidth(132)
            controls.addWidget(self.hand_combo)
            self.first_button = button(controls, "开局", self.first_step)
            self.prev_button = button(controls, "前一步", self.prev_step, tip="左方向键")
            self.auto_button = button(controls, "播放", self.toggle_playback, True, "空格播放或暂停")
            self.next_button = button(controls, "下一步", self.next_step, tip="右方向键")
            self.last_button = button(controls, "最后", self.last_step)
            self.timeline = QSlider(Qt.Horizontal)
            self.timeline.setAccessibleName("牌谱手数")
            self.timeline.setFocusPolicy(Qt.TabFocus)
            self.timeline.setMinimumHeight(40)
            self.timeline.setCursor(Qt.PointingHandCursor)
            controls.addWidget(self.timeline, 1)
            self.step_label = label(controls, "score", "0 / 0")
            self.step_label.setMinimumWidth(94)
            self.step_label.setAlignment(Qt.AlignCenter)
            self.timeline.valueChanged.connect(self.seek)
            self.timeline.sliderPressed.connect(self.pause_playback)
            self.hand_combo.currentIndexChanged.connect(self.change_hand)

            review = bar(layout, pad=8)
            label(review, "mode", "复盘视角")
            self.review_focus_combo = Combo("复盘视角")
            self.review_focus_combo.setFixedWidth(172)
            review.addWidget(self.review_focus_combo)
            self.current_review_button = button(review, "当前牌局复盘", self.start_current_review)
            self.postgame_review_button = button(review, "赛后复盘", self.request_postgame_review)
            self.live_status_label = label(review, "message")
            self.live_status_label.setSizePolicy(qt["QSizePolicy"].Ignored, qt["QSizePolicy"].Preferred)
            self.live_status_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            review.setStretch(review.count() - 1, 1)
            self.update_transport()
            if initial_path:
                self.load_path(initial_path)
            self.update_review_controls()

        def pause_playback(self):
            self.playback.stop()
            self.auto_button.setText("播放")

        def toggle_playback(self):
            if self.playback.isActive():
                self.pause_playback()
            elif self.auto_button.isEnabled():
                if self.step == self.timeline.maximum():
                    self.first_step()
                self.playback.start()
                self.auto_button.setText("暂停")

        def seek(self, step):
            self.pause_playback()
            self.step = step
            self.render()

        def update_transport(self):
            replay = self.active_replay()
            total = len(replay.game.get("rounds") or []) if replay else 0
            if self.step >= total or self.live_timer.isActive():
                self.pause_playback()
            self.timeline.blockSignals(True)
            self.timeline.setRange(0, total)
            self.timeline.setValue(self.step)
            self.timeline.blockSignals(False)
            self.step_label.setText(f"{self.step} / {total}")
            ready = not self.live_timer.isActive()
            self.hand_combo.setEnabled(ready and len(self.replays) > 1)
            for b in (self.timeline, self.auto_button):
                b.setEnabled(ready and total > 0)
            for b in (self.first_button, self.prev_button):
                b.setEnabled(ready and self.step > 0)
            for b in (self.last_button, self.next_button):
                b.setEnabled(ready and self.step < total)

        def closeEvent(self, event):
            self.pause_playback()
            super().closeEvent(event)

        def open_human_table(self) -> None:
            from .guandan_play import build_human_window_class

            if self.human_window is None or not self.human_window.isVisible():
                self.human_window = build_human_window_class(qt)()
            self.human_window.showNormal()
            self.human_window.raise_()
            self.human_window.activateWindow()

        def review_is_busy(self) -> bool:
            return self.review_thread is not None and self.review_thread.is_alive()

        def refresh_review_focus_combo(self, game: dict[str, Any]) -> None:
            current_focus = self.selected_review_focus()
            players = available_review_players(game)
            labels = player_labels(game)
            existing = [self.review_focus_combo.itemData(index) for index in range(self.review_focus_combo.count())]
            if existing == players:
                if current_focus in players:
                    self.review_focus_combo.setCurrentIndex(players.index(current_focus))
                return
            self.review_focus_combo.blockSignals(True)
            self.review_focus_combo.clear()
            for uid in players:
                self.review_focus_combo.addItem(labels.get(uid, uid), uid)
            if current_focus in players:
                self.review_focus_combo.setCurrentIndex(players.index(current_focus))
            self.review_focus_combo.blockSignals(False)

        def selected_review_focus(self) -> str | None:
            if self.review_focus_combo.count() <= 0:
                return None
            data = self.review_focus_combo.itemData(self.review_focus_combo.currentIndex())
            if data is not None:
                return str(data)
            text = self.review_focus_combo.currentText().strip()
            return text or None

        def update_review_controls(self) -> None:
            has_replay = self.active_replay() is not None
            has_focus = self.selected_review_focus() is not None
            busy = self.review_is_busy()
            self.current_review_button.setEnabled(has_replay and has_focus and not busy)
            self.postgame_review_button.setEnabled(has_replay and has_focus and not busy)

        def start_current_review(self) -> None:
            replay = self.active_replay()
            focus = self.selected_review_focus()
            if not replay or not focus:
                return
            self.start_review_worker(replay, focus, mode="current")

        def request_postgame_review(self) -> None:
            replay = self.active_replay()
            focus = self.selected_review_focus()
            if not replay or not focus:
                return
            if replay_game_finished(replay.game):
                self.start_review_worker(replay, focus, mode="postgame")
                return
            if self.live_thread is not None and self.live_thread.is_alive():
                hand_no = replay.game.get("_visualizerHandNo")
                if hand_no is None:
                    qt["QMessageBox"].warning(self, "赛后复盘", "当前实时牌局缺少局号，无法登记赛后复盘。")
                    return
                self.pending_postgame_review = {"handNo": int(hand_no), "focus": focus}
                self.live_status_label.setText(f"已登记赛后复盘：第{int(hand_no):03d}局，视角 {focus}")
                return
            qt["QMessageBox"].warning(self, "赛后复盘", "当前牌局还没有结束，也不是正在运行的实时牌局。")

        def start_review_worker(self, replay: HandReplay, focus: str, *, mode: str) -> None:
            if self.review_is_busy():
                self.live_status_label.setText("复盘正在生成中")
                return
            output_path = replay_report_output_path(replay, focus, mode=mode)
            game = copy.deepcopy(replay.game)
            self.live_status_label.setText(f"正在生成{focus}视角复盘...")
            self.update_review_controls()
            self.review_thread = threading.Thread(
                target=self.run_review_worker,
                args=(game, focus, output_path, mode),
                daemon=True,
            )
            self.review_timer.start()
            self.review_thread.start()
            self.update_review_controls()

        def run_review_worker(self, game: dict[str, Any], focus: str, output_path: Path, mode: str) -> None:
            warning = ""
            try:
                try:
                    report = analyze_replay(game, focus, use_llm=True, env_path=".env", provider="deepseek")
                except Exception as exc:
                    warning = f"LLM 复盘失败，已降级为规则复盘：{exc}"
                    report = analyze_replay(game, focus, use_llm=False)
                output = write_html_report(report, output_path)
                self.review_queue.put(
                    {
                        "event": "review_complete",
                        "path": str(output),
                        "focus": focus,
                        "mode": mode,
                        "warning": warning,
                    }
                )
            except Exception as exc:
                self.review_queue.put({"event": "review_error", "message": str(exc), "focus": focus, "mode": mode})

        def poll_review_events(self) -> None:
            while True:
                try:
                    event = self.review_queue.get_nowait()
                except queue.Empty:
                    break
                self.handle_review_event(event)

            if self.review_thread is not None and not self.review_thread.is_alive() and self.review_queue.empty():
                self.review_timer.stop()
                self.review_thread = None
                self.update_review_controls()

        def handle_review_event(self, event: dict[str, Any]) -> None:
            event_type = str(event.get("event", ""))
            if event_type == "review_complete":
                path = Path(str(event.get("path"))).resolve()
                webbrowser.open(path.as_uri())
                warning = str(event.get("warning") or "")
                if warning:
                    print(warning, flush=True)
                self.live_status_label.setText(f"复盘已生成：{path}")
                return
            if event_type == "review_error":
                message = str(event.get("message", "复盘生成失败"))
                self.live_status_label.setText(message)
                qt["QMessageBox"].critical(self, "复盘生成失败", message)

        def maybe_run_pending_postgame_review(self, event: dict[str, Any]) -> None:
            pending = self.pending_postgame_review
            if not pending:
                return
            hand_no = int(event.get("handNo") or 0)
            if hand_no != int(pending.get("handNo") or 0):
                return
            replay = self.active_replay()
            focus = str(pending.get("focus") or "")
            self.pending_postgame_review = None
            if replay and focus:
                self.start_review_worker(replay, focus, mode="postgame")

        def start_live_match(self) -> None:
            if self.live_thread is not None and self.live_thread.is_alive():
                self.live_status_label.setText("实时对局已经在运行")
                return

            self.live_run_id += 1
            run_id = self.live_run_id
            timestamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
            self.live_output_dir = Path(DEFAULT_OUTPUT_DIR) / f"live_{timestamp}"
            self.live_stop_requested = False
            self.live_hand_indices = {}
            self.pending_postgame_review = None
            self.live_queue = queue.Queue()
            self.replays = []
            self.replay_index = 0
            self.step = 0
            self.hand_combo.blockSignals(True)
            self.hand_combo.clear()
            self.hand_combo.blockSignals(False)
            self.review_focus_combo.clear()
            self.update_review_controls()
            self.live_button.setEnabled(False)
            self.stop_live_button.setEnabled(True)
            self.open_button.setEnabled(False)
            self.live_status_label.setText("正在启动四个 agent...")
            self.live_timer.start()
            self.render()
            self.live_thread = threading.Thread(
                target=self.run_live_match_worker,
                args=(run_id, self.live_output_dir),
                daemon=True,
            )
            self.live_thread.start()

        def stop_live_match(self) -> None:
            if self.live_thread is None or not self.live_thread.is_alive():
                return
            self.live_stop_requested = True
            self.stop_live_button.setEnabled(False)
            self.live_status_label.setText("正在停止，等待当前 agent 返回...")

        def put_live_event(self, run_id: int, event: dict[str, Any]) -> None:
            item = copy.deepcopy(event)
            item["runId"] = run_id
            self.live_queue.put(item)

        def live_should_stop(self, run_id: int) -> bool:
            return self.live_stop_requested or run_id != self.live_run_id

        def run_live_match_worker(self, run_id: int, output_path: Path) -> None:
            players = [dict(player) for player in DEFAULT_PLAYERS]
            levels = {"A": "2", "B": "2"}
            level_rank = "2"
            starter = simulator_player_ids(players)[0]
            previous_finish_order: list[str] | None = None
            llm_calls_used = 0
            hand_files: list[str] = []
            hand_summaries: list[dict[str, Any]] = []
            match_winner = None
            seed = f"live-{dt.datetime.now().strftime('%Y%m%d-%H%M%S')}"

            def logger(message: str) -> None:
                self.put_live_event(run_id, {"event": "log", "message": message})

            try:
                agents, agent_meta = build_agents(
                    players=players,
                    env_path=".env",
                    provider="deepseek-flash",
                    model_override=DEFAULT_FLASH_MODEL,
                    use_llm=True,
                )
                self.put_live_event(
                    run_id,
                    {
                        "event": "log",
                        "message": f"[live] output={output_path} provider=deepseek-flash model={DEFAULT_FLASH_MODEL}",
                    },
                )
                for uid in simulator_player_ids(players):
                    meta = agent_meta[uid]
                    self.put_live_event(
                        run_id,
                        {
                            "event": "log",
                            "message": (
                                f"[agent] {uid} provider={meta['provider']} model={meta['model']} "
                                f"keyEnv={meta['apiKeyEnv']} llmEnabled={meta['llmEnabled']}"
                            ),
                        },
                    )

                for hand_no in range(1, 121):
                    if self.live_should_stop(run_id):
                        break
                    final_hand: dict[str, Any] | None = None
                    for event in iter_four_agent_hand_events(
                        hand_no=hand_no,
                        players=players,
                        levels=dict(levels),
                        level_rank=level_rank,
                        starter=starter,
                        seed=seed,
                        agents=agents,
                        use_llm=True,
                        strict_llm=False,
                        llm_calls_used=llm_calls_used,
                        previous_finish_order=previous_finish_order,
                        logger=logger,
                    ):
                        llm_calls_used = int(event.get("llmCallsUsed", llm_calls_used))
                        self.put_live_event(run_id, event)
                        if event.get("event") == "finish":
                            final_hand = event["hand"]
                        if event.get("event") == "turn":
                            time.sleep(0.12)
                        if self.live_should_stop(run_id):
                            break

                    if final_hand is None:
                        break
                    hand_file = output_path / hand_filename(hand_no, levels, level_rank)
                    write_json(hand_file, final_hand)
                    hand_files.append(str(hand_file))
                    result = final_hand["result"]
                    hand_summaries.append(
                        {
                            "handNo": hand_no,
                            "file": str(hand_file),
                            "levelRank": final_hand["levelRank"],
                            "starter": final_hand["starter"],
                            "winnerTeam": result.get("winnerTeam"),
                            "finishOrder": final_hand["finishOrder"],
                            "upgrade": result.get("upgrade"),
                            "nextLevels": result.get("nextLevels"),
                            "passedA": result.get("rankResult", {}).get("passedA"),
                            "turns": len(final_hand["game"]["rounds"]),
                            "validationOk": final_hand["validationOk"],
                            "tribute": final_hand["tribute"],
                        }
                    )
                    self.put_live_event(run_id, {"event": "saved", "message": f"[live] wrote {hand_file}"})

                    levels = dict(result["nextLevels"])
                    level_rank = result["rankResult"]["toLevel"]
                    starter = final_hand["finishOrder"][-1]
                    previous_finish_order = list(final_hand["finishOrder"])
                    if result["rankResult"].get("passedA"):
                        match_winner = result.get("winnerTeam")
                        break

                stopped = self.live_should_stop(run_id)
                summary = {
                    "ok": bool(match_winner) and all(item["validationOk"] for item in hand_summaries),
                    "seed": seed,
                    "players": players,
                    "provider": "deepseek-flash",
                    "model": DEFAULT_FLASH_MODEL,
                    "useLlm": True,
                    "strictLlm": False,
                    "llmCallsUsed": llm_calls_used,
                    "handsPlayed": len(hand_summaries),
                    "matchWinnerTeam": match_winner,
                    "finalLevels": levels,
                    "handFiles": hand_files,
                    "summary": hand_summaries,
                    "stopped": stopped,
                }
                write_json(output_path / "match_summary.json", summary)
                self.put_live_event(
                    run_id,
                    {
                        "event": "match_finish" if not stopped else "stopped",
                        "message": (
                            f"[live] finish hands={len(hand_summaries)} winner={match_winner} "
                            f"levels={level_text(levels)} output={output_path}"
                        ),
                    },
                )
            except Exception as exc:
                self.put_live_event(run_id, {"event": "error", "message": str(exc)})

        def poll_live_events(self) -> None:
            processed = 0
            while processed < 80:
                try:
                    event = self.live_queue.get_nowait()
                except queue.Empty:
                    break
                processed += 1
                if event.get("runId") != self.live_run_id:
                    continue
                self.handle_live_event(event)

            if self.live_thread is not None and not self.live_thread.is_alive() and self.live_queue.empty():
                self.live_timer.stop()
                self.live_thread = None
                self.live_button.setEnabled(True)
                self.stop_live_button.setEnabled(False)
                self.open_button.setEnabled(True)
                self.update_transport()

        def handle_live_event(self, event: dict[str, Any]) -> None:
            event_type = str(event.get("event", ""))
            if event_type in {"start", "turn", "finish"}:
                self.set_live_replay(event)
                if event_type == "turn":
                    player = event.get("player", "-")
                    action = event.get("action", "-")
                    self.live_status_label.setText(f"实时 第{event.get('handNo')}局 第{event.get('turn')}手 {player} {action}")
                elif event_type == "start":
                    self.live_status_label.setText(f"实时 第{event.get('handNo')}局开始")
                else:
                    result = event.get("result") or {}
                    self.live_status_label.setText(f"实时 第{event.get('handNo')}局结束 winner={result.get('winnerTeam')}")
                    self.maybe_run_pending_postgame_review(event)
                return

            message = str(event.get("message", ""))
            if message:
                print(message, flush=True)
                self.live_status_label.setText(message[-120:])
                self.live_status_label.setToolTip(message)
            if event_type == "error":
                qt["QMessageBox"].critical(self, "实时对局错误", message)

        def set_live_replay(self, event: dict[str, Any]) -> None:
            hand_no = int(event.get("handNo") or 1)
            if event.get("event") == "turn":
                index = self.live_hand_indices.get(hand_no)
                if index is None:
                    return
                game = self.replays[index].game
                if event["turn"] != len(game["rounds"]) + 1:
                    return
                game["rounds"].append(event["round"])
            else:
                game = event.get("game")
                if not isinstance(game, dict):
                    return
            game["_visualizerHandNo"] = hand_no
            label = f"实时 {hand_no:02d} 副"
            replay = HandReplay(label, None, game)
            index = self.live_hand_indices.get(hand_no)
            self.hand_combo.blockSignals(True)
            if index is None:
                index = len(self.replays)
                self.live_hand_indices[hand_no] = index
                self.replays.append(replay)
                self.hand_combo.addItem(label)
            else:
                self.replays[index] = replay
                self.hand_combo.setItemText(index, label)
            self.replay_index = index
            self.step = len(game.get("rounds") or [])
            self.hand_combo.setCurrentIndex(index)
            self.hand_combo.blockSignals(False)
            self.render()

        def active_replay(self) -> HandReplay | None:
            if not self.replays:
                return None
            return self.replays[self.replay_index]

        def open_file(self) -> None:
            path, _ = qt["QFileDialog"].getOpenFileName(
                self,
                "打开牌局 JSON",
                str(Path.cwd()),
                "JSON files (*.json);;All files (*)",
            )
            if path:
                self.load_path(path)

        def load_path(self, path: str) -> None:
            try:
                self.replays = load_replays(path)
            except Exception as exc:
                qt["QMessageBox"].critical(self, "加载失败", str(exc))
                return
            self.pause_playback()
            self.replay_index = 0
            self.step = 0
            self.hand_combo.blockSignals(True)
            self.hand_combo.clear()
            for number, replay in enumerate(self.replays, 1):
                match = re.match(r"hand_(\d+)", replay.label)
                self.hand_combo.addItem(f"第 {int(match[1]) if match else number:02d} 副")
                self.hand_combo.setItemData(number-1, replay.label, Qt.ToolTipRole)
            self.hand_combo.blockSignals(False)
            self.hand_combo.setCurrentIndex(0)
            self.render()

        def change_hand(self, index: int) -> None:
            if index < 0 or index >= len(self.replays):
                return
            self.pause_playback()
            self.replay_index = index
            self.step = 0
            self.render()

        def first_step(self) -> None:
            self.seek(0)

        def prev_step(self) -> None:
            self.seek(max(0, self.step - 1))

        def next_step(self) -> None:
            if self.sender() != self.playback:
                self.pause_playback()
            replay = self.active_replay()
            if replay:
                self.step = min(len(replay.game.get("rounds") or []), self.step + 1)
                self.render()

        def last_step(self) -> None:
            self.seek(self.timeline.maximum())

        def keyPressEvent(self, event) -> None:
            if event.key() == Qt.Key_Right and self.next_button.isEnabled():
                self.next_step()
            elif event.key() == Qt.Key_Left and self.prev_button.isEnabled():
                self.prev_step()
            elif event.key() == Qt.Key_Space and not event.isAutoRepeat():
                self.toggle_playback()
            else:
                super().keyPressEvent(event)

        def render(self) -> None:
            self.update_transport()
            replay = self.active_replay()
            if not replay:
                self.update_review_controls()
                self.table_area.display(None, None)
                self.score.clear()
                self.level_label.hide()
                return
            game = replay.game
            self.refresh_review_focus_combo(game)
            self.update_review_controls()
            previous = self.last_snapshot if getattr(self, "last_game", None) is game else None
            snapshot = snapshot_for_step(game, self.step, previous)
            self.last_game, self.last_snapshot = game, snapshot
            self.table_area.display(game, snapshot)
            self.hand_combo.setToolTip(replay.label)
            levels = game.get("levels") or {}
            self.score.setText(f"A 队  {levels.get('A', '–')}     B 队  {levels.get('B', '–')}")
            self.level_label.setText(f"打 {game.get('levelRank', '–')}")
            self.level_label.show()
            if not self.live_timer.isActive() and not self.review_is_busy():
                self.live_status_label.setText(self.table_note(game, snapshot))
                self.live_status_label.setToolTip(self.live_status_label.text())

        def table_note(self, game, snapshot):
            tribute = game.get("tribute") or {}
            note = "无进贡"
            if tribute.get("antiTribute"):
                note = "抗贡"
            elif tribute.get("gives"):
                numbers = player_number_map(game)
                note = "  ".join(
                    f"{numbers.get(g['from'], g['from'])}号 → {numbers.get(g['to'], g['to'])}号  {format_card(g['card'])}"
                    for g in tribute["gives"]
                )
                note = "进贡   " + note
            emotion = emotional_expression(snapshot.current_round)
            if emotion:
                player = snapshot.current_round["player"]
                note = f"{compact_player_label(game, player)}    {emotion}    ·    {note}"
            return note

    return VisualizerWindow


def ensure_stdout_utf8() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Visualize a Guandan replay JSON with PyQt.")
    parser.add_argument("path", nargs="?", help="single hand JSON or match_summary.json")
    args = parser.parse_args(argv)

    ensure_stdout_utf8()
    try:
        qt = import_qt()
    except ImportError as exc:
        print(f"PyQt5 or PySide6 is required: {exc}", file=sys.stderr)
        return 1
    app = qt["QApplication"](sys.argv[:1])
    window_cls = build_main_window_class(qt)
    window = window_cls(args.path)
    window.show()
    exec_fn = getattr(app, "exec_", None) or getattr(app, "exec")
    return int(exec_fn())


if __name__ == "__main__":
    raise SystemExit(main())
