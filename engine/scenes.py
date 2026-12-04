"""步驟 3–4：切分場景、輸出 scenes.txt / scenes.json、讀回使用者修改並判斷變更。"""
import re

from common import (MOTION_MODES, STATUS_DONE, STATUS_PENDING, STATUS_REDO, UserError,
                    channel_settings, fmt_time, load_json, parse_time, save_json, text_hash)
from transcribe import read_srt

SENTENCE_END = tuple("。！？…!?")
LABELS = ["起始時間", "結束時間", "台詞", "畫面描述", "額外指示", "動態模式", "效果", "圖片狀態"]
LABEL_RE = re.compile(r"^\s*(" + "|".join(LABELS) + r")\s*[:：]\s*(.*)$")
ID_RE = re.compile(r"^\s*\[\s*(SC[0-9A-Za-z_-]+)\s*\]\s*$")

TXT_HEADER = """# ============================================================
# 場景清單（可直接修改）
# ------------------------------------------------------------
# ・可以修改：起始時間、結束時間、畫面描述、額外指示、動態模式
# ・畫面描述：寫你想看到的畫面，可以多行。固定風格會自動加上，不用重寫。
# ・額外指示：只針對這一張的臨時要求，例如「不要出現人物」「水面更平靜」。
# ・動態模式只能填：緩慢推近／緩慢拉遠／輕微平移／靜止
# ・[SC001] 這類場景編號請不要改，也不要刪掉。
# ・「圖片狀態」由程式自動更新，改了也不會生效。
# ・以 # 開頭的行是說明，程式會忽略。
# 修改後請存檔（記事本：Ctrl+S），再回到工具「③ 場景」按「讀取 scenes.txt 的修改」。
# ============================================================
"""


# ---------- 切分 ----------

PUNCT = tuple("。！？…!?，、,；;：:")


def join_text(segs):
    out = ""
    for s in segs:
        t = "，".join(s["text"].split())
        if out and not out.endswith(PUNCT):
            out += "，"
        out += t
    return out

def split_scenes(segments, duration, cfg):
    pacing = cfg.get("pacing", "normal")
    rng = cfg.get(pacing) or cfg["normal"]
    min_s, target_s, max_s = rng["min_sec"], rng["target_sec"], rng["max_sec"]
    pause = cfg.get("pause_break_sec", 0.8)

    groups, cur = [], []
    for i, seg in enumerate(segments):
        if cur and seg["end"] - cur[0]["start"] > max_s and seg["start"] - cur[0]["start"] >= min_s:
            groups.append(cur)       # 加入這句會超過上限 → 先斷
            cur = []
        cur.append(seg)
        dur = seg["end"] - cur[0]["start"]
        nxt = segments[i + 1] if i + 1 < len(segments) else None
        gap = (nxt["start"] - seg["end"]) if nxt else 99
        good_break = seg.get("sentence_end") or seg["text"].rstrip().endswith(SENTENCE_END) or gap >= pause
        if dur >= max_s or (dur >= target_s and good_break) or (dur >= min_s and gap >= pause * 2):
            groups.append(cur)
            cur = []
    if cur:
        groups.append(cur)

    # 最後一段太短 → 併入前一段
    if len(groups) > 1 and groups[-1][-1]["end"] - groups[-1][0]["start"] < min_s / 2:
        groups[-2].extend(groups.pop())

    # 轉成連續、不重疊、不超出旁白長度的場景
    scenes = []
    for gi, g in enumerate(groups):
        if gi == 0:
            start = 0.0
        else:
            start = scenes[-1]["end_time"]
        if gi + 1 < len(groups):
            end = (g[-1]["end"] + groups[gi + 1][0]["start"]) / 2
        else:
            end = duration
        end = min(max(end, start + 0.5), duration)
        scenes.append({"start_time": round(start, 3), "end_time": round(end, 3),
                       "narration": join_text(g)})

    cycle = cfg.get("motion_cycle") or ["緩慢推近", "緩慢拉遠"]
    for i, sc in enumerate(scenes, 1):
        sc.update({
            "scene_id": f"SC{i:03d}",
            "image_prompt": "",
            "extra_instruction": "",
            "motion_mode": cycle[(i - 1) % len(cycle)],
            "effects": "",
            "image_status": STATUS_PENDING,
            "prompt_hash": "",
            "image_hash": "",
            "image_path": "",
            "style_version": "",
        })
    return scenes


def ordered(scene):
    keys = ["scene_id", "start_time", "end_time", "narration", "image_prompt",
            "extra_instruction", "motion_mode", "effects", "image_status",
            "prompt_hash", "image_hash", "image_path", "style_version"]
    out = {k: scene.get(k, "") for k in keys}
    for k, v in scene.items():
        if k not in out:
            out[k] = v
    return out


def scene_prompt_hash(sc):
    return text_hash(sc.get("image_prompt", ""), sc.get("extra_instruction", ""))


# ---------- 讀寫 ----------

