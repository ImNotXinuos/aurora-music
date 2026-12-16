# AURORA MUSIC

Telegram music finder + Web App. The bot uses Telegram Webhooks on serverless functions: no polling process, VPS, or device that must remain powered on. Vercel (or another compatible cloud-functions host) runs the code on demand.

## Catalogue adapters

- **Audius**: public read-only track search; API key optional for higher limits. https://docs.audius.co/api/
- **SoundCloud**: official track search; requires OAuth access token. https://developers.soundcloud.com/docs/api/guide
- **YouTube**: official Data API search; requires Google API key and has quota limits. Results link to videos and do not grant audio-download rights. https://developers.google.com/youtube/v3/docs/search/list
- **Spotify**: catalogue metadata search via Client Credentials; requires app credentials. Results link to Spotify and do not provide downloadable audio.

Providers without credentials are skipped. Provider failures are isolated. Similar title/artist matches are grouped. A download is shown only when a provider explicitly identifies a permitted downloadable file and reports at least 256 kbps (or lossless). These catalogue adapters currently do not claim downloadable files, so downloads remain unavailable until a lawful download-capable provider is connected. No DRM/paywall circumvention or fake upsampling.

## Web App hosting

The frontend is published from `public/` and served as static files by Vercel's CDN; `/api/*` and `/health` are routed to the FastAPI serverless function. The original editable frontend sources remain in `web/`.

## Serverless deploy

1. Import this repository into Vercel (Other preset, repository root).
2. Add environment variables from `.env.example` in Vercel Project Settings. `BOT_TOKEN` and `WEBHOOK_SECRET` are required for Telegram. Add provider credentials for catalogues you want to search.
3. Set `WEBAPP_URL` to the deployed HTTPS origin and deploy.
4. From any temporary Python environment, install dependencies and run once: `python -m scripts.set_webhook`. This registers Telegram's webhook; it does not start a permanent process.

API: `POST /api/search` with `{"query":"track name"}`, `POST /api/webhook`, `GET /api/health`.

Local UI: `pip install -r requirements.txt` then `uvicorn app.main:app --reload`.
Never commit real tokens or API secrets. See `.env.example` for names only.
