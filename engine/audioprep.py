"""整理旁白音檔：降噪、自然飽滿、剪掉頭尾空白、縮短過長停頓、「重來」自動剪掉。

流程（全部在本機）：
  1. 原始錄音保存在 audio_original\\，永遠不覆蓋；之後重新整理都從原始錄音開始。
  2. FFmpeg 第一段：降噪、補低頻（預設 120 Hz +6 dB）、輕微穩定音量、減少齒音。
  3. 找出要剪的地方：「重來」（用語音辨識找關鍵字）、頭尾空白、過長停頓。
  4. 剪接（每個接點 15 毫秒淡入淡出，不會有喀聲）。
  5. FFmpeg 第二段：統一總音量（兩段式 loudnorm，聲音不會被壓扁）。
  6. 結果放回 audio\\，並寫出「剪輯紀錄.txt」讓你檢查剪了哪些地方。

FFmpeg 7 在單一長濾鏡鏈裡混用某些濾鏡會當掉，所以這裡分成兩段處理，剪接用 numpy 完成。
"""
import json
import os
import re
import shutil
import subprocess
import time

import numpy as np

from common import (AUDIO_EXTS, MODELS_DIR, UserError, app_settings, channel_settings, confirm,
                    file_hash, fmt_time, load_json, save_json)

SR = 48000
FRAME = 0.02            # 停頓偵測：每 20 毫秒算一次音量
XFADE = 0.015           # 剪接點淡入淡出 15 毫秒

DEFAULT_PREP = {
    "preset": "自然飽滿",
    "presets": {
        "自然飽滿": {"denoise_db": 6, "low_boost_hz": 120, "low_boost_db": 6, "warmth_hz": 160, "warmth_db": 1,
                   "compress_threshold": 0.125, "compress_ratio": 1.5, "deess": 0.15, "gate_range": 0.4},
        "輕度": {"denoise_db": 12, "low_boost_hz": 120, "low_boost_db": 0, "warmth_hz": 160, "warmth_db": 2,
               "compress_threshold": 0.1, "compress_ratio": 2, "deess": 0.3, "gate_range": 0.2},
    },
    "highpass_hz": 70,
    "target_lufs": -16,
    "trim_head_keep_sec": 0.5,
    "trim_tail_keep_sec": 1.0,
    "shorten_pauses": True,
    "max_pause_sec": 2.0,
    "pause_target_sec": 1.2,
    "retake_cut": True,
    "retake_words": ["重來"],
    "retake_search_sec": 45,
    "retake_max_cut_sec": 30,
    "retake_fallback_sec": 20,
    "retake_sound_match": True,
    "retake_list_short": True,
    "breath_remove": True,
    "breath_reduce_db": 60,
    "breath_min_sec": 0.12,
    "breath_max_sec": 1.5,
}


def prep_cfg():
    cfg = json.loads(json.dumps(DEFAULT_PREP))
    user = channel_settings().get("audio_prep", {})
    for k, v in user.items():
        if k == "presets" and isinstance(v, dict):
            cfg["presets"].update(v)
        elif not k.startswith("_"):
            cfg[k] = v
    if cfg["preset"] not in cfg["presets"]:
        raise UserError(f"找不到音檔整理模式「{cfg['preset']}」，請檢查 channel.json 的 audio_prep.preset。")
    return cfg


# ---------- FFmpeg ----------

def ffmpeg_exe():
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        raise UserError("找不到 FFmpeg。請重新執行安裝指令。")


def run_ff(args, log=None, capture=False):
    cmd = [ffmpeg_exe(), "-hide_banner", "-nostats", "-y"] + args
    flags = 0x08000000 if os.name == "nt" else 0
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       creationflags=flags)
    if r.returncode != 0:
        if log:
            log.error("FFmpeg 失敗：%s\n%s", " ".join(cmd), r.stderr[-3000:])
        lines = [l for l in r.stderr.strip().splitlines() if l.strip()]
        raise UserError("音檔處理失敗：" + (lines[-1][:300] if lines else "未知錯誤"))
    return r.stderr if capture else None


def decode_raw(src, dst, start=None, dur=None):
    """任何格式 → 48 kHz 單聲道 32-bit 浮點原始資料（.f32）。"""
    args = []
    if start is not None:
        args += ["-ss", f"{start:.3f}"]
    args += ["-i", str(src)]
    if dur is not None:
        args += ["-t", f"{dur:.3f}"]
    run_ff(args + ["-vn", "-ac", "1", "-ar", str(SR), "-f", "f32le", str(dst)])


