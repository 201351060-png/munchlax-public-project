import ctypes
from datetime import date, datetime, timedelta
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from core import cycle
from core.models import AppState, GameConfig, TaskItem, PRESET_NAMES, make_preset
from core.process_monitor import ProcessMonitor, scan_process_names
from core.reminder import ReminderScheduler, build_notification
from core.storage import StateStore

T = datetime.fromisoformat
BASE = T("2026-12-16T21:00")


class Fixture(unittest.TestCase):
    def setUp(self):
        self.daily = TaskItem("签到")
        self.weekly = TaskItem("周本", "weekly")
        self.event = TaskItem("活动", "event", "2026-12-19T21:00")
        self.g = GameConfig("游戏", process_names=["Game.EXE", "Alternate.exe"],
                            tasks=[self.daily, self.weekly, self.event])
        self.s = AppState([self.g])

    def done(self, task, now=BASE, value=True):
        cycle.set_completed(self.s, self.g, task, now, value)


class CycleTests(Fixture):
    def test_daily_at_reset_across_year(self):
        for clock, expected, countdown in [("03:59", "2026-12-31", "0小时01分"),
                                            ("04:00", "2027-01-01", "24小时00分"),
                                            ("04:01", "2027-01-01", "23小时59分")]:
            with self.subTest(clock=clock):
                now = T("2027-01-01T" + clock)
                self.assertEqual(cycle.daily_cycle_key(self.g, now), expected)
                self.assertEqual(cycle.daily_countdown(self.g, now), countdown)

    def test_monday_reset_across_year(self):
        for minute, key, hours in [("03:59", "2026-12-28", 1/60),
                                    ("04:00", "2027-01-04", 168),
                                    ("04:01", "2027-01-04", 168-1/60)]:
            now = T("2027-01-04T" + minute)
            self.assertEqual(cycle.weekly_cycle_key(self.g, now), key)
            self.assertAlmostEqual(cycle.weekly_remaining_hours(self.g, now), hours)

    def test_independent_weekly_reset(self):
        self.g.weekly_reset_weekday = 7
        self.g.weekly_reset_time = "19:30"
        now = T("2027-01-03T19:29:59")
        self.assertEqual(cycle.daily_cycle_key(self.g, now), "2027-01-03")
        self.assertEqual(cycle.weekly_cycle_key(self.g, now), "2026-12-27")
        self.assertEqual(cycle.weekly_cycle_key(self.g, now + timedelta(seconds=1)), "2027-01-03")

    def test_task_reset_scopes_and_undo(self):
        for task in self.g.tasks:
            self.done(task)
        at = lambda t: [cycle.is_completed(self.s, self.g, task, T(t)) for task in self.g.tasks]
        self.assertEqual(at("2026-12-17T04:00"), [False, True, True])
        self.assertEqual(at("2026-12-21T04:00"), [False, False, True])
        self.done(self.event, value=False)
        self.assertFalse(cycle.is_completed(self.s, self.g, self.event, BASE))

    def test_deadline_exact_edges(self):
        week_edge = T("2026-12-19T04:00")
        for task, edge in [(self.weekly, week_edge), (self.event, BASE)]:
            self.assertIsNone(cycle.deadline_status(self.g, task, edge - timedelta(seconds=1)))
            self.assertEqual(cycle.deadline_status(self.g, task, edge), "soon")
        self.assertEqual(cycle.deadline_status(self.g, self.event, BASE + timedelta(days=3)), "expired")

    def test_counts_and_leave_end(self):
        cycle.set_skipped(self.s, self.g, BASE)
        self.assertEqual(sum(cycle.pending_counts(self.s, T("2026-12-17T03:59")).values()), 0)
        self.assertEqual(cycle.pending_counts(self.s, T("2026-12-17T04:00")),
                         {"daily": 1, "weekly": 1, "event": 1, "story": 0})
        self.g.enabled = False
        self.assertEqual(sum(cycle.pending_counts(self.s, BASE + timedelta(days=1)).values()), 0)

    def test_streak_rollover_and_task_edit(self):
        first = T("2026-12-31T23:00")
        self.done(self.daily, first)
        self.done(self.daily, T("2027-01-02T03:59"))
        self.g.tasks.append(TaskItem("新任务"))
        cycle.record_attendance(self.s, T("2027-01-02T04:00"))
        self.assertTrue(cycle.is_full_attendance(self.s, date(2027, 1, 1)))
        self.assertEqual(cycle.streak(self.s, date(2027, 1, 2)), 2)
        self.assertEqual(cycle.streak(self.s, date(2027, 1, 3)), 0)

    def test_partial_and_all_leave(self):
        second = make_preset("原神")
        self.s.games.append(second)
        self.done(self.daily)
        self.assertFalse(cycle.is_full_attendance(self.s, BASE.date()))
        cycle.set_skipped(self.s, second, BASE)
        self.assertTrue(cycle.is_full_attendance(self.s, BASE.date()))
        cycle.set_skipped(self.s, self.g, BASE)
        self.assertFalse(cycle.is_full_attendance(self.s, BASE.date()))

    def test_later_reset_and_deleted_game(self):
        later = GameConfig("晚刷新", daily_reset_time="12:00", tasks=[TaskItem("签到")])
        self.s.games.append(later)
        early = BASE.replace(hour=8)
        self.done(self.daily, early)
        self.assertFalse(cycle.is_full_attendance(self.s, early.date()))
        self.s.games.remove(later)
        cycle.record_attendance(self.s, early)
        self.assertTrue(cycle.is_full_attendance(self.s, early.date()))

    def test_delete_last_game_clears_today_keeps_history(self):
        yesterday = BASE - timedelta(days=1)
        self.done(self.daily, yesterday)
        self.done(self.daily, BASE)
        self.assertTrue(cycle.is_full_attendance(self.s, yesterday.date()))
        self.assertTrue(cycle.is_full_attendance(self.s, BASE.date()))
        removed = self.s.games.pop()
        cycle.cleanup_removed_game_attendance(self.s, removed, BASE)
        cycle.record_attendance(self.s, BASE)
        self.assertFalse(cycle.is_full_attendance(self.s, BASE.date()))
        self.assertTrue(cycle.is_full_attendance(self.s, yesterday.date()))


