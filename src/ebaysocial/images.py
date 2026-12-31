"""Two branded images per item: an intro photo and a sold-price reveal.

`cloudinary_*_url` build the real thing: Cloudinary transformation URLs that render
the image on request from the item photo plus the owner's logo and template
(no image editor running anywhere, nothing for the freelancer to host).

`render_*` draw the same layouts locally with Pillow, so the demo can show the
output without a Cloudinary account.
"""
from __future__ import annotations

import urllib.parse
from pathlib import Path

W, H = 1080, 1350  # 4:5 portrait, accepted by Instagram, Facebook, Threads and TikTok photo posts


def cloudinary_text(text: str) -> str:
    """Escape text for an l_text overlay (commas and slashes need double encoding)."""
    return urllib.parse.quote(text, safe="").replace("%2C", "%252C").replace("%2F", "%252F")


def cloudinary_intro_url(cloud: str, photo_public_id: str, title: str, logo_id: str = "brand_logo") -> str:
    steps = [
        f"c_fill,g_auto,w_{W},h_{H}",
        f"l_{logo_id},w_200,g_north_east,x_40,y_40",
        "l_text:Arial_54_bold:" + cloudinary_text(shorten(title, 70))
        + ",co_white,b_rgb:000000b3,c_fit,w_960,g_south,y_70",
    ]
    return f"https://res.cloudinary.com/{cloud}/image/upload/" + "/".join(steps) + f"/{photo_public_id}.jpg"


def cloudinary_reveal_url(cloud: str, photo_public_id: str, price_text: str,
                          template_id: str = "brand_reveal_bg") -> str:
    # The owner's reveal template is the base; the item photo and price go on top.
    steps = [
        f"c_fill,w_{W},h_{H}",
        f"l_{photo_public_id.replace('/', ':')},c_fill,g_auto,w_620,h_620,r_40,g_north,y_170",
        "l_text:Arial_64_bold:SOLD%20FOR,co_white,g_south,y_330",
        "l_text:Arial_150_bold:" + cloudinary_text(price_text) + ",co_rgb:ffd23f,g_south,y_140",
    ]
    return f"https://res.cloudinary.com/{cloud}/image/upload/" + "/".join(steps) + f"/{template_id}.jpg"


def price_label(amount: str, currency: str = "USD") -> str:
    symbol = {"USD": "$", "GBP": "£", "EUR": "€", "CAD": "C$", "AUD": "A$"}.get(currency, currency + " ")
    value = float(amount)
    return f"{symbol}{value:,.0f}" if value.is_integer() else f"{symbol}{value:,.2f}"


def shorten(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1].rsplit(" ", 1)[0] + "…"


# ---------- local preview renderer (Pillow) ----------

FONT_BOLD = [
    "/usr/share/fonts/opentype/inter/Inter-Bold.otf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
]


def _font(size: int):
    from PIL import ImageFont
    for path in FONT_BOLD:
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default(size)


def _cover(img, w: int, h: int):
    from PIL import Image
    scale = max(w / img.width, h / img.height)
    img = img.resize((round(img.width * scale), round(img.height * scale)), Image.LANCZOS)
    left, top = (img.width - w) // 2, (img.height - h) // 2
    return img.crop((left, top, left + w, top + h))


def _wrap(draw, text: str, font, width: int) -> list[str]:
    words, lines, line = text.split(), [], ""
    for word in words:
        trial = (line + " " + word).strip()
        if draw.textlength(trial, font=font) <= width:
            line = trial
        else:
            lines.append(line)
            line = word
    if line:
        lines.append(line)
    return lines[:3]


def _logo(brand: str, accent):
    from PIL import Image, ImageDraw
    font = _font(34)
    probe = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    w = int(probe.textlength(brand, font=font)) + 48
    logo = Image.new("RGBA", (w, 70), (0, 0, 0, 0))
    d = ImageDraw.Draw(logo)
    d.rounded_rectangle((0, 0, w - 1, 69), radius=35, fill=accent)
    d.text((24, 14), brand, font=font, fill=(20, 20, 20))
    return logo


def render_intro(photo_path: Path, title: str, brand: str, out: Path, accent=(255, 210, 63)) -> Path:
    from PIL import Image, ImageDraw
    img = _cover(Image.open(photo_path).convert("RGB"), W, H).convert("RGBA")
    shade = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shade)
    for i in range(420):  # bottom gradient for legible text
        sd.line([(0, H - i), (W, H - i)], fill=(0, 0, 0, int(200 * (1 - i / 420))))
    img = Image.alpha_composite(img, shade)
    logo = _logo(brand, accent)
    img.alpha_composite(logo, (W - logo.width - 40, 40))
    d = ImageDraw.Draw(img)
    font = _font(58)
    lines = _wrap(d, shorten(title, 80), font, W - 120)
    y = H - 80 - len(lines) * 70
    d.text((60, y - 56), "JUST SOLD", font=_font(34), fill=accent)
    for line in lines:
        d.text((60, y), line, font=font, fill="white")
        y += 70
    out.parent.mkdir(parents=True, exist_ok=True)
    img.convert("RGB").save(out, quality=90)
    return out


def render_reveal(photo_path: Path, price_text: str, brand: str, handle: str, out: Path,
                  bg=(18, 24, 38), accent=(255, 210, 63)) -> Path:
    from PIL import Image, ImageDraw
    img = Image.new("RGB", (W, H), bg)
    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, W, 12), fill=accent)
    photo = _cover(Image.open(photo_path).convert("RGB"), 620, 620)
    mask = Image.new("L", (620, 620), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, 619, 619), radius=40, fill=255)
    img.paste(photo, ((W - 620) // 2, 170), mask)
    f_small, f_big = _font(64), _font(170)
    for text, font, y, color in (("SOLD FOR", f_small, 870, "white"), (price_text, f_big, 950, accent)):
        tw = d.textlength(text, font=font)
        d.text(((W - tw) / 2, y), text, font=font, fill=color)
    foot = f"{brand}  ·  {handle}"
    tw = d.textlength(foot, font=_font(34))
    d.text(((W - tw) / 2, H - 90), foot, font=_font(34), fill=(170, 178, 196))
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out, quality=90)
    return out
