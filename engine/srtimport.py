"""匯入現成的 SRT 字幕（例如逐字稿工具、AI 配音工具一起產生的字幕）。

文字照稿、時間精準，所以不做語音辨識，也不套用常錯字對照表。
只做兩件事：太長的句子照頻道規則切成 15 字以內（時間依字數平均分配）、標點改成空白。
原始 SRT 另外保存一份 subtitles_original.srt。
"""
import re
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

from common import UserError, ask, confirm, file_hash, fmt_time, load_json, parse_time, save_json
from transcribe import SENTENCE_END, build_cues, finalize_cues, sub_cfg, visible_len, write_srt


class _Keep:
    """不轉換文字（匯入的字幕本來就是正確的）。"""
    @staticmethod
    def convert(t):
        return t


def parse_srt_file(path):
    raw = Path(path).read_bytes()
    for enc in ("utf-8-sig", "utf-16", "big5", "gb18030"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise UserError("字幕檔的文字編碼看不懂，請另存成 UTF-8 再試。")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    cues = []
    for block in re.split(r"\n\s*\n", text.strip()):
        lines = [l.strip() for l in block.split("\n") if l.strip()]
        idx = next((i for i, l in enumerate(lines) if "-->" in l), None)
        if idx is None:
            continue
        a, b = [x.strip().split(" ")[0] for x in lines[idx].split("-->")]
        try:
            start, end = parse_time(a), parse_time(b)
        except ValueError:
            raise UserError(f"字幕時間格式看不懂：{lines[idx]}")
        body = "".join(re.sub(r"<[^>]+>", "", l) for l in lines[idx + 1:]).strip()   # 去掉 <i> 之類的標籤
        if body and end > start:
            cues.append({"start": start, "end": end, "text": body})
    if not cues:
        raise UserError("字幕檔裡讀不到任何字幕。請確認是 SRT 格式。")
    cues.sort(key=lambda c: c["start"])
    return cues


def audio_duration(path):
    # 先在程式內讀（Mac 沙盒裡，使用者選的檔案只有主程式本身能讀）
    try:
        import av
        with av.open(str(path)) as c:
            if c.duration:
                return c.duration / 1_000_000
            st = c.streams.audio[0]
            if st.duration and st.time_base:
                return float(st.duration * st.time_base)
    except Exception:
        pass
    from compose import ffmpeg_exe
    r = subprocess.run([ffmpeg_exe(), "-hide_banner", "-i", str(path)], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", r.stderr)
    if not m:
        raise UserError(f"讀不到音檔長度：{Path(path).name}")
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))


def import_srt(project, src=None):
    log = project.logger()
    audio = project.find_audio()
    if not src:
        print("\n匯入現成的 SRT 字幕：請選擇或拖曳 .srt 檔。")
        src = ask("> ").strip().strip('"').strip("'").strip()
    if not src:
        print("已取消。")
        return
    src = Path(src)
    if not src.exists():
        raise UserError(f"找不到這個檔案：{src}")
    if src.suffix.lower() != ".srt":
        raise UserError(f"這不是 SRT 字幕檔：{src.name}")

    orig = parse_srt_file(src)
    dur = audio_duration(audio)
    last = orig[-1]["end"]
    print(f"  字幕 {len(orig)} 句，最後一句結束於 {fmt_time(last)}；音檔長度 {fmt_time(dur)}")
    if last > dur + 1.0:
        raise UserError(f"字幕比音檔長 {last - dur:.1f} 秒，可能放錯檔案（字幕和音檔要是同一次生成的那一組）。")
    if dur - last > 30:
        print(f"  ⚠ 音檔比最後一句字幕長 {dur - last:.0f} 秒。")
        if not confirm("  確定這個字幕和音檔是同一組嗎？"):
            return
    if project.srt.exists() and not confirm("已經有字幕，匯入會取代目前的字幕（舊版本會保存在 history）。確定嗎？"):
        return

    cfg = sub_cfg()
    cues = []
    for c in orig:
        seg = SimpleNamespace(text=c["text"], start=c["start"], end=c["end"], words=[])
        parts, _ = build_cues(seg, _Keep, [], cfg)
        cues.extend(parts)
    cues = finalize_cues(cues, cfg["remove_punct"])
    sentences = [{"start": c["start"], "end": c["end"], "text": c["text"]} for c in orig]

    v = project.snapshot("匯入 SRT 字幕前")
    if v:
        print(f"  （舊版本已保存到 history\\{v.name}）")
    shutil.copy2(src, project.dir / "subtitles_original.srt")
    save_json(project.transcript, {"audio": audio.name, "duration": dur, "source": "imported_srt",
                                   "sentences": sentences, "cues": cues})
    write_srt(project.srt, cues)
    man = load_json(project.manifest, default={})
    man["audio"] = {"file": audio.name, "hash": file_hash(audio), "duration": dur}
    man["subtitle_source"] = {"kind": "imported_srt", "file": src.name, "audio_hash": man["audio"]["hash"]}
    save_json(project.manifest, man)

    longest = max(visible_len(c["text"]) for c in cues)
    log.info("匯入 SRT：%s，原始 %d 句 → %d 句", src.name, len(orig), len(cues))
    print(f"\n✔ 匯入完成：原始 {len(orig)} 句 → 字幕 {len(cues)} 句（每句最多 {longest} 字，標點改成空白）")
    print(f"  字幕：{project.srt}")
    print(f"  原始 SRT 另存為：subtitles_original.srt")
    print("  ※ 這組音檔不需要「整理旁白音檔」（會剪掉停頓，字幕時間就對不上了）。")
    print("\n下一步：到「③ 場景」切分場景。")
