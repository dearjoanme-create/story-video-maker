# Story Video Maker：Kaggle 雲端配音腳本（Qwen3-TTS 複製固定聲音）
# 這個檔案是範本：程式會把稿件、參考音、設定放進下面的 PAYLOAD 再送到 Kaggle 執行。
# 輸出（/kaggle/working）：narration.flac、subtitles.srt、chapters.json、tts_report.json
import base64, io, json, os, re, subprocess, sys, time, zlib

PAYLOAD = "__PAYLOAD__"
P = json.loads(zlib.decompress(base64.b64decode(PAYLOAD)).decode("utf-8"))
WORK = "/kaggle/working"
T0 = time.time()


def say(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def stage(text, **kw):
    """寫一個小進度檔，程式端讀 log 時看得到目前進度。"""
    say("PROGRESS", json.dumps(dict(stage=text, **kw), ensure_ascii=False))


# ---------- 1. 安裝 ----------
stage("安裝配音模型")
subprocess.run("apt-get -qq install -y sox libsox-dev > /dev/null 2>&1", shell=True)
subprocess.run([sys.executable, "-m", "pip", "install", "-q", "-U", "qwen-tts", "opencc-python-reimplemented"], check=True)

import gc
import numpy as np
import soundfile as sf
import torch
from qwen_tts import Qwen3TTSModel

LANG = "Chinese"
if P.get("to_simplified", True):
    from opencc import OpenCC
    conv = OpenCC("t2s").convert
else:
    conv = lambda t: t


def fix_reading(t):
    for k, v in P.get("reading_fix", {}).items():
        t = t.replace(k, v)
    return t


# ---------- 2. 稿件：【】標題列不念，記成章節 ----------
HEAD = re.compile(r"^\s*[【\[]\s*(.+?)\s*[】\]]\s*$")


def split_para(para, max_len):
    sents = [s for s in re.split(r"(?<=[。！？；!?;…])", para) if s.strip()]
    pieces = []
    for s in sents:
        if len(s) <= max_len:
            pieces.append(s)
        else:
            buf = ""
            for c in [c for c in re.split(r"(?<=[，、,：:])", s) if c]:
                if len(buf) + len(c) > max_len and buf:
                    pieces.append(buf)
                    buf = ""
                buf += c
            if buf:
                pieces.append(buf)
    merged, buf = [], ""
    for p in pieces:
        if len(buf) + len(p) > max_len and buf:
            merged.append(buf)
            buf = ""
        buf += p
    if buf:
        merged.append(buf)
    return merged


chapters, chunks = [], []          # chunks: (章節序號, 文字, 這段是不是段落最後)
for line in P["script"].replace("\r\n", "\n").split("\n"):
    line = line.strip()
    if not line:
        continue
    m = HEAD.match(line)
    if m:
        chapters.append({"title": m.group(1).strip()})
        continue
    if not chapters:
        chapters.append({"title": "開場"})
    pieces = split_para(line, int(P.get("max_chunk", 80)))
    for i, t in enumerate(pieces):
        chunks.append((len(chapters) - 1, t, i == len(pieces) - 1))
if not chunks:
    raise SystemExit("稿件裡沒有要念的內容")
say(f"章節 {len(chapters)} 個，段落 {len(chunks)} 段，{sum(len(c[1]) for c in chunks)} 字")


# ---------- 3. 模型 ----------
def load(name):
    for dt in ([torch.float16, torch.float32] if P.get("fp16", True) else [torch.float32]):
        try:
            m = Qwen3TTSModel.from_pretrained(name, device_map="cuda:0", dtype=dt, attn_implementation="sdpa")
            say(f"載入 {name}（{dt}）")
            return m
        except Exception as e:
            say(f"{dt} 載入失敗：{e}")
    raise RuntimeError("模型載入失敗")


def bad(w):
    return (w is None) or (len(w) == 0) or (not np.isfinite(w).all()) or (np.abs(w).max() < 1e-4)


stage("載入模型")
ref_w, ref_sr = sf.read(io.BytesIO(base64.b64decode(P["ref_audio"])), dtype="float32")
if ref_w.ndim > 1:
    ref_w = ref_w.mean(axis=1)
model = load(P.get("model", "Qwen/Qwen3-TTS-12Hz-1.7B-Base"))
prompt = model.create_voice_clone_prompt(ref_audio=(ref_w, ref_sr), ref_text=conv(P["ref_text"]))


def gen(text):
    t_in = conv(fix_reading(text))
    lim = len(t_in) * 6 + 120
    w, sr = None, 24000
    for attempt in range(3):
        wavs, sr = model.generate_voice_clone(text=t_in, language=LANG, voice_clone_prompt=prompt, max_new_tokens=lim)
        w = np.asarray(wavs[0], dtype=np.float32)
        if not bad(w) and len(w) / sr <= len(t_in) / 2.0 + 3:
            return w, sr
        say(f"⚠ 第 {attempt + 1} 次結果異常（{len(w) / sr:.0f} 秒），重新生成")
    return (None if bad(w) else w), sr


def speech_span(w, sr, top_db=40):
    """這段音檔裡真正有聲音的起訖（秒），用來對準字幕。"""
    hop = int(sr * 0.01)
    if len(w) < hop * 3:
        return 0.0, len(w) / sr
    frames = np.sqrt(np.mean(w[: len(w) // hop * hop].reshape(-1, hop) ** 2, axis=1) + 1e-12)
    db = 20 * np.log10(frames / (frames.max() + 1e-12))
    idx = np.where(db > -top_db)[0]
    if not len(idx):
        return 0.0, len(w) / sr
    return max(0, idx[0] - 2) * hop / sr, min(len(frames), idx[-1] + 3) * hop / sr


# ---------- 4. 逐段生成 ----------
stage("配音中", done=0, total=len(chunks))
audio, sr, pos, cues, failed = [], 24000, 0.0, [], []
chap_start = {}
gap_s, gap_p, gap_c = float(P.get("pause_sentence", 0.25)), float(P.get("pause_paragraph", 0.6)), float(P.get("pause_chapter", 1.0))
for k, (ci, text, para_end) in enumerate(chunks):
    w, sr = gen(text)
    if w is None:
        failed.append(text)
        say(f"✘ 第 {k + 1} 段生成失敗，跳過：{text[:20]}")
        continue
    a, b = speech_span(w, sr)
    chap_start.setdefault(ci, pos + a)
    # 字幕：這段裡依句子/逗號切開，時間依字數分配
    parts = [p for p in re.split(r"(?<=[。！？；!?;…，、,：:])", text) if p.strip()]
    total = sum(len(p) for p in parts) or 1
    t = pos + a
    for p in parts:
        d = (b - a) * len(p) / total
        cues.append({"start": t, "end": t + d, "text": p.strip()})
        t += d
    audio.append(w)
    pos += len(w) / sr
    nxt = chunks[k + 1][0] if k + 1 < len(chunks) else ci
    gap = gap_c if nxt != ci else (gap_p if para_end else gap_s)
    audio.append(np.zeros(int(sr * gap), dtype=np.float32))
    pos += gap
    if (k + 1) % 5 == 0 or k + 1 == len(chunks):
        el = time.time() - T0
        stage("配音中", done=k + 1, total=len(chunks), elapsed=int(el))

raw = os.path.join(WORK, "_raw.wav")
sf.write(raw, np.concatenate(audio), sr)

# ---------- 5. 加速、音量、輸出 ----------
stage("加速與音量調整")
speed = float(P.get("speed", 1.2))
out = os.path.join(WORK, "narration.flac")
subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", raw, "-af",
                f"atempo={speed},loudnorm=I=-16:TP=-1.5:LRA=11", "-ar", "24000", "-ac", "1", out], check=True)
os.remove(raw)
dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", out],
                           capture_output=True, text=True).stdout.strip() or 0)


def ts(s):
    s = max(0.0, s)
    h, m = int(s // 3600), int(s % 3600 // 60)
    return f"{h:02d}:{m:02d}:{int(s % 60):02d},{int(round((s - int(s)) * 1000)) % 1000:03d}"


with open(os.path.join(WORK, "subtitles.srt"), "w", encoding="utf-8") as f:
    for i, c in enumerate(cues, 1):
        f.write(f"{i}\n{ts(c['start'] / speed)} --> {ts(min(c['end'] / speed, dur))}\n{c['text']}\n\n")
for i, ch in enumerate(chapters):
    ch["start"] = 0.0 if i == 0 else round(chap_start.get(i, 0.0) / speed, 2)
chapters = [c for i, c in enumerate(chapters) if i == 0 or i in chap_start]
json.dump(chapters, open(os.path.join(WORK, "chapters.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
rep = {"duration": dur, "chunks": len(chunks), "failed": failed, "gpu_minutes": round((time.time() - T0) / 60, 1),
       "title": P.get("title", "")}
json.dump(rep, open(os.path.join(WORK, "tts_report.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
stage("完成", duration=dur)
say(f"✔ 完成：音檔 {dur / 60:.1f} 分鐘，共用 {rep['gpu_minutes']} 分鐘")
