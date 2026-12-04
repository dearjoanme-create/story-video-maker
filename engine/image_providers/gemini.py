"""Google 官方 Gemini API 圖片生成（即時與 Batch）。"""
import base64
import json
import mimetypes
import tempfile
import time
from pathlib import Path

from common import UserError

from .base import ImageProvider, ImageResult

RETRYABLE = ("429", "500", "502", "503", "504", "RESOURCE_EXHAUSTED", "UNAVAILABLE",
             "DEADLINE", "timed out", "Timeout", "Connection", "INTERNAL")


def _mime(path):
    return mimetypes.guess_type(str(path))[0] or "image/png"


def _friendly(msg):
    m = str(msg)
    if "API key" in m or "API_KEY" in m or "PERMISSION_DENIED" in m or " 403" in m:
        return "API 金鑰無效或沒有權限（生圖需要在 Google AI Studio 啟用付費帳單）"
    if "billing" in m.lower() or "FAILED_PRECONDITION" in m:
        return "這個金鑰的專案尚未啟用付費帳單，免費額度不能生圖"
    if "NOT_FOUND" in m or " 404" in m:
        return "找不到這個模型，可能已改名，請從右側「模型」分頁改選其他型號"
    if "RESOURCE_EXHAUSTED" in m or "429" in m:
        return "請求太頻繁或額度用完（429），稍後會自動重試"
    return m[:300]


