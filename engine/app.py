"""Story Video Maker 主程式：開啟圖形介面視窗。"""
import json
import os
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
os.environ.setdefault("PYTHONIOENCODING", "utf-8")

from common import APP_NAME, LOGS_DIR, ROOT, init_user_data, write_error_log  # noqa: E402

TITLE = APP_NAME
WEBVIEW2_URL = "https://go.microsoft.com/fwlink/p/?LinkId=2124703"


def _webview2_installed():
    """Windows：檢查有沒有 Microsoft Edge WebView2（程式畫面要用）。Win11 內建，大部分 Win10 也有。"""
    if sys.platform != "win32":
        return True
    import winreg
    guid = r"{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
    keys = [(winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{guid}"),
            (winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\Microsoft\EdgeUpdate\Clients\{guid}"),
            (winreg.HKEY_CURRENT_USER, rf"SOFTWARE\Microsoft\EdgeUpdate\Clients\{guid}")]
    for root, path in keys:
        try:
            with winreg.OpenKey(root, path) as k:
                v = str(winreg.QueryValueEx(k, "pv")[0])
                if v and v != "0.0.0.0":
                    return True
        except OSError:
            continue
    return False


def _message(text, title=None, yes_no=False):
    if sys.platform == "darwin":
        try:   # 沙盒版不能用 osascript，改用系統對話框
            from AppKit import NSAlert, NSApplication, NSAlertFirstButtonReturn
            NSApplication.sharedApplication()
            al = NSAlert.alloc().init()
            al.setMessageText_(title or TITLE)
            al.setInformativeText_(text)
            al.addButtonWithTitle_("是" if yes_no else "好")
            if yes_no:
                al.addButtonWithTitle_("否")
            return al.runModal() == NSAlertFirstButtonReturn and yes_no
        except Exception:
            pass
        import subprocess
        t = text.replace("\\", "\\\\").replace('"', '\\"')
        btn = 'buttons {"否", "是"} default button "是"' if yes_no else 'buttons {"好"} default button "好"'
        r = subprocess.run(["osascript", "-e", f'display dialog "{t}" with title "{title or TITLE}" {btn} with icon caution'],
                           capture_output=True, text=True)
        return "是" in (r.stdout or "")
    if sys.platform != "win32":
        print(text)
        return False
    import ctypes
    flags = 0x04 | 0x30 if yes_no else 0x30      # MB_YESNO / MB_ICONWARNING
    return ctypes.windll.user32.MessageBoxW(None, text, title or TITLE, flags) == 6
ICON = ROOT / "app.ico"


def _win_icon(window):
    """Windows：把視窗與工作列圖示換成 app.ico。"""
    if sys.platform != "win32" or not ICON.exists():
        return
    try:
        import ctypes
        user32 = ctypes.windll.user32
        hwnd = user32.FindWindowW(None, TITLE)
        if not hwnd:
            return
        flags = 0x00000010  # LR_LOADFROMFILE
        big = user32.LoadImageW(None, str(ICON), 1, 256, 256, flags)
        small = user32.LoadImageW(None, str(ICON), 1, 32, 32, flags)
        user32.SendMessageW(hwnd, 0x0080, 1, big)     # WM_SETICON, ICON_BIG
        user32.SendMessageW(hwnd, 0x0080, 0, small)   # WM_SETICON, ICON_SMALL
    except Exception:
        pass


def _bind_drop(window):
    """拖曳檔案到視窗：取得完整路徑後交給網頁（網頁會依放下的位置決定怎麼處理）。"""
    try:
        from webview.dom import DOMEventHandler
    except Exception:
        return

    def on_drag(e):
        pass

    def on_drop(e):
        try:
            files = (e.get("dataTransfer") or {}).get("files") or []
            paths = [f.get("pywebviewFullPath") for f in files if f.get("pywebviewFullPath")]
            if paths:
                window.evaluate_js(f"window.onFilesDropped && window.onFilesDropped({json.dumps(paths)})")
        except Exception:
            write_error_log(traceback.format_exc())

    doc = window.dom.document
    doc.events.dragenter += DOMEventHandler(on_drag, True, True)
    doc.events.dragstart += DOMEventHandler(on_drag, True, True)
    doc.events.dragover += DOMEventHandler(on_drag, True, True, debounce=500)
    doc.events.drop += DOMEventHandler(on_drop, True, True)


def selftest():
    """打包後的自我檢查（不開視窗）：主要元件都載入得了、FFmpeg 能執行、找得到中文字型。"""
    import importlib
    import subprocess
    ok = True
    for m in ["common", "gui_api", "transcribe", "audioprep", "scenes", "story", "describe", "imagegen", "compose",
              "subburn", "youtube", "music", "review", "whisper_util", "content_types", "faster_whisper", "ctranslate2",
              "av", "cv2", "numpy", "PIL", "opencc", "jieba", "pypinyin", "keyring", "httpx", "google.genai", "webview",
              "image_providers.gemini", "image_providers.openai_official", "image_providers.fal", "store"]:
        try:
            importlib.import_module(m)
            print("ok  ", m)
        except Exception as e:
            ok = False
            print("FAIL", m, repr(e))
    try:
        import imageio_ffmpeg
        exe = imageio_ffmpeg.get_ffmpeg_exe()
        r = subprocess.run([exe, "-version"], capture_output=True, text=True)
        print("ok   ffmpeg", r.stdout.splitlines()[0] if r.stdout else r.returncode)
    except Exception as e:
        ok = False
        print("FAIL ffmpeg", repr(e))
    try:
        import subburn
        print("ok   font", subburn.resolve_font(subburn.sub_cfg({})))
    except Exception as e:
        print("WARN font", e)
    try:
        import keyring
        print("ok   keyring", type(keyring.get_keyring()).__name__)
    except Exception as e:
        print("WARN keyring", e)
    import common
    print("info sandboxed", common.SANDBOXED, "mas", common.MAS_BUILD, "data", common.DATA_DIR)
    if common.MAS_BUILD and sys.platform == "darwin":
        try:
            import store
            if store._load() is None:
                raise RuntimeError("libsvmstore.dylib not found")
            print("ok   storekit")
        except Exception as e:
            ok = False
            print("FAIL storekit", repr(e))
    if "--deep" in sys.argv:
        ok = _deep_test() and ok
    print("SELFTEST", "OK" if ok else "FAILED")
    return 0 if ok else 1


def _deep_test():
    """實際跑一小段：OpenCV 運鏡、FFmpeg 編碼、中文字型繪字、語音辨識（tiny 模型）。"""
    import functools
    global print
    print = functools.partial(print, flush=True)
    import subprocess
    import tempfile
    import wave
    from pathlib import Path
    ok = True
    tmp = Path(tempfile.mkdtemp())
    try:
        import cv2
        import imageio_ffmpeg
        import numpy as np
        img = np.zeros((720, 1280, 3), np.uint8)
        img[:, :, 1] = 120
        cmd = [imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", "1280x720", "-r", "30",
               "-i", "-", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(tmp / "t.mp4")]
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.DEVNULL)
        for i in range(60):
            m = cv2.getRotationMatrix2D((640, 360), 0, 1 + i * 0.002)
            proc.stdin.write(cv2.warpAffine(img, m, (1280, 720)).tobytes())
        proc.stdin.close()
        proc.wait()
        size = (tmp / "t.mp4").stat().st_size
        print("ok   video", size, "bytes")
        ok = ok and size > 1000
    except Exception as e:
        ok = False
        print("FAIL video", repr(e))
    try:
        from PIL import Image, ImageDraw, ImageFont
        import subburn
        f = ImageFont.truetype(str(subburn.resolve_font(subburn.sub_cfg({}))), 48)
        im = Image.new("RGB", (400, 100))
        ImageDraw.Draw(im).text((10, 10), "測試中文字幕", font=f, fill="white")
        print("ok   draw", im.getbbox())
    except Exception as e:
        print("WARN draw", repr(e))
    try:
        import numpy as np
        sr = 16000
        t = np.arange(sr * 3) / sr
        x = (0.1 * np.sin(2 * np.pi * 220 * t) * 32767).astype("<i2")
        with wave.open(str(tmp / "t.wav"), "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr); w.writeframes(x.tobytes())
        import whisper_util
        print("..   whisper: downloading tiny model")
        whisper_util.ensure_model("tiny")
        print("..   whisper: loading")
        model = whisper_util.load_model({"model": "tiny", "compute_type": "int8"})
        print("..   whisper: transcribing")
        segs, info = model.transcribe(str(tmp / "t.wav"), language="zh", vad_filter=False)
        list(segs)
        print("ok   whisper", info.language, round(info.duration, 1))
    except Exception as e:
        ok = False
        print("FAIL whisper", repr(e))
    return ok


def main():
    if os.environ.get("SVM_STDOUT"):     # 測試用：把輸出寫進檔案（Windows 視窗程式沒有主控台）
        sys.stdout = sys.stderr = open(os.environ["SVM_STDOUT"], "a", encoding="utf-8", buffering=1)
    if "--e2e" in sys.argv:
        init_user_data()
        import e2e_test
        code = e2e_test.run()
        sys.stdout.flush()
        os._exit(code)
    if "--selftest" in sys.argv:
        code = selftest()
        sys.stdout.flush()
        os._exit(code)          # 背景執行緒（下載、辨識）不會擋住結束
    init_user_data()
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    try:
        import webview
    except ImportError:
        _message("缺少介面元件，請重新安裝程式。")
        return
    if not _webview2_installed():
        if _message("這台電腦缺少 Microsoft Edge WebView2，程式畫面需要它才能顯示。\n\n"
                    "按「是」打開微軟的下載頁面，安裝完再重新開啟程式。", yes_no=True):
            import webbrowser
            webbrowser.open(WEBVIEW2_URL)
        return
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("StoryVideoMaker.App")
        except Exception:
            pass
    import common
    import gui_api
    import review

    common.cleanup_obsolete_styles()
    base = gui_api.start_server()
    api = gui_api.Api()
    _state = api.state

    def _state_logged(*a, **k):
        if not getattr(api, "_state_seen", False):
            api._state_seen = True
            print("API connected", flush=True)
        return _state(*a, **k)
    api.state = _state_logged
    window = webview.create_window(
        TITLE, f"{base}/ui/index.html", js_api=api,
        width=1400, height=880, min_size=(1000, 660), background_color="#0F1222")
    api._window = window
    def on_loaded():
        print("UI loaded", flush=True)
        if os.environ.get("SVM_TOUR") and not getattr(on_loaded, "_toured", False):
            on_loaded._toured = True
            import e2e_test
            e2e_test.tour(window)
        for fn in (_bind_drop, _win_icon):
            try:
                fn(window)
            except Exception:
                write_error_log(traceback.format_exc())

    window.events.shown += lambda: (print("window shown", flush=True), _win_icon(window))
    window.events.loaded += on_loaded
    print("server", base, flush=True)

    def open_page(url):
        # 樣張、圖片總覽等審核頁：在程式裡開一個新視窗
        webview.create_window("審核 - Story Video Maker", url, width=1280, height=860,
                              background_color="#FAF7F0")
    review.OPEN_PAGE = open_page
    kw = {"gui": "edgechromium"} if sys.platform == "win32" else {}
    webview.start(debug="--debug" in sys.argv, **kw)
    # 視窗關掉後直接結束（不讓背景工作的執行緒把程式留在背景）
    sys.stdout.flush()
    os._exit(0)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        write_error_log(traceback.format_exc())
        _message("程式發生錯誤，無法開啟。\n錯誤紀錄已寫入：\n" + str(LOGS_DIR / "error.log"))
        raise
