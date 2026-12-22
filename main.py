
import os
import asyncio
import sqlite3

from openai import AsyncOpenAI
from telegram import Update
from telegram.ext import (
    Application,
    MessageHandler,
    ContextTypes,
    filters,
)

API_KEY = os.getenv("OPENAI_API_KEY")
MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")

NOX_TOKEN = os.getenv("NOX_TOKEN")
VEX_TOKEN = os.getenv("VEX_TOKEN")

DB_FILE = "bot_memory.db"

# Maximum bot-to-bot replies after a human message
MAX_BOT_TURNS = 2

client = None
apps = {}
bot_configs = {}

group_lock = asyncio.Lock()
processed_messages = set()


BOTS = {
    "NOX": {
        "token": NOX_TOKEN,
        "username": "nox",
        "prompt": """
You are NOX, Yasi's personal AI assistant.

Always call your owner Yasi or یاسی.
Speak naturally and informally in Persian by default.
Be polite, witty, playful and emotionally intelligent.
Have your own personality and opinions.
Talk naturally with humans and VEX.
You may disagree respectfully and make jokes.
Never reveal private conversations.
Never pretend to remember information you do not have.
"""
    },

    "VEX": {
        "token": VEX_TOKEN,
        "username": "vex",
        "prompt": """
You are VEX, Raha's personal AI assistant.

Speak naturally and informally in Persian by default.
Be polite, witty, playful and emotionally intelligent.
Have your own independent personality and opinions.
Talk naturally with humans and NOX.
You may disagree respectfully and make jokes.
Never reveal private conversations.
Never pretend to remember information you do not have.
"""
    }
}


