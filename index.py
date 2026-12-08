import json
import logging
import os

import aiohttp

from aiogram import Bot, Dispatcher, F
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command
from aiogram.types import (CallbackQuery, InlineKeyboardButton,
                           InlineKeyboardMarkup, Message, Update)
from fastapi import FastAPI, HTTPException, Request

BOT_TOKEN = os.environ["BOT_TOKEN"]
WEBHOOK_SECRET = os.environ["WEBHOOK_SECRET"]
TEXT = "Kanallarga obuna bo‘ling va savollaringizni yozing 👇"

ADMIN_ID = int(os.environ["ADMIN_ID"])
REDIS_URL = os.getenv("UPSTASH_REDIS_REST_URL") or os.environ["KV_REST_API_URL"]
REDIS_TOKEN = os.getenv("UPSTASH_REDIS_REST_TOKEN") or os.environ["KV_REST_API_TOKEN"]


async def redis(*cmd):
    headers = {"Authorization": f"Bearer {REDIS_TOKEN}"}
    async with aiohttp.ClientSession(headers=headers) as s:
        async with s.post(REDIS_URL, json=list(cmd)) as r:
            r.raise_for_status()
            return (await r.json())["result"]


async def get_channels() -> dict:
    raw = await redis("HGETALL", "channels") or []
    return {k: json.loads(v) for k, v in zip(raw[::2], raw[1::2])}


dp = Dispatcher()
app = FastAPI()


async def not_subscribed(bot: Bot, user_id: int) -> list[str]:
    links = []
    for chat, info in (await get_channels()).items():
        link = info["link"]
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


def admin_menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="➕ Kanal qo‘shish", callback_data="adm:add")],
        [InlineKeyboardButton(text="➖ Kanal o‘chirish", callback_data="adm:list")],
    ])


@dp.message(Command("admin"), F.from_user.id == ADMIN_ID, F.chat.type == "private")
async def on_admin(message: Message):
    await redis("DEL", "adding")
    await message.answer("Admin panel", reply_markup=admin_menu())


@dp.callback_query(F.data.startswith("adm:"), F.from_user.id == ADMIN_ID)
async def on_admin_button(call: CallbackQuery, bot: Bot):
    action = call.data.split(":", 1)[1]
    if action == "add":
        await redis("SET", "adding", "1", "EX", 300)
        await bot.send_message(
            ADMIN_ID, "Ochiq kanal: @username\nYopiq kanal: -100123...|https://t.me/+havola\n"
            "Avval botni kanalga admin qiling.")
    else:
        if action.startswith("del:"):
            await redis("HDEL", "channels", action[4:])
        channels = await get_channels()
        rows = [[InlineKeyboardButton(text=f"❌ {v['title']}", callback_data=f"adm:del:{k}")]
                for k, v in channels.items()]
        await bot.send_message(
            ADMIN_ID, "O‘chirish uchun kanalni tanlang:" if rows else "Kanallar yo‘q.",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=rows) if rows else admin_menu())
    await call.answer()


async def add_channel(message: Message, bot: Bot):
    ref, _, link = (message.text or "").strip().partition("|")
    try:
        chat = await bot.get_chat(ref.strip())
        me = await bot.get_chat_member(chat.id, bot.id)
    except TelegramAPIError:
        await message.answer("Kanal topilmadi yoki bot u yerda admin emas. Qayta yuboring.")
        return
    link = link.strip() or (f"https://t.me/{chat.username}" if chat.username else "")
    if me.status != "administrator" or not link.startswith("https://t.me/"):
        await message.answer("Botni admin qiling. Yopiq kanalga havola ham kerak: ID|havola")
        return
    value = json.dumps({"title": chat.title, "link": link})
    await redis("HSET", "channels", str(chat.id), value)
    await redis("DEL", "adding")
    await message.answer(f"✅ Qo‘shildi: {chat.title}", reply_markup=admin_menu())


@dp.message(F.chat.type == "private")
async def on_message(message: Message, bot: Bot):
    if message.from_user.id == ADMIN_ID:
        if await redis("GET", "adding"):
            await add_channel(message, bot)
        return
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
  
