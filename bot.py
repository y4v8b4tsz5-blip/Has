import os
import threading
import telebot
from telebot import types
from flask import Flask

# توكن البوت
TOKEN = os.getenv("8369324636:AAEItS6mvnI0h_ViaejfWFfh8r21XS4ZADY")
ADMIN_ID = int(os.getenv("7156105543", 0))
CHANNEL_USERNAME = os.getenv("h70380", "your_channel")

bot = telebot.TeleBot(TOKEN)
bot.remove_webhook()
app = Flask(__name__)

user_files = {}


# مسار لبقاء السيرفر نشطاً على Render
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
        f"📢 عليك الاشتراك في القناة @{CHANNEL_USERNAME} لاستخدام"
        " البوت.",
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
    pay_button = types.InlineKeyboardButton(
        "⭐ شراء منتج بالنجوم", callback_data="buy_stars"
    )
    markup.add(upload_button, download_button)
    markup.add(pay_button)

    bot.send_message(
        message.chat.id,
        "👋 مرحباً بك في بوت الخدمات! اختر أحد الخيارات:",
        reply_markup=markup,
    )


# --- قسم إدارة الملفات ---
@bot.callback_query_handler(func=lambda call: call.data in ["upload", "download"])
def file_options(call):
    if call.data == "upload":
        bot.answer_callback_query(call.id)
        bot.send_message(
            call.message.chat.id,
            "📄 أرسل الملف الذي تريد رفعه (مسموح 3 ملفات مجانية).",
        )
    elif call.data == "download":
        bot.answer_callback_query(call.id)
        bot.send_message(
            call.message.chat.id,
            "🔢 الرجاء إرسال معرف (ID) الملف الذي تريد تنزيله.",
        )


@bot.message_handler(content_types=["document"])
def handle_file(message):
    user_id = message.from_user.id
    user_files[user_id] = user_files.get(user_id, 0) + 1

    if user_files[user_id] <= 3:
        bot.send_message(
            message.chat.id,
            f"✅ تم رفع الملف بنجاح! ({user_files[user_id]}/3 ملفات مجانية).",
        )
        if ADMIN_ID:
            bot.send_document(ADMIN_ID, message.document.file_id)
            bot.send_message(
                ADMIN_ID,
                f"👤 مستخدم جديد رفع ملف. المعرف:`{message.document.file_id}`",
                parse_mode="Markdown",
            )
    else:
        bot.send_message(
            message.chat.id,
            "⚠️ لقد استهلكت الحد المسموح من الملفات المجانية.",
        )


@bot.message_handler(func=lambda m: m.text and not m.text.startswith("/"))
def handle_text_download(message):
    # إذا كان المستخدم يرسل ID ملف
    file_id = message.text.strip()
    try:
        file_info = bot.get_file(file_id)
        file_url = (
            f"https://api.telegram.org/file/bot{TOKEN}/{file_info.file_path}"
        )
        bot.send_message(
            message.chat.id, f"📥 رابط تنزيل الملف:\n{file_url}"
        )
    except Exception:
        bot.send_message(message.chat.id, " الملف غير صحيح.")


# --- قسم الدفع بنجوم تيليجرام ---
@bot.callback_query_handler(func=lambda call: call.data == "buy_stars")
def buy_with_stars(call):
    bot.answer_callback_query(call.id)
    # إرسال فاتورة بالنجوم (سعر تجريبي 10 نجوم)
    prices = [types.LabeledPrice(label="الوصول للمنتج", amount=10)]
    bot.send_invoice(
        chat_id=call.message.chat.id,
        title="شراء كود المنتج",
        description="وصول فوري للكود السري بعد الدفع بالنجوم.",
        invoice_payload="buy_product_code_payload",
        provider_token="",  # فارغ لنجوم تيليجرام
        currency="XTR",  # عملة النجوم
        prices=prices,
    )


@bot.pre_checkout_handler(func=lambda query: True)
def pre_checkout_handler(pre_checkout_query):
    # قبول عملية الدفع فوراً
    bot.answer_pre_checkout_query(pre_checkout_query.id, ok=True)


@bot.message_handler(content_types=["successful_payment"])
def successful_payment_handler(message):
    # الدفع تم بنجاح، إرسال الكود
    secret_code = "PS5-VIP-9988-XXXX"
    bot.send_message(
        message.chat.id,
        "🎉 تم استلام الدفع بالنجوم بنجاح!\n\n"
        f"🔑 إليك المنتج/الكود الخاص بك:\n`{secret_code}`",
        parse_mode="Markdown",
    )


if __name__ == "__main__":
    bot_thread = threading.Thread(target=bot.infinity_polling)
    bot_thread.start()

    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
