from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


ROOT = Path(__file__).resolve().parents[1]
PAGES = ROOT / ".docx-qa" / "pages"
OUT = ROOT / ".docx-qa" / "contact-sheets"
OUT.mkdir(parents=True, exist_ok=True)

try:
    FONT = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 18)
except OSError:
    FONT = ImageFont.load_default()

for report_dir in sorted(path for path in PAGES.iterdir() if path.is_dir()):
    pages = sorted(report_dir.glob("page-*.png"))
    thumbs = []
    for page in pages:
        image = Image.open(page).convert("RGB")
        image.thumbnail((360, 510))
        thumbs.append((page.name, image.copy()))
    columns = 4
    cell_w, cell_h = 390, 560
    rows = (len(thumbs) + columns - 1) // columns
    sheet = Image.new("RGB", (columns * cell_w, rows * cell_h), "#d7dde6")
    draw = ImageDraw.Draw(sheet)
    for index, (name, image) in enumerate(thumbs):
        x = (index % columns) * cell_w + 15
        y = (index // columns) * cell_h + 35
        draw.text((x, y - 27), name, font=FONT, fill="#1f2937")
        sheet.paste(image, (x, y))
    sheet.save(OUT / f"{report_dir.name}.png")
