import asyncio
import hashlib
from contextlib import closing
import logging
import sqlite3
import os
import re
import tempfile
import time
import imageio_ffmpeg
from html import escape
from urllib.parse import urlparse

import httpx
from aiogram import Dispatcher, F
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    CallbackQuery, FSInputFile, InlineKeyboardButton,
    InlineKeyboardMarkup, Message, WebAppInfo,
)

from app.config import settings
from app.providers.audius import resolve_verified_download
from app.providers.ccmixter import resolve_download as resolve_ccmixter_download
from app.providers.jamendo import resolve_download as resolve_jamendo_download
from app.providers.freesound import resolve_download as resolve_freesound_download
from app.providers.loc import resolve_download as resolve_loc_download
from app.providers.soundcloud import resolve_download as resolve_soundcloud_download
from app.providers.europeana import resolve_download as resolve_europeana_download
from app.providers.uncommon_ear import resolve_download as resolve_uncommon_ear_download
from app.search import search_tracks

dp = Dispatcher()
DOWNLOAD_PATH = re.compile(r"^/api/download/(audius|archive|commons|openverse|ccmixter|jamendo|freesound|loc|soundcloud|europeana|uncommon-ear)/([A-Za-z0-9_.-]{1,180})$")
QUERY_RE = re.compile(r"(?m)^🔎 Запрос: (.*)$")
MAX_AUDIO_BYTES = 48 * 1024 * 1024
MAX_SOURCE_BYTES = 250 * 1024 * 1024
SEARCH_CACHE_TTL = 3600
SEARCH_CACHE: dict[tuple[int, str], tuple[float, list[dict]]] = {}
AUDIO_CACHE_DB = os.getenv("AUDIO_CACHE_DB_PATH", "/tmp/aurora_audio_cache.sqlite3")


def _audio_cache_key(provider: str, track_id: str, lossless: bool) -> str:
    return hashlib.sha256(f"{provider}:{track_id}:{int(lossless)}".encode()).hexdigest()


def _audio_cache_connection():
    os.makedirs(os.path.dirname(AUDIO_CACHE_DB) or ".", exist_ok=True)
    db = sqlite3.connect(AUDIO_CACHE_DB, timeout=10)
    db.execute("""CREATE TABLE IF NOT EXISTS telegram_audio_cache (
        cache_key TEXT PRIMARY KEY, file_id TEXT NOT NULL, media_type TEXT NOT NULL,
        updated_at INTEGER NOT NULL
    )""")
    return db


def _audio_cache_get_sync(cache_key: str):
    with closing(_audio_cache_connection()) as db, db:
        return db.execute(
            "SELECT file_id, media_type FROM telegram_audio_cache WHERE cache_key = ?",
            (cache_key,),
        ).fetchone()


def _audio_cache_put_sync(cache_key: str, file_id: str, media_type: str):
    with _audio_cache_connection() as db:
        db.execute(
            """INSERT OR REPLACE INTO telegram_audio_cache
               (cache_key, file_id, media_type, updated_at) VALUES (?, ?, ?, ?)""",
            (cache_key, file_id, media_type, int(time.time())),
        )


def _audio_cache_delete_sync(cache_key: str):
    if os.path.exists(AUDIO_CACHE_DB):
        with _audio_cache_connection() as db:
            db.execute("DELETE FROM telegram_audio_cache WHERE cache_key = ?", (cache_key,))


async def _audio_cache_get(cache_key: str):
    return await asyncio.to_thread(_audio_cache_get_sync, cache_key)


async def _audio_cache_put(cache_key: str, file_id: str, media_type: str):
    await asyncio.to_thread(_audio_cache_put_sync, cache_key, file_id, media_type)


async def _audio_cache_delete(cache_key: str):
    await asyncio.to_thread(_audio_cache_delete_sync, cache_key)



async def _cached_search(chat_id: int, query: str) -> list[dict]:
    key = (chat_id, query.casefold().strip())
    now = time.monotonic()
    cached = SEARCH_CACHE.get(key)
    if cached and now - cached[0] < SEARCH_CACHE_TTL:
        logging.info("search: cache hit chat_id=%s", chat_id)
        return cached[1]

    logging.info("search: cache miss chat_id=%s", chat_id)
    tracks = await search_tracks(query)
    SEARCH_CACHE[key] = (now, tracks)
    # Keep memory bounded on the free Render instance.
    for old_key, (created, _) in list(SEARCH_CACHE.items()):
        if now - created >= SEARCH_CACHE_TTL:
            SEARCH_CACHE.pop(old_key, None)
    while len(SEARCH_CACHE) > 100:
        oldest = min(SEARCH_CACHE, key=lambda item: SEARCH_CACHE[item][0])
        SEARCH_CACHE.pop(oldest, None)
    return tracks


