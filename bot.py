import os
import re
import tempfile
from pathlib import Path

import telebot
from google import genai
import yt_dlp

# جلب البيانات من متغيرات البيئة
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")

if not TELEGRAM_TOKEN:
    raise RuntimeError("TELEGRAM_TOKEN environment variable is required")
if not GEMINI_API_KEY:
    raise RuntimeError("GEMINI_API_KEY environment variable is required")

# تهيئة العميل والبوت
client = genai.Client(api_key=GEMINI_API_KEY)
bot = telebot.TeleBot(TELEGRAM_TOKEN)


def download_and_send_video(message):
    url_match = re.search(r"https?://\S+", message.text)
    if not url_match:
        bot.reply_to(message, "لم يتم العثور على رابط صالح.")
        return

    with tempfile.TemporaryDirectory() as download_dir:
        ydl_options = {
            "outtmpl": os.path.join(download_dir, "%(title)s-%(id)s.%(ext)s"),
            "format": "bv*[ext=mp4][height<=720]+ba[ext=m4a]/b[ext=mp4][height<=720]/b",
            "noplaylist": True,
            # عميل web_embedded يتجاوز طلب "Sign in to confirm you're not a bot"
            "extractor_args": {"youtube": {"player_client": ["default", "web_embedded"]}},
            "quiet": True,
            "no_warnings": True,
        }

        try:
            with yt_dlp.YoutubeDL(ydl_options) as ydl:
                info = ydl.extract_info(url_match.group(0), download=True)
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
        except Exception as e:
            bot.reply_to(message, f"تعذر تحميل المقطع: {e}")


# معالجة الرسائل النصية
@bot.message_handler(func=lambda message: True)
def send_gemini_reply(message):
    try:
        if message.text and message.text.strip().startswith(("http://", "https://")):
            download_and_send_video(message)
            return

        response = client.models.generate_content(
            model="gemini-3.5-flash-lite", contents=message.text
        )
        bot.reply_to(message, response.text)
    except Exception as e:
        bot.reply_to(message, f"حدث خطأ: {e}")

# إزالة الويب هوك القديم وبدء الاستماع المباشر
bot.remove_webhook()
bot.infinity_polling()
