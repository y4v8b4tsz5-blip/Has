import telebot
from google import genai

# جلب البيانات من متغيرات البيئة
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")

# تهيئة العميل والبوت
client = genai.Client(api_key=GEMINI_API_KEY)
bot = telebot.TeleBot(TELEGRAM_TOKEN)

# معالجة الرسائل النصية
@bot.message_handler(func=lambda message: True)
def send_gemini_reply(message):
    try:
        response = client.models.generate_content(
            model="gemini-3.5-flash-lite",
            contents=message.text
        )
        bot.reply_to(message, response.text)
    except Exception as e:
        bot.reply_to(message, f"حدث خطأ: {e}")

# إزالة الويب هوك القديم وبدء الاستماع المباشر
bot.remove_webhook()
bot.infinity_polling()