def _query_from_message(message: Message) -> str:
    match = QUERY_RE.search(message.text or message.caption or "")
    return match.group(1).strip() if match else ""


def _duration(seconds) -> str:
    if not isinstance(seconds, int) or seconds <= 0:
        return ""
    return f"{seconds // 60}:{seconds % 60:02d}"


def _options(track: dict) -> list[dict]:
    return track.get("download_options") or []


def _best_option(track: dict, lossless_only: bool = False) -> dict | None:
    options = _options(track)
    valid = []
    for option in options:
        match = DOWNLOAD_PATH.fullmatch(option.get("url") or "")
        if match and (not lossless_only or option.get("lossless")):
            valid.append((option, match.group(1), match.group(2)))
    if not valid:
        return None
    # In normal mode never prefer a huge lossless original over an available
    # compressed version. Lossless is selected only when explicitly requested
    # or when the source has no compressed alternative.
    if not lossless_only:
        compressed = [row for row in valid if not row[0].get("lossless")]
        if compressed:
            valid = compressed
    option, provider, track_id = max(
        valid,
        key=lambda row: row[0].get("bitrate_kbps") or 0,
    )
    return {**option, "provider": provider, "track_id": track_id}


def _sort_tracks(tracks: list[dict], query: str, mode: str) -> list[dict]:
    if mode not in {"artist", "title"}:
        return tracks
    key = "artist" if mode == "artist" else "title"
    # These controls are explicit alphabetical sorts, not fuzzy relevance scores.
    return sorted(
        tracks,
        key=lambda track: str(track.get(key, "")).casefold().strip(),
    )


def _render_results(query: str, tracks: list[dict], page: int, mode: str, lossless_only: bool):
    # This bot is a downloader, not a metadata catalogue: never offer a
    # selectable result unless the source explicitly permits downloading and provides a file.
    tracks = [track for track in tracks if _best_option(track, lossless_only)]
    tracks = _sort_tracks(tracks, query, mode)
    pages = max(1, (len(tracks) + 9) // 10)
    page = max(0, min(page, pages - 1))
    current = tracks[page * 10:(page + 1) * 10]

    mode_label = {"relevance": "Релевантность", "artist": "Исполнитель", "title": "Название"}[mode]
    lines = [
        "🎧 <b>AURORA MUSIC · Результаты</b>",
        f"🔎 Запрос: <code>{escape(query)}</code>",
        f"Сортировка: <b>{mode_label}</b> · Lossless: <b>{'вкл' if lossless_only else 'выкл'}</b>",
        "",
    ]
    number_buttons = []
    for offset, track in enumerate(current):
        number = page * 10 + offset + 1
        title = escape(str(track.get("title") or "Без названия"))
        artist = escape(str(track.get("artist") or "Неизвестный исполнитель"))
        duration = _duration(track.get("duration_seconds"))
        option = _best_option(track, lossless_only)
        quality = ""
        if option:
            quality = " · Lossless" if option.get("lossless") else f" · {option.get('bitrate_kbps')} kbps"
        lines.append(f"<b>{number}. {title}</b> — {artist}{' · ' + duration if duration else ''}{quality}")
        number_buttons.append(InlineKeyboardButton(
            text=str(number),
            callback_data=f"pick:{offset}:{page}:{mode[0]}:{int(lossless_only)}",
        ))

    if not current:
        lines.append(
            "Не нашёл треков с прямой загрузкой, разрешённой источником. "
            "Попробуй другое название или исполнителя."
        )

    rows = [number_buttons[i:i + 5] for i in range(0, len(number_buttons), 5)]
    navigation = []
    if page > 0:
        navigation.append(InlineKeyboardButton(
            text="‹ Назад", callback_data=f"page:{page - 1}:{mode[0]}:{int(lossless_only)}"
        ))
    navigation.append(InlineKeyboardButton(text=f"{page + 1}/{pages}", callback_data="noop"))
    if page + 1 < pages:
        navigation.append(InlineKeyboardButton(
            text="Вперёд ›", callback_data=f"page:{page + 1}:{mode[0]}:{int(lossless_only)}"
        ))
    rows.append(navigation)
    rows.append([
        InlineKeyboardButton(text="По релевантности", callback_data=f"mode:r:{page}:{int(lossless_only)}"),
        InlineKeyboardButton(text="Artist", callback_data=f"mode:a:{page}:{int(lossless_only)}"),
        InlineKeyboardButton(text="Title", callback_data=f"mode:t:{page}:{int(lossless_only)}"),
    ])
    rows.append([
        InlineKeyboardButton(
            text=f"{'☑' if lossless_only else '□'} Lossless",
            callback_data=f"lossless:{page}:{mode[0]}:{int(not lossless_only)}",
        ),
    ])
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows), tracks


