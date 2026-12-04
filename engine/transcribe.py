"""步驟 2：faster-whisper 本機語音辨識 → 繁體中文 SRT（每句 15 字以內，依實際時間切句）。"""
import os
import time

from common import (MODELS_DIR, UserError, app_settings, apply_glossary, file_hash, fmt_srt_time,
                    fmt_time, load_glossary, load_json, parse_time, save_json)

SENTENCE_END = set("。！？!?…")
OPENERS = set("「『（(《〈“‘")          # 開頭的括號、引號：跟著後面的字，不在這裡斷句
ALL_PUNCT = set("，。、；：,.;:！？!?…「」『』（）()《》〈〉—-～~\"' ")

NO_CUT_AFTER = set("一二三四五六七八九十百千萬億兩幾半0123456789第這那每某的")

DEFAULT_SUB = {
    "max_chars": 15,
    "hard_max_chars": 18,
    "min_chars": 6,
    "remove_punct": "，。、；：,.;:…",
}


def _converter():
    import opencc
    mode = app_settings().get("chinese_convert", {}).get("mode", "s2twp")
    return opencc.OpenCC(mode)


def sub_cfg():
    cfg = dict(DEFAULT_SUB)
    cfg.update(app_settings().get("subtitle", {}))
    return cfg


def clean_sub(text, remove):
    """字幕顯示用：指定標點改成空白，句尾不留標點。"""
    out = "".join(" " if c in remove else c for c in text)
    return " ".join(out.split()).strip()


def visible_len(text):
    return sum(1 for c in text if c not in ALL_PUNCT and not c.isspace())


# ---------- 切句 ----------

def _chars_from_segment(seg):
    """把一段辨識結果拆成 (字, 開始秒, 結束秒, 是否為詞尾)。"""
    chars = []
    words = getattr(seg, "words", None) or []
    if words:
        for w in words:
            t = w.word
            n = max(len(t), 1)
            dur = max(w.end - w.start, 0.0) / n
            for k, c in enumerate(t):
                chars.append([c, w.start + k * dur, w.start + (k + 1) * dur, k == len(t) - 1])
    else:
        t = seg.text
        n = max(len(t), 1)
        dur = (seg.end - seg.start) / n
        for k, c in enumerate(t):
            chars.append([c, seg.start + k * dur, seg.start + (k + 1) * dur, True])
    return chars


_JIEBA = None


def _mark_word_ends(chars):
    """用中文斷詞（jieba）重新標記詞尾，避免把「三公尺」切成「三公｜尺」。"""
    global _JIEBA
    if _JIEBA is None:
        try:
            import logging
            import jieba
            jieba.setLogLevel(logging.WARNING)
            _JIEBA = jieba
        except ImportError:
            _JIEBA = False
    if not _JIEBA:
        return
    text = "".join(c[0] for c in chars)
    pos = 0
    ends = set()
    for w in _JIEBA.cut(text, HMM=True):
        pos += len(w)
        ends.add(pos - 1)
    for i, c in enumerate(chars):
        c[3] = i in ends


