"""Assemble the README demo video from the frames make_demo_frames.py rendered.

Run after tests/make_demo_frames.py:
    python tests/make_demo_video.py
Needs ffmpeg and the Inter font. Writes ../docs/demo/retail-pos-demo.mp4 and poster.jpg.
"""
import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

import os
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
FR = ROOT.parent / "docs" / "demo_frames"
DEST = ROOT.parent / "docs" / "demo"; DEST.mkdir(parents=True, exist_ok=True)
OUT = Path(tempfile.mkdtemp(prefix="retailpos_video_"))
ICON = ROOT / "installer" / "retailpos.ico"
W, H = 1920, 1080
GREEN, DEEP, MINT, WHITE = (25, 60, 44), (17, 43, 31), (224, 232, 227), (255, 255, 255)
AREA_TOP, AREA_H, AREA_W = 34, 900, 1800  # where the app window goes
CAPTION_Y = AREA_TOP + AREA_H + 18


def fit(img):
    """Scale that fits a captured window into the video's app area, whatever size it was captured at."""
    return min(AREA_W / img.width, AREA_H / img.height)


def font(size, weight="SemiBold"):
    for name in (f"Inter-{weight}", "Inter", "DejaVuSans"):
        for base in ("/usr/share/fonts/truetype/inter", "/usr/share/fonts/opentype/inter", "/usr/share/fonts/truetype/dejavu"):
            for ext in (".ttf", ".otf"):
                p = Path(base) / (name + ext)
                if p.exists():
                    return ImageFont.truetype(str(p), size)
    import subprocess
    path = subprocess.run(["fc-match", "-f", "%{file}", f"Inter:{weight.lower()}"], capture_output=True, text=True).stdout
    return ImageFont.truetype(path, size)


def background():
    img = Image.new("RGB", (W, H), DEEP)
    glow = Image.new("RGB", (W, H), GREEN)
    mask = Image.new("L", (W, H), 0)
    ImageDraw.Draw(mask).ellipse((-300, -500, W + 300, H + 100), fill=255)
    img.paste(glow, (0, 0), mask.filter(ImageFilter.GaussianBlur(220)))
    return img


def window_card(shot, scale):
    w, h = round(shot.width * scale), round(shot.height * scale)
    shot = shot.convert("RGB").resize((w, h), Image.LANCZOS)
    radius = 18
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, w - 1, h - 1), radius=radius, fill=255)
    return shot, mask


def place(canvas, shot, scale, center_x, center_y, shadow=60):
    img, mask = window_card(shot, scale)
    x, y = round(center_x - img.width / 2), round(center_y - img.height / 2)
    sh = Image.new("L", (W, H), 0)
    ImageDraw.Draw(sh).rounded_rectangle((x + 6, y + 16, x + img.width + 6, y + img.height + 16), radius=24, fill=shadow)
    canvas.paste((0, 0, 0), (0, 0), sh.filter(ImageFilter.GaussianBlur(22)))
    canvas.paste(img, (x, y), mask)


def caption(canvas, text):
    d = ImageDraw.Draw(canvas)
    f = font(40)
    tw = d.textlength(text, font=f)
    d.text(((W - tw) / 2, CAPTION_Y + 26), text, font=f, fill=WHITE)


def scene(entry):
    canvas = background()
    cx, cy = W / 2, AREA_TOP + AREA_H / 2
    if "behind" in entry:
        behind = Image.open(FR / entry["behind"])
        scale = fit(behind)
        place(canvas, behind, scale, cx, cy)
        bw, bh = round(behind.width * scale), round(behind.height * scale)
        bx, by = round(cx - bw / 2), round(cy - bh / 2)
        dim = Image.new("L", (W, H), 0)
        ImageDraw.Draw(dim).rounded_rectangle((bx, by, bx + bw - 1, by + bh - 1), radius=18, fill=120)
        canvas.paste((8, 20, 14), (0, 0), dim)
        dialog = Image.open(FR / entry["file"])
        place(canvas, dialog, min(scale * 1.08, (AREA_H - 40) / dialog.height), cx, cy, shadow=140)
    else:
        shot = Image.open(FR / entry["file"])
        place(canvas, shot, fit(shot), cx, cy)
    caption(canvas, entry["caption"])
    return canvas




