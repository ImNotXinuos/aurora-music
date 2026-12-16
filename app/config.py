import os
from dataclasses import dataclass

@dataclass(frozen=True)
class Settings:
    bot_token: str = os.getenv("BOT_TOKEN", "")
    webhook_secret: str = os.getenv("WEBHOOK_SECRET", "")
    webapp_url: str = os.getenv("WEBAPP_URL", "")
    app_name: str = os.getenv("APP_NAME", "AURORA MUSIC")
    min_bitrate: int = 256

settings = Settings()
