"""背景配樂：自動循環到影片結束、可調音量、旁白說話時自動壓低、頭尾淡入淡出。

音樂檔放在：
  ・專案資料夾的 music（只用在這支影片）
  ・或設定資料夾的 music（每支影片共用）
專案資料夾有音樂時優先使用。多首會依檔名順序接起來播放。
"""
from common import AUDIO_EXTS, channel_dir, channel_settings

DEFAULT = {
    "enabled": False,
    "volume_db": -18,       # 配樂音量（相對原檔，負數越小聲；建議 -15 ～ -24）
    "duck": True,           # 旁白說話時自動壓低配樂
    "fade_in_sec": 3,
    "fade_out_sec": 8,
}


def music_cfg(channel=None):
    c = dict(DEFAULT)
    c.update((channel or channel_settings()).get("music", {}))
    return c


def music_files(project):
    for d in ((project.dir / "music") if project else None, channel_dir() / "music"):
        if d and d.exists():
            files = sorted(f for f in d.iterdir() if f.is_file() and f.suffix.lower() in AUDIO_EXTS | {".ogg"})
            if files:
                return files, d
    return [], None


def build_bed(project, files, run_ff, log=None):
    """多首音樂先接成一個檔案（48 kHz 立體聲）。只有一首時直接使用原檔。"""
    if len(files) == 1:
        return files[0]
    out = project.clips_dir / "music_bed.m4a"
    args = []
    for f in files:
        args += ["-i", str(f)]
    chains = "".join(f"[{i}:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo[m{i}];"
                     for i in range(len(files)))
    joins = "".join(f"[m{i}]" for i in range(len(files)))
    args += ["-filter_complex", f"{chains}{joins}concat=n={len(files)}:v=0:a=1[out]",
             "-map", "[out]", "-c:a", "aac", "-b:a", "192k", str(out)]
    run_ff(args, log)
    return out


def mix_filter(c, total_sec):
    """回傳 filter_complex 字串。輸入：1 = 旁白，2 = 配樂（已循環）。輸出標籤 [a]。"""
    fmt = "aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo"
    fi = max(0.0, float(c["fade_in_sec"]))
    fo = max(0.0, float(c["fade_out_sec"]))
    mus = (f"[2:a]{fmt},atrim=0:{total_sec:.3f},asetpts=PTS-STARTPTS,volume={float(c['volume_db'])}dB"
           + (f",afade=t=in:st=0:d={fi}" if fi else "")
           + (f",afade=t=out:st={max(0.0, total_sec - fo):.3f}:d={fo}" if fo else ""))
    if c.get("duck", True):
        return (f"[1:a]{fmt},asplit=2[nar][sc];{mus}[mus];"
                "[mus][sc]sidechaincompress=threshold=0.02:ratio=8:attack=20:release=800[mduck];"
                "[nar][mduck]amix=inputs=2:duration=longest:dropout_transition=0:normalize=0[a]")
    return (f"[1:a]{fmt}[nar];{mus}[mus];"
            "[nar][mus]amix=inputs=2:duration=longest:dropout_transition=0:normalize=0[a]")


def music_cfg_safe():
    c = dict(DEFAULT)
    try:
        c.update(channel_settings().get("music", {}))
    except Exception:
        pass
    c.pop("_說明", None)
    return c
