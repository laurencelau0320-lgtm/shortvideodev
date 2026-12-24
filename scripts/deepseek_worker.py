#!/usr/bin/env python3
"""
《总指挥派活器》—— 通用 DeepSeek API 任务调度器
定位：
  - 总指挥（Gemini）：拆解需求、定义接口与验收标准、调用本脚本派活、审查/测试/优化结果
  - 执行兵（DeepSeek）：负责代码生成、脚本改造、JSON/SRT/CSV/文案等数据处理

安全原则：
  - 仅从环境变量 DEEPSEEK_API_KEY（进程级或 Windows 用户级）读取密钥，绝不硬编码、绝不打印明文。
"""

import argparse
import json
import os
import re
import sys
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


def get_api_key() -> str:
    key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if key:
        return key
    # Fallback: read Windows User env var directly (useful before terminal restart)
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


def strip_single_code_fence(text: str) -> str:
    s = text.strip()
    m = re.match(r"^```[a-zA-Z0-9_+-]*\r?\n(.*?)\r?\n```$", s, flags=re.DOTALL)
    return m.group(1) if m else text


def call_deepseek(
    api_key: str,
    base_url: str,
    model: str,
    system_prompt: str,
    user_prompt: str,
    force_json: bool = False,
    temperature: float = 0.2,
) -> dict:
    endpoint = base_url.rstrip("/") + "/chat/completions"
    payload: dict = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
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
    parser = argparse.ArgumentParser(description="通用 DeepSeek 总指挥派活器（代码生成 / 数据处理 / 文本任务）")
    parser.add_argument("--mode", choices=["code", "data", "text"], default="code", help="任务类型")
    parser.add_argument("--task", default="", help="任务单内容（直接传文本）")
    parser.add_argument("--task-file", default="", help="任务单文件路径（适合长需求文档）")
    parser.add_argument("--input", default="", help="可选：输入数据/源文件路径，内容将附带给 DeepSeek 处理")
    parser.add_argument("--out", default="", help="可选：输出文件路径（未指定则打印到 stdout）")
    parser.add_argument("--system", default="", help="可选：覆盖默认 System Prompt")
    parser.add_argument("--model", default="deepseek-chat", help="deepseek-chat 或 deepseek-reasoner")
    parser.add_argument("--base-url", default="https://api.deepseek.com", help="API Base URL")
    parser.add_argument("--json", action="store_true", help="强制要求返回合法 JSON 对象")
    parser.add_argument("--temperature", type=float, default=0.2, help="采样温度（默认 0.2，更适合代码和数据）")
    parser.add_argument("--dry-run", action="store_true", help="仅预览派发给 DeepSeek 的提示词，不调用 API")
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

    user_prompt = f"【总指挥任务单】\n{task_text}"
    if args.input:
        in_path = Path(args.input)
        in_content = in_path.read_text(encoding="utf-8")
        user_prompt += f"\n\n【输入文件：{in_path.name}】\n{in_content}"

    system_prompt = args.system.strip() or MODE_SYSTEM_PROMPTS[args.mode]

    if args.dry_run:
        print("=== DRY RUN：SYSTEM PROMPT ===")
        print(system_prompt)
        print("=== DRY RUN：USER PROMPT ===")
        print(user_prompt)
        return

    api_key = get_api_key()
    if not api_key:
        print("未检测到 DEEPSEEK_API_KEY（已检查 Process 与 Windows User 环境变量）。", file=sys.stderr)
        sys.exit(2)

    resp = call_deepseek(
        api_key=api_key,
        base_url=args.base_url,
        model=args.model,
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        force_json=args.json,
        temperature=args.temperature,
    )
    content = resp["choices"][0]["message"]["content"]
    if args.mode == "code" or args.json:
        content = strip_single_code_fence(content)
    if args.json:
        # Validate JSON before writing so commander receives guaranteed valid data
        parsed = json.loads(content)
        content = json.dumps(parsed, ensure_ascii=False, indent=2)

    usage = resp.get("usage", {})
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(content, encoding="utf-8")
        print(
            f"✅ 派活完成 | mode={args.mode} | model={args.model} | "
            f"tokens={usage.get('total_tokens', 'n/a')} | 输出={out_path}"
        )
    else:
        print(content)
        print(
            f"\n---\n[回执] mode={args.mode} | model={args.model} | tokens={usage.get('total_tokens', 'n/a')}",
            file=sys.stderr,
        )


if __name__ == "__main__":
    main()
