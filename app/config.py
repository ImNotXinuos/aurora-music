import os
from dataclasses import dataclass

@dataclass(frozen=True)
class Settings:
    bot_token: str = os.getenv("BOT_TOKEN", "")
    webhook_secret: str = os.getenv("WEBHOOK_SECRET", "")
    webapp_url: str = os.getenv("WEBAPP_URL", "")
    app_name: str = os.getenv("APP_NAME", "AURORA MUSIC")
    audius_api_key: str = os.getenv("AUDIUS_API_KEY", "")
    jamendo_client_id: str = os.getenv("JAMENDO_CLIENT_ID", "")
    freesound_api_key: str = os.getenv("FREESOUND_API_KEY", "")
    europeana_api_key: str = os.getenv("EUROPEANA_API_KEY", "")
    uncommon_ear_api_key: str = os.getenv("UNCOMMON_EAR_API_KEY", "")
    soundcloud_token: str = os.getenv("SOUNDCLOUD_ACCESS_TOKEN", "")
    soundcloud_client_id: str = os.getenv("SOUNDCLOUD_CLIENT_ID", "")
    soundcloud_client_secret: str = os.getenv("SOUNDCLOUD_CLIENT_SECRET", "")
    youtube_api_key: str = os.getenv("YOUTUBE_API_KEY", "")
    spotify_client_id: str = os.getenv("SPOTIFY_CLIENT_ID", "")
    spotify_client_secret: str = os.getenv("SPOTIFY_CLIENT_SECRET", "")
    min_bitrate: int = 256

settings = Settings()