async def _search_and_render(message: Message, query: str, page: int = 0, mode: str = "relevance", lossless_only: bool = False):
    status = await message.answer("🔎 Ищу музыку…")
    try:
        tracks = await _cached_search(message.chat.id, query)
        text, keyboard, _ = _render_results(query, tracks, page, mode, lossless_only)
        await status.edit_text(text, reply_markup=keyboard, parse_mode=ParseMode.HTML, disable_web_page_preview=True)
    except Exception:
        await status.edit_text("Поиск временно недоступен. Попробуй немного позже.")


def _audio_extension(content_type: str, url: str, first_bytes: bytes) -> str:
    content_type = (content_type or "").split(";", 1)[0].strip().lower()
    by_type = {
        "audio/mpeg": ".mp3",
        "audio/mp3": ".mp3",
        "audio/mp4": ".m4a",
        "audio/x-m4a": ".m4a",
        "audio/flac": ".flac",
        "audio/x-flac": ".flac",
        "audio/wav": ".wav",
        "audio/x-wav": ".wav",
        "audio/aiff": ".aiff",
    }
    if content_type in by_type:
        return by_type[content_type]
    suffix = os.path.splitext(urlparse(url).path)[1].lower()
    if suffix in {".mp3", ".m4a", ".flac", ".wav", ".aiff", ".ogg"}:
        return suffix
    if first_bytes.startswith(b"ID3") or (
        len(first_bytes) > 1 and first_bytes[0] == 0xFF and first_bytes[1] & 0xE0 == 0xE0
    ):
        return ".mp3"
    if first_bytes.startswith(b"fLaC"):
        return ".flac"
    if first_bytes.startswith(b"RIFF") and first_bytes[8:12] == b"WAVE":
        return ".wav"
    if len(first_bytes) >= 8 and first_bytes[4:8] == b"ftyp":
        return ".m4a"
    if first_bytes.startswith(b"FORM"):
        return ".aiff"
    return ".bin"


