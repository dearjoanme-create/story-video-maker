"""安裝後自我檢查。"""
import sys

ok = True
print(f"Python {sys.version.split()[0]}")
for mod, label in [("faster_whisper", "faster-whisper（語音辨識）"),
                   ("opencc", "OpenCC（簡轉繁）"),
                   ("google.genai", "google-genai（Gemini API）"),
                   ("PIL", "Pillow（圖片處理）"),
                   ("imageio_ffmpeg", "FFmpeg（影片合成）"),
                   ("webview", "pywebview（程式視窗）"),
                   ("keyring", "keyring（金鑰加密保存）")]:
    try:
        __import__(mod)
        print(f"  [OK] {label}")
    except Exception as e:
        ok = False
        print(f"  [X]  {label} 安裝失敗：{e}")

try:
    import opencc
    print("  簡轉繁測試：", opencc.OpenCC("s2twp").convert("软件视频内存"))
except Exception:
    pass

try:
    import imageio_ffmpeg
    print("  FFmpeg 位置：", imageio_ffmpeg.get_ffmpeg_exe())
except Exception as e:
    ok = False
    print("  [X]  FFmpeg 下載失敗：", e)

print()
print("全部安裝成功！請關閉這個視窗，之後雙擊 start.bat 啟動工具。" if ok
      else "有項目安裝失敗，請把這個視窗的內容截圖給我。")
sys.exit(0 if ok else 1)
