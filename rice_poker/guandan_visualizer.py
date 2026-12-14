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
SIDE_CARD_SIZE = CARD_SIZE
CENTER_CARD_SIZE = (78, 110)
ROLE_SIZE = 86
ROLE_LABEL_SIZE = (150, 24)
BUBBLE_SIZE = (190, 58)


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
        self._cache[key] = scaled
        return scaled


def import_qt():
    try:
        from PyQt5.QtCore import Qt, QTimer
        from PyQt5.QtGui import QFont, QPixmap, QTransform
        from PyQt5.QtWidgets import (
            QApplication,
            QComboBox,
            QFileDialog,
            QFrame,
            QGridLayout,
            QGroupBox,
            QHBoxLayout,
            QLabel,
            QMainWindow,
            QMessageBox,
            QPushButton,
            QScrollArea,
            QSizePolicy,
            QTableWidget,
            QTableWidgetItem,
            QVBoxLayout,
            QWidget,
        )

        return {
            "Qt": Qt,
            "QTimer": QTimer,
            "QFont": QFont,
            "QPixmap": QPixmap,
            "QTransform": QTransform,
            "QApplication": QApplication,
            "QComboBox": QComboBox,
            "QFileDialog": QFileDialog,
            "QFrame": QFrame,
            "QGridLayout": QGridLayout,
            "QGroupBox": QGroupBox,
            "QHBoxLayout": QHBoxLayout,
            "QLabel": QLabel,
            "QMainWindow": QMainWindow,
            "QMessageBox": QMessageBox,
            "QPushButton": QPushButton,
            "QScrollArea": QScrollArea,
            "QSizePolicy": QSizePolicy,
            "QTableWidget": QTableWidget,
            "QTableWidgetItem": QTableWidgetItem,
            "QVBoxLayout": QVBoxLayout,
            "QWidget": QWidget,
        }
    except ImportError:
        from PySide6.QtCore import Qt, QTimer
        from PySide6.QtGui import QFont, QPixmap, QTransform
        from PySide6.QtWidgets import (
            QApplication,
            QComboBox,
            QFileDialog,
            QFrame,
            QGridLayout,
            QGroupBox,
            QHBoxLayout,
            QLabel,
            QMainWindow,
            QMessageBox,
            QPushButton,
            QScrollArea,
            QSizePolicy,
            QTableWidget,
            QTableWidgetItem,
            QVBoxLayout,
            QWidget,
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


class CardStackCanvas:
    def __init__(
        self,
        qt: dict[str, Any],
        cache: CardImageCache,
        card_size: tuple[int, int],
        *,
        orientation: str = "horizontal",
        overlap: int = 28,
        rotation_degrees: int = 0,
        reverse_order: bool = False,
    ):
        self.qt = qt
        self.cache = cache
        self.card_size = card_size
        self.orientation = orientation
        self.overlap = overlap
        self.rotation_degrees = rotation_degrees % 360
        self.reverse_order = reverse_order
        self.widget = qt["QWidget"]()
        self.widget.setStyleSheet("background: transparent;")
        self.card_widgets: list[Any] = []

    def clear(self) -> None:
        for widget in self.card_widgets:
            widget.setParent(None)
            widget.deleteLater()
        self.card_widgets = []

    def set_cards(self, cards: list[str], level_rank: str) -> None:
        self.clear()
        width, height = self.card_size
        display_width, display_height = (height, width) if self.rotation_degrees % 180 else (width, height)
        label_width = display_width
        label_height = display_height
        margin = 0
        if not cards:
            self.widget.setMinimumSize(label_width + margin * 2, label_height + margin * 2)
            self.widget.setMaximumSize(label_width + margin * 2, label_height + margin * 2)
            return

        rendered_cards = list(reversed(cards)) if self.reverse_order else cards
        for index, card in enumerate(rendered_cards):
            label = make_card_label(
                self.qt,
                card,
                level_rank,
                self.cache,
                self.card_size,
                self.rotation_degrees,
            )
            label.setParent(self.widget)
            if self.orientation == "vertical":
                x = margin
                y = margin + index * self.overlap
            else:
                x = margin + index * self.overlap
                y = margin
            label.move(x, y)
            label.show()
            label.raise_()
            self.card_widgets.append(label)

        if self.orientation == "vertical":
            total_width = label_width + margin * 2
            total_height = margin * 2 + self.overlap * (len(cards) - 1) + label_height
        else:
            total_width = margin * 2 + self.overlap * (len(cards) - 1) + label_width
            total_height = label_height + margin * 2
        self.widget.setMinimumSize(total_width, total_height)
        self.widget.setMaximumSize(total_width, total_height)
        self.widget.resize(total_width, total_height)


class HandPanel:
    def __init__(
        self,
        qt: dict[str, Any],
        title: str,
        cache: CardImageCache,
        card_size: tuple[int, int] = CARD_SIZE,
        *,
        orientation: str = "horizontal",
        overlap: int = 28,
        alignment: Any | None = None,
        rotation_degrees: int = 0,
        reverse_order: bool = False,
    ):
        self.qt = qt
        self.group = qt["QGroupBox"](title)
        self.group.setStyleSheet(
            "QGroupBox { border: 0; border-radius: 8px; margin-top: 8px; font-weight: 700; }"
            "QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 4px; }"
        )
        outer = qt["QVBoxLayout"]()
        outer.setContentsMargins(4, 14, 4, 4)
        self.group.setLayout(outer)
        self.stack = CardStackCanvas(
            qt,
            cache,
            card_size,
            orientation=orientation,
            overlap=overlap,
            rotation_degrees=rotation_degrees,
            reverse_order=reverse_order,
        )
        outer.addWidget(self.stack.widget, 0, alignment or qt["Qt"].AlignCenter)

    def set_title(self, title: str) -> None:
        self.group.setTitle(title)

    def set_cards(self, cards: list[str], level_rank: str) -> None:
        self.stack.set_cards(cards, level_rank)


def build_main_window_class(qt: dict[str, Any]):
    Qt = qt["Qt"]

    class SquareTableHost(qt["QWidget"]):
        def __init__(self, table_widget):
            super().__init__()
            self.table_widget = table_widget
            self.table_widget.setParent(self)
            self.setStyleSheet("background: transparent;")
            self.setSizePolicy(qt["QSizePolicy"].Expanding, qt["QSizePolicy"].Expanding)
            self.setMinimumSize(420, 420)

        def resizeEvent(self, event) -> None:
            side = min(self.width(), self.height())
            x = (self.width() - side) // 2
            y = (self.height() - side) // 2
            self.table_widget.setGeometry(x, y, side, side)
            super().resizeEvent(event)

    class RoleTableArea(qt["QWidget"]):
        def __init__(self):
            super().__init__()
            self.setStyleSheet("background: transparent;")
            self.role_widgets: dict[str, dict[str, Any]] = {}
            for corner in ("top_left", "top_right", "bottom_left", "bottom_right"):
                avatar = qt["QLabel"](self)
                avatar.setAlignment(Qt.AlignCenter)
                avatar.setFixedSize(ROLE_SIZE, ROLE_SIZE)
                avatar.setStyleSheet("QLabel { background: transparent; border: none; padding: 0; }")
                avatar.hide()
                name_label = qt["QLabel"](self)
                name_label.setAlignment(Qt.AlignCenter)
                name_label.setFixedSize(ROLE_LABEL_SIZE[0], ROLE_LABEL_SIZE[1])
                name_label.setFont(qt["QFont"]("Microsoft YaHei", 9, qt["QFont"].Bold))
                name_label.setStyleSheet(
                    "QLabel { background: rgba(255,255,255,220); color: #111827;"
                    "border: 1px solid #94a3b8; border-radius: 6px;"
                    "padding: 2px; font-family: 'Microsoft YaHei', 'SimHei'; }"
                )
                name_label.hide()
                bubble = qt["QLabel"](self)
                bubble.setWordWrap(True)
                bubble.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
                bubble.setFixedSize(BUBBLE_SIZE[0], BUBBLE_SIZE[1])
                bubble.setFont(qt["QFont"]("Microsoft YaHei", 10, qt["QFont"].Bold))
                bubble.setStyleSheet(
                    "QLabel { background: #ffffff; color: #111827; border: 2px solid #111827;"
                    "border-radius: 12px; padding: 8px; font-family: 'Microsoft YaHei', 'SimHei';"
                    "font-size: 14px; font-weight: 700; }"
                )
                bubble.hide()
                self.role_widgets[corner] = {"avatar": avatar, "name": name_label, "bubble": bubble}

        def set_roles(self, corner_to_role: dict[str, dict[str, Any]]) -> None:
            for corner, widgets in self.role_widgets.items():
                avatar = widgets["avatar"]
                name_label = widgets["name"]
                role = corner_to_role.get(corner) or {}
                path = role.get("path")
                if not path or not path.exists():
                    avatar.hide()
                    name_label.hide()
                    continue
                pixmap = role_pixmap(qt, path, ROLE_SIZE)
                if pixmap.isNull():
                    avatar.hide()
                    name_label.hide()
                    continue
                avatar.setPixmap(pixmap)
                avatar.show()
                name_label.setText(str(role.get("label") or ""))
                name_label.show()
                avatar.raise_()
                name_label.raise_()

        def clear_bubbles(self) -> None:
            for widgets in self.role_widgets.values():
                widgets["bubble"].hide()

        def show_bubble(self, corner: str, text: str) -> None:
            widgets = self.role_widgets.get(corner)
            if not widgets or not text:
                return
            bubble = widgets["bubble"]
            bubble.setText(text)
            bubble.show()
            bubble.raise_()
            widgets["avatar"].raise_()
            widgets["name"].raise_()

        def resizeEvent(self, event) -> None:
            self._place_roles()
            super().resizeEvent(event)

        def _place_roles(self) -> None:
            margin = 8
            width = max(1, self.width())
            height = max(1, self.height())
            avatar_positions = {
                "top_left": (margin, margin),
                "top_right": (width - ROLE_SIZE - margin, margin),
                "bottom_left": (margin, height - ROLE_SIZE - margin),
                "bottom_right": (width - ROLE_SIZE - margin, height - ROLE_SIZE - margin),
            }
            bubble_offsets = {
                "top_left": (ROLE_SIZE + 6, 0),
                "top_right": (-(BUBBLE_SIZE[0] + 6), 0),
                "bottom_left": (ROLE_SIZE + 6, ROLE_SIZE - BUBBLE_SIZE[1]),
                "bottom_right": (-(BUBBLE_SIZE[0] + 6), ROLE_SIZE - BUBBLE_SIZE[1]),
            }
            for corner, widgets in self.role_widgets.items():
                avatar_x, avatar_y = avatar_positions[corner]
                widgets["avatar"].move(avatar_x, avatar_y)
                label_x = avatar_x + (ROLE_SIZE - ROLE_LABEL_SIZE[0]) // 2
                if corner.startswith("bottom_"):
                    label_y = avatar_y - ROLE_LABEL_SIZE[1] - 2
                else:
                    label_y = avatar_y + ROLE_SIZE + 2
                label_x = max(margin, min(width - ROLE_LABEL_SIZE[0] - margin, label_x))
                label_y = max(margin, min(height - ROLE_LABEL_SIZE[1] - margin, label_y))
                widgets["name"].move(label_x, label_y)
                offset_x, offset_y = bubble_offsets[corner]
                bubble_x = max(margin, min(width - BUBBLE_SIZE[0] - margin, avatar_x + offset_x))
                bubble_y = max(margin, min(height - BUBBLE_SIZE[1] - margin, avatar_y + offset_y))
                widgets["bubble"].move(bubble_x, bubble_y)
                widgets["avatar"].raise_()
                widgets["name"].raise_()
                if widgets["bubble"].isVisible():
                    widgets["bubble"].raise_()

    class VisualizerWindow(qt["QMainWindow"]):
        def __init__(self, initial_path: str | None = None):
            super().__init__()
            self.replays: list[HandReplay] = []
            self.replay_index = 0
            self.step = 0
            self.setWindowTitle("RicePoker   ·   掼蛋牌桌与回放")
            self.human_window = None
            self.resize(1600, 960)

            root = qt["QWidget"]()
            root.setObjectName("root")
            self.setCentralWidget(root)
            layout = qt["QGridLayout"]()
            layout.setSpacing(10)
            layout.setContentsMargins(12, 12, 12, 12)
            root.setLayout(layout)
            root.setStyleSheet("#root { background: #eef2f7; }")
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

            self.recorder = qt["QTableWidget"](0, 2)
            self.recorder.setHorizontalHeaderLabels(["牌", "剩余"])
            self.recorder.verticalHeader().setVisible(False)
            self.recorder.setMaximumWidth(200)
            self.recorder.setMinimumWidth(170)
            self.recorder.setStyleSheet(
                "QTableWidget { background: #ffffff; border: 1px solid #cbd5e1; border-radius: 8px; }"
                "QHeaderView::section { background: #e2e8f0; padding: 4px; font-weight: 700; }"
            )

            self.level_label = qt["QLabel"]("级别: -")
            self.level_label.setAlignment(Qt.AlignTop | Qt.AlignLeft)
            self.level_label.setMinimumWidth(220)
            self.level_label.setMaximumWidth(240)
            self.level_label.setStyleSheet(
                "background: #ffffff; border: 1px solid #cbd5e1; border-radius: 8px;"
                "color: #111827; font-size: 16px; font-weight: 700; padding: 10px;"
            )

            self.top_panel = HandPanel(
                qt,
                "Top",
                self.card_cache,
                CARD_SIZE,
                orientation="horizontal",
                overlap=18,
                alignment=Qt.AlignHCenter | Qt.AlignBottom,
                rotation_degrees=180,
                reverse_order=True,
            )
            self.bottom_panel = HandPanel(
                qt,
                "Bottom",
                self.card_cache,
                CARD_SIZE,
                orientation="horizontal",
                overlap=18,
                alignment=Qt.AlignHCenter | Qt.AlignTop,
            )
            self.left_panel = HandPanel(
                qt,
                "Left",
                self.card_cache,
                SIDE_CARD_SIZE,
                orientation="vertical",
                overlap=18,
                alignment=Qt.AlignRight | Qt.AlignVCenter,
                rotation_degrees=90,
            )
            self.right_panel = HandPanel(
                qt,
                "Right",
                self.card_cache,
                SIDE_CARD_SIZE,
                orientation="vertical",
                overlap=18,
                alignment=Qt.AlignLeft | Qt.AlignVCenter,
                rotation_degrees=270,
                reverse_order=True,
            )

            self.center_group = qt["QGroupBox"]("本手出牌")
            self.center_group.setStyleSheet(
                "QGroupBox { background: #0f5132; color: #ffffff; border: 2px solid #14532d;"
                "border-radius: 10px; margin-top: 12px; font-weight: 700; }"
                "QGroupBox::title { subcontrol-origin: margin; left: 14px; padding: 0 5px; }"
                "QLabel { color: #ffffff; }"
            )
            center_layout = qt["QGridLayout"]()
            center_layout.setContentsMargins(16, 18, 16, 16)
            center_layout.setSpacing(8)
            self.center_group.setLayout(center_layout)
            self.turn_label = qt["QLabel"]("未加载")
            self.turn_label.setAlignment(Qt.AlignCenter)
            self.turn_label.setStyleSheet("background: transparent; color: #ffffff; font-size: 18px; font-weight: 700;")
            self.play_label = qt["QLabel"]("")
            self.play_label.setAlignment(Qt.AlignCenter)
            self.play_label.setWordWrap(True)
            self.play_label.setStyleSheet("background: transparent; color: #ffffff; font-size: 15px;")
            self.play_areas: dict[str, dict[str, Any]] = {}

            def make_play_area(position: str, orientation: str, rotation_degrees: int, reverse_order: bool = False):
                area = qt["QWidget"]()
                area.setStyleSheet("background: transparent;")
                area_layout = qt["QVBoxLayout"]()
                area_layout.setContentsMargins(0, 0, 0, 0)
                area_layout.setSpacing(2)
                area.setLayout(area_layout)
                label = qt["QLabel"]("")
                label.setAlignment(Qt.AlignCenter)
                label.setStyleSheet("background: transparent; color: #e2e8f0; font-weight: 700;")
                stack = CardStackCanvas(
                    qt,
                    self.card_cache,
                    CENTER_CARD_SIZE,
                    orientation=orientation,
                    overlap=24 if orientation == "horizontal" else 18,
                    rotation_degrees=rotation_degrees,
                    reverse_order=reverse_order,
                )
                area_layout.addWidget(label)
                area_layout.addWidget(stack.widget, 0, Qt.AlignCenter)
                self.play_areas[position] = {"label": label, "stack": stack}
                return area

            center_status = qt["QWidget"]()
            center_status_layout = qt["QVBoxLayout"]()
            center_status_layout.setContentsMargins(0, 0, 0, 0)
            center_status.setLayout(center_status_layout)
            center_status_layout.addStretch(1)
            center_status_layout.addWidget(self.turn_label)
            center_status_layout.addWidget(self.play_label)
            center_status_layout.addStretch(1)

            center_layout.addWidget(make_play_area("top", "horizontal", 180, True), 0, 1, Qt.AlignHCenter | Qt.AlignTop)
            center_layout.addWidget(make_play_area("left", "vertical", 90), 1, 0, Qt.AlignLeft | Qt.AlignVCenter)
            center_layout.addWidget(center_status, 1, 1)
            center_layout.addWidget(make_play_area("right", "vertical", 270, True), 1, 2, Qt.AlignRight | Qt.AlignVCenter)
            center_layout.addWidget(make_play_area("bottom", "horizontal", 0), 2, 1, Qt.AlignHCenter | Qt.AlignBottom)
            center_layout.setColumnStretch(0, 1)
            center_layout.setColumnStretch(1, 2)
            center_layout.setColumnStretch(2, 1)
            center_layout.setRowStretch(0, 1)
            center_layout.setRowStretch(1, 2)
            center_layout.setRowStretch(2, 1)
            self.center_host = SquareTableHost(self.center_group)

            self.table_area = RoleTableArea()
            table_layout = qt["QGridLayout"]()
            table_layout.setContentsMargins(0, 0, 0, 0)
            table_layout.setSpacing(4)
            self.table_area.setLayout(table_layout)
            table_layout.addWidget(self.top_panel.group, 0, 0, 1, 3)
            table_layout.addWidget(self.left_panel.group, 1, 0, 1, 1)
            table_layout.addWidget(self.center_host, 1, 1, 1, 1)
            table_layout.addWidget(self.right_panel.group, 1, 2, 1, 1)
            table_layout.addWidget(self.bottom_panel.group, 2, 0, 1, 3)
            table_layout.setColumnStretch(0, 1)
            table_layout.setColumnStretch(1, 2)
            table_layout.setColumnStretch(2, 1)
            table_layout.setRowStretch(0, 0)
            table_layout.setRowStretch(1, 1)
            table_layout.setRowStretch(2, 0)

            layout.addWidget(self.recorder, 0, 0, 1, 1)
            layout.addWidget(self.table_area, 0, 1, 1, 1)
            layout.addWidget(self.level_label, 0, 2, 1, 1)
            layout.setColumnStretch(0, 0)
            layout.setColumnStretch(1, 1)
            layout.setColumnStretch(2, 0)
            layout.setRowStretch(0, 1)

            controls = qt["QWidget"]()
            controls_layout = qt["QHBoxLayout"]()
            controls.setLayout(controls_layout)
            self.human_button = qt["QPushButton"]("人机对局")
            self.human_button.setStyleSheet(
                "QPushButton { background: #105649; color: white; font-weight: bold;"
                " border: none; border-radius: 5px; padding: 7px 18px; }"
                "QPushButton:hover { background: #1d705c; }"
            )
            self.human_button.clicked.connect(self.open_human_table)
            self.open_button = qt["QPushButton"]("打开 JSON")
            self.live_button = qt["QPushButton"]("实时对局")
            self.stop_live_button = qt["QPushButton"]("停止实时")
            self.first_button = qt["QPushButton"]("开局")
            self.prev_button = qt["QPushButton"]("前一步")
            self.next_button = qt["QPushButton"]("下一步")
            self.last_button = qt["QPushButton"]("最后")
            self.hand_combo = qt["QComboBox"]()
            self.review_focus_combo = qt["QComboBox"]()
            self.review_focus_combo.setMinimumWidth(96)
            self.current_review_button = qt["QPushButton"]("当前牌局复盘")
            self.postgame_review_button = qt["QPushButton"]("赛后复盘")
            self.step_label = qt["QLabel"]("0 / 0")
            self.live_status_label = qt["QLabel"]("")
            self.live_status_label.setMinimumWidth(320)
            self.live_status_label.setStyleSheet("color: #334155; font-weight: 700;")
            self.stop_live_button.setEnabled(False)
            controls_layout.addWidget(self.human_button)
            controls_layout.addWidget(self.open_button)
            controls_layout.addWidget(self.live_button)
            controls_layout.addWidget(self.stop_live_button)
            controls_layout.addWidget(qt["QLabel"]("牌局"))
            controls_layout.addWidget(self.hand_combo, 1)
            controls_layout.addWidget(self.first_button)
            controls_layout.addWidget(self.prev_button)
            controls_layout.addWidget(self.next_button)
            controls_layout.addWidget(self.last_button)
            controls_layout.addWidget(self.step_label)
            layout.addWidget(controls, 1, 0, 1, 3)
            review_controls = qt["QHBoxLayout"]()
            review_controls.addWidget(qt["QLabel"]("复盘视角"))
            review_controls.addWidget(self.review_focus_combo)
            review_controls.addWidget(self.current_review_button)
            review_controls.addWidget(self.postgame_review_button)
            review_controls.addWidget(self.live_status_label, 1)
            layout.addLayout(review_controls, 2, 0, 1, 3)

            self.open_button.clicked.connect(self.open_file)
            self.live_button.clicked.connect(self.start_live_match)
            self.stop_live_button.clicked.connect(self.stop_live_match)
            self.first_button.clicked.connect(self.first_step)
            self.prev_button.clicked.connect(self.prev_step)
            self.next_button.clicked.connect(self.next_step)
            self.last_button.clicked.connect(self.last_step)
            self.hand_combo.currentIndexChanged.connect(self.change_hand)
            self.current_review_button.clicked.connect(self.start_current_review)
            self.postgame_review_button.clicked.connect(self.request_postgame_review)

            if initial_path:
                self.load_path(initial_path)
            self.update_review_controls()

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
            label = self.live_replay_label(hand_no, game)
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

        def live_replay_label(self, hand_no: int, game: dict[str, Any]) -> str:
            levels = {str(team): str(level) for team, level in (game.get("levels") or {}).items()}
            return f"实时第{hand_no:03d}局 {level_text(levels)} 当前{game.get('levelRank', '-')}"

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
            self.replay_index = 0
            self.step = 0
            self.hand_combo.blockSignals(True)
            self.hand_combo.clear()
            for replay in self.replays:
                self.hand_combo.addItem(replay.label)
            self.hand_combo.blockSignals(False)
            self.hand_combo.setCurrentIndex(0)
            self.render()

        def change_hand(self, index: int) -> None:
            if index < 0 or index >= len(self.replays):
                return
            self.replay_index = index
            self.step = 0
            self.render()

        def first_step(self) -> None:
            self.step = 0
            self.render()

        def prev_step(self) -> None:
            self.step = max(0, self.step - 1)
            self.render()

        def next_step(self) -> None:
            replay = self.active_replay()
            if not replay:
                return
            self.step = min(len(replay.game.get("rounds") or []), self.step + 1)
            self.render()

        def last_step(self) -> None:
            replay = self.active_replay()
            if replay:
                self.step = len(replay.game.get("rounds") or [])
                self.render()

        def keyPressEvent(self, event) -> None:
            if event.key() == Qt.Key_Right:
                self.next_step()
            elif event.key() == Qt.Key_Left:
                self.prev_step()
            else:
                super().keyPressEvent(event)

        def render(self) -> None:
            replay = self.active_replay()
            if not replay:
                return
            game = replay.game
            self.refresh_review_focus_combo(game)
            self.update_review_controls()
            level_rank = str(game.get("levelRank", "2"))
            previous = self.last_snapshot if getattr(self, "last_game", None) is game else None
            snapshot = snapshot_for_step(game, self.step, previous)
            self.last_game, self.last_snapshot = game, snapshot
            uid_by_position = {position: uid for uid, position in player_positions(game).items()}
            positions = [
                (self.bottom_panel, uid_by_position.get("bottom")),
                (self.left_panel, uid_by_position.get("left")),
                (self.top_panel, uid_by_position.get("top")),
                (self.right_panel, uid_by_position.get("right")),
            ]
            for panel, uid in positions:
                if uid is None:
                    panel.set_title("")
                    panel.set_cards([], level_rank)
                else:
                    cards = snapshot.hands.get(uid, [])
                    panel.set_title("")
                    panel.set_cards(cards, level_rank)
            self.render_recorder(snapshot, level_rank)
            self.render_level(game)
            self.render_roles(game, snapshot)
            self.render_center(game, snapshot, level_rank)
            total = len(game.get("rounds") or [])
            self.step_label.setText(f"{snapshot.step} / {total}")

        def render_roles(self, game: dict[str, Any], snapshot: ReplaySnapshot) -> None:
            paths = role_asset_paths()
            by_number = {
                int(match.group(1)): path
                for path in paths
                if (match := re.search(r"(\d+)", path.stem))
            }
            uid_to_role: dict[str, Path] = {}
            for index, uid in enumerate(player_ids(game)):
                number = player_number_map(game).get(uid)
                if number in by_number:
                    uid_to_role[uid] = by_number[number]
                elif index < len(paths):
                    uid_to_role[uid] = paths[index]
            position_by_uid = player_positions(game)
            labels = player_labels(game)
            corner_to_role: dict[str, dict[str, Any]] = {}
            for uid, role_path in uid_to_role.items():
                corner_to_role[corner_for_position(position_by_uid.get(uid, "bottom"))] = {
                    "path": role_path,
                    "label": role_status_label(game, uid, len(snapshot.hands.get(uid, []))),
                }
            self.table_area.set_roles(corner_to_role)

        def render_level(self, game: dict[str, Any]) -> None:
            levels = game.get("levels") or {}
            lines = [
                f"当前级牌: {game.get('levelRank', '-')}",
                f"A队级别: {levels.get('A', '-')}",
                f"B队级别: {levels.get('B', '-')}",
            ]
            tribute = game.get("tribute") or {}
            if tribute.get("enabled"):
                if tribute.get("antiTribute"):
                    lines.append("贡牌: 抗贡")
                else:
                    gives = " ".join(f"{item['from']}->{item['to']} {item['card']}" for item in tribute.get("gives") or [])
                    lines.append(f"贡牌: {gives}")
            else:
                lines.append("贡牌: 无")
            self.level_label.setText("\n".join(lines))

        def render_recorder(self, snapshot: ReplaySnapshot, level_rank: str) -> None:
            rows = rank_recorder_counts(snapshot.played_cards, level_rank)
            self.recorder.setRowCount(len(rows))
            for row_index, row in enumerate(rows):
                label_item = qt["QTableWidgetItem"](str(row["label"]))
                count_item = qt["QTableWidgetItem"](str(row["count"]))
                if row.get("isHeartLevel"):
                    label_item.setBackground(qt["Qt"].red)
                    count_item.setBackground(qt["Qt"].red)
                elif row.get("isLevel"):
                    label_item.setBackground(qt["Qt"].yellow)
                    count_item.setBackground(qt["Qt"].yellow)
                self.recorder.setItem(row_index, 0, label_item)
                self.recorder.setItem(row_index, 1, count_item)
            self.recorder.resizeColumnsToContents()

        def render_center(self, game: dict[str, Any], snapshot: ReplaySnapshot, level_rank: str) -> None:
            current = snapshot.current_round
            labels = player_labels(game)
            position_by_uid = player_positions(game)
            self.table_area.clear_bubbles()
            for area in self.play_areas.values():
                area["label"].setText("")
                area["stack"].set_cards([], level_rank)
            if current is None:
                starter = game.get("starter", "-")
                starter_uid = str(starter)
                self.turn_label.setText("开局")
                self.play_label.setText(labels.get(starter_uid, starter_uid))
                return

            for trick_round in snapshot.visible_trick_rounds:
                if str(trick_round.get("action", "")).lower() != "play":
                    continue
                player = str(trick_round.get("player", "-"))
                position = position_by_uid.get(player, "bottom")
                area = self.play_areas[position]
                cards = [normalize_card(card) for card in trick_round.get("cards") or []]
                area["label"].setText(declared_type_label(trick_round))
                area["stack"].set_cards(cards, level_rank)

            player = str(current.get("player", "-"))
            action = str(current.get("action", "")).lower()
            player_text = labels.get(player, player)
            action_text = "PASS" if action == "pass" else declared_type_label(current)
            if snapshot.visible_trick_index:
                self.turn_label.setText(f"第 {snapshot.visible_trick_index} 轮 / 第 {current.get('turn', snapshot.step)} 手")
            else:
                self.turn_label.setText(f"第 {current.get('turn', snapshot.step)} 手")
            self.play_label.setText(f"{player_text}  {action_text}")
            emotion = emotional_expression(current)
            if emotion:
                self.table_area.show_bubble(corner_for_position(position_by_uid.get(player, "bottom")), emotion)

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
