import hmac
import json
from fastapi import FastAPI, Header, HTTPException, Request
from app.bot import dp
from app.config import settings
from aiogram import Bot
from aiogram.types import Update

app = FastAPI(title="AURORA MUSIC Serverless", version="0.2.0")

@app.get("/api/health")
async def health():
    return {"status": "ok", "mode": "serverless-webhook", "app": settings.app_name}

@app.post("/api/webhook")
async def telegram_webhook(request: Request, x_telegram_bot_api_secret_token: str | None = Header(default=None)):
    if not settings.bot_token or not settings.webhook_secret:
        raise HTTPException(status_code=503, detail="Bot webhook is not configured")
    if not x_telegram_bot_api_secret_token or not hmac.compare_digest(x_telegram_bot_api_secret_token, settings.webhook_secret):
        raise HTTPException(status_code=403, detail="Invalid webhook secret")
    payload = await request.json()
    bot = Bot(token=settings.bot_token)
    try:
        update = Update.model_validate(payload, context={"bot": bot})
        await dp.feed_update(bot, update)
    finally:
        await bot.session.close()
    return {"ok": True}

@app.get("/health")
async def health_legacy():
    return await health()
