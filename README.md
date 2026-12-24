# kevin-shortvideopackage v261225

低成本、可日更、每集带强钩子的 **9:16 竖屏 AI 短剧生产流水线**（Antigravity Skill）。

## 核心分工
- **Gemini（总指挥 / 监制 / 验收）**：拆解需求、制定方案、锁画风与角色、审查优化、抽帧终审。
- **DeepSeek API（执行兵）**：通过 `scripts/deepseek_worker.py` 与 `scripts/gen_script.py` 执行剧本、代码与数据处理。
- **即梦 / Edge-TTS / FFmpeg**：出图与高潮真视频、免费分角色配音、去角标混编、BGM/SFX 合成与 ASS 字幕烧录。

## 目录说明
- `SKILL.md`：Antigravity Skill 主运行手册
- `scripts/`：
  - `deepseek_worker.py`：通用 DeepSeek 总指挥派活器（`code / data / text`，支持 `--image` 原图直传 `deepseek-flash`、`--video` 机械抽帧、`--audio` 机械转写）
  - `gen_script.py`：短剧钩子剧本生成器
  - `build_episode.py`：配音 + SRT + 去角标 + 真视频/静态图混编
  - `srt_to_ass.py`：纯标准库 SRT → 竖屏高对比度 ASS 字幕转换器
  - `polish_ep01.py`：暗黑悬疑 BGM/卡点音效合成与 ASS 烧录参考脚本
- `templates/`：网页版备用钩子编剧提示词

## 安全说明
API 密钥仅从环境变量 `DEEPSEEK_API_KEY`（进程级或 Windows 用户级）读取，本仓库不包含任何密钥或个人媒体文件。
