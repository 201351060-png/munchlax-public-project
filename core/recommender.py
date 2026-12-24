"""Rank enabled games using actionable tasks in their current local cycles."""
from dataclasses import dataclass
from datetime import datetime
from math import ceil, inf
from typing import Literal

from . import cycle
from .models import AppState, GameConfig, TASK_TYPES


@dataclass(frozen=True)
class GameRecommendation:
    """Counts and nearest reset or deadline cover actionable tasks only."""

    game_id: str
    game_name: str
    score: int
    level: Literal["urgent", "high", "normal", "clear"]
    headline: str
    reasons: tuple[str, ...]
    counts: dict[str, int]
    nearest_deadline_hours: float | None


# Each row is (maximum hours remaining, score), from most to least urgent.
_WEIGHTS = {
    "daily": ((2, 68), (6, 43), (12, 26), (inf, 18)),
    "weekly": ((24, 72), (48, 48), (96, 29), (inf, 12)),
    "event": ((24, 100), (72, 66), (168, 39), (inf, 14)),
    "story": ((24, 94), (72, 56), (168, 32), (inf, 21)),
}
_LABELS = {"daily": "日常", "weekly": "周常", "event": "限时活动", "story": "主线"}


def _reason(kind: str, count: int, hours: float) -> str:
    reason = f"{count} 项{_LABELS[kind]}待完成"
    if hours == inf:
        return reason
    if hours < 1:
        remaining = "不到 1 小时"
    elif hours < 48:
        remaining = f"约 {ceil(hours)} 小时"
    else:
        remaining = f"约 {ceil(hours / 24)} 天"
    if kind in ("daily", "weekly"):
        return f"{reason}，距刷新{remaining}"
    return f"{reason}，最近一项{remaining}后截止"


def _recommend_game(state: AppState, game: GameConfig, now: datetime) -> GameRecommendation:
    counts = dict.fromkeys(TASK_TYPES, 0)
    nearest = dict.fromkeys(TASK_TYPES, inf)
    for task in cycle.pending_tasks(state, game, now):
        remaining = cycle.deadline_remaining(task, now)
        if remaining is not None:
            seconds = remaining.total_seconds()
            if seconds <= 0:
                continue
            nearest[task.type] = min(nearest[task.type], seconds / 3600)
        counts[task.type] += 1
    if counts["daily"]:
        nearest["daily"] = cycle.daily_remaining_hours(game, now)
    if counts["weekly"]:
        nearest["weekly"] = cycle.weekly_remaining_hours(game, now)

    signals = []
    for kind, count in counts.items():
        if count:
            hours = nearest[kind]
            weight = next(points for limit, points in _WEIGHTS[kind] if hours <= limit)
            # Extra tasks matter, with a cap to keep large checklists from dominating.
            signals.append((weight + min(8, (count - 1) * 2), hours, kind))
    signals.sort(key=lambda signal: (-signal[0], signal[1], signal[2]))
    reasons = tuple(_reason(kind, counts[kind], hours) for _, hours, kind in signals)
    if not signals:
        return GameRecommendation(game.id, game.name, 0, "clear", "暂无待办", (), counts, None)

    strongest = signals[0][0]
    score = strongest + min(24, sum(weight for weight, _, _ in signals[1:]))
    if score >= 90:
        level, headline = "urgent", "建议优先处理"
    elif score >= 55:
        level, headline = "high", "今天可以优先玩"
    else:
        level, headline = "normal", "有待办，可按计划完成"
    deadline = min(nearest.values())
    return GameRecommendation(game.id, game.name, score, level, headline, reasons, counts,
                              None if deadline == inf else deadline)


def recommend_games(state: AppState, now: datetime) -> list[GameRecommendation]:
    """Return ranked eligible games, including clear rows. Use naive local time."""
    with state.lock:
        rows = [_recommend_game(state, game, now) for game in state.games
                if game.enabled and not cycle.is_skipped(game, now)]
    return sorted(rows, key=lambda row: (
        -row.score,
        row.nearest_deadline_hours if row.nearest_deadline_hours is not None else inf,
        row.game_name.casefold(),
        row.game_id,
    ))


def pick_top_recommendation(state: AppState, now: datetime) -> GameRecommendation | None:
    """Return the highest-ranked game with actionable tasks, or None."""
    rows = recommend_games(state, now)
    return rows[0] if rows and rows[0].score else None
