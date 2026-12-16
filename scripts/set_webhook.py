import asyncio
from aiogram import Bot
from app.config import settings

async def main():
    if not settings.bot_token or not settings.webapp_url or not settings.webhook_secret:
        raise SystemExit("Set BOT_TOKEN, WEBAPP_URL and WEBHOOK_SECRET first")
    url = settings.webapp_url.rstrip("/") + "/api/webhook"
    bot = Bot(settings.bot_token)
    try:
        await bot.set_webhook(url=url, secret_token=settings.webhook_secret, allowed_updates=["message", "callback_query"])
        info = await bot.get_webhook_info()
        print(f"Webhook configured: {info.url}")
    finally:
        await bot.session.close()

if __name__ == "__main__":
    asyncio.run(main())
