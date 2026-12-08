"""Mac App Store 版的試用與購買（7 天免費試用＋永久解鎖）。

只有 Mac App Store 版（打包時放了 mas_build.txt）才會啟用；Windows、dmg、開發版一律視為已解鎖。
實際和 App Store 溝通的是 libsvmstore.dylib（Swift / StoreKit 2），這裡用 ctypes 呼叫。
"""
import ctypes
import json
import sys
import threading
import time
from pathlib import Path

import common

BUNDLE_ID = "com.alab.storyvideomaker"
TRIAL_ID = BUNDLE_ID + ".trial7"
UNLOCK_ID = BUNDLE_ID + ".unlock"
TRIAL_DAYS = 7
LICENSE_MARK = "LICENSE:"

_lib = None
_lock = threading.Lock()
_cache = {"t": 0, "v": None}
CACHE_FILE = common.DATA_DIR / "license_cache.json"


def enabled():
    return common.MAS_BUILD and sys.platform == "darwin" and _load() is not None


def _dylib_path():
    for base in (Path(getattr(sys, "_MEIPASS", "")), common.ROOT, Path(sys.executable).parent.parent / "Frameworks"):
        f = base / "libsvmstore.dylib"
        if f.exists():
            return f
    return None


def _load():
    global _lib
    if _lib is not None:
        return _lib
    if sys.platform != "darwin":
        return None
    f = _dylib_path()
    if not f:
        return None
    lib = ctypes.CDLL(str(f))
    for fn in ("svm_status", "svm_restore"):
        getattr(lib, fn).restype = ctypes.c_void_p
    for fn in ("svm_products", "svm_purchase"):
        getattr(lib, fn).restype = ctypes.c_void_p
        getattr(lib, fn).argtypes = [ctypes.c_char_p]
    lib.svm_free.argtypes = [ctypes.c_void_p]
    lib.svm_init()
    _lib = lib
    return lib


def _call(name, arg=None):
    lib = _load()
    fn = getattr(lib, name)
    ptr = fn(arg.encode()) if arg is not None else fn()
    try:
        return json.loads(ctypes.string_at(ptr).decode("utf-8"))
    finally:
        lib.svm_free(ptr)


def _compute(items, now=None):
    """依擁有的項目算出狀態：unlocked / trial / expired / new。"""
    now = now or time.time()
    own = {i["id"]: i for i in items if not i.get("revoked")}
    if UNLOCK_ID in own:
        return {"mode": "unlocked"}
    if TRIAL_ID in own:
        left = TRIAL_DAYS - (now - float(own[TRIAL_ID]["purchased"])) / 86400
        if left > 0:
            return {"mode": "trial", "days_left": max(1, int(left + 0.999))}
        return {"mode": "expired"}
    return {"mode": "new"}


def status(force=False):
    if not enabled():
        return {"enabled": False, "mode": "unlocked"}
    with _lock:
        if not force and _cache["v"] and time.time() - _cache["t"] < 30:
            return _cache["v"]
        r = _call("svm_status")
        if "items" in r:
            v = dict(_compute(r["items"]), enabled=True)
            common.save_json(CACHE_FILE, {"items": r["items"]})
        else:   # 查不到（離線等）：用上次的紀錄，避免誤鎖
            old = common.load_json(CACHE_FILE, default={}) if CACHE_FILE.exists() else {}
            v = dict(_compute(old.get("items", [])), enabled=True, offline=True)
        _cache.update(t=time.time(), v=v)
        return v


def allowed():
    return status()["mode"] in ("unlocked", "trial")


def require():
    """要開始做事前檢查；試用到期或還沒開始試用時擋下來（畫面會跳出購買視窗）。"""
    st = status()
    if st["mode"] == "new":
        raise common.UserError(LICENSE_MARK + "先開始 7 天免費試用，就能開始製作影片。")
    if st["mode"] == "expired":
        raise common.UserError(LICENSE_MARK + "7 天試用已經結束。購買永久解鎖後就能繼續製作，已做好的影片都還在。")


def products():
    if not enabled():
        return {}
    r = _call("svm_products", f"{TRIAL_ID},{UNLOCK_ID}")
    out = {}
    for i in r.get("items", []):
        out["trial" if i["id"] == TRIAL_ID else "unlock"] = {"name": i["name"], "price": i["price"]}
    if "error" in r:
        out["error"] = r["error"]
    return out


def purchase(kind):
    pid = TRIAL_ID if kind == "trial" else UNLOCK_ID
    r = _call("svm_purchase", pid)
    status(force=True)
    return r


def restore():
    r = _call("svm_restore")
    status(force=True)
    return r
