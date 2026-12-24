"""Mutable UI models. Hold state.lock across shared reads/edits; save after mutation."""
from dataclasses import asdict, dataclass, field
from datetime import datetime
import math
import re
from threading import RLock
from uuid import uuid4

TASK_TYPES = ("daily", "weekly", "event", "story")
DEADLINE_TASK_TYPES = ("event", "story")


def _id():
    return uuid4().hex


def _clock(value):
    if not isinstance(value, str) or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", value):
        raise ValueError(f"Invalid HH:MM: {value!r}")


def _strings(values):
    if not isinstance(values, list) or not all(isinstance(v, str) for v in values):
        raise ValueError("Expected a list of strings")


def _identity(id, name):
    if not all(isinstance(s, str) and s.strip() for s in (id, name)):
        raise ValueError("A nonempty id and name are required")


@dataclass
class TaskItem:
    name: str
    type: str = "daily"
    deadline: str | None = None
    id: str = field(default_factory=_id)

    def __post_init__(self):
        _identity(self.id, self.name)
        if self.type not in TASK_TYPES:
            raise ValueError("Unknown task type")
        if self.type in DEADLINE_TASK_TYPES and self.deadline is not None:
            if not isinstance(self.deadline, str) or len(self.deadline) < 16:
                raise ValueError("Use a local ISO deadline with time")
            if datetime.fromisoformat(self.deadline).tzinfo is not None:
                raise ValueError("Use local wall time")


@dataclass
class GameConfig:
    name: str
    id: str = field(default_factory=_id)
    daily_reset_time: str = "04:00"
    weekly_reset_weekday: int = 1
    weekly_reset_time: str = "04:00"
    process_names: list[str] = field(default_factory=list)
    enabled: bool = True
    skipped_daily_cycle: str | None = None
    tasks: list[TaskItem] = field(default_factory=list)

    def __post_init__(self):
        _identity(self.id, self.name)
        _clock(self.daily_reset_time)
        _clock(self.weekly_reset_time)
        _strings(self.process_names)
        if type(self.weekly_reset_weekday) is not int or not 1 <= self.weekly_reset_weekday <= 7:
            raise ValueError("Weekday must be 1..7")
        if type(self.enabled) is not bool or len({t.id for t in self.tasks}) != len(self.tasks):
            raise ValueError("Invalid game configuration")
        if self.skipped_daily_cycle is not None:
            datetime.strptime(self.skipped_daily_cycle, "%Y-%m-%d")


@dataclass
class AppSettings:
    reminder_times: list[str] = field(default_factory=lambda: ["21:00", "23:00"])
    min_play_minutes: float = 10
    exit_grace_seconds: float = 20
    exit_cooldown_minutes: float = 30
    poll_seconds: float = 5
    minimize_to_tray: bool = True
    widget_alpha: float = 0.92
    widget_topmost: bool = True
    widget_x: int | None = None
    widget_y: int | None = None
    enable_scanlines: bool = True
    background_image: str = ""

    def __post_init__(self):
        _strings(self.reminder_times)
        for value in self.reminder_times:
            _clock(value)
        for value in (self.min_play_minutes, self.exit_grace_seconds,
                      self.exit_cooldown_minutes, self.poll_seconds):
            if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
                raise ValueError("Intervals must be finite and nonnegative")
        if self.poll_seconds < 1:
            raise ValueError("Poll at intervals of at least one second")
        if type(self.minimize_to_tray) is not bool or type(self.widget_topmost) is not bool or type(self.enable_scanlines) is not bool:
            raise ValueError("Window flags must be booleans")
        if not isinstance(self.background_image, str):
            raise ValueError("background_image must be a string path")
        if type(self.widget_alpha) not in (int, float) or not (0.4 <= self.widget_alpha <= 1.0):
            raise ValueError("widget_alpha must be between 0.4 and 1.0")
        for coord in (self.widget_x, self.widget_y):
            if coord is not None and type(coord) is not int:
                raise ValueError("widget coordinates must be integers or None")


@dataclass
class CompletionHistory:
    # game id -> task id -> completed cycle keys
    completed: dict = field(default_factory=dict)
    # cycle date -> game id -> full / pending / exempt (snapshot survives edits)
    attendance: dict = field(default_factory=dict)
    # reminder HH:MM -> last calendar day checked
    reminder_days: dict = field(default_factory=dict)

    def __post_init__(self):
        for task_map in self.completed.values():
            for cycles in task_map.values():
                _strings(cycles)
        for games in self.attendance.values():
            if any(s not in ("full", "pending", "exempt") for s in games.values()):
                raise ValueError("Invalid attendance status")
        for clock, day in self.reminder_days.items():
            _clock(clock)
            datetime.strptime(day, "%Y-%m-%d")


@dataclass
class AppState:
    games: list[GameConfig] = field(default_factory=list)
    settings: AppSettings = field(default_factory=AppSettings)
    history: CompletionHistory = field(default_factory=CompletionHistory)

    def __post_init__(self):
        self.lock = RLock()
        if len({g.id for g in self.games}) != len(self.games):
            raise ValueError("Duplicate game id")

    def to_dict(self):
        with self.lock:
            return {"version": 1, **asdict(self)}

    @classmethod
    def from_dict(cls, data):
        if data["version"] != 1:
            raise ValueError("Unsupported state version")
        if not isinstance(data["games"], list):
            raise ValueError("Expected a list of games")
        games = []
        for raw in data["games"]:
            if not isinstance(raw["tasks"], list):
                raise ValueError("Expected a list of tasks")
            tasks = [TaskItem(**t) for t in raw["tasks"]]
            games.append(GameConfig(**{**raw, "tasks": tasks}))
        return cls(games, AppSettings(**data["settings"]), CompletionHistory(**data["history"]))


# Editable example schedules for local time, including personal routines for PvP titles.
_PRESETS = {
    "原神": ("04:00", ["YuanShen.exe", "GenshinImpact.exe"], "领取每日委托奖励", "完成周本"),
    "崩坏：星穹铁道": ("04:00", ["StarRail.exe"], "领取每日实训奖励", "领取每周积分奖励"),
    "绝区零": ("04:00", ["ZenlessZoneZero.exe"], "完成今日差事", "完成周常挑战"),
    "鸣潮": ("04:00", ["Client-Win64-Shipping.exe"], "领取活跃度奖励", "完成周常挑战"),
    "英雄联盟": ("00:00", ["League of Legends.exe"], "完成一局对战", "回顾本周对局"),
    "无畏契约": ("00:00", ["VALORANT-Win64-Shipping.exe"], "完成每日训练", "查看每周任务"),
    "明日方舟": ("04:00", ["Arknights.exe"], "领取日常任务奖励", "完成剿灭作战"),
}
PRESET_NAMES = tuple(_PRESETS)


def make_preset(name: str) -> GameConfig:
    reset, processes, daily, weekly = _PRESETS[name]
    return GameConfig(name, daily_reset_time=reset, weekly_reset_time=reset,
                      process_names=processes.copy(), tasks=[TaskItem(daily), TaskItem(weekly, "weekly")])


def default_state() -> AppState:
    return AppState(games=[make_preset("原神")])

