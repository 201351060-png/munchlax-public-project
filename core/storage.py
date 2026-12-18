"""Single-process JSON store. A failed load never silently replaces user data."""
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import RLock

from .models import AppState, default_state

DEFAULT_PATH = Path(__file__).resolve().parent.parent / "data" / "state.json"
INVALID = (ValueError, UnicodeError, TypeError, KeyError, AttributeError)


def _decode(raw):
    return AppState.from_dict(json.loads(raw.decode("utf-8-sig")))


def _replace(path, data):
    tmp = None
    try:
        with NamedTemporaryFile(dir=path.parent, prefix=path.name + ".", delete=False) as f:
            tmp = Path(f.name)
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


class StateStore:
    def __init__(self, path=DEFAULT_PATH):
        self.path = Path(path)
        self.backup = self.path.with_suffix(self.path.suffix + ".bak")
        self._lock = RLock()

    def load(self):
        with self._lock:
            try:
                return _decode(self.path.read_bytes())
            except FileNotFoundError:
                if not self.backup.exists():
                    return default_state()
            except INVALID:
                pass
            raw = self.backup.read_bytes()
            state = _decode(raw)
            _replace(self.path, raw)
            return state

    def save(self, state):
        with state.lock, self._lock:
            data = state.to_dict()
            AppState.from_dict(data)
            raw = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False).encode("utf-8")
            self.path.parent.mkdir(parents=True, exist_ok=True)
            try:
                previous = self.path.read_bytes()
                if previous == raw and self.backup.is_file():
                    return  # Preserve the last distinct revision across restarts.
                _decode(previous)
            except (FileNotFoundError, *INVALID):
                if not self.backup.exists():
                    _replace(self.backup, raw)
            else:
                _replace(self.backup, previous)
            _replace(self.path, raw)

