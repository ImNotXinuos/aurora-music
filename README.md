# AURORA MUSIC

Telegram music finder with a Telegram Web App. The Telegram bot uses **serverless webhook execution**: no polling loop, no always-on VPS, and no computer/phone that must stay powered on. Telegram sends each update to a short-lived cloud function (Vercel Functions). Cloud infrastructure still executes code on demand; this is not computation without infrastructure.

## Deploy (serverless)

1. Import this GitHub repository into Vercel. Framework preset: **Other**; use the repository root.
2. Add environment variables in Vercel: `BOT_TOKEN`, `WEBHOOK_SECRET` (at least 32 random characters), `WEBAPP_URL` (the deployed HTTPS URL), `APP_NAME`.
3. Deploy. The webhook endpoint is `https://YOUR-DOMAIN/api/webhook`; health is `https://YOUR-DOMAIN/api/health`.
4. From any temporary Python environment, install requirements and run once: `python -m scripts.set_webhook`. This registers Telegram's webhook; the setup command is one-shot and is not a running bot process.

Telegram updates invoke the function only when needed. There is no `start_polling()` and no permanent worker. The Web App is served as static files; the webhook bot does not depend on a browser session.

## Local development

`pip install -r requirements.txt` then `uvicorn app.main:app --reload` (web UI development only). To register the webhook against the deployed URL, set the three environment variables and run the one-shot setup script.

## Search and downloads

The provider interface, normalized track model, deduplication and download-quality gate are in `app/providers/` and `app/search.py`. A download is eligible only when the provider marks it downloadable, supplies a URL, and reports at least 256 kbps (or lossless). No transcoding/upscaling is represented as higher quality. **Live provider adapters are not connected yet**, so cross-platform search/download is not operational in this commit. Only integrate sources and files that explicitly permit downloading; no DRM or access-control circumvention.

See `.env.example`. Never commit real bot tokens or webhook secrets.
