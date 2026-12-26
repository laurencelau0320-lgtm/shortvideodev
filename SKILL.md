---
name: kevin-shortvideopackage-v261225
description: >-
  End-to-end daily AI short-drama production workflow led by Gemini as commander-in-chief
  with DeepSeek API handling script/code/data execution, Dreamina (or open-source fallback)
  for consistent visuals and hero real-video clips, Edge-TTS for free multi-role voiceover,
  and FFmpeg for watermark cropping, Ken Burns/video hybrid assembly, dark suspense BGM/SFX,
  and styled ASS subtitles. Use when the user asks to turn a page of text, topic, or story
  idea into a hooked vertical short-drama episode (9:16), dispatch coding/data tasks to
  DeepSeek under commander review, or run the "kevin-shortvideopackage-v261225" pipeline.
---

# kevin-shortvideopackage-v261225

一套低成本、可日更、每集带强钩子的 **9:16 竖屏 AI 短剧生产流水线**。

## 核心分工铁律（总指挥闭环）

1. **Gemini（总指挥 / 监制 / 验收）**：
   - 拆解需求、制定方案与接口契约、锁画风锚点与角色定妆照；
   - **严守额度闸门**：优先使用即将过期的免费额度；未经用户明确批准，绝不动用保留积分（如 Google Flow）；
   - 把**剧本、代码生成、数据处理、多平台文案**通过脚本派发给 DeepSeek；
   - 对 DeepSeek 返回的所有 JSON、源码和成片执行 **审查、测试、抽帧终审与优化**。
2. **DeepSeek（执行兵，API 调用）**：
   - 通过 [deepseek_worker.py](./scripts/deepseek_worker.py)（通用派活器：`code / data / text`）或 [gen_script.py](./scripts/gen_script.py)（短剧专用）执行任务；
   - 密钥仅从环境变量 `DEEPSEEK_API_KEY`（进程级或 Windows `User` 注册表）读取，绝不硬编码或打印明文。
3. **创作者（人工终审与发布）**：
   - 受平台登录态、风控和合规要求约束，最后一步自媒体上传发布（抖音 / B站 / 小红书）由用户亲自点击确认。

## 标准目录结构

```text
<project_dir>/
├── assets/characters/         # 主角基准定妆照（锁脸、锁服化道）
├── epXX/
│   ├── epXX_script.json       # DeepSeek 生成、经总指挥验收的分镜脚本
│   ├── audio/                 # Edge-TTS 配音 + BGM/SFX 音轨
│   └── output/                # 成片 MP4 + SRT + ASS 字幕
```

> 磁盘注意：本机 `C:` 盘偏紧，所有模型缓存、虚拟环境与项目产物一律放在 `D:` 盘。

## 标准执行步骤

### 1. 需求输入与剧本改编（DeepSeek，题材与画风灵活可配）
将用户的一页文字稿、主题或故事交给 [gen_script.py](./scripts/gen_script.py)，**不写死任何题材或画风**，通过 `--series`、`--genre`、`--style` 自由切换（预设：`cinematic_live` 真人逼真电影风格、`ink_dark` 暗黑水墨厚涂国风、`cg_3d` 精致 3D CG、`anime` 国漫/二次元、`myth_dunhuang` / `神话风`（见 [神话风_拍摄手法与风格规范.md](./references/神话风_拍摄手法与风格规范.md)）、`documentary_arc` / `纪实片`（见 [纪实片_锁弧匹配剪辑规范.md](./references/纪实片_锁弧匹配剪辑规范.md)），或直接传自定义中文画风描述），强制按 **「0-3s 破认知开场 → 中段反转 → 情绪峰值 → 结尾断章钩子」** 输出 `epXX_script.json`：

```powershell
python ./scripts/gen_script.py `
  --series "<剧名>" `
  --genre "<题材类型，如：都市悬疑 / 古装权谋 / 科幻>" `
  --style "cinematic_live" `
  --ep <集数> `
  --title "<标题>" `
  --prev-hook "<上一集结尾钩子>" `
  --event "<本集核心事件与反转>"
