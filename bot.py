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
import media
import subs
from core import OWNER_ID, argument, bot, db, is_group, log, protect_logs, send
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

📥 التحميل: أرسل الرابط فقط
يوتيوب · تيك توك · إنستغرام · X · فيسبوك · سناب (سبوت لايت)
بنترست · ريديت · لينكدإن · ساوندكلاود · تويتش · Kick · Likee · تلغرام وغيرها
فيديو أو صور. المنشورات الخاصة، أو التي تطلب تسجيل دخول، ما تتحمّل"""

ADMIN_HELP = """

👮 للمشرفين
/ban /unban · /mute دقائق · /unmute
/log السجل · /daily on|off
/stats · /close · /maintenance on|off
للمالك: /panel · /addadmin · /deladmin · /admins · /backup"""


MAX_VIDEO = 49 * 1024 * 1024
DOWNLOAD_LIMITS = (10, 50)  # يوميًا: (مجاني، VIP)
download_slots = threading.BoundedSemaphore(2)


def download_and_send_video(message):
    user_id = message.from_user.id
    limit = DOWNLOAD_LIMITS[1 if ai.is_vip(user_id) else 0]
    if not admin.is_admin(user_id) and db.used(user_id, "video") >= limit:
        bot.reply_to(message, "وصلت حدك اليومي للتحميل. يتجدد غدًا، أو اطلب VIP: /subscribe")
        return
    # تحميلان في وقت واحد حتى لا يتعطل باقي البوت
    if not download_slots.acquire(blocking=False):
        bot.reply_to(message, "في تحميلات جارية الآن، أرسل الرابط بعد دقيقة.")
        return
    try:
        db.count(user_id, "video")
        _download(message)
    finally:
        download_slots.release()


UNSUPPORTED = ("هذا الرابط غير مدعوم. أرسل رابط منشور من يوتيوب أو تيك توك أو إنستغرام أو X أو فيسبوك "
               "أو سناب سبوت لايت أو بنترست أو ريديت وغيرها (/help).")
TOO_BIG = "المقطع أكبر من 49 ميجابايت، وهذا الحد المسموح للبوت في تيليغرام."


def failure_text(error):
    text = error.lower()
    if "unsupported url" in text or "no suitable extractor" in text:
        return UNSUPPORTED
    if any(sign in text for sign in ("log in", "logged-in", "login", "sign in", "cookies", "authentication", "private")):
        return "الموقع يطلب تسجيل دخول لعرض هذا المنشور (خاص أو مقيّد)، وما أقدر أحمّله."
    return "تعذر التحميل. تأكد أن الرابط لمنشور عام فيه فيديو أو صور، وجرّب مرة ثانية."


def send_photos(chat_id, images):
    if len(images) == 1:
        bot.send_photo(chat_id, images[0])
    else:
        bot.send_media_group(chat_id, [types.InputMediaPhoto(image) for image in images])


def _download(message):
    link = media.find_link(message.text)
    url_match = re.search(re.escape(link) if link else r"https?://\S+", message.text)
    if not url_match:
        bot.reply_to(message, "لم يتم العثور على رابط صالح.")
        return
    url = media.expand(url_match.group(0))

    with tempfile.TemporaryDirectory() as download_dir:
        ydl_options = {
            "outtmpl": os.path.join(download_dir, "%(autonumber)02d-%(id).80s.%(ext)s"),
            "format": "bv*[ext=mp4][height<=720]+ba[ext=m4a]/b[ext=mp4][height<=720]/b",
            "noplaylist": True,
            "playlistend": media.MAX_PHOTOS,  # منشور فيه عدة مقاطع
            # عميل web_embedded يتجاوز طلب "Sign in to confirm you're not a bot"
            "extractor_args": {"youtube": {"player_client": ["default", "web_embedded"]}},
            # بدون المستخرج العام: يمنع استخدام البوت لفتح عناوين داخلية أو مجهولة
            "allowed_extractors": ["default", "-generic"],
            "max_filesize": MAX_VIDEO,
            "noprogress": True,
            "quiet": True,
            "no_warnings": True,
        }

        error = ""
        try:
            try:
                with yt_dlp.YoutubeDL(ydl_options) as ydl:
                    ydl.extract_info(url, download=True)
            except yt_dlp.utils.DownloadError as exc:
                # لا نعرض نص الخطأ للمستخدم: قد يحتوي على التوكن
                log.warning("video download failed: %s", exc)
                error = str(exc)

            files = sorted(p for p in Path(download_dir).iterdir()
                           if p.is_file() and p.suffix not in (".part", ".ytdl"))
            fits = [p for p in files if p.stat().st_size <= MAX_VIDEO]
            for path in fits:
                audio = path.suffix in (".mp3", ".m4a", ".opus", ".ogg")
                with path.open("rb") as media_file:
                    (bot.send_audio if audio else bot.send_video)(message.chat.id, media_file)
            if fits:
                return

            images = media.photos(url)
            if images:
                send_photos(message.chat.id, images)
            elif files or (not error and media.is_social(url)):
                bot.reply_to(message, TOO_BIG)
            else:
                bot.reply_to(message, failure_text(error))
        except Exception:
            log.exception("download failed")
            bot.reply_to(message, failure_text(""))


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


WELCOME = """أهلًا 👋
1️⃣ اكتب سؤالك مباشرة وأجاوبك
2️⃣ أرسل رابط من مواقع التواصل وأحمّل لك الفيديو أو الصور
3️⃣ للمزيد من الحدود: 💎 الاشتراكات

كل الأوامر: /help · مشكلة في الدفع: /paysupport"""


@bot.message_handler(commands=["start", "menu"])
def start(message):
    bot.send_message(message.chat.id, WELCOME, reply_markup=menu_markup())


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
    # في الخاص: رابط تواصل وسط كلام (مشاركة من التطبيق) يُحمَّل أيضًا
    if text.startswith(("http://", "https://")) or (not is_group(message.chat) and media.find_link(text)):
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
    protect_logs()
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
