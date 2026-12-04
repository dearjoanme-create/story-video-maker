"""步驟 4：用 Google 官方 Gemini 文字模型撰寫每個場景的畫面描述（繁體中文、可再修改）。"""
import json
import time

from common import (UserError, app_settings, channel_settings, get_api_key, load_json,
                    models_catalog, save_json)
from scenes import load_scenes, save_scenes, scene_prompt_hash, sync_from_txt

INSTRUCTION = """你是一支 YouTube 影片的美術指導。影片內容是{kind}，每個場景要配一張插畫。

【整體內容】
{summary}

【角色】（畫面裡出現時，請直接使用這些名稱，系統會自動補上外觀）
{characters}

請依照每個場景的旁白與所屬的段落，撰寫該場景的「畫面描述」，用來生成插畫。

規則：
1. 使用繁體中文，每個場景 2–4 行短句，描述構圖、主體、環境與光線。
2. 畫面要符合該場景所屬那一段的地點、環境與配色。
3. {picture}。
4. {people}角色出現時寫出角色名稱（如「主角」）。
5. 畫面氣氛：{mood}。
6. 同一段的相鄰場景要有連貫感（同一個房間、同一個地方），但構圖與視角要有變化。
7. 不要在畫面中出現文字、招牌、字母。
8. 不需要寫畫風與解析度（系統會自動加上畫風）。

前面的場景（供保持連貫，不需重寫；有描述的附描述，還沒寫的附旁白）：
{previous}

請為下列場景撰寫畫面描述：
{batch}

只輸出 JSON 陣列，格式：[{{"scene_id": "SC001", "image_prompt": "第一行\\n第二行"}}]"""

FALLBACK_WORLD = "（尚未產生內容設定）視覺世界：{world}"


def _client():
    key = get_api_key()
    if not key:
        raise UserError(
            "尚未設定 Gemini API 金鑰。\n"
            "  請在畫面上用右上角「設定」。\n"
            "  （沒有金鑰也可以自己在 scenes.txt 填寫畫面描述。）"
        )
    try:
        from google import genai
    except ImportError:
        raise UserError("找不到 google-genai 套件。請重新執行 install.bat。")
    return genai.Client(api_key=key)


_THINK = {"mode": "level"}   # 寫描述不需要深度思考：先用「低思考」，模型不支援時自動退回預設


def _gen_config(types):
    kw = {"response_mime_type": "application/json", "temperature": 0.8}
    mode = _THINK["mode"]
    try:
        if mode == "level":
            kw["thinking_config"] = types.ThinkingConfig(thinking_level="low")
        elif mode == "budget":
            kw["thinking_config"] = types.ThinkingConfig(thinking_budget=512)
    except Exception:            # 舊版套件沒有這個參數
        _THINK["mode"] = "budget" if mode == "level" else "none"
        return _gen_config(types)
    return types.GenerateContentConfig(**kw)


def _call(client, model, prompt, retries):
    from google.genai import types
    last = None
    for attempt in range(1, retries + 1):
        try:
            resp = client.models.generate_content(
                model=model,
                contents=prompt,
                config=_gen_config(types),
            )
            text = (resp.text or "").strip()
            items = json.loads(text)
            if isinstance(items, dict):
                items = items.get("scenes") or [items]
            usage = getattr(resp, "usage_metadata", None)
            u = {
                "input_tokens": getattr(usage, "prompt_token_count", None) if usage else None,
                "output_tokens": getattr(usage, "candidates_token_count", None) if usage else None,
                "total_tokens": getattr(usage, "total_token_count", None) if usage else None,
            }
            return items, u
        except json.JSONDecodeError as e:
            last = f"模型回傳的格式不正確（{e}）"
        except Exception as e:
            msg = str(e)
            if "thinking" in msg.lower() and _THINK["mode"] != "none":
                _THINK["mode"] = {"level": "budget", "budget": "none"}[_THINK["mode"]]
                continue
            if "API key" in msg or "API_KEY" in msg or "401" in msg or "403" in msg:
                raise UserError(f"API 金鑰無效或沒有權限：{msg[:200]}\n  請重新設定 API 金鑰。")
            if "404" in msg or "not found" in msg.lower():
                raise UserError(f"找不到模型「{model}」。請到右側「模型」分頁改選其他型號。\n  {msg[:200]}")
            last = msg[:300]
        wait = 5 * attempt
        print(f"    第 {attempt} 次失敗：{last}；{wait} 秒後重試……")
        time.sleep(wait)
    raise UserError(f"撰寫畫面描述失敗（已重試 {retries} 次）：{last}")