async def _send_track(callback: CallbackQuery, track: dict, provider: str, track_id: str, lossless: bool = False) -> None:
    title = str(track.get("title") or "Unknown")[:64]
    artist = str(track.get("artist") or "Unknown")[:64]
    cache_key = _audio_cache_key(provider, track_id, lossless)
    logging.warning("SEND_DIAG entered provider=%s track_id=%s", provider, track_id)
    cache_started = time.monotonic()
    try:
        cached = await asyncio.wait_for(_audio_cache_get(cache_key), timeout=3.0)
        logging.warning("SEND_DIAG cache read finished hit=%s elapsed=%.3fs", bool(cached), time.monotonic() - cache_started)
    except Exception as exc:
        logging.warning("SEND_DIAG cache read skipped error=%s elapsed=%.3fs", type(exc).__name__, time.monotonic() - cache_started)
        cached = None

    if cached:
        cached_file_id, media_type = cached
        logging.info("audio cache: hit provider=%s track_id=%s", provider, track_id)
        try:
            if media_type == "audio":
                await callback.bot.send_audio(
                    chat_id=callback.message.chat.id, audio=cached_file_id,
                    title=title, performer=artist,
                )
            else:
                await callback.bot.send_document(
                    chat_id=callback.message.chat.id, document=cached_file_id,
                    caption=f"🎵 {title} — {artist}",
                )
            logging.info("audio cache: Telegram file_id sent successfully")
            return
        except TelegramBadRequest:
            logging.warning("audio cache: stale file_id; removing cache entry")
            await _audio_cache_delete(cache_key)

    logging.warning("SEND_DIAG cache miss; starting download track_id=%s", track_id)
    progress = await callback.message.answer("⬇️ Проверяю источник и загружаю аудиофайл…")
    logging.warning("SEND_DIAG progress message sent")
    temp_path = None
    compressed_path = None
    try:
        logging.info("download: resolving provider URL")
        if provider == "audius":
            destination = await resolve_verified_download(track_id)
        elif provider == "archive":
            from app.providers.internet_archive import resolve_download
            logging.warning("SEND_DIAG Archive.org resolver started")
            destination = await asyncio.wait_for(resolve_download(track_id), timeout=18.0)
            logging.warning("SEND_DIAG Archive.org resolver finished available=%s", bool(destination))
        elif provider == "commons":
            from app.providers.wikimedia_commons import resolve_download
            destination = await resolve_download(int(track_id))
        elif provider == "openverse":
            from app.providers.openverse import resolve_download
            destination = await resolve_download(track_id)
        elif provider == "ccmixter":
            destination = await resolve_ccmixter_download(track_id)
        elif provider == "jamendo":
            destination = await resolve_jamendo_download(track_id)
        elif provider == "freesound":
            destination = await resolve_freesound_download(track_id)
        elif provider == "loc":
            destination = await resolve_loc_download(track_id)
        elif provider == "soundcloud":
            destination = await resolve_soundcloud_download(track_id)
        elif provider == "europeana":
            destination = await resolve_europeana_download(track_id)
        elif provider == "uncommon-ear":
            destination = await resolve_uncommon_ear_download(track_id)
        else:
            destination = None
        logging.info("download: resolver finished provider=%s available=%s", provider, bool(destination))
        if not destination:
            await progress.edit_text(
                "Источник не предоставил доступную прямую загрузку этого трека "
                "в любом доступном качестве."
            )
            return

        parsed = urlparse(destination)
        if parsed.scheme != "https" or not parsed.netloc:
            await progress.edit_text("Источник вернул небезопасную ссылку. Файл не загружен.")
            return

        # Let Telegram fetch a public, authorized source URL itself. This avoids
        # downloading the whole file to Render and uploading the same bytes again.
        # If Telegram cannot fetch/parse this provider URL, continue with the
        # existing streamed-download + upload fallback below.
        try:
            logging.warning("SEND_DIAG Telegram URL fetch started")
            remote_message = await asyncio.wait_for(
                callback.bot.send_audio(
                    chat_id=callback.message.chat.id,
                    audio=destination,
                    title=title,
                    performer=artist,
                ),
                timeout=12.0,
            )
            logging.warning("SEND_DIAG Telegram URL fetch finished")
            if remote_message.audio and remote_message.audio.file_id:
                try:
                    await _audio_cache_put(cache_key, remote_message.audio.file_id, "audio")
                    logging.info("audio cache: saved Telegram file_id from direct URL delivery")
                except Exception:
                    logging.exception("audio cache: save after direct URL delivery failed")
            logging.info("delivery: Telegram-side URL fetch succeeded")
            await progress.delete()
            return
        except TelegramBadRequest as direct_error:
            logging.warning("SEND_DIAG Telegram URL fetch rejected; switching to streamed upload: %s", direct_error)
        except asyncio.TimeoutError:
            logging.warning("SEND_DIAG Telegram URL fetch timed out after 12s; switching to streamed upload")
        except Exception:
            logging.exception("SEND_DIAG Telegram URL fetch failed; switching to streamed upload")

        logging.warning("SEND_DIAG fallback HTTP GET starting")
        async with httpx.AsyncClient(timeout=httpx.Timeout(90, connect=15), follow_redirects=True) as client:
            async with client.stream("GET", destination) as response:
                logging.warning("SEND_DIAG fallback response received status=%s content_length=%s content_type=%s", response.status_code, response.headers.get("content-length"), response.headers.get("content-type"))
                logging.info("download: file response status=%s", response.status_code)
                response.raise_for_status()
                content_type = response.headers.get("content-type", "").lower()
                logging.info("download: content_type=%s", content_type)
                if not (content_type.startswith("audio/") or "octet-stream" in content_type):
                    await progress.edit_text("Источник вернул не аудиофайл. Выбери другой трек.")
                    return

                length = response.headers.get("content-length")
                expected_size = int(length) if length and length.isdigit() else 0
                if expected_size > MAX_SOURCE_BYTES:
                    await progress.edit_text("Исходный файл слишком большой для обработки (250 МБ). Выбери другую версию.")
                    return
                if expected_size > MAX_AUDIO_BYTES and lossless:
                    await progress.edit_text("Lossless-файл больше лимита Telegram (48 МБ). Отключи Lossless и выбери обычную версию.")
                    return

                # For known oversized files, pipe the source directly into FFmpeg.
                # This overlaps downloading and encoding instead of doing them sequentially.
                streamed_compression = expected_size > MAX_AUDIO_BYTES
                source_size = 0
                if streamed_compression:
                    await progress.edit_text("🎚 Скачиваю и сжимаю файл одновременно…")
                    fd, compressed_path = tempfile.mkstemp(suffix=".mp3")
                    os.close(fd)
                    process = await asyncio.create_subprocess_exec(
                        imageio_ffmpeg.get_ffmpeg_exe(), "-loglevel", "error", "-y",
                        "-i", "pipe:0", "-vn", "-codec:a", "libmp3lame",
                        "-b:a", "96k", "-compression_level", "0", "-ac", "2", "-ar", "44100", "-f", "mp3",
                        compressed_path,
                        stdin=asyncio.subprocess.PIPE,
                        stdout=asyncio.subprocess.DEVNULL,
                        stderr=asyncio.subprocess.DEVNULL,
                    )
                    try:
                        logging.warning("SEND_DIAG streamed compression started expected_size=%s", expected_size)
                        async for chunk in response.aiter_bytes(chunk_size=256 * 1024):
                            source_size += len(chunk)
                            if source_size and source_size % (5 * 1024 * 1024) < len(chunk):
                                logging.warning("SEND_DIAG streamed download progress bytes=%s", source_size)
                            if source_size > MAX_SOURCE_BYTES:
                                process.kill()
                                await process.wait()
                                await progress.edit_text("Исходный файл слишком большой для обработки (250 МБ). Выбери другую версию.")
                                return
                            process.stdin.write(chunk)
                            await process.stdin.drain()
                        process.stdin.close()
                        await process.wait()
                        logging.warning("SEND_DIAG streamed compression finished source_bytes=%s returncode=%s", source_size, process.returncode)
                    except Exception:
                        if process.returncode is None:
                            process.kill()
                            await process.wait()
                        raise
                    if process.returncode != 0 or not os.path.exists(compressed_path) or os.path.getsize(compressed_path) > MAX_AUDIO_BYTES:
                        await progress.edit_text("Не удалось уменьшить файл до лимита Telegram. Попробуй другую версию.")
                        return
                    extension = ".mp3"
                else:
                    iterator = response.aiter_bytes(chunk_size=256 * 1024)
                    try:
                        logging.warning("SEND_DIAG waiting for first audio chunk")
                        first_chunk = await anext(iterator)
                        logging.warning("SEND_DIAG first audio chunk received bytes=%s", len(first_chunk))
                    except StopAsyncIteration:
                        await progress.edit_text("Источник вернул пустой файл.")
                        return

                    extension = _audio_extension(content_type, destination, first_chunk)
                    with tempfile.NamedTemporaryFile(mode="wb", suffix=extension, delete=False) as audio_file:
                        temp_path = audio_file.name
                        source_size = len(first_chunk)
                        audio_file.write(first_chunk)
                        if source_size > MAX_SOURCE_BYTES:
                            await progress.edit_text("Исходный файл слишком большой для обработки (250 МБ). Выбери другую версию.")
                            return
                        async for chunk in iterator:
                            source_size += len(chunk)
                            if source_size and source_size % (5 * 1024 * 1024) < len(chunk):
                                logging.warning("SEND_DIAG file download progress bytes=%s", source_size)
                            if source_size > MAX_SOURCE_BYTES:
                                await progress.edit_text("Исходный файл слишком большой для обработки (250 МБ). Выбери другую версию.")
                                return
                            audio_file.write(chunk)

        logging.warning("SEND_DIAG source download finished bytes=%s", source_size)
        send_path = compressed_path or temp_path
        send_extension = ".mp3" if compressed_path else extension
        if temp_path and os.path.getsize(temp_path) > MAX_AUDIO_BYTES:
            if lossless:
                await progress.edit_text("Lossless-файл больше лимита Telegram (48 МБ). Отключи Lossless и выбери обычную версию.")
                return
            await progress.edit_text("🎚 Файл большой. Уменьшаю размер для отправки…")
            fd, compressed_path = tempfile.mkstemp(suffix=".mp3")
            os.close(fd)
            process = await asyncio.create_subprocess_exec(
                imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-i", temp_path, "-vn",
                "-codec:a", "libmp3lame", "-b:a", "96k", "-ac", "2",
                "-ar", "44100", "-f", "mp3", compressed_path,
                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE,
            )
            _, stderr = await process.communicate()
            if process.returncode != 0 or not os.path.exists(compressed_path) or os.path.getsize(compressed_path) > MAX_AUDIO_BYTES:
                logging.warning("Audio compression failed: %s", (stderr or b"").decode("utf-8", errors="replace")[-1200:])
                await progress.edit_text("Не удалось уменьшить файл до лимита Telegram. Попробуй другую версию.")
                return
            send_path = compressed_path
            send_extension = ".mp3"

        filename = f"{title} - {artist}{send_extension}"
        upload = FSInputFile(send_path, filename=filename, chunk_size=1024 * 1024)

        logging.warning("SEND_DIAG prepared upload source_bytes=%s upload_bytes=%s extension=%s", source_size, os.path.getsize(send_path), send_extension)
        logging.info("download: received bytes=%s sent_bytes=%s extension=%s", source_size, os.path.getsize(send_path), send_extension)
        logging.warning("SEND_DIAG Telegram file upload starting")
        if send_extension in {".mp3", ".m4a"}:
            try:
                sent_message = await callback.bot.send_audio(
                    chat_id=callback.message.chat.id,
                    audio=upload,
                    title=title,
                    performer=artist,
                )
                media_type = "audio"
                sent_media = sent_message.audio
            except TelegramBadRequest:
                sent_message = await callback.bot.send_document(
                    chat_id=callback.message.chat.id,
                    document=FSInputFile(send_path, filename=filename, chunk_size=1024 * 1024),
                )
                media_type = "document"
                sent_media = sent_message.document
        else:
            sent_message = await callback.bot.send_document(
                chat_id=callback.message.chat.id,
                document=upload,
                caption=f"🎵 {title} — {artist}",
            )
            media_type = "document"
            sent_media = sent_message.document
        if sent_media and sent_media.file_id:
            try:
                await _audio_cache_put(cache_key, sent_media.file_id, media_type)
                logging.info("audio cache: saved Telegram file_id provider=%s track_id=%s", provider, track_id)
            except Exception:
                logging.exception("audio cache: save failed")
        logging.warning("SEND_DIAG Telegram file upload completed")
        logging.info("download: Telegram upload completed")
        await progress.delete()
    finally:
        for path in (temp_path, compressed_path):
            if path:
                try:
                    os.unlink(path)
                except OSError:
                    logging.exception("Could not remove temporary audio file")


