"""把字幕燒進影片（可選）。

做法：每一句字幕先用 Pillow 畫成一張透明小圖（只畫一次），
合成影片時再逐格貼到畫面上，所以很快，也不需要 FFmpeg 的字幕外掛。
字型、大小、顏色、外框、背景底框、位置都可以在 channel.json 的 subtitle_burn 調整。
"""
import bisect
import os
import sys
from pathlib import Path

from common import UserError, channel_settings, text_hash

DEFAULT = {
    "enabled": False,
    "font_name": "",            # 字型名稱，例如 Microsoft JhengHei、jf open 粉圓；留空用預設
    "font_path": "",            # 或直接填字型檔完整路徑（優先）
    "size": 4.5,                # 字的高度，佔畫面短邊的百分比（1080p 約 49 像素）
    "color": [255, 255, 255],   # 文字顏色 [紅, 綠, 藍]
    "outline_color": [20, 16, 36],
    "outline_width": 3,         # 外框粗細（像素，以 1080p 為準，會跟著解析度放大）；0 = 不要外框
    "box": False,               # 背景底框
    "box_color": [0, 0, 0],
    "box_opacity": 45,          # 底框不透明度 0–100
    "position": "bottom",       # bottom / middle / top
    "margin": 7,                # 距離畫面邊緣，佔畫面高度的百分比
    "max_width": 88,            # 一行最寬佔畫面寬度的百分比，超過自動換行
}

FALLBACK_FONTS = ["msjhbd.ttc", "msjh.ttc", "msyhbd.ttc", "msyh.ttc", "mingliu.ttc", "simsun.ttc", "kaiu.ttf",
                  "PingFang.ttc", "STHeiti Medium.ttc", "STHeiti Light.ttc", "Hiragino Sans GB.ttc", "Songti.ttc",
                  "NotoSansCJK-Bold.ttc", "NotoSansCJK-Regular.ttc", "NotoSansTC-Bold.otf", "NotoSansTC-Regular.otf"]


def sub_cfg(channel=None):
    c = dict(DEFAULT)
    c.update((channel or channel_settings()).get("subtitle_burn", {}))
    return c


def resolve_font(c):
    from youtube import _font_dirs, find_font
    if c.get("font_path"):
        p = Path(c["font_path"])
        if p.exists():
            return p
        raise UserError(f"找不到字幕字型檔：{p}")
    if c.get("font_name"):
        p = find_font(c["font_name"])
        if p:
            return p
        print(f"  ⚠ 找不到字型「{c['font_name']}」，字幕改用預設字型。")
    for name in FALLBACK_FONTS:
        for d in _font_dirs():
            hits = list(d.rglob(name))
            if hits:
                return hits[0]
    raise UserError("這台電腦找不到可以顯示中文的字型。" + ("請到 Windows「設定 → 時間與語言 → 語言與地區」新增「中文（台灣）」，" if sys.platform == "win32" else "") + "或把中文字型檔（.ttf／.otf）拖進程式，再到「⑤ 影片」的「字幕」分頁選擇。")


