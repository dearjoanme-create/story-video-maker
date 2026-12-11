"""圖形介面的後端：畫面（ui 資料夾的網頁）透過 pywebview 呼叫這裡的 Api 方法。

・耗時的工作（語音辨識、生圖、合成……）在背景執行緒跑，畫面每隔一下來問進度。
・引擎原本用 print() 輸出訊息、用 ask()/confirm() 詢問使用者；
  這裡把輸出收集起來顯示在畫面的「工作紀錄」，詢問則變成畫面上的對話框。
"""
import io
import json
import mimetypes
import os
import shutil
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote, unquote, urlparse

import common
from common import (ASPECTS, AUDIO_EXTS, IMG_EXTS, OWN_IMAGES_DIR, PROJECTS_DIR, ROOT, Project,
                    UserError, app_settings, channel_dir, channel_settings, delete_api_key,
                    get_api_key, list_projects, list_styles, load_json, load_state, mask,
                    models_catalog, own_images, resolve_style, safe_project_name, save_api_key,
                    save_app_settings, save_channel_settings, save_state, write_error_log)

VERSION = common.APP_VERSION
UI_DIR = ROOT / "ui"
STATUS_DONE = "已完成"

# ---------- 本機檔案伺服器（畫面、專案圖片、預覽圖） ----------

_PORT = 0