def read_f32(path):
    return np.fromfile(str(path), dtype=np.float32)


# ---------- 分析 ----------

def frame_db(x, frame=FRAME):
    n = int(SR * frame)
    m = len(x) // n
    if m == 0:
        return np.array([-120.0])
    seg = x[: m * n].reshape(m, n).astype(np.float64)
    return 10 * np.log10(np.mean(seg * seg, axis=1) + 1e-12)


def analyze(x):
    db = frame_db(x, 0.1)
    speech = float(np.median(db[db > np.percentile(db, 60)]))
    noise = float(np.median(db[db < np.percentile(db, 12)]))
    hi = 0.0
    if len(x) > SR:
        seg = x[: min(len(x), SR * 60)]
        S = np.abs(np.fft.rfft(seg)) ** 2
        fr = np.fft.rfftfreq(len(seg), 1 / SR)
        tot = S.sum() + 1e-12
        hi = 10 * np.log10(S[fr > 9000].sum() / tot + 1e-15)
    return {"speech_db": speech, "noise_db": noise, "snr": speech - noise, "high_band_db": hi,
            "peak_db": float(20 * np.log10(np.abs(x).max() + 1e-12))}


def bandwidth_warning(src, info):
    try:
        out = run_ff(["-i", str(src)], capture=True)
    except UserError as e:
        out = str(e)
    m = re.search(r"(\d+) Hz", out or "")
    rate = int(m.group(1)) if m else 0
    if (rate and rate <= 16000) or info["high_band_db"] < -45:
        return ("  ⚠ 這個錄音的高頻被切掉了（取樣率 {} Hz），通常是藍牙麥克風或壓縮過的錄音，"
                "聲音會比較悶、單薄。\n    建議：手機語音備忘錄設成「無損」並關閉藍牙，或用 DJI 的接收器。"
                ).format(rate or "未知")
    return ""


# ---------- 第一段：降噪與音色 ----------

def build_filters(cfg, info):
    p = cfg["presets"][cfg["preset"]]
    pregain = min(30.0, max(-10.0, -18.0 - info["speech_db"]))   # 說話音量先拉到約 -18 dBFS
    nf = int(min(-20, max(-80, round(info["noise_db"]))))
    f = [f"highpass=f={cfg['highpass_hz']}"]
    if p.get("denoise_db", 0) > 0:
        f.append(f"afftdn=nr={p['denoise_db']}:nf={nf}:tn=1")
    f.append(f"volume={pregain:.1f}dB")
    if p.get("warmth_db"):
        f.append(f"equalizer=f={p['warmth_hz']}:t=q:w=1.0:g={p['warmth_db']}")
    if p.get("low_boost_db"):
        f.append(f"equalizer=f={p['low_boost_hz']}:t=q:w=1.2:g={p['low_boost_db']}")
    f.append(f"acompressor=threshold={p['compress_threshold']}:ratio={p['compress_ratio']}:"
             f"attack=25:release=300:makeup=1.2")
    f.append(f"agate=threshold=0.004:ratio=1.5:attack=5:release=350:range={p['gate_range']}:knee=4")
    if p.get("deess"):
        f.append(f"deesser=i={p['deess']}")
    f.append("alimiter=limit=0.95:level=0:latency=1")
    return ",".join(f)


def tone_pass(src_f32, dst_f32, filters, log):
    run_ff(["-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", str(src_f32),
            "-af", filters, "-f", "f32le", str(dst_f32)], log)


# ---------- 第二段：統一總音量 ----------

def loudnorm_pass(src_f32, dst, target, log, mp3=False):
    inp = ["-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", str(src_f32)]
    base = f"loudnorm=I={target}:TP=-1.5:LRA=11"
    out = run_ff(inp + ["-af", base + ":print_format=json", "-f", "null", "-"], log, capture=True)
    m = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", out or "", re.S)
    if m:
        d = json.loads(m.group(0))
        af = (f"{base}:measured_I={d['input_i']}:measured_TP={d['input_tp']}:measured_LRA={d['input_lra']}"
              f":measured_thresh={d['input_thresh']}:offset={d['target_offset']}:linear=true")
    else:
        af = base
    af += f",aresample={SR}"
    codec = ["-c:a", "libmp3lame", "-b:a", "192k"] if mp3 else ["-c:a", "pcm_s16le"]
    run_ff(inp + ["-af", af] + codec + [str(dst)], log)


# ---------- 「重來」偵測 ----------

