import logging
import os

from aiogram import Bot, Dispatcher, F
from aiogram.exceptions import TelegramAPIError
from aiogram.types import (CallbackQuery, InlineKeyboardButton,
                           InlineKeyboardMarkup, Message, Update)
from fastapi import FastAPI, HTTPException, Request

BOT_TOKEN = os.environ["BOT_TOKEN"]
WEBHOOK_SECRET = os.environ["WEBHOOK_SECRET"]
TEXT = "Kanallarga obuna bo‘ling va savollaringizni yozing 👇"

# CHANNELS="@kanal1,@kanal2,-1001234567890|https://t.me/+xxxx"
CHANNELS = []
for item in os.environ["CHANNELS"].split(","):
    chat, _, link = item.strip().partition("|")
    if chat:
        CHANNELS.append((chat, link or f"https://t.me/{chat.lstrip('@')}"))

dp = Dispatcher()
app = FastAPI()


async def not_subscribed(bot: Bot, user_id: int) -> list[str]:
    links = []
    for chat, link in CHANNELS:
        try:
            m = await bot.get_chat_member(chat, user_id)
            ok = m.status in ("creator", "administrator", "member") or (
                m.status == "restricted" and m.is_member)
        except TelegramAPIError as e:
            logging.error("Kanalni tekshirib bo'lmadi %s: %s", chat, e)
            ok = False
        if not ok:
            links.append(link)
    return links


def keyboard(links: list[str]) -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(text=f"📢 {i}-kanal", url=url)]
            for i, url in enumerate(links, 1)]
    rows.append([InlineKeyboardButton(text="✅ Tekshirish", callback_data="check")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


@dp.message(F.chat.type == "private")
async def on_message(message: Message, bot: Bot):
    links = await not_subscribed(bot, message.from_user.id)
    if links:
        await message.answer(TEXT, reply_markup=keyboard(links))
    # Obuna bo'lgan: bot jim turadi, javobni admin o'zi yozadi


@dp.callback_query(F.data == "check")
async def on_check(call: CallbackQuery, bot: Bot):
    if await not_subscribed(bot, call.from_user.id):
        await call.answer("Hali hamma kanalga obuna bo‘lmadingiz!", show_alert=True)
        return
    await call.answer("Rahmat! Endi savolingizni yozing.", show_alert=True)
    if call.message:
        try:
            await bot.delete_message(call.message.chat.id, call.message.message_id)
        except TelegramAPIError:
            pass


@app.post("/webhook")
async def webhook(request: Request):
    if request.headers.get("X-Telegram-Bot-Api-Secret-Token") != WEBHOOK_SECRET:
        raise HTTPException(status_code=403)
    data = await request.json()
    async with Bot(BOT_TOKEN) as bot:
        update = Update.model_validate(data, context={"bot": bot})
        await dp.feed_update(bot, update)
    return {"ok": True}


@app.get("/setup")
async def setup(request: Request, key: str = ""):
    if key != WEBHOOK_SECRET:
        raise HTTPException(status_code=403)
    url = f"https://{request.headers['host']}/webhook"
    async with Bot(BOT_TOKEN) as bot:
        await bot.set_webhook(url, secret_token=WEBHOOK_SECRET,
                              allowed_updates=["message", "callback_query"])
    return {"ok": True, "webhook": url}


@app.get("/")
async def home():
    return {"status": "ishlayapti"}
