# AURORA MUSIC

Telegram music discovery Web App.

- Unified search across configured providers
- Track matching and deduplication
- Verified source quality metadata
- Downloads only where the provider explicitly permits them
- Minimum offered quality: 256 kbps; never fake-upsample lower-quality audio

Stack: Python 3.12, FastAPI, aiogram 3, PostgreSQL.

Copy `.env.example` to `.env`, install `requirements.txt`, then run `uvicorn app.main:app --reload`.
