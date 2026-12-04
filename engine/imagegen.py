"""階段 B：生圖（樣張、批次生成、取回結果、局部重生、預算控管）。"""
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from common import (STATUS_DONE, STATUS_FAILED, STATUS_PENDING, STATUS_REDO, UserError,
                    aspect_text, channel_dir, channel_settings, confirm, load_json, models_catalog,
                    resolve_style, save_json, style_version, text_hash, video_aspect)
from image_providers import get_provider
from scenes import load_scenes, save_scenes, scene_prompt_hash, sync_from_txt

STATUS_RUNNING = "生成中"
NEED_IMAGE = (STATUS_PENDING, STATUS_REDO, STATUS_FAILED)

DEFAULT_IMG = {"provider": "gemini", "model": "gemini-3.1-flash-lite-image", "aspect_ratio": "16:9",
               "resolution": "1K", "bulk_mode": "batch", "sample_count": 5, "max_references": 3,
               "budget_per_video_twd": 150, "usd_to_twd": 31, "realtime_concurrency": 3,
               "max_retries": 3}


# ---------- 設定與價格 ----------

def img_cfg(channel=None):
    channel = channel or channel_settings()
    cfg = dict(DEFAULT_IMG)
    cfg.update(channel.get("image", {}))
    cfg["aspect_ratio"] = video_aspect(channel)   # 生圖比例一律跟著影片比例
    return cfg


def model_entry(model_id):
    for m in models_catalog().get("image", []):
        if m["id"] == model_id:
            return m
    return {"id": model_id, "provider": "gemini", "label": model_id, "price_usd_per_image": {}}


_LIVE = {}   # fal 即時價格快取：{(模型, 解析度, 比例): (時間, 價格)}


def provider_supports_batch(model_id):
    return model_entry(model_id).get("provider", "gemini") == "gemini"


def price_usd(model_id, mode, resolution, aspect=None):
    """回傳每張價格（美元）；查不到時回傳 None。fal 的模型會即時向 fal 查價（10 分鐘快取）。"""
    e = model_entry(model_id)
    if e.get("live_price"):
        from common import get_api_key
        import image_providers.fal as falmod
        aspect = aspect or video_aspect()
        k = (model_id, resolution, aspect)
        hit = _LIVE.get(k)
        if hit and time.time() - hit[0] < 600:
            return hit[1]
        key = get_api_key(models_catalog().get("image_providers", {}).get("fal", {}).get("api_key_env", "FAL_KEY"))
        price = falmod.live_price(key, model_id, aspect, resolution) if key else None
        _LIVE[k] = (time.time(), price)
        return price
    prices = e.get("price_usd_per_image", {}) or {}
    if mode == "batch" and not provider_supports_batch(model_id):
        mode = "standard"
    return (prices.get(mode, {}) or {}).get(resolution)


def fmt_twd(usd, rate=None):
    from common import fmt_money, money_cfg
    m = money_cfg()
    if usd is None:
        return "未知（官方未列價格）"
    return f"約 {fmt_money(usd, m)}" + ("" if m["currency"] == "USD" else f"（US${usd:.3f}）")


AUTO_CONFIRM = False   # 「自動跑到樣張」時：沒超過預算就不再詢問


IMG_EXT = (".png", ".jpg", ".jpeg", ".webp")
ACT_REFS_DIR = "act_refs"
MAX_ACT_REFS = 2


def channel_references(channel):
    folder = channel_dir() / channel.get("style", {}).get("references_folder", "references")
    return sorted(p for p in folder.glob("*") if p.suffix.lower() in IMG_EXT)


