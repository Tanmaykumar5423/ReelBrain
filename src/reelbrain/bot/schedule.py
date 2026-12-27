"""Register reminder and weekly digest jobs on the Telegram job queue."""

from __future__ import annotations

from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from reelbrain.heartbeat import heartbeat_alert_if_needed
from reelbrain.notify import TelegramNotifier
from reelbrain.scheduling.digest import DigestService
from reelbrain.scheduling.reminders import ReminderDispatcher

WEEKDAYS = {
    "mon": 0,
    "tue": 1,
    "wed": 2,
    "thu": 3,
    "fri": 4,
    "sat": 5,
    "sun": 6,
}


def register_scheduled_jobs(application, settings) -> None:
    """Install recurring jobs and due-reminder startup catch-up."""
    queue = application.job_queue
    if queue is None:
        raise RuntimeError(
            "Telegram job queue is unavailable; install the job-queue extra."
        )

    async def reminders(context) -> None:
        app = context.application
        dispatcher = ReminderDispatcher(
            app.bot_data["db"],
            notifier=TelegramNotifier(app.bot),
            chat_id=settings.allowed_telegram_user_id,
            late_grace_minutes=settings.reminders.late_grace_minutes,
        )
        await dispatcher.dispatch()

    async def digest(context) -> None:
        app = context.application
        service = DigestService(
            app.bot_data["db"],
            timezone=settings.app.timezone,
            unseen_after_days=settings.digest.unseen_after_days,
        )

        async def send(text, **kwargs):
            await TelegramNotifier(app.bot).send(
                settings.allowed_telegram_user_id, text, **kwargs
            )

        await service.send(send)

    alert_after = float(
        getattr(
            getattr(settings, "worker", None),
            "heartbeat_alert_after_s",
            300,
        )
    )

    async def heartbeat_watch(context) -> None:
        app = context.application
        db = app.bot_data.get("db")
        if db is None:
            return
        alert = heartbeat_alert_if_needed(db, alert_after_s=alert_after)
        if alert:
            await TelegramNotifier(app.bot).send(
                settings.allowed_telegram_user_id, alert
            )

    async def startup_catch_up(application) -> None:
        context = type("JobContext", (), {"application": application})()
        await reminders(context)
        now = datetime.now(ZoneInfo(settings.app.timezone))
        weekday = WEEKDAYS.get(settings.digest.weekday.lower()[:3])
        target = time(
            settings.digest.hour_local, tzinfo=ZoneInfo(settings.app.timezone)
        )
        scheduled = datetime.combine(now.date(), target)
        if weekday == now.weekday() and scheduled <= now <= scheduled + timedelta(
            hours=4
        ):
            await digest(context)

    application.post_init = startup_catch_up
    queue.run_repeating(
        reminders,
        interval=settings.reminders.poll_interval_s,
        first=0,
        name="reminder-dispatch",
    )
    queue.run_repeating(
        heartbeat_watch,
        interval=60,
        first=60,
        name="worker-heartbeat",
    )
    queue.run_daily(
        digest,
        time=time(
            settings.digest.hour_local,
            tzinfo=ZoneInfo(settings.app.timezone),
        ),
        days=(WEEKDAYS[settings.digest.weekday.lower()[:3]],),
        name="weekly-digest",
    )
