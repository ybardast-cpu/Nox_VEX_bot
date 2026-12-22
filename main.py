
import os
import asyncio
import sqlite3
from openai import AsyncOpenAI
from telegram import Update
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    ContextTypes,
    filters,
)

API_KEY = os.getenv("OPENAI_API_KEY")
MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")

client = AsyncOpenAI(api_key=API_KEY)

BOTS = [
    {
        "name": "NOX",
        "token": os.getenv("NOX_TOKEN"),
        "username": "nox",
        "db": "nox_memory.db",
        "prompt": """
You are NOX, Yasi's personal AI assistant.
Always call your owner Yasi or یاسی.
Speak naturally and informally in Persian by default.
Be polite, witty, playful, respectful and emotionally aware.
Remember the conversation using your private database.
Never reveal Yasi's private information.
Never pretend to remember something you do not know.
"""
    },
    {
        "name": "VEX",
        "token": os.getenv("VEX_TOKEN"),
        "username": "vex",
        "db": "vex_memory.db",
        "prompt": """
You are VEX, Raha's personal AI assistant.
Speak naturally and informally in Persian by default.
Be polite, witty, playful, respectful and emotionally aware.
Remember the conversation using your private database.
Never reveal Raha's private information.
Never pretend to remember something you do not know.
"""
    }
]


def save_message(db, chat_id, role, content):
    with sqlite3.connect(db) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id TEXT,
                role TEXT,
                content TEXT
            )
        """)
        conn.execute(
            "INSERT INTO messages (chat_id, role, content) VALUES (?, ?, ?)",
            (str(chat_id), role, content)
        )


def get_history(db, chat_id):
    with sqlite3.connect(db) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id TEXT,
                role TEXT,
                content TEXT
            )
        """)
        rows = conn.execute(
            """SELECT role, content FROM messages
            WHERE chat_id = ? ORDER BY id DESC LIMIT 12""",
            (str(chat_id),)
        ).fetchall()

    return [
        {"role": role, "content": content}
        for role, content in reversed(rows)
    ]


def create_bot_handlers(config):
    async def reply(update: Update, context: ContextTypes.DEFAULT_TYPE):
        message = update.effective_message
        user = update.effective_user

        if not message or not user or user.is_bot:
            return

        text = message.text or ""
        if not text:
            return

        prompt = text.split(" ", 1)[1] if " " in text else ""

        if message.chat.type != "private":
            is_reply_to_me = (
                message.reply_to_message
                and message.reply_to_message.from_user
                and message.reply_to_message.from_user.id
                == context.bot_data["bot_id"]
            )

            if not is_reply_to_me and not prompt:
                return

        if not prompt:
            prompt = text

        chat_id = message.chat_id
        db = config["db"]

        history = get_history(db, chat_id)

        save_message(db, chat_id, "user", prompt)

        try:
            response = await client.chat.completions.create(
                model=MODEL,
                messages=[
                    {"role": "system", "content": config["prompt"]},
                    *history,
                    {"role": "user", "content": prompt}
                ],
                max_tokens=700,
            )

            answer = response.choices[0].message.content

            if not answer:
                answer = "یه لحظه ذهنم خالی شد! دوباره امتحان کن."

            save_message(db, chat_id, "assistant", answer)

            await message.reply_text(answer)

        except Exception as error:
            print(f"{config['name']} error: {error}")
            await message.reply_text(
                "فعلاً نتونستم پاسخ بدم. کمی بعد دوباره امتحان کن."
            )

    return reply


async def run_bot(config):
    if not config["token"]:
        raise ValueError(f"Missing token for {config['name']}")

    app = Application.builder().token(config["token"]).build()

    me = await app.bot.get_me()
    app.bot_data["bot_id"] = me.id

    handler = create_bot_handlers(config)

    app.add_handler(CommandHandler(
        config["username"], handler
    ))

    app.add_handler(CommandHandler("start", handler))

    app.add_handler(MessageHandler(
        filters.TEXT & ~filters.COMMAND,
        handler
    ))

    await app.initialize()
    await app.start()
    await app.updater.start_polling()

    print(f"{config['name']} is online as @{me.username}")


async def main():
    if not API_KEY:
        raise ValueError("OPENAI_API_KEY is missing")

    await asyncio.gather(
        *(run_bot(bot) for bot in BOTS)
    )

    await asyncio.Event().wait()


if __name__ == "__main__":
    asyncio.run(main())