PUNCT = set("，。、；：,.;:！？!?…「」『』（）()《》〈〉—-～~\"' 　")


def transcribe_chars(f32_path, log, words_hint=("重來",)):
    """用 faster-whisper 取得每個字的時間（繁體），另外回傳每一句的文字（寫成辨識全文）。"""
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        raise UserError("找不到 faster-whisper。請重新執行安裝指令。")
    import opencc
    wcfg = app_settings()["whisper"]
    conv = opencc.OpenCC(app_settings().get("chinese_convert", {}).get("mode", "s2twp"))
    wav = f32_path.with_suffix(".wav")
    run_ff(["-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", str(f32_path), "-ar", "16000",
            "-c:a", "pcm_s16le", str(wav)], log)
    import whisper_util
    model = whisper_util.load_model(wcfg)
    hint = "、".join(words_hint)
    from transcribe import _initial_prompt
    prompt = _initial_prompt(wcfg) + f"錄音中唸錯時會說「{hint}」，然後重新唸一次。"
    kw = dict(language=wcfg.get("language", "zh"), beam_size=wcfg.get("beam_size", 5), vad_filter=True,
              vad_parameters={"min_silence_duration_ms": 300}, word_timestamps=True,
              condition_on_previous_text=False, initial_prompt=prompt, hotwords=hint)
    try:
        segs, info = model.transcribe(str(wav), **kw)
    except TypeError:
        kw.pop("hotwords", None)
        segs, info = model.transcribe(str(wav), **kw)
    chars, lines, last = [], [], -1
    for seg in segs:
        lines.append((seg.start, seg.end, conv.convert(seg.text.strip())))
        for w in (seg.words or []):
            t = conv.convert(w.word)
            n = max(len(t), 1)
            d = max(w.end - w.start, 0.0) / n
            for k, c in enumerate(t):
                if c in PUNCT or c.isspace():
                    continue
                chars.append((c, w.start + k * d, w.start + (k + 1) * d))
        pct = int(min(100, seg.end / max(info.duration, 1) * 100))
        if pct >= last + 10:
            print(f"    尋找「重來」… {pct}%")
            last = pct
    wav.unlink(missing_ok=True)
    return chars, lines


# 唸起來像「重來」的拼音（辨識常寫成「從來」「中來」等）
SOUND_FIRST = {"chong", "zhong", "cong", "chou", "zhuang"}
SOUND_SECOND = {"lai"}


def _pinyin(text):
    try:
        from pypinyin import lazy_pinyin
        return lazy_pinyin(text)
    except ImportError:
        return None


def silence_runs(y, frame=FRAME):
    """錄音裡實際安靜的區段 [(起, 訖)]（秒）。"""
    db = frame_db(y, frame)
    thr = np.percentile(db, 80) - 30
    sil = db < thr
    runs, st = [], None
    for i, v in enumerate(list(sil) + [False]):
        if v and st is None:
            st = i
        elif not v and st is not None:
            runs.append((st * frame, i * frame))
            st = None
    return runs


def _pause_near(runs, t, side, tol=0.4):
    """t 前（side=-1）或後（side=1）實際安靜了多久。辨識時間可能有 ±0.3 秒誤差，所以容許 tol。"""
    best = 0.0
    for a, b in runs:
        if side < 0 and t - tol <= b <= t + 0.15:
            best = max(best, b - a)
        elif side > 0 and t - 0.15 <= a <= t + tol:
            best = max(best, b - a)
    return best


def _sentence_start(runs, t, limit):
    """t 之前最近一個 ≥0.35 秒的停頓結束點（＝唸錯那句的開頭）。"""
    for a, b in sorted(runs, key=lambda r: -r[1]):
        if b <= t - 0.3 and b - a >= 0.35:
            return b if t - b <= limit else None
    return None