```

网页版备用模板见：[每日钩子编剧提示词.md](./templates/每日钩子编剧提示词.md)。

### 2. 剧本与代码验收（总指挥闸门）
在花任何画面额度前，必须逐项检查：
- 跨集道具与时间线是否连贯（如烧毁/留存顺序）；
- 生图提示词是否要求模型直接画可读汉字（有乱码风险，改为模糊墨痕 + 后期 ASS/花字）；
- 若需要让 DeepSeek 直接接收**原始多模态素材**（不经 Gemini 预先解读清洗），统一调用 [deepseek_worker.py](./scripts/deepseek_worker.py)：
  - **原图直传**（默认自动切换视觉模型 `deepseek-flash`）：`--image <图1> --image <图2>`
  - **视频纯机械抽帧直传**（FFmpeg 抽 PNG 原图给 `deepseek-flash`，可加 `--transcribe-video` 附带音轨逐字稿）：`--video <视频>`
  - **音频纯机械转写直传**（需本地 `faster-whisper`，原话逐字稿直传）：`--audio <音频>`
  - （注：当前 DeepSeek 标准 API 原生支持 `text` 与 `image`；待官方上线原生音频/视频流接口后直接替换对应分支即可。）
  ```powershell
  python ./scripts/deepseek_worker.py --mode code --task "<任务单>" --out "<输出路径>"
  python ./scripts/deepseek_worker.py --mode text --image "<原图路径>" --task "<分析/改编任务>"
  python ./scripts/deepseek_worker.py --mode text --video "<视频路径>" --fps 0.5 --max-frames 6 --task "<拆解任务>"
  ```
  收回后必须审查边界 Bug 并实测通过（参考 [srt_to_ass.py](./scripts/srt_to_ass.py) 的双破折号 `——` 修复案例）。

### 3. 画面、真视频与配音准备
- **画面与视频主要生成格式：电影感 7 要素**（默认固化在 [gen_script.py](./scripts/gen_script.py) 的 `cinematic_live` 与 `SYSTEM_PROMPT` 中，同时适用于所有画风预设）：
  1. **明确光影设计**（有向主光/明暗对比，禁平光；手机端注意避免“死黑”）
  2. **颜色统一而非丰富**（统一低饱和主色调 + 克制点缀色）
  3. **空间层次丰富**（前/中/后景纵深区分主次）
  4. **构图稳定克制**（低机位/框构图/三分法/留白服务情绪）
  5. **真实摄影光学特质**（35mm 胶片颗粒、浅景深、椭圆焦外、轻微 bloom 耀斑，去电子锐利/塑料感）
  6. **空气介质**（薄雾、烟尘、体积光、大气透视渐变，注意克制不糊主体）
  7. **画面讲故事**（空间松紧对比与环境信息推进情绪）
- **角色锁脸**：首次先生成主角定妆照存入 `assets/characters/`，后续分镜必须通过参考节点（如即梦 `--ref node:<id>`）或本地 IP-Adapter/PuLID 引用锁脸。
- **高潮控成本**：普通镜头用高清分镜图（后期 Ken Burns 推拉）；每集只选最关键的 `1~2` 个动作镜头生成真视频（如即梦 `Seedance 1.0 Fast` 720p 5s）。
- **衔接防穿帮**：真视频结束后若后续镜头停留在同一画面，提取**真视频尾帧**定格使用，避免道具/动作回弹。
- **配音**：默认使用免费 `Edge-TTS`（旁白 / 荀彧 / 曹操 / 密探等角色音色映射见 `gen_script.py`）。

### 4. 自动混编、字幕与包装
1. **基础混编**（配音 + SRT + 放大 `1.07x` 裁掉右下角平台水印 + 真视频与静态运镜混编）：
   ```powershell
   python ./scripts/build_episode.py <project_dir>/epXX/epXX_script.json
   ```
2. **竖屏高对比度 ASS 字幕**：
   ```powershell
   python ./scripts/srt_to_ass.py `
     --srt <epXX_字幕.srt> --ass <epXX_字幕.ass> `
     --title "<剧名 · 第X集>" --gold "<暖金高亮词>" --red "<朱砂红钩子词>"
   ```
3. **暗黑悬疑 BGM/SFX 合成与烧录**：参考 [polish_ep01.py](./scripts/polish_ep01.py)（纯 `numpy` 合成无版权低频氛围 BGM、心跳鼓点、开场重击与结尾拉升定格音效，并混音烧录 ASS 字幕）。

### 5. 抽帧终审与发布文案包
- 使用 `read_file` 抽帧检查最终 MP4：**无水印、字幕无遮挡/断行正常、真视频与静态图衔接无回弹、结尾钩子醒目**。
- 可调用 `deepseek_worker.py --mode text` 基于过审剧本批量生成抖音 / B站 / 小红书的标题、简介与评论区引导神评，交由用户人工确认上传发布。

## 验证清单
- [ ] `deepseek_worker.py --dry-run` / `gen_script.py --dry-run` 可正常执行
- [ ] `epXX_script.json` 经总指挥验收无穿帮与画字风险
- [ ] 成片 MP4 右下角无平台水印，人声清晰不被 BGM 盖住
- [ ] 未经批准未动用用户保留额度（如 Google Flow）
