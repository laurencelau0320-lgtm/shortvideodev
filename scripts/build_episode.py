#!/usr/bin/env python3
"""
《许都暗局》零成本日更动态漫合成流水线
功能：
1. 读取分镜配置 JSON（如 ep01/ep01_script.json）
2. 调用免费开源 Edge-TTS 生成分角色配音（旁白/荀彧/曹操/黑衣人）
3. 自动裁切右下角水印（默认放大 1.07 倍）并施加 Ken Burns 缓慢推拉运镜
4. 生成精确时间轴 SRT 字幕文件（可直接导入剪映精修）
5. 使用 FFmpeg 拼接输出 1080x1920 (9:16) 竖屏成片样片
"""

import argparse
import asyncio
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path


def find_ffmpeg_tools() -> tuple[str, str]:
    ffmpeg = shutil.which("ffmpeg")
    ffprobe = shutil.which("ffprobe")
    if ffmpeg and ffprobe:
        return ffmpeg, ffprobe

    # Search WinGet package directory (useful right after winget install before terminal restart)
    local_app = Path(os.environ.get("LOCALAPPDATA", ""))
    winget_root = local_app / "Microsoft" / "WinGet" / "Packages"
    if winget_root.exists():
        for exe in winget_root.rglob("ffmpeg.exe"):
            probe = exe.parent / "ffprobe.exe"
            if probe.exists():
                return str(exe), str(probe)

    raise RuntimeError("未找到 ffmpeg/ffprobe，请先安装：winget install Gyan.FFmpeg")


