"""階段 C：關卡三（合成前檢查）與 FFmpeg 影片合成。

做法：每個場景先各自輸出一小段影片（含緩慢推拉，以及淡入下一張的轉場），
再把所有片段無損接起來並加上原始旁白。片段會快取，
只改某個場景的動態、時間或圖片時，只重做受影響的片段。
保持原始亮度，不加任何濾鏡或微動畫；只有結尾漸暗。
"""
import math
import os
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from common import (STATUS_DONE, UserError, channel_settings, confirm, file_hash, fmt_time,
                    load_json, own_images, scene_image, text_hash, video_size)
from scenes import load_scenes, sync_from_txt, validate_times

DEFAULT_VIDEO = {"width": 1920, "height": 1080, "fps": 30, "max_zoom": 1.12, "pan_zoom": 1.10,
                 "crossfade_sec": 1.0, "fade_out_enabled": True, "fade_out_duration_sec": 8,
                 "crf": 20, "preset": "veryfast", "audio_bitrate": "192k",
                 "parallel_jobs": "auto"}


def vcfg():
    c = dict(DEFAULT_VIDEO)
    user = channel_settings().get("video", {})
    c.update(user)
    if "aspect" in user:                    # 新格式：由畫面比例＋解析度決定尺寸
        c["width"], c["height"] = video_size(user)
    m, t = fx_cfg(user)
    c["motion_speed"] = float(m.get("speed", 1.0))
    if t.get("sec") is not None:
        c["crossfade_sec"] = float(t["sec"])
    return c


# ---------- 運鏡與轉場 ----------
# 運鏡：z0→z1 是縮放倍率（1 = 剛好填滿；Z 會依「推拉幅度」與「移動速度」換算），
# f0→f1 是畫面中心的位置（-1～1，相對於可移動的空間；x 往右、y 往下為正）。
MOTIONS = {
    "zoom_in":    ("推近（中心）",     1, "Z", (0, 0), (0, 0)),
    "zoom_out":   ("拉遠（中心）",     "Z", 1, (0, 0), (0, 0)),
    "zoom_in_tl": ("推近到左上",       1, "Z", (0, 0), (-1, -1)),
    "zoom_in_tr": ("推近到右上",       1, "Z", (0, 0), (1, -1)),
    "zoom_in_bl": ("推近到左下",       1, "Z", (0, 0), (-1, 1)),
    "zoom_in_br": ("推近到右下",       1, "Z", (0, 0), (1, 1)),
    "pan_left":   ("往左平移",         "P", "P", (1, 0), (-1, 0)),
    "pan_right":  ("往右平移",         "P", "P", (-1, 0), (1, 0)),
    "pan_up":     ("往上平移",         "P", "P", (0, 1), (0, -1)),
    "pan_down":   ("往下平移",         "P", "P", (0, -1), (0, 1)),
    "diag_up":    ("斜向：左下往右上", "P", "P", (-1, 1), (1, -1)),
    "diag_down":  ("斜向：左上往右下", "P", "P", (-1, -1), (1, 1)),
    "static":     ("靜止",             1, 1, (0, 0), (0, 0)),
}
AUTO_CYCLE = ["zoom_in", "pan_right", "zoom_out", "zoom_in_tr", "pan_up", "zoom_in_bl",
              "pan_left", "zoom_out", "diag_up", "zoom_in_br", "pan_down", "zoom_in_tl"]
LEGACY = {"緩慢推近": "zoom_in", "緩慢拉遠": "zoom_out", "靜止": "static"}
TRANSITIONS = {"crossfade": "交叉淡化", "black": "黑場過渡", "pageturn": "翻頁", "blur": "模糊溶接", "cut": "直接切換"}


def fx_cfg(video=None):
    v = video if video is not None else channel_settings().get("video", {})
    m = dict({"mode": "legacy", "pick": list(AUTO_CYCLE), "speed": 1.0}, **(v.get("motion") or {}))
    t = dict({"type": "crossfade", "mix": ["crossfade", "black", "pageturn", "blur"]}, **(v.get("transition") or {}))
    return m, t