@dp.message(CommandStart())
async def start(message: Message) -> None:
    text = (
        "🎧 <b>AURORA MUSIC</b>\n\n"
        "Просто отправь название песни или исполнителя. Покажу 10 совпадений, "
        "а выбранный аудиофайл отправлю прямо в этот чат.\n\n"
        "Команда /help — помощь."
    )
    if settings.webapp_url:
        keyboard = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="Открыть сайт AURORA MUSIC", web_app=WebAppInfo(url=settings.webapp_url))
        ]])
        await message.answer(text, reply_markup=keyboard, parse_mode=ParseMode.HTML)
    else:
        await message.answer(text, parse_mode=ParseMode.HTML)


@dp.message(Command("help"))
async def help_command(message: Message) -> None:
    await message.answer(
        "Отправь название трека или исполнителя. Выбери номер в списке. "
        "Кнопка Lossless оставляет только lossless-версии. Скачивание доступно "
        "если источник явно разрешает скачивание. Поддерживается любое качество оригинального файла.",
    )


@dp.callback_query(F.data == "noop")
async def noop(callback: CallbackQuery) -> None:
    await callback.answer()


@dp.callback_query(F.data.startswith("page:"))
async def page_callback(callback: CallbackQuery) -> None:
    _, page, mode_code, lossless = (callback.data or "").split(":")
    query = _query_from_message(callback.message)
    if not query:
        await callback.answer("Не удалось восстановить поисковый запрос.", show_alert=True)
        return
    mode = {"r": "relevance", "a": "artist", "t": "title"}.get(mode_code, "relevance")
    await callback.answer("Загружаю страницу…")
    tracks = await _cached_search(callback.message.chat.id, query)
    text, keyboard, _ = _render_results(query, tracks, int(page), mode, lossless == "1")
    await callback.message.edit_text(text, reply_markup=keyboard, parse_mode=ParseMode.HTML, disable_web_page_preview=True)


