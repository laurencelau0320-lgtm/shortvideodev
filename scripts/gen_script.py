#!/usr/bin/env python3
"""
《许都暗局》DeepSeek API 自动编剧脚本
功能：
1. 从环境变量 DEEPSEEK_API_KEY 读取密钥（安全，不硬编码）
2. 调用 DeepSeek Chat / Reasoner API，按“破认知开场 → 局中局反转 → 断章钩子”生成剧本
3. 自动校验并输出标准 epXX/epXX_script.json，可直接衔接 build_episode.py
4. 支持 --dry-run 预览提示词（不花 token）、--build 一键配音合成
"""

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent

DEFAULT_VOICES = {
    "narrator": {
        "voice": "zh-CN-YunyangNeural",
        "rate": "-4%",
        "pitch": "-4Hz",
    },
    "xunyu": {
        "voice": "zh-CN-YunxiNeural",
        "rate": "-10%",
        "pitch": "-8Hz",
    },
    "caocao": {
        "voice": "zh-CN-YunjianNeural",
        "rate": "-12%",
        "pitch": "-10Hz",
    },
    "spy": {
        "voice": "zh-CN-YunjianNeural",
        "rate": "-6%",
        "pitch": "-14Hz",
    },
}

STYLE_PRESETS = {
    "cinematic_live": (
        "电影感真人写实摄影，明确有向光影与强明暗对比（禁平光），统一低饱和主色调+克制点缀色，"
        "前中后景丰富空间纵深，稳定克制的电影构图，真实35mm光学摄影特质（浅景深、椭圆焦外、轻微bloom耀斑与细腻胶片颗粒），"
        "自然空气介质（微尘/薄雾/体积光或水汽大气透视），画面本身传达情绪与叙事，无文字，无水印"
    ),
    "ink_dark": (
        "暗黑水墨厚涂国风，中国古典水墨笔触结合油画厚涂质感，宣纸肌理与飞白泼墨边缘，"
        "明确有向光影与强明暗对比，统一低饱和玄黑焦茶冷灰色板+局部暖黄烛光与朱砂红点缀，"
        "前中后景空间纵深与稳定构图，烟雾微尘空气介质与体积光，强叙事氛围，无文字，无水印"
    ),
    "cg_3d": (
        "精致电影级 3D CG 动画风格，次世代 PBR 材质，明确有向布光与强明暗对比，"
        "统一克制色板，前中后景层次分明，稳定电影构图，真实镜头景深/轻微bloom与体积光空气介质，强叙事感，无文字，无水印"
    ),
    "anime": (
        "高质感电影感国漫/二次元动画风格，利落线稿与厚涂赛璐璐光影，明确主光源与阴影对比，"
        "统一氛围色板，清晰空间纵深与稳定构图，轻微辉光/空气感微尘颗粒与强叙事氛围，无文字，无水印"
    ),
    "myth_dunhuang": (
        "东方神话史诗电影感风格（神话风），敦煌传统矿彩美学（朱砂赤红、孔雀石青、做旧砂岩赭石、鎏金微光），"
        "明确有向戏剧光影（洞窟暖金侧聚光/逆光轮廓剪影/壁画巨型投影，禁平光），"
        "宏大尺度与微观材质强烈对比（细腻人物半透明丝绸飘带 vs 龟裂壁画泥皮与矿彩颗粒），"
        "克制的金色光束与bloom柔光，丰富空气介质（飘散金尘、薄雾、颜料粉雾），"
        "稳定克制的低机位或对角线动态构图，35mm浅景深与细腻胶片颗粒，硬切节奏，无文字，无水印"
    ),
    "神话风": (
        "东方神话史诗电影感风格（神话风），敦煌传统矿彩美学（朱砂赤红、孔雀石青、做旧砂岩赭石、鎏金微光），"
        "明确有向戏剧光影（洞窟暖金侧聚光/逆光轮廓剪影/壁画巨型投影，禁平光），"
        "宏大尺度与微观材质强烈对比（细腻人物半透明丝绸飘带 vs 龟裂壁画泥皮与矿彩颗粒），"
        "克制的金色光束与bloom柔光，丰富空气介质（飘散金尘、薄雾、颜料粉雾），"
        "稳定克制的低机位或对角线动态构图，35mm浅景深与细腻胶片颗粒，硬切节奏，无文字，无水印"
    ),
    "documentary_arc": (
        "人文纪实概念电影风格（纪实片），写实摄影质感，核心视觉主体与自然弧线轨迹精准居中锁定（画高约50%黄金水平线）以便跨场景丝滑匹配硬切，"
        "硬核工业/历史肌理与柔和自然光影交替对撞，明确有向自然光与真实胶片影调，统一低饱和纪实色板，"
        "前中后景丰富纵深与空气介质（晨雾/水汽/炉烟/微尘），35mm自然景深与轻微胶片颗粒，无文字，无水印"
    ),
    "纪实片": (
        "人文纪实概念电影风格（纪实片），写实摄影质感，核心视觉主体与自然弧线轨迹精准居中锁定（画高约50%黄金水平线）以便跨场景丝滑匹配硬切，"
        "硬核工业/历史肌理与柔和自然光影交替对撞，明确有向自然光与真实胶片影调，统一低饱和纪实色板，"
        "前中后景丰富纵深与空气介质（晨雾/水汽/炉烟/微尘），35mm自然景深与轻微胶片颗粒，无文字，无水印"
    ),
}


