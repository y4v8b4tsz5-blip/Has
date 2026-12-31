import logging
import re
import tempfile
import threading
import time
from datetime import datetime, timezone

from telebot import types

import admin
import ai
import discord_bot
import games
import subs
from core import OWNER_ID, argument, bot, db, is_group, log, protect_logs, send
from db import today
from media import AUDIO_TYPES, PHOTO_TYPES, SITES_TEXT, download_slots, fetch, is_social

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
📥 أرسل رابط من مواقع التواصل لتحميل الفيديو أو الصور"""

ADMIN_HELP = """

👮 للمشرفين
/ban /unban · /mute دقائق · /unmute
/log السجل · /daily on|off
/stats · /close · /maintenance on|off
للمالك: /panel · /addadmin · /deladmin · /admins · /backup"""


MAX_VIDEO = 49 * 1024 * 1024
MAX_PHOTO = 10 * 1024 * 1024
DOWNLOAD_LIMITS = (10, 50)  # يوميًا: (مجاني، VIP)


def download_and_send_video(message):
    user_id = message.from_user.id
    url = re.search(r"https?://\S+", message.text)
    if not url or not is_social(url.group(0)):
        # الرابط المرفوض لا يُحسب من حد التحميل
        if not is_group(message.chat):
            bot.reply_to(message, f"🚫 أحمّل من مواقع التواصل فقط:\n{SITES_TEXT}")
        return
    limit = DOWNLOAD_LIMITS[1 if ai.is_vip(user_id) else 0]
    if not admin.is_admin(user_id) and db.used(user_id, "video") >= limit:
        bot.reply_to(message, "وصلت حدك اليومي للتحميل. يتجدد غدًا، أو اشترك في VIP:",
                     reply_markup=types.InlineKeyboardMarkup().add(subscribe_button()))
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


def send_file(chat_id, path):
    suffix, size = path.suffix.lower(), path.stat().st_size
    with path.open("rb") as file:
        if suffix in PHOTO_TYPES and size <= MAX_PHOTO:
            bot.send_photo(chat_id, file)
        elif suffix in AUDIO_TYPES:
            bot.send_audio(chat_id, file)
        elif suffix == ".gif":
            bot.send_animation(chat_id, file)
        elif suffix in PHOTO_TYPES:
            bot.send_document(chat_id, file)
        else:
            bot.send_video(chat_id, file)


def _download(message):
    url = re.search(r"https?://\S+", message.text).group(0)

    with tempfile.TemporaryDirectory() as download_dir, tempfile.TemporaryDirectory() as secret_dir:
        try:
            files, error = fetch(url, download_dir, secret_dir, MAX_VIDEO)

            if not files:
                if error is None:
                    bot.reply_to(message, "تعذر تحميل المقطع، قد يكون أكبر من 49 ميجابايت.")
                else:
                    bot.reply_to(message, "تعذر التحميل. تأكد أن المنشور عام وفيه فيديو أو صور؛ "
                                          "بعض المواقع تمنع التحميل بدون تسجيل دخول.")
                return

            if any(path.stat().st_size > MAX_VIDEO for path in files):
                bot.reply_to(message, "المقطع أكبر من الحد المسموح بإرساله عبر تيليغرام.")
                return

            for path in files:
                send_file(message.chat.id, path)
        except Exception:
            # لا نعرض نص الخطأ للمستخدم: قد يحتوي على التوكن
            log.exception("download failed")
            bot.reply_to(message, "تعذر التحميل، حاول مرة ثانية.")


# --- القائمة التفاعلية ---
def button(label, key, style=None):
    return types.InlineKeyboardButton(label, callback_data=f"menu:{key}", style=style)


def subscribe_button():
    return button("💎 اشترك بنجوم تيليجرام ⭐️", "subscribe", "success")


def menu_markup():
    markup = types.InlineKeyboardMarkup()
    markup.row(button("📥 حمّل فيديو أو صورة", "download", "primary"))
    markup.row(subscribe_button())
    markup.row(button("🪄 الذكاء الاصطناعي", "ai"), button("🎮 الألعاب", "games"))
    markup.row(button("👤 اشتراكي", "plan"), button("🏆 نقاطي", "points"))
    markup.row(button("📖 شرح الأوامر", "help"))
    return markup


def back_markup(key):
    markup = types.InlineKeyboardMarkup()
    if key in ("download", "ai", "plan"):
        markup.row(subscribe_button())
    markup.row(button("🔙 رجوع للقائمة", "home"))
    return markup


DOWNLOAD_GUIDE = f"""📥 تحميل الفيديو والصور

1️⃣ افتح المقطع في التطبيق واضغط «مشاركة»
2️⃣ اختر «نسخ الرابط»
3️⃣ الصق الرابط هنا وأرسله

🌐 {SITES_TEXT}
🔒 المنشور لازم يكون عامًا، والحجم حتى 49 ميجابايت

📊 يوميًا: {DOWNLOAD_LIMITS[0]} تحميلات مجانًا · {DOWNLOAD_LIMITS[1]} مع VIP 💎"""


def plan_text(user_id):
    record = db.user(user_id)
    vip = ai.is_vip(user_id)
    until = f" حتى {datetime.fromtimestamp(record['vip_until'], timezone.utc):%Y-%m-%d}" if vip else ""
    return (f"💎 باقتك: {'VIP' + until if vip else 'المجانية'}\n"
            f"الرسائل اليوم: {db.used(user_id, 'text')}/{ai.limit_for(user_id, 'text')}\n"
            f"رقمك (ID): {user_id}")


WELCOME = """أهلًا 👋 أنا بوتك الشامل

📥 أرسل رابط من يوتيوب أو تيك توك أو إنستغرام وأحمّله لك
🪄 اكتب سؤالك مباشرة وأجاوبك
💎 اشترك بنجوم تيليجرام ⭐️ لحدود أعلى

اختر من الأزرار 👇
مشكلة في الدفع: /paysupport"""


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
        "home": lambda: WELCOME,
        "download": lambda: DOWNLOAD_GUIDE,
        "ai": lambda: "🪄 الذكاء الاصطناعي\n\nاكتب أي رسالة للمحادثة، أو:\n"
                      "📝 /summarize تلخيص\n🌍 /translate ترجمة\n✅ /fix تصحيح\n"
                      "✍️ /write كتابة\n🌸 /poem قصيدة",
        "games": lambda: "🎮 الألعاب\n\n🧩 /riddle لغز\n📅 /daily مسابقة اليوم\n🎡 /wheel عجلة الحظ\n"
                         "⚔️ /challenge تحدي\n🏆 /top المتصدرون",
        "points": lambda: games.points_text(call.from_user.id),
        "plan": lambda: plan_text(call.from_user.id),
        "help": lambda: HELP,
    }
    bot.edit_message_text(
        texts[key](), call.message.chat.id, call.message.message_id,
        reply_markup=menu_markup() if key == "home" else back_markup(key))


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
    discord_bot.start()
    # بدون pre_checkout_query لا يكتمل أي دفع
    bot.infinity_polling(allowed_updates=["message", "callback_query", "pre_checkout_query"])


if __name__ == "__main__":
    main()