class Ctx:
    """生圖時需要的所有設定：頻道畫風、故事設定（幕、角色）、參考圖。"""

    def __init__(self, project, channel, data, quiet=False):
        import story as story_mod
        self.sm = story_mod
        self.project, self.channel = project, channel
        self.cfg = img_cfg(channel)
        self.story, self.acts = story_mod.load_story(project, data["scenes"], quiet=quiet)
        self.chars = (self.story or {}).get("characters", [])
        self.channel_refs = channel_references(channel)

    def act(self, scene):
        return self.acts.get(scene["scene_id"])

    def act_dir(self, act):
        return self.project.dir / ACT_REFS_DIR / self.sm.act_key(act)

    def act_refs(self, act):
        if not act:
            return []
        d = self.act_dir(act)
        if not d.exists():
            return []
        files = sorted(p for p in d.glob("*") if p.suffix.lower() in IMG_EXT)
        mine = [p for p in files if not p.name.startswith("auto_")]     # 你自己放的優先
        auto = [p for p in files if p.name.startswith("auto_")]
        return (mine + auto)[:MAX_ACT_REFS]

    def refs_for(self, scene):
        """這一幕確認過的圖（最多 2 張）＋ 頻道畫風參考圖，總數不超過 max_references。"""
        limit = int(self.cfg.get("max_references", 3))
        act_r = self.act_refs(self.act(scene))[:limit]
        ch_r = self.channel_refs[: max(0, limit - len(act_r))]
        return act_r, ch_r

    def chars_for(self, scene):
        return self.sm.characters_in(scene.get("image_prompt", "") + scene.get("extra_instruction", ""), self.chars)

    def act_hash(self, scene):
        a = self.act(scene)
        return self.sm.act_text_hash(a, self.chars_for(scene)) if a else ""

    def label(self, scene):
        a = self.act(scene)
        return f"段{a['no']} {a['title']}" if a else ""


def full_prompt(scene, ctx, n_act_refs, n_ch_refs):
    import content_types
    people = content_types.current(ctx.channel)[2]
    st = resolve_style(ctx.channel)
    lines = ["Art style (keep exactly the same across every image of this channel):",
             st.get("style_prompt", "").strip()]
    act = ctx.act(scene)
    if act:
        lines += ["", f"Story setting for this part of the story ({act['title']}):"]
        if act.get("setting"):
            lines.append("Location and environment: " + act["setting"])
        if act.get("palette"):
            lines.append("Colors and lighting for this part: " + act["palette"])
    chars = ctx.chars_for(scene)
    if chars:
        how = {"back": "show them only from behind or at a distance, never their faces",
               "normal": "they may face the viewer; stylized illustration, not a photorealistic portrait",
               "none": "keep any figures tiny and in the distance"}.get(people, "")
        lines += ["", f"Characters in this image (keep their appearance identical in every image; {how}):"]
        lines += [f"- {c['name']}: {c['description']}" for c in chars]
    lines += ["", "Scene description (Traditional Chinese):", scene.get("image_prompt", "").strip()]
    if scene.get("extra_instruction", "").strip():
        lines += ["", "Additional instructions for this image: " + scene["extra_instruction"].strip()]
    if n_act_refs:
        rng = "1" if n_act_refs == 1 else f"1–{n_act_refs}"
        lines += ["", f"Reference image(s) {rng}: approved illustrations from this same part of the story. "
                      "Keep the same environment design, color palette, lighting and character appearance, "
                      "but create a new composition that matches this scene description."]
    if n_ch_refs:
        a = n_act_refs + 1
        b = n_act_refs + n_ch_refs
        rng = str(a) if a == b else f"{a}–{b}"
        lines += ["", f"Reference image(s) {rng}: examples of the channel's art style ONLY. Match only their "
                      "rendering technique, brushwork, softness of light and overall brightness. "
                      "Do NOT copy their colors, subjects, architecture, setting or composition."]
    if st.get("negative_prompt"):
        lines += ["", "Avoid: " + st["negative_prompt"].strip() + "."]
    tail = {"back": "No text, no letters, no watermark, no visible faces.",
            "normal": "No text, no letters, no watermark. No photorealistic portraits of real people.",
            "none": "No text, no letters, no watermark. No people in the foreground."}.get(people)
    lines += ["", f"{aspect_text(video_aspect(ctx.channel))} image. " + tail]
    return "\n".join(lines)


# ---------- 費用紀錄 ----------