def _split_long(cl, max_c, hard):
    """小句超過 hard 字時，切成長度接近的幾段，切點選在最接近平均長度的詞尾。"""
    def is_vis(c):
        return c[0] not in ALL_PUNCT and not c[0].isspace()

    out, start = [], 0
    while True:
        rest = cl[start:]
        rem = sum(1 for c in rest if is_vis(c))
        if rem <= hard:
            out.append(rest)
            return out
        k = -(-rem // max_c)
        target = rem / k
        best, best_score, count = None, None, 0
        for j, c in enumerate(rest):
            if is_vis(c):
                count += 1
            if count > hard or rem - count < 3:
                break
            if c[3] and count >= 4 and c[0] not in NO_CUT_AFTER:
                score = abs(count - target)
                if best_score is None or score < best_score:
                    best, best_score = j, score
        if best is None:                      # 找不到詞尾 → 硬切在平均長度
            count = 0
            for j, c in enumerate(rest):
                if is_vis(c):
                    count += 1
                if count >= round(target):
                    best = j
                    break
        out.append(rest[:best + 1])
        start += best + 1


def build_cues(seg, conv, gloss, cfg):
    chars = _chars_from_segment(seg)
    raw_text = "".join(c[0] for c in chars)
    full = apply_glossary(conv.convert(raw_text), gloss)
    mapped = len(full) == len(raw_text)
    if mapped:
        for i, c in enumerate(full):
            chars[i][0] = c

    _mark_word_ends(chars)
    max_c, hard = cfg["max_chars"], cfg["hard_max_chars"]

    def vlen(pc):
        return visible_len("".join(c[0] for c in pc))

    # 1) 依標點切成小句（標點留在小句尾端）
    clauses, cur = [], []
    for i, ch in enumerate(chars):
        cur.append(ch)
        nxt_is_punct = i + 1 < len(chars) and chars[i + 1][0] in ALL_PUNCT
        if ch[0] in ALL_PUNCT and ch[0] not in OPENERS and not nxt_is_punct and vlen(cur) > 0:
            clauses.append(cur); cur = []
    if cur:
        clauses.append(cur)

    # 2) 太長的小句平均切開（只切在詞尾）
    parts = []
    for cl in clauses:
        parts.extend(_split_long(cl, max_c, hard))

    # 3) 相鄰的短小句合併（合計不超過 max_chars，且不跨越句號）
    pieces = []
    for pc in parts:
        prev_ok = pieces and not any(c[0] in SENTENCE_END for c in pieces[-1][-2:])
        if prev_ok and (vlen(pieces[-1]) + vlen(pc) <= max_c
                        or (vlen(pc) <= 3 and vlen(pieces[-1]) + vlen(pc) <= hard)):   # 1–3 字的尾巴併回上一句
            pieces[-1] = pieces[-1] + pc
        else:
            pieces.append(pc)

    cues = []
    for pc in pieces:
        body = [c for c in pc if c[0] not in ALL_PUNCT and not c[0].isspace()]
        if not body:
            continue
        text = "".join(c[0] for c in pc)
        if not mapped:
            text = apply_glossary(conv.convert(text), gloss)
        cues.append({
            "start": round(body[0][1], 3),
            "end": round(max(body[-1][2], body[0][1] + 0.3), 3),
            "text_full": text.strip(),
            "sentence_end": any(c[0] in SENTENCE_END for c in pc[-2:]),
        })
    return cues, full


def finalize_cues(cues, remove):
    """補齊時間（不重疊、最短 0.6 秒）並產生顯示文字。"""
    for i, c in enumerate(cues):
        c["text"] = clean_sub(c["text_full"], remove)
        if i + 1 < len(cues):
            nxt = cues[i + 1]["start"]
            if c["end"] > nxt:
                c["end"] = nxt
            elif nxt - c["end"] < 0.3:   # 很短的空隙直接接上，字幕不閃爍
                c["end"] = nxt
        if c["end"] - c["start"] < 0.6:
            limit = cues[i + 1]["start"] if i + 1 < len(cues) else c["start"] + 0.6
            c["end"] = round(min(c["start"] + 0.6, max(limit, c["end"])), 3)
    return [c for c in cues if c["text"]]


# ---------- 主流程 ----------

def _initial_prompt(cfg):
    """語音辨識的提示：依這支影片的內容類型（說故事、Podcast…）。app.json 有自己寫的提示時優先用。"""
    import content_types
    own = (cfg.get("initial_prompt") or "").strip()
    if own and "睡前故事" not in own:
        return own
    return content_types.current()[1]["whisper"]



def transcribe(project):
    log = project.logger()
    audio = project.find_audio()
    cfg = app_settings()["whisper"]
    scfg = sub_cfg()
    gloss = load_glossary()

    print(f"\n音檔：{audio.name}")
    print(f"辨識模型：{cfg['model']}")
    if gloss:
        print(f"常錯字對照表：{len(gloss)} 筆")

    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
    import whisper_util
    t0 = time.time()
    try:
        whisper_util.ensure_model(cfg["model"])
        print("正在載入辨識模型……")
        model = whisper_util.load_model(cfg)
    except UserError:
        raise
    except Exception as e:
        log.exception("載入模型失敗")
        raise UserError(f"辨識模型載入或下載失敗：{e}\n  請確認網路連線後再試一次。")

    hot = " ".join(sorted({r for _, r in gloss if r})) or None
    kwargs = dict(
        language=cfg.get("language", "zh"),
        beam_size=cfg.get("beam_size", 5),
        vad_filter=cfg.get("vad_filter", True),
        initial_prompt=_initial_prompt(cfg),
        condition_on_previous_text=False,
        word_timestamps=cfg.get("word_timestamps", True),
    )
    if hot:
        kwargs["hotwords"] = hot
    try:
        try:
            segments, info = model.transcribe(str(audio), **kwargs)
        except TypeError:
            kwargs.pop("hotwords", None)   # 舊版 faster-whisper 沒有 hotwords
            segments, info = model.transcribe(str(audio), **kwargs)
    except Exception as e:
        log.exception("讀取音檔失敗")
        msg = str(e)
        if "metadata_errors" in msg:
            raise UserError('音訊套件版本不相容。請在工具資料夾開 cmd 執行：\n'
                            '  .venv\\Scripts\\python.exe -m pip install "av<16"')
        raise UserError(f"音檔無法讀取：{audio.name}\n  原因：{msg}\n  請確認檔案沒有損壞。")

    duration = float(info.duration)
    print(f"音檔長度：{fmt_time(duration)}，開始辨識（30 分鐘旁白大約需要 15–40 分鐘，請耐心等候）")

    conv = _converter()
    raw, sentences, cues = [], [], []
    last_pct = -1
    for seg in segments:
        text = seg.text.strip()
        if not text:
            continue
        raw.append({"start": round(seg.start, 3), "end": round(seg.end, 3), "text": text})
        seg_cues, full = build_cues(seg, conv, gloss, scfg)
        sentences.append({"start": round(seg.start, 3), "end": round(seg.end, 3), "text": full.strip()})
        cues.extend(seg_cues)
        pct = int(min(100, seg.end / max(duration, 1) * 100))
        if pct >= last_pct + 5 or last_pct < 0:
            print(f"  進度 {pct:3d}%  {fmt_time(seg.end)}  {full.strip()[:24]}")
            last_pct = pct

    cues = finalize_cues(cues, scfg["remove_punct"])
    if not cues:
        raise UserError("辨識結果是空的。請確認音檔裡有清楚的旁白聲音。")

    v = project.snapshot("重新語音辨識前")
    if v:
        print(f"  （舊版本已保存到 history\\{v.name}）")

    save_json(project.raw_transcript, {"audio": audio.name, "duration": duration,
                                       "language": info.language, "segments": raw})
    save_json(project.transcript, {"audio": audio.name, "duration": duration,
                                   "sentences": sentences, "cues": cues})
    write_srt(project.srt, cues)

    man = load_json(project.manifest, default={})
    man["audio"] = {"file": audio.name, "hash": file_hash(audio), "duration": duration}
    save_json(project.manifest, man)

    elapsed = time.time() - t0
    longest = max(visible_len(c["text"]) for c in cues)
    log.info("辨識完成：%s，%d 句，耗時 %.0f 秒", audio.name, len(cues), elapsed)
    print(f"\n✔ 辨識完成：共 {len(cues)} 句字幕（最長 {longest} 字），耗時 {elapsed/60:.1f} 分鐘")
    print(f"  字幕檔：{project.srt}")
    print("  可以用記事本修改 subtitles.srt 的文字；常出錯的字可以加到常錯字對照表，以後自動修正。")


def write_srt(path, segments):
    lines = []
    for i, s in enumerate(segments, 1):
        lines += [str(i), f"{fmt_srt_time(s['start'])} --> {fmt_srt_time(s['end'])}", s["text"], ""]
    path.write_text("\n".join(lines), encoding="utf-8")


def read_srt(path):
    """讀取（可能被使用者修改過的）SRT。"""
    if not path.exists():
        raise UserError("還沒有字幕檔，請先執行「產生字幕」。")
    text = path.read_text(encoding="utf-8-sig").replace("\r\n", "\n")
    segs = []
    for block in [b for b in text.split("\n\n") if b.strip()]:
        lines = [l for l in block.strip().split("\n")]
        idx = next((i for i, l in enumerate(lines) if "-->" in l), None)
        if idx is None:
            continue
        a, b = [x.strip() for x in lines[idx].split("-->")]
        try:
            start, end = parse_time(a), parse_time(b)
        except ValueError as e:
            raise UserError(f"subtitles.srt 時間格式錯誤：{lines[idx]}\n  {e}")
        content = " ".join(l.strip() for l in lines[idx + 1:]).strip()
        if content:
            segs.append({"start": start, "end": end, "text": content})
    if not segs:
        raise UserError("subtitles.srt 裡讀不到任何字幕。")
    segs.sort(key=lambda s: s["start"])
    return segs
