"""قص الصورة للمقاس المطلوب وكتابة العنوان العربي فوقها بخط واضح."""

import io
import re

from PIL import Image, ImageDraw, ImageFont, ImageOps

FONTS = "/usr/share/fonts/truetype/noto/"


def _font(text, size):
    arabic = re.search(r"[\u0600-\u06FF]", text)
    name = "NotoSansArabic-Bold.ttf" if arabic else "NotoSans-Bold.ttf"
    return ImageFont.truetype(FONTS + name, size)


def _wrap(draw, text, font, max_width):
    lines = [""]
    for word in text.split():
        candidate = f"{lines[-1]} {word}".strip()
        if lines[-1] and draw.textlength(candidate, font=font) > max_width:
            lines.append(word)
        else:
            lines[-1] = candidate
    return lines


def compose(data, width, height, title=""):
    picture = ImageOps.fit(Image.open(io.BytesIO(data)).convert("RGBA"), (width, height))
    if title:
        draw = ImageDraw.Draw(picture)
        size, max_width = width // 10, int(width * 0.86)
        while True:
            font = _font(title, size)
            lines = _wrap(draw, title, font, max_width)
            fits = len(lines) <= 2 and all(draw.textlength(line, font=font) <= max_width for line in lines)
            if fits or size <= 24:
                break
            size -= 4
        step = int(size * 1.7)
        top = int(height * 0.06)
        shade = Image.new("RGBA", picture.size)
        ImageDraw.Draw(shade).rounded_rectangle(
            (width * 0.04, top, width * 0.96, top + step * len(lines) + size // 2),
            radius=size // 2, fill=(0, 0, 0, 150),
        )
        picture = Image.alpha_composite(picture, shade)
        draw = ImageDraw.Draw(picture)
        for index, line in enumerate(lines):
            y = top + size // 4 + step * index + step // 2
            draw.text((width / 2, y), line, font=font, fill="white", anchor="mm")
    output = io.BytesIO()
    picture.convert("RGB").save(output, "JPEG", quality=92)
    output.seek(0)
    return output
