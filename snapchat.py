"""روابط سناب شات: فك الرابط المختصر، وتحميل السناب والقصص العامة."""

import json
import re
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

MAX_PAGE = 5 * 1024 * 1024
FLIGHT = re.compile(r'self\.__next_f\.push\(\[1,"((?:[^"\\]|\\.)*)"\]\)')
LD_JSON = re.compile(r'<script[^>]*application/ld\+json[^>]*>(.*?)</script>', re.S)
MEDIA = re.compile(r'\{"kind":"(video|image)","id":"([\w\-=]+)","src":"(https://[^"]+)"')


def _host_in(url, domain):
    host = (urlsplit(url).hostname or "").lower()
    return host == domain or host.endswith("." + domain)


class _StayOnSnapchat(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        if not _host_in(newurl, "snapchat.com"):
            return None
        return super().redirect_request(request, fp, code, msg, headers, newurl)


_opener = urllib.request.build_opener(_StayOnSnapchat)


def _open(url):
    return _opener.open(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=30)


def is_snapchat(url):
    return _host_in(url, "snapchat.com")


def resolve(url):
    """الرابط المختصر snapchat.com/t/... إلى الرابط الفعلي."""
    if not urlsplit(url).path.startswith("/t/"):
        return url
    with _open(url) as response:
        return response.geturl()


def find_media(url, page):
    """[(النوع، الرابط)] للسناب المطلوب، أو لقصة الحساب العامة إن كان الرابط لحساب."""
    flight = "".join(json.loads(f'"{chunk}"') for chunk in FLIGHT.findall(page))
    media = {snap_id: (kind, src) for kind, snap_id, src in MEDIA.findall(flight)}
    parts = [part for part in urlsplit(url).path.split("/") if part]
    if len(parts) >= 2 and parts[-2] == "spotlight":
        for block in LD_JSON.findall(page):
            data = json.loads(block)
            if data.get("@type") == "VideoObject" and data.get("url", "").endswith("/" + parts[-1]):
                return [("video", data["contentUrl"])] if data.get("contentUrl") else []
        return []
    if len(parts) == 2 and parts[0].startswith("@"):
        return [media[parts[1]]] if parts[1] in media else []
    if len(parts) == 1 and parts[0].startswith("@"):
        last = re.search(r'"activeStory":\{"lastSnapId":"([\w\-=]+)"', flight)
        if last:
            # معرّفات سنابات الحساب الواحد تبدأ بنفس المقطع
            prefix = last.group(1)[:20]
            return [item for snap_id, item in media.items() if snap_id.startswith(prefix)]
    return []


def download(url, folder, limit, max_size):
    with _open(url) as response:
        page = response.read(MAX_PAGE).decode("utf-8", "replace")
        url = response.geturl()
    files = []
    for number, (kind, src) in enumerate(find_media(url, page)[-limit:]):
        if not _host_in(src, "sc-cdn.net"):
            continue
        # إعادة التوجيه من الـ CDN غير مسموحة (المعالج يقبل سناب شات فقط)
        with _open(src) as response:
            data = response.read(max_size + 1)
        if len(data) > max_size:
            continue
        path = Path(folder, f"snap_{number:02}.{'mp4' if kind == 'video' else 'jpg'}")
        path.write_bytes(data)
        files.append(path)
    return files
