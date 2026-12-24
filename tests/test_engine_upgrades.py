from ctypes import wintypes
from datetime import datetime, timedelta
import os
import unittest
from unittest.mock import Mock, patch

from core import cycle, event_sync, process_monitor
from core.models import AppSettings, AppState, GameConfig, TaskItem
from core.recommender import pick_top_recommendation, recommend_games
from core.reminder import build_notification


NOW = datetime(2026, 12, 24, 12)


class WindowSessionTests(unittest.TestCase):
    def setUp(self):
        self.game = GameConfig("游戏", process_names=["Game.EXE", "alt.exe"], tasks=[TaskItem("签到")])
        self.state = AppState([self.game], AppSettings(min_play_minutes=0, exit_grace_seconds=2,
                                                      exit_cooldown_minutes=0))
        self.notify = Mock()
        self.monitor = process_monitor.ProcessMonitor(self.state, self.notify)

    def snapshot(self, seconds, processes, windows):
        return self.monitor.tick_snapshot(set(processes), None if windows is None else set(windows),
                                          NOW + timedelta(seconds=seconds))

    def test_lingering_process_exits_only_once(self):
        with self.assertLogs("core.process_monitor", "INFO") as logs:
            self.snapshot(0, ["GAME.exe"], ["game.exe"])
            self.snapshot(60, ["game.exe"], [])
            self.assertEqual(self.monitor.running_game_ids, set())
            self.snapshot(61, ["game.exe"], [])
            self.notify.assert_not_called()
            self.assertEqual(self.snapshot(62, ["game.exe"], []), [(self.game.id, 1)])
            self.snapshot(70, ["game.exe"], [])
            self.snapshot(80, [], [])
            self.snapshot(90, [], [])
        self.notify.assert_called_once_with(self.game.id, 1)
        for message in ("检测到游戏启动", "游戏窗口消失", "触发退出弹窗"):
            self.assertTrue(any(message in entry for entry in logs.output))

    def test_alt_window_and_reopening_during_grace(self):
        self.snapshot(0, ["game.exe", "alt.exe"], ["game.exe", "alt.exe"])
        self.snapshot(30, ["game.exe", "alt.exe"], ["ALT.EXE"])
        self.snapshot(60, ["alt.exe"], [])
        self.snapshot(61, ["alt.exe"], ["alt.exe"])
        self.notify.assert_not_called()
        self.assertEqual(self.monitor.running_game_ids, {self.game.id})
        self.snapshot(121, ["alt.exe"], [])
        self.snapshot(123, [], [])
        self.notify.assert_called_once_with(self.game.id, 2)

    def test_reopening_after_grace_starts_fresh_even_with_same_process(self):
        self.snapshot(0, ["game.exe"], ["game.exe"])
        self.snapshot(60, ["game.exe"], [])
        self.snapshot(62, ["game.exe"], ["game.exe"])
        self.assertEqual(self.monitor.running_game_ids, {self.game.id})
        self.snapshot(92, ["game.exe"], [])
        self.snapshot(94, ["game.exe"], [])
        self.assertEqual([call.args for call in self.notify.call_args_list],
                         [(self.game.id, 1), (self.game.id, 0.5)])

    def assert_skipped_exit(self, reason):
        self.snapshot(0, ["game.exe"], ["game.exe"])
        self.snapshot(60, ["game.exe"], [])
        with self.assertLogs("core.process_monitor", "INFO") as logs:
            self.snapshot(62, ["game.exe"], [])
        self.assertIn(reason, "\n".join(logs.output))
        self.state.settings.min_play_minutes = 0
        self.state.settings.exit_cooldown_minutes = 0
        cycle.set_skipped(self.state, self.game, NOW, False)
        self.snapshot(90, ["game.exe"], [])
        self.snapshot(120, [], [])
        self.snapshot(122, [], [])
        self.notify.assert_not_called()

    def test_short_session_is_closed_even_without_notification(self):
        self.state.settings.min_play_minutes = 2
        self.assert_skipped_exit("时长不足")

    def test_skipped_game_exit_is_logged(self):
        cycle.set_skipped(self.state, self.game, NOW)
        self.assert_skipped_exit("无待办")

    def test_window_exit_within_cooldown_is_logged(self):
        self.snapshot(-100, ["game.exe"], ["game.exe"])
        self.snapshot(-40, [], [])
        self.snapshot(-38, [], [])
        self.notify.reset_mock()
        self.state.settings.exit_cooldown_minutes = 30
        self.assert_skipped_exit("冷却中")

    def test_unavailable_window_scan_does_not_convert_to_window_disappearance(self):
        self.snapshot(0, ["game.exe"], ["game.exe"])
        self.snapshot(60, ["game.exe"], None)
        self.snapshot(90, ["game.exe"], None)
        self.assertEqual(self.monitor.running_game_ids, {self.game.id})
        self.notify.assert_not_called()
        self.snapshot(120, [], None)
        self.snapshot(122, [], None)
        self.notify.assert_called_once_with(self.game.id, 2)

    def test_never_seen_window_preserves_process_only_tracking(self):
        self.snapshot(0, ["game.exe"], [])
        self.snapshot(30, ["game.exe"], [])
        self.snapshot(60, [], [])
        self.snapshot(62, [], [])
        self.notify.assert_called_once_with(self.game.id, 1)

    def test_zero_grace_closes_on_first_absent_window(self):
        self.state.settings.exit_grace_seconds = 0
        self.snapshot(0, ["game.exe"], ["game.exe"])
        self.snapshot(60, ["game.exe"], [])
        self.notify.assert_called_once_with(self.game.id, 1)

    def test_process_only_restart_after_grace_can_exit_again(self):
        for seconds, names in [(0, {"game.exe"}), (60, set()), (62, {"game.exe"}),
                               (122, set()), (124, set())]:
            self.monitor.tick(names, NOW + timedelta(seconds=seconds))
        self.assertEqual([call.args for call in self.notify.call_args_list],
                         [(self.game.id, 1), (self.game.id, 1)])


