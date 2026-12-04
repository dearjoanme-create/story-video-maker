"""故事設定（每支影片各自一份）：Gemini 讀完整份旁白，自動分幕、整理角色，存成可編輯的 story.txt。

幕的數量與內容完全依每個故事而定，不會綁定任何固定的幕。
每一幕涵蓋哪些場景，寫在 story.txt 的「範圍」欄（例如 SC001-SC030）。
"""
import re
import shutil
import time

from common import UserError, app_settings, load_json, save_json, text_hash

HEADER = """# ============================================================
# 故事設定（這支影片專用，可直接修改）
# ------------------------------------------------------------
# ・[故事摘要]：讓撰寫畫面描述時了解整個故事。
# ・[角色]：每行「名稱：外觀描述」。只描述背影、服裝、身形與光芒，不描述臉部。
#   畫面描述裡寫到這個名稱時，生圖會自動加上這段外觀，讓角色每張都長得一樣。
# ・[幕N] 標題：每一幕的「範圍」「地點」「配色與光線」。
#   範圍寫場景編號，例如 SC001-SC030；所有場景都要被某一幕涵蓋。
#   幕可以增加或刪除，數量不限。
# ・修改後存檔即可；已生成的圖片若受影響，生圖時會提醒你（不會自動重生）。
# ・以 # 開頭的行是說明，程式會忽略。
# ============================================================
"""

PROMPT = """你是一支 YouTube 影片的美術指導。影片內容是{kind}。下面是完整的旁白，已切成場景（含場景編號）。

請先讀完整段內容，整理出「內容設定」，讓之後每一張插畫的場景、角色、配色前後一致：

1. summary：用 3–5 句繁體中文摘要整段內容。
2. characters：{characters}。name 用簡短的中文名稱（例如「主角」「老師」），
   description 用繁體中文描述外觀：身形、服裝、顏色等。{people}
3. acts：{segment}，把全部場景分成幾段（通常 1–6 段）。
   每一段給：
   - title：簡短標題（例如「深夜的書房」「第一個話題：搬家」）
   - start_scene / end_scene：這一段的第一個與最後一個場景編號，所有段落必須依序、連續地涵蓋全部場景
   - setting：繁體中文描述這一段要畫的地點、環境、常見物件與構圖元素（2–3 句）
   - palette：繁體中文描述這一段的配色與光線（1–2 句），{palette_hint}。

只輸出 JSON：
{{"summary": "...", "characters": [{{"name": "...", "description": "..."}}],
  "acts": [{{"title": "...", "start_scene": "SC001", "end_scene": "SC030", "setting": "...", "palette": "..."}}]}}

完整旁白：
{scenes}"""


# ---------- 讀寫 story.txt ----------

def story_path(project):
    return project.dir / "story.txt"


def write_story(path, story):
    out = [HEADER, "[故事摘要]", story.get("summary", "").strip(), "", "[角色]"]
    for c in story.get("characters", []):
        out.append(f"{c['name']}：{c['description']}")
    out.append("")
    for i, a in enumerate(story.get("acts", []), 1):
        out += [f"[幕{i}] {a['title']}",
                f"範圍：{a['start_scene']}-{a['end_scene']}",
                f"地點：{a['setting']}",
                f"配色與光線：{a['palette']}",
                ""]
    path.write_text("\n".join(out), encoding="utf-8")


_ACT_RE = re.compile(r"^\s*\[\s*幕\s*(\d+)\s*\]\s*(.*)$")
_SEC_RE = re.compile(r"^\s*\[\s*(故事摘要|角色)\s*\]\s*$")
_FIELD_RE = re.compile(r"^\s*(範圍|地點|配色與光線)\s*[:：]\s*(.*)$")
_RANGE_RE = re.compile(r"(SC\d+)\s*[-–~～至到]\s*(SC\d+)", re.I)


def parse_story(path):
    if not path.exists():
        return None
    summary, chars, acts = [], [], []
    section, cur, field = None, None, None
    for line in path.read_text(encoding="utf-8-sig").replace("\r\n", "\n").split("\n"):
        if line.lstrip().startswith("#"):
            continue
        m = _SEC_RE.match(line)
        if m:
            section, cur, field = m.group(1), None, None
            continue
        m = _ACT_RE.match(line)
        if m:
            section, field = "幕", None
            cur = {"no": int(m.group(1)), "title": m.group(2).strip(), "range": "", "setting": "", "palette": ""}
            acts.append(cur)
            continue
        if section == "故事摘要":
            if line.strip():
                summary.append(line.strip())
        elif section == "角色":
            if line.strip():
                parts = re.split(r"[:：]", line, maxsplit=1)
                if len(parts) == 2 and parts[0].strip():
                    chars.append({"name": parts[0].strip(), "description": parts[1].strip()})
        elif section == "幕" and cur is not None:
            m = _FIELD_RE.match(line)
            if m:
                field = {"範圍": "range", "地點": "setting", "配色與光線": "palette"}[m.group(1)]
                cur[field] = m.group(2).strip()
            elif field in ("setting", "palette") and line.strip():
                cur[field] += " " + line.strip()
    return {"summary": " ".join(summary), "characters": chars, "acts": acts}


def scene_num(sid):
    m = re.search(r"(\d+)", sid or "")
    return int(m.group(1)) if m else -1


