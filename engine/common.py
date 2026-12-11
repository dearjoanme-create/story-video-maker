"""共用工具：路徑、設定檔、時間格式、雜湊、紀錄。"""
import hashlib
import json
import logging
import os
import re
import shutil
import sys
import time
from pathlib import Path

APP_NAME = "Story Video Maker"
APP_VERSION = "1.0.0"
KEYRING_SERVICE = "StoryVideoMaker"

# ---------- 資料放在哪裡 ----------
# 程式資料夾（ROOT）只放程式和內建設定，安裝版（Microsoft Store）是唯讀的。
# ・安裝版：影片放在「文件\Story Video Maker」，設定、紀錄、語音模型放在 %LOCALAPPDATA%\StoryVideoMaker
#   （Mac：~/Library/Application Support/StoryVideoMaker）。
# ・資料夾版（開發用）：程式資料夾裡已經有 projects 資料夾、或有 portable.txt 時，所有資料照舊放在程式資料夾。

if getattr(sys, "frozen", False):              # PyInstaller 打包後
    ROOT = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
else:
    ROOT = Path(__file__).resolve().parent.parent
DEFAULTS_DIR = ROOT / "settings"               # 內建設定（唯讀）
BUILTIN_STYLES_DIR = DEFAULTS_DIR / "styles"


def _documents_dir():
    """使用者的「文件」資料夾（有搬到 OneDrive 或其他磁碟也找得到）。"""
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes
            from uuid import UUID

            class GUID(ctypes.Structure):
                _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD),
                            ("Data4", ctypes.c_ubyte * 8)]
            u = UUID("{FDD39AD0-238F-46AF-ADB4-6C85480369C7}")   # FOLDERID_Documents
            g = GUID(u.fields[0], u.fields[1], u.fields[2], (ctypes.c_ubyte * 8)(*u.bytes[8:]))
            p = ctypes.c_wchar_p()
            if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(g), 0, None, ctypes.byref(p)) == 0:
                out = Path(p.value)
                ctypes.windll.ole32.CoTaskMemFree(p)
                return out
        except Exception:
            pass
    return Path.home() / "Documents"


# 檔案類型只用 Python 內建的對照表（Mac 沙盒裡不能讀 /etc/apache2/mime.types 等系統檔）
import mimetypes as _mimetypes
_mimetypes.knownfiles = []
_mimetypes.init()

# Mac App Store 版：打包時放一個 mas_build.txt；SANDBOXED＝正在蘋果沙盒裡執行
MAS_BUILD = (ROOT / "mas_build.txt").exists() or bool(os.environ.get("SVM_MAS"))
SANDBOXED = sys.platform == "darwin" and bool(os.environ.get("APP_SANDBOX_CONTAINER_ID"))
PORTABLE = (ROOT / "projects").exists() or (ROOT / "portable.txt").exists() or bool(os.environ.get("SVM_PORTABLE"))
if PORTABLE:
    DATA_DIR = ROOT
    PROJECTS_DIR = ROOT / "projects"
else:
    if sys.platform == "darwin":
        _base = Path.home() / "Library" / "Application Support"
    else:
        _base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / ".local" / "share"))
    DATA_DIR = Path(os.environ.get("SVM_DATA_DIR") or _base / "StoryVideoMaker")
    PROJECTS_DIR = Path(os.environ.get("SVM_PROJECTS_DIR") or (_documents_dir() / APP_NAME))
SETTINGS_DIR = DATA_DIR / "settings"           # 使用者自己的設定（可寫）
LOGS_DIR = DATA_DIR / "logs"
MODELS_DIR = DATA_DIR / "models"
STATE_FILE = SETTINGS_DIR / "local_state.json"
STYLES_DIR = SETTINGS_DIR / "styles"           # 使用者自己建立的風格


def ascii_path(p):
    """Windows 上有些元件（語音辨識模型）讀不了含中文的路徑：改用系統的 8.3 短路徑。拿不到就原樣回傳。"""
    p = Path(p)
    s = str(p)
    if sys.platform != "win32" or s.isascii():
        return p
    try:
        import ctypes
        p.mkdir(parents=True, exist_ok=True)
        buf = ctypes.create_unicode_buffer(1024)
        if ctypes.windll.kernel32.GetShortPathNameW(s, buf, 1024) and buf.value.isascii():
            return Path(buf.value)
    except Exception:
        pass
    return p


