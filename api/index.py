import hmac
import logging
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from aiogram import Bot
from aiogram.types import Update
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode

from app.bot import dp
from app.config import settings
from app.providers.audius import resolve_verified_download
from app.search import PROVIDERS, search_tracks_with_status

app = FastAPI(title="AURORA MUSIC Serverless", version="0.5.0")

# Telegram keeps the allowed_updates list from the original webhook registration.
# Re-apply it once per warm serverless instance so callback_query is never omitted.
_WEBHOOK_FILTERS_READY = False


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
            detail="Загрузка недоступна: автор не разрешил скачивание или качество оригинала не подтверждено (нужно 256 kbps+ или lossless).",
        )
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
    x_telegram_bot_api_secret_token: str | None = Header(default=None),
):
    if not settings.bot_token or not settings.webhook_secret:
        raise HTTPException(status_code=503, detail="Bot webhook is not configured")
    if not x_telegram_bot_api_secret_token or not hmac.compare_digest(
        x_telegram_bot_api_secret_token, settings.webhook_secret
    ):
        raise HTTPException(status_code=403, detail="Invalid webhook secret")

    global _WEBHOOK_FILTERS_READY
    bot = Bot(token=settings.bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    try:
        if not _WEBHOOK_FILTERS_READY:
            origin = settings.webapp_url.rstrip("/") if settings.webapp_url else ""
            if not origin.startswith("https://"):
                raise HTTPException(status_code=503, detail="WEBAPP_URL must use HTTPS")
            allowed_updates = sorted(set(dp.resolve_used_update_types()) | {"callback_query"})
            await bot.set_webhook(
                url=f"{origin}/api/webhook",
                secret_token=settings.webhook_secret,
                allowed_updates=allowed_updates,
                drop_pending_updates=False,
            )
            _WEBHOOK_FILTERS_READY = True
            logging.warning("WEBHOOK_DIAG refreshed allowed_updates=%s", allowed_updates)
        payload = await request.json()
        callback = payload.get("callback_query") or {}
        message = callback.get("message") or {}
        logging.warning(
            "WEBHOOK_DIAG update_id=%s update_keys=%s callback_keys=%s callback_data=%r message_text=%r",
            payload.get("update_id"),
            sorted(payload.keys()),
            sorted(callback.keys()),
            callback.get("data"),
            (message.get("text") or message.get("caption") or "")[:300],
        )
        update = Update.model_validate(payload, context={"bot": bot})
        await dp.feed_update(bot, update)
        logging.warning("WEBHOOK_DIAG handled update_id=%s", payload.get("update_id"))
    except Exception:
        logging.exception("WEBHOOK_DIAG update processing failed")
        raise
    finally:
        await bot.session.close()
    return {"ok": True}


@app.get("/health")
async def health_legacy():
    return await health()