class StorageTests(Fixture):
    def setUp(self):
        super().setUp()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = StateStore(Path(tmp.name) / "nested" / "state.json")

    def test_first_run_and_independent_presets(self):
        self.assertTrue(self.store.load().games)
        for name in PRESET_NAMES:
            a, b = make_preset(name), make_preset(name)
            self.assertNotEqual(a.id, b.id)
            a.process_names.clear()
            self.assertTrue(b.process_names)
            self.assertNotEqual(a.tasks[0].id, b.tasks[0].id)

    def test_unchanged_save_preserves_distinct_backup(self):
        self.store.save(self.s)
        old = self.store.path.read_bytes()
        self.done(self.daily)
        self.store.save(self.s)
        with patch("core.storage._replace") as replace:
            self.store.save(self.s)
            replace.assert_not_called()
        self.assertEqual(self.store.backup.read_bytes(), old)

    def test_full_roundtrip(self):
        self.done(self.event)
        cycle.set_skipped(self.s, self.g, BASE)
        ReminderScheduler(self.s, Mock()).check(BASE)
        self.store.save(self.s)
        self.assertEqual(self.store.load().to_dict(), self.s.to_dict())

    def test_corrupt_primary_restores_last_good_commit(self):
        self.store.save(self.s)
        original = self.store.path.read_bytes()
        self.done(self.daily)
        self.store.save(self.s)
        self.assertEqual(self.store.backup.read_bytes(), original)
        self.store.path.write_text('{"games":[]}', encoding="utf-8")
        self.assertEqual(self.store.load().to_dict(), json.loads(original))
        self.assertEqual(self.store.path.read_bytes(), original)

    def test_missing_primary_and_double_corruption(self):
        self.store.save(self.s)
        self.store.path.unlink()
        self.assertEqual(self.store.load().to_dict(), self.s.to_dict())
        self.store.path.write_bytes(b"bad")
        self.store.backup.write_bytes(b"bad")
        with self.assertRaises(ValueError):
            self.store.load()
        self.assertEqual(self.store.path.read_bytes(), b"bad")

    def test_interrupted_commit_keeps_primary_and_cleans_temporary(self):
        self.store.save(self.s)
        old = self.store.path.read_bytes()
        replace = os.replace

        def fail_primary(src, dst):
            if dst == self.store.path:
                raise OSError("simulated commit failure")
            replace(src, dst)

        self.done(self.daily)
        with patch("core.storage.os.replace", side_effect=fail_primary), self.assertRaises(OSError):
            self.store.save(self.s)
        self.assertEqual(self.store.path.read_bytes(), old)
        self.assertEqual(set(self.store.path.parent.iterdir()), {self.store.path, self.store.backup})

    def test_invalid_edit_preserves_saved_state(self):
        self.store.save(self.s)
        self.g.daily_reset_time = "24:00"
        with self.assertRaises(ValueError):
            self.store.save(self.s)
        self.assertEqual(self.store.load().games[0].daily_reset_time, "04:00")