class LocalHTTPServer(__import__("http.server").server.ThreadingHTTPServer):
    """只給本機用的小伺服器。原本啟動時會查電腦名稱（getfqdn），新版 macOS 會因此跳出
    「允許尋找區域網路上的裝置？」，這裡跳過那一步。"""
    daemon_threads = True

    def server_bind(self):
        import socketserver
        socketserver.TCPServer.server_bind(self)
        host, port = self.server_address[:2]
        self.server_name = "localhost"
        self.server_port = port


def keystore_name():
    """金鑰存放的地方在這台電腦叫什麼（給畫面顯示用）。"""
    return {"win32": "Windows 憑證管理員", "darwin": "鑰匙圈"}.get(sys.platform, "系統的金鑰管理")


def init_user_data():
    """第一次執行：把內建的預設設定複製到使用者的設定資料夾（已經有的不會覆蓋）。"""
    for d in (SETTINGS_DIR, LOGS_DIR, PROJECTS_DIR, STYLES_DIR):
        d.mkdir(parents=True, exist_ok=True)
    if PORTABLE:
        return
    if not (SETTINGS_DIR / "app.json").exists():
        shutil.copy2(DEFAULTS_DIR / "app.json", SETTINGS_DIR / "app.json")
    src_ch = DEFAULTS_DIR / "channels" / "default"
    dst_ch = SETTINGS_DIR / "channels" / "default"
    if src_ch.exists() and not dst_ch.exists():
        shutil.copytree(src_ch, dst_ch)


def import_legacy(folder):
    """從舊的資料夾版搬資料過來：projects 裡的影片、settings\\channels 裡的設定。已經有的不覆蓋。回傳 (影片數, 設定數)。"""
    folder = Path(folder)
    if (folder / "story-video-maker").is_dir() and not (folder / "projects").exists():
        folder = folder / "story-video-maker"
    src_p, src_c = folder / "projects", folder / "settings" / "channels"
    if not src_p.exists() and not src_c.exists():
        raise UserError("這個資料夾裡找不到舊版的 projects 或 settings 資料夾。請選舊版 Story Video Maker 的資料夾。")
    if folder.resolve() == DATA_DIR.resolve():
        raise UserError("這就是目前使用中的資料夾。")
    n_p = n_c = 0
    if src_p.exists():
        PROJECTS_DIR.mkdir(parents=True, exist_ok=True)
        for d in src_p.iterdir():
            if d.is_dir() and not (PROJECTS_DIR / d.name).exists():
                shutil.copytree(d, PROJECTS_DIR / d.name)
                n_p += 1
    if src_c.exists():
        for d in src_c.iterdir():
            dst = SETTINGS_DIR / "channels" / d.name
            if d.is_dir() and not dst.exists():
                shutil.copytree(d, dst)
                n_c += 1
    return n_p, n_c

AUDIO_EXTS = {".wav", ".mp3", ".m4a", ".aac", ".flac"}

MOTION_MODES = ["緩慢推近", "緩慢拉遠", "輕微平移", "靜止"]
STATUS_PENDING = "待生成"
STATUS_DONE = "已完成"
STATUS_REDO = "需重生"
STATUS_FAILED = "失敗"


# 圖形介面會把這兩個換成「在畫面上跳出對話框」；沒有設定時用文字輸入（測試用）。
PROMPT_HANDLER = None     # 函式 (kind, text) -> str；kind = "ask" 或 "confirm"


def ask(prompt):
    if PROMPT_HANDLER:
        return (PROMPT_HANDLER("ask", prompt) or "").strip()
    try:
        return input(prompt).strip()
    except EOFError:
        return ""


def confirm(prompt):
    if PROMPT_HANDLER:
        return PROMPT_HANDLER("confirm", prompt) == "y"
    return ask(prompt + "（y = 是 / n = 否）：").lower() in ("y", "yes", "是")


class UserError(Exception):
    """使用者可以自己處理的錯誤（訊息為繁體中文，不顯示程式錯誤細節）。"""


# ---------- 設定檔 ----------