def find_retakes(chars, cfg, runs):
    """回傳 (要剪的 [(起, 訖, 剪掉的文字, 說明)], 疑似但沒剪的 [(時間, 前後文, 原因)])。"""
    text = "".join(c[0] for c in chars)
    words = [w.strip() for w in cfg["retake_words"] if w.strip()]
    py = _pinyin(text) if cfg.get("retake_sound_match", True) else None
    if py is not None and len(py) != len(text):
        py = None

    # 1) 找候選位置：文字完全相同，或發音像「重來」
    cands = {}
    for w in words:
        for m in re.finditer(re.escape(w), text):
            cands[m.start()] = (len(w), True)
    if py:
        for i in range(len(text) - 1):
            if i not in cands and py[i] in SOUND_FIRST and py[i + 1] in SOUND_SECOND:
                cands[i] = (2, False)

    cuts, suspects, used_until = [], [], -1
    for i in sorted(cands):
        L, exact = cands[i]
        if i <= used_until:
            continue
        kw = text[i:i + L]
        kw_s, kw_e = chars[i][1], chars[i + L - 1][2]
        nxt = i + L
        ctx = f"…{text[max(0, i - 12):i]}【{kw}】{text[nxt:nxt + 12]}…"
        p_before = _pause_near(runs, kw_s, -1)
        p_after = _pause_near(runs, kw_e, 1)
        paused = max(p_before, p_after) >= 0.3
        both_paused = p_before >= 0.4 and p_after >= 0.4

        if nxt >= len(chars):   # 錄音最後的「重來」
            if exact or paused:
                cuts.append((kw_s - 0.08, kw_e + 0.1, kw, "結尾的重來"))
            continue

        # 2) 有沒有重唸：「重來」後面的字，在前面剛出現過
        lo = i
        while lo > 0 and chars[lo - 1][1] >= kw_s - cfg["retake_search_sec"]:
            lo -= 1
        region = text[lo:i]
        start_idx, needle = None, ""
        for n in (5, 4, 3, 2):
            nd = text[nxt:nxt + n]
            if len(nd) < n:
                continue
            j = region.rfind(nd)
            if j >= 0:
                start_idx, needle = lo + j, nd
                break
        repeat = len(needle) >= 3 or (len(needle) == 2 and paused)

        # 3) 決定剪不剪
        if exact:
            ok = repeat or paused
        else:
            ok = repeat or both_paused   # 發音像但字不同（如「從來」）→ 條件嚴格一點，避免剪到故事內容
        if not ok:
            if not exact and p_after < 0.2:
                continue   # 發音像（如故事裡的「從來沒有」）後面又沒停頓 → 是故事內容，不列出
            why = (f"前後停頓只有 {p_before:.1f}／{p_after:.1f} 秒，後面也沒有重唸"
                   + ("" if exact else f"；辨識成「{kw}」"))
            suspects.append((kw_s, ctx, why))
            continue

        re_start = chars[nxt][1]
        how = f"找到重唸的開頭「{needle}」" if repeat else ""
        if repeat:
            cut_s = chars[start_idx][1] - 0.08
        else:
            ss = _sentence_start(runs, kw_s - (p_before if p_before >= 0.3 else 0), cfg.get("retake_fallback_sec", 20))
            if ss is not None:
                cut_s, how = ss - 0.05, "依錄音裡的停頓判斷唸錯那句的開頭"
            else:
                cut_s, how = kw_s - 0.1, "找不到唸錯那句的開頭，只剪掉「重來」本身（請檢查）"
        if not exact:
            how += f"（辨識成「{kw}」）"
        cut_e = re_start - 0.08
        if cut_e - cut_s > cfg["retake_max_cut_sec"] or cut_e <= cut_s:
            cut_s, how = kw_s - 0.1, "範圍超過上限，只剪掉「重來」本身（請檢查）"
        removed = "".join(c[0] for c in chars if cut_s <= c[1] < cut_e)
        cuts.append((max(0.0, cut_s), cut_e, removed, how))
        used_until = nxt - 1

    # 4) 前後都安靜、只有 1～3 個字的短句 → 可能是沒被辨識出來的「重來」
    if cfg.get("retake_list_short", True):
        cut_iv = [(a, b) for a, b, *_ in cuts]
        for (a1, b1), (a2, b2) in zip(runs, runs[1:]):
            dur = a2 - b1
            if 0.25 <= dur <= 1.2 and b1 - a1 >= 0.5 and b2 - a2 >= 0.5:
                inside = [c for c in chars if b1 - 0.15 <= c[1] <= a2 + 0.15]
                t = "".join(c[0] for c in inside)
                if len(t) <= 3 and not any(a <= b1 + dur / 2 <= b for a, b in cut_iv) \
                        and not any(abs(s[0] - b1) < 1 for s in suspects):
                    j = next((k for k, c in enumerate(chars) if c[1] >= b1 - 0.15), len(chars))
                    ctx = f"…{text[max(0, j - 12):j]}【{t or '（沒辨識出字）'}】{text[j + len(t):j + len(t) + 12]}…"
                    suspects.append((b1, ctx, f"單獨的短句（{dur:.1f} 秒，前後都有停頓）"))
    suspects.sort()
    return cuts, suspects


# ---------- 換氣 ----------