def load_scenes(project):
    data = load_json(project.scenes_json, default={})
    if not data:
        raise UserError("還沒有場景清單，請先執行「切分場景」。")
    return data


def save_scenes(project, data):
    # 不替換 data 裡的場景物件（其他程式可能還握著它們），只輸出排序過的複本
    out = dict(data)
    out["scenes"] = [ordered(s) for s in data["scenes"]]
    save_json(project.scenes_json, out)
    acts = {}
    try:
        import story as story_mod
        _, acts = story_mod.load_story(project, out["scenes"], quiet=True)
    except Exception:
        acts = {}
    write_txt(project.scenes_txt, out["scenes"], acts)


def write_txt(path, scenes, acts=None):
    out = [TXT_HEADER]
    acts = acts or {}
    last_act = None
    for sc in scenes:
        a = acts.get(sc["scene_id"])
        if a is not None and a is not last_act:
            out += [f"# ==================== 幕{a['no']}：{a['title']} ====================", ""]
            last_act = a
        prompt = sc.get("image_prompt", "").strip() or "（尚未撰寫，可執行「撰寫畫面描述」或自己填寫）"
        out += [
            f"[{sc['scene_id']}]",
            f"起始時間：{fmt_time(sc['start_time'])}",
            f"結束時間：{fmt_time(sc['end_time'])}",
            f"台詞：{sc.get('narration', '')}",
            "",
            "畫面描述：",
            prompt,
            "",
            f"額外指示：{sc.get('extra_instruction', '')}",
            f"動態模式：{sc.get('motion_mode', '')}",
            f"效果：{sc.get('effects', '')}",
            f"圖片狀態：{sc.get('image_status', STATUS_PENDING)}",
            "",
            "",
        ]
    path.write_text("\n".join(out), encoding="utf-8")


def parse_txt(path):
    if not path.exists():
        raise UserError("找不到 scenes.txt，請先執行「切分場景」。")
    lines = path.read_text(encoding="utf-8-sig").replace("\r\n", "\n").split("\n")
    scenes, cur, field = [], None, None
    for ln, line in enumerate(lines, 1):
        if line.lstrip().startswith("#"):
            continue
        m = ID_RE.match(line)
        if m:
            cur = {"scene_id": m.group(1).upper(), "_line": ln, "_fields": {}}
            scenes.append(cur)
            field = None
            continue
        if cur is None:
            continue
        m = LABEL_RE.match(line)
        if m:
            field = m.group(1)
            cur["_fields"][field] = [m.group(2)]
            continue
        if field:
            cur["_fields"][field].append(line)

    result, errors, seen = [], [], set()
    for sc in scenes:
        f = sc["_fields"]
        sid = sc["scene_id"]
        if sid in seen:
            errors.append(f"場景編號重複：{sid}（第 {sc['_line']} 行）")
            continue
        seen.add(sid)

        def val(name, join="\n"):
            return join.join(x.strip() for x in f.get(name, [])).strip()

        item = {"scene_id": sid}
        try:
            item["start_time"] = parse_time(val("起始時間"))
            item["end_time"] = parse_time(val("結束時間"))
        except ValueError as e:
            errors.append(f"{sid}：{e}")
            continue
        item["narration"] = val("台詞", join="")
        prompt = "\n".join(x.rstrip() for x in f.get("畫面描述", [])).strip()
        if prompt.startswith("（尚未撰寫"):
            prompt = ""
        item["image_prompt"] = prompt
        item["extra_instruction"] = val("額外指示", join=" ")
        motion = val("動態模式", join="")
        if motion not in MOTION_MODES:
            errors.append(f"{sid}：動態模式「{motion}」不正確，只能填 {'／'.join(MOTION_MODES)}")
            continue
        item["motion_mode"] = motion
        item["effects"] = val("效果", join=" ")
        result.append(item)
    return result, errors


def validate_times(scenes, duration):
    warnings = []
    for i, sc in enumerate(scenes):
        if sc["end_time"] <= sc["start_time"]:
            warnings.append(f"{sc['scene_id']}：結束時間必須晚於起始時間")
        if duration and sc["end_time"] > duration + 0.05:
            warnings.append(f"{sc['scene_id']}：結束時間 {fmt_time(sc['end_time'])} 超過旁白長度 {fmt_time(duration)}")
        if i > 0:
            prev = scenes[i - 1]
            if sc["start_time"] < prev["end_time"] - 0.05:
                warnings.append(f"{sc['scene_id']}：和前一場景 {prev['scene_id']} 時間重疊")
            elif sc["start_time"] > prev["end_time"] + 0.05:
                warnings.append(f"{prev['scene_id']} 與 {sc['scene_id']} 之間有空白時間（影片會沒有畫面）")
    if scenes and scenes[0]["start_time"] > 0.05:
        warnings.append(f"{scenes[0]['scene_id']}：第一個場景沒有從 00:00:00 開始")
    if scenes and duration and scenes[-1]["end_time"] < duration - 0.5:
        warnings.append(f"最後一個場景在 {fmt_time(scenes[-1]['end_time'])} 結束，但旁白長度是 {fmt_time(duration)}")
    return warnings