def act_map(story, scenes):
    """回傳 ({scene_id: act}, 問題清單)。沒被涵蓋的場景歸到前一幕（第一個場景歸到第一幕）。"""
    problems = []
    if not story or not story.get("acts"):
        return {}, problems
    ranges = []
    for a in story["acts"]:
        m = _RANGE_RE.search(a.get("range", ""))
        if not m:
            problems.append(f"幕{a['no']}「{a['title']}」的範圍看不懂：「{a.get('range', '')}」（正確範例：SC001-SC030）")
            continue
        ranges.append((scene_num(m.group(1)), scene_num(m.group(2)), a))
    ranges.sort(key=lambda r: r[0])
    result, uncovered = {}, []
    last = ranges[0][2] if ranges else None
    for s in scenes:
        n = scene_num(s["scene_id"])
        hit = next((a for lo, hi, a in ranges if lo <= n <= hi), None)
        if hit is None:
            uncovered.append(s["scene_id"])
            hit = last
        last = hit
        if hit:
            result[s["scene_id"]] = hit
    if uncovered:
        problems.append(f"{len(uncovered)} 個場景不在任何一幕的範圍內，暫時歸到前一幕：{', '.join(uncovered[:8])}")
    return result, problems


def act_key(act):
    """幕的識別（參考圖資料夾名稱）。只用編號，改標題不影響。"""
    return f"幕{act['no']}"


def act_text_hash(act, chars):
    return text_hash(act.get("title", ""), act.get("setting", ""), act.get("palette", ""),
                     *(c["name"] + c["description"] for c in chars))


def characters_in(text, chars):
    return [c for c in chars if c["name"] and c["name"] in (text or "")]


def load_story(project, scenes=None, quiet=False):
    """讀 story.txt；回傳 (story, {scene_id: act})。沒有 story.txt 時回傳 (None, {})。"""
    story = parse_story(story_path(project))
    if not story:
        return None, {}
    if scenes is None:
        scenes = load_json(project.scenes_json, default={}).get("scenes", [])
    mapping, problems = act_map(story, scenes)
    if problems and not quiet:
        for p in problems:
            print(f"  ⚠ story.txt：{p}")
    return story, mapping


# ---------- 產生 ----------

def _fix_acts(acts, scenes):
    """確保幕依序、連續地涵蓋全部場景。"""
    ids = [s["scene_id"] for s in scenes]
    pos = {sid: i for i, sid in enumerate(ids)}
    clean = []
    for a in acts:
        st = str(a.get("start_scene", "")).upper()
        if st in pos and a.get("title"):
            clean.append(dict(a, _i=pos[st]))
    if not clean:
        raise UserError("Gemini 回傳的分幕不完整，請再執行一次。")
    clean.sort(key=lambda a: a["_i"])
    clean[0]["_i"] = 0
    dedup = []
    for a in clean:
        if dedup and a["_i"] == dedup[-1]["_i"]:
            continue
        dedup.append(a)
    for i, a in enumerate(dedup):
        end_i = dedup[i + 1]["_i"] - 1 if i + 1 < len(dedup) else len(ids) - 1
        a["start_scene"], a["end_scene"] = ids[a["_i"]], ids[end_i]
        a.pop("_i")
        a.setdefault("setting", "")
        a.setdefault("palette", "")
    return dedup


def generate(project):
    from describe import _call, _client
    data = load_json(project.scenes_json, default={})
    scenes = data.get("scenes", [])
    if not scenes:
        raise UserError("還沒有場景清單，請先執行「切分場景」。")
    path = story_path(project)
    if path.exists():
        v = project.snapshot("重新產生內容設定前")
        if v:
            shutil.copy2(path, v / "story.txt")
            print(f"  （舊的內容設定已保存到 history\\{v.name}）")
    cfg = app_settings()["llm"]
    text = "\n".join(f"{s['scene_id']}：{s.get('narration', '')}" for s in scenes)
    print(f"\n正在請 AI 讀完整段內容（{len(scenes)} 個場景），整理分段與角色……")
    import content_types
    _tid, ct, people = content_types.current()
    prompt = PROMPT.format(kind=ct["kind"], characters=ct["characters"], segment=ct["segment"],
                           palette_hint=ct["palette_hint"], people=content_types.people_rule(people), scenes=text)
    result, usage = _call(_client(), cfg["model"], prompt, int(cfg.get("max_retries", 3)))
    if isinstance(result, list):
        result = result[0] if result else {}
    story = {
        "summary": str(result.get("summary", "")).strip(),
        "characters": [{"name": str(c.get("name", "")).strip(), "description": str(c.get("description", "")).strip()}
                       for c in result.get("characters", []) if c.get("name")],
        "acts": _fix_acts(result.get("acts", []), scenes),
    }
    write_story(path, story)

    man = load_json(project.manifest, default={})
    man.setdefault("llm_usage", []).append({"time": time.strftime("%Y-%m-%d %H:%M:%S"), "model": cfg["model"],
                                            "kind": "內容設定", **usage})
    save_json(project.manifest, man)
    project.logger().info("產生內容設定：%d 段、%d 個角色", len(story["acts"]), len(story["characters"]))

    print(f"\n✔ 內容設定完成：{len(story['acts'])} 段、{len(story['characters'])} 個角色")
    for i, a in enumerate(story["acts"], 1):
        print(f"  段{i} {a['title']}（{a['start_scene']}–{a['end_scene']}）")
    for c in story["characters"]:
        print(f"  角色：{c['name']}")
    print(f"  檔案：{path}")
    return story