def resolve_style(style_arg: str) -> str:
    s = style_arg.strip()
    if not s:
        return STYLE_PRESETS["cinematic_live"]
    return STYLE_PRESETS.get(s, s)


def build_system_prompt(series: str, genre: str, style_prompt: str, roles: list[str]) -> str:
    role_list = " / ".join(roles)
    return f"""你是顶级短剧编剧，擅长「{genre}」题材，能用反常识切口、信息差与情绪反转抓牢观众完播率。
请严格按以下硬性要求编写《{series}》单集短剧分镜脚本（时长50~75秒，台词总字数200~280字，短句、带潜台词、禁止长篇大论）：

1. 0-3秒【破认知开场】：用一句打破常识或强冲突的旁白/画面直接开局，制造瞬间冲击。
2. 中段【局中局推进】：人物对话简短有力、暗藏信息差，至少出现1次“你以为是A，其实是B”的认知反转。
3. 情绪峰值：给一个决定性动作或特写表情，把观众情绪拉到最高。
4. 最后5-10秒【断章钩子】：绝不收尾！必须卡在一个“致命证据出现 / 意想不到的人推门 / 一句没说完的狠话”瞬间黑屏。

每镜 `image_prompt` 必须默认体现【电影感 7 要素】（主要生成格式，不限题材与画风）：
- ①明确光影设计（有向主光/明暗对比，禁止平光）
- ②颜色统一而非杂乱（低饱和统一色板 + 1 个克制点缀色）
- ③空间层次（前景/中景/背景纵深区隔主次）
- ④稳定构图（服务情绪的低机位/框构图/三分法/留白）
- ⑤真实摄影光学特质（浅景深、椭圆焦外、轻微 bloom 耀斑、细腻胶片颗粒，去电子塑料感）
- ⑥克制的空气介质（薄雾/烛烟/微尘散射/体积光/大气透视渐变）
- ⑦画面讲故事（环境信息与空间松紧对比推动情绪，如压抑室内→开阔室外）

只允许返回合法 JSON 对象，不要输出任何额外说明或 Markdown 代码块。JSON 结构必须为：
{{
  "series": "{series}",
  "genre": "{genre}",
  "style": "{style_prompt}",
  "episode": 1,
  "title": "本集标题",
  "hook_summary": "本集结尾留下的钩子一句话总结（供下一集衔接）",
  "shots": [
    {{
      "id": "01",
      "image": "镜1_描述.png",
      "image_prompt": "{style_prompt}。具体画面描述（避免要求模型直接绘制可读汉字）...",
      "role": "{roles[0]}",
      "subtitle": "台词或旁白文本",
      "motion": "zoom_in",
      "pause_after": 0.4
    }}
  ]
}}

约束：
- role 只能是：{role_list}
- motion 只能是：zoom_in / zoom_in_slow / zoom_in_fast / zoom_out / pan_down
- shots 建议 7~10 个镜头，最后一个镜头 pause_after 设为 1.0。
"""


