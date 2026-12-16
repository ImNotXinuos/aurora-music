import re
from html import escape
from urllib.parse import urlparse

from aiogram import Dispatcher, F
from aiogram.filters import CommandStart, Command
from aiogram.types import (
    Message, CallbackQuery, WebAppInfo, InlineKeyboardMarkup, InlineKeyboardButton,
)
from aiogram.enums import ParseMode

from app.config import settings
from app.search import search_tracks
from app.providers.audius import resolve_verified_download

dp = Dispatcher()
DOWNLOAD_PATH = re.compile(r"^/api/download/audius/([A-Za-z0-9_-]{1,100})$")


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
        "Отправь название песни или исполнителя — найду совпадения. "
        "Если скачивание доступно, пришлю аудиофайл прямо сюда."
    )
    if settings.webapp_url:
        keyboard = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(
                text="Открыть сайт AURORA MUSIC",
                web_app=WebAppInfo(url=settings.webapp_url),
            )
        ]])
        await message.answer(text, reply_markup=keyboard, parse_mode=ParseMode.HTML)
    else:
        await message.answer(text, parse_mode=ParseMode.HTML)


@dp.message(Command("help"))
async def help_command(message: Message) -> None:
    await message.answer(
        "Отправь название трека или исполнителя. Если автор разрешил скачивание "
        "и оригинал доступен в качестве 256 kbps или lossless, появится кнопка "
        "«Скачать» — файл придёт прямо в этот чат.",
        parse_mode=ParseMode.HTML,
    )


@dp.callback_query(F.data.startswith("dl:"))
async def download_track(callback: CallbackQuery) -> None:
    track_id = (callback.data or "")[3:]
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", track_id):
        await callback.answer("Некорректная ссылка на трек.", show_alert=True)
        return

    await callback.answer("Проверяю оригинал и готовлю аудиофайл…")
    try:
        destination = await resolve_verified_download(track_id)
        if not destination:
            await callback.message.answer(
                "Не удалось скачать этот трек: автор не разрешил загрузку "
                "или качество оригинала не подтверждено (нужно 256 kbps+ или lossless)."
            )
            return

        await callback.bot.send_audio(
            chat_id=callback.message.chat.id,
            audio=destination,
            title="AURORA MUSIC",
        )
    except Exception:
        await callback.message.answer(
            "Telegram не смог получить аудиофайл от источника. Попробуй другой трек."
        )


@dp.message()
async def text_message(message: Message) -> None:
    query = (message.text or "").strip()
    if not query or query.startswith("/"):
        return

    status = await message.answer("🔎 Ищу музыку…")
    try:
        tracks = await search_tracks(query)
        if not tracks:
            await status.edit_text(
                "Ничего не найдено. Попробуй другое написание или добавь имя исполнителя.",
                parse_mode=ParseMode.HTML,
            )
            return

        lines = ["🎧 <b>Результаты поиска</b>", ""]
        buttons = []
        for i, track in enumerate(tracks[:8], 1):
            title = escape(track["title"])
            artist = escape(track["artist"])
            duration = track.get("duration_seconds")
            length = f" · {duration // 60}:{duration % 60:02d}" if duration else ""
            options = track.get("download_options", [])
            lines.append(f"<b>{i}. {title}</b> — {artist}{length}")

            if options:
                option = max(
                    options,
                    key=lambda item: (bool(item.get("lossless")), item.get("bitrate_kbps") or 0),
                )
                match = DOWNLOAD_PATH.fullmatch(option.get("url") or "")
                if match:
                    quality = "Lossless" if option.get("lossless") else f'{option.get("bitrate_kbps")} kbps'
                    buttons.append([InlineKeyboardButton(
                        text=f"⬇️ Скачать №{i} · {quality}",
                        callback_data=f"dl:{match.group(1)}",
                    )])
                    lines.append(f"   <i>Скачивание доступно · {quality}</i>")
                else:
                    lines.append("   <i>Скачивание недоступно</i>")
            else:
                lines.append("   <i>Пока только информация о треке — прямое скачивание не разрешено или качество не подтверждено</i>")
            lines.append("")

        markup = InlineKeyboardMarkup(inline_keyboard=buttons) if buttons else None
        await status.edit_text(
            "\n".join(lines).strip(),
            reply_markup=markup,
            disable_web_page_preview=True,
            parse_mode=ParseMode.HTML,
        )
    except Exception:
        await status.edit_text(
            "Поиск временно недоступен. Попробуй немного позже.",
            parse_mode=ParseMode.HTML,
        )
