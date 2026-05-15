"""
模板图片视觉分析 → JSON 主题配置生成器

调用 GRSai Chat Completions API (gemini-2.5-pro) 分析模板图片，
输出完整的 JSON 主题配置，可直接存入 configs/themes/。

用法:
    python analyze_template.py <模板图片目录> [--theme-id <id>]

示例:
    python analyze_template.py "E:/code/.../图文作品/68c30131..." --theme-id bay_wedding
"""
import argparse
import base64
import json
import os
import sys
import time
from io import BytesIO
from pathlib import Path
from typing import Optional

import httpx
from PIL import Image

# ── API 配置 ─────────────────────────────────────────────────────────────────
API_KEY = os.getenv("GRSAI_API_KEY", "sk-4d88ccc19cab4a9085368c303d04d4b5")
API_BASE = os.getenv("GRSAI_API_BASE", "https://grsai.dakka.com.cn")
API_URL = f"{API_BASE}/v1/chat/completions"
MODEL = "gemini-2.5-pro"
HEADERS = {
    "Content-Type": "application/json",
    "Authorization": f"Bearer {API_KEY}",
}


# ── 图片工具 ─────────────────────────────────────────────────────────────────

def image_to_b64(path: Path, max_size: int = 2048) -> str:
    """读取图片 → 缩放（保持比例）→ JPEG base64 data URI。"""
    img = Image.open(path).convert("RGB")
    # 如果尺寸超过 max_size，等比例缩小
    w, h = img.size
    if max(w, h) > max_size:
        ratio = max_size / max(w, h)
        img = img.resize((int(w * ratio), int(h * ratio)), Image.LANCZOS)
    buf = BytesIO()
    img.save(buf, format="JPEG", quality=92)
    b64 = base64.b64encode(buf.getvalue()).decode()
    return f"data:image/jpeg;base64,{b64}"


# ── API 调用 ─────────────────────────────────────────────────────────────────

def call_vision(prompt_text: str, image_b64: str, max_tokens: int = 4096) -> str:
    """调用 gemini-2.5-pro 视觉分析，返回文本。"""
    payload = {
        "model": MODEL,
        "stream": False,
        "max_tokens": max_tokens,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt_text},
                    {"type": "image_url", "image_url": {"url": image_b64}},
                ],
            }
        ],
    }

    for attempt in range(3):
        try:
            resp = httpx.post(API_URL, headers=HEADERS, json=payload, timeout=120)
            resp.raise_for_status()
            data = resp.json()
            content = data["choices"][0]["message"]["content"]
            return content.strip()
        except Exception as e:
            print(f"  [API Error] attempt {attempt + 1}: {e}")
            if attempt < 2:
                time.sleep(3)
    raise RuntimeError(f"API 调用失败: {payload}")


def extract_json(text: str) -> dict:
    """从 API 返回文本中提取 JSON 对象。"""
    # 尝试直接解析
    text = text.strip()
    if text.startswith("{"):
        return json.loads(text)

    # 尝试提取 ```json ... ``` 代码块
    import re
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if m:
        return json.loads(m.group(1))

    # 尝试提取第一个 { 到最后一个 }
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        return json.loads(text[start:end + 1])

    raise ValueError(f"无法从响应中提取 JSON:\n{text[:500]}")


# ── Prompt 模板 ──────────────────────────────────────────────────────────────

PROMPT_THEME = """你是一位资深的婚纱摄影总监。下面这张照片是一套婚纱摄影主题的样片/代表图。

请分析这张照片以及整套主题的风格，输出 STRICT JSON（只输出 JSON，不要任何其他文字）：

{
  "theme_name": "根据视觉风格生成2-4字中文主题名，高端优雅（如：鎏金晚宴、爱意蔓延、海湾誓言）",
  "global_style": "中文，200字以上连贯段落。描述整套图的：整体色调、光影氛围（硬光/柔光/自然光）、质感风格（电影感/杂志风/清新/复古/极简）、场景环境、情绪基调。包含具体的视觉细节（颜色名称、光线方向、材质感等）。",
  "template_type": "double（有男有女）或 single_female（只有女性）或 single_male（只有男性）"
}"""

PROMPT_SHOT = """你是一位专业婚纱摄影师。这是婚纱照主题「{theme_name}」的一张分镜照片。
整体风格参考：{global_style}

分析这张照片，输出 STRICT JSON（只输出 JSON，不要任何其他文字）：

{{
  "shot_type": "特写 | 半身 | 中景 | 七分身 | 全身 | 远景",
  "clothing_male": "男士服装的详细描述：面料、颜色、纹理、款式、配饰。如果没有男性人物则填空字符串",
  "clothing_female": "女士服装的详细描述：面料、颜色、纹理、款式、配饰。如果没有女性人物则填空字符串",
  "composition": "中文，250-400字连贯段落。详细描述：机位高度/角度、景别景深、人物姿势动作（谁站着/坐着、手放哪里、身体朝向、两人位置关系）、背景环境（具体场景元素）、光线条件（主光方向、光质硬软、辅助光/反光板位置）、构图方式（对称/三分/引导线/框架构图等）。必须是连贯的叙述段落，包含具体可执行的摄影指导信息。",
  "expression_hint": "中文，60-100字连贯叙述。分别描述画面中人物的表情、眼神方向、情感状态。区分不同人物的不同情绪。"
}}"""


# ── 主逻辑 ──────────────────────────────────────────────────────────────────