def describe(project, overwrite=False):
    log = project.logger()
    # 先讀回使用者可能已修改的 scenes.txt，避免覆蓋手動內容
    sync_from_txt(project, quiet=True)
    data = load_scenes(project)
    scenes = data["scenes"]

    targets = [s for s in scenes if overwrite or not s.get("image_prompt", "").strip()]
    if not targets:
        print("所有場景都已經有畫面描述。若要全部重寫，請按「全部重寫」。")
        return

    cfg = dict(app_settings()["llm"])
    entry = next((m for m in models_catalog().get("llm", []) if m["id"] == cfg["model"]), {})
    cfg["price_usd_per_1m_input_tokens"] = entry.get("price_usd_per_1m_input_tokens")
    cfg["price_usd_per_1m_output_tokens"] = entry.get("price_usd_per_1m_output_tokens")
    ch = channel_settings()
    client = _client()
    per = max(1, int(cfg.get("scenes_per_request", 15)))
    retries = int(cfg.get("max_retries", 3))
    by_id = {s["scene_id"]: s for s in scenes}
    total_usage = {"input_tokens": 0, "output_tokens": 0}

    import story as story_mod
    story, acts = story_mod.load_story(project, scenes, quiet=True)
    if not story:
        print("這支影片還沒有內容設定，先自動產生（AI 會讀完整段內容、分段、整理角色）。")
        story_mod.generate(project)
        story, acts = story_mod.load_story(project, scenes)
    else:
        story, acts = story_mod.load_story(project, scenes)
    import content_types
    _tid, ctype, people = content_types.current(ch)
    chars = story.get("characters", [])
    char_text = "\n".join(f"・{c['name']}：{c['description']}" for c in chars) or "（無固定角色）"

    def act_label(s):
        a = acts.get(s["scene_id"])
        return f"段{a['no']}「{a['title']}」" if a else "（未分段）"

    batches = [targets[i:i + per] for i in range(0, len(targets), per)]
    workers = max(1, min(int(cfg.get("parallel_requests", 3)), len(batches)))
    print(f"\n使用模型：{cfg['model']}，要撰寫 {len(targets)} 個場景，分 {len(batches)} 批"
          f"（同時送出 {workers} 批）")
    had_prompt = {s["scene_id"] for s in scenes if s.get("image_prompt", "").strip()} - {t["scene_id"] for t in targets}

    def build(batch):
        first_idx = scenes.index(batch[0])
        prev_lines = []
        for s in scenes[max(0, first_idx - 3):first_idx]:
            if s["scene_id"] in had_prompt:
                prev_lines.append(f"{s['scene_id']}（{act_label(s)}）畫面：{s['image_prompt']}")
            else:
                prev_lines.append(f"{s['scene_id']}（{act_label(s)}）旁白：{s['narration']}")
        used = []
        for s in batch:
            a = acts.get(s["scene_id"])
            if a and a not in used:
                used.append(a)
        act_text = "\n".join(f"段{a['no']}「{a['title']}」　環境：{a['setting']}　配色與光線：{a['palette']}"
                             for a in used)
        return INSTRUCTION.format(
            kind=ctype["kind"], picture=ctype["picture"], mood=ctype["mood"],
            people=content_types.people_rule(people),
            summary=story.get("summary", "") or FALLBACK_WORLD.format(world=ch.get("style", {}).get("world_notes", "")),
            characters=char_text,
            previous="\n".join(prev_lines) or "（無）",
            batch="【這批場景所屬的段落】\n" + act_text + "\n\n" + "\n".join(
                f"{s['scene_id']}（{act_label(s)}，{s['end_time']-s['start_time']:.0f} 秒）旁白：{s['narration']}"
                for s in batch),
        )

    import threading
    from concurrent.futures import ThreadPoolExecutor, as_completed
    lock = threading.Lock()

    def run(batch):
        print(f"  撰寫 {batch[0]['scene_id']} – {batch[-1]['scene_id']} ……")
        return batch, _call(client, cfg["model"], build(batch), retries)

    done_n = 0
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(run, b) for b in batches]
        for fut in as_completed(futs):
            batch, (items, usage) = fut.result()
            with lock:
                for it in items:
                    sid = str(it.get("scene_id", "")).upper()
                    text = str(it.get("image_prompt", "")).strip()
                    if sid in by_id and text and by_id[sid] in batch:
                        by_id[sid]["image_prompt"] = text
                        by_id[sid]["prompt_hash"] = scene_prompt_hash(by_id[sid])
                missing = [s["scene_id"] for s in batch if not s.get("image_prompt")]
                done_n += 1
                print(f"  ✔ 完成 {batch[0]['scene_id']} – {batch[-1]['scene_id']}（{done_n}/{len(batches)}）")
                if missing:
                    print(f"    ⚠ 這批有 {len(missing)} 個沒有拿到描述：{', '.join(missing)}（可以再執行一次補齊）")
                for k in total_usage:
                    total_usage[k] += usage.get(k) or 0
                save_scenes(project, data)   # 每批都存檔，中斷也不會白費

    man = load_json(project.manifest, default={})
    man.setdefault("llm_usage", []).append({
        "time": time.strftime("%Y-%m-%d %H:%M:%S"),
        "model": cfg["model"],
        "scenes": len(targets),
        **total_usage,
        "cost_status": "未核對價格（只記錄用量）" if cfg.get("price_usd_per_1m_input_tokens") is None else "估算",
    })
    if cfg.get("price_usd_per_1m_input_tokens") is not None:
        usd = (total_usage["input_tokens"] * cfg["price_usd_per_1m_input_tokens"]
               + total_usage["output_tokens"] * (cfg.get("price_usd_per_1m_output_tokens") or 0)) / 1e6
        man["llm_usage"][-1]["estimated_usd"] = round(usd, 5)
        print(f"  估算費用：約 US${usd:.4f}")
    save_json(project.manifest, man)
    log.info("撰寫畫面描述：%d 個，用量 %s", len(targets), total_usage)
    print(f"\n✔ 畫面描述完成（輸入 {total_usage['input_tokens']} / 輸出 {total_usage['output_tokens']} tokens）")
    print(f"  請打開 scenes.txt 檢查與修改：{project.scenes_txt}")
