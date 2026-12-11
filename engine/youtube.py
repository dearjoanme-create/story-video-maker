"""首圖（YouTube 縮圖）：AI 生成首圖專用畫面（不含文字）＋程式寫上標語，有 3 個版本可選。

大字標語由 AI 先建議，可以直接改；小字自己填（例如節目名稱、集數）。
字型缺字時，那幾個字自動改用系統的中文字型，不會出現方框。
"""
import json
import os
import re
import sys
import time
from pathlib import Path

from common import (UserError, app_settings, channel_dir, channel_settings, load_json, save_json)
from scenes import load_scenes

W, H = 1280, 720

DEFAULT_YT = {
    "thumbnail": {
        "font_name": "",
        "font_path": "",
        "fallback_fonts": ["msjhbd.ttc", "msjh.ttc", "msyhbd.ttc", "msyh.ttc", "mingliu.ttc", "PingFang.ttc",
                           "STHeiti Medium.ttc", "Hiragino Sans GB.ttc", "NotoSansCJK-Bold.ttc", "NotoSansTC-Bold.otf"],
        "variants": 3,
        "text_color": [255, 255, 255],
        "stroke_color": [40, 30, 60],
        "label_color": [255, 236, 170],
        "text_size": 0,            # 大字大小（像素，首圖 1280×720）；0 = 自動
        "line_gap": 1.15,          # 行距（字高的倍數）
        "margin": 64,              # 與邊緣的距離
        "align": "left",           # 文字位置：left 靠左／center 置中／right 靠右
        "pos_y": 50,               # 上下位置（文字區中心在畫面高度的百分比，50 = 正中間）
        "label_font_path": "",     # 小字字型；空白 = 跟大字一樣
        "label_size": 0,           # 小字大小；0 = 自動（大字的 0.42 倍）
        "label_box": True,         # 小字底框
        "label_box_color": [20, 14, 40],
        "label_box_opacity": 59,   # 0～100
    },
}

PROMPT = """你是 YouTube 影片的首圖設計師。影片內容是{kind}。
請依照下面這支影片的資料，設計 {v} 張不同的首圖。

【影片名稱】{project}
【內容摘要】{summary}
【分段】
{acts}
【場景清單（場景編號｜旁白開頭）】
{scenes}

請輸出 JSON：
{{"thumbnails": [
   {{"hook": "首圖大字標語（4–10 個字，口語，{thumb}）",
     "act_no": 1,
     "art": "首圖畫面描述（繁體中文 2–3 句）：同一個連續的場景（不要分割畫面或邊框），清楚的主體在右半邊、近一點的構圖、對比強；左側是同一場景中比較單純的部分（天空、霧氣、遠景），留給文字；不要出現任何文字"}}
]}}
規則：
- thumbnails 剛好 {v} 個，畫面與標語要明顯不同（例如不同段落、不同角度）
- act_no 是那張首圖畫面屬於哪一段（沒有分段就填 0）
- 標語不要誇大或聳動，不要用驚嘆號堆疊
- {people}"""


# ---------- 設定 ----------

def yt_cfg():
    cfg = json.loads(json.dumps(DEFAULT_YT))
    user = channel_settings().get("youtube", {})
    for k, v in user.items():
        if k == "thumbnail" and isinstance(v, dict):
            cfg["thumbnail"].update(v)
        elif not k.startswith("_"):
            cfg[k] = v
    return cfg


def out_dir(project):
    d = project.dir / "youtube"
    d.mkdir(exist_ok=True)
    return d


# ---------- 字體 ----------

