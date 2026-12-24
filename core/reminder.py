"""Call check at least once per minute. Manual checks do not consume evening slots."""
from datetime import datetime, time, timedelta

from .cycle import deadline_status, pending_tasks

REMINDER_WINDOW = timedelta(minutes=15)
_TASK_LABELS = {"daily": "日常", "weekly": "周常", "event": "活动", "story": "主线"}
_STATUS_LABELS = {"soon": "将截止", "expired": "已过期"}


def build_notification(state, now, *, manual=False):
    lines = []
    summary = []
    total = 0
    with state.lock:
        for game in state.games:
            items = []
            for task in pending_tasks(state, game, now):
                status = deadline_status(game, task, now)
                if manual or task.type == "daily" or status == "soon" or (task.type == "event" and not task.deadline):
                    label = _TASK_LABELS[task.type]
                    if status:
                        status_label = _STATUS_LABELS[status]
                        label = f"{label}·{status_label}" if task.type == "story" else status_label
                    items.append(f"{task.name}（{label}）")
            if items:
                total += len(items)
                summary.append(f"• {game.name}：{len(items)} 项")
                lines.append(f"• {game.name}：{'、'.join(items)}")
    if not lines:
        return None
    header = "唔嗯…鉴定师在不在？曳尔沐提醒你，这些还没清完哦："
    body = "\n".join([header, *lines])
    # Windows NOTIFYICONDATA.szInfo holds 255 UTF-16 units plus the terminator.
    if len(body.encode("utf-16-le")) > 510:
        body = f"共 {len(summary)} 款游戏，{total} 项提醒。打开看板查看详情。"
        for line in summary:
            if len((body + "\n" + line).encode("utf-16-le")) > 510:
                break
            body += "\n" + line
    return ("曳尔沐提醒你 :: 游戏待办未清", body)


class ReminderScheduler:
    def __init__(self, state, on_notify):
        self.state = state
        self.on_notify = on_notify

    def check(self, now: datetime, *, manual=False):
        with self.state.lock:
            seen = self.state.history.reminder_days
            if not manual:
                matched: list[tuple[str, str]] = []
                candidate_days = (now.date() - timedelta(days=1), now.date())
                for slot in self.state.settings.reminder_times:
                    slot_time = time.fromisoformat(slot)
                    for cand_day in candidate_days:
                        cand_iso = cand_day.isoformat()
                        if seen.get(slot) == cand_iso:
                            continue
                        slot_dt = datetime.combine(cand_day, slot_time)
                        if timedelta(0) <= (now - slot_dt) < REMINDER_WINDOW:
                            matched.append((slot, cand_iso))
                if not matched:
                    return None
                for slot, cand_iso in matched:
                    seen[slot] = cand_iso
            notice = build_notification(self.state, now, manual=manual)
        if notice:
            self.on_notify(*notice)
        return notice

