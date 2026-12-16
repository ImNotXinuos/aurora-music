import hmac
from fastapi import FastAPI, Header, HTTPException, Request
from pydantic import BaseModel, Field
from aiogram import Bot
from aiogram.types import Update
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode

from app.bot import dp
from app.config import settings
from app.search import PROVIDERS, search_tracks_with_status

app = FastAPI(title="AURORA MUSIC Serverless", version="0.4.0")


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

    bot = Bot(token=settings.bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    try:
        update = Update.model_validate(await request.json(), context={"bot": bot})
        await dp.feed_update(bot, update)
    finally:
        await bot.session.close()
    return {"ok": True}


@app.get("/health")
async def health_legacy():
    return await health()
