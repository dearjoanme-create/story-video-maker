"""AI 配音（Kaggle 免費 GPU）：貼上稿件 → 送到 Kaggle 用 Qwen3-TTS 念 → 自動取回音檔、字幕、章節時間。

・稿件裡單獨一行的【標題】不念，記成章節（例如【第一章｜……】）。
・讀音修正表只改送進配音模型的文字，字幕照原稿。
・聲音用「參考音＋參考音念的文字」複製，每一篇聲音都一樣。
・同一時間 Kaggle 只能跑一個 GPU 工作：Kaggle 網頁上開著的 GPU 筆記本要先停掉。
設定存在 app.json 的 "tts" 區塊；Kaggle 金鑰加密存在系統金鑰管理（KAGGLE_KEY）。
"""
import base64
import json
import re
import shutil
import time
import zlib
from pathlib import Path

from common import (DEFAULTS_DIR, SETTINGS_DIR, UserError, app_settings, get_api_key, load_json, save_app_settings,
                    save_json, text_hash)

KEY_ENV = "KAGGLE_KEY"
VOICES_DIR = SETTINGS_DIR / "voices"
KERNEL_TITLE = "SVM TTS Narration"
KERNEL_SLUG = "svm-tts-narration"
POLL_SEC = 30

DEFAULT_TTS = {
    "kaggle_user": "",
    "ref_audio": "",            # VOICES_DIR 裡的檔名
    "ref_text": "",
    "speed": 1.2,
    "reading_fix": "企=器\n點 com= dot com\n.com= dot com",
    "pause_sentence": 0.25,
    "pause_paragraph": 0.6,
    "pause_chapter": 1.0,
    "to_simplified": True,
    "model": "Qwen/Qwen3-TTS-12Hz-1.7B-Base",
}

HEAD = re.compile(r"^\s*[【\[]\s*(.+?)\s*[】\]]\s*$")


# ---------- 設定 ----------

def cfg():
    return {**DEFAULT_TTS, **(app_settings().get("tts") or {})}


def save_cfg(values):
    app = load_json(SETTINGS_DIR / "app.json", default={})
    t = {**(app.get("tts") or {})}
    for k in DEFAULT_TTS:
        if k in values:
            t[k] = values[k]
    if "speed" in t:
        t["speed"] = max(0.7, min(1.6, float(t["speed"])))
    app["tts"] = t
    save_app_settings(app)
    return cfg()


def set_voice(path, ref_text):
    """選定參考音：複製到設定資料夾的 voices。"""
    src = Path(path)
    if not src.exists():
        raise UserError(f"找不到這個檔案：{src}")
    if src.suffix.lower() not in (".wav", ".flac", ".mp3", ".m4a"):
        raise UserError("參考音請用 WAV、FLAC、MP3 或 M4A。")
    VOICES_DIR.mkdir(parents=True, exist_ok=True)
    dst = VOICES_DIR / src.name
    if src.resolve() != dst.resolve():
        shutil.copy2(src, dst)
    return save_cfg({"ref_audio": dst.name, "ref_text": (ref_text or "").strip()})


def parse_kaggle_json(path):
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        return str(d["username"]).strip(), str(d["key"]).strip()
    except Exception:
        raise UserError("這不是 Kaggle 的 kaggle.json（裡面要有 username 和 key）。")


def status():
    """設定畫面用：目前設定好了哪些。"""
    c = cfg()
    key = get_api_key(KEY_ENV)
    ref = VOICES_DIR / c["ref_audio"] if c["ref_audio"] else None
    return {"kaggle_user": c["kaggle_user"], "key_set": bool(key), "key_mask": ("●" * 8 + key[-4:]) if key else "",
            "ref_audio": c["ref_audio"] if ref and ref.exists() else "", "ref_text": c["ref_text"],
            "speed": c["speed"], "reading_fix": c["reading_fix"],
            "ready": bool(c["kaggle_user"] and key and ref and ref.exists() and c["ref_text"])}


def reading_fix_map(text):
    out = {}
    for line in (text or "").splitlines():
        if "=" in line and not line.strip().startswith("#"):
            a, b = line.split("=", 1)
            if a.strip():
                out[a.strip()] = b.rstrip("\n") if b.strip() else b.strip()
    return out


# ---------- 稿件 ----------

def outline(script):
    """回傳 (章節標題清單, 要念的字數)。"""
    chapters, n = [], 0
    for line in (script or "").splitlines():
        line = line.strip()
        if not line:
            continue
        m = HEAD.match(line)
        if m:
            chapters.append(m.group(1).strip())
        else:
            n += len(re.sub(r"\s", "", line))
    return chapters, n


def estimate_minutes(chars):
    """GPU 時間（實測約 0.5 秒／字），加上安裝與載入模型約 5 分鐘。"""
    return round(chars * 0.5 / 60 + 5)


def script_path(project):
    return project.dir / "script.txt"


def tts_dir(project):
    return project.dir / "tts"


