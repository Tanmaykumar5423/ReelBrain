"""Production process composition for the Telegram bot and worker."""

from __future__ import annotations

import asyncio
import logging
import os
from functools import partial
from pathlib import Path

from apscheduler.schedulers.background import BackgroundScheduler
from telegram import Bot

from reelbrain.bot.app import build_application
from reelbrain.bot.schedule import register_scheduled_jobs
from reelbrain.config import load_config
from reelbrain.db.connection import connect
from reelbrain.heartbeat import record_heartbeat
from reelbrain.lightrag.service import service_from_settings
from reelbrain.llm.providers import LLMProviderClient
from reelbrain.llm.router import LLMRouter
from reelbrain.logging_setup import setup_logging
from reelbrain.notify import TelegramNotifier
from reelbrain.scheduling.backup import backup_database, backup_media
from reelbrain.scheduling.reminders import ReminderScheduler
from reelbrain.scheduling.timing import TimingFlow
from reelbrain.search.embed import Embedder
from reelbrain.search.hybrid import search as hybrid_search
from reelbrain.search.vector import create_backend
from reelbrain.startup import require_startup
from reelbrain.worker.cleanup import clear_temp_root
from reelbrain.worker.extract import fetch_metadata
from reelbrain.worker.failure import make_failure_notifier
from reelbrain.worker.main import Worker
from reelbrain.worker.pipeline import (
    make_enrichment_step,
    make_index_step,
    make_media_step,
    run_pipeline,
)
from reelbrain.worker.transcribe import transcribe_audio


def _settings():
    settings = load_config()
    require_startup(settings)
    return settings


def _build_llm_router(connection, settings) -> LLMRouter:
    providers = []
    for name in settings.llm.order:
        cfg = settings.llm.providers.get(name)
        if cfg is None:
            continue
        key = os.getenv(cfg.key_env, "") if cfg.key_env else ""
        if not key.strip() or "<" in cfg.model or "${" in cfg.base_url:
            continue
        providers.append(
            (
                name,
                LLMProviderClient(
                    name,
                    cfg.model,
                    api_key=key,
                    base_url=cfg.base_url,
                    fallback_models=cfg.fallback_models,
                    extra_body=cfg.extra_body,
                ),
                {
                    "key": key,
                    "json_mode": cfg.json_mode,
                    "limits": cfg.limits,
                    "max_tokens": settings.llm.max_output_tokens,
                    "temperature": settings.llm.temperature,
                },
            )
        )
    return LLMRouter(connection, providers, local_only=settings.llm.local_only)


def run_bot() -> None:
    settings = _settings()
    setup_logging(
        settings.app.log_level, settings.app.data_dir / "logs" / "reelbrain.log"
    )
    connection = connect(settings.app.data_dir / "reelbrain.db")
    try:
        application = build_application(settings, connection=connection)
        application.bot_data["db_path"] = settings.app.data_dir / "reelbrain.db"
        application.bot_data["data_dir"] = settings.app.data_dir
        application.bot_data["heartbeat_alert_after_s"] = float(
            getattr(getattr(settings, "worker", None), "heartbeat_alert_after_s", 300)
        )
        application.bot_data["search"] = partial(
            hybrid_search,
            embedder=Embedder(model_name=settings.embeddings.model),
            vector_backend=create_backend(connection),
        )
        if hasattr(settings, "llm"):
            application.bot_data["llm_router"] = _build_llm_router(connection, settings)
        if getattr(getattr(settings, "lightrag", None), "enabled", False):
            service = service_from_settings(settings)
            if service is not None:
                application.bot_data["lightrag_sync"] = service.run
        register_scheduled_jobs(application, settings)
        application.run_polling(close_loop=False, drop_pending_updates=False)
    finally:
        connection.close()


