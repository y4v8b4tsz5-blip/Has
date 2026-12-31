"""البوت المشترك، الصلاحيات، والحماية التي تمر بها كل رسالة."""

import logging
import os
import threading
import time
from collections import defaultdict, deque

import telebot
from google import genai
from telebot import types
from telebot.handler_backends import BaseMiddleware, CancelUpdate

from db import Database

log = logging.getLogger("bot")

# جلب البيانات من متغيرات البيئة
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
OWNER_ID = int(os.getenv("OWNER_ID") or 0)

if not TELEGRAM_TOKEN:
    raise RuntimeError("TELEGRAM_TOKEN environment variable is required")
if not GEMINI_API_KEY:
    raise RuntimeError("GEMINI_API_KEY environment variable is required")


class Redact(logging.Formatter):
    """يحذف المفاتيح من السجلات: روابط تيليغرام تحتوي على التوكن."""

    def __init__(self, inner):
        super().__init__()
        self.inner = inner

    def format(self, record):
        text = self.inner.format(record)
        for secret in (TELEGRAM_TOKEN, GEMINI_API_KEY, os.getenv("DISCORD_TOKEN", "")):
            if len(secret) > 8:
                text = text.replace(secret, "***")
        return text


def protect_logs():
    # مكتبة telebot لها معالج سجلات خاص بها
    for handler in logging.getLogger().handlers + telebot.logger.handlers:
        handler.setFormatter(Redact(handler.formatter or logging.Formatter()))
    telebot.logger.propagate = False


class Errors(telebot.ExceptionHandler):
    """خطأ في رسالة واحدة يُسجَّل ولا يوقف استقبال بقية الرسائل."""

    def handle(self, exception):
        log.error("handler failed", exc_info=exception)
        return True


client = genai.Client(api_key=GEMINI_API_KEY)
bot = telebot.TeleBot(TELEGRAM_TOKEN, use_class_middlewares=True, num_threads=8,
                      exception_handler=Errors())
db = Database()

SPAM_MESSAGES = 8
SPAM_WINDOW = 10  # ثوانٍ
SPAM_MUTE = 5 * 60


# --- الصلاحيات ---
def is_owner(user_id):
    return OWNER_ID != 0 and user_id == OWNER_ID


def is_admin(user_id):
    """المالك أو مشرف البوت."""
    return is_owner(user_id) or bool(db.user(user_id)["is_admin"])


def is_group(chat):
    return chat.type in ("group", "supergroup")


def is_group_admin(chat, user_id):
    if not is_group(chat):
        return False
    try:
        return bot.get_chat_member(chat.id, user_id).status in ("creator", "administrator")
    except Exception:
        log.warning("get_chat_member failed", exc_info=True)
        return False


def display_name(user):
    return user.first_name or user.username or str(user.id)


# --- الإرسال ---
def send(message, text, **kwargs):
    """رد على الرسالة مع تقسيم النصوص الأطول من حد تيليغرام."""
    text = text or "لم أحصل على رد، حاول بصيغة أخرى."
    for start in range(0, len(text), 4000):
        bot.reply_to(message, text[start:start + 4000], **kwargs)


def argument(message):
    """النص بعد الأمر."""
    parts = (message.text or "").split(maxsplit=1)
    return parts[1].strip() if len(parts) > 1 else ""


# --- مكافحة السبام والحظر والكتم والصيانة ---
_recent = defaultdict(deque)
_recent_lock = threading.Lock()


def _flooding(key):
    now = time.time()
    with _recent_lock:
        queue = _recent[key]
        queue.append(now)
        while queue and now - queue[0] > SPAM_WINDOW:
            queue.popleft()
        if len(queue) > SPAM_MESSAGES:
            queue.clear()
            return True
    return False


def mute_in_group(chat_id, user_id, seconds):
    bot.restrict_chat_member(
        chat_id, user_id, until_date=int(time.time() + seconds),
        permissions=types.ChatPermissions(can_send_messages=False),
    )


class Guard(BaseMiddleware):
    def __init__(self):
        super().__init__()
        self.update_types = ["message", "callback_query"]

    def pre_process(self, update, data):
        # إشعار الدفع يجب أن يُعالج دائمًا: المبلغ خُصم فعلًا
        if getattr(update, "content_type", None) == "successful_payment":
            return None
        user = update.from_user
        if user is None or user.is_bot:
            return CancelUpdate()
        is_callback = isinstance(update, types.CallbackQuery)
        message = update.message if is_callback else update
        chat = message.chat
        # رسائل الدخول والخروج تُسجَّل دائمًا
        if not is_callback and message.content_type in ("new_chat_members", "left_chat_member"):
            return None

        known = db.one("SELECT 1 FROM users WHERE id = ?", user.id)
        db.touch(user.id, display_name(user))
        if not known and chat.type == "private":
            db.run(
                "INSERT INTO events (chat_id, user_id, name, kind, ts) VALUES (?, ?, ?, 'start', ?)",
                chat.id, user.id, display_name(user), time.time(),
            )
        if is_admin(user.id):
            return None

        record = db.user(user.id)
        if record["banned"] or record["muted_until"] > time.time():
            return CancelUpdate()

        if _flooding((chat.id, user.id)):
            self._punish_spam(message, user)
            return CancelUpdate()

        if db.setting("maintenance") == "on":
            addressed = chat.type == "private" or (message.text or "").startswith("/")
            if is_callback:
                bot.answer_callback_query(update.id, "البوت في وضع الصيانة.")
            elif addressed:
                bot.reply_to(message, "🛠 البوت في وضع الصيانة، جرّب لاحقًا.")
            return CancelUpdate()
        return None

    def _punish_spam(self, message, user):
        try:
            if is_group(message.chat):
                if is_group_admin(message.chat, user.id):
                    return
                mute_in_group(message.chat.id, user.id, SPAM_MUTE)
                bot.send_message(message.chat.id, f"🚫 تم كتم {display_name(user)} 5 دقائق بسبب التكرار.")
            else:
                db.set_user(user.id, "muted_until", time.time() + SPAM_MUTE)
                bot.send_message(message.chat.id, "🚫 رسائل كثيرة بسرعة. انتظر 5 دقائق.")
        except Exception:
            log.warning("spam action failed (is the bot a group admin?)", exc_info=True)

    def post_process(self, update, data, exception):
        pass


bot.setup_middleware(Guard())