def poster(still):
    img = still.convert("RGB").resize((1280, 720), Image.LANCZOS)
    d = ImageDraw.Draw(img, "RGBA")
    cx, cy, r = 640, 330, 62
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(17, 43, 31, 225))
    d.polygon([(cx - 20, cy - 32), (cx - 20, cy + 32), (cx + 34, cy)], fill=(255, 255, 255, 255))
    return img


def title_card():
    canvas = background()
    d = ImageDraw.Draw(canvas)
    icon = Image.open(ICON); icon.size = (256, 256); icon = icon.convert("RGBA").resize((220, 220), Image.LANCZOS)
    ImageDraw.Draw(canvas).rounded_rectangle(((W - 220) // 2 - 6, 250 - 6, (W + 220) // 2 + 6, 250 + 220 + 6), radius=int(220 * 0.22), outline=(70, 112, 90), width=3)
    canvas.paste(icon, ((W - 220) // 2, 250), icon)
    for text, size, weight, y, fill in (("Retail POS", 104, "Bold", 500, WHITE),
                                        ("Point of sale and store management for shops and supermarkets", 40, "Regular", 650, MINT),
                                        ("DH and TVA  ·  touch or keyboard  ·  loyalty points  ·  English, French, Arabic", 34, "Regular", 720, (170, 196, 182))):
        f = font(size, weight)
        d.text(((W - d.textlength(text, font=f)) / 2, y), text, font=f, fill=fill)
    return canvas


def end_card():
    canvas = background()
    d = ImageDraw.Draw(canvas)
    icon = Image.open(ICON); icon.size = (256, 256); icon = icon.convert("RGBA").resize((150, 150), Image.LANCZOS)
    ImageDraw.Draw(canvas).rounded_rectangle(((W - 150) // 2 - 6, 250 - 6, (W + 150) // 2 + 6, 250 + 150 + 6), radius=int(150 * 0.22), outline=(70, 112, 90), width=3)
    canvas.paste(icon, ((W - 150) // 2, 250), icon)
    lines = (("Free and open source", 72, "Bold", 450, WHITE),
             ("github.com/IliasJf/retail-pos", 52, "SemiBold", 560, MINT),
             ("Windows installer  ·  Python and Qt  ·  SQLite  ·  tested on every change", 34, "Regular", 660, (170, 196, 182)))
    for text, size, weight, y, fill in lines:
        f = font(size, weight)
        d.text(((W - d.textlength(text, font=f)) / 2, y), text, font=f, fill=fill)
    return canvas


scenes = json.loads((FR / "scenes.json").read_text(encoding="utf-8"))
# The scene marked as the poster (the payment step with the change shown); else the middle one.
POSTER_STILL = next((f"s{i:02d}.png" for i, e in enumerate(scenes) if e.get("poster")), f"s{len(scenes) // 2:02d}.png")
plan = [{"still": "title.png", "seconds": 3.2}]
title_card().save(OUT / "title.png")
for i, entry in enumerate(scenes):
    name = f"s{i:02d}.png"
    scene(entry).save(OUT / name)
    plan.append({"still": name, "seconds": entry["seconds"], "same_screen": entry["caption"] == scenes[i - 1]["caption"] if i else False})
end_card().save(OUT / "end.png")
plan.append({"still": "end.png", "seconds": 4.5})
# One encode: each still is held for its time, with short cross-fades (quicker while scanning).
inputs, filters = [], []
for i, p in enumerate(plan):
    inputs += ["-framerate", "30", "-i", str(OUT / p["still"])]
    filters.append(f"[{i}:v]format=yuv420p,loop=-1:1,trim=duration={p['seconds']:.3f},setpts=PTS-STARTPTS,fps=30[v{i}]")
prev, t = "v0", plan[0]["seconds"]
for i in range(1, len(plan)):
    fade = 0.15 if plan[i].get("same_screen") else 0.4
    filters.append(f"[{prev}][v{i}]xfade=transition=fade:duration={fade}:offset={t - fade:.3f}[x{i}]")
    prev, t = f"x{i}", t + plan[i]["seconds"] - fade
tmp = DEST / "retail-pos-demo.tmp.mp4"
subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *inputs, "-filter_complex", ";".join(filters), "-map", f"[{prev}]",
                "-c:v", "libx264", "-crf", "20", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
                "-r", "30", str(tmp)], check=True)
os.replace(tmp, DEST / "retail-pos-demo.mp4")
poster(Image.open(OUT / POSTER_STILL)).save(DEST / "poster.jpg", quality=88)
print(f"{DEST / 'retail-pos-demo.mp4'}: {t:.1f} s")
