# AURORA MUSIC

Telegram music finder + Web App. The bot uses Telegram Webhooks on serverless functions: no polling process, VPS, or device that must remain powered on. Vercel runs the code on demand.

## Catalogue and downloads

- **Audius**: public read-only search. A download option is returned only when Audius metadata explicitly allows downloading, the track is not download-gated, and original-file inspection reports at least 256 kbps or a lossless format. The download endpoint rechecks these conditions before redirecting to Audius' official download endpoint.
- **SoundCloud**: official catalogue search; requires an OAuth access token. Search results link to SoundCloud. A download URL alone does not expose original bitrate, so no download is offered unless original quality can be verified.
- **YouTube**: official Data API search; requires Google API key and has quota limits. Results link to videos; no audio extraction or rights circumvention.
- **Spotify**: catalogue metadata search via Client Credentials; requires app credentials. Results link to Spotify; the API does not provide downloadable audio.

Downloads below 256 kbps are not offered. Unknown quality is not treated as 256 kbps. No upsampling, fake bitrate labels, DRM bypass, paywall bypass, or extraction from streaming-only sources.

## Web App hosting

The frontend is published from public/ and served as static files by Vercel's CDN; /api/* and /health are routed to the FastAPI serverless function.

## Serverless deploy

1. Import this repository into Vercel.
2. Add environment variables from .env.example in Vercel Project Settings. BOT_TOKEN and WEBHOOK_SECRET are required for Telegram. Add provider credentials for catalogues you want to search.
3. Set WEBAPP_URL to the deployed HTTPS origin and deploy.
4. Register the webhook by sending POST to `/api/setup-webhook` with header `X-Aurora-Setup-Secret: <WEBHOOK_SECRET>`. The endpoint securely calls Telegram `setWebhook`; it does not start polling or require a permanently running process. You can also use `python -m scripts.set_webhook` from a temporary Python environment.

API: POST /api/search, GET /api/providers, GET /api/download/audius/{track_id}, POST /api/webhook, GET /api/health.

Never commit real tokens or API secrets. See .env.example for names only.