@unittest.skipUnless(os.name == "nt", "Windows adapter")
class WindowsSnapshotTests(unittest.TestCase):
    def test_toolhelp_maps_current_pid_without_psutil(self):
        with patch.object(process_monitor, "psutil") as psutil:
            processes = process_monitor._snapshot_processes()
            names = process_monitor.scan_process_names()
        self.assertIn(processes[os.getpid()], names)
        psutil.process_iter.assert_not_called()

    def test_native_window_enumeration_uses_process_snapshot(self):
        processes = process_monitor._snapshot_processes()
        windows = process_monitor._window_process_names(processes)
        self.assertLessEqual(windows, set(processes.values()))

    def test_empty_desktop_ignores_error_left_by_toolhelp(self):
        api = Mock()
        api.EnumWindows.return_value = 0
        with patch.object(process_monitor.C, "WinDLL", return_value=api):
            process_monitor.C.set_last_error(18)
            self.assertEqual(process_monitor._window_process_names({7: "game.exe"}), set())

    def test_worker_uses_window_snapshots_with_lingering_process(self):
        game = GameConfig("游戏", process_names=["game.exe"], tasks=[TaskItem("签到")])
        state = AppState([game], AppSettings(min_play_minutes=1, exit_grace_seconds=2))
        callback = Mock()
        monitor = process_monitor.ProcessMonitor(state, callback)
        processes = {7: "game.exe"}

        def wait(_):
            if scan.call_count == 4:
                monitor._stop.set()

        with patch.object(process_monitor, "_snapshot_processes", return_value=processes) as scan, patch.object(
            process_monitor, "_window_process_names", side_effect=[{"game.exe"}, set(), set(), set()]
        ) as windows, patch.object(process_monitor, "monotonic", side_effect=[0, 60, 62, 63]), patch.object(
            monitor._stop, "wait", side_effect=wait
        ):
            monitor._run()
        self.assertEqual(windows.call_count, 4)
        self.assertTrue(all(call.args == (processes,) for call in windows.call_args_list))
        callback.assert_called_once_with(game.id, 1)

    def test_window_adapter_includes_visible_and_minimized_windows(self):
        api = Mock()
        api.EnumWindows.side_effect = lambda cb, arg: all(cb(hwnd, arg) for hwnd in range(1, 7))

        def lookup_pid(hwnd, pointer):
            pointer._obj.value = hwnd * 10
            return 1 if hwnd != 6 else 0

        api.GetWindowThreadProcessId.side_effect = lookup_pid
        api.IsWindowVisible.side_effect = lambda hwnd: hwnd in (1, 4, 5, 6, 7)
        api.IsIconic.side_effect = lambda hwnd: hwnd == 2
        api.GetWindowLongW.side_effect = lambda hwnd, index: 0x80 if hwnd == 4 else 0

        def fake_rect(hwnd, pointer):
            if hwnd == 7:  # 1x1 invisible/ghost helper window
                pointer._obj.left, pointer._obj.top, pointer._obj.right, pointer._obj.bottom = 0, 0, 1, 1
            else:
                pointer._obj.left, pointer._obj.top, pointer._obj.right, pointer._obj.bottom = 0, 0, 1280, 720
            return 1

        api.GetWindowRect.side_effect = fake_rect
        api.EnumWindows.side_effect = lambda cb, arg: all(cb(hwnd, arg) for hwnd in range(1, 8))
        processes = {10: "visible.exe", 20: "minimized.exe", 30: "hidden.exe",
                     40: "tool.exe", 60: "stale.exe", 70: "ghost.exe"}
        with patch.object(process_monitor.C, "WinDLL", return_value=api):
            names = process_monitor._window_process_names(processes)
        self.assertEqual(names, {"visible.exe", "minimized.exe"})
        self.assertEqual(api.GetWindowThreadProcessId.restype, wintypes.DWORD)

    def test_window_error_is_indeterminate_and_keeps_process_snapshot(self):
        with patch.object(process_monitor, "_snapshot_processes", return_value={7: "game.exe"}), patch.object(
            process_monitor, "_window_process_names", side_effect=OSError("EnumWindows failed")
        ), self.assertLogs("core.process_monitor", "WARNING"):
            self.assertEqual(process_monitor._scan_snapshot(), ({"game.exe"}, None))