def spent_usd(manifest):
    return sum(j.get("cost_usd_est", 0) or 0 for j in manifest.get("image_jobs", []))


def budget_check(project, planned_usd, cfg, what):
    from common import fmt_money, money_cfg
    man = load_json(project.manifest, default={})
    m = money_cfg()
    spent = spent_usd(man)
    print(f"\n  本次：{what}")
    print(f"  本次預估費用：{fmt_twd(planned_usd)}")
    print(f"  這支影片已花費（估算）：約 {fmt_money(spent, m)}　預算上限：{fmt_money(m['budget_usd'], m)}")
    if planned_usd is not None and spent + planned_usd > m["budget_usd"] + 1e-9:
        print(f"  ⚠ 超過預算上限！（合計約 {fmt_money(spent + planned_usd, m)}）")
        if not confirm("  仍要繼續嗎？"):
            raise UserError("已取消（超過預算）。可以按右上角的「影片設定」調高這支影片的預算上限。")
    elif AUTO_CONFIRM:
        return
    elif not confirm("  確定要開始嗎？"):
        raise UserError("已取消。")


def record_job(project, job):
    man = load_json(project.manifest, default={})
    man.setdefault("image_jobs", []).append(job)
    save_json(project.manifest, man)


# ---------- 生成與存檔 ----------

def make_request(scene, ctx, cfg, model=None):
    model = model or cfg["model"]
    act_r, ch_r = ctx.refs_for(scene)
    return {"key": scene["scene_id"], "prompt": full_prompt(scene, ctx, len(act_r), len(ch_r)),
            "references": act_r + ch_r, "aspect_ratio": cfg["aspect_ratio"],
            "resolution": cfg["resolution"], "model": model, "act_hash": ctx.act_hash(scene)}


def save_image(project, scene, result, req, sv):
    project.images_dir.mkdir(exist_ok=True)
    tag = text_hash(req["prompt"], sv, req["model"], req["resolution"])[:8]
    name = f"{scene['scene_id']}_{tag}{result.ext}"
    (project.images_dir / name).write_bytes(result.data)
    scene["image_path"] = f"images/{name}"
    scene["image_hash"] = scene_prompt_hash(scene)
    scene["style_version"] = sv
    scene["act_hash"] = req.get("act_hash", "")
    scene["image_model"] = req["model"]
    scene["image_status"] = STATUS_DONE
    scene.pop("image_error", None)
    return name


def run_realtime(project, data, targets, kind, cfg, ctx, model=None):
    """即時生成多張（同時 2–3 張）。回傳 (成功數, 失敗清單)。"""
    provider = get_provider(model_entry(model or cfg["model"]).get("provider", cfg["provider"]))
    sv = style_version(ctx.channel)
    reqs = {s["scene_id"]: make_request(s, ctx, cfg, model) for s in targets}
    by_id = {s["scene_id"]: s for s in data["scenes"]}
    each = price_usd(model or cfg["model"], "standard", cfg["resolution"])
    ok, failed = 0, []
    n_refs = max((len(r["references"]) for r in reqs.values()), default=0)
    print(f"\n開始即時生成 {len(reqs)} 張（模型：{model or cfg['model']}，每張最多參考圖 {n_refs} 張）")
    workers = max(1, int(cfg.get("realtime_concurrency", 3)))
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(provider.generate, r, int(cfg.get("max_retries", 3))): sid for sid, r in reqs.items()}
        for i, fut in enumerate(as_completed(futs), 1):
            sid = futs[fut]
            try:
                res = fut.result()
            except Exception as e:
                from image_providers.base import ImageResult
                res = ImageResult(False, error=str(e)[:300])
            sc = by_id[sid]
            if res.ok:
                save_image(project, sc, res, reqs[sid], sv)
                ok += 1
                print(f"  [{i}/{len(reqs)}] ✔ {sid}")
            else:
                sc["image_status"] = STATUS_FAILED
                sc["image_error"] = res.error
                failed.append((sid, res.error))
                print(f"  [{i}/{len(reqs)}] ✘ {sid}：{res.error}")
            save_scenes(project, data)
    record_job(project, {
        "time": time.strftime("%Y-%m-%d %H:%M:%S"), "kind": kind, "mode": "standard",
        "model": model or cfg["model"], "resolution": cfg["resolution"],
        "requested": len(reqs), "succeeded": ok, "failed": len(failed),
        "price_each_usd": each, "cost_usd_est": (each or 0) * ok,
        "cost_status": "估算（依官方參考價，實際以 Google 帳單為準）" if each is not None else "官方未列價格",
    })
    return ok, failed


