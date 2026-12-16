import html
import re
from difflib import SequenceMatcher
from html import escape
from urllib.parse import urlparse

import httpx
from aiogram import Dispatcher, F
from aiogram.enums import ParseMode
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    BufferedInputFile, CallbackQuery, InlineKeyboardButton,
    InlineKeyboardMarkup, Message, WebAppInfo,
)

from app.config import settings
from app.providers.audius import resolve_verified_download
from app.search import search_tracks

dp = Dispatcher()
DOWNLOAD_PATH = re.compile(r"^/api/download/audius/([A-Za-z0-9_-]{1,100})$")
QUERY_RE = re.compile(r"🔎 Запрос: <code>(.*?)</code>")
FAV_HEADER = "AURORA_MUSIC_FAVORITES_V1"
MAX_AUDIO_BYTES = 49 * 1024 * 1024


def _query_from_message(message: Message) -> str:
    match = QUERY_RE.search(message.text or message.caption or "")
    return html.unescape(match.group(1)) if match else ""


def _duration(seconds) -> str:
    if not isinstance(seconds, int) or seconds <= 0:
        return ""
    return f"{seconds // 60}:{seconds % 60:02d}"


def _options(track: dict) -> list[dict]:
    return track.get("download_options") or []


def _best_option(track: dict) -> dict | None:
    options = _options(track)
    valid = []
    for option in options:
        match = DOWNLOAD_PATH.fullmatch(option.get("url") or "")
        if match:
            valid.append((option, match.group(1)))
    if not valid:
        return None
    option, track_id = max(
        valid,
        key=lambda pair: (bool(pair[0].get("lossless")), pair[0].get("bitrate_kbps") or 0),
    )
    return {**option, "track_id": track_id}


def _sort_tracks(tracks: list[dict], query: str, mode: str) -> list[dict]:
    if mode not in {"artist", "title"}:
        return tracks
    needle = query.casefold().strip()
    key = "artist" if mode == "artist" else "title"
    return sorted(
        tracks,
        key=lambda track: SequenceMatcher(None, needle, str(track.get(key, "")).casefold()).ratio(),
        reverse=True,
    )


def _render_results(query: str, tracks: list[dict], page: int, mode: str, lossless_only: bool):
    if lossless_only:
        tracks = [track for track in tracks if any(option.get("lossless") for option in _options(track))]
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
        option = _best_option(track)
        quality = ""
        if option:
            quality = " · Lossless" if option.get("lossless") else f" · {option.get('bitrate_kbps')} kbps"
        lines.append(f"<b>{number}. {title}</b> — {artist}{' · ' + duration if duration else ''}{quality}")
        number_buttons.append(InlineKeyboardButton(
            text=str(number),
            callback_data=f"pick:{offset}:{page}:{mode[0]}:{int(lossless_only)}",
        ))

    if not current:
        lines.append("Ничего не найдено с выбранными фильтрами.")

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
        InlineKeyboardButton(text="❤️ Избранное", callback_data="favorites"),
    ])
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows), tracks


async def _search_and_render(message: Message, query: str, page: int = 0, mode: str = "relevance", lossless_only: bool = False):
    status = await message.answer("🔎 Ищу музыку…")
    try:
        tracks = await search_tracks(query)
        text, keyboard, _ = _render_results(query, tracks, page, mode, lossless_only)
        await status.edit_text(text, reply_markup=keyboard, parse_mode=ParseMode.HTML, disable_web_page_preview=True)
    except Exception:
        await status.edit_text("Поиск временно недоступен. Попробуй немного позже.")


async def _favorites_message(bot, chat_id: int) -> Message | None:
    chat = await bot.get_chat(chat_id)
    pinned = chat.pinned_message
    if pinned and (pinned.text or "").startswith(FAV_HEADER):
        return pinned
    return None


async def _read_favorites(bot, chat_id: int) -> list[tuple[str, str, str]]:
    message = await _favorites_message(bot, chat_id)
    if not message or not message.text:
        return []
    rows = []
    for line in message.text.splitlines()[1:]:
        parts = line.split("|", 2)
        if len(parts) == 3 and re.fullmatch(r"[A-Za-z0-9_-]{1,100}", parts[0]):
            rows.append((parts[0], parts[1], parts[2]))
    return rows


async def _write_favorites(bot, chat_id: int, rows: list[tuple[str, str, str]]) -> None:
    rows = rows[:50]
    body = FAV_HEADER + "\n" + "\n".join(f"{track_id}|{title[:120]}|{artist[:100]}" for track_id, title, artist in rows)
    existing = await _favorites_message(bot, chat_id)
    if existing:
        await existing.edit_text(body)
        return
    created = await bot.send_message(chat_id, body, disable_notification=True)
    await bot.pin_chat_message(chat_id, created.message_id, disable_notification=True)