class Provider(ImageProvider):
    supports_batch = True

    def __init__(self, api_key):
        try:
            from google import genai
            from google.genai import types
        except ImportError:
            raise UserError("找不到 google-genai 套件。請重新執行安裝指令。")
        self.genai = genai
        self.types = types
        self.client = genai.Client(api_key=api_key)
        self._no_size_models = set()   # 不支援 image_size 參數的模型

    # ---------- 共用 ----------

    def _config(self, request):
        t = self.types
        kw = {"aspect_ratio": request.get("aspect_ratio", "16:9")}
        # 1K 是預設值，不指定，避免只支援 1K 的模型報錯
        if request.get("resolution") not in (None, "", "1K") and request["model"] not in self._no_size_models:
            kw["image_size"] = request["resolution"]
        return t.GenerateContentConfig(response_modalities=["IMAGE"],
                                       image_config=t.ImageConfig(**kw))

    def _parse_response(self, resp):
        cands = getattr(resp, "candidates", None) or []
        if not cands:
            fb = getattr(resp, "prompt_feedback", None)
            reason = getattr(fb, "block_reason", None) if fb else None
            return ImageResult(False, error=f"沒有回傳圖片（{reason or '可能被安全過濾'}），請調整畫面描述")
        for part in (cands[0].content.parts if cands[0].content else []) or []:
            inline = getattr(part, "inline_data", None)
            if inline and inline.data:
                usage = getattr(resp, "usage_metadata", None)
                u = {"total_tokens": getattr(usage, "total_token_count", None)} if usage else {}
                return ImageResult(True, data=inline.data, mime=inline.mime_type or "image/png", usage=u)
        reason = getattr(cands[0], "finish_reason", None)
        return ImageResult(False, error=f"沒有回傳圖片（{reason}），請調整畫面描述")

    # ---------- 即時 ----------

    def generate(self, request, retries=3):
        t = self.types
        parts = [request["prompt"]]
        for ref in request.get("references", []):
            parts.append(t.Part.from_bytes(data=Path(ref).read_bytes(), mime_type=_mime(ref)))
        last = ""
        for attempt in range(1, retries + 1):
            try:
                resp = self.client.models.generate_content(
                    model=request["model"], contents=parts, config=self._config(request))
                return self._parse_response(resp)
            except Exception as e:
                msg = str(e)
                if "image_size" in msg or ("INVALID_ARGUMENT" in msg and "size" in msg.lower()):
                    if request["model"] not in self._no_size_models:
                        self._no_size_models.add(request["model"])
                        continue   # 這個模型不支援指定解析度 → 不指定再試一次
                last = _friendly(msg)
                if not any(k in msg for k in RETRYABLE):
                    break
                time.sleep(min(60, 8 * attempt))
        return ImageResult(False, error=last)

    # ---------- Batch ----------

    def submit_batch(self, requests, display_name):
        t = self.types
        uploaded = {}
        for req in requests:
            for ref in req.get("references", []):
                k = str(ref)
                if k not in uploaded:
                    f = self.client.files.upload(file=str(ref),
                                                 config=t.UploadFileConfig(mime_type=_mime(ref)))
                    uploaded[k] = (f.uri, f.mime_type or _mime(ref))

        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False, encoding="utf-8") as fh:
            for req in requests:
                parts = [{"text": req["prompt"]}]
                for ref in req.get("references", []):
                    uri, mt = uploaded[str(ref)]
                    parts.append({"file_data": {"file_uri": uri, "mime_type": mt}})
                img_cfg = {"aspect_ratio": req.get("aspect_ratio", "16:9")}
                if req.get("resolution") not in (None, "", "1K"):
                    img_cfg["image_size"] = req["resolution"]
                line = {"key": req["key"], "request": {
                    "contents": [{"role": "user", "parts": parts}],
                    "generation_config": {"response_modalities": ["IMAGE"], "image_config": img_cfg},
                }}
                fh.write(json.dumps(line, ensure_ascii=False) + "\n")
            path = fh.name
        try:
            src = self.client.files.upload(
                file=path, config=t.UploadFileConfig(display_name=display_name, mime_type="jsonl"))
            job = self.client.batches.create(model=requests[0]["model"], src=src.name,
                                             config={"display_name": display_name})
        except Exception as e:
            raise UserError(f"批次工作送出失敗：{_friendly(e)}")
        finally:
            Path(path).unlink(missing_ok=True)
        return job.name

    def batch_state(self, job_id):
        try:
            job = self.client.batches.get(name=job_id)
        except Exception as e:
            raise UserError(f"查詢批次工作失敗：{_friendly(e)}")
        state = getattr(job.state, "name", str(job.state))
        names = {"JOB_STATE_PENDING": "排隊中", "JOB_STATE_RUNNING": "生成中",
                 "JOB_STATE_SUCCEEDED": "已完成", "JOB_STATE_FAILED": "失敗",
                 "JOB_STATE_CANCELLED": "已取消", "JOB_STATE_EXPIRED": "已逾時（超過 48 小時）"}
        done = state in ("JOB_STATE_SUCCEEDED", "JOB_STATE_FAILED",
                         "JOB_STATE_CANCELLED", "JOB_STATE_EXPIRED")
        return names.get(state, state), done, state == "JOB_STATE_SUCCEEDED"

    def fetch_batch(self, job_id):
        job = self.client.batches.get(name=job_id)
        dest = getattr(job, "dest", None)
        out = {}
        if dest and getattr(dest, "file_name", None):
            content = self.client.files.download(file=dest.file_name)
            for line in content.decode("utf-8").splitlines():
                if not line.strip():
                    continue
                item = json.loads(line)
                out[item.get("key")] = self._parse_batch_item(item)
        elif dest and getattr(dest, "inlined_responses", None):
            for i, r in enumerate(dest.inlined_responses):
                if getattr(r, "response", None):
                    out[str(i)] = self._parse_response(r.response)
                else:
                    out[str(i)] = ImageResult(False, error=str(getattr(r, "error", "未知錯誤")))
        return out

    @staticmethod
    def _parse_batch_item(item):
        if item.get("error"):
            return ImageResult(False, error=_friendly(json.dumps(item["error"], ensure_ascii=False)))
        resp = item.get("response") or {}
        cands = resp.get("candidates") or []
        if not cands:
            fb = resp.get("promptFeedback") or resp.get("prompt_feedback") or {}
            return ImageResult(False, error=f"沒有回傳圖片（{fb.get('blockReason', '可能被安全過濾')}）")
        for part in (cands[0].get("content") or {}).get("parts", []):
            inline = part.get("inlineData") or part.get("inline_data")
            if inline and inline.get("data"):
                mime = inline.get("mimeType") or inline.get("mime_type") or "image/png"
                return ImageResult(True, data=base64.b64decode(inline["data"]), mime=mime)
        reason = cands[0].get("finishReason") or cands[0].get("finish_reason")
        return ImageResult(False, error=f"沒有回傳圖片（{reason}），請調整畫面描述")
