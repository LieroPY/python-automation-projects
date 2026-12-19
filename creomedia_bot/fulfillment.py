"""Automatic creative generation and resizing for paid orders (Pillow + optional AI API)."""

from __future__ import annotations

import base64
import io
import logging
import re
import textwrap
from pathlib import Path
from typing import Any

import httpx
from PIL import Image, ImageDraw, ImageFont, ImageOps

logger = logging.getLogger(__name__)

DEFAULT_SIZE = (1080, 1080)

ASPECT_PRESETS: dict[str, tuple[int, int]] = {
    "1:1": (1080, 1080),
    "9:16": (1080, 1920),
    "16:9": (1280, 720),
    "4:5": (1080, 1350),
    "3:4": (1080, 1440),
    "4:3": (1200, 900),
}

VERTICAL_PALETTES: dict[str, tuple[tuple[int, int, int], tuple[int, int, int], tuple[int, int, int]]] = {
    "casino": ((24, 10, 46), (82, 24, 110), (255, 196, 54)),
    "health": ((8, 56, 54), (20, 130, 105), (120, 255, 200)),
    "dating": ((66, 16, 48), (168, 42, 92), (255, 140, 180)),
    "giveaway": ((58, 18, 18), (170, 52, 28), (255, 210, 64)),
    "betting": ((16, 36, 22), (26, 96, 48), (132, 255, 76)),
    "crypto": ((8, 22, 52), (18, 72, 136), (56, 224, 255)),
    "other": ((24, 26, 54), (62, 68, 142), (160, 188, 255)),
}


def parse_creative_size(raw: str) -> tuple[int, int]:
    """Parse dimensions like '1080x1080', '1080х1920', '1200×628', or ratio '9:16'."""
    text = (raw or "").strip().lower().replace("х", "x").replace("×", "x")
    for ratio, dims in ASPECT_PRESETS.items():
        if ratio in text:
            return dims

    match = re.search(r"(\d{3,4})\s*x\s*(\d{3,4})", text)
    if match:
        w = max(320, min(2048, int(match.group(1))))
        h = max(320, min(2048, int(match.group(2))))
        return (w, h)
    return DEFAULT_SIZE


def _load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = (
        ["segoeuib.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf"]
        if bold
        else ["segoeui.ttf", "arial.ttf", "DejaVuSans.ttf"]
    )
    win_fonts = Path("C:/Windows/Fonts")
    for name in candidates:
        for base in (win_fonts, Path("/usr/share/fonts/truetype/dejavu")):
            path = base / name
            if path.exists():
                try:
                    return ImageFont.truetype(str(path), size=size)
                except OSError:
                    continue
    return ImageFont.load_default()


def _make_gradient(width: int, height: int, top: tuple[int, int, int], bottom: tuple[int, int, int]) -> Image.Image:
    base = Image.new("RGB", (width, height), top)
    draw = ImageDraw.Draw(base)
    for y in range(height):
        t = y / max(1, height - 1)
        color = tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3))
        draw.line([(0, y), (width, y)], fill=color)
    return base


async def _generate_ai_background(
    prompt: str,
    api_key: str,
    size: tuple[int, int],
) -> Image.Image | None:
    if not api_key:
        return None
    w, h = size
    api_size = "1024x1024"
    if h > w * 1.2:
        api_size = "1024x1536"
    elif w > h * 1.2:
        api_size = "1536x1024"
    try:
        async with httpx.AsyncClient(timeout=45.0) as client:
            resp = await client.post(
                "https://api.openai.com/v1/images/generations",
                headers={"Authorization": f"Bearer {api_key}"},
                json={
                    "model": "gpt-image-1",
                    "prompt": prompt,
                    "size": api_size,
                    "n": 1,
                },
            )
            resp.raise_for_status()
            item = resp.json()["data"][0]
            if item.get("b64_json"):
                raw = base64.b64decode(item["b64_json"])
                img = Image.open(io.BytesIO(raw)).convert("RGB")
                return ImageOps.fit(img, size, method=Image.Resampling.LANCZOS)
    except Exception as exc:
        logger.warning("AI background generation failed, falling back to local template: %s", exc)
    return None


def resize_image_bytes(src_bytes: bytes, target_size: tuple[int, int]) -> bytes:
    """Resize/crop source image cleanly to target_size and return PNG bytes."""
    img = Image.open(io.BytesIO(src_bytes)).convert("RGB")
    fitted = ImageOps.fit(img, target_size, method=Image.Resampling.LANCZOS)
    out = io.BytesIO()
    fitted.save(out, format="PNG", optimize=True)
    return out.getvalue()