class StoryTests(unittest.TestCase):
    def test_cycle_deadline_completion_and_serialization(self):
        deadline = NOW + timedelta(days=3)
        story = TaskItem("版本主线", "story", deadline.isoformat())
        game = GameConfig("游戏", tasks=[story, TaskItem("无期限主线", "story")])
        state = AppState([game])
        self.assertEqual(cycle.pending_counts(state, NOW), {"daily": 0, "weekly": 0, "event": 0, "story": 2})
        self.assertEqual(cycle.task_cycle_key(game, story, NOW), "story")
        self.assertIsNone(cycle.deadline_status(game, story, NOW - timedelta(seconds=1)))
        self.assertEqual(cycle.deadline_status(game, story, NOW), "soon")
        self.assertEqual(cycle.deadline_status(game, story, deadline - timedelta(seconds=1)), "soon")
        self.assertEqual(cycle.deadline_status(game, story, deadline), "expired")
        self.assertIsNone(cycle.deadline_status(game, game.tasks[1], deadline))
        cycle.set_completed(state, game, story, NOW)
        restored = AppState.from_dict(state.to_dict())
        game = restored.games[0]
        self.assertTrue(cycle.is_completed(restored, game, game.tasks[0], NOW + timedelta(days=10)))
        self.assertEqual(game.tasks[0].deadline, deadline.isoformat())
        for invalid in ("2026-12-28", "2026-12-28T04:00+08:00", "2026-02-30T04:00"):
            with self.subTest(deadline=invalid), self.assertRaises(ValueError):
                TaskItem("版本主线", "story", invalid)

    def test_sync_dedup_update_and_completed_story(self):
        game = GameConfig("鸣潮", tasks=[TaskItem("第一章", "event")])
        state = AppState([game])
        entries = [
            {"game": "wuwa", "name": "第一章", "type": " STORY "},
            {"game": "鸣潮", "name": "第一章", "type": "story", "deadline": "2026-12-29 04:00"},
            {"game": "鸣潮", "name": "旧主线", "type": "story", "deadline": "2026-12-23"},
            {"game": "鸣潮", "name": "错误日期", "type": "story", "deadline": "2026-02-30"},
        ]
        result = event_sync.merge_events(state, entries, NOW)
        self.assertEqual((result.added, result.updated, result.skipped), (1, 1, 2))
        _, story = game.tasks
        self.assertEqual(story.deadline, "2026-12-29T04:00")
        cycle.set_completed(state, game, story, NOW)
        entries[1]["deadline"] = "2026-12-30"
        self.assertFalse(event_sync.merge_events(state, entries, NOW).changed)
        self.assertEqual(story.deadline, "2026-12-29T04:00")

    def test_story_reminder_only_automatic_when_soon(self):
        game = GameConfig("游戏", tasks=[TaskItem(name, "story", deadline) for name, deadline in (
            ("临期主线", "2026-12-27T12:00"), ("远期主线", "2026-12-31T12:00"),
            ("无期限主线", None), ("旧主线", NOW.isoformat()),
        )])
        state = AppState([game])
        automatic = build_notification(state, NOW)[1]
        self.assertIn("临期主线（主线·将截止）", automatic)
        for name in ("远期主线", "无期限主线", "旧主线"):
            self.assertNotIn(name, automatic)
        manual = build_notification(state, NOW, manual=True)[1]
        self.assertIn("远期主线（主线）", manual)
        self.assertIn("无期限主线（主线）", manual)
        self.assertIn("旧主线（主线·已过期）", manual)
        cycle.set_completed(state, game, game.tasks[0], NOW)
        self.assertIsNone(build_notification(state, NOW))