def run_worker() -> None:
    settings = _settings()
    setup_logging(
        settings.app.log_level, settings.app.data_dir / "logs" / "reelbrain.log"
    )
    connection = connect(settings.app.data_dir / "reelbrain.db")
    temp_root = settings.app.data_dir / "tmp"
    clear_temp_root(temp_root)
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    bot = Bot(settings.telegram_bot_token)
    loop.run_until_complete(bot.initialize())
    notifier = TelegramNotifier(bot)
    router = _build_llm_router(connection, settings)
    categories = settings.categories
    enrich = make_enrichment_step(router, categories, run_async=loop.run_until_complete)
    embedder = Embedder(model_name=settings.embeddings.model)
    index = make_index_step(
        embedder,
        create_backend(connection),
        {item.key: item.label for item in categories},
    )

    def metadata(row):
        result = fetch_metadata(
            row["url"],
            timeout_s=settings.pipeline.ytdlp_timeout_s,
            cookies_from_browser=settings.pipeline.cookies_from_browser,
            cookies_file=settings.pipeline.cookies_file,
            instagram_fallback=bool(
                getattr(settings.pipeline, "instaloader_fallback", True)
            ),
        )
        return {
            "caption": result.caption,
            "author": result.author,
            "upload_date": result.upload_date,
            "duration_s": result.duration_s,
        }

    def transcribe(path: Path):
        return transcribe_audio(
            path,
            provider=settings.transcribe.provider,
            groq_api_key=os.getenv("GROQ_API_KEY"),
            groq_model=settings.transcribe.groq_model,
            local_model=settings.transcribe.model,
            device=settings.transcribe.device,
            compute_type=settings.transcribe.compute_type,
        )

    media = make_media_step(settings, temp_root, transcriber=transcribe)
    lightrag_config = getattr(settings, "lightrag", None)
    sync_service = None
    if getattr(lightrag_config, "enabled", False) and getattr(
        lightrag_config, "auto_sync", False
    ):
        sync_service = service_from_settings(settings)

    def after_index(reel_id: int) -> None:
        if sync_service is not None:
            sync_service.run(reel_ids=[reel_id])

    def pipeline(job):
        def send_card(row):
            from reelbrain.bot.render import render_card

            reminder_scheduler = ReminderScheduler(
                connection,
                timezone=settings.app.timezone,
                offsets_days=settings.reminders.offsets_days,
                hour_local=settings.reminders.hour_local,
            )
            reminder_scheduler.sync_deadline(row["id"])

            async def send_question(text, *, reply_markup):
                await notifier.send(
                    settings.allowed_telegram_user_id,
                    text,
                    reply_markup=reply_markup,
                )

            timing = TimingFlow(connection, scheduler=reminder_scheduler)
            loop.run_until_complete(timing.ask_if_needed(row["id"], send_question))
            loop.run_until_complete(
                notifier.send(settings.allowed_telegram_user_id, render_card(dict(row)))
            )

        run_pipeline(
            connection,
            job["reel_id"],
            metadata=metadata,
            media=media,
            enrich=enrich,
            index=index,
            after_index=after_index if sync_service is not None else None,
            card=send_card,
        )

    def deliver_failure(text):
        loop.run_until_complete(notifier.send(settings.allowed_telegram_user_id, text))

    notify_failure = make_failure_notifier(connection, deliver_failure)

    worker = Worker(
        connection,
        pipeline=pipeline,
        notify=notify_failure,
        poll_interval_s=settings.worker.poll_interval_s,
        max_attempts=settings.worker.max_attempts,
        backoff_base_s=settings.worker.backoff_base_s,
        backoff_max_s=settings.worker.backoff_max_s,
        stale_running_after_s=settings.worker.stale_running_after_s,
        import_priority=settings.worker.import_priority,
        import_min_interval_s=settings.worker.import_min_interval_s,
        heartbeat=lambda: record_heartbeat(connection),
        heartbeat_interval_s=float(
            getattr(settings.worker, "heartbeat_interval_s", 60)
        ),
    )
    scheduler = BackgroundScheduler(timezone=settings.app.timezone)
    if settings.backup.enabled:
        data_dir = settings.app.data_dir
        backups_dir = data_dir / "backups"
        scheduler.add_job(
            backup_database,
            "cron",
            hour=settings.backup.hour_local,
            minute=0,
            args=[data_dir / "reelbrain.db", backups_dir],
            kwargs={"keep": settings.backup.keep},
            id="nightly-backup",
            replace_existing=True,
        )
        scheduler.add_job(
            backup_media,
            "cron",
            hour=settings.backup.hour_local,
            minute=0,
            args=[data_dir, backups_dir],
            kwargs={
                "keep": getattr(settings.backup, "media_keep", settings.backup.keep)
            },
            id="nightly-media-backup",
            replace_existing=True,
        )
        scheduler.start()
    try:
        worker.run_forever()
    except KeyboardInterrupt:
        logging.getLogger(__name__).info("Worker stopped")
    finally:
        if scheduler.running:
            scheduler.shutdown(wait=False)
        loop.run_until_complete(bot.shutdown())
        loop.close()
        connection.close()
