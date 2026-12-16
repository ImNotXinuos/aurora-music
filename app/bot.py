from html import escape
from urllib.parse import urlparse

from aiogram import Dispatcher
from aiogram.filters import CommandStart, Command
from aiogram.types import (
    Message, WebAppInfo, InlineKeyboardMarkup, InlineKeyboardButton,
)
from aiogram.enums import ParseMode

from app.config import settings
from app.search import search_tracks

dp = Dispatcher()


def safe_https(url: str | None) -> str | None:
    if not url:
        return None
    try:
        parsed = urlparse(url)
        return url if parsed.scheme == "https" and parsed.netloc else None
    except ValueError:
        return None


@dp.message(CommandStart())
async def start(message: Message) -> None:
    text = (
        "🎧 <b>AURORA MUSIC</b>\n\n"
        "Отправь название песни или исполнителя — я поищу совпадения "
        "в подключённых музыкальных каталогах."
    )
    if settings.webapp_url:
        keyboard = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(
                text="Открыть AURORA MUSIC",
                web_app=WebAppInfo(url=settings.webapp_url),
            )
        ]])
        await message.answer(text, reply_markup=keyboard, parse_mode=ParseMode.HTML)
    else:
        await message.answer(text, parse_mode=ParseMode.HTML)


@dp.message(Command("help"))
async def help_command(message: Message) -> None:
    await message.answer(
        "Отправь название трека или исполнителя для поиска. /start — открыть Web App.",
        parse_mode=ParseMode.HTML,
    )


@dp.message()
async def text_message(message: Message) -> None:
    query = (message.text or "").strip()
    if not query or query.startswith("/"):
        return

    status = await message.answer("🔎 Ищу в музыкальных каталогах…")
    try:
        tracks = await search_tracks(query)
        if not tracks:
            await status.edit_text(
                "Ничего не найдено. Попробуй другое написание или добавь имя исполнителя.",
                parse_mode=ParseMode.HTML,
            )
            return

        lines = ["🎧 <b>Результаты поиска</b>"]
        buttons = []
        for i, track in enumerate(tracks[:8], 1):
            title = escape(track["title"])
            artist = escape(track["artist"])
            duration = track.get("duration_seconds")
            length = f" · {duration // 60}:{duration % 60:02d}" if duration else ""
            lines.append(f"\n<b>{i}. {title}</b> — {artist}{length}")

            source_buttons = []
            for source in track.get("sources", []):
                url = safe_https(source.get("url"))
                if url:
                    source_buttons.append(
                        InlineKeyboardButton(text=source["name"][:30], url=url)
                    )
            if source_buttons:
                buttons.append(source_buttons[:2])

            download_buttons = []
            for option in track.get("download_options", []):
                quality = "Lossless" if option.get("lossless") else f'{option.get("bitrate_kbps")} kbps'
                download_url = option.get("url") or ""
                if download_url.startswith("/api/download/") and settings.webapp_url:
                    download_url = settings.webapp_url.rstrip("/") + download_url
                download_url = safe_https(download_url)
                if download_url:
                    download_buttons.append(
                        InlineKeyboardButton(text=f"Скачать · {quality}"[:60], url=download_url)
                    )
            if download_buttons:
                buttons.append(download_buttons[:2])
                lines.append("Доступно скачивание: " + ", ".join(
                    "Lossless" if item.get("lossless") else f'{item.get("bitrate_kbps")} kbps'
                    for item in track["download_options"]
                ))

        markup = InlineKeyboardMarkup(inline_keyboard=buttons) if buttons else None
        await status.edit_text(
            "\n".join(lines),
            reply_markup=markup,
            disable_web_page_preview=True,
            parse_mode=ParseMode.HTML,
        )
    except Exception:
        await status.edit_text(
            "Поиск временно недоступен. Попробуй немного позже.",
            parse_mode=ParseMode.HTML,
        )