class RecommendationTests(unittest.TestCase):
    def test_empty_and_completed_or_expired_only_are_clear(self):
        self.assertEqual(recommend_games(AppState(), NOW), [])
        self.assertIsNone(pick_top_recommendation(AppState(), NOW))

        done = TaskItem("已完成日常")
        game = GameConfig("游戏", tasks=[done, TaskItem("旧活动", "event", NOW.isoformat()),
                                      TaskItem("旧主线", "story", NOW.isoformat())])
        state = AppState([game])
        cycle.set_completed(state, game, done, NOW)
        row, = recommend_games(state, NOW)
        self.assertEqual((row.score, row.level, row.reasons), (0, "clear", ()))
        self.assertEqual(row.counts, {"daily": 0, "weekly": 0, "event": 0, "story": 0})
        self.assertIsNone(row.nearest_deadline_hours)
        self.assertIsNone(pick_top_recommendation(state, NOW))

    def test_disables_and_leave_use_the_games_reset(self):
        disabled = GameConfig("禁用", enabled=False, tasks=[TaskItem("签到")])
        skipped = GameConfig("请假", daily_reset_time="13:00", tasks=[TaskItem("签到")])
        active = GameConfig("在线", tasks=[TaskItem("主线", "story")])
        state = AppState([disabled, skipped, active])
        cycle.set_skipped(state, skipped, NOW)
        self.assertEqual([row.game_id for row in recommend_games(state, NOW)], [active.id])
        self.assertEqual({row.game_id for row in recommend_games(state, NOW + timedelta(hours=1))},
                         {active.id, skipped.id})

    def test_event_and_story_deadline_weights_at_all_boundaries(self):
        for kind in ("event", "story"):
            scores = []
            for hours in (24, 72, 168):
                with self.subTest(kind=kind, hours=hours):
                    deadline = NOW + timedelta(hours=hours)
                    game = GameConfig("游戏", tasks=[TaskItem("待办", kind, deadline.isoformat())])
                    state = AppState([game])
                    edge = pick_top_recommendation(state, NOW)
                    outside = pick_top_recommendation(state, NOW - timedelta(seconds=1))
                    self.assertEqual(edge.nearest_deadline_hours, hours)
                    self.assertGreater(edge.score, outside.score)
                    if hours == 24:
                        self.assertEqual(edge.level, "urgent")
                    scores.append(edge.score)
            self.assertGreater(scores[0], scores[1])
            self.assertGreater(scores[1], scores[2])

    def test_weekly_weights_use_weekday_and_time_edges(self):
        for hours in (24, 48, 96):
            with self.subTest(hours=hours):
                reset = NOW + timedelta(hours=hours)
                game = GameConfig("自定义周常", weekly_reset_weekday=reset.isoweekday(),
                                  weekly_reset_time=reset.strftime("%H:%M"), tasks=[TaskItem("周本", "weekly")])
                state = AppState([game])
                edge = pick_top_recommendation(state, NOW)
                outside = pick_top_recommendation(state, NOW - timedelta(seconds=1))
                self.assertGreater(edge.score, outside.score)
                self.assertEqual(edge.nearest_deadline_hours, hours)
                self.assertIn("周常", edge.reasons[0])
                self.assertEqual(pick_top_recommendation(state, reset).nearest_deadline_hours, 168)

    def test_daily_weights_use_refresh_and_grow_with_pending_count(self):
        for reset, hours in [("14:00", 2), ("18:00", 6), ("00:00", 12)]:
            with self.subTest(hours=hours):
                game = GameConfig("自定义日常", daily_reset_time=reset, tasks=[TaskItem("签到")])
                state = AppState([game])
                edge = pick_top_recommendation(state, NOW)
                outside = pick_top_recommendation(state, NOW - timedelta(seconds=1))
                self.assertGreater(edge.score, outside.score)
                self.assertEqual(edge.nearest_deadline_hours, hours)
                game.tasks.append(TaskItem("副本"))
                both = pick_top_recommendation(state, NOW)
                self.assertGreater(both.score, edge.score)
                self.assertIn("2 项日常", both.reasons[0])
                cycle.set_completed(state, game, game.tasks[0], NOW)
                self.assertEqual(pick_top_recommendation(state, NOW).score, edge.score)

    def test_combined_ranking_filters_old_items_and_leaves_state_untouched(self):
        primary = GameConfig("临期活动", tasks=[TaskItem("活动", "event", (NOW + timedelta(hours=20)).isoformat())])
        mixed = GameConfig("混合待办", tasks=[TaskItem("旧活动", "event", NOW.isoformat()),
                                              TaskItem("无期限主线", "story"), TaskItem("签到"),
                                              TaskItem("周本", "weekly")])
        state = AppState([mixed, primary])
        before = state.to_dict()
        top, other = recommend_games(state, NOW)
        self.assertEqual(pick_top_recommendation(state, NOW), top)
        self.assertEqual(top.game_id, primary.id)
        self.assertEqual(other.counts, {"daily": 1, "weekly": 1, "event": 0, "story": 1})
        for label in ("主线", "日常", "周常"):
            self.assertTrue(any(label in reason for reason in other.reasons))
        self.assertEqual(state.to_dict(), before)
        self.assertEqual(other.nearest_deadline_hours, 16)

    def test_deterministic_ties_by_deadline_then_name_and_id(self):
        games = [GameConfig(name, id=gid, tasks=[TaskItem("主线", "story", (NOW + timedelta(hours=hours)).isoformat())])
                 for name, gid, hours in [("Z", "a", 1), ("A", "c", 2), ("A", "b", 2), ("B", "d", 2)]]
        state = AppState(games)
        self.assertEqual([row.game_id for row in recommend_games(state, NOW)], ["a", "b", "c", "d"])
        state.games.reverse()
        self.assertEqual([row.game_id for row in recommend_games(state, NOW)], ["a", "b", "c", "d"])

    def test_open_ended_story_produces_normal_recommendation_without_deadline(self):
        state = AppState([GameConfig("游戏", tasks=[TaskItem("版本主线", "story")])])
        row = pick_top_recommendation(state, NOW)
        self.assertEqual(row.level, "normal")
        self.assertEqual(row.reasons, ("1 项主线待完成",))
        self.assertIsNone(row.nearest_deadline_hours)