def build_kernel(script, title=""):
    c = cfg()
    ref = VOICES_DIR / c["ref_audio"]
    data = ref.read_bytes()
    if ref.suffix.lower() != ".flac":          # 轉成 FLAC（檔案小、Kaggle 端一定讀得到）
        try:
            import subprocess
            import tempfile
            from compose import ffmpeg_exe
            with tempfile.TemporaryDirectory() as tmp:
                out = Path(tmp) / "ref.flac"
                subprocess.run([ffmpeg_exe(), "-y", "-loglevel", "error", "-i", str(ref), "-ac", "1", str(out)],
                               check=True, capture_output=True)
                data = out.read_bytes()
        except Exception:
            pass
    payload = {"script": script, "title": title, "ref_audio": base64.b64encode(data).decode("ascii"),
               "ref_text": c["ref_text"], "speed": float(c["speed"]), "reading_fix": reading_fix_map(c["reading_fix"]),
               "pause_sentence": c["pause_sentence"], "pause_paragraph": c["pause_paragraph"],
               "pause_chapter": c["pause_chapter"], "to_simplified": c["to_simplified"], "model": c["model"], "fp16": True}
    blob = base64.b64encode(zlib.compress(json.dumps(payload, ensure_ascii=False).encode("utf-8"), 9)).decode("ascii")
    tpl = (DEFAULTS_DIR / "kaggle_tts_kernel.tpl").read_text(encoding="utf-8")
    return tpl.replace('"__PAYLOAD__"', json.dumps(blob))


# ---------- Kaggle ----------

def _client():
    c = cfg()
    key = get_api_key(KEY_ENV)
    if not (c["kaggle_user"] and key):
        raise UserError("還沒設定 Kaggle 帳號與金鑰：請到「設定 → AI 配音」選擇 kaggle.json。")
    try:
        from kagglesdk import KaggleClient, KaggleEnv
    except ImportError:
        raise UserError("找不到 kagglesdk 套件。請重新執行 install.bat。")
    if key.startswith("KGAT_"):
        return KaggleClient(env=KaggleEnv.PROD, api_token=key, user_agent="story-video-maker")
    return KaggleClient(env=KaggleEnv.PROD, username=c["kaggle_user"], password=key, user_agent="story-video-maker")


def _http_error(e):
    msg = str(e)
    if "401" in msg or "403" in msg:
        return UserError("Kaggle 金鑰無效或沒有權限，請到「設定 → AI 配音」重新選擇 kaggle.json。")
    if "429" in msg:
        return UserError("Kaggle 暫時拒絕（太多次請求或 GPU 額度用完），請稍後再試。")
    return UserError(f"連線 Kaggle 失敗：{msg[:300]}")


def push(script, title):
    from kagglesdk.kernels.types.kernels_api_service import ApiSaveKernelRequest
    c = cfg()
    req = ApiSaveKernelRequest()
    req.slug = f"{c['kaggle_user']}/{KERNEL_SLUG}"
    req.new_title = KERNEL_TITLE
    req.text = build_kernel(script, title)
    req.language = "python"
    req.kernel_type = "script"
    req.is_private = True
    req.enable_gpu = True
    req.enable_internet = True
    req.machine_shape = "NvidiaTeslaT4"
    req.dataset_data_sources = []
    req.competition_data_sources = []
    req.kernel_data_sources = []
    req.model_data_sources = []
    req.category_ids = []
    try:
        with _client() as k:
            r = k.kernels.kernels_api_client.save_kernel(req)
    except UserError:
        raise
    except Exception as e:
        raise _http_error(e)
    if r.error:
        raise UserError(f"Kaggle 拒絕這次配音工作：{r.error}\n"
                        "  常見原因：帳號還沒做手機驗證（不能開網路／GPU），或本週 GPU 額度用完。")
    return {"url": r.url, "version": r.version_number}


def get_status():
    from kagglesdk.kernels.types.kernels_api_service import ApiGetKernelSessionStatusRequest
    c = cfg()
    req = ApiGetKernelSessionStatusRequest()
    req.user_name = c["kaggle_user"]
    req.kernel_slug = KERNEL_SLUG
    try:
        with _client() as k:
            r = k.kernels.kernels_api_client.get_kernel_session_status(req)
    except Exception as e:
        raise _http_error(e)
    name = getattr(r.status, "name", str(r.status)).upper()
    return name, r.failure_message or ""