def load_json(path, default=None):
    path = Path(path)
    if not path.exists():
        if default is not None:
            return default
        raise UserError(f"找不到檔案：{path}")
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as e:
        raise UserError(
            f"設定檔格式錯誤：{path.name}\n"
            f"  第 {e.lineno} 行、第 {e.colno} 個字附近有問題。\n"
            f"  常見原因：少了逗號、多了逗號、引號不成對。"
        )


def save_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def _merge(base, over):
    out = dict(base)
    for k, v in over.items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def app_settings():
    """內建預設值（程式資料夾）＋使用者自己的設定。新版加的設定項目，舊的使用者設定檔裡沒有也能用。"""
    base = load_json(DEFAULTS_DIR / "app.json", default={})
    user_f = SETTINGS_DIR / "app.json"
    user = load_json(user_f, default={}) if user_f.exists() and user_f != DEFAULTS_DIR / "app.json" else {}
    return _merge(base, user)


def channel_dir(name=None):
    name = name or app_settings().get("active_channel") or "default"
    d = SETTINGS_DIR / "channels" / name
    if not d.exists():
        if name != "default" and (SETTINGS_DIR / "channels" / "default").exists():
            return SETTINGS_DIR / "channels" / "default"
        init_user_data()
        if not d.exists():
            raise UserError(f"找不到設定資料夾：{d}")
    return d


# ---------- 每支影片各自的設定 ----------
# 頻道設定（channel.json）是預設值；每支影片的 projects\<影片>\settings.json 記錄這支影片自己的
# 風格、圖片模型、預算、影片、配樂、字幕設定（整個區塊取代頻道預設）。
# ACTIVE_PROJECT 是目前開啟的影片：設定好之後，引擎各處讀到的就是這支影片的設定。

PROJECT_SECTIONS = ("style", "image", "video", "music", "subtitle_burn", "scenes", "youtube", "content", "audio_prep")
ACTIVE_PROJECT = None


def project_settings_file(project_name):
    return PROJECTS_DIR / project_name / "settings.json"


def ensure_project_settings(project_name):
    """舊影片第一次打開時，把目前的頻道設定複製一份給它，之後改頻道預設值不會影響這支影片。"""
    f = project_settings_file(project_name)
    if f.exists() or not f.parent.exists():
        return
    ch = load_json(channel_dir() / "channel.json")
    save_json(f, {k: json.loads(json.dumps(ch[k])) for k in PROJECT_SECTIONS if k in ch})


def channel_settings(name=None, project=...):
    """回傳設定。project 省略時套用目前開啟的影片（ACTIVE_PROJECT）；傳 None 則只讀頻道預設值。"""
    ch = load_json(channel_dir(name) / "channel.json")
    proj = ACTIVE_PROJECT if project is ... else project
    if proj:
        f = project_settings_file(proj)
        if f.exists():
            ov = load_json(f, default={})
            for k in PROJECT_SECTIONS:
                if isinstance(ov.get(k), dict):
                    ch[k] = ov[k]
    return ch


def save_channel_settings(data, name=None, project=...):
    """儲存設定。有開啟的影片（且它有自己的設定檔）時，影片相關的區塊存到影片，其餘存回頻道。"""
    proj = ACTIVE_PROJECT if project is ... else project
    f = project_settings_file(proj) if proj else None
    if f and f.parent.exists():
        ov = load_json(f, default={}) if f.exists() else {}
        for k in PROJECT_SECTIONS:
            if k in data:
                ov[k] = data[k]
        save_json(f, ov)
        raw = load_json(channel_dir(name) / "channel.json")
        for k, v in data.items():
            if k not in PROJECT_SECTIONS:
                raw[k] = v
        save_json(channel_dir(name) / "channel.json", raw)
        return
    save_json(channel_dir(name) / "channel.json", data)


# ---------- 幣別與預算 ----------

CURRENCIES = {   # 代碼：(符號, 預設匯率 1 美元 = ?)
    "TWD": ("NT$", 31), "USD": ("US$", 1), "HKD": ("HK$", 7.8), "CNY": ("CN¥", 7.2), "JPY": ("¥", 150),
    "KRW": ("₩", 1380), "SGD": ("S$", 1.35), "MYR": ("RM", 4.5), "EUR": ("€", 0.92), "GBP": ("£", 0.79),
    "AUD": ("A$", 1.5), "CAD": ("C$", 1.37),
}


