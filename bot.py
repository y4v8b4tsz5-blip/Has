import logging
import os
import re
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import yt_dlp
from telebot import types

import admin
import ai
import games
import subs
from core import OWNER_ID, argument, bot, db, is_group, log, send
from db import today

DAILY_HOUR_UTC = 15  # 6 مساءً بتوقيت السعودية

HELP = """📖 الأوامر

🪄 الذكاء الاصطناعي
اكتب أي رسالة للمحادثة
/summarize — تلخيص
/translate English: النص — ترجمة
/fix — تصحيح الأخطاء
/write طلبك — كتابة نص
/poem موضوع — قصيدة

🎮 الألعاب
/riddle لغز · /daily مسابقة اليوم
/wheel عجلة الحظ · /challenge تحدي
/points نقاطك · /top المتصدرون

⚙️ عام
/menu القائمة · /settings الإعدادات
/forget مسح ذاكرة المحادثة
/subscribe الاشتراكات · /plan اشتراكك
/coupon كود خصم · /paysupport مشكلة دفع · /report بلاغ
أرسل رابط فيديو لتحميله"""

ADMIN_HELP = """

👮 للمشرفين
/ban /unban · /mute دقائق · /unmute
/log السجل · /daily on|off
/stats · /close · /maintenance on|off
للمالك: /panel · /addadmin · /deladmin · /admins · /backup"""


def download_and_send_video(message):
    url_match = re.search(r"https?://\S+", message.text)
    if not url_match:
        bot.reply_to(message, "لم يتم العثور على رابط صالح.")
        return

    with tempfile.TemporaryDirectory() as download_dir:
        ydl_options = {
            "outtmpl": os.path.join(download_dir, "%(title).80s-%(id)s.%(ext)s"),
            "format": "bv*[ext=mp4][height<=720]+ba[ext=m4a]/b[ext=mp4][height<=720]/b",
            "noplaylist": True,
            # عميل web_embedded يتجاوز طلب "Sign in to confirm you're not a bot"
            "extractor_args": {"youtube": {"player_client": ["default", "web_embedded"]}},
            "quiet": True,
            "no_warnings": True,
        }

        try:
            with yt_dlp.YoutubeDL(ydl_options) as ydl:
                ydl.extract_info(url_match.group(0), download=True)
                downloaded_files = [
                    path
                    for path in Path(download_dir).iterdir()
                    if path.is_file()
                ]

                if not downloaded_files:
                    bot.reply_to(message, "تعذر العثور على المقطع بعد تحميله.")
                    return

                video_path = max(downloaded_files, key=lambda path: path.stat().st_size)
                if video_path.stat().st_size > 49 * 1024 * 1024:
                    bot.reply_to(message, "المقطع أكبر من الحد المسموح بإرساله عبر تيليغرام.")
                    return

                with video_path.open("rb") as video_file:
                    bot.send_video(message.chat.id, video_file)
        except Exception:
            # لا نعرض نص الخطأ للمستخدم: قد يحتوي على التوكن
            log.exception("download failed")
            bot.reply_to(message, "تعذر تحميل المقطع.")


# --- القائمة التفاعلية ---
def menu_markup():
    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.add(*[types.InlineKeyboardButton(label, callback_data=f"menu:{key}") for key, label in (
        ("subscribe", "💎 الاشتراكات"), ("ai", "🪄 الذكاء الاصطناعي"), ("games", "🎮 الألعاب"), ("points", "⭐️ نقاطي"),
        ("plan", "👤 اشتراكي"), ("help", "📖 كل الأوامر"))])
    return markup


def plan_text(user_id):
    record = db.user(user_id)
    vip = ai.is_vip(user_id)
    until = f" حتى {datetime.fromtimestamp(record['vip_until'], timezone.utc):%Y-%m-%d}" if vip else ""
    return (f"💎 باقتك: {'VIP' + until if vip else 'المجانية'}\n"
            f"الرسائل اليوم: {db.used(user_id, 'text')}/{ai.limit_for(user_id, 'text')}\n"
            f"رقمك (ID): {user_id}")


@bot.message_handler(commands=["start", "menu"])
def start(message):
    bot.send_message(message.chat.id, "أهلًا 👋 اختر من القائمة أو اكتب لي مباشرة.", reply_markup=menu_markup())


@bot.message_handler(commands=["help"])
def help_command(message):
    send(message, HELP + (ADMIN_HELP if admin.is_admin(message.from_user.id) else ""))


