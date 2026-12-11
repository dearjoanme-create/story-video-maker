"""上傳到 YouTube（YouTube Data API v3）。

・第一次：設定 → YouTube 上傳 → 選 client_secret.json（Google Cloud「電腦版應用程式」OAuth 用戶端）→ 登入 YouTube。
  登入時在 Google 的畫面選要上傳的頻道；權杖存在設定資料夾 youtube_upload\\token.json。
・上傳：標題、說明欄、標籤、首圖、排程公開時間。
・Google 規定：API 專案還沒通過審核時，上傳的影片會被鎖成「私人」，要到 YouTube 工作室手動改排程。
"""
import json
import shutil
import time
from datetime import datetime
from pathlib import Path

from common import SETTINGS_DIR, UserError, load_json, save_json

SCOPES = ["https://www.googleapis.com/auth/youtube.upload", "https://www.googleapis.com/auth/youtube.readonly"]
DIR = SETTINGS_DIR / "youtube_upload"
CLIENT = DIR / "client_secret.json"
TOKEN = DIR / "token.json"
INFO = DIR / "channel.json"
CATEGORY_EDUCATION = "27"


def status():
    info = load_json(INFO, default={}) if INFO.exists() else {}
    return {"client": CLIENT.exists(), "logged_in": TOKEN.exists(), "channel": info.get("title", ""),
            "channel_id": info.get("id", "")}


def set_client(path):
    src = Path(path)
    try:
        d = json.loads(src.read_text(encoding="utf-8-sig"))
    except Exception:
        raise UserError("讀不到這個檔案，請選 Google Cloud 下載的 client_secret.json。")
    if "installed" not in d:
        raise UserError("這個 client_secret.json 不是「電腦版應用程式」類型。\n"
                        "請到 Google Cloud → API 和服務 → 憑證，建立「OAuth 用戶端 ID」時選「電腦版應用程式」。")
    DIR.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, CLIENT)
    return status()


def _libs():
    try:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
        from googleapiclient.discovery import build
        from googleapiclient.http import MediaFileUpload
    except ImportError:
        raise UserError("缺少 YouTube 上傳需要的套件，請重新執行 install.bat。")
    return Request, Credentials, InstalledAppFlow, build, MediaFileUpload


def login():
    """開瀏覽器登入（選頻道），存權杖。"""
    if not CLIENT.exists():
        raise UserError("請先選擇 client_secret.json。")
    _r, _c, InstalledAppFlow, build, _m = _libs()
    flow = InstalledAppFlow.from_client_secrets_file(str(CLIENT), SCOPES)
    creds = flow.run_local_server(port=0, prompt="consent", open_browser=True,
                                  success_message="登入完成，可以關掉這個分頁，回到 Story Video Maker。")
    DIR.mkdir(parents=True, exist_ok=True)
    TOKEN.write_text(creds.to_json(), encoding="utf-8")
    yt = build("youtube", "v3", credentials=creds, cache_discovery=False)
    items = yt.channels().list(part="snippet", mine=True).execute().get("items", [])
    info = {"id": items[0]["id"], "title": items[0]["snippet"]["title"]} if items else {}
    save_json(INFO, info)
    return status()


def logout():
    for f in (TOKEN, INFO):
        f.unlink(missing_ok=True)
    return status()


def _service():
    Request, Credentials, _f, build, MediaFileUpload = _libs()
    if not TOKEN.exists():
        raise UserError("還沒登入 YouTube：請到「設定 → YouTube 上傳」登入。")
    creds = Credentials.from_authorized_user_file(str(TOKEN), SCOPES)
    if not creds.valid:
        if creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
            except Exception:
                raise UserError("YouTube 登入已過期，請到「設定 → YouTube 上傳」重新登入。")
            TOKEN.write_text(creds.to_json(), encoding="utf-8")
        else:
            raise UserError("YouTube 登入已失效，請到「設定 → YouTube 上傳」重新登入。")
    return build("youtube", "v3", credentials=creds, cache_discovery=False), MediaFileUpload


def _publish_at(local_text):
    """'2026-12-12T20:00'（電腦時間）→ YouTube 要的 UTC ISO 時間。"""
    try:
        dt = datetime.fromisoformat(local_text)
    except ValueError:
        raise UserError("排程時間格式不對。")
    dt = dt.astimezone()  # 用電腦的時區
    if (dt - datetime.now().astimezone()).total_seconds() < 15 * 60:
        raise UserError("排程時間要比現在晚至少 15 分鐘。")
    return dt.astimezone().isoformat(timespec="seconds"), dt


