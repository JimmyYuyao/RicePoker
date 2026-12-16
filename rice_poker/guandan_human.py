"""One local player against three AI seats, driven by the shared referee."""

from __future__ import annotations

import secrets
from collections import Counter
from pathlib import Path
from typing import Any

from .guandan_llm_match import (
    hand_filename, new_hand_game, play_signature, scene_for_turn, verified_result, write_json,
)
from .guandan_referee import GuandanReferee, GuandanRuleError
from .guandan_table import DEFAULT_PLAYERS, agent_decide, sorted_cards

PLAYERS = [dict(player, seat=seat) for player, seat in zip(DEFAULT_PLAYERS, "SENW")]
HUMAN = PLAYERS[0]["uid"]
NAMES = dict(zip((p["uid"] for p in PLAYERS), ("你", "东家", "搭档", "西家")))


def local_scene(referee: GuandanReferee, hand_no: int, state: dict) -> dict:
    """Enrich the acting seat's view with the public features used by ScoreNet."""
    scene = scene_for_turn(referee, hand_no)
    scene["mode"] = referee.game_data["mode"]
    scene["playedCards"] = state["playedCards"]
    scene["tableAnalysis"] = (state["currentTrick"] or {}).get("analysis")
    # Only public actions within the still-open trick are relevant to the pass flags.
    latest = {}
    if state["currentTrick"]:
        for row in reversed(referee.game_data["rounds"]):
            if row["trickIndex"] != state["trickIndex"]:
                break
            latest.setdefault(row["player"], row["action"])
    scene["passed"] = [uid for uid, action in latest.items() if action == "pass"]
    return scene


def apply_candidate(referee: GuandanReferee, scene: dict, index: int, source: str) -> None:
    legal = scene["legalCandidates"]
    if type(index) is not int or not 0 <= index < len(legal):
        raise GuandanRuleError("候选编号无效")
    play = legal[index]
    row = {
        "turn": scene["turn"], "player": scene["agentUid"],
        "action": play["action"], "cards": list(play["cards"]),
        "remainCount": len(scene["hand"]) - len(play["cards"]), "decisionSource": source,
    }
    if play["action"] == "play":
        row["declaredType"] = play["analysis"]["kind"]
    checked = referee.apply(row)
    if not checked["accepted"]:
        raise GuandanRuleError(str(checked["errors"]))
    row["trickIndex"] = checked["trickIndex"]
    referee.game_data["rounds"].append(row)


class HumanMatch:
    def __init__(self, seed: str | None = None):
        self.seed = seed or secrets.token_hex(12)
        self.hand_no = 0
        self.result = None
        self.next_hand()

    def next_hand(self) -> None:
        if self.hand_no and not self.result:
            raise GuandanRuleError("本副尚未结束")
        if self.result and self.result.get("matchWinnerTeam"):
            raise GuandanRuleError("本场已结束，请重新开场")
        previous = self.result or {}
        number = self.hand_no + 1
        game = new_hand_game(
            hand_no=number, players=PLAYERS, levels=previous.get("nextLevels", {"A": "2", "B": "2"}),
            level_rank=previous.get("rankResult", {}).get("toLevel", "2"),
            starter=HUMAN, seed=self.seed, previous_finish_order=previous.get("finishOrder"),
        )
        game.update(mode="classic-human", gameId=f"human_{number:03d}", humanSeat=HUMAN)
        referee = GuandanReferee(game).start()
        if referee.errors:
            raise GuandanRuleError(str(referee.errors))
        self.hand_no = number
        self.game = game
        self.referee = referee
        self.result = None
        self._prepare_turn()

    @property
    def human_turn(self) -> bool:
        return self.referee.next_player == HUMAN

    @property
    def hand(self) -> list[str]:
        return sorted_cards(self.referee.remaining[HUMAN].elements())

    @property
    def may_pass(self) -> bool:
        return self.human_turn and self.referee.current_trick is not None

    def _prepare_turn(self) -> None:
        self.state = self.referee.snapshot()
        self.options = {}
        self.scene = None
        if self.referee.finished:
            self.result = verified_result(self.referee)
            return
        self.scene = local_scene(self.referee, self.hand_no, self.state)
        for index, play in enumerate(self.scene["legalCandidates"]):
            key = tuple(sorted(play["cards"]))
            self.options.setdefault(key, []).append(index)

    def legal_types(self, cards: list[str]) -> list[str]:
        if not self.human_turn or not cards:
            return []
        return [self.scene["legalCandidates"][i]["analysis"]["kind"]
                for i in self.options.get(tuple(sorted(cards)), [])]

    def rule_choice(self) -> int:
        if self.scene is None:
            raise GuandanRuleError("本副已结束")
        legal = self.scene["legalCandidates"]
        decision = agent_decide(self.scene, [p for p in legal if p["action"] != "pass"])
        key = play_signature(decision["Play"])
        return next(i for i, play in enumerate(legal) if play_signature(play) == key)

    def hint(self) -> dict[str, Any]:
        if not self.human_turn:
            raise GuandanRuleError("尚未轮到你出牌")
        return self.scene["legalCandidates"][self.rule_choice()]

    def play(self, cards: list[str], kind: str | None = None) -> None:
        if not self.human_turn:
            raise GuandanRuleError("尚未轮到你出牌")
        if not cards or Counter(cards) - self.referee.remaining[HUMAN]:
            raise GuandanRuleError("请选择自己手中的牌")
        types = self.legal_types(cards)
        if not types or (kind is not None and kind not in types):
            raise GuandanRuleError("所选牌型不合法或无法压过上一手")
        if kind is None and len(types) > 1:
            raise GuandanRuleError("请选择要声明的牌型")
        indices = self.options[tuple(sorted(cards))]
        self._commit(indices[types.index(kind) if kind else 0], "human")

    def pass_turn(self) -> None:
        if not self.may_pass:
            raise GuandanRuleError("只有轮到自己跟牌时才能过牌")
        self._commit(self.options[()][0], "human")

    def ai_turn(self, index: int | None = None) -> None:
        if self.human_turn or self.result:
            raise GuandanRuleError("当前不是 AI 回合")
        if len(self.scene["legalCandidates"]) == 1:
            self._commit(0, "forced")
        elif index is None:
            self._commit(self.rule_choice(), "rule")
        else:
            self._commit(index, "scorenet")

    def _commit(self, index: int, source: str) -> None:
        apply_candidate(self.referee, self.scene, index, source)
        self._prepare_turn()

    def save(self, directory: Path) -> Path:
        if not self.result:
            raise GuandanRuleError("对局结束后才可保存完整牌谱")
        path = directory / hand_filename(self.hand_no, self.game["levels"], self.game["levelRank"])
        write_json(path, {"handNo": self.hand_no, "game": self.game, "result": self.result, "validationOk": True})
        return path
