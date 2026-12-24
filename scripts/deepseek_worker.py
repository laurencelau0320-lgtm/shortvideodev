#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
deepseek_worker.py —— 通用 DeepSeek 总指挥派活器（支持文本 / 原图直传 / 视频机械抽帧 / 音频机械转写）

定位：
  - 总指挥（Gemini）：拆解需求、定义接口与验收标准、调用本脚本派活、审查/测试/优化结果
  - 执行兵（DeepSeek）：直接接收原始数据执行代码生成、数据处理、多模态分析与文案任务

原始数据直传策略（不经 Gemini 预先解读清洗）：
  - 文本：直接传入
  - 图片（--image）：转 Base64 data URL 原图直传 DeepSeek 视觉模型（默认自动切换 deepseek-flash）
  - 视频（--video）：TODO - 当前 DeepSeek 标准 API 暂无原生视频流输入；
                      暂由 FFmpeg 纯机械抽关键帧 PNG 原图直传 deepseek-flash（后续接口升级可替换）
  - 音频（--audio）：TODO - 当前 DeepSeek 标准 API 暂无原生音频流输入；
                      暂由本地 faster-whisper 纯机械转写带时间戳逐字稿直传（后续接口升级可替换）

安全原则：
  - 仅从环境变量 DEEPSEEK_API_KEY（进程级或 Windows 用户级）读取密钥，绝不硬编码、绝不打印明文。