class MonitorTests(Fixture):
    def setUp(self):
        super().setUp()
        self.cb = Mock()
        self.m = ProcessMonitor(self.s, self.cb)

    def tick(self, seconds, *names):
        return self.m.tick(set(names), BASE + timedelta(seconds=seconds))

    def exit(self, seconds=600):
        self.tick(0, "GAME.exe")
        self.tick(seconds)
        self.tick(seconds + 20)

    def test_fast_exit_and_idle_polling(self):
        self.s.settings.exit_grace_seconds = 2
        self.assertEqual(self.m._poll_interval(), 5)
        self.tick(0, "game.exe")
        self.assertEqual(self.m._poll_interval(), 1)
        self.tick(600)
        self.assertEqual(self.m._poll_interval(), 1)
        self.tick(601)
        self.cb.assert_not_called()
        self.tick(602)
        self.cb.assert_called_once_with(self.g.id, 10)
        self.assertEqual(self.m._poll_interval(), 5)

    def test_fast_exit_reconnect(self):
        self.s.settings.exit_grace_seconds = 2
        self.tick(0, "game.exe")
        self.tick(600)
        self.tick(601, "game.exe")
        self.tick(602, "game.exe")
        self.cb.assert_not_called()

    def test_short_play(self):
        self.exit(599)
        self.cb.assert_not_called()

    def test_exact_threshold_once(self):
        self.exit()
        self.tick(650)
        self.cb.assert_called_once_with(self.g.id, 10)

    def test_reconnect_and_indicator(self):
        self.tick(0, "game.exe")
        self.assertEqual(self.m.running_game_ids, {self.g.id})
        self.tick(600)
        self.assertFalse(self.m.running_game_ids)
        self.tick(619, "ALTERNATE.EXE")
        self.cb.assert_not_called()
        self.tick(679)
        self.tick(699)
        self.cb.assert_called_once_with(self.g.id, 11)

    def test_restart_after_grace(self):
        self.tick(0, "game.exe")
        self.tick(600)
        self.tick(625, "game.exe")
        self.cb.assert_called_once_with(self.g.id, 10)
        self.assertTrue(self.m.running_game_ids)

    def test_cooldown(self):
        self.exit()
        self.tick(630, "game.exe")
        self.tick(1230)
        self.tick(1250)
        self.cb.assert_called_once()
        self.tick(3000, "game.exe")
        self.tick(3600)
        self.tick(3620)
        self.assertEqual(self.cb.call_count, 2)

    def test_completed_or_skipped(self):
        for task in self.g.tasks:
            self.done(task)
        self.exit()
        self.done(self.daily, value=False)
        cycle.set_skipped(self.s, self.g, BASE)
        self.tick(700, "game.exe")
        self.tick(1300)
        self.tick(1320)
        self.cb.assert_not_called()

    def test_disable_mid_session(self):
        self.tick(0, "game.exe")
        self.g.enabled = False
        self.tick(610)
        self.g.enabled = True
        self.tick(640)
        self.cb.assert_not_called()

    def test_psutil_name_only_and_errors(self):
        class Denied(Exception):
            pass

        class Gone(Exception):
            pass

        class Proc:
            def __init__(self, result):
                self.result = result

            def name(self):
                if isinstance(self.result, Exception):
                    raise self.result
                return self.result

        backend = Mock(AccessDenied=Denied, NoSuchProcess=Gone)
        backend.process_iter.return_value = [Proc(Denied()), Proc(Gone()), Proc("game.exe")]
        with patch("core.process_monitor._IS_WINDOWS", False), patch("core.process_monitor.psutil", backend):
            self.assertEqual(scan_process_names(), {"game.exe"})

    def test_worker_shutdown(self):
        scanned = threading.Event()
        with patch("core.process_monitor._scan_snapshot", side_effect=lambda: scanned.set() or (set(), None)):
            self.m.start()
            self.m.start()
            try:
                self.assertTrue(scanned.wait(2))
            finally:
                self.m.stop()
        self.assertFalse(self.m.running_game_ids)