def _safe_join(base, rel):
    base = Path(base).resolve()
    p = (base / rel).resolve()
    return p if (p == base or base in p.parents) and p.is_file() else None


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        u = urlparse(self.path)
        parts = unquote(u.path).lstrip("/").split("/", 1)
        f = None
        if parts[0] == "ui" and len(parts) == 2:
            f = _safe_join(UI_DIR, parts[1])
        elif parts[0] == "p" and len(parts) == 2:            # /p/<專案>/<相對路徑>
            f = _safe_join(PROJECTS_DIR, parts[1])
        elif parts[0] == "c" and len(parts) == 2:            # /c/<設定資料夾裡的檔案>
            f = _safe_join(channel_dir(), parts[1])
        elif parts[0] == "s" and len(parts) == 2:            # /s/<自己建立的風格縮圖>
            f = _safe_join(common.STYLES_DIR, parts[1])
        elif parts[0] == "b" and len(parts) == 2:            # /b/<內建風格縮圖>
            f = _safe_join(common.BUILTIN_STYLES_DIR, parts[1])
        if not f:
            self.send_response(404)
            self.end_headers()
            return
        ctype = mimetypes.guess_type(str(f))[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript",):
            ctype += "; charset=utf-8"
        size = f.stat().st_size
        start, end = 0, size - 1
        rng = self.headers.get("Range")          # 音檔播放器拖動進度條時會要求部分內容
        if rng and rng.startswith("bytes="):
            a, _, b = rng[6:].split(",")[0].partition("-")
            try:
                if a:
                    start, end = int(a), (int(b) if b else size - 1)
                else:
                    start = max(0, size - int(b))
            except ValueError:
                start, end = 0, size - 1
            end = min(end, size - 1)
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        else:
            self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        try:
            with open(f, "rb") as fh:
                fh.seek(start)
                left = end - start + 1
                while left > 0:
                    chunk = fh.read(min(1 << 20, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
        except (BrokenPipeError, ConnectionResetError):
            pass


def start_server():
    global _PORT
    mimetypes.add_type("application/javascript", ".js")
    mimetypes.add_type("text/css", ".css")
    mimetypes.add_type("image/webp", ".webp")
    srv = common.LocalHTTPServer(("127.0.0.1", 0), _Handler)
    _PORT = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{_PORT}"


def file_url(path):
    """專案或設定資料夾裡的檔案 → 畫面可以用的網址（加上修改時間，換圖後不會看到舊快取）。"""
    path = Path(path).resolve()
    try:
        stamp = int(path.stat().st_mtime)
    except OSError:
        return None
    for prefix, base in (("p", PROJECTS_DIR), ("c", channel_dir()), ("s", common.STYLES_DIR),
                         ("b", common.BUILTIN_STYLES_DIR)):
        base = Path(base).resolve()
        if base in path.parents:
            rel = path.relative_to(base).as_posix()
            return f"http://127.0.0.1:{_PORT}/{prefix}/{quote(rel)}?t={stamp}"
    return None


# ---------- 背景工作 ----------

class _JobWriter(io.TextIOBase):
    """把 print() 的內容收進工作紀錄。\\r 開頭的進度訊息會覆蓋上一行。"""

    def __init__(self, job):
        self.job = job
        self.buf = ""

    def write(self, s):
        s = common.redact(s)
        with self.job.lock:
            for ch in s:
                if ch == "\n":
                    self._push(newline=True)
                elif ch == "\r":
                    self._push(newline=False)
                else:
                    self.buf += ch
            self.job.partial = self.buf
        return len(s)

    def _push(self, newline):
        line = self.buf
        self.buf = ""
        if self.job.overwrite and self.job.lines:
            self.job.lines[-1] = line
            self.job.rev += 1
        elif line or newline:
            self.job.lines.append(line)
        self.job.overwrite = not newline
        if len(self.job.lines) > 4000:
            del self.job.lines[:1000]
            self.job.base += 1000

    def flush(self):
        pass


class Job:
    def __init__(self, jid, step, label):
        self.id, self.step, self.label = jid, step, label
        self.lines, self.base, self.rev = [], 0, 0
        self.overwrite = False
        self.partial = ""
        self.lock = threading.Lock()
        self.done = False
        self.error = None
        self.prompt = None
        self.answer = None
        self.answered = threading.Event()
        self.context_from = 0
        self.started = time.time()
        self.cancelled = False


class Runner:
    def __init__(self):
        self.job = None
        self.n = 0
        self.prompt_n = 0

    def busy(self):
        return self.job is not None and not self.job.done

    def start(self, step, label, fn):
        if self.busy():
            raise UserError(f"「{self.job.label}」還在進行中，請等它完成。")
        self.n += 1
        job = Job(self.n, step, label)
        self.job = job

        def target():
            old = sys.stdout
            sys.stdout = _JobWriter(job)
            common.PROMPT_HANDLER = lambda kind, text: self._prompt(job, kind, text)
            try:
                fn()
            except UserError as e:
                job.error = str(e)
            except _Cancelled:
                job.error = "已取消。"
            except Exception:
                write_error_log(traceback.format_exc())
                job.error = "發生未預期的錯誤，詳細內容已記錄在 logs\\error.log。"
            finally:
                try:
                    sys.stdout.write("\n")
                except Exception:
                    pass
                sys.stdout = old
                common.PROMPT_HANDLER = None
                job.done = True

        threading.Thread(target=target, daemon=True).start()
        return job.id

    def _prompt(self, job, kind, text):
        if job.cancelled:
            raise _Cancelled()
        with job.lock:
            ctx = job.lines[max(job.context_from - job.base, 0):][-16:]
            self.prompt_n += 1
            job.answered.clear()
            job.prompt = {"id": self.prompt_n, "kind": kind, "text": text.strip(), "context": ctx}
        job.answered.wait()
        with job.lock:
            ans = job.answer
            job.prompt = None
            job.context_from = job.base + len(job.lines)
        if job.cancelled:
            raise _Cancelled()
        return ans

    def answer(self, pid, value):
        j = self.job
        if j and j.prompt and j.prompt["id"] == pid:
            j.answer = value
            j.answered.set()

    def cancel(self):
        j = self.job
        if j and not j.done:
            j.cancelled = True
            j.answer = "n"
            j.answered.set()
            try:
                import review
                review.CANCEL.set()
            except Exception:
                pass

    def status(self, since=0, rev=-1):
        j = self.job
        if not j:
            return {"id": 0}
        with j.lock:
            start = max(since - j.base, 0)
            lines = j.lines[start:]
            # 上一行被覆蓋（進度條）時，把最後一行重新送一次
            if rev != j.rev and since > j.base and start > 0:
                start -= 1
                lines = j.lines[start:]
            tail = j.partial or None
            return {"id": j.id, "step": j.step, "label": j.label, "done": j.done, "error": j.error,
                    "from": j.base + start, "lines": lines, "next": j.base + len(j.lines), "rev": j.rev,
                    "tail": tail, "prompt": j.prompt, "elapsed": round(time.time() - j.started)}


class _Cancelled(Exception):
    pass


RUNNER = Runner()


def _trash(path):
    """移到資源回收筒；回傳「回收筒」或備用資料夾路徑。"""
    path = Path(path)
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes

            class SHFILEOPSTRUCTW(ctypes.Structure):
                _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", wintypes.LPCWSTR),
                            ("pTo", wintypes.LPCWSTR), ("fFlags", ctypes.c_uint16), ("fAnyOperationsAborted", wintypes.BOOL),
                            ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", wintypes.LPCWSTR)]
            FO_DELETE, FOF_ALLOWUNDO, FOF_NOCONFIRMATION, FOF_SILENT, FOF_NOERRORUI = 3, 0x40, 0x10, 0x4, 0x400
            op = SHFILEOPSTRUCTW(None, FO_DELETE, str(path.resolve()) + "\0", None,
                                 FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI, False, None, None)
            if ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op)) == 0 and not path.exists():
                return "資源回收筒"
        except Exception:
            pass
    elif sys.platform == "darwin":
        try:
            from Foundation import NSURL, NSFileManager
            ok = NSFileManager.defaultManager().trashItemAtURL_resultingItemURL_error_(
                NSURL.fileURLWithPath_(str(path)), None, None)
            if (ok[0] if isinstance(ok, tuple) else ok) and not path.exists():
                return "垃圾桶"
        except Exception:
            pass
    dst_dir = PROJECTS_DIR / "_已刪除"
    dst_dir.mkdir(parents=True, exist_ok=True)
    dst = dst_dir / f"{path.name}_{time.strftime('%Y%m%d%H%M%S')}"
    shutil.move(str(path), str(dst))
    return str(dst_dir)


def reveal_path(p):
    """在檔案總管裡打開所在的資料夾，並選取這個檔案。"""
    p = Path(p)
    import subprocess
    if sys.platform == "win32":
        subprocess.Popen(["explorer", "/select,", str(p)])
    elif sys.platform == "darwin":
        try:
            from AppKit import NSWorkspace
            from Foundation import NSURL
            NSWorkspace.sharedWorkspace().activateFileViewerSelectingURLs_([NSURL.fileURLWithPath_(str(p))])
        except Exception:
            subprocess.Popen(["open", "-R", str(p)])
    else:
        open_path(p.parent)


def open_path(p):
    p = Path(p)
    if sys.platform == "win32":
        os.startfile(str(p))
    elif sys.platform == "darwin":
        try:   # 用系統 API 打開（沙盒版不能呼叫 open 指令）
            from AppKit import NSWorkspace
            from Foundation import NSURL
            if not NSWorkspace.sharedWorkspace().openURL_(NSURL.fileURLWithPath_(str(p))):
                NSWorkspace.sharedWorkspace().activateFileViewerSelectingURLs_([NSURL.fileURLWithPath_(str(p))])
        except Exception:
            import subprocess
            subprocess.Popen(["open", str(p)])
    else:
        import subprocess
        try:
            subprocess.Popen(["xdg-open", str(p)])
        except OSError:
            print(f"（請手動開啟：{p}）")


# ---------- 專案狀態 ----------

def project_status(p):
    st = {"audio": None, "audio_prepped": False, "srt": p.srt.exists(), "story": (p.dir / "story.txt").exists(),
          "scenes": 0, "images_done": 0, "images_running": 0, "own_images": 0, "video": p.final_video.exists(),
          "youtube": _has_thumbs(p), "duration": None,
          "prompts_missing": 0, "samples_ok": False, "images_have": 0, "stale": [],
          "skip_samples": bool(channel_settings(project=p.name).get("image", {}).get("skip_samples", False))}
    man = load_json(p.manifest, default={})
    st["samples_ok"] = bool((man.get("gate1") or {}).get("approved"))
    try:
        a = p.find_audio()
        st["audio"] = a.name
        prep = load_json(p.manifest, default={}).get("audio_prep") or {}
        st["audio_prepped"] = prep.get("output") == a.name
    except UserError:
        pass
    if p.scenes_json.exists():
        data = load_json(p.scenes_json, default={})
        sc = data.get("scenes", [])
        own = own_images(p)
        st["scenes"] = len(sc)
        st["own_images"] = sum(1 for s in sc if s["scene_id"].upper() in own)
        st["images_done"] = sum(1 for s in sc if s.get("image_status") == STATUS_DONE or s["scene_id"].upper() in own)
        # 有圖片就算有圖（描述改過、還留著舊圖的也算），合成時會先用舊圖
        stale = [s["scene_id"] for s in sc if s.get("image_status") != STATUS_DONE and s["scene_id"].upper() not in own
                 and s.get("image_status") != "生成中" and common.scene_image(p, s, own)]
        st["images_have"] = st["images_done"] + len(stale)
        st["stale"] = stale
        st["images_running"] = sum(1 for s in sc if s.get("image_status") == "生成中")
        st["duration"] = data.get("duration")
        st["prompts_missing"] = sum(1 for s in sc if not str(s.get("image_prompt", "")).strip()
                                    and s["scene_id"].upper() not in own)
    return st


def _has_thumbs(p):
    meta = load_json(p.dir / "youtube" / "meta.json", default={}) if (p.dir / "youtube" / "meta.json").exists() else {}
    return any(t.get("thumb_path") for t in meta.get("thumbnails", []))


def next_step(st):
    """依目前進度，建議下一步要做什麼。"""
    if not st["audio"]:
        return "import_audio"
    if not st["srt"]:
        return "transcribe"
    if not st["scenes"]:
        return "scenes"
    if st["images_running"]:
        return "fetch"
    if st["prompts_missing"]:
        return "describe"
    if st["images_have"] < st["scenes"]:
        if not st["samples_ok"] and not st["skip_samples"] and st["images_done"] <= 8:
            return "samples"
        return "images"
    if not st["video"]:
        return "compose"
    if not st["youtube"]:
        return "youtube"
    return "done"


def thumb_of(p):
    if not p.scenes_json.exists():
        return None
    data = load_json(p.scenes_json, default={})
    own = own_images(p)
    for s in data.get("scenes", []):
        img = common.scene_image(p, s, own)
        if img:
            return file_url(img)
    return None


def _project(name):
    if not name or not (PROJECTS_DIR / name).exists():
        raise UserError("找不到這個專案。")
    return Project(name)


def _set_current(name):
    common.ensure_project_settings(name)
    common.ACTIVE_PROJECT = name
    st = load_state()
    st["current_project"] = name
    save_state(st)


# ---------- 給畫面呼叫的 Api ----------

def _wrap(fn):
    """畫面呼叫的每個方法：成功回傳 {ok: true, ...}，失敗回傳 {ok: false, error: 訊息}。"""
    def inner(self, *a, **k):
        try:
            out = fn(self, *a, **k)
            if out is None:
                out = {}
            out.setdefault("ok", True)
            return out
        except UserError as e:
            msg = str(e)
            if msg.startswith("LICENSE:"):
                return {"ok": False, "error": msg[8:], "license": True}
            return {"ok": False, "error": msg}
        except Exception:
            write_error_log(traceback.format_exc())
            return {"ok": False, "error": "發生未預期的錯誤，詳細內容已記錄在 logs\\error.log。"}
    inner.__name__ = fn.__name__
    return inner


class Api:
    def __init__(self):
        self._window = None   # 底線開頭：pywebview 不會把它公開給網頁

    # ----- 全域設定 -----
    @_wrap
    def state(self):
        ch = channel_settings()
        app = app_settings()
        cat = models_catalog()
        img = ch.get("image", {})
        key = get_api_key()
        try:
            style = resolve_style(ch)
            style_name = style["style_name"]
        except UserError:
            style, style_name = dict(ch.get("style", {})), ""
        from music import DEFAULT as MD, music_files
        from subburn import DEFAULT as SD
        music = dict(MD)
        music.update(ch.get("music", {}))
        music.pop("_說明", None)
        files, folder = music_files(None)
        music["shared_files"] = [f.name for f in files]
        sub = dict(SD)
        sub.update(ch.get("subtitle_burn", {}))
        sub.pop("_說明", None)
        v = ch.get("video", {})
        styles = []
        for s_ in list_styles():
            th = common.style_file(s_, s_["thumb"]) if s_.get("thumb") else None
            styles.append({"id": s_["id"], "name_zh": s_.get("name_zh", s_["id"]), "name_en": s_.get("name_en", ""),
                           "desc": s_.get("desc_zh", ""), "builtin": bool(s_.get("builtin")),
                           "thumb": file_url(th) if th and th.exists() else None})
        cat_prov = cat.get("image_providers", {})
        providers = []
        for pid, info in cat_prov.items():
            if not isinstance(info, dict):
                continue
            k = get_api_key(info.get("api_key_env"))
            providers.append({"id": pid, "label": info.get("label", pid), "key_set": bool(k),
                              "key_mask": mask(k) if k else "", "key_url": info.get("key_url", ""),
                              "pricing_url": info.get("pricing_url", "")})
        return {
            "version": VERSION, "content": self._content_state(ch),
            "paths": {"projects": str(PROJECTS_DIR), "data": str(common.DATA_DIR), "portable": common.PORTABLE},
            "cjk_font": _has_cjk_font(), "keystore": common.keystore_name(),
            "license": self._license_state(),
            "key_set": bool(key), "key_mask": mask(key) if key else "",
            "styles": styles,
            "style": {"name": style_name, "preset": ch.get("style", {}).get("preset", ""),
                      "custom_prompt": ch.get("style", {}).get("custom_prompt", ""),
                      "custom_negative": ch.get("style", {}).get("custom_negative", ""),
                      "avoid": ch.get("style", {}).get("avoid", [])},
            "video": self._video_state(v),
            "scenes_cfg": self._scenes_state(ch),
            "music": music, "subtitle": sub,
            "image": {"model": img.get("model"), "resolution": img.get("resolution", "1K"),
                      "bulk_mode": img.get("bulk_mode", "batch"), "rate": img.get("usd_to_twd", 31),
                      "skip_samples": bool(img.get("skip_samples", False))},
            "providers": providers, "references": self._references(),
            "llm": app.get("llm", {}).get("model"),
            "models": {"image": [m for m in cat.get("image", []) if isinstance(m, dict)],
                       "llm": [m for m in cat.get("llm", []) if isinstance(m, dict)]},
            "current": load_state().get("current_project"),
            "active": common.ACTIVE_PROJECT,
            "busy": RUNNER.busy(),
            "money": self._money(ch),
            "audio_prep": self._prep(),
        }

    def _content_state(self, ch):
        import content_types
        tid, t, people = content_types.current(ch)
        return {"type": tid, "label": t["label"], "people": people, "types": content_types.public_list(),
                "people_opts": content_types.people_list()}

    def _video_state(self, v):
        import compose
        m, t = compose.fx_cfg(v)
        c = dict(compose.DEFAULT_VIDEO)
        c.update(v)
        return {"aspect": v.get("aspect", "16:9"), "resolution": v.get("resolution", "1080p"),
                "max_zoom": c["max_zoom"], "crossfade_sec": float(t.get("sec", c["crossfade_sec"])),
                "fade_out_enabled": v.get("fade_out_enabled", True), "motion": m, "transition": t,
                "motions": [{"id": k, "label": x[0]} for k, x in compose.MOTIONS.items()],
                "transitions": [{"id": k, "label": x} for k, x in compose.TRANSITIONS.items() if k != "cut"]}

    def _scenes_state(self, ch):
        sc = ch.get("scenes", {})
        pacing = sc.get("pacing", "normal")
        rng = sc.get(pacing) or sc.get("normal") or {"target_sec": 15}
        return {"target_sec": rng.get("target_sec", 15)}

    def _money(self, ch=None, p=None):
        m = common.money_cfg(ch)
        out = {"currency": m["currency"], "symbol": m["symbol"], "rate": m["rate"],
               "budget": round(m["budget"], 2), "budget_usd": m["budget_usd"],
               "currencies": [{"code": k, "symbol": v[0], "rate": v[1]} for k, v in common.CURRENCIES.items()]}
        if p is not None:
            import imagegen
            out["spent_usd"] = imagegen.spent_usd(load_json(p.manifest, default={}))
            out["spent"] = round(out["spent_usd"] * m["rate"], 2)
        return out

    def _prep(self):
        try:
            import audioprep
            c = audioprep.prep_cfg()
        except Exception:
            return {}
        return {k: c.get(k) for k in ("preset", "shorten_pauses", "max_pause_sec", "pause_target_sec", "retake_cut",
                                      "retake_words", "breath_remove", "target_lufs")} | {"presets": list(c.get("presets", {}))}

    @_wrap
    def save_settings(self, section, values, scope="video"):
        """scope="video"：存到目前開啟的影片（沒有開啟影片時存成頻道預設）；scope="default"：存成之後新影片的預設值。"""
        if scope == "default":
            saved = common.ACTIVE_PROJECT
            common.ACTIVE_PROJECT = None
            try:
                return self._save_settings(section, values)
            finally:
                common.ACTIVE_PROJECT = saved
        return self._save_settings(section, values)

    def _save_settings(self, section, values):
        ch = channel_settings()
        if section == "style":
            st = ch.setdefault("style", {})
            if "style_prompt" in st:
                st["custom_prompt"] = st.pop("style_prompt")
                st["custom_negative"] = st.pop("negative_prompt", "")
            for k in ("preset", "custom_prompt", "custom_negative"):
                if k in values:
                    st[k] = values[k]
            if "avoid" in values:
                st["avoid"] = [a.strip() for a in values["avoid"] if a and a.strip()]
        elif section == "video":
            v = ch.setdefault("video", {})
            v.pop("width", None)
            v.pop("height", None)
            if values.get("aspect") in ASPECTS:
                v["aspect"] = values["aspect"]
            if values.get("resolution") in ("1080p", "4K"):
                v["resolution"] = values["resolution"]
            for k in ("max_zoom", "crossfade_sec", "fade_out_enabled"):
                if k in values:
                    v[k] = values[k]
            import compose
            if "motion" in values:
                m = dict(v.get("motion") or {})
                m.update(values["motion"])
                if m.get("mode") not in ("legacy", "cycle", "random"):
                    m["mode"] = "cycle"
                m["pick"] = [x for x in m.get("pick", compose.AUTO_CYCLE) if x in compose.MOTIONS] or list(compose.AUTO_CYCLE)
                m["speed"] = max(0.3, min(2.5, float(m.get("speed", 1.0))))
                v["motion"] = m
            if "transition" in values:
                t = dict(v.get("transition") or {})
                t.update(values["transition"])
                if t.get("type") not in list(compose.TRANSITIONS) + ["mix"]:
                    t["type"] = "crossfade"
                t["mix"] = [x for x in t.get("mix", []) if x in compose.TRANSITIONS] or ["crossfade"]
                if t.get("sec") is not None:
                    t["sec"] = max(0.0, min(4.0, float(t["sec"])))
                v["transition"] = t
        elif section == "thumbnail":
            import youtube
            yt = ch.setdefault("youtube", {})
            th = yt.setdefault("thumbnail", {})
            keys = set(youtube.DEFAULT_YT["thumbnail"]) | {"stroke_width"}
            for k, v in values.items():
                if k in keys:
                    th[k] = v
        elif section == "scenes":
            sc = ch.setdefault("scenes", {})
            t = float(values.get("target_sec", 15))
            if t < 3 or t > 120:
                raise UserError("每張圖的秒數請設定在 3～120 秒之間。")
            sc["custom"] = {"min_sec": round(t * 0.65, 1), "target_sec": t, "max_sec": round(t * 1.35, 1)}
            sc["pacing"] = "custom"
        elif section == "music":
            m = ch.setdefault("music", {})
            for k in ("enabled", "volume_db", "duck", "fade_in_sec", "fade_out_sec"):
                if k in values:
                    m[k] = values[k]
        elif section == "subtitle":
            s = ch.setdefault("subtitle_burn", {})
            for k in ("enabled", "font_name", "font_path", "size", "color", "outline_color", "outline_width",
                      "box", "box_color", "box_opacity", "position", "margin", "max_width"):
                if k in values:
                    s[k] = values[k]
        elif section == "image":
            img = ch.setdefault("image", {})
            cat = models_catalog()
            if "model" in values:
                m = next((x for x in cat.get("image", []) if isinstance(x, dict) and x["id"] == values["model"]), None)
                if not m:
                    raise UserError("沒有這個圖片模型。")
                prov = m.get("provider", "gemini")
                if not (cat.get("image_providers", {}).get(prov) or {}).get("implemented"):
                    raise UserError(f"圖片服務「{prov}」還沒有支援。")
                img["model"], img["provider"] = m["id"], prov
                if m.get("resolutions") and img.get("resolution") not in m["resolutions"]:
                    img["resolution"] = m["resolutions"][0]
            if "resolution" in values:
                img["resolution"] = values["resolution"]
            if values.get("bulk_mode") in ("batch", "realtime"):
                img["bulk_mode"] = values["bulk_mode"]
            if "skip_samples" in values:
                img["skip_samples"] = bool(values["skip_samples"])
            if values.get("budget") is not None:
                b = float(values["budget"])
                if b <= 0:
                    raise UserError("預算上限要大於 0。")
                img["budget_usd"] = b / common.money_cfg(ch)["rate"]
                img.pop("budget_per_video_twd", None)
        elif section == "money":
            m = ch.setdefault("money", {})
            cur = values.get("currency") or m.get("currency") or "TWD"
            if cur not in common.CURRENCIES:
                raise UserError("不支援這個幣別。")
            rate = float(values.get("usd_rate") or common.CURRENCIES[cur][1])
            if rate <= 0:
                raise UserError("匯率要大於 0。")
            # 舊設定的預算（台幣）先換成美元保存，換幣別後意思不變
            img = ch.setdefault("image", {})
            if img.get("budget_usd") is None:
                img["budget_usd"] = common.money_cfg(ch)["budget_usd"]
            m["currency"], m["usd_rate"] = cur, rate
        elif section == "audio_prep":
            ap = ch.setdefault("audio_prep", {})
            for k in ("preset", "shorten_pauses", "max_pause_sec", "pause_target_sec", "retake_cut", "breath_remove",
                      "target_lufs"):
                if k in values:
                    ap[k] = values[k]
            if "retake_words" in values:
                ap["retake_words"] = [w.strip() for w in values["retake_words"] if w and w.strip()] or ["重來"]
        elif section == "content":
            import content_types
            c = dict(ch.get("content") or {})
            if not c:
                c = {"type": content_types.current(ch)[0]}
            if values.get("type") in content_types.TYPES:
                c["type"] = values["type"]
            if values.get("people") in content_types.PEOPLE:
                c["people"] = values["people"]
            ch["content"] = c
        elif section == "llm":
            app = app_settings()
            app.setdefault("llm", {})["model"] = values["model"]
            save_app_settings(app)
            return {}
        else:
            raise UserError("不認識的設定。")
        save_channel_settings(ch)
        return {}

    def _env_for(self, provider):
        info = models_catalog().get("image_providers", {}).get(provider or "gemini") or {}
        return info.get("api_key_env") or app_settings().get("api_key_env_name", "GEMINI_API_KEY")

    @_wrap
    def set_key(self, key, provider="gemini"):
        key = (key or "").strip()
        if len(key) < 16:
            raise UserError("這看起來不像 API 金鑰，請重新複製貼上。")
        env = self._env_for(provider)
        if not save_api_key(key, env):
            os.environ[env] = key
            if sys.platform == "win32":
                import subprocess
                subprocess.run(["setx", env, key], capture_output=True, text=True)
        return {"key_mask": mask(key)}

    @_wrap
    def delete_key(self, provider="gemini"):
        delete_api_key(self._env_for(provider))
        return {}

    # ----- 專案 -----
    @_wrap
    def projects(self):
        out = []
        for name in list_projects():
            p = Project(name)
            try:
                mtime = max((f.stat().st_mtime for f in (p.scenes_json, p.srt, p.final_video, p.dir) if f.exists()),
                            default=0)
                st = project_status(p)
            except Exception:
                continue
            out.append({"name": name, "mtime": mtime, "status": st, "thumb": thumb_of(p)})
        out.sort(key=lambda x: -x["mtime"])
        return {"projects": out}

    @_wrap
    def create_project(self, name, audio_path=None):
        default = time.strftime("%Y%m%d") + "_影片"
        name = safe_project_name((name or "").strip() or default)
        p = Project(name)
        if not p.exists():
            p.create()
        _set_current(name)
        if audio_path:
            self._import_audio(p, audio_path)
        return {"name": name}

    def _import_audio(self, p, src):
        src = Path(src)
        if not src.exists():
            raise UserError(f"找不到這個檔案：{src}")
        if src.suffix.lower() not in AUDIO_EXTS:
            raise UserError(f"不支援的格式：{src.suffix}（請使用 WAV、MP3 或 M4A）")
        olds = [f for f in p.audio_dir.glob("*") if f.suffix.lower() in AUDIO_EXTS]
        od = p.dir / "audio_original"
        old_origs = [f for f in od.glob("*") if f.suffix.lower() in AUDIO_EXTS] if od.exists() else []
        if olds or old_origs:
            v = p.snapshot("更換音檔前", move_audio=True)
            if v is None:
                v = p.history_dir / time.strftime("v_%Y-%m-%d_%H%M_更換音檔前")
                v.mkdir(parents=True, exist_ok=True)
            for f in old_origs:
                (v / "audio_original").mkdir(exist_ok=True)
                shutil.move(str(f), v / "audio_original" / f.name)
        shutil.copy2(src, p.audio_dir / src.name)

    @_wrap
    def import_audio(self, name, path):
        self._import_audio(_project(name), path)
        return {}

    @_wrap
    def project(self, name):
        p = _project(name)
        p.create()
        _set_current(name)
        st = project_status(p)
        scenes = []
        if p.scenes_json.exists():
            data = load_json(p.scenes_json, default={})
            own = own_images(p)
            for s in data.get("scenes", []):
                sid = s["scene_id"]
                img = common.scene_image(p, s, own)
                scenes.append({
                    "id": sid, "start": s.get("start_time"), "end": s.get("end_time"),
                    "text": s.get("narration", s.get("text", "")), "prompt": s.get("image_prompt", ""),
                    "status": s.get("image_status", ""), "motion": s.get("motion_mode", ""),
                    "own": sid.upper() in own, "img": file_url(img) if img else None,
                    "stale": bool(img) and sid.upper() not in own and s.get("image_status") not in (STATUS_DONE, "生成中"),
                    "fx_motion": s.get("fx_motion", ""), "fx_transition": s.get("fx_transition", ""),
                })
            import compose
            for s_, (mo, tr) in zip(scenes, compose.effective_fx(data.get("scenes", []))):
                s_["eff_motion"], s_["eff_transition"] = mo, tr
        man = load_json(p.manifest, default={})
        by_id = {s["id"]: s for s in scenes}
        labels, acts = {}, []
        try:
            import story as story_mod
            stry, amap = story_mod.load_story(p, quiet=True)
            if stry:
                for sid, a in amap.items():
                    labels[sid] = a.get("no")
                acts = [{"no": a["no"], "title": a.get("title", "")} for a in stry.get("acts", [])]
        except Exception:
            pass
        for s_ in scenes:
            s_["act"] = labels.get(s_["id"])
        if p.scenes_json.exists():
            for x in load_json(p.scenes_json, default={}).get("scenes", []):
                if x["scene_id"] in by_id and x.get("image_error"):
                    by_id[x["scene_id"]]["error"] = x["image_error"]
        smp = man.get("samples") or {}
        samples = {"ids": [i for i in smp.get("ids", []) if i in by_id], "time": smp.get("time", ""),
                   "model": smp.get("model", ""), "approved": st["samples_ok"]}
        cmp_ = man.get("compare") or {}
        compare = None
        if cmp_.get("results"):
            compare = {"time": cmp_.get("time", ""), "models": cmp_.get("models", []),
                       "results": [{"model": r["model"], "scene_id": r["scene_id"], "error": r.get("error", ""),
                                    "img": file_url(p.dir / r["file"]) if r.get("file") and (p.dir / r["file"]).exists() else None}
                                   for r in cmp_["results"]]}
        pending = [j for j in man.get("image_jobs", []) if j.get("mode") == "batch" and j.get("status") == "pending"]
        audio_url = None
        try:
            audio_url = file_url(p.find_audio())
        except UserError:
            pass
        sub_src = (man.get("subtitle_source") or {}).get("kind", "")
        return {"name": name, "status": st, "next": next_step(st), "scenes": scenes,
                "video": file_url(p.final_video) if p.final_video.exists() else None,
                "versions": [v.name for v in p.list_versions()][-30:],
                "has_project_music": bool([f for f in (p.dir / "music").glob("*")]) if (p.dir / "music").exists() else False,
                "samples": samples, "compare": compare, "acts": acts, "batch_pending": len(pending),
                "money": self._money(channel_settings(), p), "audio_url": audio_url, "subtitle_source": sub_src,
                "youtube": self._youtube(p), "publish": self._publish(p), "dub": self._dub_info(p),
                "preview": self._preview_cfg(p)}

    def _preview_cfg(self, p):
        """即時預覽需要的設定：運鏡、轉場、結尾漸暗、配樂。"""
        import compose
        from music import music_cfg_safe
        c = compose.vcfg()
        files, _ = __import__("music").music_files(p)
        return {"max_zoom": c["max_zoom"], "pan_zoom": c["pan_zoom"], "crossfade_sec": c["crossfade_sec"],
                "fade_out": c["fade_out_duration_sec"] if c["fade_out_enabled"] else 0,
                "music": music_cfg_safe(), "music_urls": [u for u in (file_url(f) for f in files) if u],
                "speed": c["motion_speed"]}

    @_wrap
    def compose_check(self, name):
        """合成前檢查（不開始合成）：回傳要處理的問題，畫面用對話框列出來。"""
        import compose
        p = _project(name)
        res = {}
        old = sys.stdout
        sys.stdout = io.StringIO()
        try:
            compose.precheck(p, result=res)
        finally:
            sys.stdout = old
        return {"problems": res.get("problems", []), "missing": res.get("missing", []),
                "srt_missing": res.get("srt_missing", False), "audio_changed": res.get("audio_changed", False)}

    @_wrap
    def set_scene_fx(self, name, ids, motion=None, transition=None):
        """個別場景指定運鏡／轉場；傳空字串代表改回「自動」。"""
        import compose
        from scenes import load_scenes, save_scenes
        p = _project(name)
        data = load_scenes(p)
        for s in data["scenes"]:
            if s["scene_id"] in (ids or []):
                if motion is not None:
                    s["fx_motion"] = motion if motion in compose.MOTIONS else ""
                if transition is not None:
                    s["fx_transition"] = transition if transition in compose.TRANSITIONS else ""
        save_scenes(p, data)
        return {}

    # ----- 配樂清單 -----
    def _music_dir(self, kind, name=None):
        return (_project(name).dir / "music") if kind == "project_music" else channel_dir() / "music"

    @_wrap
    def music_list(self, kind, name=None):
        d = self._music_dir(kind, name)
        files = sorted(f for f in d.iterdir() if f.is_file() and f.suffix.lower() in AUDIO_EXTS | {".ogg"}) if d.exists() else []
        return {"files": [{"name": f.name, "url": file_url(f)} for f in files]}

    @_wrap
    def music_delete(self, kind, filename, name=None):
        f = self._music_dir(kind, name) / Path(filename).name
        f.unlink(missing_ok=True)
        return {}

    @_wrap
    def music_order(self, kind, names, name=None):
        """依畫面上的順序重新命名成 01_、02_……（播放順序依檔名）。"""
        import re
        d = self._music_dir(kind, name)
        tmp = []
        for i, n in enumerate(names, 1):
            f = d / Path(n).name
            if f.exists():
                t = d / f"__tmp_{i}_{f.name}"
                f.rename(t)
                tmp.append((t, re.sub(r"^\d{2}_", "", f.name), i))
        for t, base, i in tmp:
            t.rename(d / f"{i:02d}_{base}")
        return {}

    # ----- 一次放入多張自己的圖 -----
    @_wrap
    def plan_own_images(self, name, paths, start_ids=None):
        """檔名有場景編號的放到該場景；其餘依檔名順序，從選取的場景（或第一個）開始往後放。"""
        import re
        p = _project(name)
        scenes = load_json(p.scenes_json, default={}).get("scenes", [])
        ids = [s["scene_id"] for s in scenes]
        idset = {i.upper(): i for i in ids}
        nat = lambda x: [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", Path(x).name)]
        paths = sorted([x for x in paths or [] if Path(x).suffix.lower() in IMG_EXTS], key=nat)
        plan, used, rest = [], set(), []
        for x in paths:
            m = re.search(r"SC\s*0*(\d+)", Path(x).stem, re.I)
            sid = idset.get(f"SC{int(m.group(1)):03d}") if m else None
            if sid and sid not in used:
                plan.append({"path": x, "file": Path(x).name, "scene": sid, "by": "檔名"})
                used.add(sid)
            else:
                rest.append(x)
        order = [i for i in (start_ids or []) if i in ids]
        start = ids.index(order[-1]) + 1 if order else (0 if not start_ids else 0)
        order += [i for i in ids[start:] if i not in order]
        order = [i for i in order if i not in used]
        for x, sid in zip(rest, order):
            plan.append({"path": x, "file": Path(x).name, "scene": sid, "by": "順序"})
        extra = rest[len(order):]
        plan.sort(key=lambda r: ids.index(r["scene"]))
        return {"plan": plan, "unused": [Path(x).name for x in extra]}

    @_wrap
    def set_own_images(self, name, plan):
        p = _project(name)
        n = 0
        for r in plan or []:
            if self.set_own_image(name, r["scene"], r["path"]).get("ok"):
                n += 1
        return {"count": n}

    @_wrap
    def pick_files(self, kind):
        import webview
        types = {"audio": ("音樂 (*.wav;*.mp3;*.m4a;*.flac;*.aac;*.ogg)",),
                 "image": ("圖片 (*.png;*.jpg;*.jpeg;*.webp)",)}.get(kind, ("所有檔案 (*.*)",))
        res = self._window.create_file_dialog(webview.OPEN_DIALOG, allow_multiple=True, file_types=types)
        return {"paths": list(res) if res else []}

    @_wrap
    def keep_images(self, name, ids):
        """「保留舊圖」：描述改過但圖片可以用的場景，標記為已完成，不再提醒。"""
        from scenes import load_scenes, save_scenes, scene_prompt_hash
        p = _project(name)
        data = load_scenes(p)
        n = 0
        for s in data["scenes"]:
            if s["scene_id"] in (ids or []) and common.scene_image(p, s):
                s["image_status"] = STATUS_DONE
                s["image_hash"] = scene_prompt_hash(s)
                s.pop("image_error", None)
                n += 1
        save_scenes(p, data)
        return {"kept": n}

    def _youtube(self, p):
        od = p.dir / "youtube"
        meta = load_json(od / "meta.json", default={}) if (od / "meta.json").exists() else {}
        if not meta.get("thumbnails"):
            return None
        ch = meta.get("chosen") or {}
        thumbs = []
        for i, th in enumerate(meta.get("thumbnails", []), 1):
            f = od / th["thumb_path"] if th.get("thumb_path") else None
            thumbs.append({"no": i, "img": file_url(f) if f and f.exists() else None, "hook": th.get("hook", ""),
                           "error": th.get("art_error", ""), "chosen": th.get("thumb_path") == ch.get("thumb"),
                           "style": th.get("style") or None})
        final = od / "首圖.jpg"
        return {"label": meta.get("series_label", ""), "thumbs": thumbs,
                "final": file_url(final) if final.exists() else None, "confirmed": meta.get("confirmed")}

    def _publish(self, p):
        import publish
        import ytupload
        d = publish.load(p)
        if not d:
            return None
        d["upload"] = ytupload.uploaded(p)
        return d

    def _dub_info(self, p):
        import kaggle_tts
        sp = kaggle_tts.script_path(p)
        if not sp.exists():
            return None
        chapters, chars = kaggle_tts.outline(sp.read_text(encoding="utf-8"))
        td = kaggle_tts.tts_dir(p)
        pend = load_json(td / "pending.json", default={}) if (td / "pending.json").exists() else {}
        return {"chars": chars, "chapters": chapters, "minutes": kaggle_tts.estimate_minutes(chars),
                "pending": bool(pend), "url": pend.get("url", ""), "done": (td / "narration.flac").exists()}

    @_wrap
    def rename_check(self, name):
        return {"name": safe_project_name(name)}

    # ----- 場景 -----
    @_wrap
    def save_prompt(self, name, scene_id, prompt):
        from scenes import load_scenes, save_scenes
        p = _project(name)
        data = load_scenes(p)
        for s in data["scenes"]:
            if s["scene_id"] == scene_id:
                s["image_prompt"] = (prompt or "").strip()
                break
        else:
            raise UserError("找不到這個場景。")
        save_scenes(p, data)
        return {}

    @_wrap
    def set_own_image(self, name, scene_id, path):
        p = _project(name)
        src = Path(path)
        if not src.exists() or src.suffix.lower() not in IMG_EXTS:
            raise UserError("請選擇 PNG、JPG 或 WEBP 圖片。")
        d = p.dir / OWN_IMAGES_DIR
        d.mkdir(exist_ok=True)
        for f in d.iterdir():
            if f.stem.upper() == scene_id.upper():
                f.unlink()
        shutil.copy2(src, d / f"{scene_id}{src.suffix.lower()}")
        return {}

    @_wrap
    def clear_own_image(self, name, scene_id):
        p = _project(name)
        d = p.dir / OWN_IMAGES_DIR
        if d.exists():
            for f in d.iterdir():
                if f.stem.upper() == scene_id.upper():
                    f.unlink()
        return {}

    @_wrap
    def restore(self, name, version):
        p = _project(name)
        v = next((x for x in p.list_versions() if x.name == version), None)
        if not v:
            raise UserError("找不到這個版本。")
        p.restore(v)
        return {}

    # ----- 預覽 -----
    @_wrap
    def subtitle_preview(self, name=None):
        from subburn import preview
        ch = channel_settings()
        a = common.video_aspect(ch)
        w, h = ASPECTS[a]["1080p"]
        p = Project(name) if name and (PROJECTS_DIR / name).exists() else None
        out = channel_dir() / "subtitle_preview.png"
        preview(p, out, w, h, ch)
        return {"url": file_url(out)}

    # ----- 檔案選擇 / 開啟 -----
    @_wrap
    def pick_file(self, kind):
        import webview
        types = {
            "audio": ("音檔 (*.wav;*.mp3;*.m4a;*.flac;*.aac)",),
            "srt": ("字幕檔 (*.srt)",),
            "image": ("圖片 (*.png;*.jpg;*.jpeg;*.webp)",),
            "font": ("字型 (*.ttf;*.otf;*.ttc)",),
            "json": ("Kaggle 金鑰檔 (*.json)",),
            "any": ("所有檔案 (*.*)",),
        }.get(kind, ("所有檔案 (*.*)",))
        res = self._window.create_file_dialog(webview.OPEN_DIALOG, allow_multiple=False, file_types=types)
        if not res:
            return {"path": None}
        return {"path": res[0] if isinstance(res, (list, tuple)) else res}

    @_wrap
    def open(self, what, name=None):
        p = Project(name) if name and (PROJECTS_DIR / name).exists() else None
        target = None
        if what == "project_folder" and p:
            target = p.dir
        elif what == "scenes_txt" and p:
            target = p.scenes_txt
        elif what == "story_txt" and p:
            target = p.dir / "story.txt"
        elif what == "video" and p:
            target = p.final_video
        elif what == "video_location" and p:
            if not p.final_video.exists():
                raise UserError("影片還沒合成。")
            reveal_path(p.final_video)
            return {}
        elif what == "thumb_location" and p:
            f = p.dir / "youtube" / "首圖.jpg"
            if not f.exists():
                raise UserError("還沒有選首圖。")
            reveal_path(f)
            return {}
        elif what == "youtube" and p:
            target = p.dir / "youtube"
        elif what == "images" and p:
            target = p.images_dir
            target.mkdir(exist_ok=True)
        elif what == "my_images" and p:
            target = p.dir / OWN_IMAGES_DIR
            target.mkdir(exist_ok=True)
        elif what == "project_music" and p:
            target = p.dir / "music"
            target.mkdir(exist_ok=True)
        elif what == "shared_music":
            target = channel_dir() / "music"
            target.mkdir(exist_ok=True)
        elif what == "glossary":
            target = channel_dir() / "glossary.txt"
            if not target.exists():
                target.write_text("# 常錯字對照表：每行一筆「辨識錯的字=正確的字」\n", encoding="utf-8")
        elif what == "styles":
            target = common.STYLES_DIR
        elif what == "logs":
            target = common.LOGS_DIR
            target.mkdir(exist_ok=True)
        elif what == "projects_root":
            target = PROJECTS_DIR
            target.mkdir(parents=True, exist_ok=True)
        elif what == "data":
            target = common.DATA_DIR
        if not target or not Path(target).exists():
            raise UserError("找不到要開啟的檔案或資料夾。")
        open_path(target)
        return {}

    @_wrap
    def import_legacy(self):
        """從舊的資料夾版搬影片和設定過來。"""
        if not self._window:
            raise UserError("找不到程式視窗。")
        import webview
        r = self._window.create_file_dialog(webview.FOLDER_DIALOG)
        if not r:
            return {"cancelled": True}
        n_p, n_c = common.import_legacy(r[0] if isinstance(r, (list, tuple)) else r)
        return {"projects": n_p, "channels": n_c}

    # ----- 試用與購買（Mac App Store 版） -----
    def _license_state(self):
        try:
            import store
            return store.status()
        except Exception:
            write_error_log(traceback.format_exc())
            return {"enabled": False, "mode": "unlocked"}

    @_wrap
    def license_info(self):
        import store
        return {"status": store.status(force=True), "products": store.products()}

    @_wrap
    def license_buy(self, kind):
        import store
        if kind not in ("trial", "unlock"):
            raise UserError("不明的項目。")
        r = store.purchase(kind)
        if r.get("result") == "error":
            raise UserError("購買沒有完成：" + (r.get("message") or "請稍後再試。"))
        return {"result": r.get("result"), "status": store.status()}

    @_wrap
    def license_restore(self):
        import store
        r = store.restore()
        if r.get("result") == "error":
            raise UserError("恢復購買沒有完成：" + (r.get("message") or "請稍後再試。"))
        return {"status": store.status()}

    @_wrap
    def export_outputs(self, name):
        """把成品（影片、首圖、字幕）複製到使用者選的資料夾。"""
        if not self._window:
            raise UserError("找不到程式視窗。")
        import webview
        p = _project(name)
        files = []
        if (p.dir / "final_video.mp4").exists():
            files.append((p.dir / "final_video.mp4", f"{name}.mp4"))
        yt = p.dir / "youtube"
        if (yt / "首圖.jpg").exists():
            files.append((yt / "首圖.jpg", "首圖.jpg"))
        elif yt.exists():
            files += [(f, f.name) for f in sorted(yt.glob("首圖*.jpg"))]
        if (p.dir / "subtitles.srt").exists():
            files.append((p.dir / "subtitles.srt", f"{name}.srt"))
        if not files:
            raise UserError("還沒有可以匯出的成品，請先合成影片或產生首圖。")
        r = self._window.create_file_dialog(webview.FOLDER_DIALOG)
        if not r:
            return {"cancelled": True}
        dst = Path(r[0] if isinstance(r, (list, tuple)) else r) / name
        dst.mkdir(parents=True, exist_ok=True)
        for src, fn in files:
            shutil.copy2(src, dst / fn)
        open_path(dst)
        return {"count": len(files), "folder": str(dst)}

    @_wrap
    def open_url(self, url):
        if not url.startswith("https://"):
            return {}
        if sys.platform == "darwin":
            try:
                from AppKit import NSWorkspace
                from Foundation import NSURL
                NSWorkspace.sharedWorkspace().openURL_(NSURL.URLWithString_(url))
                return {}
            except Exception:
                pass
        import webbrowser
        webbrowser.open(url)
        return {}

    # ----- 背景工作 -----
    @_wrap
    def run(self, step, name=None, args=None):
        args = args or {}
        import store
        store.require()
        p = _project(name) if name else None
        label, fn = self._step(step, p, args)
        if p:
            _set_current(p.name)
        jid = RUNNER.start(step, label, fn)
        RUNNER.job.project = p.name if p else None
        return {"job": jid}

    def _step(self, step, p, args):
        if not p:
            raise UserError("請先開啟一個專案。")
        if step == "audioprep":
            import audioprep
            return "整理旁白音檔", lambda: audioprep.run(p, open_path)
        if step == "transcribe":
            from transcribe import transcribe
            return "語音辨識", lambda: transcribe(p)
        if step == "import_srt":
            import srtimport
            return "匯入字幕檔", lambda: srtimport.import_srt(p, args.get("path"))
        if step == "scenes":
            from scenes import make_scenes

            def go():
                try:
                    make_scenes(p, force=bool(args.get("force")))
                except UserError as e:
                    if str(e) != "EXISTS":
                        raise
                    print("已經有場景清單。重新切分會產生新的場景編號，已寫好的描述與圖片對應會失效（舊版本會保存在 history）。")
                    if common.confirm("確定要重新切分嗎？"):
                        make_scenes(p, force=True)
            return "切分場景", go
        if step == "sync_txt":
            from scenes import sync_from_txt
            return "讀取修改後的場景清單", lambda: sync_from_txt(p)
        if step == "story":
            import story
            return "產生內容設定", lambda: story.generate(p)
        if step == "describe":
            from describe import describe
            return "撰寫畫面描述", lambda: describe(p, overwrite=bool(args.get("overwrite")))
        if step == "samples":
            import imagegen
            return "生成樣張", lambda: imagegen.samples(p, page=False)
        if step == "compare":
            import imagegen
            return "比較圖片模型", lambda: imagegen.compare_models(p, page=False)
        if step == "approve_bulk":
            import imagegen

            def go():
                imagegen.approve_samples(p)
                print("✔ 畫風已確認，開始生成全部圖片。")
                imagegen.bulk(p)
            return "生成全部圖片", go
        if step in ("bulk", "fetch"):
            import imagegen
            fn = {"bulk": imagegen.bulk, "fetch": imagegen.fetch}[step]
            label = {"bulk": "生成全部圖片", "fetch": "取回批次生成結果"}[step]
            return label, lambda: fn(p)
        if step == "auto":
            return "自動跑到樣張", lambda: self._auto(p, args.get("srt"))
        if step == "regen":
            import imagegen
            ids = [i for i in args.get("ids", []) if i]
            if not ids:
                raise UserError("請先選擇要重生的場景。")
            return f"重生 {len(ids)} 張圖片", lambda: imagegen.regenerate(p, ids)
        if step == "compose":
            import compose
            return "合成影片", lambda: compose.compose(p, allow_missing=bool(args.get("allow_missing")))
        if step == "youtube":
            import youtube
            return "產生首圖", lambda: youtube.run(p, None, mode=args.get("mode") or "all",
                                                variants=args.get("variants"))
        if step == "dub":
            return "AI 配音＋上架資料", lambda: self._dub(p, bool(args.get("samples")))
        if step == "publish":
            import publish
            return "產生標題與說明欄", lambda: publish.generate(p)
        if step == "upload":
            import publish
            import ytupload

            def go():
                f = publish.save_final(p, args.get("title"), args.get("description"), args.get("tags"))
                return ytupload.upload(p, f["title"], f["description"], f["tags"],
                                       args.get("privacy") or "schedule", args.get("publish_at") or "")
            return "上傳到 YouTube", go
        raise UserError("不認識的動作。")

    def _dub(self, p, samples=False):
        """貼稿配音：Kaggle 配音 → 匯入音檔與字幕 → 場景 → 內容設定 → 標題／首圖大字／說明欄／標籤 → 3 張首圖（→ 樣張）。"""
        import kaggle_tts
        import publish
        import srtimport
        import story as story_mod
        import youtube
        from scenes import make_scenes
        cancelled = lambda: bool(RUNNER.job and RUNNER.job.cancelled)
        print("【1/5】AI 配音（Kaggle）")
        td = kaggle_tts.run(p, cancelled)
        print("\n【2/5】匯入配音與字幕")
        self._import_audio(p, td / "narration.flac")
        srtimport.import_srt(p, td / "subtitles.srt")
        print("\n【3/5】切分場景、產生內容設定")
        if not p.scenes_json.exists():
            make_scenes(p)
        if not story_mod.story_path(p).exists():
            story_mod.generate(p)
        print("\n【4/5】標題、說明欄、標籤")
        publish.generate(p)
        print("\n【5/5】首圖（3 張）")
        try:
            youtube.run(p, None, mode="all", variants=3)
        except UserError as e:
            print(f"  ⚠ 首圖沒有完成：{e}（可以之後在「⑥ 上架」重新產生）")
        if samples:
            print("\n【接著】畫面描述與樣張")
            self._auto(p)
        print("\n✔ 完成！請到「⑥ 上架」挑標題、首圖，確認說明欄與標籤。")

    def _auto(self, p, srt=None):
        """字幕 → 場景 → 畫面描述 → 樣張，一路跑完（沒超過預算就不再詢問）。"""
        import imagegen
        from describe import describe
        from scenes import make_scenes
        from transcribe import transcribe
        if srt:
            import srtimport
            print("【1/4】匯入字幕檔")
            srtimport.import_srt(p, srt)
        elif not p.srt.exists():
            print("【1/4】產生字幕")
            transcribe(p)
        if not p.scenes_json.exists():
            print("\n【2/4】切分場景")
            make_scenes(p)
        print("\n【3/4】撰寫畫面描述")
        describe(p)
        if channel_settings().get("image", {}).get("skip_samples"):
            print("\n✔ 已完成到畫面描述（這支影片設定為跳過樣張）。")
            return
        print("\n【4/4】生成樣張")
        imagegen.AUTO_CONFIRM = True
        try:
            imagegen.samples(p, page=False)
        finally:
            imagegen.AUTO_CONFIRM = False

    @_wrap
    def job(self, since=0, rev=-1):
        return RUNNER.status(since, rev)

    @_wrap
    def answer(self, pid, value):
        RUNNER.answer(pid, value)
        return {}

    @_wrap
    def cancel(self):
        RUNNER.cancel()
        return {}

    # ----- 新影片 -----
    @_wrap
    def close_project(self):
        common.ACTIVE_PROJECT = None
        return {}

    @_wrap
    def new_video_defaults(self, audio_path=None):
        """「新影片設定」視窗的初始值：頻道預設值 + 依旁白長度估計場景數與費用。"""
        ch = channel_settings(project=None)
        img = ch.get("image", {})
        sub = ch.get("subtitle_burn", {})
        import content_types
        ctype = (ch.get("content") or {}).get("type") or content_types.DEFAULT_TYPE
        out = {"name": time.strftime("%Y%m%d") + "_" + (Path(audio_path).stem[:30] if audio_path else "影片"),
               "content_type": ctype if ctype in content_types.TYPES else content_types.DEFAULT_TYPE,
               "content_types": content_types.public_list(), "people_opts": content_types.people_list(),
               "style": ch.get("style", {}).get("preset", ""), "model": img.get("model"),
               "resolution": img.get("resolution", "1K"), "skip_samples": bool(img.get("skip_samples")),
               "burn": bool(sub.get("enabled", False)), "money": self._money(ch), "duration": None}
        if audio_path and Path(audio_path).exists():
            try:
                import srtimport
                out["duration"] = srtimport.audio_duration(audio_path)
            except Exception:
                pass
        return out

    @_wrap
    def new_video_estimate(self, duration, model, resolution, target_sec=None):
        import imagegen
        ch = channel_settings(project=None)
        sc = ch.get("scenes", {})
        target = float(target_sec or (sc.get(sc.get("pacing", "normal")) or {}).get("target_sec", 15))
        n = max(1, round((duration or 0) / target)) if duration else None
        batch = imagegen.provider_supports_batch(model) and ch.get("image", {}).get("bulk_mode", "batch") == "batch"
        each = imagegen.price_usd(model, "batch" if batch else "standard", resolution, common.video_aspect(ch))
        m = common.money_cfg(ch)
        total = None if each is None or n is None else each * n * 1.3   # 含樣張與約三成重生
        return {"scenes": n, "total_usd": total, "total": None if total is None else round(total * m["rate"], 2),
                "text": common.fmt_money(total, m) if total is not None else "未知"}

    # ----- AI 配音（Kaggle）與上架資料 -----
    @_wrap
    def tts_status(self):
        import kaggle_tts
        return kaggle_tts.status()

    @_wrap
    def tts_set_kaggle(self, path):
        import kaggle_tts
        user, key = kaggle_tts.parse_kaggle_json(path)
        if not save_api_key(key, kaggle_tts.KEY_ENV):
            raise UserError("這台電腦沒辦法加密保存金鑰（找不到系統金鑰管理）。")
        kaggle_tts.save_cfg({"kaggle_user": user})
        return kaggle_tts.status()

    @_wrap
    def tts_set_token(self, user, token):
        import kaggle_tts
        user, token = (user or "").strip(), (token or "").strip()
        if not user or len(token) < 16:
            raise UserError("請填 Kaggle 使用者名稱和金鑰。")
        if not save_api_key(token, kaggle_tts.KEY_ENV):
            raise UserError("這台電腦沒辦法加密保存金鑰（找不到系統金鑰管理）。")
        kaggle_tts.save_cfg({"kaggle_user": user})
        return kaggle_tts.status()

    @_wrap
    def tts_set_voice(self, path, ref_text):
        import kaggle_tts
        kaggle_tts.set_voice(path, ref_text)
        return kaggle_tts.status()

    @_wrap
    def tts_save(self, values):
        import kaggle_tts
        kaggle_tts.save_cfg(values or {})
        return kaggle_tts.status()

    @_wrap
    def tts_outline(self, script):
        import kaggle_tts
        chapters, chars = kaggle_tts.outline(script)
        return {"chapters": chapters, "chars": chars, "minutes": kaggle_tts.estimate_minutes(chars)}

    @_wrap
    def create_dub_video(self, opts):
        """貼稿配音：建立影片（還沒有音檔）、存稿件，之後由「dub」步驟配音。"""
        import kaggle_tts
        script = (opts.get("script") or "").strip()
        chapters, chars = kaggle_tts.outline(script)
        if chars < 20:
            raise UserError("稿件太短了，請貼上完整稿件。")
        if not kaggle_tts.status()["ready"]:
            raise UserError("AI 配音還沒設定完成：請先到「設定 → AI 配音」設定 Kaggle 金鑰與參考音。")
        opts = dict(opts)
        opts.pop("audio", None)
        r = self.create_video(opts)
        if not r.get("ok", True):
            raise UserError(r.get("error", "建立影片失敗。"))
        p = Project(r["name"])
        kaggle_tts.script_path(p).write_text(script + "\n", encoding="utf-8")
        return r

    @_wrap
    def delete_project(self, name):
        """刪除影片：整個資料夾移到資源回收筒（不行的話移到影片資料夾裡的「_已刪除」）。"""
        p = _project(name)
        j = RUNNER.job
        if RUNNER.busy() and getattr(j, "project", None) == p.name:
            raise UserError(f"「{j.label}」還在處理這支影片，請等它完成或先取消。")
        where = _trash(p.dir)
        st = load_state()
        if st.get("current_project") == p.name:
            st.pop("current_project", None)
            save_state(st)
            common.ACTIVE_PROJECT = None
        return {"where": where}

    @_wrap
    def publish_pick_hook(self, name, index):
        import publish
        return publish.pick_hook(_project(name), int(index))

    @_wrap
    def publish_reject(self, name, reason):
        import publish
        return publish.reject(_project(name), reason)

    @_wrap
    def yt_status(self):
        import ytupload
        return ytupload.status()

    @_wrap
    def yt_set_client(self, path):
        import ytupload
        return ytupload.set_client(path)

    @_wrap
    def yt_login(self):
        import ytupload
        return ytupload.login()

    @_wrap
    def yt_logout(self):
        import ytupload
        return ytupload.logout()

    @_wrap
    def publish_save(self, name, title, description, tags):
        import publish
        return publish.save_final(_project(name), title, description, tags)

    @_wrap
    def create_video(self, opts):
        """「新影片設定」按開始：建立影片、複製旁白、寫入這支影片自己的設定。"""
        name = safe_project_name((opts.get("name") or "").strip() or time.strftime("%Y%m%d") + "_影片")
        p = Project(name)
        if p.exists() and any(p.audio_dir.glob("*")):
            raise UserError(f"已經有叫「{name}」的影片了，請換一個名稱。")
        p.create()
        common.ACTIVE_PROJECT = None
        common.ensure_project_settings(name)
        _set_current(name)
        if opts.get("audio"):
            self._import_audio(p, opts["audio"])
        ch = channel_settings()
        if opts.get("style"):
            ch.setdefault("style", {}).update({"preset": opts["style"], "custom_prompt": "", "custom_negative": ""})
            ch["style"].pop("style_prompt", None)
            ch["style"].pop("negative_prompt", None)
        img = ch.setdefault("image", {})
        if opts.get("model"):
            img["model"] = opts["model"]
            import imagegen
            img["provider"] = imagegen.model_entry(opts["model"]).get("provider", "gemini")
        if opts.get("resolution"):
            img["resolution"] = opts["resolution"]
        if "skip_samples" in opts:
            img["skip_samples"] = bool(opts["skip_samples"])
        if opts.get("budget"):
            img["budget_usd"] = float(opts["budget"]) / common.money_cfg(ch)["rate"]
            img.pop("budget_per_video_twd", None)
        if "burn" in opts:
            ch.setdefault("subtitle_burn", {})["enabled"] = bool(opts["burn"])
        self._apply_content(ch, opts.get("content_type"), opts.get("people"), opts.get("target_sec"))
        save_channel_settings(ch)
        if opts.get("as_default"):
            save_channel_settings(ch, project=None)
        return {"name": name}

    def _apply_content(self, ch, type_id, people=None, target_sec=None):
        """套用內容類型的預設值：每張圖幾秒、是否剪「重來」、結尾漸暗。"""
        import content_types
        t = content_types.get(type_id)
        tid = type_id if type_id in content_types.TYPES else content_types.DEFAULT_TYPE
        d = t["defaults"]
        ch["content"] = {"type": tid, "people": people if people in content_types.PEOPLE else d["people"]}
        sec = float(target_sec or d["target_sec"])
        sc = ch.setdefault("scenes", {})
        sc["custom"] = {"min_sec": round(sec * 0.65, 1), "target_sec": sec, "max_sec": round(sec * 1.35, 1)}
        sc["pacing"] = "custom"
        ch.setdefault("audio_prep", {})["retake_cut"] = bool(d["retake_cut"])
        ch.setdefault("video", {})["fade_out_enabled"] = bool(d["fade_out"])

    # ----- 樣張 -----
    @_wrap
    def use_model(self, model):
        self._save_settings("image", {"model": model})
        return {}

    # ----- 字幕編輯 -----
    @_wrap
    def save_cues(self, name, cues):
        from transcribe import write_srt
        p = _project(name)
        clean = []
        for q in cues or []:
            t = str(q.get("text", "")).strip()
            if t:
                clean.append({"start": float(q["start"]), "end": float(q["end"]), "text": t})
        if not clean:
            raise UserError("字幕不能全部清空。")
        write_srt(p.srt, clean)
        return {"count": len(clean)}

    @_wrap
    def glossary(self):
        f = channel_dir() / "glossary.txt"
        return {"text": f.read_text(encoding="utf-8-sig") if f.exists() else ""}

    @_wrap
    def save_glossary(self, text):
        (channel_dir() / "glossary.txt").write_text(text or "", encoding="utf-8")
        return {}

    # ----- 內容設定 -----
    @_wrap
    def story(self, name):
        import story as story_mod
        p = _project(name)
        return {"story": story_mod.parse_story(story_mod.story_path(p))}

    @_wrap
    def save_story(self, name, data):
        import re
        import story as story_mod
        p = _project(name)
        acts = []
        for a in data.get("acts", []):
            m = re.search(r"(SC\d+)\s*[-–~～至到]\s*(SC\d+)", a.get("range", ""), re.I)
            if not m:
                raise UserError(f"幕「{a.get('title', '')}」的範圍要寫成 SC001-SC030 這樣。")
            acts.append({"title": a.get("title", "").strip(), "start_scene": m.group(1).upper(),
                         "end_scene": m.group(2).upper(), "setting": a.get("setting", "").strip(),
                         "palette": a.get("palette", "").strip()})
        chars = [{"name": c["name"].strip(), "description": c.get("description", "").strip()}
                 for c in data.get("characters", []) if c.get("name", "").strip()]
        story_mod.write_story(story_mod.story_path(p), {"summary": data.get("summary", ""), "characters": chars,
                                                        "acts": acts})
        return {}

    # ----- 波形 -----
    @_wrap
    def waveform(self, name, n=600):
        import subprocess
        import numpy as np
        p = _project(name)
        a = p.find_audio()
        cache = p.dir / "_waveform.json"
        key = f"{a.name}|{int(a.stat().st_mtime)}|{n}"
        c = load_json(cache, default={}) if cache.exists() else {}
        if c.get("key") == key:
            return {"peaks": c["peaks"], "duration": c["duration"]}
        from audioprep import ffmpeg_exe
        flags = 0x08000000 if os.name == "nt" else 0
        r = subprocess.run([ffmpeg_exe(), "-hide_banner", "-nostats", "-i", str(a), "-ac", "1", "-ar", "1000",
                            "-f", "f32le", "-"], capture_output=True, creationflags=flags)
        x = np.frombuffer(r.stdout, dtype="<f4")
        if not len(x):
            raise UserError("讀不到音檔內容。")
        dur = len(x) / 1000
        k = max(1, len(x) // n)
        x = np.abs(x[: k * (len(x) // k)]).reshape(-1, k).max(axis=1)
        x = (x / (x.max() or 1)).round(3).tolist()
        common.save_json(cache, {"key": key, "peaks": x, "duration": dur})
        return {"peaks": x, "duration": dur}

    # ----- 上架 -----
    @_wrap
    def youtube_pick(self, name, thumb, title=None):
        import youtube
        p = _project(name)
        meta = load_json(p.dir / "youtube" / "meta.json", default={})
        if not meta.get("thumbnails"):
            raise UserError("還沒有首圖。")
        youtube.choose(p, meta, int(thumb))
        return {}

    @_wrap
    def thumb_settings(self):
        import youtube
        t = youtube.yt_cfg()["thumbnail"]
        return {"thumb": {k: t.get(k) for k in list(youtube.DEFAULT_YT["thumbnail"]) + ["stroke_width"]}}

    @_wrap
    def thumb_preview(self, name, no, hook, label, overrides):
        """首圖即時預覽：用目前的設定（加上畫面上還沒存的修改）排版一張，不花錢、不覆蓋正式首圖。"""
        import youtube
        p = _project(name)
        od = p.dir / "youtube"
        meta = load_json(od / "meta.json", default={})
        th = meta.get("thumbnails", [])[int(no) - 1]
        if not th.get("art_path"):
            raise UserError("這張首圖沒有畫面。")
        tcfg = youtube.thumb_style(youtube.yt_cfg()["thumbnail"], th)
        tcfg.update(overrides or {})
        main, fb, _ = youtube.load_fonts(tcfg)
        dst = od / "_preview.jpg"
        miss = youtube.compose_thumbnail(od / th["art_path"], hook, label, (main, fb), tcfg, dst)
        return {"url": file_url(dst), "missing": "".join(sorted(set(miss)))}

    @_wrap
    def youtube_relayout(self, name, hooks, label, style=None):
        import youtube
        p = _project(name)
        od = p.dir / "youtube"
        meta = load_json(od / "meta.json", default={})
        if not meta:
            raise UserError("還沒有首圖。")
        meta["series_label"] = str(label or "").strip()
        for th, h in zip(meta["thumbnails"], hooks or []):
            th["hook"] = str(h).strip()
            if style:
                th["style"] = dict(style)
        missing = youtube.make_thumbnails(p, meta, youtube.yt_cfg(), quiet=True)
        common.save_json(od / "meta.json", meta)
        if meta.get("chosen"):
            i = next((k for k, t in enumerate(meta["thumbnails"], 1) if t.get("thumb_path") == meta["chosen"]["thumb"]), 1)
            youtube.choose(p, meta, i)
        return {"missing": "".join(sorted(missing)), "youtube": self._youtube(p)}

    @_wrap
    def youtube_apply_one(self, name, no, hook, label, style):
        """只重新排版這一張首圖（文字＋樣式存在這張），其他張不動。"""
        import youtube
        p = _project(name)
        od = p.dir / "youtube"
        meta = load_json(od / "meta.json", default={})
        if not meta.get("thumbnails"):
            raise UserError("還沒有首圖。")
        i = int(no)
        th = meta["thumbnails"][i - 1]
        if not th.get("art_path"):
            raise UserError("這張首圖沒有畫面。")
        th["hook"] = str(hook or "").strip()
        th["style"] = dict(style or {})
        meta["series_label"] = str(label or "").strip()
        missing = youtube.compose_one(p, meta, i, youtube.yt_cfg()["thumbnail"])
        meta.pop("confirmed", None)
        common.save_json(od / "meta.json", meta)
        if (meta.get("chosen") or {}).get("thumb") == th.get("thumb_path"):
            youtube.choose(p, meta, i)
        return {"missing": "".join(sorted(set(missing))), "youtube": self._youtube(p)}

    @_wrap
    def youtube_confirm(self, name):
        p = _project(name)
        od = p.dir / "youtube"
        meta = load_json(od / "meta.json", default={})
        if not (od / "首圖.jpg").exists():
            raise UserError("還沒有選首圖。")
        meta["confirmed"] = {"thumb": (meta.get("chosen") or {}).get("thumb"), "time": time.strftime("%Y-%m-%d %H:%M")}
        common.save_json(od / "meta.json", meta)
        return {"youtube": self._youtube(p)}

    @_wrap
    def youtube_save_as(self, name):
        """另存首圖：選位置存一份。"""
        if not self._window:
            raise UserError("找不到程式視窗。")
        import webview
        p = _project(name)
        src = p.dir / "youtube" / "首圖.jpg"
        if not src.exists():
            raise UserError("還沒有選首圖。")
        r = self._window.create_file_dialog(webview.SAVE_DIALOG, save_filename=f"{p.name}_首圖.jpg",
                                            file_types=("JPEG 圖片 (*.jpg)",))
        if not r:
            return {"cancelled": True}
        dst = Path(r[0] if isinstance(r, (list, tuple)) else r)
        if dst.suffix.lower() not in (".jpg", ".jpeg"):
            dst = dst.with_suffix(".jpg")
        shutil.copy2(src, dst)
        return {"path": str(dst)}

    # ----- 拖曳或選擇的檔案 -----
    @_wrap
    def add_files(self, kind, paths, name=None):
        """把檔案複製到對應的資料夾：shared_music / project_music / reference。"""
        paths = [Path(x) for x in (paths or []) if x]
        if kind == "shared_music":
            dest, exts = channel_dir() / "music", AUDIO_EXTS | {".ogg"}
        elif kind == "project_music":
            dest, exts = _project(name).dir / "music", AUDIO_EXTS | {".ogg"}
        elif kind == "reference":
            dest, exts = self._ref_dir(), set(IMG_EXTS)
        else:
            raise UserError("不認識的檔案類型。")
        dest.mkdir(parents=True, exist_ok=True)
        ok = [f for f in paths if f.exists() and f.suffix.lower() in exts]
        for f in ok:
            shutil.copy2(f, dest / f.name)
        skipped = len(paths) - len(ok)
        return {"added": len(ok), "skipped": skipped}

    # ----- 頻道畫風參考圖 -----
    def _ref_dir(self):
        ch = channel_settings()
        st = ch.get("style", {})
        return channel_dir() / st.get("references_folder", "references")

    def _references(self):
        d = self._ref_dir()
        if not d.exists():
            return []
        return [{"name": f.name, "url": file_url(f)} for f in sorted(d.iterdir())
                if f.is_file() and f.suffix.lower() in IMG_EXTS]

    @_wrap
    def delete_reference(self, filename):
        f = self._ref_dir() / Path(filename).name
        if f.exists():
            f.unlink()
        return {"references": self._references()}

    # ----- 字型 -----
    @_wrap
    def fonts(self):
        return {"fonts": list_fonts()}

    # ----- 上傳一張圖，自動寫出風格 -----
    @_wrap
    def describe_style(self, path):
        src = Path(path)
        if not src.exists() or src.suffix.lower() not in IMG_EXTS:
            raise UserError("請選擇 PNG、JPG 或 WEBP 圖片。")
        key = get_api_key()
        if not key:
            raise UserError("這個功能需要 Gemini API 金鑰，請先到「設定」貼上。")
        from google import genai
        from google.genai import types
        client = genai.Client(api_key=key)
        model = app_settings().get("llm", {}).get("model", "gemini-3.5-flash")
        prompt = (
            "你是插畫美術指導。請分析這張圖的『畫風』（不是內容），寫成可以讓 AI 畫出同樣風格的設定。"
            "只描述畫法、線條、上色方式、質感、配色、光線與氛圍，不要寫畫面裡的具體物件、角色或地點。"
            "只輸出 JSON：{\"name_zh\": \"4–8 字的中文風格名稱\", \"name_en\": \"English style name\", "
            "\"desc_zh\": \"60–90 字的繁體中文說明\", \"style_prompt\": \"80–130 words English style prompt\", "
            "\"negative_prompt\": \"comma-separated English list of things to avoid, include text, watermark, signature\"}")
        mime = mimetypes.guess_type(str(src))[0] or "image/png"
        resp = client.models.generate_content(
            model=model, contents=[types.Part.from_bytes(data=src.read_bytes(), mime_type=mime), prompt],
            config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.4))
        try:
            out = json.loads(resp.text or "{}")
        except json.JSONDecodeError:
            raise UserError("分析結果的格式不正確，請再試一次。")
        return {"style": {k: str(out.get(k, "")).strip() for k in
                          ("name_zh", "name_en", "desc_zh", "style_prompt", "negative_prompt")}}

    @_wrap
    def save_style(self, style, image_path=None):
        import re
        from PIL import Image
        name = (style.get("name_zh") or "").strip()
        if not name or not (style.get("style_prompt") or "").strip():
            raise UserError("請填寫風格名稱與英文畫風描述。")
        slug = re.sub(r"[^a-z0-9]+", "-", (style.get("name_en") or "").lower()).strip("-")[:30] or time.strftime("%m%d%H%M%S")
        common.STYLES_DIR.mkdir(parents=True, exist_ok=True)
        sid = f"custom-{slug}"
        n = 2
        while (common.STYLES_DIR / f"{sid}.json").exists() and style.get("id") != sid:
            sid = f"custom-{slug}-{n}"
            n += 1
        thumb = ""
        if image_path and Path(image_path).exists():
            im = Image.open(image_path).convert("RGB")
            w, h = im.size
            th = round(w * 9 / 16)
            if th < h:
                top = (h - th) // 2
                im = im.crop((0, top, w, top + th))
            im.resize((800, 450), Image.LANCZOS).save(common.STYLES_DIR / f"{sid}.jpg", quality=86)
            thumb = f"{sid}.jpg"
        data = {"id": sid, "name_zh": name, "name_en": style.get("name_en", ""), "desc_zh": style.get("desc_zh", ""),
                "thumb": thumb, "builtin": False, "style_prompt": style["style_prompt"].strip(),
                "negative_prompt": (style.get("negative_prompt") or "").strip()}
        common.save_json(common.STYLES_DIR / f"{sid}.json", data)
        self.save_settings("style", {"preset": sid, "custom_prompt": "", "custom_negative": ""})
        return {"id": sid}

    @_wrap
    def delete_style(self, style_id):
        s_ = common.get_style(style_id)
        if not s_ or s_.get("builtin"):
            raise UserError("內建風格不能刪除。")
        (common.STYLES_DIR / f"{style_id}.json").unlink(missing_ok=True)
        if s_.get("thumb"):
            (common.STYLES_DIR / s_["thumb"]).unlink(missing_ok=True)
        ch = channel_settings()
        if ch.get("style", {}).get("preset") == style_id:
            ch["style"]["preset"] = "pastel-storybook"
            save_channel_settings(ch)
        return {}

    # ----- 費用預估 -----
    @_wrap
    def estimate(self, name=None):
        import imagegen
        ch = channel_settings()
        cfg = imagegen.img_cfg(ch)
        entry = imagegen.model_entry(cfg["model"])
        batch_ok = imagegen.provider_supports_batch(cfg["model"])
        mode = "batch" if cfg.get("bulk_mode") == "batch" and batch_ok else "standard"
        count = None
        if name and (PROJECTS_DIR / name).exists():
            p = Project(name)
            if p.scenes_json.exists():
                data = load_json(p.scenes_json, default={})
                own = own_images(p)
                count = sum(1 for s in data.get("scenes", []) if s.get("image_status") != STATUS_DONE
                            and s["scene_id"].upper() not in own)
        each = imagegen.price_usd(cfg["model"], mode, cfg["resolution"], common.video_aspect(ch))
        mny = common.money_cfg(ch)
        rate = mny["rate"]
        prov = entry.get("provider", "gemini")
        pinfo = models_catalog().get("image_providers", {}).get(prov, {})
        note = entry.get("price_note", "")
        if each is None and entry.get("live_price"):
            note = "設定 fal 金鑰後會即時查詢價格" if not get_api_key(pinfo.get("api_key_env")) else "fal 目前查不到這個模型的價格，請確認模型代號"
        return {"each_usd": each, "each_twd": None if each is None else round(each * rate, 2),
                "count": count, "total_twd": None if each is None or count is None else round(each * rate * count),
                "mode": mode, "batch_ok": batch_ok, "live": bool(entry.get("live_price")),
                "checked": entry.get("prices_checked", ""), "pricing_url": pinfo.get("pricing_url", ""),
                "note": note, "refs": bool(entry.get("supports_references", True)),
                "provider": prov, "key_set": bool(get_api_key(pinfo.get("api_key_env"))),
                "each_text": common.fmt_money(each, mny, 2) if each is not None else "未知",
                "total_text": common.fmt_money(each * count, mny) if each is not None and count is not None else "未知",
                "symbol": mny["symbol"]}

    # ----- 字幕（給預覽疊字用） -----
    @_wrap
    def cues(self, name):
        from transcribe import read_srt
        p = _project(name)
        if not p.srt.exists():
            return {"cues": []}
        return {"cues": [{"start": q["start"], "end": q["end"], "text": q["text"]} for q in read_srt(p.srt)]}

    @_wrap
    def subtitle_preview_scene(self, name, scene_id=None):
        """用實際的合成程式，把字幕畫在這個場景的圖上（精確預覽）。"""
        import cv2
        import numpy as np
        from subburn import Burner, sub_cfg
        ch = channel_settings()
        a = common.video_aspect(ch)
        W, H = ASPECTS[a]["1080p"]
        p = _project(name)
        frame = np.zeros((H, W, 3), dtype="uint8")
        frame[:] = (90, 60, 40)
        text, t0 = "小狐狸提著燈籠，慢慢走進月光森林", 0.0
        if p.scenes_json.exists():
            data = load_json(p.scenes_json, default={})
            sc = next((s for s in data.get("scenes", []) if s["scene_id"] == scene_id), None) or (data.get("scenes") or [None])[0]
            if sc:
                img = common.scene_image(p, sc)
                if img:
                    from compose import load_image
                    im = load_image(img)
                    h0, w0 = im.shape[:2]
                    sc_ = max(W / w0, H / h0)
                    im = cv2.resize(im, (round(w0 * sc_), round(h0 * sc_)), interpolation=cv2.INTER_AREA)
                    y = (im.shape[0] - H) // 2
                    x = (im.shape[1] - W) // 2
                    frame = im[y:y + H, x:x + W].copy()
                t0 = float(sc.get("start_time") or 0)
                if p.srt.exists():
                    from transcribe import read_srt
                    cues = read_srt(p.srt)
                    q = next((q for q in cues if q["end"] > t0 + 0.05), None)
                    if q:
                        text = q["text"]
        c = sub_cfg(ch)
        c["enabled"] = True
        b = Burner([{"start": 0, "end": 10, "text": text}], c, W, H)
        frame = b.apply(frame, 1.0)
        out = channel_dir() / "subtitle_preview.png"
        ok, buf = cv2.imencode(".png", frame)
        if ok:
            buf.tofile(str(out))
        return {"url": file_url(out)}


# ---------- 已安裝的字型 ----------

_FONT_CACHE = None


def _font_files():
    files = set()
    if sys.platform == "win32":
        import winreg
        windir = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
        for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            try:
                with winreg.OpenKey(root, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts") as k:
                    i = 0
                    while True:
                        try:
                            _, val, _ = winreg.EnumValue(k, i)
                        except OSError:
                            break
                        i += 1
                        f = Path(val)
                        if not f.is_absolute():
                            f = windir / f
                        files.add(f)
            except OSError:
                pass
    else:
        from youtube import _font_dirs
        for d in _font_dirs():
            files.update(d.rglob("*"))
    return [f for f in files if f.suffix.lower() in (".ttf", ".otf", ".ttc") and f.exists()]


def _has_glyph(ft, ch):
    """字型裡有沒有這個字：跟一個一定不存在的字比，畫出來一樣就代表沒有（只是方框）。"""
    from PIL import Image, ImageDraw

    def draw(c):
        im = Image.new("L", (48, 48), 0)
        ImageDraw.Draw(im).text((4, 2), c, font=ft, fill=255)
        return im.tobytes()
    a = draw(ch)
    return any(a) and a != draw("\U000F8888")


_CJK_FONT = None


def _has_cjk_font():
    """這台電腦有沒有可以顯示中文的字型（英文版 Windows 有時沒有裝）。結果只算一次。"""
    global _CJK_FONT
    if _CJK_FONT is None:
        from subburn import FALLBACK_FONTS
        names = {n.lower() for n in FALLBACK_FONTS}
        files = _font_files()
        _CJK_FONT = any(f.name.lower() in names for f in files)
        if not _CJK_FONT:
            try:
                _CJK_FONT = any(x["cjk"] for x in list_fonts())
            except Exception:
                _CJK_FONT = True     # 判斷不出來就不要誤報
    return _CJK_FONT


def list_fonts():
    """回傳 [{path, family, style, cjk}]：能顯示中文的排前面。結果快取在 settings\\fonts_cache.json。"""
    global _FONT_CACHE
    if _FONT_CACHE is not None:
        return _FONT_CACHE
    from PIL import ImageFont
    cache_file = common.SETTINGS_DIR / "fonts_cache.json"
    cache = load_json(cache_file, default={}) if cache_file.exists() else {}
    out, seen, new_cache = [], set(), {}
    for f in _font_files():
        key = f"{f}|{int(f.stat().st_mtime)}"
        info = cache.get(key)
        if info is None:
            try:
                ft = ImageFont.truetype(str(f), 32)
                fam, sty = ft.getname()
                cjk = _has_glyph(ft, "中")
                info = {"family": fam, "style": sty, "cjk": bool(cjk)}
            except Exception:
                info = {"family": "", "style": "", "cjk": False}
        new_cache[key] = info
        if not info["family"]:
            continue
        sig = (info["family"], info["style"])
        if sig in seen:
            continue
        seen.add(sig)
        out.append({"path": str(f), **info})
    try:
        common.save_json(cache_file, new_cache)
    except Exception:
        pass
    out.sort(key=lambda x: (not x["cjk"], x["family"].lower(), x["style"] not in ("Regular", "Normal", "Medium"), x["style"]))
    _FONT_CACHE = out
    return out