@bot.message_handler(commands=["plan"])
def plan(message):
    send(message, plan_text(message.from_user.id))


@bot.message_handler(commands=["id"])
def show_id(message):
    send(message, f"رقمك: {message.from_user.id}")


@bot.callback_query_handler(func=lambda call: call.data.startswith("menu:"))
def menu_click(call):
    bot.answer_callback_query(call.id)
    key = call.data.split(":", 1)[1]
    texts = {
        "ai": "اكتب أي رسالة، أو: /summarize /translate /fix /write /poem",
        "games": "/riddle /daily /wheel /challenge /top",
        "points": games.points_text(call.from_user.id),
        "plan": plan_text(call.from_user.id),
        "help": HELP,
    }
    bot.send_message(call.message.chat.id, texts[key])


# --- الإعدادات المحفوظة ---
@bot.message_handler(commands=["settings"])
def settings(message):
    words = argument(message).split()
    user_id = message.from_user.id
    if len(words) == 2 and words[0] == "lang":
        db.set_user(user_id, "language", words[1][:30])
    elif len(words) == 2 and words[0] == "memory" and words[1] in ("on", "off"):
        db.set_user(user_id, "memory", int(words[1] == "on"))
    record = db.user(user_id)
    send(message, f"⚙️ اللغة: {record['language']}\nذاكرة المحادثة: {'مفعّلة' if record['memory'] else 'متوقفة'}\n"
                  "للتغيير: /settings lang English  أو  /settings memory off")


@bot.message_handler(commands=["forget"])
def forget(message):
    db.forget(message.from_user.id)
    send(message, "🧹 مسحت ذاكرة محادثاتك.")


# معالجة بقية الرسائل النصية (يجب أن تبقى آخر معالج)
@bot.message_handler(func=lambda message: True)
def on_text(message):
    text = (message.text or "").strip()
    if text.startswith("/"):
        if not is_group(message.chat):
            send(message, "أمر غير معروف. جرّب /help")
        return
    if games.check_answer(message):
        return
    if text.startswith(("http://", "https://")):
        download_and_send_video(message)
        return
    if is_group(message.chat):
        # في المجموعات يرد فقط عند ذكره أو الرد عليه
        me = bot.user
        reply = message.reply_to_message
        mentioned = f"@{me.username}".lower() in text.lower()
        if not mentioned and not (reply and reply.from_user.id == me.id):
            return
        text = re.sub(f"@{me.username}", "", text, flags=re.IGNORECASE).strip() or text
    ai.chat(message, text)


# --- المهام المجدولة: المسابقة اليومية والنسخ الاحتياطي ---
def run_scheduled(now):
    subs.notify_expiring()
    if now.hour >= DAILY_HOUR_UTC and db.setting("daily_posted") != today():
        db.set_setting("daily_posted", today())
        games.post_daily()
    if db.setting("backup_done") != today():
        db.set_setting("backup_done", today())
        admin.send_backup()


def scheduler():
    while True:
        try:
            run_scheduled(datetime.now(timezone.utc))
        except Exception:
            log.exception("scheduled task failed")
        time.sleep(60)


def main():
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    if not OWNER_ID:
        log.warning("OWNER_ID is not set: owner commands are disabled")
    # إزالة الويب هوك القديم وبدء الاستماع المباشر
    bot.remove_webhook()
    bot.set_my_commands([types.BotCommand(c, d) for c, d in (
        ("menu", "القائمة"), ("help", "كل الأوامر"), ("subscribe", "الاشتراكات"), ("paysupport", "مشكلة في الدفع"), ("summarize", "تلخيص"),
        ("translate", "ترجمة"), ("fix", "تصحيح الأخطاء"), ("write", "كتابة نص"), ("poem", "قصيدة"),
        ("riddle", "لغز"), ("daily", "مسابقة اليوم"), ("wheel", "عجلة الحظ"), ("challenge", "تحدي عضو"),
        ("points", "نقاطي"), ("top", "المتصدرون"), ("plan", "اشتراكي"), ("settings", "الإعدادات"),
        ("report", "بلاغ"))])
    threading.Thread(target=scheduler, daemon=True).start()
    # بدون pre_checkout_query لا يكتمل أي دفع
    bot.infinity_polling(allowed_updates=["message", "callback_query", "pre_checkout_query"])


if __name__ == "__main__":
    main()
