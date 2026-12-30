import os
import telebot
from google import genai

# توثيق البوت ومنصة الذكاء الاصطناعي
TELEGRAM_TOKEN = (
    "7077951327:AAEUHwUDYDFYjAYuJOWjtnTwG_j-xWTNBg"
)
GEMINI_API_KEY = "AQ.Ab8RN6IaY8fy7p1eKAdBi5YwlJP9CHdnBkW1gFZ4WRt5CGMLEQ"

# تهيئة العميل والبوت
client = genai.Client(api_key=GEMINI_API_KEY)
bot = telebot.TeleBot(TELEGRAM_TOKEN)


# معالجة الرسائل النصية
@bot.message_handler(func=lambda message: True)


def send_gemini_reply(message):
  try:
    response = (
        client.models.generate_content(
            model="gemini-2.5-flash", contents=message.text
        )
    )
    bot.reply_to(message, response.text)
  except Exception as e:
    bot.reply_to(message, "حدث خطأ: " + str(e))


# إزالة الويب هوك القديم وبدء الاستماع المباشر
bot.remove_webhook()
bot.infinity_polling()