def money_cfg(channel=None):
    """幣別、匯率（1 美元 = rate）、這支影片的預算（以美元保存，換幣別時意思不變）。"""
    channel = channel or channel_settings()
    m = channel.get("money", {})
    img = channel.get("image", {})
    cur = m.get("currency") or "TWD"
    if cur not in CURRENCIES:
        cur = "TWD"
    rate = m.get("usd_rate") or (img.get("usd_to_twd") if cur == "TWD" else None) or CURRENCIES[cur][1]
    rate = float(rate)
    if img.get("budget_usd") is not None:
        budget = float(img["budget_usd"])
    else:
        budget = float(img.get("budget_per_video_twd", 150)) / float(img.get("usd_to_twd", 31) or 31)
    return {"currency": cur, "symbol": CURRENCIES[cur][0], "rate": rate, "budget_usd": budget,
            "budget": budget * rate}


def fmt_money(usd, m=None, digits=None):
    m = m or money_cfg()
    if usd is None:
        return "未知"
    v = usd * m["rate"]
    if digits is None:
        digits = 0 if v >= 100 or m["currency"] in ("JPY", "KRW") else (1 if v >= 10 else 2)
    return f"{m['symbol']}{v:,.{digits}f}"


def save_app_settings(data):
    save_json(SETTINGS_DIR / "app.json", data)


def models_catalog():
    return load_json(DEFAULTS_DIR / "models.json")


def load_glossary():
    """常錯字對照表：每行「錯字=正確」。"""
    path = channel_dir() / "glossary.txt"
    pairs = []
    if path.exists():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            wrong, right = [x.strip() for x in line.split("=", 1)]
            if wrong:
                pairs.append((wrong, right))
    pairs.sort(key=lambda p: -len(p[0]))   # 長的先換，避免短詞先被換掉
    return pairs


def apply_glossary(text, pairs):
    for wrong, right in pairs:
        text = text.replace(wrong, right)
    return text


def load_state():
    return load_json(STATE_FILE, default={})


def save_state(state):
    save_json(STATE_FILE, state)


# ---------- API 金鑰（加密保存）與遮蔽 ----------
# 優先順序：Windows 憑證管理員（keyring，系統加密）→ 環境變數 → 舊版 setx 寫入的登錄檔。
# 金鑰只會從這台電腦直接送到 Google，不會送到其他地方。

def _keyring():
    try:
        import keyring
        return keyring
    except Exception:
        return None


def _env_key(env_name):
    key = os.environ.get(env_name, "").strip()
    if not key and sys.platform == "win32":
        # setx 寫入的使用者環境變數，在同一個視窗內不會立即生效，直接讀登錄檔
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
                key = str(winreg.QueryValueEx(k, env_name)[0]).strip()
        except OSError:
            key = ""
    return key


def get_api_key(env_name=None):
    env_name = env_name or app_settings().get("api_key_env_name", "GEMINI_API_KEY")
    key = ""
    kr = _keyring()
    if kr:
        try:
            key = (kr.get_password(KEYRING_SERVICE, env_name) or "").strip()
        except Exception:
            key = ""
    if not key:
        key = _env_key(env_name)
    if key:
        register_secret(key)
    return key


def save_api_key(key, env_name=None):
    """存進 Windows 憑證管理員。成功回傳 True；沒有 keyring 時回傳 False（呼叫端再改用環境變數）。"""
    env_name = env_name or app_settings().get("api_key_env_name", "GEMINI_API_KEY")
    kr = _keyring()
    if not kr:
        return False
    try:
        kr.set_password(KEYRING_SERVICE, env_name, key)
    except Exception:
        return False
    register_secret(key)
    return True


def delete_api_key(env_name=None):
    env_name = env_name or app_settings().get("api_key_env_name", "GEMINI_API_KEY")
    kr = _keyring()
    if kr:
        try:
            kr.delete_password(KEYRING_SERVICE, env_name)
        except Exception:
            pass


_SECRETS = set()
_KEY_PATTERN = re.compile(r"AIza[0-9A-Za-z_\-]{20,}")


def register_secret(value):
    if value and len(value) >= 8:
        _SECRETS.add(value)


def mask(value):
    value = value or ""
    return ("●" * 8 + value[-4:]) if len(value) > 4 else "●" * len(value)