async def _send_track(callback: CallbackQuery, track: dict, track_id: str) -> None:
    destination = await resolve_verified_download(track_id)
    if not destination:
        await callback.message.answer(
            "Скачивание недоступно: автор не разрешил загрузку или оригинал не подтверждён как 256 kbps+ / lossless."
        )
        return

    parsed = urlparse(destination)
    if parsed.scheme != "https" or not parsed.netloc:
        await callback.message.answer("Источник вернул небезопасную ссылку. Файл не загружен.")
        return

    async with httpx.AsyncClient(timeout=60, follow_redirects=True) as client:
        async with client.stream("GET", destination) as response:
            response.raise_for_status()
            content_type = response.headers.get("content-type", "").lower()
            if not (content_type.startswith("audio/") or "octet-stream" in content_type):
                await callback.message.answer("Источник вернул не аудиофайл. Попробуй другой трек.")
                return
            chunks = []
            size = 0
            async for chunk in response.aiter_bytes():
                size += len(chunk)
                if size > MAX_AUDIO_BYTES:
                    await callback.message.answer("Файл слишком большой для отправки через Telegram.")
                    return
                chunks.append(chunk)

    data = b"".join(chunks)
    if not data:
        await callback.message.answer("Источник вернул пустой файл.")
        return

    title = str(track.get("title") or "Unknown")[:64]
    artist = str(track.get("artist") or "Unknown")[:64]
    audio = BufferedInputFile(data, filename="aurora_music_audio")
    controls = [InlineKeyboardButton(text="✖️", callback_data="audio:delete")]
    if len(track_id) <= 48:
        controls = [
            InlineKeyboardButton(text="❤️", callback_data=f"fav:add:{track_id}"),
            InlineKeyboardButton(text="💔", callback_data=f"fav:remove:{track_id}"),
            *controls,
        ]
    await callback.bot.send_audio(
        chat_id=callback.message.chat.id,
        audio=audio,
        title=title,
        performer=artist,
        caption=f"<b>{escape(title)}</b> — {escape(artist)}",
        parse_mode=ParseMode.HTML,
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[controls]),
    )


@dp.message(CommandStart())
async def start(message: Message) -> None:
    text = (
        "🎧 <b>AURORA MUSIC</b>\n\n"
        "Просто отправь название песни или исполнителя. Покажу 10 совпадений, "
        "а выбранный аудиофайл отправлю прямо в этот чат.\n\n"
        "Команды: /favorites — избранное · /help — помощь."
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
        "только если источник разрешает его и качество оригинала подтверждено: 256 kbps+ или lossless.\n"
        "/favorites — избранное.",
    )


@dp.message(Command("favorites"))
async def favorites_command(message: Message) -> None:
    rows = await _read_favorites(message.bot, message.chat.id)
    if not rows:
        await message.answer("❤️ Избранное пока пусто. Добавляй треки кнопкой ❤️ под аудиофайлом.")
        return
    lines = ["❤️ <b>Избранное AURORA MUSIC</b>", ""]
    buttons = []
    for i, (track_id, title, artist) in enumerate(rows[:50], 1):
        lines.append(f"<b>{i}. {escape(title)}</b> — {escape(artist)}")
        buttons.append([InlineKeyboardButton(text=f"⬇️ {i}. {title[:35]}", callback_data=f"favget:{track_id}")])
    await message.answer("\n".join(lines), reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons), parse_mode=ParseMode.HTML)


@dp.callback_query(F.data == "noop")
async def noop(callback: CallbackQuery) -> None:
    await callback.answer()


@dp.callback_query(F.data == "favorites")
async def favorites_button(callback: CallbackQuery) -> None:
    await callback.answer()
    rows = await _read_favorites(callback.bot, callback.message.chat.id)
    if not rows:
        await callback.message.answer("❤️ Избранное пока пусто.")
        return
    lines = ["❤️ <b>Избранное AURORA MUSIC</b>", ""]
    buttons = []
    for i, (track_id, title, artist) in enumerate(rows[:50], 1):
        lines.append(f"<b>{i}. {escape(title)}</b> — {escape(artist)}")
        buttons.append([InlineKeyboardButton(text=f"⬇️ {i}. {title[:35]}", callback_data=f"favget:{track_id}")])
    await callback.message.answer("\n".join(lines), reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons), parse_mode=ParseMode.HTML)


