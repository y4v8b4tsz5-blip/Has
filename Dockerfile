FROM python:3.13-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg fonts-noto-core libfribidi0 \
    && rm -rf /var/lib/apt/lists/*

# يحتاج yt-dlp إلى بيئة JavaScript لفك روابط يوتيوب
COPY --from=denoland/deno:bin /deno /usr/local/bin/deno

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

CMD ["python", "bot.py"]