def redact(text):
    """把文字裡的 API 金鑰換成 ●●●●●●●●abcd（只留最後 4 碼）。寫 log 前一律經過這裡。"""
    text = str(text)
    for s in _SECRETS:
        text = text.replace(s, mask(s))
    return _KEY_PATTERN.sub(lambda m: mask(m.group(0)), text)


class RedactFilter(logging.Filter):
    def filter(self, record):
        try:
            record.msg = redact(record.getMessage())
            record.args = ()
        except Exception:
            pass
        return True


def write_error_log(text):
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    with open(LOGS_DIR / "error.log", "a", encoding="utf-8") as f:
        f.write(time.strftime("\n===== %Y-%m-%d %H:%M:%S =====\n") + redact(text))


# ---------- 插畫風格 ----------

def list_styles():
    """內建風格（程式資料夾）＋使用者自己建立的風格（設定資料夾的 styles）。"""
    out = {}
    for folder in dict.fromkeys([BUILTIN_STYLES_DIR, STYLES_DIR]):
        if not folder.exists():
            continue
        for p in sorted(folder.glob("*.json")):
            try:
                s = load_json(p)
            except UserError:
                continue
            s.setdefault("id", p.stem)
            if folder != BUILTIN_STYLES_DIR:
                s["builtin"] = False
            s["_dir"] = str(folder)
            out[s["id"]] = s
    return list(out.values())


def style_file(style, name):
    """風格縮圖等檔案的完整路徑（內建風格在程式資料夾，自己建立的在設定資料夾）。"""
    return Path(style.get("_dir") or STYLES_DIR) / name


STYLE_ALIASES = {"hand-drawn-scenery": "hand-drawn-anime"}   # 舊代號 → 新代號


def cleanup_obsolete_styles():
    """新版解壓縮覆蓋舊資料夾時，刪掉已改名的舊風格檔（例如 hand-drawn-scenery）。"""
    if not PORTABLE:
        return
    for old in STYLE_ALIASES:
        for ext in (".json", ".jpg", ".png"):
            try:
                (STYLES_DIR / f"{old}{ext}").unlink(missing_ok=True)
            except OSError:
                pass


def get_style(style_id):
    style_id = STYLE_ALIASES.get(style_id, style_id)
    for s in list_styles():
        if s.get("id") == style_id:
            return s
    return None


def resolve_style(channel):
    """把 channel.json 的 style 區塊整理成實際要用的提示詞。
    相容舊格式（直接寫 style_prompt / negative_prompt）。回傳的 dict 一定有 style_prompt、negative_prompt。"""
    st = dict(channel.get("style", {}))
    if "style_prompt" in st:              # v0.7 舊格式
        prompt, negative = st.get("style_prompt", ""), st.get("negative_prompt", "")
        name = "custom"
    else:
        preset = get_style(st.get("preset", "")) if st.get("preset") else None
        # 自訂的值原樣使用（不去空白），讓舊專案的風格版本碼保持不變
        cp, cn = st.get("custom_prompt") or "", st.get("custom_negative") or ""
        prompt = cp if cp.strip() else (preset or {}).get("style_prompt", "")
        negative = cn if cn.strip() else (preset or {}).get("negative_prompt", "")
        name = "custom" if (st.get("custom_prompt") or "").strip() else (st.get("preset") or "")
        if not prompt:
            raise UserError("還沒有選插畫風格。請到右側「風格」分頁選一種風格。")
    avoid = [a.strip() for a in st.get("avoid", []) if a and a.strip()]
    if avoid:
        have = {x.strip().lower() for x in negative.split(",")}
        extra = [a for a in avoid if a.lower() not in have]
        if extra:
            negative = ", ".join([negative] + extra) if negative else ", ".join(extra)
    st.update({"style_prompt": prompt, "negative_prompt": negative, "style_name": name})
    return st


# ---------- 畫面比例 ----------

ASPECTS = {
    "16:9": {"1080p": (1920, 1080), "4K": (3840, 2160), "text": "Widescreen 16:9"},
    "9:16": {"1080p": (1080, 1920), "4K": (2160, 3840), "text": "Vertical 9:16 (portrait)"},
    "1:1":  {"1080p": (1080, 1080), "4K": (2160, 2160), "text": "Square 1:1"},
}


def video_aspect(channel=None):
    v = (channel or channel_settings()).get("video", {})
    a = v.get("aspect", "16:9")
    return a if a in ASPECTS else "16:9"


