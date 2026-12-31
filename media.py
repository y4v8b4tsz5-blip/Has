"""تحميل الفيديو والصور من مواقع التواصل (يستخدمه بوت تيليجرام وبوت ديسكورد)."""

import logging
import os
import subprocess
import sys
import threading
from pathlib import Path
from urllib.parse import urlsplit

import yt_dlp

import snapchat

log = logging.getLogger("bot")

download_slots = threading.BoundedSemaphore(2)
MAX_ITEMS = 10  # أقصى عدد صور من منشور واحد
PHOTO_TYPES = {".jpg", ".jpeg", ".png", ".webp"}
VIDEO_TYPES = {".mp4", ".mov", ".m4v"}
AUDIO_TYPES = {".mp3", ".m4a"}
# التحميل من مواقع التواصل فقط: لا يُفتح أي عنوان آخر
SOCIAL_SITES = (
    "youtube.com", "youtu.be", "tiktok.com", "instagram.com", "x.com", "twitter.com", "facebook.com",
    "fb.watch", "snapchat.com", "pinterest.com", "pin.it", "reddit.com", "redd.it", "linkedin.com",
    "tumblr.com", "bsky.app", "weibo.com", "likee.video",
)
SITES_TEXT = "يوتيوب · تيك توك · إنستغرام · إكس · فيسبوك · سناب (Spotlight) · بنترست وغيرها"
# محتوى cookies.txt (صيغة Netscape): يتجاوز فحص "لست روبوت" في يوتيوب
YOUTUBE_COOKIES = os.getenv("YOUTUBE_COOKIES", "")


def is_social(url):
    try:
        host = (urlsplit(url).hostname or "").lower()
    except ValueError:
        return False
    return any(host == site or host.endswith("." + site) for site in SOCIAL_SITES)


def youtube_cookie_file(url, folder):
    """ملف كوكز مؤقت لروابط يوتيوب فقط، أو None."""
    host = urlsplit(url).hostname or ""
    if not YOUTUBE_COOKIES or not host.endswith(("youtube.com", "youtu.be")):
        return None
    # الأسطر التالفة تطبعها yt-dlp في السجل، فنحذفها قبل الكتابة
    lines = [line for line in YOUTUBE_COOKIES.splitlines() if line.count("\t") == 6]
    path = Path(folder, "cookies.txt")
    path.write_text("\n".join(["# Netscape HTTP Cookie File", *lines]) + "\n")
    return str(path)


def download_post(url, download_dir, max_size):
    """صور ومقاطع منشور لا يستطيع yt-dlp تحميله (مثل تغريدة فيها صور فقط)."""
    try:
        result = subprocess.run(
            [sys.executable, "-m", "gallery_dl", "--config-ignore", "--directory", download_dir,
             "--range", f"1-{MAX_ITEMS}", "--filesize-max", str(max_size),
             # بدون الروابط المباشرة والعامة: منشور قد يشير إلى عنوان داخلي
             "-o", "blacklist=directlink,generic", "--", url],
            capture_output=True, text=True, timeout=120,
        )
        if result.returncode:
            log.warning("gallery-dl failed: %s", result.stderr[-1000:])
    except subprocess.TimeoutExpired:
        log.warning("gallery-dl timed out")
    return sorted(
        path for path in Path(download_dir).iterdir()
        if path.suffix.lower() in PHOTO_TYPES | VIDEO_TYPES | {".gif"}
    )[:MAX_ITEMS]


def fetch(url, download_dir, secret_dir, max_size, sort=None):
    """(الملفات، خطأ yt-dlp أو None). sort: ترتيب تفضيل الجودة في yt-dlp."""
    ydl_options = {
        "outtmpl": os.path.join(download_dir, "%(title).80s-%(id)s.%(ext)s"),
        "format": "bv*[ext=mp4][height<=720]+ba[ext=m4a]/b[ext=mp4][height<=720]/b",
        "noplaylist": True,
        # عميل web_embedded يتجاوز طلب "Sign in to confirm you're not a bot"
        "extractor_args": {"youtube": {"player_client": ["default", "web_embedded"]}},
        # بدون المستخرج العام: يمنع استخدام البوت لفتح عناوين داخلية أو مجهولة
        "allowed_extractors": ["default", "-generic"],
        "max_filesize": max_size,
        "noprogress": True,
        "quiet": True,
        "no_warnings": True,
    }
    if sort:
        ydl_options["format_sort"] = sort

    error = None
    try:
        if snapchat.is_snapchat(url):
            url = snapchat.resolve(url)
        cookies = youtube_cookie_file(url, secret_dir)
        if cookies:
            ydl_options["cookiefile"] = cookies
        with yt_dlp.YoutubeDL(ydl_options) as ydl:
            ydl.extract_info(url, download=True)
    except Exception as failure:
        error = failure
        log.warning("yt-dlp failed: %s", failure)

    files = [path for path in Path(download_dir).iterdir() if path.is_file()]
    if error is None and files:
        files = [max(files, key=lambda path: path.stat().st_size)]
    # منشورات صور تيك توك يأخذ منها yt-dlp الصوت فقط
    audio_only = bool(files) and files[0].suffix.lower() in AUDIO_TYPES
    if error is not None or (audio_only and "tiktok.com" in url):
        post_dir = os.path.join(download_dir, "post")
        os.mkdir(post_dir)
        if snapchat.is_snapchat(url):
            files = snapchat.download(url, post_dir, MAX_ITEMS, max_size)
        else:
            files = download_post(url, post_dir, max_size)
    return files, error
