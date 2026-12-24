#!/usr/bin/env python3
"""
为《许都暗局》第 1 集生成：
1. 无版权暗黑古装悬疑 BGM + 关键帧卡点音效（纯 numpy 合成，44.1kHz 立体声）
2. 高对比度 ASS 竖屏中文字幕（重点钩子词「曹氏宗亲」朱砂红高亮）
3. 混合真视频 + 配音 + 闪避 BGM/音效 + 烧录字幕 -> 最终完整版 MP4
"""

import os
import re
import shutil
import subprocess
import wave
from pathlib import Path

import numpy as np

EP_DIR = Path(r"d:\Antigravity\xudu_anju\ep01")
OUT_DIR = EP_DIR / "output"
BASE_MP4 = OUT_DIR / "ep01_空食盒_混合真视频版.mp4"
SRT_PATH = OUT_DIR / "ep01_空食盒_字幕.srt"
BGM_WAV = EP_DIR / "audio" / "ep01_dark_bgm_sfx.wav"
ASS_PATH = OUT_DIR / "ep01_空食盒_精修字幕.ass"
FINAL_MP4 = OUT_DIR / "ep01_空食盒_最终完整版.mp4"


def find_ffmpeg() -> tuple[str, str]:
    ff = shutil.which("ffmpeg")
    fp = shutil.which("ffprobe")
    if ff and fp:
        return ff, fp
    winget_root = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Packages"
    for exe in winget_root.rglob("ffmpeg.exe"):
        probe = exe.parent / "ffprobe.exe"
        if probe.exists():
            return str(exe), str(probe)
    raise RuntimeError("未找到 ffmpeg")


