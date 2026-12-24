"""Local wall-clock cycles. Keys are the ISO date of the most recent reset."""
from datetime import date, datetime, time, timedelta
from math import ceil

from .models import AppState, DEADLINE_TASK_TYPES, GameConfig, TASK_TYPES, TaskItem

DAY = timedelta(days=1)


def _boundary(game, now, weekly):
    if now.tzinfo is not None:
        raise ValueError("Expected naive local datetime")
    day = now.date()
    if weekly:
        day -= timedelta(days=(day.isoweekday() - game.weekly_reset_weekday) % 7)
    reset = game.weekly_reset_time if weekly else game.daily_reset_time
    start = datetime.combine(day, time.fromisoformat(reset))
    if start > now:
        start -= DAY * (7 if weekly else 1)
    return start


def daily_cycle_key(game: GameConfig, now: datetime) -> str:
    return _boundary(game, now, False).date().isoformat()


def weekly_cycle_key(game: GameConfig, now: datetime) -> str:
    return _boundary(game, now, True).date().isoformat()


def daily_countdown(game, now):
    minutes = ceil((_boundary(game, now, False) + DAY - now).total_seconds() / 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}小时{minutes:02d}分"


def daily_remaining_hours(game, now):
    return (_boundary(game, now, False) + DAY - now).total_seconds() / 3600


def weekly_remaining_hours(game, now):
    return (_boundary(game, now, True) + DAY * 7 - now).total_seconds() / 3600


def task_cycle_key(game: GameConfig, task: TaskItem, now: datetime) -> str:
    if task.type in DEADLINE_TASK_TYPES:
        return task.type
    return (weekly_cycle_key if task.type == "weekly" else daily_cycle_key)(game, now)


def is_completed(state, game, task, now):
    keys = state.history.completed.get(game.id, {}).get(task.id, [])
    return task_cycle_key(game, task, now) in keys


def deadline_remaining(task, now):
    if task.type in DEADLINE_TASK_TYPES and task.deadline:
        return datetime.fromisoformat(task.deadline) - now
    return None


def deadline_status(game, task, now):
    """Return 'soon', 'expired' or None. The deadline itself counts as expired."""
    if task.type == "weekly" and weekly_remaining_hours(game, now) <= 48:
        return "soon"
    remaining = deadline_remaining(task, now)
    if remaining is not None:
        if remaining <= timedelta(0):
            return "expired"
        if remaining <= DAY * 3:
            return "soon"
    return None


def is_skipped(game, now):
    return game.skipped_daily_cycle == daily_cycle_key(game, now)


def pending_tasks(state, game, now):
    if not game.enabled or is_skipped(game, now):
        return []
    return [t for t in game.tasks if not is_completed(state, game, t, now)]


def pending_counts(state, now):
    counts = dict.fromkeys(TASK_TYPES, 0)
    with state.lock:
        for game in state.games:
            for task in pending_tasks(state, game, now):
                counts[task.type] += 1
    return counts


def record_attendance(state, now):
    """Refresh current game-day snapshots after loading or editing the roster."""
    with state.lock:
        active_days = {daily_cycle_key(g, now) for g in state.games}
        game_ids = {g.id for g in state.games}
        for day in active_days:
            snapshot = state.history.attendance.setdefault(day, {})
            for removed in snapshot.keys() - game_ids:
                del snapshot[removed]
        for game in state.games:
            day = daily_cycle_key(game, now)
            daily = [t for t in game.tasks if t.type == "daily"]
            # A game with a later reset still owes its dailies on the new date.
            for future in active_days:
                if future > day:
                    state.history.attendance[future][game.id] = (
                        "pending" if game.enabled and daily else "exempt"
                    )
            status = "exempt"
            if game.enabled and daily and not is_skipped(game, now):
                status = "full" if all(is_completed(state, game, t, now) for t in daily) else "pending"
            state.history.attendance.setdefault(day, {})[game.id] = status


def cleanup_removed_game_attendance(state: AppState, removed_game: GameConfig, now: datetime):
    """Remove a deleted game from its active cycle day snapshot while preserving older history."""
    with state.lock:
        day = daily_cycle_key(removed_game, now)
        snapshot = state.history.attendance.get(day)
        if snapshot is not None:
            snapshot.pop(removed_game.id, None)
            if not snapshot:
                del state.history.attendance[day]


def set_completed(state: AppState, game: GameConfig, task: TaskItem, now: datetime, done=True):
    with state.lock:
        keys = state.history.completed.setdefault(game.id, {}).setdefault(task.id, [])
        key = task_cycle_key(game, task, now)
        if done and key not in keys:
            keys.append(key)
        elif not done and key in keys:
            keys.remove(key)
        record_attendance(state, now)


def set_skipped(state, game, now, skipped=True):
    with state.lock:
        game.skipped_daily_cycle = daily_cycle_key(game, now) if skipped else None
        record_attendance(state, now)


def is_full_attendance(state, day: date):
    with state.lock:
        statuses = state.history.attendance.get(day.isoformat(), {}).values()
        return "full" in statuses and "pending" not in statuses


def streak(state, day: date):
    """Through day if full, otherwise through yesterday (today may still be open)."""
    with state.lock:
        if not is_full_attendance(state, day):
            day -= DAY
        count = 0
        while is_full_attendance(state, day):
            count += 1
            day -= DAY
        return count

