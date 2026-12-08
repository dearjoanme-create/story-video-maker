"""完整流程測試（給雲端自動測試用，不開視窗）。

用 Mac 內建的中文語音唸一段旁白當測試音檔，然後照介面的流程一步一步跑：
語音辨識 → 切分場景 → 內容設定 → 畫面描述 → 樣張 → 全部圖片 → 合成影片 → 首圖。
需要環境變數 GEMINI_API_KEY。結果（報告、影片、圖片）放在 SVM_E2E_OUT 資料夾。

另外 tour() 會打開真正的程式視窗，依序切換各個畫面並截圖（只在 Mac 上用 screencapture）。
"""
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

NAME = "雲端測試"
SCRIPT = ("今天想跟大家分享一個小故事。在一座安靜的海邊小鎮，住著一位喜歡畫畫的老奶奶。"
          "每天清晨，她都會帶著畫本走到燈塔旁邊，畫下海面上的第一道陽光。"
          "有一天，一個迷路的小男孩坐在她身邊，好奇地看著她的畫。"
          "老奶奶把畫筆遞給他，教他怎麼畫出波浪和雲朵。"
          "從那天起，小男孩每天都來，兩個人一起把整座小鎮畫進了畫本裡。"
          "多年以後，小男孩長大了，他在小鎮開了一間小小的畫室，牆上掛的第一幅畫，就是那座燈塔。")
STEPS = ["transcribe", "scenes", "story", "describe", "samples", "approve_bulk", "compose", "youtube"]


def _out():
    d = Path(os.environ.get("SVM_E2E_OUT") or "e2e_out").resolve()
    d.mkdir(parents=True, exist_ok=True)
    return d


def _make_audio(dst):
    import imageio_ffmpeg
    pre = os.environ.get("SVM_E2E_AUDIO")
    if pre and Path(pre).exists():      # 沙盒測試：音檔事先做好
        shutil.copy2(pre, dst)
        print(f"測試音檔：{dst}（事先準備）", flush=True)
        return
    aiff = dst.with_suffix(".aiff")
    voices = subprocess.run(["say", "-v", "?"], capture_output=True, text=True).stdout
    voice = next((v for v in ("Meijia", "Mei-Jia", "Tingting", "Ting-Ting") if v in voices), None)
    cmd = ["say", "-r", "170", "-o", str(aiff)] + (["-v", voice] if voice else []) + [SCRIPT]
    subprocess.run(cmd, check=True)
    subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-i", str(aiff), "-ar", "24000", "-ac", "1", str(dst)],
                   check=True, capture_output=True)
    print(f"測試音檔：{dst}（語音：{voice or '系統預設'}）", flush=True)


def _wait(job_id, log):
    import gui_api
    seen = 0
    while True:
        j = gui_api.RUNNER.job
        with j.lock:
            lines = list(j.lines)
            prompt = j.prompt
        for ln in lines[seen:]:
            log.write(ln + "\n")
        seen = len(lines)
        if prompt:
            ctx = " ".join(prompt.get("context") or []) + prompt.get("text", "")
            over = "超過預算" in ctx
            if over:
                log.write("（超過預算上限 → 回答「否」，不繼續花錢）\n")
            gui_api.RUNNER.answer(prompt["id"], "n" if over else "y")
        if j.done:
            log.flush()
            return j.error
        time.sleep(0.5)


