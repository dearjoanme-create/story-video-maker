"""產生 MSIX 需要的圖示（從 ui\\icon.png 縮放），放到 build\\msix\\layout\\Assets。"""
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
out = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "build" / "msix" / "layout" / "Assets"
out.mkdir(parents=True, exist_ok=True)
src = Image.open(ROOT / "ui" / "icon.png").convert("RGBA")

SQUARE = {"Square44x44Logo.png": 44, "Square150x150Logo.png": 150, "StoreLogo.png": 50,
          "Square44x44Logo.targetsize-256_altform-unplated.png": 256}
for name, n in SQUARE.items():
    pad = 0 if "targetsize" in name or n <= 50 else round(n * 0.12)
    canvas = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    icon = src.resize((n - pad * 2, n - pad * 2), Image.LANCZOS)
    canvas.paste(icon, (pad, pad), icon)
    canvas.save(out / name)

w, h = 310, 150
canvas = Image.new("RGBA", (w, h), (0, 0, 0, 0))
icon = src.resize((110, 110), Image.LANCZOS)
canvas.paste(icon, ((w - 110) // 2, (h - 110) // 2), icon)
canvas.save(out / "Wide310x150Logo.png")
print(f"圖示已產生：{out}")