def fetch_outputs(dst):
    import requests
    from kagglesdk.kernels.types.kernels_api_service import ApiListKernelSessionOutputRequest
    c = cfg()
    dst.mkdir(parents=True, exist_ok=True)
    files, token, log = [], None, ""
    try:
        with _client() as k:
            while True:
                req = ApiListKernelSessionOutputRequest()
                req.user_name = c["kaggle_user"]
                req.kernel_slug = KERNEL_SLUG
                req.page_size = 50
                if token:
                    req.page_token = token
                r = k.kernels.kernels_api_client.list_kernel_session_output(req)
                files += list(r.files or [])
                log = log or (r.log or "")
                token = r.next_page_token
                if not token:
                    break
    except Exception as e:
        raise _http_error(e)
    got = []
    for f in files:
        name = Path(f.file_name).name
        if name not in ("narration.flac", "subtitles.srt", "chapters.json", "tts_report.json"):
            continue
        with requests.get(f.url, stream=True, timeout=600) as resp:
            resp.raise_for_status()
            with open(dst / name, "wb") as out:
                for chunk in resp.iter_content(1 << 20):
                    out.write(chunk)
        got.append(name)
    if log:
        (dst / "kaggle_log.txt").write_text(log, encoding="utf-8")
    return got, log


def _log_tail(log, n=12):
    lines = []
    try:
        for item in json.loads(log):
            lines += str(item.get("data", "")).splitlines()
    except Exception:
        lines = (log or "").splitlines()
    return "\n".join(lines[-n:])


# ---------- 整個流程 ----------

def run(project, cancelled=lambda: False):
    """送出（或接續）配音工作，等它完成，把音檔與字幕放進專案。回傳 tts 資料夾。"""
    sp = script_path(project)
    if not sp.exists():
        raise UserError("這支影片沒有稿件（script.txt）。")
    script = sp.read_text(encoding="utf-8")
    st = status()
    if not st["ready"]:
        raise UserError("AI 配音還沒設定完成：請到「設定 → AI 配音」選擇 kaggle.json、參考音，並填參考音念的文字。")
    td = tts_dir(project)
    pend = td / "pending.json"
    chapters, chars = outline(script)
    est = estimate_minutes(chars)
    if pend.exists() and load_json(pend, default={}).get("script_hash") == text_hash(script):
        info = load_json(pend)
        print(f"接續之前送出的配音工作（第 {info.get('version')} 版）。")
    else:
        print(f"稿件 {chars} 字、{len(chapters)} 個章節標題（不念）。送到 Kaggle 配音……")
        info = push(script, project.name)
        info["script_hash"] = text_hash(script)
        info["sent_at"] = time.time()
        save_json(pend, info)
        print(f"  ✔ 已送出。預計 {est} 分鐘左右完成（含安裝與載入模型），可以先去忙別的。")
        print(f"  Kaggle 頁面：{info.get('url', '')}")
    t0 = info.get("sent_at") or time.time()
    last = None
    while True:
        if cancelled():
            print("\n已停止等待。Kaggle 上的配音工作會繼續跑，之後按「取回配音結果」就能接續。")
            raise UserError("已取消等待（Kaggle 仍在配音）。")
        try:
            name, fail = get_status()
        except UserError as e:
            print(f"  ⚠ 查詢狀態失敗，稍後再試：{e}")
            name, fail = "UNKNOWN", ""
        mins = int((time.time() - t0) // 60)
        label = {"QUEUED": "排隊中", "RUNNING": "配音中", "NEW_SCRIPT": "準備中", "COMPLETE": "完成",
                 "ERROR": "失敗", "UNKNOWN": "查詢中"}.get(name, name)
        if name != last or name == "RUNNING":
            print(f"\r  Kaggle：{label}（已 {mins} 分鐘，預計約 {est} 分鐘）", end="")
            last = name
        if name == "COMPLETE":
            print()
            break
        if name in ("ERROR", "CANCEL_REQUESTED", "CANCEL_ACKNOWLEDGED"):
            print()
            try:
                _got, log = fetch_outputs(td)
                tail = _log_tail(log)
            except Exception:
                tail = ""
            pend.unlink(missing_ok=True)
            raise UserError(f"Kaggle 配音失敗：{fail or label}\n{tail}\n"
                            "  常見原因：GPU 額度用完、Kaggle 網頁上還開著另一個 GPU 筆記本。")
        for _ in range(POLL_SEC):
            if cancelled():
                break
            time.sleep(1)
    print("  下載音檔與字幕……")
    got, _log = fetch_outputs(td)
    need = {"narration.flac", "subtitles.srt", "chapters.json"}
    if not need <= set(got):
        raise UserError(f"Kaggle 完成了，但少了檔案：{', '.join(sorted(need - set(got)))}（詳見 tts\\kaggle_log.txt）")
    pend.unlink(missing_ok=True)
    rep = load_json(td / "tts_report.json", default={})
    if rep.get("failed"):
        print(f"  ⚠ 有 {len(rep['failed'])} 段生成失敗被跳過：{'／'.join(t[:12] for t in rep['failed'])}")
    print(f"  ✔ 配音完成：{rep.get('duration', 0) / 60:.1f} 分鐘，Kaggle 用了 {rep.get('gpu_minutes', '?')} 分鐘")
    return td


def chapters_text(chapters):
    """YouTube 說明欄的章節時間（第一個一定是 00:00）。"""
    out = []
    for c in chapters:
        s = int(c.get("start", 0))
        t = f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60:02d}:{s % 60:02d}"
        out.append(f"{t} {c['title']}")
    return "\n".join(out)