def build_user_prompt(
    series: str,
    genre: str,
    style_prompt: str,
    ep: int,
    title: str,
    event: str,
    prev_hook: str,
    images: list[str],
) -> str:
    img_hint = (
        f"请优先复用以下本地已有分镜文件名作为 image 字段：{', '.join(images)}。"
        if images
        else f"请为每个镜头起简洁的中文 PNG 文件名（如 镜1_开场冲突.png），并在 image_prompt 中严格遵循画风「{style_prompt}」。"
    )
    return (
        f"请创作《{series}》（题材：{genre}）第 {ep} 集《{title}》的分镜 JSON。\n"
        f"本集核心事件：{event}\n"
        f"上一集留下的钩子：{prev_hook or '无（本集为独立开篇）'}\n"
        f"{img_hint}\n"
        "请直接返回纯 JSON 对象。"
    )


def call_deepseek(
    api_key: str,
    base_url: str,
    model: str,
    system_prompt: str,
    user_prompt: str,
) -> str:
    endpoint = base_url.rstrip("/") + "/chat/completions"
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": 0.8,
    }
    if model != "deepseek-reasoner":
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
        with urllib.request.urlopen(req, timeout=120) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="ignore")
        raise RuntimeError(f"DeepSeek API 调用失败（HTTP {e.code}）：{body[:400]}") from e

    content = data["choices"][0]["message"]["content"]
    return content


def extract_json_object(text: str) -> dict:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ValueError(f"返回内容不包含有效 JSON 对象：\n{text[:500]}")
    return json.loads(cleaned[start : end + 1])


