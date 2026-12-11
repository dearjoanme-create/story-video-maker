"""上架資料：AI 依稿件想 6 個標題、6 組首圖大字、說明欄、標籤，章節時間自動接在說明欄後面。

結果存在影片資料夾 youtube\\publish.json：
{"titles": [...], "description": "...", "tags": [...], "chapters": [...],
 "final": {"title": "...", "description": "...", "tags": [...]}}   ← 你在審核畫面選好、改好的版本
首圖（3 張畫面）由 youtube.py 產生，大字可以從 hooks 挑一個換上去。
"""
import time

from common import UserError, app_settings, load_json, save_json

N_TITLES = 6
N_HOOKS = 6

PROMPT = """你是 YouTube 知識頻道的上架編輯。以下是一支{kind}影片的完整旁白稿（繁體中文），請幫它準備上架資料。

【影片章節】
{chapters}

【旁白稿】
{script}

請輸出 JSON：
{{"titles": ["標題1", ...剛好 {n} 個],
  "hooks": ["首圖大字1", ...剛好 {n} 個],
  "description": "說明欄（繁體中文，3–6 句：開頭一句點出影片最有趣的問題，接著說這支影片會帶觀眾知道什麼；不要列章節、不要放網址、不要放 hashtag）",
  "hashtags": ["#標籤", ...3 個],
  "tags": ["關鍵字", ...15–25 個，中文為主，可以有少數英文]}}
標題規則：
- {n} 個標題角度要明顯不同（例如：提問型、反差型、數字型、故事型、結論型）
- 每個 15–32 個字，口語、讓人好奇想點，但不能誇大不實、不用「震驚」「必看」這類字，不堆驚嘆號
- 內容要忠於旁白稿，不要編造稿子沒有的事實或數字
首圖大字（印在縮圖上的字）規則：
- {n} 個角度不同，每個 4–12 個字，一眼看懂、有反差或懸念（例如「最貴的地產？」「免費到天價」）
- 可以用「/」表示換行，最多兩行；不要跟標題一模一樣"""


def path(project):
    from youtube import out_dir
    return out_dir(project) / "publish.json"


def load(project):
    p = path(project)
    return load_json(p, default={}) if p.exists() else {}


def chapters_of(project):
    return load_json(project.dir / "tts" / "chapters.json", default=[]) if (project.dir / "tts" / "chapters.json").exists() else []


def full_description(desc, chapters, hashtags):
    from kaggle_tts import chapters_text
    parts = [desc.strip()]
    if len(chapters) >= 3:        # YouTube 至少 3 個章節、第一個 00:00 才會顯示章節
        parts.append("章節\n" + chapters_text(chapters))
    if hashtags:
        parts.append(" ".join(h if h.startswith("#") else "#" + h for h in hashtags))
    return "\n\n".join(p for p in parts if p)


def generate(project):
    import content_types
    from describe import _call, _client
    from kaggle_tts import script_path, HEAD
    sp = script_path(project)
    if sp.exists():
        script = "\n".join(l for l in sp.read_text(encoding="utf-8").splitlines() if l.strip() and not HEAD.match(l))
    else:
        tr = load_json(project.transcript, default={})
        script = "".join(s.get("text", "") for s in tr.get("sentences", []))
    if not script.strip():
        raise UserError("找不到稿件或字幕，沒辦法寫上架資料。")
    chapters = chapters_of(project)
    _tid, ct, _people = content_types.current()
    prompt = PROMPT.format(kind=ct["kind"], n=N_TITLES, script=script[:20000],
                           chapters="\n".join(c["title"] for c in chapters) or "（沒有章節）")
    cfg = app_settings()["llm"]
    print(f"  請 AI 寫標題、說明欄、標籤（{cfg['model']}）……")
    r, titles, usage = {}, [], {}
    for attempt in range(2):
        res, usage = _call(_client(), cfg["model"], prompt, int(cfg.get("max_retries", 3)))
        items = res if isinstance(res, list) else [res]
        r = next((x for x in items if isinstance(x, dict) and x.get("titles")), {})
        titles = [str(t).strip() for t in (r.get("titles") or []) if str(t).strip()][:N_TITLES]
        if titles:
            break
        print("  ⚠ AI 回傳的格式不完整，再問一次……")
    if not titles:
        raise UserError("AI 回傳的內容不完整，請再執行一次。")
    hooks = [str(t).strip() for t in (r.get("hooks") or []) if str(t).strip()][:N_HOOKS]
    tags = [str(t).strip().lstrip("#") for t in (r.get("tags") or []) if str(t).strip()]
    hashtags = [str(t).strip() for t in (r.get("hashtags") or []) if str(t).strip()][:3]
    desc = full_description(str(r.get("description", "")), chapters, hashtags)
    data = {"titles": titles, "hooks": hooks, "description": desc, "tags": tags, "chapters": chapters,
            "final": {"title": titles[0], "description": desc, "tags": tags}}
    old = load(project)
    if old.get("final", {}).get("edited"):
        data["final"] = old["final"]
    save_json(path(project), data)
    man = load_json(project.manifest, default={})
    man.setdefault("llm_usage", []).append({"time": time.strftime("%Y-%m-%d %H:%M:%S"), "model": cfg["model"],
                                            "kind": "上架文案", **usage})
    save_json(project.manifest, man)
    print(f"  ✔ 標題 {len(titles)} 個、首圖大字 {len(hooks)} 個、標籤 {len(tags)} 個" + (f"、章節 {len(chapters)} 個" if chapters else ""))
    return data


def pick_hook(project, index):
    data = load(project)
    hooks = data.get("hooks") or []
    if not 0 <= index < len(hooks):
        raise UserError("沒有這個選項。")
    data["hook_pick"] = index
    save_json(path(project), data)
    return {"hook_pick": index, "hook": hooks[index]}


def reject(project, reason):
    data = load(project)
    if not data:
        raise UserError("還沒有上架資料。")
    data["rejected"] = {"reason": (reason or "").strip(), "time": time.strftime("%Y-%m-%d %H:%M")}
    save_json(path(project), data)
    project.logger().info("上架退回：%s", reason)
    return data["rejected"]


def save_final(project, title, description, tags):
    data = load(project)
    if not data:
        raise UserError("還沒有上架資料。")
    if isinstance(tags, str):
        tags = [t.strip().lstrip("#") for t in tags.replace("，", ",").split(",") if t.strip()]
    title = (title or "").strip()
    if len(title) > 100:
        raise UserError(f"YouTube 標題最多 100 個字，目前 {len(title)} 個字。")
    if len(description or "") > 5000:
        raise UserError("YouTube 說明欄最多 5000 個字。")
    if len(",".join(tags)) > 500:
        raise UserError("YouTube 標籤合計最多 500 個字元，請刪掉一些。")
    data["final"] = {"title": title, "description": description or "", "tags": tags, "edited": True,
                     "saved_at": time.strftime("%Y-%m-%d %H:%M:%S")}
    data.pop("rejected", None)
    save_json(path(project), data)
    from youtube import out_dir
    od = out_dir(project)
    (od / "上架資料.txt").write_text(
        f"【標題】\n{title}\n\n【說明欄】\n{description}\n\n【標籤】\n{', '.join(tags)}\n", encoding="utf-8")
    return data["final"]