@dp.callback_query(F.data.startswith("fav:add:"))
async def favorite_add(callback: CallbackQuery) -> None:
    track_id = (callback.data or "").split(":", 2)[2]
    rows = await _read_favorites(callback.bot, callback.message.chat.id)
    if not any(row[0] == track_id for row in rows):
        title, artist = "Трек", "AURORA MUSIC"
        # Metadata is copied from the originating audio message when available.
        caption = callback.message.caption or ""
        if " — " in caption:
            title, artist = caption.split(" — ", 1)
        rows.insert(0, (track_id, title[:120], artist[:100]))
        await _write_favorites(callback.bot, callback.message.chat.id, rows)
    await callback.answer("Добавлено в избранное ❤️", show_alert=False)


@dp.callback_query(F.data.startswith("fav:remove:"))
async def favorite_remove(callback: CallbackQuery) -> None:
    track_id = (callback.data or "").split(":", 2)[2]
    rows = [row for row in await _read_favorites(callback.bot, callback.message.chat.id) if row[0] != track_id]
    if rows:
        await _write_favorites(callback.bot, callback.message.chat.id, rows)
    else:
        existing = await _favorites_message(callback.bot, callback.message.chat.id)
        if existing:
            await existing.edit_text(FAV_HEADER)
    await callback.answer("Удалено из избранного 💔")


@dp.callback_query(F.data == "audio:delete")
async def delete_audio(callback: CallbackQuery) -> None:
    await callback.answer("Удаляю аудиосообщение")
    await callback.message.delete()


@dp.callback_query(F.data.startswith("favget:"))
async def favorite_download(callback: CallbackQuery) -> None:
    track_id = (callback.data or "").split(":", 1)[1]
    await callback.answer("Проверяю оригинал…")
    try:
        destination = await resolve_verified_download(track_id)
        if not destination:
            await callback.message.answer("Этот трек больше недоступен для скачивания.")
            return
        async with httpx.AsyncClient(timeout=60, follow_redirects=True) as client:
            response = await client.get(destination)
            response.raise_for_status()
            if len(response.content) > MAX_AUDIO_BYTES:
                await callback.message.answer("Файл слишком большой для Telegram.")
                return
        await callback.bot.send_audio(
            chat_id=callback.message.chat.id,
            audio=BufferedInputFile(response.content, filename="aurora_music_audio"),
            title="AURORA MUSIC",
        )
    except Exception:
        await callback.message.answer("Не удалось получить аудиофайл. Попробуй позже.")


@dp.callback_query(F.data.startswith("page:"))
async def page_callback(callback: CallbackQuery) -> None:
    _, page, mode_code, lossless = (callback.data or "").split(":")
    query = _query_from_message(callback.message)
    if not query:
        await callback.answer("Не удалось восстановить поисковый запрос.", show_alert=True)
        return
    mode = {"r": "relevance", "a": "artist", "t": "title"}.get(mode_code, "relevance")
    await callback.answer("Загружаю страницу…")
    tracks = await search_tracks(query)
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
    tracks = await search_tracks(query)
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
    tracks = await search_tracks(query)
    text, keyboard, _ = _render_results(query, tracks, int(page), mode, enabled == "1")
    await callback.message.edit_text(text, reply_markup=keyboard, parse_mode=ParseMode.HTML, disable_web_page_preview=True)


@dp.callback_query(F.data.startswith("pick:"))
async def pick_result(callback: CallbackQuery) -> None:
    _, offset, page, mode_code, lossless = (callback.data or "").split(":")
    query = _query_from_message(callback.message)
    if not query:
        await callback.answer("Не удалось восстановить запрос.", show_alert=True)
        return
    mode = {"r": "relevance", "a": "artist", "t": "title"}.get(mode_code, "relevance")
    await callback.answer("Проверяю выбранный трек…")
    tracks = await search_tracks(query)
    if lossless == "1":
        tracks = [track for track in tracks if any(option.get("lossless") for option in _options(track))]
    tracks = _sort_tracks(tracks, query, mode)
    index = int(page) * 10 + int(offset)
    if index < 0 or index >= len(tracks):
        await callback.message.answer("Этот результат больше не найден. Повтори поиск.")
        return
    track = tracks[index]
    option = _best_option(track)
    if not option:
        await callback.message.answer(
            "Для этого результата нет разрешённой загрузки в подтверждённом качестве 256 kbps+ или lossless."
        )
        return
    try:
        await _send_track(callback, track, option["track_id"])
    except Exception:
        await callback.message.answer("Не удалось получить аудиофайл от источника. Попробуй другой результат.")


@dp.message()
async def text_message(message: Message) -> None:
    query = (message.text or "").strip()
    if not query or query.startswith("/"):
        return
    await _search_and_render(message, query[:160])