# ---------- 主要流程 ----------

def make_scenes(project, force=False):
    log = project.logger()
    segs = read_srt(project.srt)
    duration = load_json(project.transcript, default={}).get("duration") or segs[-1]["end"]

    if project.scenes_json.exists() and not force:
        raise UserError("EXISTS")

    if project.scenes_json.exists():
        v = project.snapshot("重新切分場景前")
        print(f"  （舊場景清單已保存到 history\\{v.name}）")
        # 場景編號重排了，舊的故事設定（幕的範圍）與自動參考圖不再對應
        st = project.dir / "story.txt"
        if st.exists():
            st.unlink()
            print("  （舊的故事設定已一併保存；撰寫畫面描述時會依新的場景重新產生）")
        for f in (project.dir / "act_refs").glob("*/auto_*"):
            f.unlink()

    # 從辨識結果取回「句尾」資訊（字幕已去掉標點），讓場景盡量在句子結束處切換
    ends = {round(c["start"], 2): c.get("sentence_end", False)
            for c in load_json(project.transcript, default={}).get("cues", [])}
    for sg in segs:
        sg["sentence_end"] = ends.get(round(sg["start"], 2), False)

    ch = channel_settings()
    scenes = split_scenes(segs, duration, ch["scenes"])
    data = {"duration": duration, "pacing": ch["scenes"].get("pacing", "normal"), "scenes": scenes}
    save_scenes(project, data)

    lens = [s["end_time"] - s["start_time"] for s in scenes]
    log.info("切分場景：%d 個", len(scenes))
    print(f"\n✔ 切分完成：共 {len(scenes)} 個場景")
    print(f"  場景長度：最短 {min(lens):.0f} 秒、最長 {max(lens):.0f} 秒、平均 {sum(lens)/len(lens):.0f} 秒")
    print(f"  場景清單：{project.scenes_txt}")


def sync_from_txt(project, quiet=False):
    """讀回使用者修改的 scenes.txt，判斷哪些場景需要重生圖片、哪些只需重新合成。"""
    data = load_scenes(project)
    parsed, errors = parse_txt(project.scenes_txt)
    if errors:
        raise UserError("scenes.txt 有以下問題，請修正後存檔再試：\n  " + "\n  ".join(errors))
    if not parsed:
        raise UserError("scenes.txt 裡讀不到任何場景。")

    old = {s["scene_id"]: s for s in data["scenes"]}
    new_list, redo, recompose, added = [], [], [], []
    for item in parsed:
        prev = old.get(item["scene_id"])
        if prev is None:
            sc = dict(item)
            sc.update({"image_status": STATUS_PENDING, "prompt_hash": "", "image_hash": "",
                       "image_path": "", "style_version": ""})
            added.append(item["scene_id"])
        else:
            sc = dict(prev)
            prompt_changed = (prev.get("image_prompt", "").strip() != item["image_prompt"].strip()
                              or prev.get("extra_instruction", "").strip() != item["extra_instruction"].strip())
            other_changed = any(abs(prev[k] - item[k]) > 0.0005 for k in ("start_time", "end_time")) \
                or prev.get("motion_mode") != item["motion_mode"]
            sc.update(item)
            if prompt_changed and prev.get("image_hash"):
                # 已經有圖片，且這次修改後的描述和產生圖片時不同 → 需重生
                if scene_prompt_hash(sc) != prev.get("image_hash"):
                    sc["image_status"] = STATUS_REDO
                    redo.append(sc["scene_id"])
                else:
                    sc["image_status"] = STATUS_DONE   # 改回原本內容
            if other_changed and sc.get("image_status") == STATUS_DONE:
                recompose.append(sc["scene_id"])
        sc["prompt_hash"] = scene_prompt_hash(sc)
        new_list.append(sc)

    removed = [sid for sid in old if sid not in {s["scene_id"] for s in new_list}]
    new_list.sort(key=lambda s: s["start_time"])
    warnings = validate_times(new_list, data.get("duration"))

    data["scenes"] = new_list
    save_scenes(project, data)
    project.logger().info("讀取場景清單：需重生 %s、只需重新合成 %s、新增 %s、移除 %s",
                          redo, recompose, added, removed)

    if not quiet:
        print(f"\n✔ 已讀取 scenes.txt，共 {len(new_list)} 個場景")
        empty = [s["scene_id"] for s in new_list if not s.get("image_prompt")]
        if empty:
            print(f"  尚未填寫畫面描述：{len(empty)} 個（例如 {', '.join(empty[:5])}）")
        if redo:
            print(f"  畫面描述有修改、需要重生圖片：{', '.join(redo)}")
        if recompose:
            print(f"  只改了時間或動態，不必重生圖片，只需重新合成：{', '.join(recompose)}")
        if added:
            print(f"  新增場景：{', '.join(added)}")
        if removed:
            print(f"  已從清單移除：{', '.join(removed)}")
        for w in warnings:
            print(f"  ⚠ {w}")
    return data, warnings