@dp.callback_query(F.data.startswith("mode:"))
async def mode_callback(callback: CallbackQuery) -> None:
    _, mode_code, page, lossless = (callback.data or "").split(":")
    query = _query_from_message(callback.message)
    if not query:
        await callback.answer("Не удалось восстановить запрос.", show_alert=True)
        return
    mode = {"r": "relevance", "a": "artist", "t": "title"}.get(mode_code, "relevance")
    await callback.answer()
    tracks = await _cached_search(callback.message.chat.id, query)
    text, keyboard, _ = _render_results(query, tracks, int(page), mode, lossless == "1")
    await callback.message.edit_text(text, reply_markup=keyboard, parse_mode=ParseMode.HTML, disable_web_page_preview=True)


@dp.callback_query(F.data.startswith("lossless:"))
async def lossless_callback(callback: CallbackQuery) -> None:
    _, page, mode_code, enabled = (callback.data or "").split(":")
    query = _query_from_message(callback.message)
    if not query:
        await callback.answer("Не удалось восстановить запрос.", show_alert=True)
        return
    mode = {"r": "relevance", "a": "artist", "t": "title"}.get(mode_code, "relevance")
    await callback.answer()
    tracks = await _cached_search(callback.message.chat.id, query)
    text, keyboard, _ = _render_results(query, tracks, int(page), mode, enabled == "1")
    await callback.message.edit_text(text, reply_markup=keyboard, parse_mode=ParseMode.HTML, disable_web_page_preview=True)


