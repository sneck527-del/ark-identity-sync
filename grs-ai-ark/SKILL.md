---
name: grs-ai-ark
description: |
  GRS-AI 商业影像身份映射引擎 (ARK Identity-Sync Engine)。当用户涉及 AI 写真生成、GRSai API 调用、身份替换工作流、主题 JSON 配置处理、ai-portrait-studio 项目开发、双人/单人模板换脸、或任何与"图1男模+图2女模+图3模板"相关的生图任务时，必须使用此技能。
  特别地：当用户提到"生图"、"换脸"、"身份映射"、"模板合成"、"写真生成"、"ARK"、"GRS"、"工作流"时立即触发。
---

# GRS-AI ARK Identity-Sync Engine

## 定位

本 Skill 是 `ai-portrait-studio` 项目的 Agent 层大脑。现有的 `services/ai_generator.py` 提供了底层 API 封装（GRSai SSE 流式调用、ShortPromptBuilder、ShotSelector），而本 Skill 负责**更高层的身份映射编排**：理解用户上传的三张图（男模 DNA / 女模 DNA / 模板图），根据 JSON 主题配置自动构建正确的 API 调用。

## 核心概念

### 身份变量

| 变量 | 来源 | 用途 |
|------|------|------|
| `Subject_Alpha` | 图1（男模 DNA） | 填入 JSON 中 `gender: male` 的 slot |
| `Subject_Beta` | 图2（女模 DNA） | 填入 JSON 中 `gender: female` 的 slot |
| `Template` | 图3（模板原图） | 提供构图/服装/光影的 init_image 参考 |

### JSON 驱动

所有主题配置存储在 `configs/themes/*.json`。每个 JSON 包含：
- `global_style` — 全局氛围描述（作为 prompt 的底层约束）
- `shots[]` — 分镜数组，每个分镜含 `shot_type`, `clothing_male`, `clothing_female`, `composition`, `expression_hint`
- `sample_images[]` — 模板图片路径（作为 init_image 锁定构图）

## 工作流

### 第一步：模板解析

当收到三张图片时：
1. 检查主题 JSON 中 `shots[]` 的衣物描述字段
2. 如果 `clothing_male` 和 `clothing_female` 都存在 → **双人模板**（场景 A）
3. 如果只有 `clothing_female` → **单人女模板**（场景 B）
4. 如果只有 `clothing_male` → **单人男模板**（场景 C）
5. 如果是双人模板但用户只上传了一张图 → **降级为单人模式**并提示用户

### 第二步：身份锚定

```
双人模板:
  Subject_Alpha → gender:male → 替换 JSON 中所有 male 描述对应的人物
  Subject_Beta  → gender:female → 替换 JSON 中所有 female 描述对应的人物
  Template      → init_image → 锁构图/服装/光影

单人女模板:
  Subject_Beta  → 替换模板中的人物（忽略 Subject_Alpha）
  Template      → init_image

单人男模板:
  Subject_Alpha → 替换模板中的人物（忽略 Subject_Beta）
  Template      → init_image
```

### 第三步：Prompt 合成

使用 `ShortPromptBuilder`（位于 `services/ai_generator.py`）从 JSON 配置生成 ≤150 字的简短 prompt：

```
[氛围前缀]景别·核心动作，表情神态
```

三层一致性保障：
1. **身份层** — `urls` 参数传入面部 data URI（Identity Latent 机制）
2. **神韵层** — `prompt` 精确控制动作与情绪（≤150 字）
3. **构图层** — `init_image` 模板图锁定色调/构图/服装

### 第四步：API 调用

调用 `GRSaiImageGenerationService.generate()` 执行 SSE 流式生图。

## 边界处理

| 场景 | 行为 |
|------|------|
| 用户只传了男模图但选了双人模板 | 报错提示 + 建议降级为单人男模板 |
| 用户只传了女模图但选了双人模板 | 报错提示 + 建议降级为单人女模板 |
| 用户没上传模板图 | 仍可生成，但构图/服装完全由 prompt 控制 |
| 某个 shot 没有 sample_image | 跳过 init_image，仅用 prompt + urls 生成 |
| 生成失败 | GRSaiImageGenerationService 内置 3 次指数退避重试 |

## 禁止事项

- 禁止使用负向词汇（"不要、禁止、避免"），统一使用 "Inherit"、"Maintain"、"Lock" 等正向指令
- 禁止在 prompt 中出现服装细节——服装由 init_image 继承，prompt 只写景别、动作、情绪
- 禁止跨身份混淆：双人模板中男/女 DNA 必须严格锁定对应的 gender slot

## 项目文件引用

- `services/ai_generator.py` — GRSaiImageGenerationService（SSE 流式）、ShortPromptBuilder、ShotSelector、dynamic_generate_async 入口函数
- `services/tasks.py` — Celery 任务定义（generate_task）
- `configs/themes/*.json` — 主题 JSON 题库
- `scripts/ark_workflow.py` — ArkWorkflowManager 类参考实现
