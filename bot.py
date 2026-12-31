import os
import re
import subprocess
import tempfile
from pathlib import Path

import telebot
from google import genai
import yt_dlp
import yt_dlp.cookies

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


MAX_UPLOAD_BYTES = 49 * 1024 * 1024
# محتوى ملف cookies.txt (صيغة Netscape) لتجاوز فحص "لست روبوت" في يوتيوب
YOUTUBE_COOKIES = os.getenv("YOUTUBE_COOKIES")


def max_height_for(duration):
    # كلما طال المقطع قلّت الجودة المطلوبة، حتى لا نحمّل ملفاً ضخماً بلا داع
    if not duration or duration <= 5 * 60:
        return 720
    if duration <= 15 * 60:
        return 360
    return 240


def compress_to_limit(source, duration):
    """يعيد ضغط المقطع ليناسب حد تيليغرام، أو يعيد None إن كان أطول من اللازم."""
    if not duration:
        return None
    audio_kbps = 48
    video_kbps = int(45 * 1024 * 1024 * 8 / duration / 1000) - audio_kbps
    if video_kbps < 60:
        return None

    height = 144 if video_kbps < 150 else 240 if video_kbps < 350 else 360
    target = source.with_name("compressed.mp4")
    subprocess.run(
        [
            "ffmpeg", "-y", "-loglevel", "error", "-i", str(source),
            "-vf", f"scale=-2:'min({height},ih)'",
            "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
            "-b:v", f"{video_kbps}k", "-maxrate", f"{video_kbps}k",
            "-bufsize", f"{video_kbps * 2}k",
            "-c:a", "aac", "-b:a", f"{audio_kbps}k",
            "-movflags", "+faststart", str(target),
        ],
        check=True,
    )
    return target


def download_and_send_video(message):
    url_match = re.search(r"https?://\S+", message.text)
    if not url_match:
        bot.reply_to(message, "لم يتم العثور على رابط صالح.")
        return

    with tempfile.TemporaryDirectory() as work_dir:
        download_dir = Path(work_dir, "video")
        download_dir.mkdir()
        ydl_options = {
            "outtmpl": str(download_dir / "%(id)s.%(ext)s"),
            "noplaylist": True,
            "quiet": True,
            "no_warnings": True,
            # عميل web_embedded يتجاوز أحياناً طلب "Sign in to confirm you're not a bot"
            "extractor_args": {"youtube": {"player_client": ["default", "web_embedded"]}},
        }
        if YOUTUBE_COOKIES:
            cookie_file = Path(work_dir, "cookies.txt")
            cookie_file.write_text(YOUTUBE_COOKIES.replace("\r\n", "\n") + "\n")
            ydl_options["cookiefile"] = str(cookie_file)

        try:
            with yt_dlp.YoutubeDL(ydl_options) as ydl:
                info = ydl.extract_info(url_match.group(0), download=False, process=False)
            duration = info.get("duration")
            height = max_height_for(duration)
            ydl_options["format"] = (
                f"bv*[ext=mp4][height<={height}]+ba[ext=m4a]/b[ext=mp4][height<={height}]"
                f"/bv*[height<={height}]+ba/b[height<={height}]/w"
            )
            with yt_dlp.YoutubeDL(ydl_options) as ydl:
                info = ydl.process_ie_result(info, download=True)

            downloaded_files = [path for path in download_dir.iterdir() if path.is_file()]
            if not downloaded_files:
                bot.reply_to(message, "تعذر العثور على المقطع بعد تحميله.")
                return

            video_path = max(downloaded_files, key=lambda path: path.stat().st_size)
            if video_path.stat().st_size > MAX_UPLOAD_BYTES:
                bot.reply_to(message, "المقطع كبير، أضغطه الآن وقد يستغرق ذلك بضع دقائق.")
                video_path = compress_to_limit(video_path, info.get("duration") or duration)
                if not video_path or video_path.stat().st_size > MAX_UPLOAD_BYTES:
                    bot.reply_to(message, "المقطع أطول من أن يُرسل عبر تيليغرام حتى بعد الضغط.")
                    return

            with video_path.open("rb") as video_file:
                bot.send_video(message.chat.id, video_file, supports_streaming=True, timeout=300)
        except yt_dlp.cookies.CookieLoadError:
            # لا نعرض تفاصيل الخطأ حتى لا يتسرب محتوى الكوكز
            bot.reply_to(message, "ملف كوكز يوتيوب غير صالح.")
        except Exception as e:
            if "confirm you" in str(e):
                bot.reply_to(message, "يوتيوب يطلب تسجيل الدخول. كوكز يوتيوب غير موجودة أو انتهت صلاحيتها.")
            else:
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
