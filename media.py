"""روابط مواقع التواصل: التعرف عليها، فك الروابط المختصرة، وتحميل منشورات الصور."""
import ipaddress
import os
import re
import socket
import subprocess
import sys
from urllib.parse import urljoin, urlparse

import requests

from core import log

SOCIAL_DOMAINS = (
    "youtube.com", "youtu.be", "tiktok.com", "instagram.com", "twitter.com", "x.com", "t.co",
    "facebook.com", "fb.watch", "snapchat.com", "pinterest.com", "pin.it", "reddit.com", "redd.it",
    "linkedin.com", "vimeo.com", "dailymotion.com", "dai.ly", "soundcloud.com", "twitch.tv",
    "kick.com", "likee.video", "vk.com", "bsky.app", "t.me", "tumblr.com", "streamable.com",
)
MAX_PHOTO = 10 * 1024 * 1024
MAX_PHOTOS = 10
HEADERS = {"User-Agent": "Mozilla/5.0"}


def is_social(url):
    try:
        parts = urlparse(url)
        host = (parts.hostname or "").lower()
    except ValueError:
        return False
    # "\\" و "@" تجعل المكتبات تختلف في تحديد الموقع الفعلي
    if "\\" in url or "@" in parts.netloc:
        return False
    return any(host == d or host.endswith("." + d) for d in SOCIAL_DOMAINS)


def find_link(text):
    """أول رابط لموقع تواصل داخل نص (المشاركة من التطبيقات تضيف كلامًا قبل الرابط)."""
    return next((url for url in re.findall(r"https?://\S+", text) if is_social(url)), None)


def _needs_expanding(url):
    parts = urlparse(url)
    host, path = (parts.hostname or "").lower(), parts.path
    return (host in ("pin.it", "on.soundcloud.com", "dai.ly")
            or (host == "api.pinterest.com" and path.startswith("/url_shortener/"))
            or (host.endswith("snapchat.com") and path.startswith("/t/"))
            or (host.endswith("facebook.com") and path.startswith("/share/"))
            or (host.endswith("reddit.com") and "/s/" in path))


def expand(url):
    """يتبع تحويل الروابط المختصرة، داخل مواقع التواصل فقط."""
    for _ in range(4):
        if not (is_social(url) and _needs_expanding(url)):
            break
        try:
            response = requests.get(url, headers=HEADERS, allow_redirects=False, timeout=10, stream=True)
            location = response.headers.get("location")
            response.close()
        except requests.RequestException:
            break
        if not location or not is_social(urljoin(url, location)):
            break
        url = urljoin(url, location)
    return url


def _is_public(url):
    parts = urlparse(url)
    if parts.scheme != "https" or not parts.hostname:
        return False
    try:
        addresses = socket.getaddrinfo(parts.hostname, 443)
    except OSError:
        return False
    return all(ipaddress.ip_address(a[4][0]).is_global for a in addresses)


def _fetch_photo(url):
    if not _is_public(url):
        return None
    with requests.get(url, headers=HEADERS, allow_redirects=False, timeout=20, stream=True) as response:
        kind = response.headers.get("content-type", "")
        if response.status_code != 200 or not kind.startswith(("image/jpeg", "image/png", "image/webp")):
            return None
        data = b""
        for chunk in response.iter_content(65536):
            data += chunk
            if len(data) > MAX_PHOTO:
                return None
    return data


def photos(url):
    """صور المنشور (تغريدة، بنترست، صور تيك توك...)، أو قائمة فارغة."""
    if not is_social(url):
        return []
    # لا تُمرَّر مفاتيح البوت للعملية الفرعية
    env = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "LANG")}
    try:
        result = subprocess.run(
            [sys.executable, "-m", "gallery_dl", "--config-ignore", "--get-urls",
             "--range", f"1-{MAX_PHOTOS}", "--", url],
            capture_output=True, text=True, timeout=60, env=env)
        found = []
        for line in result.stdout.splitlines():
            # الأسطر التي تبدأ بـ | روابط احتياطية لنفس الصورة
            if line.startswith("https://") and len(found) < MAX_PHOTOS:
                data = _fetch_photo(line)
                if data:
                    found.append(data)
        if not found and result.stderr:
            log.warning("gallery-dl: %s", result.stderr.strip()[-300:])
        return found
    except (subprocess.TimeoutExpired, requests.RequestException, OSError):
        log.exception("photo download failed")
        return []
