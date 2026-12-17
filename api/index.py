import asyncio
import hmac
import logging
from fastapi import BackgroundTasks, FastAPI, Header, HTTPException, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from aiogram import Bot
from aiogram.types import Update
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode

from app.bot import dp
from app.config import settings
from app.providers.audius import resolve_verified_download
from app.providers.ccmixter import resolve_download as resolve_ccmixter_download
from app.providers.jamendo import resolve_download as resolve_jamendo_download
from app.providers.freesound import resolve_download as resolve_freesound_download
from app.providers.loc import resolve_download as resolve_loc_download
from app.providers.soundcloud import resolve_download as resolve_soundcloud_download
from app.providers.europeana import resolve_download as resolve_europeana_download
from app.providers.uncommon_ear import resolve_download as resolve_uncommon_ear_download
from app.providers.internet_archive import resolve_download as resolve_archive_download
from app.providers.wikimedia_commons import resolve_download as resolve_commons_download
from app.providers.openverse import resolve_download as resolve_openverse_download
from app.search import PROVIDERS, search_tracks_with_status

app = FastAPI(title="AURORA MUSIC Serverless", version="0.5.1")


async def _process_telegram_update(bot: Bot, update: Update, update_id: int | None) -> None:
    try:
        logging.warning("WEBHOOK_DIAG background started update_id=%s", update_id)
        await dp.feed_update(bot, update)
        logging.warning("WEBHOOK_DIAG handled update_id=%s", update_id)
    except Exception:
        logging.exception("WEBHOOK_DIAG update processing failed update_id=%s", update_id)
    finally:
        await bot.session.close()


@app.on_event("startup")
async def register_telegram_webhook():
    """Register Telegram webhook automatically when the Render service starts."""
    if not settings.bot_token or not settings.webhook_secret or not settings.webapp_url:
        logging.warning("Telegram webhook setup skipped: required environment variables are missing")
        return
    origin = settings.webapp_url.rstrip("/")
    if not origin.startswith("https://"):
        logging.error("Telegram webhook setup skipped: WEBAPP_URL must use HTTPS")
        return
    bot = Bot(token=settings.bot_token)
    try:
        await bot.set_webhook(
            url=f"{origin}/api/webhook",
            secret_token=settings.webhook_secret,
            allowed_updates=sorted(set(dp.resolve_used_update_types()) | {"callback_query"}),
            drop_pending_updates=False,
        )
        logging.info("Telegram webhook registered: %s/api/webhook", origin)
    except Exception:
        logging.exception("Telegram webhook registration failed during startup")
    finally:
        await bot.session.close()



class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=160)


@app.get("/api/health")
async def health():
    return {"status": "ok", "mode": "serverless-webhook", "app": settings.app_name}


@app.get("/api/providers")
async def providers():
    return {
        "providers": [
            {
                "name": name,
                "configured": configured,
                "status": "ready" if configured else "needs_credentials",
            }
            for name, _, configured in PROVIDERS
        ]
    }


@app.post("/api/search")
async def search(request: SearchRequest):
    query = request.query.strip()
    if not query:
        raise HTTPException(status_code=422, detail="Search query cannot be blank")
    payload = await search_tracks_with_status(query)
    # This app promises a downloadable audio file, not just catalogue metadata.
    # Hide entries that have no source-approved direct download option.
    payload["results"] = [row for row in payload.get("results", []) if row.get("download_options")]
    return {"query": query, **payload}


@app.get("/api/download/audius/{track_id}")
async def download_audius(track_id: str):
    try:
        destination = await resolve_verified_download(track_id)
    except Exception:
        destination = None
    if not destination:
        raise HTTPException(
            status_code=404,
            detail="Загрузка недоступна: источник не предоставил разрешённый прямой аудиофайл.",
        )
    return RedirectResponse(destination, status_code=302)


@app.get("/api/download/archive/{identifier}")
async def download_archive(identifier: str):
    try:
        destination = await resolve_archive_download(identifier)
    except Exception:
        destination = None
    if not destination:
        raise HTTPException(status_code=404, detail="Internet Archive не предоставил разрешённый аудиофайл.")
    return RedirectResponse(destination, status_code=302)


@app.get("/api/download/commons/{pageid}")
async def download_commons(pageid: int):
    try:
        destination = await resolve_commons_download(pageid)
    except Exception:
        destination = None
    if not destination:
        raise HTTPException(status_code=404, detail="Wikimedia Commons не предоставил разрешённый аудиофайл.")
    return RedirectResponse(destination, status_code=302)


@app.get("/api/download/openverse/{identifier}")
async def download_openverse(identifier: str):
    try:
        destination = await resolve_openverse_download(identifier)
    except Exception:
        destination = None
    if not destination:
        raise HTTPException(status_code=404, detail="Openverse не предоставил разрешённый аудиофайл.")
    return RedirectResponse(destination, status_code=302)


@app.get("/api/download/ccmixter/{track_reference}")
async def download_ccmixter(track_reference: str):
    try:
        destination = await resolve_ccmixter_download(track_reference)
    except Exception:
        destination = None
    if not destination:
        raise HTTPException(status_code=404, detail="ccMixter не предоставил доступный аудиофайл.")
    return RedirectResponse(destination, status_code=302)


