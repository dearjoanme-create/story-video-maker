"""所有圖片服務都要實作的共同接口。"""


class ImageResult:
    def __init__(self, ok, data=None, mime="image/png", error="", usage=None):
        self.ok = ok
        self.data = data
        self.mime = mime
        self.error = error
        self.usage = usage or {}

    @property
    def ext(self):
        return {"image/jpeg": ".jpg", "image/webp": ".webp"}.get(self.mime, ".png")


class ImageProvider:
    """
    request（每張圖片的需求）格式：
      {"key": "SC001", "prompt": "...", "references": [Path, ...],
       "aspect_ratio": "16:9", "resolution": "1K", "model": "..."}
    """

    supports_batch = False

    def generate(self, request):
        """即時生成一張，回傳 ImageResult。"""
        raise NotImplementedError

    def submit_batch(self, requests, display_name):
        """送出批次工作，回傳工作 ID（字串）。"""
        raise NotImplementedError

    def batch_state(self, job_id):
        """回傳 (狀態文字, 是否已結束, 是否成功)。"""
        raise NotImplementedError

    def fetch_batch(self, job_id):
        """回傳 {key: ImageResult}。"""
        raise NotImplementedError