def _thumb_jpg(src, tmp):
    """YouTube 首圖上限 2MB：太大就壓縮。"""
    from PIL import Image
    if src.stat().st_size <= 2 * 1024 * 1024:
        return src
    im = Image.open(src).convert("RGB")
    for q in (90, 82, 75, 65):
        im.save(tmp, "JPEG", quality=q)
        if tmp.stat().st_size <= 2 * 1024 * 1024:
            break
    return tmp


def upload(project, title, description, tags, privacy="schedule", publish_at=""):
    """上傳影片＋首圖。privacy：schedule（排程公開）／private／unlisted／public。"""
    from youtube import out_dir
    video = project.final_video
    if not video.exists():
        raise UserError("影片還沒合成，請先到「⑤ 影片」合成。")
    od = out_dir(project)
    thumb = od / "首圖.jpg"
    yt, MediaFileUpload = _service()
    status_body = {"selfDeclaredMadeForKids": False}
    when = None
    if privacy == "schedule":
        iso, when = _publish_at(publish_at)
        status_body.update(privacyStatus="private", publishAt=iso)
    elif privacy in ("private", "unlisted", "public"):
        status_body["privacyStatus"] = privacy
    else:
        raise UserError("不認識的公開設定。")
    body = {"snippet": {"title": title, "description": description, "tags": tags,
                        "categoryId": CATEGORY_EDUCATION, "defaultLanguage": "zh-Hant",
                        "defaultAudioLanguage": "zh-Hant"},
            "status": status_body}
    size = video.stat().st_size / 1024 / 1024
    print(f"上傳影片到 YouTube（{size:.0f} MB）……")
    media = MediaFileUpload(str(video), chunksize=8 * 1024 * 1024, resumable=True, mimetype="video/mp4")
    req = yt.videos().insert(part="snippet,status", body=body, media_body=media)
    resp, last = None, -1
    while resp is None:
        try:
            st, resp = req.next_chunk()
        except Exception as e:
            msg = str(e)
            if "quotaExceeded" in msg or "uploadLimitExceeded" in msg:
                raise UserError("今天的 YouTube 上傳額度用完了，明天再試。")
            raise UserError(f"上傳失敗：{msg[:300]}")
        if st:
            pct = int(st.progress() * 100)
            if pct // 5 != last // 5:
                print(f"\r  上傳中 {pct}%", end="")
                last = pct
    vid = resp["id"]
    print(f"\r  ✔ 影片上傳完成（{vid}）")
    note = ""
    if thumb.exists():
        try:
            jpg = _thumb_jpg(thumb, od / "_thumb_upload.jpg")
            yt.thumbnails().set(videoId=vid, media_body=MediaFileUpload(str(jpg), mimetype="image/jpeg")).execute()
            print("  ✔ 首圖已設定")
        except Exception as e:
            note = "首圖沒有設定成功（頻道可能還沒做電話驗證：https://www.youtube.com/verify）"
            print(f"  ⚠ {note}：{str(e)[:150]}")
        finally:
            (od / "_thumb_upload.jpg").unlink(missing_ok=True)
    else:
        note = "沒有選首圖，YouTube 會用自動擷取的畫面。"
        print(f"  ⚠ {note}")
    locked = ""
    try:
        got = yt.videos().list(part="status", id=vid).execute()["items"][0]["status"]
        if privacy != "private" and got.get("privacyStatus") == "private" and not got.get("publishAt"):
            locked = ("YouTube 把影片鎖成「私人」（API 專案還沒通過審核）。"
                      "請到 YouTube 工作室手動設定排程或公開。")
            print(f"  ⚠ {locked}")
    except Exception:
        pass
    rec = {"video_id": vid, "url": f"https://youtu.be/{vid}", "studio": f"https://studio.youtube.com/video/{vid}/edit",
           "title": title, "privacy": privacy, "publish_at": when.strftime("%Y-%m-%d %H:%M") if when else "",
           "uploaded_at": time.strftime("%Y-%m-%d %H:%M:%S"), "note": note, "locked": locked}
    save_json(od / "upload.json", rec)
    project.logger().info("上傳 YouTube：%s", vid)
    if when:
        print(f"  排程公開：{rec['publish_at']}")
    print(f"\n✔ 完成！YouTube 工作室：{rec['studio']}")
    return rec


def uploaded(project):
    from youtube import out_dir
    f = out_dir(project) / "upload.json"
    return load_json(f, default={}) if f.exists() else None