class ReminderTests(Fixture):
    def setUp(self):
        super().setUp()
        self.cb = Mock()
        self.r = ReminderScheduler(self.s, self.cb)

    def test_slots_and_restart_deduplication(self):
        self.assertIsNone(self.r.check(BASE - timedelta(minutes=1)))
        title, body = self.r.check(BASE)
        self.assertIn("签到", body)
        self.assertIn("活动", body)
        self.assertNotIn("周本", body)
        new = ReminderScheduler(AppState.from_dict(self.s.to_dict()), self.cb)
        self.assertIsNone(new.check(BASE + timedelta(seconds=59)))
        self.assertTrue(new.check(BASE + timedelta(hours=2)))
        self.assertTrue(new.check(BASE + timedelta(days=1)))
        self.assertEqual(self.cb.call_count, 3)

    def test_manual_includes_future_items(self):
        self.done(self.daily)
        self.event.deadline = "2027-04-01T00:00"
        body = self.r.check(BASE, manual=True)[1]
        self.assertIn("周本（周常）", body)
        self.assertIn("活动（活动）", body)
        self.assertFalse(self.s.history.reminder_days)

    def test_expired_only_silent_at_night(self):
        self.done(self.daily)
        self.event.deadline = BASE.isoformat()
        self.assertIsNone(self.r.check(BASE))

    def test_long_notification_summary(self):
        self.daily.name = "🎮" * 150
        self.s.games.append(GameConfig("第二款", tasks=[TaskItem("签到")]))
        body = self.r.check(BASE)[1]
        self.assertLessEqual(len(body.encode("utf-16-le")), 510)
        self.assertIn("第二款", body)
        self.assertIn("3 项提醒", body)

    def test_manual_and_expired(self):
        notice = self.r.check(BASE + timedelta(days=3), manual=True)
        self.assertIn("已过期", notice[1])
        self.assertIn("周本", notice[1])
        self.assertFalse(self.s.history.reminder_days)

    def test_silent_far_future_then_all_complete(self):
        self.done(self.daily)
        self.event.deadline = "2027-04-01T00:00"
        self.assertIsNone(self.r.check(BASE))
        for task in self.g.tasks:
            self.done(task)
        self.assertIsNone(self.r.check(BASE + timedelta(hours=2)))
        self.cb.assert_not_called()

    def test_leave_and_disabled(self):
        cycle.set_skipped(self.s, self.g, BASE)
        self.assertIsNone(self.r.check(BASE))
        self.g.enabled = False
        self.assertIsNone(self.r.check(BASE + timedelta(days=1)))
        self.cb.assert_not_called()

    def test_midnight_rollover_grace_window_and_dedup(self):
        self.s.settings.reminder_times = ["23:55"]
        # 23:55 slot should fire at 00:04 the next calendar day (9 min after slot)
        notice = self.r.check(T("2026-12-17T00:04"))
        self.assertIsNotNone(notice)
        self.assertIn("签到", notice[1])
        # Reloaded scheduler should deduplicate using the slot's own date (2026-12-16)
        reloaded = ReminderScheduler(AppState.from_dict(self.s.to_dict()), self.cb)
        self.assertIsNone(reloaded.check(T("2026-12-17T00:05")))
        # Past 15-minute window (00:10) should not fire even on a fresh state
        fresh_state = AppState([self.g])
        fresh_state.settings.reminder_times = ["23:55"]
        self.assertIsNone(ReminderScheduler(fresh_state, Mock()).check(T("2026-12-17T00:10")))
        # Next night 23:55 should fire again
        self.assertIsNotNone(reloaded.check(T("2026-12-17T23:55")))

    def test_overlapping_slots_merge_once(self):
        self.s.settings.reminder_times = ["21:00", "21:05"]
        notice = self.r.check(T("2026-12-16T21:06"))
        self.assertIsNotNone(notice)
        self.assertEqual(self.cb.call_count, 1)
        # Both slots consumed for the day, so 21:07 does not notify again
        self.assertIsNone(self.r.check(T("2026-12-16T21:07")))

    def test_open_ended_event_notifies_until_completed(self):
        self.done(self.daily)
        self.event.deadline = "2027-04-01T00:00"
        open_ev = TaskItem("版本主线活动", "event", None)
        self.g.tasks.append(open_ev)
        notice = self.r.check(BASE)
        self.assertIsNotNone(notice)
        self.assertIn("版本主线活动（活动）", notice[1])
        self.done(open_ev)
        self.assertIsNone(self.r.check(BASE + timedelta(hours=2)))


