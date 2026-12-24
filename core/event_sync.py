"""Hot-reload event inbox & deduplicated merge helper for Game Daily Reminder."""
from dataclasses import dataclass
from datetime import datetime
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from . import cycle
from .models import AppState, DEADLINE_TASK_TYPES, GameConfig, TASK_TYPES, TaskItem

DEFAULT_INBOX_PATH = Path(__file__).resolve().parent.parent / "data" / "inbox_events.json"

# Friendly aliases so AI / scripts / screenshots map reliably to configured games
_GAME_ALIASES: dict[str, tuple[str, ...]] = {
    "鸣潮": ("wuthering waves", "wuwa", "ww", "鸣潮"),
    "异环": ("neverness to everness", "nte", "异环"),
    "蓝色星原：旅谣": ("azur promilia", "蓝色星原", "蓝原", "蓝色星原：旅谣", "蓝色星原:旅谣"),
    "白银之城": ("silver palace", "白银之城"),
    "胜利女神：NIKKE": ("nikke", "胜利女神", "胜利女神：新的希望", "胜利女神:新的希望", "妮姬", "胜利女神：nikke"),
}


@dataclass(frozen=True)
class SyncResult:
    added: int = 0
    updated: int = 0
    skipped: int = 0
    unmatched_games: tuple[str, ...] = ()
    added_names: tuple[str, ...] = ()

    @property
    def changed(self) -> bool:
        return (self.added + self.updated) > 0


def _norm(text: str) -> str:
    return " ".join(text.strip().casefold().split())


def _canonical_game_match(state: AppState, raw_name: str) -> GameConfig | None:
    target = _norm(raw_name)
    if not target:
        return None
    for game in state.games:
        if _norm(game.name) == target:
            return game
    # Check alias groups
    for canonical, aliases in _GAME_ALIASES.items():
        norm_aliases = {_norm(a) for a in aliases} | {_norm(canonical)}
        if target in norm_aliases:
            for game in state.games:
                if _norm(game.name) in norm_aliases:
                    return game
    # Substring fallback for partial names (e.g. "蓝色星原" -> "蓝色星原：旅谣")
    for game in state.games:
        g_norm = _norm(game.name)
        if len(target) >= 2 and (target in g_norm or g_norm in target):
            return game
    return None


def _normalize_deadline(raw: str | None) -> str | None:
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    text = text.replace("/", "-").replace(" ", "T")
    if len(text) == 10:
        text += "T23:59"
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is not None:
        dt = dt.replace(tzinfo=None)
    return dt.strftime("%Y-%m-%dT%H:%M")


def merge_events(
    state: AppState,
    entries: list[dict],
    now: datetime,
    *,
    skip_expired: bool = True,
) -> SyncResult:
    """Merge incoming tasks into matching games with deduplication by type and name."""
    added = 0
    updated = 0
    skipped = 0
    unmatched: list[str] = []
    added_names: list[str] = []

    with state.lock:
        for entry in entries:
            if not isinstance(entry, dict):
                skipped += 1
                continue
            raw_game = str(entry.get("game", "")).strip()
            raw_name = str(entry.get("name", "")).strip()
            raw_type = str(entry.get("type", "event") or "event").strip().casefold()
            if not raw_game or not raw_name or raw_type not in TASK_TYPES:
                skipped += 1
                continue

            game = _canonical_game_match(state, raw_game)
            if game is None:
                if raw_game not in unmatched:
                    unmatched.append(raw_game)
                skipped += 1
                continue

            deadline = None
            if raw_type in DEADLINE_TASK_TYPES:
                try:
                    deadline = _normalize_deadline(entry.get("deadline"))
                except ValueError:
                    skipped += 1
                    continue

                if skip_expired and deadline is not None:
                    if datetime.fromisoformat(deadline) <= now:
                        skipped += 1
                        continue

            norm_task_name = _norm(raw_name)
            existing = next(
                (t for t in game.tasks if t.type == raw_type and _norm(t.name) == norm_task_name),
                None,
            )

            if existing is not None:
                if cycle.is_completed(state, game, existing, now):
                    skipped += 1
                    continue
                if deadline is not None and existing.deadline != deadline:
                    existing.deadline = deadline
                    updated += 1
                else:
                    skipped += 1
                continue

            new_task = TaskItem(name=raw_name, type=raw_type, deadline=deadline)
            game.tasks.append(new_task)
            added += 1
            added_names.append(f"{game.name}·{raw_name}")

        if added or updated:
            cycle.record_attendance(state, now)

    return SyncResult(
        added=added,
        updated=updated,
        skipped=skipped,
        unmatched_games=tuple(unmatched),
        added_names=tuple(added_names),
    )


def write_inbox(entries: list[dict], inbox_path: Path = DEFAULT_INBOX_PATH) -> Path:
    """Atomically drop events into the hot-reload inbox file."""
    inbox_path = Path(inbox_path)
    inbox_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"version": 1, "events": entries}
    raw = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
    tmp = None
    try:
        with NamedTemporaryFile(dir=inbox_path.parent, prefix=inbox_path.name + ".", delete=False) as f:
            tmp = Path(f.name)
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, inbox_path)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)
    return inbox_path


def consume_inbox(
    state: AppState,
    now: datetime,
    inbox_path: Path = DEFAULT_INBOX_PATH,
) -> SyncResult | None:
    """Read, merge, and remove the inbox file if present."""
    inbox_path = Path(inbox_path)
    if not inbox_path.exists():
        return None
    raw = inbox_path.read_bytes()
    data = json.loads(raw.decode("utf-8-sig"))
    entries = data.get("events", data) if isinstance(data, dict) else data
    if not isinstance(entries, list):
        raise ValueError("Invalid event inbox payload")
    result = merge_events(state, entries, now)
    inbox_path.unlink(missing_ok=True)
    return result