def prepare(project):
    """每個生圖動作前：讀回 scenes.txt、檢查描述與參考圖。"""
    data, warnings = sync_from_txt(project, quiet=True)
    channel = channel_settings()
    cfg = img_cfg(channel)
    entry = model_entry(cfg["model"])
    if entry.get("resolutions") and cfg["resolution"] not in entry["resolutions"]:
        raise UserError(f"模型 {cfg['model']} 不支援 {cfg['resolution']}，請從右側「模型」分頁重新選擇解析度。")
    ctx = Ctx(project, channel, data)
    if not ctx.channel_refs:
        print("  ・沒有風格參考圖，只用文字描述畫風（可以在「④ 圖片」加入 1～3 張參考圖，讓畫風更一致）。")
    if not ctx.story:
        print("  ⚠ 這支影片還沒有內容設定，每張圖不會套用分段與角色設定。")
    return data, ctx, cfg


def mark_style_outdated(data, ctx):
    """頻道畫風、參考圖或故事設定（幕／角色）改過之後，受影響的已完成圖片。"""
    sv = style_version(ctx.channel)
    out = []
    for s in data["scenes"]:
        if s.get("image_status") != STATUS_DONE:
            continue
        if s.get("style_version") and s["style_version"] != sv:
            out.append(s)
        elif s.get("act_hash") and s["act_hash"] != ctx.act_hash(s):
            out.append(s)
    return out


# ---------- 關卡一：樣張 ----------

