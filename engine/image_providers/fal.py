"""fal.ai：一把金鑰就能用很多家的圖片模型（FLUX、Seedream、Recraft、Ideogram……）。只有即時生成。

各模型的參數名稱不完全一樣，這裡同時送出常見的兩種尺寸寫法（image_size 與 aspect_ratio）；
模型不接受時會自動拿掉再試一次。目前只用文字描述畫風，不送參考圖。
"""
import time

from common import UserError

from .base import ImageProvider, ImageResult

RUN = "https://fal.run"
PRICING = "https://api.fal.ai/v1/models/pricing"
RETRYABLE = (429, 500, 502, 503, 504)

PRESET = {"16:9": "landscape_16_9", "9:16": "portrait_16_9", "1:1": "square_hd"}
PIXELS = {  # 估算每張的百萬像素（給按像素計價的模型算價格）
    "16:9": {"1K": (1344, 768), "2K": (2048, 1152), "4K": (3840, 2160)},
    "9:16": {"1K": (768, 1344), "2K": (1152, 2048), "4K": (2160, 3840)},
    "1:1": {"1K": (1024, 1024), "2K": (2048, 2048), "4K": (2880, 2880)},
}


def megapixels(aspect, resolution):
    w, h = PIXELS.get(aspect, PIXELS["16:9"]).get(resolution, PIXELS["16:9"]["1K"])
    return w * h / 1e6


def live_price(api_key, endpoint, aspect="16:9", resolution="1K"):
    """向 fal 查目前的價格，回傳每張圖的美元價格；查不到回傳 None。"""
    try:
        import httpx
        r = httpx.get(PRICING, params={"endpoint_id": endpoint},
                      headers={"Authorization": f"Key {api_key}"}, timeout=15)
        if r.status_code != 200:
            return None
        prices = r.json().get("prices") or []
        if not prices:
            return None
        p = prices[0]
        unit = str(p.get("unit", "")).lower()
        price = float(p.get("unit_price"))
        if "megapixel" in unit or unit in ("mp", "mps"):
            return round(price * max(1.0, megapixels(aspect, resolution)), 5)
        return price
    except Exception:
        return None


def _friendly(status, text):
    t = text[:300]
    if status == 401:
        return "fal 金鑰無效，請到「設定」重新貼上"
    if status == 403:
        return "fal 帳號沒有權限或餘額不足，請到 fal.ai 儲值"
    if status == 404:
        return "fal 上找不到這個模型，可能已改名或下架，請改選其他型號"
    if status == 422:
        return f"模型不接受這組參數：{t}"
    return f"fal 回應錯誤 {status}：{t}"


class Provider(ImageProvider):
    supports_batch = False

    def __init__(self, api_key):
        try:
            import httpx
        except ImportError:
            raise UserError("缺少 httpx 套件，請重新執行 install.bat。")
        self.httpx = httpx
        self.headers = {"Authorization": f"Key {api_key}"}

    def generate(self, request, retries=3):
        endpoint = request["model"]
        aspect = request.get("aspect_ratio", "16:9")
        body = {"prompt": request["prompt"], "num_images": 1, "image_size": PRESET.get(aspect, "landscape_16_9"),
                "aspect_ratio": aspect, "output_format": "png"}
        last = ""
        dropped = False
        for attempt in range(1, retries + 2):
            try:
                r = self.httpx.post(f"{RUN}/{endpoint}", headers=self.headers, json=body, timeout=600)
                if r.status_code == 200:
                    imgs = r.json().get("images") or []
                    if not imgs:
                        return ImageResult(False, error="fal 沒有回傳圖片（可能被安全過濾），請調整畫面描述")
                    url = imgs[0].get("url", "")
                    if url.startswith("data:"):
                        import base64
                        head, b64 = url.split(",", 1)
                        return ImageResult(True, data=base64.b64decode(b64), mime=head[5:].split(";")[0])
                    img = self.httpx.get(url, timeout=120)
                    return ImageResult(True, data=img.content,
                                       mime=imgs[0].get("content_type") or img.headers.get("content-type", "image/png"))
                if r.status_code == 422 and not dropped:
                    # 有些模型不認得其中一種尺寸參數 → 只留 image_size 再試
                    body.pop("aspect_ratio", None)
                    body.pop("output_format", None)
                    dropped = True
                    continue
                last = _friendly(r.status_code, r.text)
                if r.status_code not in RETRYABLE:
                    break
            except self.httpx.HTTPError as e:
                last = f"連線失敗：{e}"
            time.sleep(min(60, 8 * attempt))
        return ImageResult(False, error=last)
