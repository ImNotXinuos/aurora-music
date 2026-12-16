# AURORA MUSIC

Telegram music finder + Web App. The bot uses Telegram Webhooks on serverless functions: no polling process, VPS, or device that must remain powered on. Vercel runs the code on demand.

## Catalogue and downloads

- **Audius**: public read-only search. Add `AUDIUS_API_KEY` for higher API limits. A download option is returned only when Audius metadata explicitly allows downloading, the track is not download-gated, and original-file inspection reports at least 256 kbps or a lossless format. The download endpoint rechecks these conditions before redirecting to Audius' official download endpoint.
- **SoundCloud**: official public catalogue search using OAuth Client Credentials. Set `SOUNDCLOUD_CLIENT_ID` and `SOUNDCLOUD_CLIENT_SECRET`; the app obtains and caches an app access token in each warm serverless instance. An existing `SOUNDCLOUD_ACCESS_TOKEN` can also be supplied, but it may expire. SoundCloud currently requires an Artist Pro subscription to register API credentials. Search results link to SoundCloud; no download is offered because the API response does not establish original-file bitrate and download permission together.
- **YouTube**: official Data API v3 search. Set `YOUTUBE_API_KEY`. Search results include duration fetched with `videos.list` and link to YouTube. No audio extraction or rights circumvention.
- **Spotify**: official catalogue metadata search via Client Credentials. Set `SPOTIFY_CLIENT_ID` and `SPOTIFY_CLIENT_SECRET`. The app caches the app access token in each warm serverless instance. Spotify app registration and API access are subject to Spotify's current account and development-mode requirements. Results link to Spotify; the API does not provide downloadable audio.

Downloads below 256 kbps are not offered. Unknown quality is not treated as 256 kbps. No upsampling, fake bitrate labels, DRM bypass, paywall bypass, or extraction from streaming-only sources. At present, verified direct downloads are implemented for eligible Audius tracks only.

## Environment variables

Set provider credentials privately in Vercel Project Settings → Environment Variables, then redeploy. Never commit real tokens or API secrets. Use the exact names in `.env.example`.

## Web App hosting

The frontend is published from public/ and served as static files by Vercel's CDN; /api/* and /health are routed to the FastAPI serverless function.

## Serverless deploy

1. Import this repository into Vercel.
2. Add environment variables from .env.example in Vercel Project Settings. BOT_TOKEN and WEBHOOK_SECRET are required for Telegram. Add provider credentials for catalogues you want to search.
3. Set WEBAPP_URL to the deployed HTTPS origin and deploy.
4. Register the webhook by sending POST to `/api/setup-webhook` with header `X-Aurora-Setup-Secret: <WEBHOOK_SECRET>`. The endpoint securely calls Telegram `setWebhook`; it does not start polling or require a permanently running process. You can also use `python -m scripts.set_webhook` from a temporary Python environment.

API: POST /api/search, GET /api/providers, GET /api/download/audius/{track_id}, POST /api/webhook, GET /api/health.

## Provider references

- [Audius API](https://docs.audius.co/api/)
- [SoundCloud API authentication and search](https://developers.soundcloud.com/docs)
- [YouTube Data API search](https://developers.google.com/youtube/data/reference/rest/v3/search/list)
- [YouTube video details](https://developers.google.com/youtube/data/reference/rest/v3/videos/list)
- [Spotify Search API](https://developer.spotify.com/documentation/web-api/reference/search)