def format_srt_time(seconds: float) -> str:
    ms = int(round(max(0.0, seconds) * 1000))
    h, rem = divmod(ms, 3600000)
    m, rem = divmod(rem, 60000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def get_audio_duration(ffprobe: str, path: Path) -> float:
    cmd = [
        ffprobe,
        "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        str(path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return float(res.stdout.strip())


async def synthesize_voice(text: str, voice_cfg: dict, out_path: Path) -> None:
    import edge_tts

    communicate = edge_tts.Communicate(
        text=text,
        voice=voice_cfg["voice"],
        rate=voice_cfg.get("rate", "+0%"),
        pitch=voice_cfg.get("pitch", "+0Hz"),
    )
    await communicate.save(str(out_path))


def build_motion_filter(
    motion: str,
    width: int,
    height: int,
    fps: int,
    frames: int,
    watermark_scale: float,
    is_last: bool,
) -> str:
    # Step 1: Overscan slightly to crop bottom-right watermark cleanly (anchored to top-left/center-top)
    ow = int(round(width * watermark_scale))
    oh = int(round(height * watermark_scale))
    # Ensure even dimensions
    ow += ow % 2
    oh += oh % 2
    # Crop from (x=0, y=0) biased slightly up-left so bottom-right corner watermark is completely removed
    crop_x = max(0, int((ow - width) * 0.25))
    crop_y = max(0, int((oh - height) * 0.15))
    # Upscale 2x before zoompan to prevent jitter
    zw, zh = width * 2, height * 2

    base = (
        f"scale={ow}:{oh}:force_original_aspect_ratio=increase,"
        f"crop={width}:{height}:{crop_x}:{crop_y},"
        f"scale={zw}:{zh}:flags=lanczos,"
    )

    denom = max(1, frames - 1)
    if motion == "zoom_in_slow":
        zp = f"zoompan=z='1+0.06*(on/{denom})':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={width}x{height}:fps={fps}"
    elif motion == "zoom_in_fast":
        zp = f"zoompan=z='1+0.14*(on/{denom})':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={width}x{height}:fps={fps}"
    elif motion == "zoom_out":
        zp = f"zoompan=z='1.10-0.10*(on/{denom})':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={width}x{height}:fps={fps}"
    elif motion == "pan_down":
        zp = f"zoompan=z='1.08':x='iw/2-(iw/zoom/2)':y='(ih-ih/zoom)*(on/{denom})':d={frames}:s={width}x{height}:fps={fps}"
    else:  # zoom_in
        zp = f"zoompan=z='1+0.09*(on/{denom})':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={width}x{height}:fps={fps}"

    extras = ",vignette=PI/6,format=yuv420p"
    if is_last and frames > fps:
        fade_start = max(0.0, (frames / fps) - 0.8)
        extras = f",vignette=PI/6,fade=t=out:st={fade_start:.3f}:d=0.8,format=yuv420p"

    return base + zp + extras


def run_build(script_path: Path, rebuild_audio: bool = False, audio_only: bool = False) -> None:
    ep_dir = script_path.parent
    cfg = json.loads(script_path.read_text(encoding="utf-8"))

    width = int(cfg.get("width", 1080))
    height = int(cfg.get("height", 1920))
    fps = int(cfg.get("fps", 30))
    wm_scale = float(cfg.get("crop_watermark_scale", 1.07))
    voices = cfg["voices"]
    shots = cfg["shots"]

    audio_dir = ep_dir / "audio"
    clips_dir = ep_dir / "output" / "_clips"
    out_dir = ep_dir / "output"
    audio_dir.mkdir(parents=True, exist_ok=True)
    clips_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)

    print(f"[1/4] 正在生成分角色配音（共 {len(shots)} 句）...")
    audio_paths: list[Path] = []
    for shot in shots:
        sid = shot["id"]
        out_mp3 = audio_dir / f"shot_{sid}_{shot['role']}.mp3"
        if rebuild_audio or not out_mp3.exists() or out_mp3.stat().st_size == 0:
            vcfg = voices[shot["role"]]
            asyncio.run(synthesize_voice(shot["subtitle"], vcfg, out_mp3))
            print(f"  + 生成配音: {out_mp3.name} ({out_mp3.stat().st_size} bytes)")
        else:
            print(f"  = 复用配音: {out_mp3.name}")
        audio_paths.append(out_mp3)

    if audio_only:
        print("✅ 配音生成完成（audio-only 模式）。")
        return

    ffmpeg, ffprobe = find_ffmpeg_tools()
    durations = [get_audio_duration(ffprobe, p) for p in audio_paths]

    print("[2/4] 正在生成精确时间轴 SRT 字幕...")
    srt_lines = []
    cursor = 0.0
    for idx, (shot, dur) in enumerate(zip(shots, durations), start=1):
        start = cursor
        end = cursor + dur
        srt_lines.append(
            f"{idx}\n{format_srt_time(start)} --> {format_srt_time(end)}\n{shot['subtitle']}\n"
        )
        cursor = end + float(shot.get("pause_after", 0.35))

    srt_path = out_dir / f"ep{cfg['episode']:02d}_{cfg['title']}_字幕.srt"
    srt_path.write_text("\n".join(srt_lines), encoding="utf-8")
    print(f"  + 字幕已保存: {srt_path.name}（总时长约 {cursor:.1f} 秒）")

    print("[3/4] 正在渲染各分镜片段（支持真视频混编 + 去角标 + Ken Burns 运镜）...")
    clip_paths: list[Path] = []
    for idx, (shot, mp3, dur) in enumerate(zip(shots, audio_paths, durations)):
        pause = float(shot.get("pause_after", 0.35))
        total_dur = dur + pause
        frames = max(fps, int(round(total_dur * fps)))
        clip_path = clips_dir / f"clip_{shot['id']}.mp4"
        video_rel = shot.get("video", "").strip()
        is_last = idx == len(shots) - 1

        if video_rel:
            vid_path = ep_dir / video_rel
            if not vid_path.exists():
                raise FileNotFoundError(f"找不到真视频片段: {vid_path}")
            src_dur = get_audio_duration(ffprobe, vid_path)
            ow = int(round(width * wm_scale))
            oh = int(round(height * wm_scale))
            ow += ow % 2
            oh += oh % 2
            crop_x = max(0, int((ow - width) * 0.25))
            crop_y = max(0, int((oh - height) * 0.15))
            # If voiceover is longer than 5s source clip, gently slow down (up to 1.8x) or hold last frame
            speed_factor = max(1.0, min(1.8, total_dur / max(0.5, src_dur)))
            vf_parts = [
                f"setpts={speed_factor:.4f}*PTS",
                f"fps={fps}",
                f"scale={ow}:{oh}:force_original_aspect_ratio=increase",
                f"crop={width}:{height}:{crop_x}:{crop_y}",
                "vignette=PI/6",
            ]
            if total_dur > src_dur * speed_factor:
                pad_t = total_dur - src_dur * speed_factor + 0.1
                vf_parts.append(f"tpad=stop_mode=clone:stop_duration={pad_t:.3f}")
            if is_last:
                fade_start = max(0.0, total_dur - 0.8)
                vf_parts.append(f"fade=t=out:st={fade_start:.3f}:d=0.8")
            vf_parts.append("format=yuv420p")
            vf = ",".join(vf_parts)
            cmd = [
                ffmpeg, "-y",
                "-i", str(vid_path),
                "-i", str(mp3),
                "-map", "0:v:0",
                "-map", "1:a:0",
                "-vf", vf,
                "-af", f"apad=pad_dur={pause:.3f}",
                "-t", f"{total_dur:.3f}",
                "-c:v", "libx264",
                "-preset", "medium",
                "-crf", "20",
                "-c:a", "aac",
                "-b:a", "192k",
                "-ar", "44100",
                "-ac", "2",
                "-movflags", "+faststart",
                str(clip_path),
            ]
            tag = f"真视频:{video_rel}, x{speed_factor:.2f}"
        else:
            img_path = ep_dir / shot["image"]
            if not img_path.exists():
                raise FileNotFoundError(f"找不到分镜图: {img_path}")
            vf = build_motion_filter(
                motion=shot.get("motion", "zoom_in"),
                width=width,
                height=height,
                fps=fps,
                frames=frames,
                watermark_scale=wm_scale,
                is_last=is_last,
            )
            cmd = [
                ffmpeg, "-y",
                "-loop", "1",
                "-i", str(img_path),
                "-i", str(mp3),
                "-vf", vf,
                "-af", f"apad=pad_dur={pause:.3f}",
                "-t", f"{total_dur:.3f}",
                "-c:v", "libx264",
                "-preset", "medium",
                "-crf", "20",
                "-c:a", "aac",
                "-b:a", "192k",
                "-ar", "44100",
                "-ac", "2",
                "-movflags", "+faststart",
                str(clip_path),
            ]
            tag = shot.get("motion", "zoom_in")

        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        clip_paths.append(clip_path)
        print(f"  + 完成镜头 {shot['id']} ({total_dur:.2f}s, {tag})")

    print("[4/4] 正在无缝拼接最终竖屏样片...")
    concat_file = clips_dir / "concat.txt"
    concat_lines = [f"file '{p.as_posix()}'" for p in clip_paths]
    concat_file.write_text("\n".join(concat_lines), encoding="utf-8")

    output_mp4 = out_dir / cfg.get("output_name", f"ep{cfg['episode']:02d}_draft.mp4")
    cmd = [
        ffmpeg, "-y",
        "-f", "concat",
        "-safe", "0",
        "-i", str(concat_file),
        "-c", "copy",
        "-movflags", "+faststart",
        str(output_mp4),
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    print(f"\n✅ 合成完成！\n  成片: {output_mp4}\n  字幕: {srt_path}\n  总时长: {cursor:.1f} 秒")


def main() -> None:
    parser = argparse.ArgumentParser(description="《许都暗局》动态漫自动合成脚本")
    parser.add_argument("script", help="分镜配置 JSON 路径，例如 ep01/ep01_script.json")
    parser.add_argument("--rebuild-audio", action="store_true", help="强制重新生成配音")
    parser.add_argument("--audio-only", action="store_true", help="仅生成配音文件（无需 ffmpeg）")
    args = parser.parse_args()
    run_build(Path(args.script).resolve(), rebuild_audio=args.rebuild_audio, audio_only=args.audio_only)


if __name__ == "__main__":
    main()
