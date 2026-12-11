# -*- mode: python ; coding: utf-8 -*-
# PyInstaller 打包設定（Windows 與 Mac 共用）。
# Windows：產生 build\dist\StoryVideoMaker\StoryVideoMaker.exe（之後由 make_msix.ps1 包成 MSIX），由 build.bat 呼叫。
# Mac：產生 build/dist/Story Video Maker.app（之後由 make_dmg.sh 包成 .dmg），由 GitHub Actions（.github/workflows/build-mac.yml）呼叫。
import sys
import fnmatch
import os
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_submodules

HERE = Path(SPECPATH)
ROOT = HERE.parent
ENGINE = ROOT / "engine"

# 發行版不包含的個人檔案（build\ship_exclude.txt）
patterns = [l.strip() for l in (HERE / "ship_exclude.txt").read_text(encoding="utf-8").splitlines()
            if l.strip() and not l.startswith("#")]


def excluded(rel):
    rel = rel.replace("\\", "/")
    for p in patterns:
        if p.endswith("/") and (rel + "/").startswith(p):
            return True
        if fnmatch.fnmatch(rel, p):
            return True
    return False


datas = [(str(ROOT / "ui"), "ui"), (str(ROOT / "app.ico"), ".")]
for f in (ROOT / "settings").rglob("*"):
    if f.is_file():
        rel = f.relative_to(ROOT).as_posix()
        if not excluded(rel):
            datas.append((str(f), str(Path(rel).parent)))

binaries = []
# Mac App Store 版（SVM_MAS=1）：打包標記＋內購小元件
MAS = sys.platform == "darwin" and os.environ.get("SVM_MAS") == "1"
if MAS:
    marker = HERE / "mac" / "mas_build.txt"
    marker.write_text("Mac App Store build\n", encoding="utf-8")
    datas.append((str(marker), "."))
    binaries.append((str(HERE / "mac" / "storekit" / "libsvmstore.dylib"), "."))
hiddenimports = collect_submodules("image_providers") + collect_submodules("keyring.backends")
hiddenimports += [p.stem for p in ENGINE.glob("*.py")]
hiddenimports += [f"image_providers.{p.stem}" for p in (ENGINE / "image_providers").glob("*.py")]
hiddenimports += ["image_providers"]
MAC = sys.platform == "darwin"
pkgs = ["faster_whisper", "ctranslate2", "opencc", "jieba", "pypinyin", "webview", "imageio_ffmpeg", "tokenizers", "kagglesdk", "googleapiclient", "google_auth_oauthlib",
        "onnxruntime"]
pkgs += ["clr_loader", "pythonnet"] if not MAC else []
for pkg in pkgs:
    try:
        d, b, h = collect_all(pkg)
        datas += d
        binaries += b
        hiddenimports += h
    except Exception:
        pass

excludes = ["tkinter", "matplotlib", "IPython", "pytest"]
if MAC:
    # OpenCV 的 Python 包裝在 Mac 的 .app 裡會「recursion is detected」載入失敗：
    # 改成直接放入原生模組（cv2.abi3.so），import cv2 會直接載入它。
    import glob
    import importlib.util
    _cv2_dir = os.path.dirname(importlib.util.find_spec("cv2").origin)
    _so = sorted(glob.glob(os.path.join(_cv2_dir, "**", "cv2*.so"), recursive=True))
    if _so:
        binaries.append((_so[0], "."))
        excludes.append("cv2")
        hiddenimports.append("numpy")

a = Analysis(
    [str(ENGINE / "app.py")],
    pathex=[str(ENGINE)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=excludes,
    noarchive=False,
)
pyz = PYZ(a.pure)
icon = str(HERE / "mac" / "AppIcon.icns") if MAC else str(ROOT / "app.ico")
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="StoryVideoMaker",
    icon=icon,
    console=False,
    upx=False,
    argv_emulation=False,
    target_arch=None,
)
coll = COLLECT(exe, a.binaries, a.datas, name="StoryVideoMaker", upx=False)
if MAC:
    import json
    version = json.loads((HERE / "store_identity.json").read_text(encoding="utf-8"))["version"].rsplit(".", 1)[0]
    app = BUNDLE(
        coll,
        name="Story Video Maker.app",
        icon=icon,
        bundle_identifier="com.alab.storyvideomaker",
        info_plist={
            "CFBundleDisplayName": "Story Video Maker",
            "CFBundleShortVersionString": version,
            "CFBundleVersion": os.environ.get("SVM_BUILD_NUMBER") or version,
            "LSMinimumSystemVersion": "14.0",
            "ITSAppUsesNonExemptEncryption": False,
            "NSHumanReadableCopyright": "© 2026 Story Video Maker",
            "NSHighResolutionCapable": True,
            "NSRequiresAquaSystemAppearance": False,
            "LSApplicationCategoryType": "public.app-category.video",
            # 程式畫面是從本機的 http://127.0.0.1 載入
            "NSAppTransportSecurity": {"NSAllowsLocalNetworking": True},
        },
    )
