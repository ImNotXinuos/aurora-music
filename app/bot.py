from html import escape
from aiogram import Dispatcher
from aiogram.filters import CommandStart, Command
from aiogram.types import Message, WebAppInfo, InlineKeyboardMarkup, InlineKeyboardButton
from app.config import settings
from app.search import search_tracks

dp = Dispatcher()

@dp.message(CommandStart())
async def start(message: Message) -> None:
    text = "🎧 <b>AURORA MUSIC</b>\n\nОтправь название песни или исполнителя — я поищу совпадения в подключённых музыкальных каталогах."
    if settings.webapp_url:
        keyboard = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="Открыть AURORA MUSIC", web_app=WebAppInfo(url=settings.webapp_url))]])
        await message.answer(text, reply_markup=keyboard)
    else:
        await message.answer(text)

@dp.message(Command("help"))
async def help_command(message: Message) -> None:
    await message.answer("Отправь название трека или исполнителя для поиска. /start — открыть Web App.")

@dp.message()
async def text_message(message: Message) -> None:
    query = (message.text or "").strip()
    if not query or query.startswith("/"):
        return
    status = await message.answer("🔎 Ищу в музыкальных каталогах…")
    try:
        tracks = await search_tracks(query)
        if not tracks:
            await status.edit_text("Ничего не найдено. Попробуй другое написание или добавь имя исполнителя.")
            return
        lines = ["🎧 <b>Результаты поиска</b>"]
        for i, track in enumerate(tracks[:8], 1):
            title = escape(track["title"])
            artist = escape(track["artist"])
            duration = track.get("duration_seconds")
            length = f" · {duration // 60}:{duration % 60:02d}" if duration else ""
            sources = ", ".join(escape(s["name"]) for s in track["sources"])
            lines.append(f"\n<b>{i}. {title}</b> — {artist}{length}\nИсточники: {sources}")
            if track["download_options"]:
                qualities = ["Lossless" if x["lossless"] else f'{x["bitrate_kbps"]} kbps' for x in track["download_options"]]
                lines.append("Доступно для загрузки: " + ", ".join(qualities))
        await status.edit_text("\n".join(lines), disable_web_page_preview=True)
    except Exception:
        await status.edit_text("Поиск временно недоступен. Попробуй немного позже.")