def pick_samples(scenes, n):
    pool = [s for s in scenes if s.get("image_prompt")]
    if len(pool) <= n:
        return pool
    if n == 1:
        return [pool[len(pool) // 2]]
    step = (len(pool) - 1) / (n - 1)
    return [pool[round(i * step)] for i in range(n)]


def pick_samples_by_act(scenes, n, ctx):
    """每一幕至少挑 1 張；總數大約 n 張（幕比 n 多時，每幕 1 張）。"""
    if not ctx.acts:
        return pick_samples(scenes, n)
    groups = {}
    for s in scenes:
        a = ctx.act(s)
        if a and s.get("image_prompt"):
            groups.setdefault(a["no"], []).append(s)
    k = len(groups)
    if not k:
        return pick_samples(scenes, n)
    base, extra = divmod(max(n, k), k)
    picks = []
    for i, no in enumerate(sorted(groups)):
        cnt = base + (1 if i < extra else 0)
        g = groups[no]
        if cnt == 2 and len(g) > 2:   # 2 張時避開幕的頭尾（轉換處），取 1/3 與 2/3 處
            picks += [g[len(g) // 3], g[(2 * len(g)) // 3]]
        else:
            picks += pick_samples(g, cnt)
    return picks


def samples(project, page=True):
    data, ctx, cfg = prepare(project)
    if not any(s.get("image_prompt") for s in data["scenes"]):
        raise UserError("場景都還沒有畫面描述，請先執行「撰寫畫面描述」或自己填寫。")
    picks = pick_samples_by_act(data["scenes"], int(cfg["sample_count"]), ctx)
    each = price_usd(cfg["model"], "standard", cfg["resolution"])
    print(f"模型：{cfg['model']}　解析度：{cfg['resolution']}")
    for s in picks:
        print(f"  樣張 {s['scene_id']}　{ctx.label(s)}")
    budget_check(project, None if each is None else each * len(picks), cfg,
                 f"即時生成 {len(picks)} 張樣張")
    ok, failed = run_realtime(project, data, picks, "樣張", cfg, ctx)
    if not page:   # 圖形介面：結果直接顯示在「④ 圖片」頁
        man = load_json(project.manifest, default={})
        man["samples"] = {"ids": [s["scene_id"] for s in picks], "time": time.strftime("%Y-%m-%d %H:%M:%S"),
                          "model": cfg["model"], "style_version": style_version(ctx.channel)}
        save_json(project.manifest, man)
        print(f"\n✔ 樣張完成 {ok} 張" + (f"，失敗 {len(failed)} 張" if failed else "") + "。請在畫面上檢查畫風。")
        return
    return gate1_page(project, data, ctx, cfg, picks)


def approve_samples(project):
    """圖形介面按「畫風 OK」：把樣張設為各幕參考圖，記錄關卡一通過。"""
    data, ctx, cfg = prepare(project)
    man = load_json(project.manifest, default={})
    ids = (man.get("samples") or {}).get("ids", [])
    picks = [s for s in data["scenes"] if s["scene_id"] in ids]
    saved = save_anchors(project, data, ctx, picks) if ctx.acts else []
    man = load_json(project.manifest, default={})
    man["gate1"] = {"approved": True, "time": time.strftime("%Y-%m-%d %H:%M:%S"),
                    "model": cfg["model"], "style_version": style_version(ctx.channel)}
    save_json(project.manifest, man)
    return saved


def compare_models(project, page=True):
    data, ctx, cfg = prepare(project)
    models = models_catalog().get("compare_models", [])[:3]
    picks = pick_samples_by_act(data["scenes"], 2, ctx)[:3]
    if not picks:
        raise UserError("場景都還沒有畫面描述。")
    total = 0
    for m in models:
        p = price_usd(m, "standard", "1K")
        total += (p or 0) * len(picks)
    print(f"比較模型：{', '.join(models)}，每個模型生成 {len(picks)} 張（{', '.join(s['scene_id'] for s in picks)}），一律 1K")
    budget_check(project, total, cfg, f"模型比較，共 {len(models) * len(picks)} 張")

    out_dir = project.images_dir / "compare"
    out_dir.mkdir(parents=True, exist_ok=True)
    results = []
    for m in models:
        try:
            provider = get_provider(model_entry(m).get("provider", "gemini"))
        except UserError as e:
            print(f"  ✘ {m}：{e}")
            continue
        ok = 0
        for s in picks:
            req = make_request(s, ctx, dict(cfg, resolution="1K"), m)
            res = provider.generate(req, int(cfg.get("max_retries", 3)))
            if res.ok:
                name = f"{m}_{s['scene_id']}{res.ext}"
                (out_dir / name).write_bytes(res.data)
                results.append({"model": m, "scene": s, "file": f"images/compare/{name}"})
                ok += 1
                print(f"  ✔ {m} {s['scene_id']}")
            else:
                results.append({"model": m, "scene": s, "file": None, "error": res.error})
                print(f"  ✘ {m} {s['scene_id']}：{res.error}")
        p = price_usd(m, "standard", "1K")
        record_job(project, {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "kind": "模型比較",
                             "mode": "standard", "model": m, "resolution": "1K",
                             "requested": len(picks), "succeeded": ok, "failed": len(picks) - ok,
                             "price_each_usd": p, "cost_usd_est": (p or 0) * ok,
                             "cost_status": "估算（依官方參考價）"})
    if not page:
        man = load_json(project.manifest, default={})
        man["compare"] = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "models": models,
                          "results": [{"model": r["model"], "scene_id": r["scene"]["scene_id"], "file": r["file"],
                                       "error": r.get("error", "")} for r in results]}
        save_json(project.manifest, man)
        print("\n✔ 比較圖完成，請在畫面上選擇要用的模型。")
        return
    import review
    choice = review.compare_page(project, results, models, cfg)
    if choice and choice.get("model"):
        from common import save_channel_settings
        ch = channel_settings()
        ch.setdefault("image", {})["model"] = choice["model"]
        entry = model_entry(choice["model"])
        if entry.get("resolutions") and ch["image"].get("resolution") not in entry["resolutions"]:
            ch["image"]["resolution"] = entry["resolutions"][0]
        save_channel_settings(ch)
        print(f"\n✔ 已改用圖片模型：{choice['model']}")
        print("  建議再生成一次樣張，確認這個模型的畫風後再生成全部。")


def cost_summary(data, cfg):
    rate = cfg["usd_to_twd"]
    need = [s for s in data["scenes"] if s.get("image_status") in NEED_IMAGE and s.get("image_prompt")]
    mode = "batch" if cfg.get("bulk_mode") == "batch" and provider_supports_batch(cfg["model"]) else "standard"
    each = price_usd(cfg["model"], mode, cfg["resolution"])
    redo_each = price_usd(cfg["model"], "standard", cfg["resolution"])
    remain = None if each is None else each * len(need)
    redo = None if redo_each is None else redo_each * round(len(data["scenes"]) * 0.4)
    return {"remaining_count": len(need), "remaining_usd": remain, "redo_usd": redo,
            "mode": mode, "each_usd": each, "rate": rate}


def save_anchors(project, data, ctx, picks):
    """確認的樣張 → 該幕的參考圖（act_refs\\幕N\\auto_SCxxx）。你自己放進去的圖不會被刪。"""
    import shutil
    by_id = {s["scene_id"]: s for s in data["scenes"]}
    per_act = {}
    for p in picks:
        s = by_id.get(p["scene_id"])
        a = ctx.act(s) if s else None
        if a and s.get("image_status") == STATUS_DONE and s.get("image_path"):
            per_act.setdefault(a["no"], (a, []))[1].append(s)
    saved = []
    for no, (a, ss) in sorted(per_act.items()):
        d = ctx.act_dir(a)
        d.mkdir(parents=True, exist_ok=True)
        for old in d.glob("auto_*"):
            old.unlink()
        for s in ss[:MAX_ACT_REFS]:
            src = project.dir / s["image_path"]
            shutil.copy2(src, d / f"auto_{s['scene_id']}{src.suffix}")
            saved.append(f"幕{no}←{s['scene_id']}")
    return saved


def gate1_page(project, data, ctx, cfg, picks):
    import review
    man = load_json(project.manifest, default={})
    summary = cost_summary(data, cfg)
    sample_cost = sum(j.get("cost_usd_est", 0) for j in man.get("image_jobs", []) if j.get("kind") == "樣張")
    labels = {s["scene_id"]: ctx.label(s) for s in data["scenes"]}
    answer = review.gate1_page(project, data, picks, cfg, summary, sample_cost, labels, bool(ctx.acts))
    if answer and answer.get("approve"):
        saved = save_anchors(project, data, ctx, picks) if ctx.acts else []
        man = load_json(project.manifest, default={})
        man["gate1"] = {"approved": True, "time": time.strftime("%Y-%m-%d %H:%M:%S"),
                        "model": cfg["model"], "style_version": style_version(ctx.channel)}
        save_json(project.manifest, man)
        print("\n✔ 樣張已確認。")
        if saved:
            print(f"  已設為各幕的參考圖：{'、'.join(saved)}（在專案的 act_refs 資料夾，可自行增減）")
    else:
        print("\n已記錄：樣張尚未確認。可以修改畫面描述或插畫風格後，再生成一次樣張。")


# ---------- 批次生成 ----------

def bulk(project):
    data, ctx, cfg = prepare(project)
    man = load_json(project.manifest, default={})
    g1 = man.get("gate1") or {}
    sv = style_version(ctx.channel)
    if not g1.get("approved"):
        print("⚠ 還沒有確認樣張。建議先在「④ 圖片」生成樣張，確認畫風與費用。")
        if not confirm("仍要直接批次生成嗎？"):
            return
    elif g1.get("model") != cfg["model"] or g1.get("style_version") != sv:
        print("⚠ 確認樣張後，圖片模型或風格設定已經改變。")
        if not confirm("仍要用目前設定批次生成嗎？"):
            return

    pending_jobs = [j for j in man.get("image_jobs", []) if j.get("mode") == "batch" and j.get("status") == "pending"]
    if pending_jobs:
        print(f"⚠ 目前有 {len(pending_jobs)} 個批次工作還沒取回，請先按「取回批次結果」。")
        return

    targets = [s for s in data["scenes"] if s.get("image_status") in NEED_IMAGE and s.get("image_prompt")]
    no_prompt = [s["scene_id"] for s in data["scenes"] if not s.get("image_prompt")]
    if no_prompt:
        print(f"  ⚠ 有 {len(no_prompt)} 個場景沒有畫面描述，會略過：{', '.join(no_prompt[:8])}")
    outdated = mark_style_outdated(data, ctx)
    if outdated:
        print(f"  插畫風格、參考圖或內容設定已修改，有 {len(outdated)} 張圖片是用舊設定生成的："
              f"{', '.join(s['scene_id'] for s in outdated[:10])}{' …' if len(outdated) > 10 else ''}")
        if confirm("  要把這些圖片一起重生嗎？"):
            targets += outdated
    from common import own_images
    own = own_images(project)
    skipped = [s["scene_id"] for s in targets if s["scene_id"].upper() in own]
    if skipped:
        targets = [s for s in targets if s["scene_id"].upper() not in own]
        print(f"  {len(skipped)} 個場景用你自己的圖片，不生成：{', '.join(skipped[:10])}{' …' if len(skipped) > 10 else ''}")
    if not targets:
        print("所有場景都已經有圖片了。要重生特定場景，請在分鏡牆勾選後按「重生」。")
        return

    mode = "batch" if cfg.get("bulk_mode") == "batch" and provider_supports_batch(cfg["model"]) else "standard"
    each = price_usd(cfg["model"], mode, cfg["resolution"])
    what = f"{'批次（較慢，最長可能 24 小時）' if mode == 'batch' else '即時'}生成 {len(targets)} 張"
    budget_check(project, None if each is None else each * len(targets), cfg, what)

    if mode == "standard":
        ok, failed = run_realtime(project, data, targets, "批次（即時模式）", cfg, ctx)
        print(f"\n✔ 完成 {ok} 張，失敗 {len(failed)} 張。請在分鏡牆檢查，不滿意的勾選後重生。")
        return

    provider = get_provider(model_entry(cfg["model"]).get("provider", cfg["provider"]))
    if not provider.supports_batch:
        raise UserError("這個圖片服務不支援批次生成，請在「④ 圖片」把生成方式改成「即時」。")
    reqs = [make_request(s, ctx, cfg) for s in targets]
    print("\n正在送出批次工作……")
    job_id = provider.submit_batch(reqs, display_name=f"{project.name[:40]}_{time.strftime('%m%d%H%M')}")
    record_job(project, {
        "time": time.strftime("%Y-%m-%d %H:%M:%S"), "kind": "批次", "mode": "batch", "id": job_id,
        "status": "pending", "model": cfg["model"], "resolution": cfg["resolution"],
        "provider": model_entry(cfg["model"]).get("provider", cfg["provider"]),
        "requested": len(reqs), "price_each_usd": each, "cost_usd_est": 0,
        "style_version": sv,
        "scenes": {r["key"]: {"prompt_hash": scene_prompt_hash(s), "full_prompt": r["prompt"],
                              "act_hash": r["act_hash"]}
                   for r, s in zip(reqs, targets)},
    })
    for s in targets:
        s["image_status"] = STATUS_RUNNING
    save_scenes(project, data)
    print(f"\n✔ 已送出批次工作（{len(reqs)} 張）。")
    print("  Google 通常幾十分鐘到幾小時完成，最長 24 小時。可以關掉工具去忙別的。")
    print("  之後回到「④ 圖片」按「取回批次結果」即可。")


def fetch(project):
    data = load_scenes(project)
    man = load_json(project.manifest, default={})
    jobs = [j for j in man.get("image_jobs", []) if j.get("mode") == "batch" and j.get("status") == "pending"]
    if not jobs:
        print("目前沒有等待中的批次工作。")
        return
    by_id = {s["scene_id"]: s for s in data["scenes"]}
    for job in jobs:
        provider = get_provider(job.get("provider", "gemini"))
        state, done, success = provider.batch_state(job["id"])
        print(f"批次工作（{job['time']}，{job['requested']} 張）：{state}")
        if not done:
            continue
        results = provider.fetch_batch(job["id"]) if success else {}
        ok = 0
        for key, info in job.get("scenes", {}).items():
            sc = by_id.get(key)
            if sc is None:
                continue
            res = results.get(key)
            if res is not None and res.ok:
                req = {"prompt": info["full_prompt"], "model": job["model"], "resolution": job["resolution"],
                       "act_hash": info.get("act_hash", "")}
                edited = scene_prompt_hash(sc) != info["prompt_hash"]
                save_image(project, sc, res, req, job.get("style_version", ""))
                if edited:   # 送出後你又改了描述 → 圖片先放著，但標記需重生
                    sc["image_hash"] = info["prompt_hash"]
                    sc["image_status"] = STATUS_REDO
                ok += 1
            else:
                sc["image_status"] = STATUS_FAILED
                sc["image_error"] = res.error if res is not None else f"批次工作{state}"
        job["status"] = "done" if success else "failed"
        job["succeeded"] = ok
        job["failed"] = job["requested"] - ok
        job["cost_usd_est"] = (job.get("price_each_usd") or 0) * ok
        job["cost_status"] = "估算（依官方參考價，實際以 Google 帳單為準）"
        save_json(project.manifest, man)
        save_scenes(project, data)
        print(f"  ✔ 取回 {ok} 張，失敗 {job['requested'] - ok} 張")
    still = [s for s in data["scenes"] if s.get("image_status") == STATUS_RUNNING]
    if still and all(j.get("status") != "pending" for j in man.get("image_jobs", [])):
        for s in still:
            s["image_status"] = STATUS_FAILED
        save_scenes(project, data)


# ---------- 關卡二：總覽與局部重生 ----------

def regenerate(project, ids):
    data, ctx, cfg = prepare(project)
    by_id = {s["scene_id"]: s for s in data["scenes"]}
    targets = [by_id[i] for i in ids if i in by_id and by_id[i].get("image_prompt")]
    if not targets:
        print("沒有要重生的場景。")
        return
    each = price_usd(cfg["model"], "standard", cfg["resolution"])
    budget_check(project, None if each is None else each * len(targets), cfg,
                 f"即時重生 {len(targets)} 張：{', '.join(s['scene_id'] for s in targets)}")
    ok, failed = run_realtime(project, data, targets, "重生", cfg, ctx)
    print(f"\n✔ 重生完成 {ok} 張，失敗 {len(failed)} 張。")


def overview(project):
    import review
    data, ctx, cfg = prepare(project)
    while True:
        man = load_json(project.manifest, default={})
        summary = cost_summary(data, cfg)
        labels = {s["scene_id"]: ctx.label(s) for s in data["scenes"]}
        answer = review.overview_page(project, data, cfg, summary, spent_usd(man),
                                      [s["scene_id"] for s in mark_style_outdated(data, ctx)], labels)
        if not answer:
            return
        ids = answer.get("redo") or []
        if answer.get("approve") and not ids:
            man = load_json(project.manifest, default={})
            man["gate2"] = {"approved": True, "time": time.strftime("%Y-%m-%d %H:%M:%S")}
            save_json(project.manifest, man)
            print("\n✔ 圖片總覽已確認。下一步：「合成影片」。")
            return
        if ids:
            regenerate(project, ids)
            data, ctx, cfg = prepare(project)
            if not confirm("要再打開圖片總覽檢查嗎？"):
                return
        else:
            return