def video_size(vcfg_dict):
    """回傳 (寬, 高)。舊設定直接寫 width/height 時照舊使用。"""
    if vcfg_dict.get("width") and vcfg_dict.get("height") and "aspect" not in vcfg_dict:
        return int(vcfg_dict["width"]), int(vcfg_dict["height"])
    a = vcfg_dict.get("aspect", "16:9")
    a = a if a in ASPECTS else "16:9"
    res = vcfg_dict.get("resolution", "1080p")
    return ASPECTS[a].get(res, ASPECTS[a]["1080p"])


def aspect_text(aspect):
    return ASPECTS.get(aspect, ASPECTS["16:9"])["text"]


# ---------- 時間格式 ----------

def fmt_time(sec):
    """秒 → 00:08:20.500"""
    sec = max(0.0, float(sec))
    ms = int(round(sec * 1000))
    h, ms = divmod(ms, 3600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}.{ms:03d}"


def fmt_srt_time(sec):
    return fmt_time(sec).replace(".", ",")


_TIME_RE = re.compile(r"^\s*(?:(\d+):)?(\d{1,2}):(\d{1,2})(?:[.,](\d{1,3}))?\s*$")


def parse_time(text):
    """接受 00:08:20、08:20、00:08:20.5、00:08:20,500"""
    m = _TIME_RE.match(text or "")
    if not m:
        raise ValueError(f"時間格式看不懂：「{text}」（正確範例：00:08:20 或 00:08:20.500）")
    h = int(m.group(1) or 0)
    mi = int(m.group(2))
    s = int(m.group(3))
    frac = m.group(4) or "0"
    frac = float("0." + frac)
    return h * 3600 + mi * 60 + s + frac


# ---------- 雜湊 ----------

def text_hash(*parts):
    joined = "\n||\n".join((p or "").strip() for p in parts)
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()[:16]


def file_hash(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()[:16]


def style_version(channel):
    """固定風格提示詞 + 反向提示詞 + 參考圖內容 → 版本碼"""
    st = resolve_style(channel)
    ref_dir = channel_dir() / st.get("references_folder", "references")
    ref_hashes = []
    if ref_dir.exists():
        for p in sorted(ref_dir.iterdir()):
            if p.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}:
                ref_hashes.append(p.name + ":" + file_hash(p))
    return text_hash(st.get("style_prompt", ""), st.get("negative_prompt", ""), *ref_hashes)


# ---------- 專案 ----------

