"""語音辨識模型：第一次使用時下載（顯示進度），之後直接從電腦讀取。"""
import os
import time

from common import MODELS_DIR, UserError, ascii_path

REPOS = {"tiny": "Systran/faster-whisper-tiny", "base": "Systran/faster-whisper-base",
         "small": "Systran/faster-whisper-small", "medium": "Systran/faster-whisper-medium",
         "large-v3": "Systran/faster-whisper-large-v3"}
SIZES_GB = {"small": 0.5, "medium": 1.5, "large-v3": 3.1}
PATTERNS = ["config.json", "preprocessor_config.json", "model.bin", "tokenizer.json", "vocabulary.*"]


def models_dir():
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    return ascii_path(MODELS_DIR)


def _progress_tqdm():
    """給 huggingface_hub 用的進度條：把下載進度印成一行一行的百分比（介面下方的進度會跟著更新）。"""
    from tqdm.auto import tqdm as base

    class PrintTqdm(base):
        def __init__(self, *a, **k):
            k["disable"] = False
            k["file"] = open(os.devnull, "w", encoding="utf-8")
            super().__init__(*a, **k)
            self._last = 0.0

        def update(self, n=1):
            out = super().update(n)
            if self.total and self.total > 50_000_000 and time.time() - self._last > 1.5:
                self._last = time.time()
                pct = self.n * 100 / self.total
                print(f"\r  下載辨識模型… {pct:.0f}%（{self.n / 1e9:.2f} / {self.total / 1e9:.2f} GB）", end="", flush=True)
            return out

        def close(self):
            if self.total and self.total > 50_000_000 and self.n >= self.total:
                print(f"\r  下載辨識模型… 100%（{self.total / 1e9:.2f} GB）")
            super().close()

    return PrintTqdm


def ensure_model(size):
    """模型還沒下載就先下載（有進度）。回傳可以交給 WhisperModel 的參數 dict。"""
    root = models_dir()
    repo = REPOS.get(size)
    if not repo:
        return {"model_size_or_path": size, "download_root": str(root)}
    try:
        from huggingface_hub import snapshot_download
    except ImportError:
        return {"model_size_or_path": size, "download_root": str(root)}
    try:
        path = snapshot_download(repo, cache_dir=str(root), allow_patterns=PATTERNS, local_files_only=True)
        return {"model_size_or_path": path}
    except Exception:
        pass
    gb = SIZES_GB.get(size)
    print(f"第一次使用語音辨識，要先下載辨識模型{f'（約 {gb} GB）' if gb else ''}，請保持網路連線。只需要下載一次。")
    try:
        path = snapshot_download(repo, cache_dir=str(root), allow_patterns=PATTERNS, tqdm_class=_progress_tqdm())
    except TypeError:          # 舊版 huggingface_hub 沒有 tqdm_class
        path = snapshot_download(repo, cache_dir=str(root), allow_patterns=PATTERNS)
    except Exception as e:
        raise UserError(f"辨識模型下載失敗：{e}\n  請確認網路連線後再試一次（已下載的部分會保留）。")
    print("✔ 辨識模型下載完成。")
    return {"model_size_or_path": path}


def load_model(cfg):
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        raise UserError("找不到語音辨識元件（faster-whisper）。請重新安裝程式。")
    args = ensure_model(cfg.get("model", "medium"))
    return WhisperModel(device="cpu", compute_type=cfg.get("compute_type", "int8"), **args)