@app.get("/api/download/jamendo/{track_id}")
async def download_jamendo(track_id: int):
    try:
        destination = await resolve_jamendo_download(track_id)
    except Exception:
        destination = None
    if not destination:
        raise HTTPException(status_code=404, detail="Jamendo не разрешил загрузку этого трека.")
    return RedirectResponse(destination, status_code=302)


@app.get("/api/download/freesound/{sound_id}")
async def download_freesound(sound_id: int):
    try:
        destination = await resolve_freesound_download(sound_id)
    except Exception:
        destination = None
    if not destination:
        raise HTTPException(status_code=404, detail="Freesound не предоставил разрешённый MP3 preview.")
    return RedirectResponse(destination, status_code=302)


@app.get("/api/download/loc/{item_path}")
async def download_loc(item_path: str):
    try:
        destination = await resolve_loc_download(item_path)
    except Exception:
        destination = None
    if not destination:
        raise HTTPException(status_code=404, detail="Library of Congress: разрешённый компактный аудиофайл не найден.")
    return RedirectResponse(destination, status_code=302)


@app.get("/api/download/soundcloud/{track_id}")
async def download_soundcloud(track_id: str):
    try:
        destination = await resolve_soundcloud_download(track_id)
    except Exception:
        destination = None
    if not destination:
        raise HTTPException(status_code=404, detail="SoundCloud не разрешил скачивание этого трека.")
    return RedirectResponse(destination, status_code=302)


@app.get("/api/download/europeana/{record_key}")
async def download_europeana(record_key: str):
    try:
        destination = await resolve_europeana_download(record_key)
    except Exception:
        destination = None
    if not destination:
        raise HTTPException(status_code=404, detail="Europeana не предоставила доступный аудиофайл с открытой лицензией.")
    return RedirectResponse(destination, status_code=302)


@app.get("/api/download/uncommon-ear/{track_id}")
async def download_uncommon_ear(track_id: str):
    try:
        destination = await resolve_uncommon_ear_download(track_id)
    except Exception:
        destination = None
    if not destination:
        raise HTTPException(status_code=404, detail="Uncommon Ear не предоставил разрешённый CC0 аудиофайл.")
    return RedirectResponse(destination, status_code=302)


@app.post("/api/setup-webhook")
async def setup_webhook(
    x_aurora_setup_secret: str | None = Header(default=None),
):
    """Register Telegram's webhook on demand; no polling process is needed."""
    if not settings.bot_token or not settings.webhook_secret or not settings.webapp_url:
        raise HTTPException(status_code=503, detail="BOT_TOKEN, WEBHOOK_SECRET and WEBAPP_URL must be configured")
    if not x_aurora_setup_secret or not hmac.compare_digest(
        x_aurora_setup_secret, settings.webhook_secret
    ):
        raise HTTPException(status_code=403, detail="Invalid setup secret")

    origin = settings.webapp_url.rstrip("/")
    if not origin.startswith("https://"):
        raise HTTPException(status_code=503, detail="WEBAPP_URL must use HTTPS")

    bot = Bot(token=settings.bot_token)
    try:
        await bot.set_webhook(
            url=f"{origin}/api/webhook",
            secret_token=settings.webhook_secret,
            allowed_updates=dp.resolve_used_update_types(),
            drop_pending_updates=False,
        )
        return {"ok": True, "webhook_url": f"{origin}/api/webhook"}
    except Exception as exc:
        raise HTTPException(status_code=502, detail="Telegram webhook registration failed") from exc
    finally:
        await bot.session.close()


@app.post("/api/webhook")
async def telegram_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
    x_telegram_bot_api_secret_token: str | None = Header(default=None),
):
    if not settings.bot_token or not settings.webhook_secret:
        raise HTTPException(status_code=503, detail="Bot webhook is not configured")
    if not x_telegram_bot_api_secret_token or not hmac.compare_digest(
        x_telegram_bot_api_secret_token, settings.webhook_secret
    ):
        raise HTTPException(status_code=403, detail="Invalid webhook secret")

    payload = await request.json()
    update_id = payload.get("update_id")
    callback = payload.get("callback_query") or {}
    logging.warning(
        "WEBHOOK_DIAG received update_id=%s keys=%s callback_data=%r",
        update_id, sorted(payload.keys()), callback.get("data"),
    )
    bot = Bot(
        token=settings.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    try:
        update = Update.model_validate(payload, context={"bot": bot})
    except Exception:
        logging.exception("WEBHOOK_DIAG invalid update payload")
        await bot.session.close()
        raise HTTPException(status_code=400, detail="Invalid Telegram update")

    # FastAPI executes this task after sending the HTTP response to Telegram.
    background_tasks.add_task(_process_telegram_update, bot, update, update_id)
    logging.warning("WEBHOOK_DIAG scheduled update_id=%s", update_id)
    return {"ok": True}


@app.get("/health")
async def health_legacy():
    return await health()

# Serve the Mini App frontend from the same Render service.
app.mount("/", StaticFiles(directory="public", html=True), name="public")