def analyze_template_dir(
    image_dir: Path,
    theme_id: str = "",
    shot_limit: int = 10,
) -> dict:
    """分析一个模板图片目录，生成 JSON 主题配置。"""
    # 收集图片
    images = sorted(image_dir.glob("*.jpg")) + sorted(image_dir.glob("*.png"))
    images = [f for f in images if f.name != "cover.jpg"]
    if not images:
        raise FileNotFoundError(f"目录中没有图片: {image_dir}")

    # 阅读文案（如果有）
    copywriting = ""
    txt_files = list(image_dir.glob("*.txt"))
    if txt_files:
        copywriting = txt_files[0].read_text(encoding="utf-8").strip()
        print(f"  文案: {copywriting[:60]}...")

    print(f"  共 {len(images)} 张图片")
    print()

    # ── 阶段一：主题级分析（用第一张图） ──
    print("▸ 阶段一：主题级视觉分析 (gemini-2.5-pro)...")
    cover_b64 = image_to_b64(images[0])
    theme_raw = call_vision(PROMPT_THEME, cover_b64)
    theme_data = extract_json(theme_raw)
    print(f"  主题名: {theme_data.get('theme_name', '?')}")
    print(f"  模板类型: {theme_data.get('template_type', '?')}")
    print(f"  global_style: {theme_data.get('global_style', '')[:80]}...")
    print()

    theme_name = theme_data.get("theme_name", "未命名")
    global_style = theme_data.get("global_style", "")
    template_type = theme_data.get("template_type", "double")

    # ── 阶段二：分镜级分析（并行调用） ──
    print(f"▸ 阶段二：分镜级视觉分析 ({len(images)} 张)...")

    import concurrent.futures

    def analyze_single_shot(idx: int) -> Optional[dict]:
        img_path = images[idx]
        shot_id = f"shot_{idx + 1:02d}"
        print(f"  [{idx + 1}/{len(images)}] {img_path.name}...", end=" ", flush=True)
        try:
            b64 = image_to_b64(img_path)
            prompt = PROMPT_SHOT.format(theme_name=theme_name, global_style=global_style)
            raw = call_vision(prompt, b64)
            shot_data = extract_json(raw)
            shot_data["shot_id"] = shot_id
            # 自动补上模板图片路径
            shot_data["_image_path"] = str(img_path.name)
            print(f"✓ {shot_data.get('shot_type', '?')}")
            return shot_data
        except Exception as e:
            print(f"✗ {e}")
            return None

    shots = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        futures = {pool.submit(analyze_single_shot, i): i for i in range(len(images))}
        for future in concurrent.futures.as_completed(futures):
            result = future.result()
            if result:
                shots.append(result)

    # 按 shot_id 排序
    shots.sort(key=lambda s: s.get("shot_id", ""))

    print(f"  成功分析: {len(shots)}/{len(images)} 个分镜")
    print()

    # ── 阶段三：组装 JSON ──
    if not theme_id:
        theme_id = f"template_{image_dir.name[:8]}"

    # sample_images — 使用相对路径
    sample_images = []
    for s in shots:
        img_name = s.pop("_image_path", s.get("shot_id", "unknown") + ".jpg")
        sample_images.append(f"/images/samples/{theme_id}/{img_name}")

    output = {
        "theme_id": theme_id,
        "theme_name": theme_name,
        "price": 15,
        "coverUrl": f"/images/samples/{theme_id}/{Path(images[0]).name}",
        "sample_images": sample_images,
        "global_style": global_style,
        "_vision_template_type": template_type,
        "_copywriting": copywriting,
        "shots": shots,
    }

    # 校验 IdentityMapper 兼容性
    has_male = any(bool(s.get("clothing_male")) for s in shots)
    has_female = any(bool(s.get("clothing_female")) for s in shots)
    output["_identity_check"] = {
        "detected_type": template_type,
        "has_male_clothing": has_male,
        "has_female_clothing": has_female,
        "identity_mapper_will_detect": (
            "double" if has_male and has_female
            else "single_female" if has_female and not has_male
            else "single_male"
        ),
    }

    return output


# ── 入口 ─────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="模板图片视觉分析 → JSON 主题配置")
    parser.add_argument("image_dir", type=str, help="模板图片目录路径")
    parser.add_argument("--theme-id", type=str, default="", help="主题 ID（可选）")
    parser.add_argument("--output", type=str, default="", help="输出 JSON 路径（可选）")
    args = parser.parse_args()

    image_dir = Path(args.image_dir)
    if not image_dir.exists():
        print(f"错误: 目录不存在: {image_dir}")
        sys.exit(1)

    print("=" * 60)
    print("  GRS-AI 模板视觉分析 (gemini-2.5-pro)")
    print("=" * 60)
    print()
    print(f"  目录: {image_dir}")
    print()

    result = analyze_template_dir(image_dir, theme_id=args.theme_id)

    # 输出
    output_path = args.output or (image_dir / "_theme_config.json")
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)

    print("=" * 60)
    print(f"  生成完成!")
    print(f"  输出: {output_path}")
    print(f"  主题: {result['theme_name']} ({result['theme_id']})")
    print(f"  分镜: {len(result['shots'])}")
    print(f"  Identity 检测: {result['_identity_check']}")
    print("=" * 60)

    # 同时打印 JSON 预览
    print()
    print("--- JSON 预览 ---")
    preview = {k: v for k, v in result.items() if not k.startswith("_")}
    print(json.dumps(preview, ensure_ascii=False, indent=2)[:3000])


if __name__ == "__main__":
    main()