def _font_dirs():
    dirs = []
    if os.name == "nt":
        dirs.append(Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts")
        if os.environ.get("LOCALAPPDATA"):
            dirs.append(Path(os.environ["LOCALAPPDATA"]) / "Microsoft" / "Windows" / "Fonts")
    elif sys.platform == "darwin":
        dirs += [Path("/System/Library/Fonts"), Path("/Library/Fonts"), Path.home() / "Library" / "Fonts"]
        assets = Path("/System/Library/AssetsV2")            # 蘋方等系統字型有時放在這裡
        if assets.exists():
            dirs += [d for d in assets.glob("com_apple_MobileAsset_Font*")]
    else:
        dirs += [Path("/usr/share/fonts"), Path.home() / ".fonts", Path("/usr/local/share/fonts")]
    return [d for d in dirs if d.exists()]


def _registry_font(name):
    if os.name != "nt":
        return None
    import winreg
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(root, r"Software\Microsoft\Windows NT\CurrentVersion\Fonts") as k:
                i = 0
                while True:
                    try:
                        val_name, val, _ = winreg.EnumValue(k, i)
                    except OSError:
                        break
                    i += 1
                    if val_name.lower().startswith(name.lower()):
                        p = Path(val)
                        if not p.is_absolute():
                            p = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / val
                        if p.exists():
                            return p
        except OSError:
            continue
    return None


def find_font(name):
    """用字型名稱（例如 Microsoft JhengHei）找到字型檔。找不到回傳 None。"""
    from PIL import ImageFont
    p = _registry_font(name)
    if p:
        return p
    exts = (".ttf", ".otf", ".ttc")
    files = [f for d in _font_dirs() for f in d.rglob("*") if f.suffix.lower() in exts]
    for f in files:                                   # 檔名相同最快
        if f.stem.lower() == name.lower():
            return f
    for f in files:                                   # 再看字體內部的名稱
        try:
            fam = ImageFont.truetype(str(f), 20).getname()[0]
        except Exception:
            continue
        if fam and fam.lower() == name.lower():
            return f
    return None


def load_fonts(tcfg):
    """回傳 (主要字體路徑, 備用字體路徑, 說明訊息)。"""
    main = Path(tcfg["font_path"]) if tcfg.get("font_path") and Path(tcfg["font_path"]).exists() else find_font(tcfg["font_name"] or "msjhbd")
    fb = None
    for name in tcfg.get("fallback_fonts", []):
        for d in _font_dirs():
            hits = list(d.rglob(name))
            if hits:
                fb = hits[0]
                break
        if fb:
            break
    msg = ""
    if main is None:
        msg = f"⚠ 找不到字型「{tcfg['font_name']}」，首圖改用{'系統中文字型' if fb else '預設字型'}。" if tcfg.get("font_name") else ""
        main = fb
    if main is None:
        raise UserError("這台電腦找不到可以顯示中文的字型。請到 Windows「設定 → 時間與語言 → 語言與地區」新增「中文（台灣）」，或把中文字型檔（.ttf／.otf）拖進程式，再到「⑥ 首圖」的「首圖文字樣式」選擇。")
    return main, fb, msg


class MixedFont:
    """主要字體缺字時，那個字改用備用字體（避免缺字變成方框）。"""

    def __init__(self, main, fallback, size):
        from PIL import ImageFont
        self.main = ImageFont.truetype(str(main), size)
        self.fb = ImageFont.truetype(str(fallback), size) if fallback else None
        self.size = size
        self._notdef = self._mask_key(self.main, "\U0010FFFD")
        self._cache = {}

    @staticmethod
    def _mask_key(font, ch):
        m = font.getmask(ch)
        return (m.size, bytes(m))

    def font_for(self, ch):
        if ch in self._cache:
            return self._cache[ch]
        f = self.main
        if self.fb and not ch.isspace():
            key = self._mask_key(self.main, ch)
            if key == self._notdef or key[0][0] == 0:
                f = self.fb
        self._cache[ch] = f
        return f

    def missing(self, text):
        return [c for c in text if self.font_for(c) is not self.main]

    def width(self, text):
        return sum(self.font_for(c).getlength(c) for c in text)

    def draw(self, d, xy, text, **kw):
        """xy = 左邊與「基線」位置：不同字體的字都對齊同一條基線。"""
        x, y = xy
        for c in text:
            f = self.font_for(c)
            d.text((x, y), c, font=f, anchor="ls", **kw)
            x += f.getlength(c)


# ---------- 首圖合成 ----------

def _wrap(text, n_lines):
    """斷成兩行時，只在「詞與詞之間」斷，選最接近中間的位置（不會把「外星人」切開）。"""
    text = text.strip()
    if n_lines <= 1 or len(text) <= 5:
        return [text]
    punct = "，、！？。 ,!?"
    cuts = set()
    try:
        import logging
        import jieba
        jieba.setLogLevel(logging.WARNING)
        pos = 0
        for w in jieba.cut(text, HMM=True):
            pos += len(w)
            cuts.add(pos)
    except ImportError:
        cuts = set(range(1, len(text)))
    cuts |= {i + 1 for i, c in enumerate(text) if c in punct}
    no_start = set("的了著過嗎呢吧啊們地得之")       # 這些字不放在第二行開頭
    cuts = [c for c in cuts if 2 <= c <= len(text) - 2 and text[c] not in no_start]
    if not cuts:
        return [text]
    mid = len(text) / 2
    # 標點後面優先；其次最接近中間；同樣接近時讓第一行短一點（上短下長比較好看）
    cut = min(cuts, key=lambda c: (abs(c - mid) - (1.5 if text[c - 1] in punct else 0), c > mid))
    a, b = text[:cut].strip(punct), text[cut:].strip(punct)
    return [a, b] if a and b else [text]


def compose_thumbnail(art_path, hook, label, fonts, tcfg, dst):
    from PIL import Image, ImageDraw, ImageFilter
    main, fb = fonts
    img = Image.open(art_path).convert("RGB")
    s = max(W / img.width, H / img.height)
    img = img.resize((round(img.width * s), round(img.height * s)), Image.LANCZOS)
    l, t = (img.width - W) // 2, (img.height - H) // 2
    img = img.crop((l, t, l + W, t + H))

    align = tcfg.get("align") if tcfg.get("align") in ("left", "center", "right") else "left"
    # 文字那一側柔和變暗，讓字更清楚
    shade = Image.new("L", (W, H), 0)
    sd = ImageDraw.Draw(shade)
    if align == "center":
        shade = Image.new("L", (W, H), 55)
    else:
        for x in range(int(W * 0.62)):
            a = int(110 * (1 - x / (W * 0.62)) ** 1.6)
            xx = x if align == "left" else W - 1 - x
            sd.line([(xx, 0), (xx, H)], fill=a)
    img = Image.composite(Image.new("RGB", (W, H), (20, 14, 40)), img, shade)

    box_w = int(W * 0.52)
    if "/" in hook or "／" in hook:                    # 自己指定斷行：深夜被/外星人帶走
        lines = [x.strip() for x in re.split(r"[/／]", hook) if x.strip()][:3] or [""]
    else:
        lines = _wrap(hook, 2 if len(hook) > 6 else 1)
    gap = float(tcfg.get("line_gap") or 1.15)
    x0 = int(tcfg.get("margin", 64))
    box_w = max(200, W - x0 - 40) if tcfg.get("text_size") else box_w
    lfont = Path(tcfg["label_font_path"]) if tcfg.get("label_font_path") and Path(tcfg["label_font_path"]).exists() else main
    lsz = lambda size: int(tcfg["label_size"]) if tcfg.get("label_size") else max(50, int(size * 0.42))
    if tcfg.get("text_size"):                          # 自己指定大小
        size = max(30, int(tcfg["text_size"]))
    else:                                              # 自動：放得下的最大字
        size = 170
        while size > 50:
            mf = MixedFont(main, fb, size)
            tall = size + int(size * gap) * (len(lines) - 1) + (int(lsz(size) * 1.9) if label else 0)
            if max(mf.width(ln) for ln in lines) <= box_w and tall <= H - 90:
                break
            size -= 6
    mf = MixedFont(main, fb, size)
    lsize = lsz(size)
    lf = MixedFont(lfont, fb, lsize)
    line_h = int(size * gap)
    block_h = size + line_h * (len(lines) - 1) + (int(lsize * 1.9) if label else 0)
    pos_y = float(tcfg.get("pos_y", 50) or 50)
    y0 = int(H * pos_y / 100 - block_h / 2)
    y0 = max(16, min(H - block_h - 16, y0))

    def xat(width, extra=0):          # 這一行文字的左邊 x
        if align == "center":
            return int((W - width) / 2)
        if align == "right":
            return int(W - x0 - width - extra)
        return x0 + extra
    stroke = int(tcfg["stroke_width"]) if tcfg.get("stroke_width") is not None else max(4, size // 18)
    bases = [y0 + int(size * 0.9) + k * line_h for k in range(len(lines))]   # 每行的基線
    lbase = bases[-1] + int(lsize * 1.9)
    if label and tcfg.get("label_box", True):   # 小字後面的半透明底，手機小縮圖也看得清楚
        from PIL import Image as _I
        pad_x, pad_y = int(lsize * 0.45), int(lsize * 0.28)
        lw = lf.width(label)
        lx = xat(lw, 4)
        pill = _I.new("L", (W, H), 0)
        ImageDraw.Draw(pill).rounded_rectangle(
            [lx - pad_x, lbase - int(lsize * 0.95) - pad_y, lx + lw + pad_x, lbase + int(lsize * 0.22) + pad_y],
            radius=int(lsize * 0.4), fill=int(255 * float(tcfg.get("label_box_opacity", 59)) / 100))
        img = _I.composite(_I.new("RGB", (W, H), tuple(tcfg.get("label_box_color", [20, 14, 40]))), img, pill)

    # 陰影
    sh = Image.new("L", (W, H), 0)
    shd = ImageDraw.Draw(sh)
    for ln, b in zip(lines, bases):
        mf.draw(shd, (xat(mf.width(ln)) + 6, b + 8), ln, fill=200, stroke_width=stroke, stroke_fill=200)
    sh = sh.filter(ImageFilter.GaussianBlur(10))
    img = Image.composite(Image.new("RGB", (W, H), (0, 0, 0)), img, sh.point(lambda v: int(v * 0.55)))

    d = ImageDraw.Draw(img)
    for ln, b in zip(lines, bases):
        mf.draw(d, (xat(mf.width(ln)), b), ln, fill=tuple(tcfg["text_color"]), stroke_width=stroke,
                stroke_fill=tuple(tcfg["stroke_color"]))
    if label:
        lf.draw(d, (xat(lf.width(label), 4), lbase), label, fill=tuple(tcfg["label_color"]),
                stroke_width=max(2, stroke // 3), stroke_fill=tuple(tcfg["stroke_color"]))
    q = 92
    while True:
        img.save(dst, "JPEG", quality=q, optimize=True)
        if os.path.getsize(dst) < 1_900_000 or q <= 60:
            break
        q -= 8
    return mf.missing("".join(lines)) + lf.missing(label or "")


# ---------- 主流程 ----------

def _gather(project):
    import story as story_mod
    data = load_scenes(project)
    scenes = data["scenes"]
    st, acts = story_mod.load_story(project, scenes, quiet=True)
    act_list = (st or {}).get("acts", [])
    acts_txt = "\n".join(f"段{a['no']}「{a['title']}」{a.get('range', '')}：{a.get('setting', '')}" for a in act_list) or "（沒有分段）"
    sc_txt = "\n".join(f"{s['scene_id']}｜{s.get('narration', '')[:40]}" for s in scenes)
    return data, scenes, st or {}, act_list, acts_txt, sc_txt


def _thumb_list(res):
    """AI 可能回 {"thumbnails": [...]}、[{"thumbnails": [...]}] 或直接 [{hook, art}, ...]。"""
    items = res if isinstance(res, list) else [res]
    for it in items:
        if isinstance(it, dict) and isinstance(it.get("thumbnails"), list):
            items = it["thumbnails"]
            break
    out = [t for t in items if isinstance(t, dict) and str(t.get("art", "")).strip()]
    for t in out:
        t["hook"] = str(t.get("hook", "")).strip()
        try:
            t["act_no"] = int(t.get("act_no") or 0)
        except (TypeError, ValueError):
            t["act_no"] = 0
    return out


def _use_publish_hooks(project, meta):
    """上架資料已經有「圖上的字」：選過的那個用在每張；沒選就依序用前幾個。"""
    try:
        import publish
        d = publish.load(project)
    except Exception:
        return
    hooks = d.get("hooks") or []
    if not hooks:
        return
    pick = d.get("hook_pick")
    for i, th in enumerate(meta["thumbnails"]):
        if isinstance(pick, int) and 0 <= pick < len(hooks):
            th["hook"] = hooks[pick]
        elif i < len(hooks):
            th["hook"] = hooks[i]


def generate_ideas(project, ycfg):
    """請 AI 想 3 張首圖的畫面與標語。"""
    import content_types
    from describe import _call, _client
    data, scenes, st, act_list, acts_txt, sc_txt = _gather(project)
    _tid, ct, people = content_types.current()
    v = int(ycfg["thumbnail"].get("variants", 3))
    prompt = PROMPT.format(kind=ct["kind"], thumb=ct["thumb"], project=project.name,
                           summary=st.get("summary", "（沒有內容設定）"), acts=acts_txt, scenes=sc_txt, v=v,
                           people=content_types.people_rule(people).replace("絕對不要描寫臉部。", "不描寫臉部。"))
    cfg = app_settings()["llm"]
    print(f"  請 AI 構思首圖畫面與標語（{cfg['model']}）……")
    thumbs, usage = [], {}
    for attempt in range(2):
        res, usage = _call(_client(), cfg["model"], prompt, int(cfg.get("max_retries", 3)))
        thumbs = _thumb_list(res)
        if thumbs:
            break
        print("  ⚠ AI 回傳的格式不完整，再問一次……")
    if not thumbs:
        raise UserError("AI 回傳的內容不完整，請再執行一次。")
    meta = {"thumbnails": thumbs[:v], "series_label": ""}
    _use_publish_hooks(project, meta)
    man = load_json(project.manifest, default={})
    man.setdefault("llm_usage", []).append({"time": time.strftime("%Y-%m-%d %H:%M:%S"), "model": cfg["model"],
                                            "kind": "首圖構想", **usage})
    save_json(project.manifest, man)
    return meta, act_list


def generate_art(project, meta, act_list, log):
    import imagegen
    from image_providers import get_provider
    data = load_scenes(project)
    channel = channel_settings()
    cfg = imagegen.img_cfg(channel)
    ctx = imagegen.Ctx(project, channel, data, quiet=True)
    by_no = {a["no"]: a for a in act_list}
    each = imagegen.price_usd(cfg["model"], "standard", cfg["resolution"])
    n = len(meta["thumbnails"])
    imagegen.budget_check(project, None if each is None else each * n, cfg, f"生成 {n} 張首圖畫面")
    provider = get_provider(imagegen.model_entry(cfg["model"]).get("provider", cfg["provider"]))
    from common import resolve_style
    import content_types
    _tid, _ct, people = content_types.current(channel)
    st = resolve_style(channel)
    od = out_dir(project)
    ok = 0
    for i, th in enumerate(meta["thumbnails"], 1):
        act = by_no.get(int(th.get("act_no") or 0))
        refs = (ctx.act_refs(act) if act else [])[:2] + ctx.channel_refs[:1]
        lines = ["YouTube thumbnail background art (no text). Art style:", st.get("style_prompt", ""), ""]
        if act:
            lines += [f"Setting: {act.get('setting', '')}", f"Colors and lighting: {act.get('palette', '')}", ""]
        lines += ["Thumbnail requirements: ONE continuous, seamless scene filling the whole frame — no panels, "
                  "no borders, no split screen, no dark box or vertical dividing line. One clear focal subject in "
                  "the right half, closer framing, stronger contrast and more saturated than the video "
                  "illustrations, eye-catching at small size. The left part of the SAME scene should naturally be "
                  "calmer and simpler (open sky, soft mist, distant landscape or gentle light) so large title text "
                  "can sit there, blending smoothly into the subject on the right.",
                  "", "Scene (Traditional Chinese):", th.get("art", "")]
        if refs:
            lines += ["", "The reference images show this video's illustrations; keep the same rendering style "
                          "and character appearance, but make a new, bolder composition."]
        avoid = "text, letters, watermark, logo" + (", visible faces" if people == "back" else "") + (
            ", people" if people == "none" else "")
        lines += ["", f"Avoid: {avoid}. Widescreen 16:9."]
        req = {"key": f"thumb{i}", "prompt": "\n".join(lines), "references": refs, "aspect_ratio": "16:9",
               "resolution": cfg["resolution"], "model": cfg["model"]}
        res = provider.generate(req, int(cfg.get("max_retries", 3)))
        if res.ok:
            p = od / f"首圖畫面_{i}{res.ext}"
            p.write_bytes(res.data)
            th["art_path"] = p.name
            ok += 1
            print(f"  ✔ 首圖畫面 {i}")
        else:
            th["art_error"] = res.error
            print(f"  ✘ 首圖畫面 {i}：{res.error}")
    imagegen.record_job(project, {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "kind": "首圖", "mode": "standard",
                                  "model": cfg["model"], "resolution": cfg["resolution"], "requested": n,
                                  "succeeded": ok, "failed": n - ok, "price_each_usd": each,
                                  "cost_usd_est": (each or 0) * ok, "cost_status": "估算（依官方參考價）"})


def make_thumbnails(project, meta, ycfg, quiet=False):
    tcfg = ycfg["thumbnail"]
    main, fb, msg = load_fonts(tcfg)
    if not quiet:
        print("  " + msg if msg else f"  字體：{main.name}")
    missing_all = set()
    for i, th in enumerate(meta["thumbnails"], 1):
        if th.get("art_path"):
            missing_all.update(compose_one(project, meta, i, tcfg))
    meta.pop("confirmed", None)
    if missing_all and fb and not quiet:
        print(f"  ・字型沒有這些字，已改用系統中文字型：{''.join(sorted(missing_all))}")
    return missing_all


def thumb_style(base, th):
    """這張首圖的文字樣式：影片設定，再蓋上這張自己存的樣式。"""
    t = dict(base)
    t.update({k: v for k, v in (th.get("style") or {}).items() if k in base or k == "stroke_width"})
    return t


def compose_one(project, meta, i, base_tcfg):
    """重新排版第 i 張（1 起算）首圖，用它自己的樣式。"""
    od = out_dir(project)
    th = meta["thumbnails"][i - 1]
    tcfg = thumb_style(base_tcfg, th)
    main, fb, _msg = load_fonts(tcfg)
    dst = od / f"首圖_{i}.jpg"
    miss = compose_thumbnail(od / th["art_path"], th.get("hook", ""), meta.get("series_label", ""),
                             (main, fb), tcfg, dst)
    th["thumb_path"] = dst.name
    return miss


def run(project, open_path=None, mode=None, pick=False, variants=None):
    """產生首圖。mode="all"：重新構思並生成畫面（花生圖費用）；"relayout"：只重新排版文字（不花錢）。"""
    log = project.logger()
    if not project.scenes_json.exists():
        raise UserError("還沒有場景清單，請先完成前面的步驟。")
    ycfg = yt_cfg()
    if variants:
        ycfg["thumbnail"]["variants"] = max(1, min(6, int(variants)))
    od = out_dir(project)
    meta_path = od / "meta.json"
    meta = load_json(meta_path, default={}) if meta_path.exists() else {}
    if meta.get("thumbnails") and mode == "relayout":
        make_thumbnails(project, meta, ycfg)
        save_json(meta_path, meta)
    else:
        label = meta.get("series_label", "")
        meta, act_list = generate_ideas(project, ycfg)
        meta["series_label"] = label
        save_json(meta_path, meta)
        generate_art(project, meta, act_list, log)
        save_json(meta_path, meta)
        make_thumbnails(project, meta, ycfg)
        save_json(meta_path, meta)
    if not any(th.get("thumb_path") for th in meta.get("thumbnails", [])):
        raise UserError("首圖都沒有生成成功，請再執行一次。")
    if not meta.get("chosen"):
        choose(project, meta, 1)
    print("\n✔ 首圖已產生，請在畫面上挑一張，標語和小字可以直接改。")


def choose(project, meta, thumb_no, open_path=None):
    """選定首圖：複製成 首圖.jpg。"""
    import shutil
    od = out_dir(project)
    i = max(1, min(len(meta["thumbnails"]), int(thumb_no)))
    th = meta["thumbnails"][i - 1]
    if not th.get("thumb_path"):
        th = next(t for t in meta["thumbnails"] if t.get("thumb_path"))
    shutil.copy2(od / th["thumb_path"], od / "首圖.jpg")
    if (meta.get("confirmed") or {}).get("thumb") != th["thumb_path"]:
        meta.pop("confirmed", None)
    meta["chosen"] = {"thumb": th["thumb_path"]}
    save_json(od / "meta.json", meta)
    project.logger().info("首圖：%s", th["thumb_path"])
    if open_path:
        open_path(od)
