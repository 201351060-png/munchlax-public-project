"""CLI helper to push events into the running Game Daily Reminder (or directly into state.json)."""
import argparse
from datetime import datetime
import json
from pathlib import Path
import sys

from core.event_sync import DEFAULT_INBOX_PATH, merge_events, write_inbox
from core.storage import StateStore
from core.win_integration import SingleInstanceLock


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="向游戏日常提醒助手导入限时活动")
    parser.add_argument("json_file", help="包含活动列表的 UTF-8 JSON 文件路径")
    parser.add_argument(
        "--direct",
        action="store_true",
        help="强制直接写入 state.json（仅建议在程序未运行时使用）",
    )
    args = parser.parse_args(argv)

    raw = Path(args.json_file).read_bytes().decode("utf-8-sig")
    data = json.loads(raw)
    entries = data.get("events", data) if isinstance(data, dict) else data
    if not isinstance(entries, list):
        print("ERROR: JSON must be a list or an object containing an 'events' list", file=sys.stderr)
        return 2

    if not args.direct:
        # Check if an instance is running; if yes, drop into hot-reload inbox
        probe = SingleInstanceLock()
        if not probe.acquire():
            write_inbox(entries, DEFAULT_INBOX_PATH)
            print(f"QUEUED_INBOX: {len(entries)} events written to {DEFAULT_INBOX_PATH}")
            return 0
        # App is not running: safely write directly while holding lock
        try:
            store = StateStore()
            state = store.load()
            res = merge_events(state, entries, datetime.now())
            if res.changed:
                store.save(state)
            print(
                f"DIRECT_MERGED: added={res.added} updated={res.updated} "
                f"skipped={res.skipped} unmatched={list(res.unmatched_games)}"
            )
            return 0
        finally:
            probe.release()

    store = StateStore()
    state = store.load()
    res = merge_events(state, entries, datetime.now())
    if res.changed:
        store.save(state)
    print(
        f"DIRECT_MERGED: added={res.added} updated={res.updated} "
        f"skipped={res.skipped} unmatched={list(res.unmatched_games)}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