class Project:
    def __init__(self, name):
        self.name = name
        self.dir = PROJECTS_DIR / name
        self.audio_dir = self.dir / "audio"
        self.images_dir = self.dir / "images"
        self.logs_dir = self.dir / "logs"
        self.history_dir = self.dir / "history"
        self.review_dir = self.dir / "review"
        self.clips_dir = self.dir / "_clips_cache"
        self.final_video = self.dir / "final_video.mp4"
        self.raw_transcript = self.dir / "transcript_raw.json"
        self.transcript = self.dir / "transcript.json"
        self.srt = self.dir / "subtitles.srt"
        self.scenes_txt = self.dir / "scenes.txt"
        self.scenes_json = self.dir / "scenes.json"
        self.manifest = self.dir / "manifest.json"

    def create(self):
        for d in (self.audio_dir, self.images_dir, self.logs_dir):
            d.mkdir(parents=True, exist_ok=True)
        if not self.manifest.exists():
            save_json(self.manifest, {
                "project": self.name,
                "channel": app_settings().get("active_channel", "default"),
                "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                "audio": None,
                "style_version": None,
                "llm_usage": [],
                "image_jobs": [],
            })

    def exists(self):
        return self.dir.exists()

    def find_audio(self):
        files = sorted(p for p in self.audio_dir.glob("*") if p.suffix.lower() in AUDIO_EXTS)
        if not files:
            raise UserError(
                f"專案「{self.name}」的 audio 資料夾裡沒有音檔。\n"
                f"  請把 WAV 或 MP3 旁白放進：{self.audio_dir}"
            )
        if len(files) > 1:
            names = "、".join(p.name for p in files)
            raise UserError(f"audio 資料夾裡有多個音檔（{names}），請只保留一個（舊的可移到別處）。")
        return files[0]

    # ---------- 版本資料夾 ----------
    VERSIONED = ["subtitles.srt", "transcript.json", "transcript_raw.json",
                 "scenes.txt", "scenes.json", "manifest.json", "story.txt"]

    def snapshot(self, reason, move_audio=False):
        """把目前的字幕、場景清單等複製到 history 資料夾的 vNNN_日期_原因 子資料夾，並寫入版本紀錄.txt。
        move_audio=True 時，會把目前的音檔「移」進這個版本（更換音檔時使用）。"""
        files = [self.dir / f for f in self.VERSIONED if (self.dir / f).exists()]
        audios = [a for a in self.audio_dir.glob("*") if a.suffix.lower() in AUDIO_EXTS] if move_audio else []
        if not files and not audios:
            return None
        self.history_dir.mkdir(parents=True, exist_ok=True)
        n = len([d for d in self.history_dir.iterdir() if d.is_dir()]) + 1
        stamp = time.strftime("%Y-%m-%d_%H%M")
        vdir = self.history_dir / f"v{n:03d}_{stamp}_{safe_project_name(reason)}"
        vdir.mkdir()
        for f in files:
            shutil.copy2(f, vdir / f.name)
        for a in audios:
            (vdir / "audio").mkdir(exist_ok=True)
            shutil.move(str(a), vdir / "audio" / a.name)
        with open(self.dir / "版本紀錄.txt", "a", encoding="utf-8") as fh:
            names = "、".join([f.name for f in files] + [f"audio\\{a.name}" for a in audios])
            fh.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {vdir.name}  原因：{reason}  已保存：{names}\n")
        return vdir

    def list_versions(self):
        if not self.history_dir.exists():
            return []
        return sorted(d for d in self.history_dir.iterdir() if d.is_dir())

    def restore(self, vdir):
        vdir = Path(vdir)
        has_audio = (vdir / "audio").exists() and any((vdir / "audio").iterdir())
        self.snapshot(f"還原到{vdir.name.split('_')[0]}之前的自動備份", move_audio=has_audio)
        for f in self.VERSIONED:
            src = vdir / f
            dst = self.dir / f
            if src.exists():
                shutil.copy2(src, dst)
            elif dst.exists():
                dst.unlink()   # 該版本當時還沒有這個檔案
        if has_audio:
            for a in (vdir / "audio").iterdir():
                shutil.copy2(a, self.audio_dir / a.name)
        with open(self.dir / "版本紀錄.txt", "a", encoding="utf-8") as fh:
            fh.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  已還原到 {vdir.name}\n")

    def logger(self):
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        lg = logging.getLogger(f"project.{self.name}")
        if not lg.handlers:
            lg.setLevel(logging.INFO)
            fh = logging.FileHandler(self.logs_dir / "process.log", encoding="utf-8")
            fh.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
            fh.addFilter(RedactFilter())
            lg.addHandler(fh)
        return lg


# ---------- 使用者自己的圖片 ----------
# 把圖片放進專案的 my_images 資料夾，檔名用場景編號（例如 SC012.jpg），
# 就會取代該場景的 AI 圖片，而且那個場景不會再花錢生圖。

OWN_IMAGES_DIR = "my_images"
IMG_EXTS = (".png", ".jpg", ".jpeg", ".webp")


def own_images(project):
    """回傳 {場景編號(大寫): 檔案路徑}。"""
    d = project.dir / OWN_IMAGES_DIR
    out = {}
    if d.exists():
        for f in sorted(d.iterdir()):
            if f.is_file() and f.suffix.lower() in IMG_EXTS:
                out[f.stem.strip().upper()] = f
    return out


def scene_image(project, scene, own=None):
    """這個場景合成時要用的圖片：自己的圖片優先，其次是 AI 圖片。沒有就回傳 None。"""
    own = own_images(project) if own is None else own
    p = own.get(str(scene.get("scene_id", "")).upper())
    if p:
        return p
    if scene.get("image_path") and (project.dir / scene["image_path"]).exists():
        return project.dir / scene["image_path"]
    return None


def list_projects():
    if not PROJECTS_DIR.exists():
        return []
    return sorted(p.name for p in PROJECTS_DIR.iterdir() if p.is_dir() and p.name != "_已刪除")


def safe_project_name(name):
    name = (name or "").strip()
    name = re.sub(r'[\\/:*?"<>|]', "_", name)
    return name