def render_banner_png(
    *,
    vertical_id: str,
    vertical_label: str,
    ad_text: str,
    country_language: str,
    target_size: tuple[int, int],
    variant_index: int = 1,
    background: Image.Image | None = None,
) -> bytes:
    """Render a clean advertising banner PNG with wrapped headline and accent CTA."""
    w, h = target_size
    top, bottom, accent = VERTICAL_PALETTES.get(vertical_id, VERTICAL_PALETTES["other"])
    if variant_index % 2 == 0 and background is None:
        top, bottom = bottom, top

    if background is not None:
        img = ImageOps.fit(background.convert("RGB"), target_size, method=Image.Resampling.LANCZOS)
        overlay = Image.new("RGBA", target_size, (10, 12, 24, 130))
        img = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")
    else:
        img = _make_gradient(w, h, top, bottom)

    draw = ImageDraw.Draw(img)

    # Subtle decorative accent circles
    if background is None:
        r = int(min(w, h) * 0.28)
        draw.ellipse([w - r, -int(r * 0.4), w + int(r * 0.4), r], outline=accent, width=max(2, w // 220))
        draw.ellipse([-int(r * 0.4), h - r, r, h + int(r * 0.4)], outline=accent, width=max(2, w // 220))

    pad = max(36, int(min(w, h) * 0.08))
    badge_font = _load_font(max(18, int(min(w, h) * 0.032)), bold=True)
    head_size = max(28, int(min(w, h) * 0.072))
    head_font = _load_font(head_size, bold=True)
    sub_font = _load_font(max(16, int(min(w, h) * 0.028)), bold=False)

    # Top badge
    badge_text = vertical_label.upper()
    bbox = draw.textbbox((0, 0), badge_text, font=badge_font)
    bw = bbox[2] - bbox[0] + 36
    bh = bbox[3] - bbox[1] + 20
    draw.rounded_rectangle([pad, pad, pad + bw, pad + bh], radius=bh // 2, fill=accent)
    draw.text((pad + 18, pad + 9), badge_text, fill=(18, 18, 24), font=badge_font)

    # Wrapped main headline
    clean_text = (ad_text or "").strip() or vertical_label
    approx_chars = max(12, int((w - pad * 2) / max(1, head_size * 0.56)))
    lines = textwrap.wrap(clean_text, width=approx_chars)[:6]
    line_h = int(head_size * 1.25)
    block_h = len(lines) * line_h
    y = max(pad + bh + 40, (h - block_h) // 2 - int(h * 0.03))
    for line in lines:
        draw.text((pad, y), line, fill=(255, 255, 255), font=head_font)
        y += line_h

    # Bottom footer + CTA pill
    cta_text = "ПОДРОБНЕЕ →"
    cb = draw.textbbox((0, 0), cta_text, font=badge_font)
    cw = cb[2] - cb[0] + 56
    ch = cb[3] - cb[1] + 30
    cy = h - pad - ch
    draw.rounded_rectangle([pad, cy, pad + cw, cy + ch], radius=ch // 2, fill=accent)
    draw.text((pad + 28, cy + 13), cta_text, fill=(18, 18, 24), font=badge_font)

    meta = f"{country_language} · {w}x{h} · #{variant_index}"
    mb = draw.textbbox((0, 0), meta, font=sub_font)
    draw.text((w - pad - (mb[2] - mb[0]), cy + (ch - (mb[3] - mb[1])) // 2), meta, fill=(220, 224, 235), font=sub_font)

    out = io.BytesIO()
    img.save(out, format="PNG", optimize=True)
    return out.getvalue()


async def generate_order_creatives(
    order: dict[str, Any],
    output_dir: Path,
    source_images: list[bytes] | None = None,
    openai_api_key: str | None = None,
) -> list[Path]:
    """Generate PNG creatives for 'resize' or 'image' orders and return saved file paths."""
    fmt = str(order.get("format_id", "image"))
    if fmt not in {"image", "resize"}:
        return []

    target_size = parse_creative_size(str(order.get("creative_size", "1080x1080")))
    order_dir = output_dir / f"order_{order['id']}"
    order_dir.mkdir(parents=True, exist_ok=True)
    qty = max(1, min(10, int(order.get("quantity", 1))))
    saved: list[Path] = []

    if fmt == "resize" and source_images:
        for idx, raw in enumerate(source_images[:qty], start=1):
            png = resize_image_bytes(raw, target_size)
            path = order_dir / f"resize_{idx}_{target_size[0]}x{target_size[1]}.png"
            path.write_bytes(png)
            saved.append(path)
        return saved

    # Banner generation (optional AI background if OPENAI_API_KEY is configured)
    bg: Image.Image | None = None
    if openai_api_key:
        prompt = (
            f"Modern vibrant digital advertising banner background for {order.get('vertical_label', 'business')}, "
            f"no text, no letters, clean composition, high contrast. Context: {order.get('comments') or order.get('ad_text', '')}"
        )
        bg = await _generate_ai_background(prompt, openai_api_key, target_size)

    for idx in range(1, qty + 1):
        png = render_banner_png(
            vertical_id=str(order.get("vertical_id", "other")),
            vertical_label=str(order.get("vertical_label", "Креатив")),
            ad_text=str(order.get("ad_text", "")),
            country_language=str(order.get("country_language", "")),
            target_size=target_size,
            variant_index=idx,
            background=bg,
        )
        path = order_dir / f"banner_{idx}_{target_size[0]}x{target_size[1]}.png"
        path.write_bytes(png)
        saved.append(path)
    return saved