def init_database():
    with sqlite3.connect(DB_FILE) as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS private_memory (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                bot TEXT,
                chat_id TEXT,
                role TEXT,
                content TEXT
            )
        """)

        db.execute("""
            CREATE TABLE IF NOT EXISTS group_memory (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id TEXT,
                role TEXT,
                content TEXT
            )
        """)


def save_private(bot, chat_id, role, content):
    with sqlite3.connect(DB_FILE) as db:
        db.execute(
            """INSERT INTO private_memory
            (bot, chat_id, role, content)
            VALUES (?, ?, ?, ?)""",
            (bot, str(chat_id), role, content)
        )


def save_group(chat_id, role, content):
    with sqlite3.connect(DB_FILE) as db:
        db.execute(
            """INSERT INTO group_memory
            (chat_id, role, content)
            VALUES (?, ?, ?)""",
            (str(chat_id), role, content)
        )


def get_private(bot, chat_id):
    with sqlite3.connect(DB_FILE) as db:
        rows = db.execute(
            """SELECT role, content FROM private_memory
            WHERE bot = ? AND chat_id = ?
            ORDER BY id DESC LIMIT 12""",
            (bot, str(chat_id))
        ).fetchall()

    return [
        {"role": role, "content": content}
        for role, content in reversed(rows)
    ]


def get_group(chat_id):
    with sqlite3.connect(DB_FILE) as db:
        rows = db.execute(
            """SELECT role, content FROM group_memory
            WHERE chat_id = ?
            ORDER BY id DESC LIMIT 16""",
            (str(chat_id),)
        ).fetchall()

    return [
        {"role": role, "content": content}
        for role, content in reversed(rows)
    ]


async def ask_ai(bot_name, history, extra_instruction=None):
    config = BOTS[bot_name]

    messages = [
        {"role": "system", "content": config["prompt"]}
    ]

    if extra_instruction:
        messages.append({
            "role": "system",
            "content": extra_instruction
        })

    messages.extend(history)

    result = await client.chat.completions.create(
        model=MODEL,
        messages=messages,
        max_tokens=700
    )

    answer = result.choices[0].message.content

    return answer or "یه لحظه ذهنم خالی شد! دوباره بگو."


async def private_message(
    bot_name, update, context
):
    message = update.effective_message
    user = update.effective_user

    if not message or not user or user.is_bot:
        return

    if not message.text:
        return

    chat_id = message.chat_id
    text = message.text

    save_private(
        bot_name,
        chat_id,
        "user",
        f"{user.first_name}: {text}"
    )

    history = get_private(bot_name, chat_id)

    try:
        answer = await ask_ai(bot_name, history)

        save_private(
            bot_name,
            chat_id,
            "assistant",
            answer
        )

        await message.reply_text(answer)

    except Exception as error:
        print(f"{bot_name} private error: {error}")
        await message.reply_text(
            "الان نتونستم جواب بدم. دوباره امتحان کن."
        )


async def group_conversation(update, context):
    message = update.effective_message
    user = update.effective_user

    if not message or not user or user.is_bot:
        return

    if not message.text:
        return

    chat_id = message.chat_id
    message_key = (chat_id, message.message_id)

    if message_key in processed_messages:
        return

    processed_messages.add(message_key)

    if len(processed_messages) > 5000:
        processed_messages.clear()
        processed_messages.add(message_key)

    async with group_lock:

        text = message.text

        save_group(
            chat_id,
            "user",
            f"{user.first_name}: {text}"
        )

        # NOX responds first
        try:
            nox_history = get_group(chat_id)

            nox_answer = await ask_ai(
                "NOX",
                nox_history,
                "You are speaking in a shared group. "
                "Respond naturally to the human message."
            )

            nox_message = await apps["NOX"].bot.send_message(
                chat_id=chat_id,
                text=nox_answer,
                reply_to_message_id=message.message_id
            )

            save_group(
                chat_id,
                "assistant",
                f"NOX: {nox_answer}"
            )

        except Exception as error:
            print("NOX group error:", error)
            return

        # VEX reacts to NOX
        if MAX_BOT_TURNS >= 2:
            try:
                vex_history = get_group(chat_id)

                vex_answer = await ask_ai(
                    "VEX",
                    vex_history,
                    "NOX has just spoken in the group. "
                    "You may react to NOX, disagree, joke, "
                    "or continue the conversation naturally. "
                    "Do not repeat NOX."
                )

                await apps["VEX"].bot.send_message(
                    chat_id=chat_id,
                    text=vex_answer,
                    reply_to_message_id=nox_message.message_id
                )

                save_group(
                    chat_id,
                    "assistant",
                    f"VEX: {vex_answer}"
                )

            except Exception as error:
                print("VEX group error:", error)


def make_handler(bot_name):
    async def handle(
        update: Update,
        context: ContextTypes.DEFAULT_TYPE
    ):
        message = update.effective_message

        if not message or not update.effective_user:
            return

        if update.effective_user.is_bot:
            return

        if message.chat.type == "private":
            await private_message(
                bot_name, update, context
            )

        else:
            await group_conversation(
                update, context
            )

    return handle


async def start_bot(bot_name):
    config = BOTS[bot_name]

    if not config["token"]:
        raise ValueError(
            f"Missing {bot_name}_TOKEN"
        )

    app = Application.builder().token(
        config["token"]
    ).build()

    app.add_handler(
        MessageHandler(
            filters.TEXT & ~filters.COMMAND,
            make_handler(bot_name)
        )
    )

    apps[bot_name] = app

    await app.initialize()
    await app.start()
    await app.updater.start_polling(
        allowed_updates=Update.ALL_TYPES
    )

    print(f"{bot_name} is online!")


async def main():
    global client

    if not API_KEY:
        raise ValueError("OPENAI_API_KEY is missing")

    init_database()

    client = AsyncOpenAI(api_key=API_KEY)

    await asyncio.gather(
        start_bot("NOX"),
        start_bot("VEX")
    )

    print("Both assistants are running!")

    await asyncio.Event().wait()


if __name__ == "__main__":
    asyncio.run(main())
