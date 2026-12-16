from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart, Command
from aiogram.types import Message, WebAppInfo, InlineKeyboardMarkup, InlineKeyboardButton
from app.config import settings

# Stateless dispatcher: safe to reuse between short-lived serverless invocations.
dp = Dispatcher()

@dp.message(CommandStart())
async def start(message: Message) -> None:
    text = "🎧 <b>AURORA MUSIC</b>\n\nПоиск музыки по нескольким открытым источникам — в одном месте."
    if settings.webapp_url:
        keyboard = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="Открыть AURORA MUSIC", web_app=WebAppInfo(url=settings.webapp_url))]])
        await message.answer(text, reply_markup=keyboard)
    else:
        await message.answer(text + "\n\nВеб-приложение ещё не настроено.")

@dp.message(Command("help"))
async def help_command(message: Message) -> None:
    await message.answer("Отправь /start, чтобы открыть AURORA MUSIC. Поиск и загрузка появятся после подключения музыкальных источников.")

@dp.message(F.text)
async def text_message(message: Message) -> None:
    await message.answer("Открой AURORA MUSIC кнопкой /start. Поисковые источники сейчас подключаются.")
