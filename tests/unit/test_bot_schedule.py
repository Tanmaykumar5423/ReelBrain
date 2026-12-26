from __future__ import annotations

from types import SimpleNamespace

from reelbrain.bot.schedule import register_scheduled_jobs


class FakeQueue:
    def __init__(self):
        self.repeating = []
        self.daily = []

    def run_repeating(self, callback, **kwargs):
        self.repeating.append((callback, kwargs))

    def run_daily(self, callback, **kwargs):
        self.daily.append((callback, kwargs))


def test_schedule_registers_reminder_poll_and_local_weekly_digest():
    queue = FakeQueue()
    app = SimpleNamespace(job_queue=queue)
    settings = SimpleNamespace(
        allowed_telegram_user_id=7,
        app=SimpleNamespace(timezone="Asia/Kolkata"),
        reminders=SimpleNamespace(poll_interval_s=60, late_grace_minutes=60),
        digest=SimpleNamespace(weekday="sun", hour_local=19, unseen_after_days=7),
    )
    register_scheduled_jobs(app, settings)
    assert queue.repeating[0][1]["interval"] == 60
    assert queue.repeating[0][1]["name"] == "reminder-dispatch"
    digest_kwargs = queue.daily[0][1]
    assert digest_kwargs["days"] == (6,)
    assert digest_kwargs["time"].hour == 19
    assert digest_kwargs["time"].tzinfo.key == "Asia/Kolkata"
    assert app.post_init is not None


def test_schedule_reports_missing_job_queue():
    settings = SimpleNamespace()
    try:
        register_scheduled_jobs(SimpleNamespace(job_queue=None), settings)
    except RuntimeError as error:
        assert "job queue" in str(error)
    else:
        raise AssertionError("missing queue should fail startup")