def normalize_script(raw: dict, series: str, genre: str, style_prompt: str, ep: int, title: str, roles: list[str]) -> dict:
    shots = raw.get("shots")
    if not isinstance(shots, list) or not shots:
        raise ValueError("JSON 缺少非空 shots 数组。")

    valid_roles = set(roles)
    valid_motions = {"zoom_in", "zoom_in_slow", "zoom_in_fast", "zoom_out", "pan_down"}

    norm_shots = []
    for idx, s in enumerate(shots, start=1):
        role = s.get("role", roles[0])
        if role not in valid_roles:
            role = roles[0]
        motion = s.get("motion", "zoom_in")
        if motion not in valid_motions:
            motion = "zoom_in"
        subtitle = str(s.get("subtitle", "")).strip()
        if not subtitle:
            continue
        norm_shots.append(
            {
                "id": f"{idx:02d}",
                "image": str(s.get("image", f"镜{idx}.png")).strip(),
                "image_prompt": str(s.get("image_prompt", "")).strip(),
                "role": role,
                "subtitle": subtitle,
                "motion": motion,
                "pause_after": float(s.get("pause_after", 0.45 if idx < len(shots) else 1.0)),
            }
        )

    return {
        "series": raw.get("series", series),
        "genre": raw.get("genre", genre),
        "style": raw.get("style", style_prompt),
        "episode": ep,
        "title": raw.get("title", title),
        "hook_summary": str(raw.get("hook_summary", "")).strip(),
        "output_name": f"ep{ep:02d}_{raw.get('title', title)}_样片.mp4",
        "width": 1080,
        "height": 1920,
        "fps": 30,
        "crop_watermark_scale": 1.07,
        "voices": DEFAULT_VOICES,
        "shots": norm_shots,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="调用 DeepSeek API 自动生成通用短剧分镜 JSON（不固定题材与画风）")
    parser.add_argument("--series", default="短剧项目", help="剧名，例如 许都暗局 / 都市暗影")
    parser.add_argument("--genre", default="强反转钩子短剧", help="题材类型，例如 古装权谋 / 都市逆袭 / 悬疑科幻")
    parser.add_argument(
        "--style",
        default="cinematic_live",
        help="画面风格预设(cinematic_live/ink_dark/cg_3d/anime/myth_dunhuang/神话风/documentary_arc/纪实片)或任意自定义中文画风描述",
    )
    parser.add_argument(
        "--roles",
        default="narrator,xunyu,caocao,spy",
        help="逗号分隔的角色 key 列表（需与 voices 配置对应）",
    )
    parser.add_argument("--ep", type=int, required=True, help="集数编号，例如 2")
    parser.add_argument("--title", required=True, help="本集标题")
    parser.add_argument("--event", required=True, help="本集核心事件与反转梗概")
    parser.add_argument("--prev-hook", default="", help="上一集结尾留下的钩子")
    parser.add_argument("--images", default="", help="可选：逗号分隔的已有本地分镜图文件名")
    parser.add_argument("--model", default="deepseek-chat", help="模型名：deepseek-chat 或 deepseek-reasoner")
    parser.add_argument("--base-url", default="https://api.deepseek.com", help="API Base URL（兼容其他 OpenAI 格式服务）")
    parser.add_argument("--dry-run", action="store_true", help="仅打印将要发送的提示词，不调用 API")
    parser.add_argument("--build", action="store_true", help="生成 JSON 后立即调用 build_episode.py 合成（需图片就绪）")
    args = parser.parse_args()

    style_prompt = resolve_style(args.style)
    roles = [r.strip() for r in args.roles.split(",") if r.strip()] or list(DEFAULT_VOICES.keys())
    images = [x.strip() for x in args.images.split(",") if x.strip()]
    system_prompt = build_system_prompt(args.series, args.genre, style_prompt, roles)
    user_prompt = build_user_prompt(args.series, args.genre, style_prompt, args.ep, args.title, args.event, args.prev_hook, images)

    if args.dry_run:
        print("=== DRY RUN：SYSTEM PROMPT ===")
        print(system_prompt)
        print("=== DRY RUN：USER PROMPT ===")
        print(user_prompt)
        return

    api_key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if not api_key:
        print(
            "未检测到环境变量 DEEPSEEK_API_KEY。\n"
            "请先在 PowerShell 中设置：\n"
            "  $env:DEEPSEEK_API_KEY = \"你的DeepSeek_API_Key\"\n"
            "（或写入用户环境变量以永久生效：setx DEEPSEEK_API_KEY \"你的Key\"）",
            file=sys.stderr,
        )
        sys.exit(2)

    print(f"正在调用 DeepSeek（{args.model}）创作《{args.series}》第 {args.ep} 集《{args.title}》...")
    raw_text = call_deepseek(api_key, args.base_url, args.model, system_prompt, user_prompt)
    raw_obj = extract_json_object(raw_text)
    script_obj = normalize_script(raw_obj, args.series, args.genre, style_prompt, args.ep, args.title, roles)

    ep_dir = ROOT_DIR / f"ep{args.ep:02d}"
    (ep_dir / "audio").mkdir(parents=True, exist_ok=True)
    (ep_dir / "output").mkdir(parents=True, exist_ok=True)
    out_json = ep_dir / f"ep{args.ep:02d}_script.json"
    out_json.write_text(json.dumps(script_obj, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"✅ 剧本 JSON 已生成：{out_json}")
    print(f"   共 {len(script_obj['shots'])} 个镜头 | 结尾钩子：{script_obj['hook_summary'] or '（见最后一个镜头）'}")

    if args.build:
        build_py = ROOT_DIR / "scripts" / "build_episode.py"
        subprocess.run([sys.executable, str(build_py), str(out_json)], check=True)


if __name__ == "__main__":
    main()