@unittest.skipUnless(os.name == "nt", "Windows adapter")
class WindowsTests(unittest.TestCase):
    def test_mutex_collision_release_and_reacquire(self):
        from core.win_integration import SingleInstanceLock
        name = "Local\\ReminderTest" + uuid4().hex
        other = SingleInstanceLock(name)
        with SingleInstanceLock(name):
            self.assertFalse(other.acquire())
            with self.assertRaises(FileExistsError):
                with other:
                    pass
        with other:
            self.assertTrue(other.acquire())
        other.release()

    def test_native_scan(self):
        from core.process_monitor import _snapshot_names
        self.assertIn("python.exe", {s.lower() for s in _snapshot_names()})

    def test_tray_window_icon_and_teardown(self):
        from core import win_integration as win
        # Sandbox may have no Explorer notification area. Exercise a real HWND,
        # message loop and HICONs, substituting only the Explorer boundary.
        flags = []
        icons = []

        def shell_call(action, pointer):
            data = ctypes.cast(pointer, ctypes.POINTER(win._NotifyData)).contents
            flags.append((action, data.flags))
            if data.icon:
                icons.append(data.icon)
            return True

        with patch.object(win, "find_window", return_value=1), patch.object(
                win, "notify", side_effect=shell_call), patch.object(
                win, "destroy_icon", wraps=win.destroy_icon) as release:
            tray = win.TrayIcon(Mock())
            tray.start()
            try:
                tray.update(99, "未完成")
                tray.show_notification("提醒", "正文")
            finally:
                tray.stop()
            self.assertEqual(flags, [(0, 7), (1, 7), (1, 16), (2, 0)])
            self.assertEqual([args.args[0] for args in release.call_args_list], icons)

    def test_autostart_custom_command(self):
        from core import win_integration as win
        with patch.object(win.winreg, "CreateKeyEx") as create, patch.object(
                win.winreg, "SetValueEx") as write, patch.object(win.winreg, "DeleteValue") as delete:
            key = create.return_value.__enter__.return_value
            win.set_autostart(True, "custom command")
            write.assert_called_once_with(key, win.APP_NAME, 0, win.winreg.REG_SZ, "custom command")
            win.set_autostart(False)
            delete.assert_called_once_with(key, win.APP_NAME)

    def test_tray_double_click_coalesced_to_single_open(self):
        from core import win_integration as win
        opened = []
        tray = win.TrayIcon(lambda act: opened.append(act))
        # Simulate standard Windows double-click sequence: LBUTTONUP + LBUTTONDBLCLK + LBUTTONUP
        tray._proc(0, 0x8001, 0, 0x202)
        tray._proc(0, 0x8001, 0, 0x203)
        tray._proc(0, 0x8001, 0, 0x202)
        self.assertEqual(opened, ["open"])


class EventSyncTests(unittest.TestCase):
    def test_merge_dedup_alias_and_inbox_consume(self):
        from core import event_sync

        g1 = GameConfig("胜利女神：NIKKE", tasks=[TaskItem("日常", "daily")])
        g2 = GameConfig("鸣潮", tasks=[TaskItem("日常", "daily")])
        state = AppState([g1, g2])
        now = T("2026-12-16T15:00")

        with tempfile.TemporaryDirectory() as tmp:
            inbox = Path(tmp) / "inbox_events.json"
            event_sync.write_inbox(
                [
                    {"game": "胜利女神：新的希望", "name": "圣诞大型活动", "deadline": "2026-12-25 04:00"},
                    {"game": "wuwa", "name": "版本签到活动", "deadline": "2026-12-20"},
                    {"game": "鸣潮", "name": "已过期旧活动", "deadline": "2026-12-10 04:00"},
                    {"game": "不存在的游戏", "name": "测试活动", "deadline": "2026-12-25"},
                ],
                inbox,
            )
            res = event_sync.consume_inbox(state, now, inbox)
            self.assertFalse(inbox.exists())
            self.assertEqual(res.added, 2)
            self.assertEqual(res.updated, 0)
            self.assertEqual(res.unmatched_games, ("不存在的游戏",))
            nikke_ev = next(t for t in g1.tasks if t.type == "event")
            self.assertEqual(nikke_ev.deadline, "2026-12-25T04:00")

            # Mark NIKKE event done; re-importing with a new deadline must NOT reset or duplicate it
            cycle.set_completed(state, g1, nikke_ev, now, done=True)
            res2 = event_sync.merge_events(
                state,
                [
                    {"game": "NIKKE", "name": "圣诞大型活动", "deadline": "2026-12-28 04:00"},
                    {"game": "鸣潮", "name": "版本签到活动", "deadline": "2026-12-22 04:00"},
                ],
                now,
            )
            self.assertEqual(res2.added, 0)
            self.assertEqual(res2.updated, 1)
            self.assertTrue(cycle.is_completed(state, g1, nikke_ev, now))
            wuwa_ev = next(t for t in g2.tasks if t.type == "event")
            self.assertEqual(wuwa_ev.deadline, "2026-12-22T04:00")


if __name__ == "__main__":
    unittest.main()

