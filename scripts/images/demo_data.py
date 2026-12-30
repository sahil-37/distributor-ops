"""Fill an empty database with a small, fictional catalogue for the Product
Images screens, and draw a product picture for each item.

    cd web && DATABASE_URL=postgres://localhost/demo npx drizzle-kit push
    python scripts/images/demo_data.py postgres://localhost/demo

Then run the web app against it (`make demo-images`). Every product, brand,
item number, source site and picture here is invented; the flags use the
pipeline's own definitions, so the screens read exactly as they do on real
data. Pictures are written to web/public/demo/ (not committed).
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from imagesourcing.flags import FLAG_DEFS

BASE = Path(__file__).resolve().parents[2]
OUT = BASE / "web" / "public" / "demo"

# id, name, category, status, flags, confidence, tier, pack, size, picture
# picture: (shape, colour, brand, variant)
P = [
    # drinks
    ("900101", "FIZZWELL COLA 12OZ CAN 12PK", "DRINKS", "accepted", [], 0.97, 1, 12, "12 OZ",
     ("carton", "#c8102e", "FIZZWELL", "COLA 12 PACK")),
    ("900102", "FIZZWELL LEMON LIME 20OZ", "DRINKS", "accepted", [], 0.95, 1, 1, "20 OZ",
     ("bottle", "#3a9d23", "FIZZWELL", "LEMON LIME")),
    ("900103", "CLEARSPRING SELTZER LIME 1L", "DRINKS", "accepted", [], 0.96, 1, 1, "1 L",
     ("bottle", "#6cc24a", "CLEARSPRING", "LIME SELTZER")),
    ("900104", "CLEARSPRING SELTZER BLACK CHERRY 1L", "DRINKS", "accepted", ["size_unverified"], 0.9,
     2, 1, "1 L", ("bottle", "#7a1f3d", "CLEARSPRING", "BLACK CHERRY")),
    ("900105", "VOLTA ENERGY ORIGINAL 16OZ 12PK", "DRINKS", "accepted",
     ["unit_shown_for_pack", "low_confidence"], 0.82, 2, 12, "16 OZ",
     ("can", "#1f4e9c", "VOLTA", "ENERGY")),
    ("900106", "ORCHARD GOLD APPLE JUICE 10OZ 24PK", "DRINKS", "review", ["pack_count_unreadable"],
     0.86, 2, 24, "10 OZ", ("carton", "#e0a526", "ORCHARD GOLD", "APPLE JUICE")),
    # snacks
    ("900201", "CRUNCHO NACHO CHEESE 1OZ 50CT", "SNACKS", "accepted", [], 0.96, 1, 50, "1 OZ",
     ("bag", "#f26b1d", "CRUNCHO", "NACHO CHEESE")),
    ("900202", "CRUNCHO BBQ 2.5OZ", "SNACKS", "accepted", [], 0.94, 1, 1, "2.5 OZ",
     ("bag", "#8b2c1c", "CRUNCHO", "BBQ")),
    ("900203", "GOLDEN TWIST PRETZEL RODS 16OZ", "SNACKS", "accepted", ["not_studio_shot"], 0.91, 2,
     1, "16 OZ", ("bag", "#c9932f", "GOLDEN TWIST", "PRETZEL RODS")),
    ("900204", "TRAILBOUND TRAIL MIX 2OZ 12CT", "SNACKS", "accepted",
     ["unit_shown_for_pack", "size_unverified", "low_confidence"], 0.8, 2, 12, "2 OZ",
     ("bag", "#5b7b3a", "TRAILBOUND", "TRAIL MIX")),
    # candy
    ("900301", "CARAMEL CRISP KING SIZE 24CT", "CANDY", "accepted", [], 0.95, 1, 24, "3.3 OZ",
     ("box", "#6b3e26", "CARAMEL CRISP", "KING SIZE")),
    ("900302", "NOUGAT BAR 36CT", "CANDY", "accepted", ["qualifier_unconfirmed"], 0.88, 2, 36,
     "1.9 OZ", ("box", "#3b5ba5", "NOUGAT BAR", "36 COUNT")),
    ("900303", "FRUIT CHEW 15CT GRAPE", "CANDY", "accepted", [], 0.93, 1, 15, "1.8 OZ",
     ("box", "#6a2c91", "FRUIT CHEW", "GRAPE")),
    ("900304", "POLAR MINT TIN PEPPERMINT 12CT", "CANDY", "review", ["label_not_legible"], 0.84, 2,
     12, "1.2 OZ", ("tin", "#2b8fbd", "POLAR MINT", "PEPPERMINT")),
    # household
    ("900401", "SUDSY DISH SOAP 24OZ LEMON", "HOUSEHOLD", "accepted", [], 0.97, 1, 1, "24 OZ",
     ("bottle", "#f2c200", "SUDSY", "DISH SOAP")),
    ("900402", "FRESHFOLD DRYER SHEETS 40CT", "HOUSEHOLD", "accepted", [], 0.95, 1, 1, "40 CT",
     ("box", "#9b59b6", "FRESHFOLD", "DRYER SHEETS")),
    ("900403", "BRIGHTHOME BLEACH 64OZ", "HOUSEHOLD", "accepted", ["size_unverified"], 0.89, 2, 1,
     "64 OZ", ("jug", "#2e86c1", "BRIGHTHOME", "BLEACH")),
    ("900404", "CLEARVIEW WINDOW SPRAY 32OZ", "HOUSEHOLD", "accepted", [], 0.94, 1, 1, "32 OZ",
     ("bottle", "#17a2b8", "CLEARVIEW", "WINDOW SPRAY")),
    # health and beauty
    ("900501", "SOOTHE PAIN RELIEF 24CT CAPLETS", "HEALTH & BEAUTY", "accepted", [], 0.96, 1, 1,
     "24 CT", ("box", "#d62d20", "SOOTHE", "PAIN RELIEF")),
    ("900502", "PUREBAR SOAP ORIGINAL 3PK", "HEALTH & BEAUTY", "accepted",
     ["pack_shown_for_single"], 0.87, 2, 3, "4 OZ", ("box", "#5dade2", "PUREBAR", "SOAP 3 PACK")),
    ("900503", "SMILEBRIGHT TOOTHPASTE 4OZ MINT", "HEALTH & BEAUTY", "accepted", [], 0.95, 1, 1,
     "4 OZ", ("tube", "#1abc9c", "SMILEBRIGHT", "MINT")),
    # grocery
    ("900601", "HOMESTYLE CHICKEN NOODLE SOUP 10.5OZ", "GROCERY", "accepted", [], 0.96, 1, 1,
     "10.5 OZ", ("can", "#c0392b", "HOMESTYLE", "CHICKEN NOODLE")),
    ("900602", "SUNRISE CORN FLAKES 12OZ", "GROCERY", "accepted", [], 0.95, 1, 1, "12 OZ",
     ("box", "#f39c12", "SUNRISE", "CORN FLAKES")),
    ("900603", "PASTA ELBOWS 16OZ", "GROCERY", "accepted", ["assorted_row"], 0.9, 2, 1, "16 OZ",
     ("bag", "#e67e22", "PASTA", "ELBOWS")),
]

# Products with no usable picture.
NONE = [
    ("900701", "GIFT SET HOLIDAY ASSORTED 6PC", "SEASONAL", "no_match", 6, "6 PC",
     "c0: This is a single ornament, not the requested six-piece gift set; "
     "c1: The box shows a different brand's set; "
     "c2: A photo of a store shelf, the product cannot be identified"),
    ("900702", "PHONE CABLE USB-C 3FT", "GENERAL", "no_match", 1, "3 FT",
     "c0: This is a 6 ft cable, not the requested 3 ft; c1: This is a wall charger, not a cable"),
    ("900703", "SEASONAL WREATH 18IN", "SEASONAL", "not_sourced", 1, "18 IN", None),
]

SITES = ["shop.example", "grocer.example", "wholesale.example", "market.example"]


def font(size: int, bold: bool = True):
    name = "Arial Bold.ttf" if bold else "Arial.ttf"
    try:
        return ImageFont.truetype(f"/System/Library/Fonts/Supplemental/{name}", size)
    except OSError:
        return ImageFont.load_default(size)


def label(draw, box, brand, variant, colour):
    x0, y0, x1, y1 = box
    draw.rectangle(box, fill="white")
    cx = (x0 + x1) / 2
    for text, size, fill, dy in ((brand, 30, colour, 0.36), (variant, 20, "#333333", 0.68)):
        f = font(size)
        while draw.textlength(text, font=f) > (x1 - x0) * 0.88 and size > 10:
            size -= 2
            f = font(size)
        w = draw.textlength(text, font=f)
        draw.text((cx - w / 2, y0 + (y1 - y0) * dy - size / 2), text, font=f, fill=fill)


def picture(shape: str, colour: str, brand: str, variant: str) -> Image.Image:
    im = Image.new("RGB", (600, 600), "white")
    shadow = Image.new("L", (600, 600), 0)
    sd = ImageDraw.Draw(shadow)
    sd.ellipse((150, 520, 450, 560), fill=90)
    im.paste((210, 210, 210), mask=shadow.filter(ImageFilter.GaussianBlur(12)))
    d = ImageDraw.Draw(im)
    if shape in ("can",):
        d.rounded_rectangle((200, 110, 400, 540), 28, fill=colour)
        d.rectangle((210, 100, 390, 118), fill="#bdbdbd")
        label(d, (212, 250, 388, 400), brand, variant, colour)
    elif shape == "bottle":
        d.rounded_rectangle((265, 60, 335, 110), 8, fill="#2d2d2d")
        d.polygon([(270, 110), (330, 110), (390, 220), (210, 220)], fill=colour)
        d.rounded_rectangle((210, 200, 390, 545), 30, fill=colour)
        label(d, (218, 300, 382, 440), brand, variant, colour)
    elif shape == "jug":
        d.rounded_rectangle((275, 70, 335, 120), 8, fill="#2d2d2d")
        d.rounded_rectangle((170, 120, 430, 545), 40, fill=colour)
        d.rounded_rectangle((360, 150, 420, 260), 25, outline="white", width=12)
        label(d, (190, 300, 410, 450), brand, variant, colour)
    elif shape == "carton":
        d.polygon([(120, 170), (480, 170), (500, 200), (100, 200)], fill=colour)
        d.rectangle((100, 200, 500, 520), fill=colour)
        label(d, (130, 260, 470, 450), brand, variant, colour)
    elif shape == "bag":
        d.polygon([(170, 90), (430, 90), (455, 540), (145, 540)], fill=colour)
        for y in (90, 530):
            d.rectangle((165, y, 435, y + 14), fill="#ffffff" if y == 90 else colour)
        label(d, (185, 230, 415, 420), brand, variant, colour)
    elif shape == "tin":
        d.rounded_rectangle((150, 240, 450, 470), 40, fill=colour)
        label(d, (180, 285, 420, 425), brand, variant, colour)
    elif shape == "tube":
        d.polygon([(160, 200), (440, 200), (470, 420), (130, 420)], fill=colour)
        d.rounded_rectangle((260, 420, 340, 500), 10, fill="#f5f5f5")
        label(d, (190, 240, 410, 380), brand, variant, colour)
    else:  # box
        d.rectangle((150, 110, 450, 540), fill=colour)
        d.polygon([(150, 110), (180, 85), (480, 85), (450, 110)], fill=colour)
        r, g, b = (int(colour[i:i + 2], 16) for i in (1, 3, 5))
        d.polygon([(450, 110), (480, 85), (480, 515), (450, 540)],
                  fill=(int(r * 0.7), int(g * 0.7), int(b * 0.7)))
        label(d, (170, 230, 430, 420), brand, variant, colour)
    return im


def sql_literal(v) -> str:
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, (list, dict)):
        return "'" + json.dumps(v).replace("'", "''") + "'::jsonb"
    return "'" + str(v).replace("'", "''") + "'"


def insert(table: str, row: dict) -> str:
    cols = ", ".join(row)
    vals = ", ".join(sql_literal(v) for v in row.values())
    return f"insert into {table} ({cols}) values ({vals});"


def statements() -> list[str]:
    out = ["insert into runs (id, label, row_count) values ('demo', 'Demo catalogue', "
           f"{len(P) + len(NONE)});"]
    for i, (pid, name, cat, status, flags, conf, tier, pack, size, pic) in enumerate(P):
        shape, colour, brand, variant = pic
        severity = "flagged" if flags or status == "review" else "clean"
        details = [{"code": c, "label": FLAG_DEFS[c][0], "why": FLAG_DEFS[c][1]} for c in flags]
        shown_pack = 1 if "unit_shown_for_pack" in flags else (6 if "pack_shown_for_single" in flags else pack)
        url = f"/demo/{pid}.jpg"
        out.append(insert("products", {
            "id": pid, "name": name, "batch": cat.lower(), "category": cat, "status": status,
            "severity": severity, "flags": details, "confidence": conf, "tier": tier,
            "source": SITES[i % len(SITES)],
            "reason": (f"tier {tier}: Correct product and variant" +
                       ("." if tier == 1 else ", but not every detail could be confirmed.")),
            "cat_size": size, "cat_pack": pack,
            "det_size": None if "size_unverified" in flags else size,
            "det_pack": None if "pack_count_unreadable" in flags else shown_pack,
            "det_flavour": variant, "det_container": shape if shape != "carton" else "box",
            "source_url": f"https://{SITES[i % len(SITES)]}/p/{pid}", "image_url": url,
            "enhanced_url": url, "thumb_url": url, "has_trace": False, "run_id": "demo",
        }))
        if status == "accepted":
            state = "failed" if pid == "900204" else "done"
            out.append(insert("upload_jobs", {
                "product_id": pid, "image_url": url, "origin": "pipeline", "state": state,
                "attempts": 1, "outcome": "saved" if state == "done" else None,
                "error": "save not confirmed" if state == "failed" else None,
            }))
        if pid in ("900101", "900301", "900401"):
            out.append(insert("reviews", {"product_id": pid, "decision": "approved",
                                          "reviewer": "demo"}))
    for pid, name, cat, status, pack, size, reason in NONE:
        out.append(insert("products", {
            "id": pid, "name": name, "batch": cat.lower(), "category": cat, "status": status,
            "severity": "blunder" if status == "no_match" else "unsourced", "flags": [],
            "confidence": 0.0 if status == "no_match" else None, "tier": None, "source": None,
            "reason": reason, "cat_size": size, "cat_pack": pack, "has_trace": False,
            "run_id": "demo",
        }))
    return out


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__)
        return 2
    OUT.mkdir(parents=True, exist_ok=True)
    for pid, *_rest, pic in P:
        picture(*pic).save(OUT / f"{pid}.jpg", quality=90)
    sql = "begin;\ndelete from upload_jobs; delete from reviews; delete from overrides;\n" \
          "delete from products; delete from runs;\n" + "\n".join(statements()) + "\ncommit;\n"
    subprocess.run(["psql", argv[0], "-v", "ON_ERROR_STOP=1", "-q"], input=sql, text=True,
                   check=True)
    print(f"{len(P) + len(NONE)} demo products, {len(P)} pictures in {OUT.relative_to(BASE)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