@dp.callback_query(F.data.startswith("pick:"))
async def pick_result(callback: CallbackQuery) -> None:
    logging.warning("PICK_DIAG handler entered data=%s", callback.data)
    try:
        _, offset, page, mode_code, lossless = (callback.data or "").split(":")
        query = _query_from_message(callback.message)
        if not query:
            logging.warning("PICK_DIAG query missing from result message")
            await callback.answer("Не удалось восстановить поисковый запрос.", show_alert=True)
            return
        mode = {"r": "relevance", "a": "artist", "t": "title"}.get(mode_code, "relevance")
        try:
            logging.warning("PICK_DIAG acknowledging callback")
            await callback.answer("Проверяю выбранный трек…")
            logging.warning("PICK_DIAG callback acknowledged")
        except TelegramBadRequest as ack_error:
            logging.warning("pick: callback acknowledgement expired; continuing: %s", ack_error)
        logging.warning("PICK_DIAG search started query=%r", query)
        tracks = await _cached_search(callback.message.chat.id, query)
        logging.warning("PICK_DIAG search finished raw_tracks=%s", len(tracks))
        tracks = [track for track in tracks if _best_option(track, lossless == "1")]
        logging.warning("PICK_DIAG downloadable tracks=%s", len(tracks))
        tracks = _sort_tracks(tracks, query, mode)
        index = int(page) * 10 + int(offset)
        if index < 0 or index >= len(tracks):
            await callback.message.answer("Этот результат больше не найден. Повтори поиск.")
            return
        track = tracks[index]
        logging.warning("PICK_DIAG selected title=%r artist=%r", track.get("title"), track.get("artist"))
        option = _best_option(track, lossless == "1")
        if not option:
            logging.warning("pick: selected result has no permitted download option")
            await callback.message.answer(
                "Для этого результата нет разрешённой загрузки в любом доступном качестве."
            )
            return
        logging.warning("PICK_DIAG entering send_track provider=%s track_id=%s", option["provider"], option["track_id"])
        await _send_track(callback, track, option["provider"], option["track_id"], bool(option.get("lossless")))
        logging.warning("PICK_DIAG send_track returned")
    except Exception as exc:
        logging.exception("AURORA MUSIC pick handler failed")
        try:
            await callback.message.answer(
                f"Не удалось обработать выбор трека: {type(exc).__name__}. Попробуй ещё раз."
            )
        except Exception:
            logging.exception("Could not send pick failure notice")
        try:
            await callback.answer("Не удалось обработать трек. Попробуй ещё раз.", show_alert=True)
        except Exception:
            pass


@dp.message()
async def text_message(message: Message) -> None:
    query = (message.text or "").strip()
    if not query or query.startswith("/"):
        return
    await _search_and_render(message, " ".join(query.split())[:160])
