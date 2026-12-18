"""Coordinator regression tests covering popup cycle checks, rollback, and shutdown races."""
from datetime import datetime
from pathlib import Path
from queue import SimpleQueue
import tempfile
import unittest
from unittest.mock import Mock, patch

import app as app_mod
from core import cycle
from core.models import AppSettings, AppState, GameConfig, TaskItem
from core.storage import StateStore

T = datetime.fromisoformat


class AppCoordinatorTests(unittest.TestCase):
    def _make_stub_app(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = StateStore(Path(tmp.name) / "state.json")
        daily = TaskItem("每日签到", "daily")
        weekly = TaskItem("周常副本", "weekly")
        game = GameConfig("测试游戏", daily_reset_time="04:00", tasks=[daily, weekly])
        state = AppState([game])
        store.save(state)

        stub = object.__new__(app_mod.GameReminderApp)
        stub.store = store
        stub.state = state
        stub.events = SimpleQueue()
        stub._active_popups = {}
        stub._closing = False
        stub._jobs = {}
        stub._save_job = None
        stub._save_failed = False
        stub._dirty_save = False
        stub.root = Mock()
        stub.tray = Mock()
        stub.monitor = Mock(running_game_ids=frozenset())
        stub.main_window = Mock()
        stub.floating_widget = Mock()
        stub.floating_widget.winfo_exists.return_value = False
        stub.floating_widget.winfo_viewable.return_value = False
        stub.refresh_all = Mock()
        return stub, game, daily, weekly

    def test_stale_popup_submission_does_not_mark_new_cycle(self):
        stub, game, daily, _ = self._make_stub_app()
        t_before_reset = T("2026-12-17T03:59")
        t_after_reset = T("2026-12-17T04:00")
        old_key = cycle.task_cycle_key(game, daily, t_before_reset)

        # Submitting after 04:00 with pre-reset cycle key must be rejected
        applied = stub.complete_multiple_tasks(game.id, {daily.id: ("daily", old_key)}, now=t_after_reset)
        self.assertEqual(applied, 0)
        self.assertFalse(cycle.is_completed(stub.state, game, daily, t_after_reset))

        # Submitting within same cycle succeeds
        applied_same = stub.complete_multiple_tasks(game.id, {daily.id: ("daily", old_key)}, now=t_before_reset)
        self.assertEqual(applied_same, 1)
        self.assertTrue(cycle.is_completed(stub.state, game, daily, t_before_reset))

    def test_update_task_type_clears_previous_completion(self):
        stub, game, daily, _ = self._make_stub_app()
        now = T("2026-12-14T12:00")  # Monday: daily & weekly cycle keys share 2026-12-14
        cycle.set_completed(stub.state, game, daily, now, done=True)
        self.assertTrue(cycle.is_completed(stub.state, game, daily, now))
        stub.update_task(game.id, daily.id, "改为周常", "weekly", None)
        self.assertFalse(cycle.is_completed(stub.state, game, daily, now))

    def test_invalid_settings_rollback_preserves_state(self):
        stub, _, _, _ = self._make_stub_app()
        original_min = stub.state.settings.min_play_minutes
        with self.assertRaises(ValueError):
            stub.apply_settings(
                reminder_times=["21:00"],
                min_play_minutes=float("nan"),
                exit_grace_seconds=20,
                exit_cooldown_minutes=30,
                minimize_to_tray=True,
                widget_topmost=True,
                widget_alpha=0.9,
                autostart=False,
            )
        self.assertEqual(stub.state.settings.min_play_minutes, original_min)

        # Simulate persistence failure: state must roll back cleanly
        with patch.object(stub.store, "save", side_effect=OSError("disk full")), self.assertRaises(OSError):
            stub.apply_settings(
                reminder_times=["22:00"],
                min_play_minutes=15,
                exit_grace_seconds=20,
                exit_cooldown_minutes=30,
                minimize_to_tray=True,
                widget_topmost=True,
                widget_alpha=0.9,
                autostart=False,
            )
        self.assertEqual(stub.state.settings.min_play_minutes, original_min)
        self.assertEqual(stub.state.settings.reminder_times, ["21:00", "23:00"])

    def test_retry_latest_checkbox_state(self):
        stub, game, daily, weekly = self._make_stub_app()
        stub._update_tray_and_icon = Mock()
        stub.toggle_task(game.id, daily.id, True)
        with patch.object(stub.store, "save", side_effect=OSError), self.assertLogs():
            stub._flush_save()
            stub._flush_save()
        stub.tray.show_notification.assert_called_once()
        stub.root.after.assert_called_with(10000, stub._flush_save)
        self.assertTrue(stub._dirty_save)
        stub.toggle_task(game.id, weekly.id, True)
        stub._flush_save()
        self.assertFalse(stub._dirty_save)
        self.assertEqual(stub.store.load().to_dict(), stub.state.to_dict())

    def test_cancel_exit_after_write_failure(self):
        stub, *_ = self._make_stub_app()
        with patch.object(stub.store, "save", side_effect=OSError), self.assertLogs(), patch.object(
            app_mod.messagebox, "askyesno", return_value=False
        ):
            stub.shutdown()
        self.assertFalse(stub._closing)
        stub.monitor.stop.assert_not_called()
        stub.tray.stop.assert_not_called()
        stub.root.after.assert_called_with(10000, stub._flush_save)

    def test_pump_stops_immediately_after_exit_event(self):
        stub, _, _, _ = self._make_stub_app()
        stub.show_main_window = Mock()
        stub.events.put(("tray", "exit"))
        stub.events.put(("tray", "open"))
        stub._pump_events()
        self.assertTrue(stub._closing)
        stub.show_main_window.assert_not_called()

    def test_acquire_or_wake_retries_then_wakes(self):
        fake_lock = Mock()
        fake_lock.acquire.return_value = False
        with patch.object(app_mod, "wake_existing_instance", side_effect=[False, False, True]), patch.object(
            app_mod, "sleep"
        ):
            self.assertEqual(app_mod._acquire_or_wake(fake_lock, retries=5, delay_s=0.01), "woken")


if __name__ == "__main__":
    unittest.main()