def _frame_features(y, hop, win, chunk=8000):
    """每 10 毫秒：音量、聲帶振動規律程度（週期性）、高頻比例。分段計算，30 分鐘錄音也不會吃太多記憶體。"""
    N = max(0, (len(y) - win) // hop)
    db, per, hf = np.zeros(N), np.zeros(N), np.zeros(N)
    hw = np.hanning(win)
    fr = np.fft.rfftfreq(win, 1 / SR)
    hi_m, lo_m = fr > 2000, (fr > 100) & (fr < 1000)
    ds = 3                                   # 週期性用 16 kHz 計算就夠
    dwin = win // ds
    nfft = 1 << (2 * dwin - 1).bit_length()
    lag_lo, lag_hi = int(SR / 400) // ds, int(SR / 70) // ds
    for c0 in range(0, N, chunk):
        idx = np.arange(c0, min(N, c0 + chunk))
        frames = np.lib.stride_tricks.as_strided(
            y[idx[0] * hop:], shape=(len(idx), win), strides=(hop * y.strides[0], y.strides[0])).astype(np.float64)
        db[idx] = 10 * np.log10(np.mean(frames * frames, axis=1) + 1e-12)
        S = np.abs(np.fft.rfft(frames * hw, axis=1)) ** 2
        hf[idx] = 10 * np.log10(S[:, hi_m].sum(1) / (S[:, lo_m].sum(1) + 1e-12) + 1e-12)
        d = frames[:, ::ds][:, :dwin]
        d = d - d.mean(axis=1, keepdims=True)
        F = np.fft.rfft(d, nfft, axis=1)
        ac = np.fft.irfft(np.abs(F) ** 2, nfft, axis=1)[:, :lag_hi]
        per[idx] = ac[:, lag_lo:lag_hi].max(1) / (ac[:, 0] + 1e-12)
    return db, per, hf


def find_breaths(y, cfg):
    """找出換氣聲 [(起, 訖)]：聲帶不振動的氣聲、比說話小聲、不是緊貼在字旁的子音。"""
    hop, win = int(0.01 * SR), int(0.03 * SR)
    db, per, hf = _frame_features(y, hop, win)
    if len(db) < 20:
        return []
    speech, noise = np.percentile(db, 85), np.percentile(db, 10)
    voiced = (per > 0.5) & (db > speech - 22)
    prot = np.convolve(voiced.astype(int), np.ones(11), "same") > 0       # 說話前後 0.05 秒不動，保護子音
    cand = (~prot) & (db > max(noise + 6, speech - 55)) & (db < speech - 12) & (per < 0.5)
    cand = np.convolve(cand.astype(int), np.ones(5), "same") >= 3
    segs, st = [], None
    min_f = int(cfg.get("breath_min_sec", 0.12) / 0.01)
    for i, v in enumerate(list(cand) + [False]):
        if v and st is None:
            st = i
        elif not v and st is not None:
            if i - st >= min_f and np.mean(hf[st:i]) < 12:               # 太尖的是「ㄙ、ㄕ」子音，不是換氣
                segs.append((st, i))
            st = None
    merged = []
    for a, b in segs:
        if merged and a - merged[-1][1] < 6:
            merged[-1] = (merged[-1][0], b)
        else:
            merged.append((a, b))
    mx = cfg.get("breath_max_sec", 1.5)
    return [(a * hop / SR, (b * hop + win) / SR) for a, b in merged if (b - a) * 0.01 <= mx]


def remove_breaths(y, breaths, reduce_db):
    """把換氣聲調小（60 dB ≈ 完全去除），時間長度不變；前後 30 毫秒淡入淡出，不會有喀聲。"""
    g = np.float32(10 ** (-reduce_db / 20))
    f = int(0.03 * SR)
    for a, b in breaths:
        i, j = int(a * SR), min(len(y), int(b * SR))
        if j - i < 4:
            continue
        env = np.full(j - i, g, np.float32)
        k = min(f, (j - i) // 2)
        env[:k] = np.linspace(1, g, k, dtype=np.float32)
        env[-k:] = np.linspace(g, 1, k, dtype=np.float32)
        y[i:j] *= env
    return y


# ---------- 停頓與頭尾 ----------

def find_pause_cuts(y, cfg):
    db = frame_db(y)
    if len(db) < 5:
        return [], 0, 0
    speech = np.percentile(db, 80)
    thr = speech - 30
    silent = db < thr
    # 少於 60 毫秒的小聲音視為停頓中的雜訊
    k = 3
    pad = np.pad(silent.astype(int), k, mode="edge")
    silent = np.array([pad[i:i + 2 * k + 1].mean() > 0.5 for i in range(len(silent))])
    runs, st = [], None
    for i, s in enumerate(list(silent) + [False]):
        if s and st is None:
            st = i
        elif not s and st is not None:
            runs.append((st * FRAME, i * FRAME))
            st = None
    total = len(y) / SR
    cuts, head, tail = [], 0.0, 0.0
    for a, b in runs:
        if a <= 0.001:   # 開頭空白
            keep = cfg["trim_head_keep_sec"]
            if b - a > keep + 0.1:
                cuts.append((0.0, b - keep, "開頭空白"))
                head = b - keep
        elif b >= total - FRAME * 1.5:   # 結尾空白
            keep = cfg["trim_tail_keep_sec"]
            if b - a > keep + 0.1:
                cuts.append((a + keep, total, "結尾空白"))
                tail = total - a - keep
        elif cfg["shorten_pauses"] and b - a > cfg["max_pause_sec"]:
            half = cfg["pause_target_sec"] / 2
            cuts.append((a + half, b - half, f"停頓 {b - a:.1f} 秒 → {cfg['pause_target_sec']} 秒"))
    return cuts, head, tail


# ---------- 剪接 ----------

def merge(intervals, total):
    iv = sorted((max(0.0, a), min(total, b)) for a, b in intervals if b - a > 0.01)
    out = []
    for a, b in iv:
        if out and a <= out[-1][1] + 0.05:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def splice(y, removes):
    total = len(y) / SR
    keeps, cur = [], 0.0
    for a, b in removes:
        if a > cur:
            keeps.append((cur, a))
        cur = max(cur, b)
    if cur < total:
        keeps.append((cur, total))
    n = int(XFADE * SR)
    fade_in = np.linspace(0, 1, n, dtype=np.float32)
    parts = [y[int(a * SR):int(b * SR)] for a, b in keeps if b - a > 0.02]
    if not parts:
        raise UserError("剪接後沒有剩下任何聲音，請檢查設定。")
    out = parts[0].copy()
    for p in parts[1:]:
        if len(out) > n and len(p) > n:
            out[-n:] = out[-n:] * fade_in[::-1] + p[:n] * fade_in
            out = np.concatenate([out, p[n:]])
        else:
            out = np.concatenate([out, p])
    return out


# ---------- 原始錄音管理 ----------

def original_dir(project):
    return project.dir / "audio_original"


def resolve_source(project):
    """回傳 (原始錄音, 是否需要搬到 audio_original)。這一步不搬動任何檔案。"""
    man = load_json(project.manifest, default={})
    prep = man.get("audio_prep") or {}
    cur = project.find_audio()
    od = original_dir(project)
    origs = sorted(p for p in od.glob("*") if p.suffix.lower() in AUDIO_EXTS) if od.exists() else []
    if prep.get("output") == cur.name and prep.get("output_hash") == file_hash(cur) and origs:
        return origs[0], False    # 目前 audio\\ 是整理過的 → 從原始錄音重新整理
    return cur, True              # audio\\ 是新的原始錄音


def store_original(project, src):
    """整理完成時才把原始錄音移到 audio_original\\（舊的原始錄音移到 history）。"""
    od = original_dir(project)
    od.mkdir(exist_ok=True)
    olds = [p for p in od.glob("*") if p.suffix.lower() in AUDIO_EXTS]
    if olds:
        v = project.snapshot("更換原始錄音前")
        if v is None:
            v = project.history_dir / time.strftime("v_%Y-%m-%d_%H%M_舊原始錄音")
            v.mkdir(parents=True, exist_ok=True)
        (v / "audio_original").mkdir(exist_ok=True)
        for o in olds:
            shutil.move(str(o), v / "audio_original" / o.name)
    dst = od / src.name
    shutil.move(str(src), dst)
    return dst


# ---------- 試聽 ----------

def preview(project, src, cfg, info, log):
    dur_total = info["duration"]
    start = 0.0 if dur_total < 45 else min(dur_total * 0.1, dur_total - 30)
    d = min(30.0, dur_total)
    pv = project.dir / "preview"
    pv.mkdir(exist_ok=True)
    tmp = project.dir / "_prep_tmp" / "preview"   # 自己的暫存資料夾，不影響主流程
    tmp.mkdir(parents=True, exist_ok=True)
    raw = tmp / "pv_raw.f32"
    tone = tmp / "pv_tone.f32"
    decode_raw(src, raw, start, d)
    tone_pass(raw, tone, build_filters(cfg, info), log)
    if cfg.get("breath_remove", True):
        yy = np.array(read_f32(tone))
        remove_breaths(yy, find_breaths(yy, cfg), cfg.get("breath_reduce_db", 60)).tofile(str(tone))
    loudnorm_pass(raw, pv / "試聽_處理前.mp3", cfg["target_lufs"], log, mp3=True)
    loudnorm_pass(tone, pv / "試聽_處理後.mp3", cfg["target_lufs"], log, mp3=True)
    shutil.rmtree(tmp, ignore_errors=True)
    return pv


# ---------- 主流程 ----------

def run(project, open_path=None):
    log = project.logger()
    cfg = prep_cfg()
    sub = load_json(project.manifest, default={}).get("subtitle_source") or {}
    if sub.get("kind") == "imported_srt" and project.srt.exists():
        print("⚠ 這個專案的字幕是匯入的 SRT，時間是對應目前的音檔。")
        print("  整理音檔會剪掉停頓與空白，字幕時間就會對不上（AI 配音或已經後製好的音檔通常不需要整理）。")
        if not confirm("  仍要整理音檔嗎？（整理後需要重新匯入或重新辨識字幕）"):
            return
    src, is_new = resolve_source(project)
    if not is_new:
        print(f"  已經整理過，這次會從原始錄音重新整理：audio_original\\{src.name}")

    tmp = project.dir / "_prep_tmp"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir()
    try:
        print(f"\n原始錄音：{src.name}　模式：{cfg['preset']}")
        print("  分析錄音中……")
        raw = tmp / "raw.f32"
        decode_raw(src, raw)
        x = read_f32(raw)
        info = analyze(x)
        info["duration"] = len(x) / SR
        print(f"  長度 {fmt_time(info['duration'])}　說話音量 {info['speech_db']:.0f} dB　"
              f"背景噪音 {info['noise_db']:.0f} dB　訊噪比 {info['snr']:.0f} dB")
        w = bandwidth_warning(src, info)
        if w:
            print(w)
        del x

        print("\n  1. 先試聽 30 秒（處理前／處理後）")
        print("  2. 直接整理整段")
        from common import ask
        mode = ask("請選擇（預設 1）：") or "1"
        if mode == "1":
            pv = preview(project, src, cfg, info, log)
            print(f"\n✔ 試聽檔已產生：{pv}\\試聽_處理前.mp3、試聽_處理後.mp3（音量已調成一樣）")
            print("  ※ 試聽只包含音色處理與去除換氣，不含剪輯（「重來」、停頓、頭尾空白要整理整段時才會剪）。")
            if open_path:
                open_path(pv)
            if not confirm("聽完了嗎？要用這個設定整理整段錄音嗎？"):
                print("已取消。可在「① 旁白」調整整理選項後再試。")
                return
        t0 = time.time()

        print(f"\n[1/4] 音色處理（模式：{cfg['preset']}）……")
        tone = tmp / "tone.f32"
        tone_pass(raw, tone, build_filters(cfg, info), log)
        y = read_f32(tone)
        total = len(y) / SR

        retakes, suspects, lines = [], [], []
        if cfg["retake_cut"]:
            print("[2/4] 尋找「重來」（用語音辨識，30 分鐘錄音約需幾分鐘）……")
            chars, lines = transcribe_chars(tone, log, cfg["retake_words"])
            retakes, suspects = find_retakes(chars, cfg, silence_runs(y))
        else:
            print("[2/4] 「重來」自動剪掉：已關閉，略過")

        print("[3/4] 去除換氣、剪掉頭尾空白、縮短過長停頓……")
        pauses, head, tail = find_pause_cuts(y, cfg)    # 先判斷停頓：換氣的時間保留，不會被當成停頓剪掉
        breaths = []
        if cfg.get("breath_remove", True):
            breaths = find_breaths(y, cfg)
            y = remove_breaths(np.array(y), breaths, cfg.get("breath_reduce_db", 60))
        removes = merge([(a, b) for a, b, *_ in retakes] + [(a, b) for a, b, _ in pauses], total)
        out = splice(y, removes)
        cut_f32 = tmp / "cut.f32"
        out.astype(np.float32).tofile(str(cut_f32))
        del y, out

        print("[4/4] 統一總音量……")
        if project.srt.exists():
            v = project.snapshot("整理旁白音檔前")
            if v:
                print(f"  （舊字幕等檔案已保存到 history\\{v.name}）")
        if is_new:
            src = store_original(project, src)
        for old in project.audio_dir.glob("*"):
            if old.suffix.lower() in AUDIO_EXTS:
                old.unlink()
        dst = project.audio_dir / f"{src.stem}_整理後.wav"
        loudnorm_pass(cut_f32, dst, cfg["target_lufs"], log)

        new_len = os.path.getsize(dst) / 2 / SR
        n_pause = sum(1 for p in pauses if p[2].startswith("停頓"))
        write_report(project, src, cfg, info, retakes, pauses, total, new_len, suspects, breaths)
        if lines:
            (project.dir / "辨識全文.txt").write_text(
                "辨識全文（原始錄音的時間，供搜尋「重來」被辨識成什麼字）\n\n" +
                "\n".join(f"{fmt_time(a)[:8]}  {t}" for a, b, t in lines) + "\n", encoding="utf-8")
        man = load_json(project.manifest, default={})
        man["audio_prep"] = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "source": src.name,
                             "breaths_removed": len(breaths),
                             "source_hash": file_hash(src), "output": dst.name, "output_hash": file_hash(dst),
                             "preset": cfg["preset"], "retakes": len(retakes), "pauses_shortened": n_pause,
                             "len_before": round(total, 2), "len_after": round(new_len, 2)}
        save_json(project.manifest, man)
        log.info("整理旁白音檔：%s → %s，重來 %d 處，停頓 %d 處", src.name, dst.name, len(retakes), n_pause)

        print(f"\n✔ 整理完成！耗時 {(time.time() - t0) / 60:.1f} 分鐘")
        print(f"  長度：{fmt_time(total)} → {fmt_time(new_len)}（剪掉 {total - new_len:.1f} 秒）")
        print(f"  換氣去除 {len(breaths)} 次（時間保留）")
        print(f"  「重來」剪掉 {len(retakes)} 處；過長停頓縮短 {n_pause} 處；"
              f"開頭剪 {head:.1f} 秒、結尾剪 {tail:.1f} 秒")
        for a, b, txt, how in retakes:
            print(f"    ・{fmt_time(a)[:8]} 剪掉 {b - a:.1f} 秒：「{txt[:30]}{'…' if len(txt) > 30 else ''}」（{how}）")
        if suspects:
            print(f"  ⚠ 疑似「重來」但沒有剪：{len(suspects)} 處（列在剪輯紀錄，請檢查）")
        print(f"  整理後的音檔：audio\\{dst.name}")
        print(f"  剪輯紀錄：{project.dir / '剪輯紀錄.txt'}（建議聽一下剪接處）")
        print(f"  原始錄音保存在：audio_original\\{src.name}")
        print("\n下一步：到「② 字幕」產生字幕（會用整理後的音檔）。")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def write_report(project, src, cfg, info, retakes, pauses, before, after, suspects=(), breaths=()):
    lines = [f"剪輯紀錄　{time.strftime('%Y-%m-%d %H:%M:%S')}",
             f"原始錄音：{src.name}　模式：{cfg['preset']}",
             f"長度：{fmt_time(before)} → {fmt_time(after)}（剪掉 {before - after:.1f} 秒）",
             f"原始錄音：說話 {info['speech_db']:.0f} dB／背景 {info['noise_db']:.0f} dB／訊噪比 {info['snr']:.0f} dB",
             "", "※ 以下時間都是「原始錄音」的時間。", "", "【重來】"]
    if not retakes:
        lines.append("（沒有找到）")
    for a, b, txt, how in retakes:
        lines.append(f"{fmt_time(a)} – {fmt_time(b)}（{b - a:.1f} 秒）剪掉：「{txt}」　{how}")
    lines += ["", "【疑似重來，沒有剪（請檢查）】"]
    if not suspects:
        lines.append("（沒有）")
    for t, ctx, why in suspects:
        lines.append(f"{fmt_time(t)}　{ctx}　原因：{why}")
    lines += ["", f"【換氣去除】共 {len(breaths)} 次（時間保留，只把聲音消掉）"]
    for k in range(0, len(breaths), 6):
        lines.append("　".join(f"{fmt_time(a)[3:]}（{b - a:.1f}秒）" for a, b in breaths[k:k + 6]))
    lines += ["", "【空白與停頓】"]
    if not pauses:
        lines.append("（沒有需要剪的）")
    for a, b, why in pauses:
        lines.append(f"{fmt_time(a)} – {fmt_time(b)}（{b - a:.1f} 秒）{why}")
    (project.dir / "剪輯紀錄.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