def run():
    out = _out()
    os.environ.setdefault("SVM_PROJECTS_DIR", str(out / "projects"))
    import common
    common.init_user_data()
    import gui_api
    gui_api.start_server()
    api = gui_api.Api()
    audio = out / "test.wav"
    _make_audio(audio)

    d = api.new_video_defaults(str(audio))
    r = api.create_video({"name": NAME, "audio": str(audio), "style": d["style"], "model": d["model"],
                          "resolution": d["resolution"], "budget": 30, "skip_samples": False, "burn": True,
                          "content_type": "story", "people": "back", "target_sec": 10})
    if r.get("ok") is False:
        raise SystemExit(f"建立影片失敗：{r}")
    # 測試用：即時生成（不要等批次）、樣張 2 張
    sp = common.PROJECTS_DIR / NAME / "settings.json"
    s = json.loads(sp.read_text(encoding="utf-8"))
    s.setdefault("image", {}).update({"bulk_mode": "standard", "sample_count": 2})
    sp.write_text(json.dumps(s, ensure_ascii=False, indent=2), encoding="utf-8")

    report = {"steps": [], "ok": True, "platform": sys.platform, "model": d["model"]}
    if not common.get_api_key():
        report["note"] = "沒有 GEMINI_API_KEY：只建立影片，不跑 AI 步驟（介面截圖照常）。"
        (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(report["note"], flush=True)
        return 0
    with open(out / "log.txt", "w", encoding="utf-8") as log:
        for step in STEPS:
            t0 = time.time()
            log.write(f"\n===== {step} =====\n")
            print(f"▶ {step}", flush=True)
            try:
                jid = api.run(step, NAME, {})
                err = jid.get("error") if isinstance(jid, dict) and jid.get("ok") is False else _wait(jid, log)
            except Exception as e:
                err = repr(e)
            sec = round(time.time() - t0, 1)
            report["steps"].append({"step": step, "seconds": sec, "error": err})
            print(f"  {'✘ ' + err if err else '✔'}（{sec} 秒）", flush=True)
            if err:
                report["ok"] = False
                if step not in ("youtube",):
                    break

    p = common.PROJECTS_DIR / NAME
    vid = p / "final_video.mp4"
    if vid.exists():
        shutil.copy2(vid, out / "final_video.mp4")
        try:
            import av
            with av.open(str(vid)) as c:
                report["video_seconds"] = round(float(c.duration) / 1e6, 1)
                report["video_size"] = [c.streams.video[0].width, c.streams.video[0].height]
        except Exception as e:
            report["video_probe_error"] = repr(e)
    imgs = sorted((p / "images").glob("*.*")) if (p / "images").exists() else []
    report["images"] = len(imgs)
    (out / "images").mkdir(exist_ok=True)
    for f in imgs[:8]:
        shutil.copy2(f, out / "images" / f.name)
    for f in (p / "youtube").glob("首圖*.jpg") if (p / "youtube").exists() else []:
        shutil.copy2(f, out / f.name)
    if p.joinpath("subtitles.srt").exists():
        shutil.copy2(p / "subtitles.srt", out / "subtitles.srt")
    man = common.load_json(p / "manifest.json", default={})
    report["image_jobs"] = len(man.get("image_jobs", []))
    err_log = common.LOGS_DIR / "error.log"
    if err_log.exists():
        shutil.copy2(err_log, out / "error.log")
        print(err_log.read_text(encoding="utf-8")[-4000:], flush=True)
    (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)
    return 0 if report["ok"] else 1


# ---------- 介面截圖 ----------
TOUR = [
    ("01_首頁", "go('home')"),
    ("02_新影片設定", "newVideoDialog(%(audio)s)"),
    ("03_設定", "closeModal && closeModal(); settingsDialog()"),
    ("04_旁白", "closeModal && closeModal(); go('project', %(name)s, 'voice')"),
    ("05_字幕", "go('project', %(name)s, 'subs')"),
    ("06_場景", "go('project', %(name)s, 'scenes')"),
    ("07_圖片", "go('project', %(name)s, 'images')"),
    ("08_影片", "go('project', %(name)s, 'video')"),
    ("09_首圖", "go('project', %(name)s, 'publish')"),
    ("10_影片設定", "videoSettingsDialog()"),
]


def tour(window):
    """視窗載入後：依序切換畫面並截圖，完成後結束程式。"""
    out = _out() / "shots"
    out.mkdir(parents=True, exist_ok=True)
    audio = json.dumps(str(_out() / "test.wav"), ensure_ascii=False)
    name = json.dumps(NAME, ensure_ascii=False)

    def go():
        time.sleep(6)
        for fname, js in TOUR:
            try:
                window.evaluate_js("try{" + (js % {"audio": audio, "name": name}) + "}catch(e){console.log(e)}")
            except Exception as e:
                print("tour js error", fname, e, flush=True)
            time.sleep(4)
            subprocess.run(["screencapture", "-x", str(out / f"{fname}.png")])
            print("shot", fname, flush=True)
        sys.stdout.flush()
        os._exit(0)
    threading.Thread(target=go, daemon=True).start()