"""

import argparse
import base64
import json
import mimetypes
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

MODE_SYSTEM_PROMPTS = {
    "code": (
        "你是资深软件工程师。严格按照总指挥给出的任务规范与接口约束输出完整、可直接运行的源代码。"
        "只输出代码本身，不要输出多余解释；如果必须用代码块包裹，只返回一个完整代码块。"
    ),
    "data": (
        "你是严谨的数据处理与结构化转换工程师。严格按照总指挥给出的规则处理输入数据。"
        "只输出最终结果，不要输出多余解释。"
    ),
    "text": (
        "你是专业内容与方案执行助手。严格按照总指挥给出的任务要求和格式输出高质量结果，简洁精准。"
    ),
}

VISION_DEFAULT_MODEL = "deepseek-flash"


def get_api_key() -> str:
    key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if key:
        return key
    if sys.platform == "win32":
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Environment") as reg:
                val, _ = winreg.QueryValueEx(reg, "DEEPSEEK_API_KEY")
                if isinstance(val, str) and val.strip():
                    return val.strip()
        except OSError:
            pass
    return ""


def find_ffmpeg() -> str:
    ff = shutil.which("ffmpeg")
    if ff:
        return ff
    winget_root = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Packages"
    if winget_root.exists():
        for exe in winget_root.rglob("ffmpeg.exe"):
            return str(exe)
    raise RuntimeError("未找到 ffmpeg，请先安装：winget install Gyan.FFmpeg")


def strip_single_code_fence(text: str) -> str:
    s = text.strip()
    m = re.match(r"^```[a-zA-Z0-9_+-]*\r?\n(.*?)\r?\n```$", s, flags=re.DOTALL)
    return m.group(1) if m else text


def encode_image_to_data_url(path: Path) -> tuple[str, int]:
    data = path.read_bytes()
    mime, _ = mimetypes.guess_type(str(path))
    if not mime or not mime.startswith("image/"):
        ext = path.suffix.lower()
        mime = {
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".webp": "image/webp",
            ".gif": "image/gif",
        }.get(ext, "image/png")
    b64 = base64.b64encode(data).decode("ascii")
    return f"data:{mime};base64,{b64}", len(data)


def extract_video_frames(video_path: Path, out_dir: Path, fps: float, max_frames: int) -> list[Path]:
    """使用 FFmpeg 纯机械抽关键帧 PNG（不做任何主观语义解读）。"""
    ffmpeg = find_ffmpeg()
    frame_dir = out_dir / f"frames_{video_path.stem}"
    frame_dir.mkdir(parents=True, exist_ok=True)
    pattern = frame_dir / "frame_%03d.png"
    cmd = [
        ffmpeg, "-y",
        "-i", str(video_path),
        "-vf", f"fps={fps}",
        "-frames:v", str(max_frames),
        str(pattern),
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    return sorted(frame_dir.glob("frame_*.png"))


def extract_audio_from_video(video_path: Path, out_dir: Path) -> Path | None:
    """尝试从视频无损/轻量提取单声道 16kHz WAV 音轨，无音轨则返回 None。"""
    ffmpeg = find_ffmpeg()
    wav_path = out_dir / f"{video_path.stem}.wav"
    cmd = [
        ffmpeg, "-y",
        "-i", str(video_path),
        "-vn",
        "-acodec", "pcm_s16le",
        "-ar", "16000",
        "-ac", "1",
        str(wav_path),
    ]
    res = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    if res.returncode != 0 or not wav_path.exists() or wav_path.stat().st_size <= 44:
        return None
    return wav_path


def transcribe_audio_verbatim(audio_path: Path, whisper_model: str = "small") -> str:
    """
    使用本地开源 faster-whisper 纯机械转写带时间戳逐字稿，原话直传 DeepSeek。
    若未安装 faster-whisper，给出明确安装提示并终止（不静默下载大文件）。
    """
    try:
        from faster_whisper import WhisperModel
    except ImportError as e:
        raise RuntimeError(
            "未安装 faster-whisper，无法对音频/音轨做本地机械转写。\n"
            "请先安装：pip install faster-whisper\n"
            "（或先提供已有 SRT/文本稿，或等待 DeepSeek API 原生音频接口上线后替换）"
        ) from e

    model = WhisperModel(whisper_model, device="auto", compute_type="int8")
    segments, _ = model.transcribe(str(audio_path), vad_filter=True)
    lines = []
    for seg in segments:
        lines.append(f"[{seg.start:.2f}s -> {seg.end:.2f}s] {seg.text.strip()}")
    return "\n".join(lines).strip()


def call_deepseek(
    api_key: str,
    base_url: str,
    model: str,
    system_prompt: str,
    user_content: str | list[dict],
    force_json: bool = False,
    temperature: float = 0.2,
) -> dict:
    endpoint = base_url.rstrip("/") + "/chat/completions"
    payload: dict = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_content},
        ],
    }
    if model != "deepseek-reasoner":
        payload["temperature"] = temperature
        if force_json:
            payload["response_format"] = {"type": "json_object"}

    req = urllib.request.Request(
        endpoint,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=180) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="ignore")
        raise RuntimeError(f"DeepSeek API 调用失败（HTTP {e.code}）：{body[:400]}") from e


def main() -> None:
    parser = argparse.ArgumentParser(
        description="通用 DeepSeek 总指挥派活器（支持文本 / 原图直传 / 视频机械抽帧 / 音频机械转写）"
    )
    parser.add_argument("--mode", choices=["code", "data", "text"], default="code", help="任务类型")
    parser.add_argument("--task", default="", help="任务单内容（直接传文本）")
    parser.add_argument("--task-file", default="", help="任务单文件路径（适合长需求文档）")
    parser.add_argument("--input", default="", help="可选：文本/数据/源文件路径，内容将原样附带")
    parser.add_argument("--image", action="append", default=[], help="可选：原图路径（可重复传入多张），直传 DeepSeek 视觉模型")
    parser.add_argument("--video", action="append", default=[], help="可选：视频路径（可重复），FFmpeg 机械抽帧直传视觉模型")
    parser.add_argument("--audio", action="append", default=[], help="可选：音频路径（可重复），本地 faster-whisper 机械转写后直传")
    parser.add_argument("--fps", type=float, default=0.5, help="视频抽帧频率（默认 0.5 fps，即每 2 秒 1 帧）")
    parser.add_argument("--max-frames", type=int, default=8, help="每个视频最多抽取帧数（默认 8 帧）")
    parser.add_argument("--transcribe-video", action="store_true", help="处理 --video 时同时尝试用 faster-whisper 转写其音轨")
    parser.add_argument("--whisper-model", default="small", help="faster-whisper 模型尺寸（默认 small）")
    parser.add_argument("--out", default="", help="可选：输出文件路径（未指定则打印到 stdout）")
    parser.add_argument("--system", default="", help="可选：覆盖默认 System Prompt")
    parser.add_argument("--model", default="", help="指定模型名；留空时有图/视频自动选 deepseek-flash，否则 deepseek-chat")
    parser.add_argument("--base-url", default="https://api.deepseek.com", help="API Base URL")
    parser.add_argument("--json", action="store_true", help="强制要求返回合法 JSON 对象")
    parser.add_argument("--temperature", type=float, default=0.2, help="采样温度（默认 0.2）")
    parser.add_argument("--dry-run", action="store_true", help="仅预览派发内容与媒体统计，不调用 API")
    args = parser.parse_args()

    task_parts = []
    if args.task_file:
        task_parts.append(Path(args.task_file).read_text(encoding="utf-8"))
    if args.task:
        task_parts.append(args.task)
    task_text = "\n\n".join(p.strip() for p in task_parts if p.strip())
    if not task_text:
        print("错误：请至少提供 --task 或 --task-file", file=sys.stderr)
        sys.exit(2)

    text_blocks = [f"【总指挥任务单】\n{task_text}"]
    if args.input:
        in_path = Path(args.input)
        text_blocks.append(f"【输入文件：{in_path.name}】\n{in_path.read_text(encoding='utf-8')}")

    raw_images: list[tuple[str, Path]] = []
    for img_str in args.image:
        p = Path(img_str)
        if not p.exists():
            raise FileNotFoundError(f"找不到图片文件: {p}")
        raw_images.append((f"原图:{p.name}", p))

    with tempfile.TemporaryDirectory(prefix="ds_media_") as tmp:
        tmp_dir = Path(tmp)

        # Mechanical video extraction (frames -> raw PNGs sent directly to DeepSeek vision)
        for vid_str in args.video:
            vp = Path(vid_str)
            if not vp.exists():
                raise FileNotFoundError(f"找不到视频文件: {vp}")
            frames = extract_video_frames(vp, tmp_dir, fps=args.fps, max_frames=args.max_frames)
            for idx, fp in enumerate(frames, start=1):
                raw_images.append((f"视频帧:{vp.name}#{idx}", fp))
            text_blocks.append(f"【视频输入：{vp.name}】已由 FFmpeg 纯机械抽取 {len(frames)} 帧原图（fps={args.fps}）。")
            if args.transcribe_video:
                wav = extract_audio_from_video(vp, tmp_dir)
                if wav:
                    if args.dry_run:
                        text_blocks.append(f"【视频音轨：{vp.name}】dry-run 模式已提取音轨 ({wav.stat().st_size} bytes)，未执行转写。")
                    else:
                        tr = transcribe_audio_verbatim(wav, whisper_model=args.whisper_model)
                        text_blocks.append(f"【视频音轨原话转写：{vp.name}】\n{tr}")
                else:
                    text_blocks.append(f"【视频音轨：{vp.name}】未检测到音轨。")

        # Mechanical audio transcription (verbatim transcript sent directly to DeepSeek)
        for aud_str in args.audio:
            ap = Path(aud_str)
            if not ap.exists():
                raise FileNotFoundError(f"找不到音频文件: {ap}")
            if args.dry_run:
                text_blocks.append(f"【音频输入：{ap.name}】dry-run 模式已识别文件 ({ap.stat().st_size} bytes)，未执行转写。")
            else:
                tr = transcribe_audio_verbatim(ap, whisper_model=args.whisper_model)
                text_blocks.append(f"【音频原话转写：{ap.name}】\n{tr}")

        # Auto-select vision model when images/video frames are present
        has_images = len(raw_images) > 0
        model = args.model.strip() or (VISION_DEFAULT_MODEL if has_images else "deepseek-chat")
        system_prompt = args.system.strip() or MODE_SYSTEM_PROMPTS[args.mode]
        combined_text = "\n\n".join(text_blocks)

        if args.dry_run:
            print("=== DRY RUN ===")
            print(f"model: {model} | mode: {args.mode} | images/frames: {len(raw_images)}")
            print("--- SYSTEM PROMPT ---")
            print(system_prompt)
            print("--- USER TEXT ---")
            print(combined_text)
            if raw_images:
                print("--- ATTACHED RAW IMAGES (Base64 直传) ---")
                for label, p in raw_images:
                    print(f"  - {label} ({p.stat().st_size} bytes)")
            return

        api_key = get_api_key()
        if not api_key:
            print("未检测到 DEEPSEEK_API_KEY（已检查 Process 与 Windows User 环境变量）。", file=sys.stderr)
            sys.exit(2)

        # Build OpenAI-compatible multimodal content list if images are attached
        if has_images:
            user_content: str | list[dict] = [{"type": "text", "text": combined_text}]
            for _, p in raw_images:
                data_url, _ = encode_image_to_data_url(p)
                user_content.append({"type": "image_url", "image_url": {"url": data_url}})
        else:
            user_content = combined_text

        resp = call_deepseek(
            api_key=api_key,
            base_url=args.base_url,
            model=model,
            system_prompt=system_prompt,
            user_content=user_content,
            force_json=args.json,
            temperature=args.temperature,
        )

    content = resp["choices"][0]["message"]["content"]
    if args.mode == "code" or args.json:
        content = strip_single_code_fence(content)
    if args.json:
        parsed = json.loads(content)
        content = json.dumps(parsed, ensure_ascii=False, indent=2)

    usage = resp.get("usage", {})
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(content, encoding="utf-8")
        print(
            f"✅ 派活完成 | mode={args.mode} | model={model} | images={len(raw_images)} | "
            f"tokens={usage.get('total_tokens', 'n/a')} | 输出={out_path}"
        )
    else:
        print(content)
        print(
            f"\n---\n[回执] mode={args.mode} | model={model} | images={len(raw_images)} | "
            f"tokens={usage.get('total_tokens', 'n/a')}",
            file=sys.stderr,
        )


if __name__ == "__main__":
    main()
