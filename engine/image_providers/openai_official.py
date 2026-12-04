"""OpenAI 官方圖片 API（gpt-image 系列）。只有即時生成，沒有批次。

・沒有參考圖：POST /v1/images/generations
・有參考圖（頻道畫風、角色、幕）：POST /v1/images/edits，把參考圖一起送出
"""
import base64
import time
from pathlib import Path

from common import UserError

from .base import ImageProvider, ImageResult

API = "https://api.openai.com/v1"
RETRYABLE = (429, 500, 502, 503, 504)

# gpt-image-2.5 可以自訂尺寸（邊長須為 16 的倍數）；其他型號只有三種固定尺寸
CUSTOM = {
    "16:9": {"1K": "1536x864", "2K": "2048x1152", "4K": "3840x2160"},
    "9:16": {"1K": "864x1536", "2K": "1152x2048", "4K": "2160x3840"},
    "1:1": {"1K": "1024x1024", "2K": "2048x2048", "4K": "2880x2880"},
}
FIXED = {"16:9": "1536x1024", "9:16": "1024x1536", "1:1": "1024x1024"}


def size_for(model, aspect, resolution):
    if model.startswith("gpt-image-2.5"):
        table = CUSTOM.get(aspect, CUSTOM["16:9"])
        return table.get(resolution, table["1K"])
    return FIXED.get(aspect, FIXED["16:9"])


def _friendly(status, text):
    t = text[:300]
    if status == 401:
        return "OpenAI API 金鑰無效，請到「設定」重新貼上"
    if status == 403:
        return "這個 OpenAI 帳號沒有使用圖片模型的權限（可能需要先完成組織驗證）"
    if status == 404:
        return "找不到這個 OpenAI 模型，可能已改名或下架，請改選其他型號"
    if status == 429:
        return "OpenAI 請求太頻繁或額度用完（429）"
    if status == 400 and "safety" in t.lower():
        return "這段描述被 OpenAI 安全過濾擋下，請調整畫面描述"
    return f"OpenAI 回應錯誤 {status}：{t}"


class Provider(ImageProvider):
    supports_batch = False

    def __init__(self, api_key):
        try:
            import httpx
        except ImportError:
            raise UserError("缺少 httpx 套件，請重新執行 install.bat。")
        self.httpx = httpx
        self.headers = {"Authorization": f"Bearer {api_key}"}

    def generate(self, request, retries=3):
        model = request["model"]
        size = size_for(model, request.get("aspect_ratio", "16:9"), request.get("resolution", "1K"))
        quality = request.get("quality") or "medium"
        refs = [Path(r) for r in request.get("references", [])][:8]
        last = ""
        for attempt in range(1, retries + 1):
            try:
                if refs:
                    files = [("image[]", (r.name, r.read_bytes(), "image/png" if r.suffix.lower() == ".png" else "image/jpeg"))
                             for r in refs]
                    data = {"model": model, "prompt": request["prompt"], "size": size, "quality": quality, "n": "1"}
                    r = self.httpx.post(f"{API}/images/edits", headers=self.headers, data=data, files=files, timeout=300)
                else:
                    body = {"model": model, "prompt": request["prompt"], "size": size, "quality": quality, "n": 1}
                    r = self.httpx.post(f"{API}/images/generations", headers=self.headers, json=body, timeout=300)
                if r.status_code == 200:
                    item = (r.json().get("data") or [{}])[0]
                    if item.get("b64_json"):
                        return ImageResult(True, data=base64.b64decode(item["b64_json"]), mime="image/png",
                                           usage=r.json().get("usage") or {})
                    if item.get("url"):
                        img = self.httpx.get(item["url"], timeout=120)
                        return ImageResult(True, data=img.content, mime=img.headers.get("content-type", "image/png"))
                    return ImageResult(False, error="OpenAI 沒有回傳圖片")
                last = _friendly(r.status_code, r.text)
                if r.status_code not in RETRYABLE:
                    break
            except self.httpx.HTTPError as e:
                last = f"連線失敗：{e}"
            time.sleep(min(60, 8 * attempt))
        return ImageResult(False, error=last)