def effective_fx(scenes, video=None):
    """每個場景實際的運鏡與「轉到下一張」的轉場。合成與即時預覽都用這個，結果一致。"""
    import random
    m, t = fx_cfg(video)
    pick = [x for x in m.get("pick", []) if x in MOTIONS] or list(AUTO_CYCLE)
    rnd = random.Random(20261119)            # 固定亂數種子：每次合成結果一樣
    out, prev = [], None
    mix = [x for x in t.get("mix", []) if x in TRANSITIONS] or ["crossfade"]
    for i, s in enumerate(scenes):
        mo = s.get("fx_motion") or ""
        if mo not in MOTIONS:
            if m["mode"] == "legacy":
                mm = s.get("motion_mode", "緩慢推近")
                mo = LEGACY.get(mm) or ("pan_right" if i % 2 == 0 else "pan_left")
            elif m["mode"] == "random":
                choices = [x for x in pick if x != prev] or pick
                mo = rnd.choice(choices)
            else:
                mo = pick[i % len(pick)]
                if mo == prev and len(pick) > 1:
                    mo = pick[(i + 1) % len(pick)]
        tr = s.get("fx_transition") or ""
        if tr not in TRANSITIONS:
            tr = mix[i % len(mix)] if t["type"] == "mix" else (t["type"] if t["type"] in TRANSITIONS else "crossfade")
        out.append((mo, tr))
        prev = mo
    return out


def ffmpeg_exe():
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        raise UserError("找不到 FFmpeg。請重新執行安裝指令（imageio-ffmpeg）。")