def get_duration(ffprobe: str, path: Path) -> float:
    res = subprocess.run(
        [ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        capture_output=True,
        text=True,
        check=True,
    )
    return float(res.stdout.strip())


def parse_srt_time(ts: str) -> float:
    hh, mm, rest = ts.strip().split(":")
    ss, ms = rest.split(",")
    return int(hh) * 3600 + int(mm) * 60 + int(ss) + int(ms) / 1000.0


def fmt_ass_time(sec: float) -> str:
    cs = int(round(max(0.0, sec) * 100))
    h, rem = divmod(cs, 360000)
    m, rem = divmod(rem, 6000)
    s, cs = divmod(rem, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def build_ass_from_srt(srt_path: Path, ass_path: Path) -> list[tuple[float, float, str]]:
    text = srt_path.read_text(encoding="utf-8-sig")
    blocks = re.split(r"\r?\n\s*\r?\n", text.strip())
    entries: list[tuple[float, float, str]] = []
    for block in blocks:
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if len(lines) < 3 or "-->" not in lines[1]:
            continue
        t0_s, t1_s = lines[1].split("-->")
        t0, t1 = parse_srt_time(t0_s), parse_srt_time(t1_s)
        content = " ".join(lines[2:])
        entries.append((t0, t1, content))

    header = """[Script Info]
Title: 许都暗局 第1集 空食盒
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Microsoft YaHei,54,&H00E8F1F8,&H000000FF,&H000B0B0D,&H88000000,-1,0,0,0,100,100,2,0,1,4,2,2,70,70,210,1
Style: Title,Microsoft YaHei,68,&H00D8B46C,&H000000FF,&H0009090B,&H99000000,-1,0,0,0,100,100,8,0,1,5,3,8,60,60,150,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    ev_lines = [
        # Subtle opening series badge for first 3.2 seconds
        r"Dialogue: 1,0:00:00.00,0:00:03.20,Title,,0,0,0,,{\fad(180,500)}许都暗局 · 第一集《空食盒》",
    ]
    for t0, t1, content in entries:
        styled = content
        # Highlight key dramatic twist words in crimson red / warm gold
        if "曹氏宗亲" in styled:
            styled = styled.replace("曹氏宗亲", r"{\c&H003838E8&\fs64}曹氏宗亲{\r}")
        if "不敢称帝" in styled:
            styled = styled.replace("不敢称帝", r"{\c&H0058B8F0&}不敢称帝{\r}")
        if "空食盒" in styled:
            styled = styled.replace("空食盒", r"{\c&H0058B8F0&}空食盒{\r}")
        # Insert clean line break for long subtitles so they look balanced on 9:16
        if len(content) > 18 and "；" in styled:
            styled = styled.replace("；", r"；\N")
        elif len(content) > 19 and "——" in styled:
            styled = styled.replace("——", r"——\N")
        elif len(content) > 20 and "，" in styled:
            mid = styled.find("，", len(styled) // 3)
            if mid != -1:
                styled = styled[: mid + 1] + r"\N" + styled[mid + 1 :]
        ev_lines.append(
            f"Dialogue: 0,{fmt_ass_time(t0)},{fmt_ass_time(t1)},Default,,0,0,0,,{{\\fad(80,120)}}{styled}"
        )

    ass_path.write_text(header + "\n".join(ev_lines) + "\n", encoding="utf-8")
    return entries


def add_boom(buf: np.ndarray, sr: int, at_sec: float, freq_start: float = 95.0, freq_end: float = 34.0, dur: float = 1.6, amp: float = 0.75) -> None:
    i0 = int(at_sec * sr)
    n = int(dur * sr)
    if i0 >= len(buf):
        return
    n = min(n, len(buf) - i0)
    t = np.linspace(0, n / sr, n, endpoint=False)
    freq = freq_start * ((freq_end / freq_start) ** (t / dur))
    phase = 2 * np.pi * np.cumsum(freq) / sr
    env = np.exp(-3.2 * t / dur) * (1.0 - np.exp(-90.0 * t))
    sig = np.sin(phase) * env + 0.25 * np.sin(phase * 2.0) * np.exp(-7.0 * t / dur)
    # Tiny crisp attack transient
    rng = np.random.default_rng(42 + i0)
    thump = rng.normal(0, 1, n) * np.exp(-45.0 * t) * 0.22
    mono = (sig + thump) * amp
    buf[i0 : i0 + n, 0] += mono
    buf[i0 : i0 + n, 1] += mono * 0.96


def add_guqin_pluck(buf: np.ndarray, sr: int, at_sec: float, freq: float, dur: float = 3.2, amp: float = 0.20, pan: float = 0.0) -> None:
    i0 = int(at_sec * sr)
    n = int(dur * sr)
    if i0 >= len(buf):
        return
    n = min(n, len(buf) - i0)
    t = np.linspace(0, n / sr, n, endpoint=False)
    env = np.exp(-1.55 * t) * (1.0 - np.exp(-180.0 * t))
    # Subtle string vibrato + warm harmonics
    vib = 1.0 + 0.0028 * np.sin(2 * np.pi * 4.5 * t) * np.minimum(1.0, t / 0.5)
    sig = (
        np.sin(2 * np.pi * freq * vib * t)
        + 0.42 * np.sin(2 * np.pi * freq * 2.0 * vib * t) * np.exp(-2.2 * t)
        + 0.18 * np.sin(2 * np.pi * freq * 3.0 * t) * np.exp(-3.8 * t)
        + 0.08 * np.sin(2 * np.pi * freq * 4.0 * t) * np.exp(-5.0 * t)
    ) * env * amp
    lg = np.clip(1.0 - pan, 0.2, 1.0)
    rg = np.clip(1.0 + pan, 0.2, 1.0)
    buf[i0 : i0 + n, 0] += sig * lg
    buf[i0 : i0 + n, 1] += sig * rg


def add_riser(buf: np.ndarray, sr: int, start_sec: float, end_sec: float, amp: float = 0.28) -> None:
    i0 = int(start_sec * sr)
    i1 = min(len(buf), int(end_sec * sr))
    n = max(0, i1 - i0)
    if n == 0:
        return
    t = np.linspace(0, n / sr, n, endpoint=False)
    dur = n / sr
    frac = t / dur
    freq = 110.0 * (2.6 ** frac)
    phase = 2 * np.pi * np.cumsum(freq) / sr
    env = (frac ** 2.1) * amp
    rng = np.random.default_rng(7)
    noise = rng.normal(0, 1, n)
    # Simple low-pass-like smoothing
    noise = np.convolve(noise, np.ones(12) / 12.0, mode="same")
    sig = (0.65 * np.sin(phase) + 0.35 * noise) * env
    buf[i0:i1, 0] += sig * 0.95
    buf[i0:i1, 1] += sig


def synthesize_bgm_sfx(total_dur: float, entries: list[tuple[float, float, str]], out_wav: Path) -> None:
    sr = 44100
    n = int(np.ceil((total_dur + 0.2) * sr))
    t = np.linspace(0, n / sr, n, endpoint=False)
    buf = np.zeros((n, 2), dtype=np.float32)

    # 1. Dark D-minor orchestral/sub drone bed (deep, moody, never clashes with speech)
    lfo1 = 0.72 + 0.28 * np.sin(2 * np.pi * 0.09 * t)
    lfo2 = 0.65 + 0.35 * np.sin(2 * np.pi * 0.06 * t + 1.2)
    drone_l = (
        0.16 * np.sin(2 * np.pi * 73.42 * t)         # D2
        + 0.11 * np.sin(2 * np.pi * 73.70 * t)       # gentle detuned warmth
        + 0.08 * np.sin(2 * np.pi * 110.00 * t) * lfo1  # A2
        + 0.05 * np.sin(2 * np.pi * 146.83 * t) * lfo2  # D3
    )
    drone_r = (
        0.16 * np.sin(2 * np.pi * 73.42 * t + 0.2)
        + 0.11 * np.sin(2 * np.pi * 73.15 * t)
        + 0.08 * np.sin(2 * np.pi * 110.00 * t + 0.4) * lfo2
        + 0.05 * np.sin(2 * np.pi * 146.83 * t + 0.3) * lfo1
    )
    # Slow overall dramatic build from 0 to cliffhanger
    arc = 0.65 + 0.45 * np.clip(t / max(1.0, total_dur), 0.0, 1.0)
    fade_in = np.minimum(1.0, t / 0.8)
    fade_out = np.minimum(1.0, np.maximum(0.0, (total_dur - t) / 0.9))
    buf[:, 0] += drone_l * arc * fade_in * fade_out
    buf[:, 1] += drone_r * arc * fade_in * fade_out

    # 2. Sparse eerie guqin-like minor pentatonic notes (D - F - G - A - Bb)
    notes = [
        (0.5, 293.66, -0.3),   # D4
        (6.4, 220.00, 0.25),   # A3
        (10.5, 233.08, -0.2),  # Bb3 (tension)
        (13.0, 174.61, 0.2),   # F3
        (19.9, 293.66, -0.25), # D4
        (25.2, 233.08, 0.3),   # Bb3
        (30.4, 220.00, -0.3),  # A3
        (34.8, 146.83, 0.1),   # D3 (heavy for Cao Cao)
        (39.0, 233.08, -0.2),  # Bb3
        (43.2, 349.23, 0.35),  # F4 (high eerie)
        (46.2, 233.08, -0.35), # Bb3
    ]
    for at, fq, pan in notes:
        if at < total_dur - 1.0:
            add_guqin_pluck(buf, sr, at, fq, dur=3.0, amp=0.14, pan=pan)

    # 3. Subtle heartbeat / suspense taiko pulse starting after 12.5s
    pulse_t = 12.7
    while pulse_t < total_dur - 2.2:
        intensity = 0.22 + 0.18 * (pulse_t / total_dur)
        add_boom(buf, sr, pulse_t, freq_start=72.0, freq_end=38.0, dur=0.45, amp=intensity)
        add_boom(buf, sr, pulse_t + 0.32, freq_start=62.0, freq_end=34.0, dur=0.35, amp=intensity * 0.65)
        pulse_t += 2.2 if pulse_t < 33.0 else 1.6

    # 4. Big dramatic SFX hits timed to Episode 1 story beats
    add_boom(buf, sr, 0.02, freq_start=115.0, freq_end=32.0, dur=1.8, amp=0.90)  # Opening slam!
    if len(entries) >= 3:
        add_boom(buf, sr, entries[2][0], freq_start=90.0, freq_end=34.0, dur=1.4, amp=0.60)  # Scroll burns
    if len(entries) >= 6:
        add_boom(buf, sr, entries[5][0], freq_start=105.0, freq_end=30.0, dur=1.9, amp=0.82)  # Cao Cao wrath
    if len(entries) >= 8:
        t_hook = entries[7][0]
        add_riser(buf, sr, max(0.0, t_hook - 1.8), t_hook + 1.5, amp=0.32)
        add_boom(buf, sr, entries[7][1] - 0.55, freq_start=125.0, freq_end=28.0, dur=2.2, amp=0.95)  # "曹氏宗亲" cliffhanger slam!

    # Soft limiter & normalize safely
    buf = np.tanh(buf * 1.15)
    peak = float(np.max(np.abs(buf))) or 1.0
    buf = buf / peak * 0.88
    pcm = (buf * 32767.0).astype(np.int16)

    out_wav.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out_wav), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())


def main() -> None:
    ffmpeg, ffprobe = find_ffmpeg()
    dur = get_duration(ffprobe, BASE_MP4)
    print(f"[1/3] 正在生成高对比度 ASS 字幕（视频时长 {dur:.2f}s）...")
    entries = build_ass_from_srt(SRT_PATH, ASS_PATH)
    print(f"  + ASS 字幕已生成: {ASS_PATH.name}（共 {len(entries)} 条）")

    print("[2/3] 正在合成暗黑悬疑 BGM + 卡点音效...")
    synthesize_bgm_sfx(dur, entries, BGM_WAV)
    print(f"  + BGM/音效已生成: {BGM_WAV.name} ({BGM_WAV.stat().st_size / 1024 / 1024:.2f} MB)")

    print("[3/3] 正在混音并烧录字幕 -> 最终完整版 MP4...")
    # Copy ASS to a simple ASCII path inside OUT_DIR or escape colon/backslashes for libass on Windows
    ass_arg = str(ASS_PATH).replace("\\", "/").replace(":", "\\:")
    filter_complex = (
        f"[0:v]ass='{ass_arg}'[vout];"
        "[0:a]volume=1.18[vo];"
        "[1:a]volume=0.38[bgm];"
        "[vo][bgm]amix=inputs=2:duration=first:dropout_transition=2,alimiter=limit=0.95[aout]"
    )
    cmd = [
        ffmpeg, "-y",
        "-i", str(BASE_MP4),
        "-i", str(BGM_WAV),
        "-filter_complex", filter_complex,
        "-map", "[vout]",
        "-map", "[aout]",
        "-c:v", "libx264",
        "-preset", "medium",
        "-crf", "19",
        "-c:a", "aac",
        "-b:a", "192k",
        "-ar", "44100",
        "-ac", "2",
        "-movflags", "+faststart",
        str(FINAL_MP4),
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    print(f"\n✅ 最终完整版完成！\n  {FINAL_MP4} ({FINAL_MP4.stat().st_size / 1024 / 1024:.2f} MB)")


if __name__ == "__main__":
    main()
