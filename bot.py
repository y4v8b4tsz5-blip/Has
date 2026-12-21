import os
import threading
import telebot
from telebot import types
from flask import Flask

# توكن البوت
TOKEN = (
    "8205842206:AAFErhXrJyaX7t0AyCnNvZ3lpRGm_uAMuRg"
)
ADMIN_ID = 7156105543
CHANNEL_USERNAME = "bsbsbsbnsnsu"
PAYPAL_LINK = "https://www.paypal.com/paypalme/yourusername/10"

bot = telebot.TeleBot(TOKEN)
bot.remove_webhook()
app = Flask(__name__)

user_files = {}

# مسار الويب لبقاء الخدمة نشطة
@app.route("/")
def home():
    return "Bot is running perfectly!"

def check_subscription(user_id):
    try:
        member_status = bot.get_chat_member(
            f"@{CHANNEL_USERNAME}", user_id
        ).status
        return member_status in ["member", "administrator", "creator"]
    except telebot.apihelper.ApiTelegramException:
        return False

def ask_for_subscription(chat_id):
    markup = types.InlineKeyboardMarkup()
    join_button = types.InlineKeyboardButton(
        "📢 اشترك في القناة", url=f"https://t.me/{CHANNEL_USERNAME}"
    )
    markup.add(join_button)
    bot.send_message(
        chat_id,
        f"📢 عليك الاشتراك في القناة @{CHANNEL_USERNAME} لاستخدام البوت.",
        reply_markup=markup,
    )

@bot.message_handler(commands=["start"])
def send_welcome(message):
    user_id = message.from_user.id
    if not check_subscription(user_id):
        ask_for_subscription(message.chat.id)
        return

    markup = types.InlineKeyboardMarkup()
    upload_button = types.InlineKeyboardButton(
        "📤 رفع ملف", callback_data="upload"
    )
    download_button = types.InlineKeyboardButton(
        "📥 تنزيل ملف", callback_data="download"
    )
    markup.add(upload_button, download_button)

    bot.send_message(
        message.chat.id,
        "👋 مرحباً بك! اختر أحد الخيارات:",
        reply_markup=markup,
    )

@bot.callback_query_handler(func=lambda call: call.data == "upload")
def ask_to_upload_file(call):
    bot.send_message(
        call.message.chat.id, "🚀 يمكنك الآن رفع ملفاتك بسرعة!"
    )
    bot.send_message(
        call.message.chat.id, "📄 من فضلك، أرسل الملف الذي تريد رفعه."
    )

@bot.message_handler(content_types=["document"])
def handle_file(message):
    user_id = message.from_user.id
    user_files[user_id] = user_files.get(user_id, 0) + 1

    if user_files[user_id] <= 3:
        bot.send_message(
            message.chat.id,
            "✅ تم رفع الملف بنجاح! "
            f"({user_files[user_id]}/3 ملفات مجانية).",
        )
        bot.send_document(ADMIN_ID, message.document.file_id)
        bot.send_message(
            ADMIN_ID,
            f"👤 مستخدم جديد رفع ملف. المعرف: `{message.document.file_id}`",
            parse_mode="Markdown",
        )
    else:
        bot.send_message(
            message.chat.id,
            "⚠️ لقد استخدمت 3 ملفات مجانية، يجب عليك الدفع لمتابعة الاستخدام.",
        )
        bot.send_message(
            message.chat.id, f"💳 قم بالدفع عبر PayPal: {PAYPAL_LINK}"
        )
        bot.send_message(
            message.chat.id,
            "📩 بعد الدفع، تواصل مع الأدمن لتفعيل حسابك.",
        )

@bot.callback_query_handler(func=lambda call: call.data == "download")
def ask_for_file_id(call):
    bot.send_message(
        call.message.chat.id,
        "🔢 الرجاء إرسال معرف (ID) الملف الذي تريد تنزيله.",
    )

@bot.message_handler(content_types=["text"])
def handle_file_request(message):
    file_id = message.text.strip()
    try:
        file_info = bot.get_file(file_id)
        file_url = f"https://api.telegram.org/file/bot{TOKEN}/{file_info.file_path}"
        bot.send_message(
            message.chat.id, f"📥 رابط تنزيل الملف:\n{file_url}"
        )
    except Exception as e:
        bot.send_message(
            message.chat.id,
            "❌ حدث خطأ! تأكد من صحة معرف الملف أو أنك تملك صلاحية الوصول.",
        )

# تشغيل البوت والسيرفر معاً
if __name__ == "__main__":
    # تشغيل البوت في خيط منفصل
    bot_thread = threading.Thread(target=bot.infinity_polling)
    bot_thread.start()

    # تشغيل سيرفر Flask على المنفذ المخصص في Render
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