def run_ff(args, log=None):
    cmd = [ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y"] + args
    flags = 0x08000000 if os.name == "nt" else 0   # Windows：不跳出額外視窗
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", creationflags=flags)
    if r.returncode != 0:
        if log:
            log.error("FFmpeg 失敗：%s\n%s", " ".join(cmd), r.stderr)
        raise UserError("FFmpeg 處理失敗：" + (r.stderr.strip().splitlines() or ["未知錯誤"])[-1][:300])


# ---------- 關卡三：合成前檢查 ----------

def precheck(project, allow_missing=False, quiet=False, result=None):
    data, warnings = sync_from_txt(project, quiet=True)
    scenes = data["scenes"]
    cfg = vcfg()
    problems, notes = [], []

    try:
        audio = project.find_audio()
    except UserError as e:
        problems.append(str(e))
        audio = None
    man = load_json(project.manifest, default={})
    duration = data.get("duration") or 0
    if audio is not None and man.get("audio"):
        if man["audio"].get("file") != audio.name or man["audio"].get("hash") != file_hash(audio):
            problems.append("旁白音檔和辨識時的不一樣（換過音檔？）。請重新執行語音辨識與切分場景。")

    own = own_images(project)
    missing = [s["scene_id"] for s in scenes if scene_image(project, s, own) is None]
    n_own = sum(1 for s in scenes if s["scene_id"].upper() in own)
    if n_own:
        notes.append(f"{n_own} 個場景使用你自己的圖片（my_images 資料夾）")
    unknown = sorted(set(own) - {s["scene_id"].upper() for s in scenes})
    if unknown:
        notes.append(f"my_images 裡這些檔名對不到任何場景，會被忽略：{', '.join(unknown[:10])}")
    if missing and not allow_missing:
        problems.append(f"{len(missing)} 個場景沒有圖片：{', '.join(missing[:10])}{' …' if len(missing) > 10 else ''}")
    elif missing:
        notes.append(f"{len(missing)} 個場景沒有圖片，會沿用前一張圖：{', '.join(missing[:10])}{' …' if len(missing) > 10 else ''}")
    redo = [s["scene_id"] for s in scenes if s.get("image_status") != STATUS_DONE and s["scene_id"] not in missing
            and s["scene_id"].upper() not in own]
    if redo:
        notes.append(f"{len(redo)} 個場景標記為「需重生／失敗」，但有舊圖片，會先用舊圖片合成：{', '.join(redo[:10])}")
    for w in warnings:
        problems.append(w)

    modes = {}
    for mo, _ in effective_fx(scenes):
        lab = MOTIONS[mo][0]
        modes[lab] = modes.get(lab, 0) + 1

    print("\n================ 關卡三：合成前檢查 ================")
    print(f"  場景數：{len(scenes)}　旁白長度：{fmt_time(duration)}")
    print(f"  音檔：{audio.name if audio else '（無）'}")
    print(f"  動態模式：" + "、".join(f"{k} {v} 個" for k, v in modes.items()))
    from music import music_cfg, music_files
    from subburn import sub_cfg
    sc = sub_cfg()
    print(f"  輸出：{cfg['width']}×{cfg['height']}，{cfg['fps']} fps，H.264 + AAC")
    if sc.get("enabled"):
        if not project.srt.exists():
            problems.append("字幕燒錄已開啟，但還沒有字幕檔。請先執行「產生字幕」，或到右側「字幕」分頁關閉燒錄。")
        print(f"  字幕：燒進影片（{sc.get('font_name') or '預設字型'}，位置 {sc.get('position')}）")
    else:
        print("  字幕：不燒進影片（另外上傳 .srt）")
    mc = music_cfg()
    if mc.get("enabled"):
        files, folder = music_files(project)
        if files:
            print(f"  配樂：{len(files)} 首（{folder}），音量 {mc['volume_db']} dB，"
                  f"{'旁白時自動壓低' if mc.get('duck', True) else '不壓低'}")
        else:
            notes.append("配樂已開啟，但 music 資料夾裡沒有音樂檔，這次不加配樂。")
    else:
        print("  配樂：無")
    mfx, tfx = fx_cfg()
    tname = "混合（" + "、".join(TRANSITIONS[x] for x in tfx.get("mix", []) if x in TRANSITIONS) + "）" if tfx["type"] == "mix" else TRANSITIONS.get(tfx["type"], "交叉淡化")
    mname = {"legacy": "依場景清單（推近、拉遠、平移）", "cycle": "自動輪流", "random": "隨機"}.get(mfx["mode"], "自動輪流")
    print(f"  運鏡：{mname}，速度 {cfg['motion_speed']:g} 倍　推拉幅度：{cfg['max_zoom']} 倍　平移：{cfg['pan_zoom']} 倍")
    print(f"  轉場：{tname}，{cfg['crossfade_sec']} 秒")
    print(f"  結尾漸暗：{'開啟，最後 ' + str(cfg['fade_out_duration_sec']) + ' 秒' if cfg['fade_out_enabled'] else '關閉'}")
    print("  亮度：維持原圖，不加濾鏡")
    for n in notes:
        print(f"  ・{n}")
    for p in problems:
        print(f"  ✘ {p}")
    print("====================================================")
    if result is not None:
        result.update({"missing": missing, "notes": notes, "problems": problems,
                       "srt_missing": bool(sc.get("enabled") and not project.srt.exists()),
                       "audio_changed": any("換過音檔" in p for p in problems)})
    return data, problems


# ---------- 推拉（OpenCV 逐格精確計算，不會因四捨五入而震動） ----------

def load_image(path):
    """讀圖（支援中文路徑）。"""
    import cv2
    import numpy as np
    data = np.fromfile(str(path), dtype=np.uint8)
    img = cv2.imdecode(data, cv2.IMREAD_COLOR)
    if img is None:
        raise UserError(f"圖片無法讀取：{path}")
    return img


class Motion:
    """一個場景的運鏡：給第幾格，回傳設定尺寸（例如 1920×1080）的畫面。"""

    def __init__(self, img, mode, total, cfg, pan_dir=1):
        import cv2
        self.W, self.H = cfg["width"], cfg["height"]
        if mode not in MOTIONS:                       # 舊的中文名稱
            mode = LEGACY.get(mode) or ("pan_right" if pan_dir > 0 else "pan_left")
        self.mode, self.total = mode, max(total, 1)
        sp = float(cfg.get("motion_speed", 1.0))
        Z = 1 + (cfg["max_zoom"] - 1) * sp
        P = 1 + (cfg["pan_zoom"] - 1) * sp
        _, z0, z1, self.f0, self.f1 = MOTIONS[mode]
        val = lambda z: Z if z == "Z" else P if z == "P" else float(z)
        self.z0, self.z1 = val(z0), val(z1)
        h, w = img.shape[:2]
        base = max(self.W / w, self.H / h)          # 剛好填滿畫面的倍率
        need = base * max(self.z0, self.z1)
        if need < 1:                                 # 原圖比需要的大很多 → 先高品質縮小，避免鋸齒
            img = cv2.resize(img, (round(w * need), round(h * need)), interpolation=cv2.INTER_AREA)
            h, w = img.shape[:2]
            base = max(self.W / w, self.H / h)
        self.img, self.w, self.h, self.base = img, w, h, base

    def ease(self, k):
        p = min(1.0, max(0.0, k / max(self.total - 1, 1)))
        return 0.5 - 0.5 * math.cos(math.pi * p)    # 緩起緩停

    def frame(self, k):
        import cv2
        import numpy as np
        e = self.ease(k)
        z = self.z0 + (self.z1 - self.z0) * e
        s = self.base * z
        fx = self.f0[0] + (self.f1[0] - self.f0[0]) * e
        fy = self.f0[1] + (self.f1[1] - self.f0[1]) * e
        dx = -fx * (self.w * s - self.W) / 2         # 畫面中心往右 → 圖片往左移
        dy = -fy * (self.h * s - self.H) / 2
        M = np.float32([[s, 0, self.W / 2 - self.w / 2 * s + dx],
                        [0, s, self.H / 2 - self.h / 2 * s + dy]])
        return cv2.warpAffine(self.img, M, (self.W, self.H), flags=cv2.INTER_CUBIC,
                              borderMode=cv2.BORDER_REFLECT)


def _blur(img, amount):
    """快速模糊：縮小後模糊再放大。amount 0～1。"""
    import cv2
    if amount <= 0.01:
        return img
    h, w = img.shape[:2]
    small = cv2.resize(img, (max(1, w // 4), max(1, h // 4)), interpolation=cv2.INTER_AREA)
    k = 1 + 2 * round(amount * 12)
    small = cv2.GaussianBlur(small, (k, k), 0)
    return cv2.resize(small, (w, h), interpolation=cv2.INTER_LINEAR)


def transition_frame(kind, cur, nxt, a):
    """轉場畫面：a 從 0（全是目前這張）到 1（全是下一張）。"""
    import cv2
    import numpy as np
    if kind == "cut":
        return cur if a < 0.5 else nxt
    if kind == "black":
        return cv2.convertScaleAbs(cur, alpha=1 - 2 * a) if a < 0.5 else cv2.convertScaleAbs(nxt, alpha=2 * a - 1)
    if kind == "blur":
        b = math.sin(math.pi * a)                    # 中間最模糊
        return cv2.addWeighted(_blur(cur, b), 1 - a, _blur(nxt, b), a, 0)
    if kind == "pageturn":
        # 翻頁：目前這張像書頁一樣，以左邊為書背往左翻過去，露出下面的下一張
        H, W = cur.shape[:2]
        e = 0.5 - 0.5 * math.cos(math.pi * a)
        th = e * math.pi / 2
        xr = W * math.cos(th)
        lift = H * 0.06 * math.sin(th)               # 翻起來的那一邊靠近鏡頭，看起來比較高
        out = nxt.copy()
        if xr > 2:
            src = np.float32([[0, 0], [W, 0], [W, H], [0, H]])
            dst = np.float32([[0, 0], [xr, -lift], [xr, H + lift], [0, H]])
            M = cv2.getPerspectiveTransform(src, dst)
            page = cv2.warpPerspective(cur, M, (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)
            mask = cv2.warpPerspective(np.full((H, W), 255, np.uint8), M, (W, H), flags=cv2.INTER_LINEAR)
            shade = 1 - 0.45 * math.sin(th)          # 越翻越暗
            page = cv2.convertScaleAbs(page, alpha=shade)
            # 書頁邊緣在下一張上的陰影
            sw = int(W * 0.08)
            x0 = int(xr)
            if x0 < W:
                grad = np.linspace(0.55 * math.sin(th) + 0.1, 0, min(sw, W - x0), dtype=np.float32)
                region = out[:, x0:x0 + len(grad)].astype(np.float32)
                region *= (1 - grad)[None, :, None]
                out[:, x0:x0 + len(grad)] = region.astype(np.uint8)
            m3 = (mask.astype(np.float32) / 255)[:, :, None]
            out = (page * m3 + out * (1 - m3)).astype(np.uint8)
        return out
    return cv2.addWeighted(cur, 1 - a, nxt, a, 0)


# ---------- 合成 ----------

def plan_clips(project, data, cfg, burner=None):
    scenes = data["scenes"]
    own = own_images(project)
    F = cfg["fps"]
    duration = data["duration"]
    bounds = [round(s["start_time"] * F) for s in scenes] + [round(duration * F)]
    bounds[0] = 0
    n = [max(1, bounds[i + 1] - bounds[i]) for i in range(len(scenes))]
    C = round(cfg["crossfade_sec"] * F)
    cf = [min(C, n[i] // 2, n[i + 1] // 2) if i + 1 < len(scenes) else 0 for i in range(len(scenes))]
    total = [n[i] + (cf[i - 1] if i > 0 else 0) for i in range(len(scenes))]
    off = [cf[i - 1] if i > 0 else 0 for i in range(len(scenes))]

    T = bounds[-1] / F
    fade = cfg["fade_out_duration_sec"] if cfg["fade_out_enabled"] else 0
    settings_key = text_hash("opencv-v1", *(str(cfg[k]) for k in ("width", "height", "fps", "max_zoom",
                                                                  "pan_zoom", "crf", "preset")))
    fx = effective_fx(scenes, channel_settings().get("video", {}))
    legacy = fx_cfg()[0]["mode"] == "legacy"
    imgs, last = [], None                      # 沒有圖片的場景沿用前一張（第一張沒圖就用後面第一張有圖的）
    for s in scenes:
        im = scene_image(project, s, own)
        imgs.append(im or last)
        last = im or last
    first = next((x for x in imgs if x is not None), None)
    imgs = [x or first for x in imgs]
    clips = []
    for i, s in enumerate(scenes):
        img = imgs[i]
        if img is None:
            raise UserError("所有場景都沒有圖片，無法合成。")
        nxt = scenes[i + 1] if i + 1 < len(scenes) else None
        nxt_img = imgs[i + 1] if nxt else None
        start_sec = bounds[i] / F
        end_sec = bounds[i + 1] / F
        fade_here = fade > 0 and end_sec > T - fade
        nxt_id = ""
        if nxt_img is not None:                        # AI 圖片沿用舊的快取鍵；自己的圖片加上檔案大小
            nxt_id = (f"my:{nxt_img.name}:{nxt_img.stat().st_size}" if nxt_img.parent.name == "my_images"
                      else nxt["image_path"])
        parts = [settings_key, str(img.stat().st_size), img.name, s["motion_mode"], str(n[i]),
                 str(total[i]), str(off[i]), str(i % 2),
                 nxt_id, nxt["motion_mode"] if nxt else "",
                 str(cf[i]), str(total[i + 1]) if nxt else "",
                 f"{start_sec:.3f}|{T:.3f}|{fade}" if fade_here else ""]
        if not legacy or fx[i][1] != "crossfade" or (nxt and fx[i + 1][1] != "crossfade") or cfg["motion_speed"] != 1.0:
            parts.append(f"fx2|{fx[i][0]}|{fx[i][1]}|{fx[i + 1][0] if nxt else ''}|{cfg['motion_speed']}")
        if burner:
            parts.append(burner.range_key(start_sec, end_sec))
        key = text_hash(*parts)
        clips.append({"i": i, "scene": s, "next": nxt, "img": img, "next_img": nxt_img,
                      "motion": fx[i][0], "next_motion": fx[i + 1][0] if nxt else "", "trans": fx[i][1],
                      "frames": n[i], "total": total[i], "off": off[i],
                      "cf": cf[i], "next_total": total[i + 1] if nxt else 0, "start": start_sec,
                      "fade_here": fade_here, "T": T, "fade": fade,
                      "path": project.clips_dir / f"clip_{i:04d}_{key[:10]}.mp4"})
    return clips


def render_clip(project, c, cfg, log, burner=None):
    import cv2
    W, H, F = cfg["width"], cfg["height"], cfg["fps"]
    s, nxt = c["scene"], c["next"]
    pan_dir = 1 if c["i"] % 2 == 0 else -1
    cur = Motion(load_image(c["img"]), c["motion"], c["total"], cfg, pan_dir)
    nm = None
    if nxt and c["cf"] > 0 and c["next_img"] is not None:
        nm = Motion(load_image(c["next_img"]), c["next_motion"], c["next_total"], cfg, -pan_dir)

    tmp = c["path"].with_suffix(".part.mp4")
    cmd = [ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y",
           "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}", "-r", str(F), "-i", "-",
           "-c:v", "libx264", "-preset", cfg["preset"], "-crf", str(cfg["crf"]),
           "-pix_fmt", "yuv420p", "-g", str(F * 2), "-an", str(tmp)]
    flags = 0x08000000 if os.name == "nt" else 0
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=flags)
    n, cf = c["frames"], c["cf"]
    try:
        for k in range(n):
            frame = cur.frame(k + c["off"])
            if nm is not None and k >= n - cf:
                a = (k - (n - cf) + 1) / (cf + 1)          # 轉場：逐漸換成下一張
                frame = transition_frame(c["trans"], frame, nm.frame(k - (n - cf)), a)
            if burner is not None:
                frame = burner.apply(frame, c["start"] + k / F)   # 字幕（在漸暗之前，跟著一起變暗）
            if c["fade_here"]:
                t = c["start"] + k / F                     # 結尾漸暗：只在最後幾秒
                f = min(1.0, max(0.0, (c["T"] - t) / c["fade"]))
                if f < 1:
                    frame = cv2.convertScaleAbs(frame, alpha=f)
            proc.stdin.write(frame.tobytes())
        proc.stdin.close()
    except (BrokenPipeError, OSError):
        pass
    err = proc.stderr.read().decode("utf-8", "replace")
    if proc.wait() != 0:
        log.error("FFmpeg 編碼失敗：%s", err)
        raise UserError("影片編碼失敗：" + (err.strip().splitlines() or ["未知錯誤"])[-1][:300])
    os.replace(tmp, c["path"])


def low_res_check(project, data, cfg):
    widths = []
    own = own_images(project)
    for s in data["scenes"][:5]:
        try:
            widths.append(load_image(scene_image(project, s, own)).shape[1])
        except Exception:
            pass
    if widths and min(widths) < 1000 and cfg["max_zoom"] > 1.06:
        print(f"  ・圖片寬度只有 {min(widths)} 像素，推拉幅度自動降為 1.06 倍，避免放大後太模糊。")
        cfg["max_zoom"] = 1.06
        cfg["pan_zoom"] = min(cfg["pan_zoom"], 1.06)


def compose(project, allow_missing=False):
    log = project.logger()
    data, problems = precheck(project, allow_missing)
    if problems:
        raise UserError("合成前檢查有問題：" + "；".join(problems))
    if not confirm("確認以上內容，開始合成影片？"):
        return
    cfg = vcfg()
    low_res_check(project, data, cfg)
    project.clips_dir.mkdir(exist_ok=True)
    from subburn import make_burner
    burner = make_burner(project, cfg["width"], cfg["height"])
    if burner:
        print(f"  字幕字型：{burner.font_path.name}，{burner.px} 像素")
    clips = plan_clips(project, data, cfg, burner)
    todo = [c for c in clips if not c["path"].exists()]
    print(f"\n共 {len(clips)} 個片段，需重新產生 {len(todo)} 個（其餘沿用上次的結果）")
    t0 = time.time()
    if todo:
        pj = cfg.get("parallel_jobs", "auto")
        cpu = os.cpu_count() or 4
        workers = min(6, max(2, cpu // 3)) if pj == "auto" else max(1, int(pj))
        try:
            import cv2
            cv2.setNumThreads(max(1, cpu // workers))   # 平均分配 CPU，避免互搶
        except ImportError:
            raise UserError("找不到 OpenCV。請執行安裝指令：.venv\\Scripts\\python.exe -m pip install -r engine\\requirements.txt")
        print(f"（同時處理 {workers} 個片段）")
        with ThreadPoolExecutor(max_workers=workers) as ex:
            futs = {ex.submit(render_clip, project, c, cfg, log, burner): c for c in todo}
            for k, fut in enumerate(as_completed(futs), 1):
                c = futs[fut]
                fut.result()
                el = time.time() - t0
                eta = el / k * (len(todo) - k)
                print(f"  [{k}/{len(todo)}] {c['scene']['scene_id']} 完成　已用 {el/60:.1f} 分，預計還要 {eta/60:.1f} 分")

    lst = project.clips_dir / "concat.txt"
    lst.write_text("".join(f"file '{c['path'].name}'\n" for c in clips), encoding="utf-8")
    audio = project.find_audio()
    out_tmp = project.dir / "final_video.part.mp4"
    from music import build_bed, mix_filter, music_cfg, music_files
    mc = music_cfg()
    mfiles = music_files(project)[0] if mc.get("enabled") else []
    if mfiles:
        print("\n正在接合片段，加入旁白與配樂……")
        if mc.get("fade_out_sec") is None:
            mc["fade_out_sec"] = cfg["fade_out_duration_sec"] if cfg["fade_out_enabled"] else 0
        bed = build_bed(project, mfiles, run_ff, log)
        run_ff(["-f", "concat", "-safe", "0", "-i", str(lst), "-i", str(audio),
                "-stream_loop", "-1", "-i", str(bed),
                "-filter_complex", mix_filter(mc, data["duration"]),
                "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", cfg["audio_bitrate"],
                "-t", f"{data['duration']:.3f}", "-movflags", "+faststart", str(out_tmp)], log)
    else:
        print("\n正在接合片段並加入旁白……")
        run_ff(["-f", "concat", "-safe", "0", "-i", str(lst), "-i", str(audio),
                "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", cfg["audio_bitrate"],
                "-t", f"{data['duration']:.3f}", "-movflags", "+faststart", str(out_tmp)], log)
    os.replace(out_tmp, project.final_video)

    keep = {c["path"].name for c in clips} | {"concat.txt", "music_bed.m4a"}
    for f in project.clips_dir.glob("*.mp4"):
        if f.name not in keep:
            f.unlink(missing_ok=True)

    el = time.time() - t0
    log.info("合成完成：%d 片段，重做 %d，耗時 %.0f 秒", len(clips), len(todo), el)
    print(f"\n✔ 影片完成！耗時 {el/60:.1f} 分鐘")
    print(f"  影片：{project.final_video}")
    if burner:
        print(f"  字幕：已燒進影片（{project.srt} 仍可另外上傳 YouTube）")
    else:
        print(f"  字幕：{project.srt}（上傳 YouTube 時另外上傳）")
    print("\n下一步：到「⑥ 上架」產生標題、說明與首圖。")