class Burner:
    def __init__(self, cues, c, W, H):
        from PIL import ImageFont
        self.c, self.W, self.H = c, W, H
        self.cues = cues
        self.starts = [q["start"] for q in cues]
        short = min(W, H)
        self.px = max(12, round(short * float(c["size"]) / 100))
        self.scale = short / 1080
        self.font_path = resolve_font(c)
        self.font = ImageFont.truetype(str(self.font_path), self.px)
        self.cache = {}

    def style_key(self):
        keys = ("size", "color", "outline_color", "outline_width", "box", "box_color", "box_opacity",
                "position", "margin", "max_width")
        return text_hash("sub-v1", str(self.font_path), *(str(self.c[k]) for k in keys))

    def range_key(self, t0, t1):
        """這段時間內出現的字幕內容（給片段快取用）。"""
        parts = [f"{q['start']:.3f}-{q['end']:.3f}:{q['text']}" for q in self.cues
                 if q["end"] > t0 and q["start"] < t1]
        return text_hash(self.style_key(), *parts)

    def _wrap(self, text):
        maxw = self.W * float(self.c["max_width"]) / 100
        lines = []
        for para in text.split("\n"):
            spaced = " " in para.strip()
            units = para.split(" ") if spaced else list(para)
            cur = ""
            for u in units:
                trial = (cur + " " + u).strip() if spaced else cur + u
                if cur and self.font.getlength(trial) > maxw:
                    lines.append(cur)
                    cur = u
                else:
                    cur = trial
            if cur:
                lines.append(cur)
        return lines or [""]

    def _render(self, i):
        import numpy as np
        from PIL import Image, ImageDraw
        c = self.c
        lines = self._wrap(self.cues[i]["text"])
        ow = round(int(c["outline_width"]) * self.scale)
        asc, desc = self.font.getmetrics()
        line_h = asc + desc
        gap = round(self.px * 0.25)
        widths = [self.font.getlength(l) for l in lines]
        pad_x = round(self.px * (0.6 if c["box"] else 0.1)) + ow
        pad_y = round(self.px * (0.3 if c["box"] else 0.1)) + ow
        w = int(max(widths) + pad_x * 2)
        h = int(line_h * len(lines) + gap * (len(lines) - 1) + pad_y * 2)
        img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        if c["box"]:
            a = round(255 * max(0, min(100, float(c["box_opacity"]))) / 100)
            d.rounded_rectangle([0, 0, w - 1, h - 1], radius=round(self.px * 0.3),
                                fill=tuple(c["box_color"]) + (a,))
        y = pad_y
        for line, lw in zip(lines, widths):
            x = (w - lw) / 2
            d.text((x, y), line, font=self.font, fill=tuple(c["color"]) + (255,),
                   stroke_width=ow, stroke_fill=tuple(c["outline_color"]) + (255,))
            y += line_h + gap
        arr = np.asarray(img).astype("float32")
        rgb = arr[:, :, 2::-1]                        # RGB → BGR（OpenCV 的順序）
        alpha = arr[:, :, 3:4] / 255.0
        margin = round(self.H * float(c["margin"]) / 100)
        pos = c.get("position", "bottom")
        if pos == "top":
            top = margin
        elif pos == "middle":
            top = (self.H - h) // 2
        else:
            top = self.H - margin - h
        left = (self.W - w) // 2
        return rgb, alpha, max(0, left), max(0, top)

    def cue_at(self, t):
        i = bisect.bisect_right(self.starts, t) - 1
        if i >= 0 and self.cues[i]["start"] <= t < self.cues[i]["end"]:
            return i
        return None

    def apply(self, frame, t):
        i = self.cue_at(t)
        if i is None:
            return frame
        if i not in self.cache:
            self.cache[i] = self._render(i)
        rgb, alpha, x, y = self.cache[i]
        h = min(rgb.shape[0], self.H - y)
        w = min(rgb.shape[1], self.W - x)
        if h <= 0 or w <= 0:
            return frame
        region = frame[y:y + h, x:x + w].astype("float32")
        a = alpha[:h, :w]
        frame[y:y + h, x:x + w] = (region * (1 - a) + rgb[:h, :w] * a).astype("uint8")
        return frame


def make_burner(project, W, H, channel=None):
    """字幕燒錄關閉時回傳 None。"""
    c = sub_cfg(channel)
    if not c.get("enabled"):
        return None
    from transcribe import read_srt
    cues = read_srt(project.srt)
    return Burner(cues, c, W, H)


def preview(project, out_path, W=1920, H=1080, channel=None):
    """用第一句字幕畫一張預覽圖（深色背景），方便調整樣式。"""
    import cv2
    import numpy as np
    c = sub_cfg(channel)
    c["enabled"] = True
    try:
        from transcribe import read_srt
        cues = read_srt(project.srt)[:1] if project and project.srt.exists() else []
    except UserError:
        cues = []
    if not cues:
        cues = [{"start": 0, "end": 5, "text": "小狐狸提著燈籠，慢慢走進月光森林"}]
    b = Burner(cues, c, W, H)
    frame = np.zeros((H, W, 3), dtype="uint8")
    frame[:] = (90, 60, 40)                           # 深藍底色（BGR）
    frame = b.apply(frame, cues[0]["start"] + 0.01)
    ok, buf = cv2.imencode(".png", frame)
    if ok:
        buf.tofile(str(out_path))
    return out_path
