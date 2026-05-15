"""
ARK 身份映射端到端测试

用男模/女模 DNA + 模板图 → 调用 GRSai Nano Banana Pro 生成换脸写真。
"""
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
GEN_API_URL = f"{API_BASE}/v1/draw/nano-banana"
HEADERS = {
    "Content-Type": "application/json",
    "Authorization": f"Bearer {API_KEY}",
}

# ── 路径 ─────────────────────────────────────────────────────────────────────
MALE_PHOTO = Path(r"D:\桌面\1\男模特.png")
FEMALE_PHOTO = Path(r"D:\桌面\1\女模特.png")
JSON_CONFIG = Path(r"E:\code\小红书主页连接高清图片提取\新建文件夹\主页作品\永强Yongqiang\图文作品\68c30131000000001d0166a6“这整个海湾都是我的～你也是”\_theme_config.json")
TEMPLATE_DIR = JSON_CONFIG.parent
OUTPUT_DIR = Path(r"C:\Users\Administrator\.claude\skills\grs-ai-ark\scripts\outputs")
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


# ── 图片工具 ─────────────────────────────────────────────────────────────────

def img_to_b64(path: Path, max_size: int = 2048, quality: int = 92) -> str:
    """读取图片 → 缩放 → JPEG base64 data URI。"""
    img = Image.open(path).convert("RGB")
    w, h = img.size
    if max(w, h) > max_size:
        ratio = max_size / max(w, h)
        img = img.resize((int(w * ratio), int(h * ratio)), Image.LANCZOS)
    buf = BytesIO()
    img.save(buf, format="JPEG", quality=quality)
    return f"data:image/jpeg;base64,{base64.b64encode(buf.getvalue()).decode()}"


# ── ShortPromptBuilder（自包含版，无需引入项目模块） ────────────────────────

def build_shot_prompt(shot: dict, global_style: str) -> str:
    """从分镜配置生成提示词 — 保留完整风格信息，强调继承模板质感。"""
    shot_type = shot.get("shot_type", "半身")
    composition = shot.get("composition", "").strip()
    expression = shot.get("expression_hint", "").strip()

    # 提取核心动作（前40字）
    action = composition[:40] if composition else "甜蜜合影"
    # 提取表情（前30字）
    expr = expression[:30] if expression else ""
    # 提取全局风格前半段（~100字）
    style = global_style[:100].rstrip("，。、") if global_style else "婚纱摄影"

    prompt = (
        f"Task: Professional identity swap with style inheritance. "
        f"Style: {style}. "
        f"Shot: {shot_type}, {action}, {expr}. "
        f"Inherit exact: lighting, color grading, film grain, composition, background atmosphere from the reference template. "
        f"Maintain: photorealistic skin texture, studio portrait quality, 8K UHD. "
        f"No distortion, clean rendering."
    )

    # 控制合理长度（200字以内）
    if len(prompt) > 200:
        prompt = prompt[:197] + "..."
    return prompt


# ── GRSai Nano Banana Pro API 调用 ──────────────────────────────────────────

def call_grsai_generate(
    prompt: str,
    face_urls: list[str],
    init_image_b64: Optional[str] = None,
    max_retries: int = 3,
) -> list[str]:
    """调用 GRSai Nano Banana Pro（SSE 流式），返回结果 URL 列表。"""
    payload = {
        "model": "nano-banana-pro",
        "prompt": prompt,
        "urls": face_urls,
        "aspectRatio": "3:4",
        "shutProgress": False,
    }
    if init_image_b64:
        payload["init_image"] = init_image_b64
        payload["init_image_strength"] = 0.9  # 高权重继承模板构图/色调/光影

    last_error = None
    for attempt in range(max_retries):
        try:
            # SSE 流式: timeout 仅用于连接阶段，读超时设为 None（无限等待）
            timeout = httpx.Timeout(connect=30.0, read=None, write=60.0, pool=30.0)
            with httpx.Client(timeout=timeout) as client:
                with client.stream("POST", GEN_API_URL, headers=HEADERS, json=payload) as resp:
                    resp.raise_for_status()
                    return _parse_sse(resp)
        except Exception as e:
            last_error = e
            if attempt < max_retries - 1:
                wait = min(2 ** attempt, 10)
                time.sleep(wait)

    raise RuntimeError(f"生成失败（{max_retries} 次重试）: {last_error}")


def _parse_sse(resp: httpx.Response) -> list[str]:
    """解析 SSE 流，提取结果 URL。"""
    for line in resp.iter_lines():
        line = line.strip()
        if not line or not line.startswith("data:"):
            continue
        try:
            event = json.loads(line[5:].strip())
        except json.JSONDecodeError:
            continue

        status = event.get("status", "")
        if status == "succeeded":
            results = event.get("results") or []
            urls = [r["url"] for r in results if r.get("url")]
            if event.get("url"):
                urls.append(event["url"])
            if not urls:
                continue  # maybe more events coming
            return urls
        elif status == "failed":
            reason = event.get("failure_reason") or event.get("error") or "未知错误"
            raise RuntimeError(f"生成失败: {reason}")
        elif status == "running" or status == "progress":
            progress = event.get("progress", "")
            print(f"  ⏳ 进度: {progress}%", end="\r")

    raise RuntimeError("SSE 流意外结束，未获取到结果")


# ── 主测试逻辑 ──────────────────────────────────────────────────────────────

def main():
    print("=" * 60)
    print("  ARK Identity-Sync — 端到端生成测试")
    print("=" * 60)
    print()

    # 1. 加载配置
    print("▸ 加载主题配置...")
    with open(JSON_CONFIG, encoding="utf-8") as f:
        config = json.load(f)
    print(f"  主题: {config['theme_name']}")
    print(f"  分镜: {len(config['shots'])}")
    print()

    # 2. 加载模特照片
    print("▸ 加载模特 DNA 照片...")
    male_b64 = img_to_b64(MALE_PHOTO)
    female_b64 = img_to_b64(FEMALE_PHOTO)
    print(f"  男模: {MALE_PHOTO.name} ({MALE_PHOTO.stat().st_size // 1024} KB)")
    print(f"  女模: {FEMALE_PHOTO.name} ({FEMALE_PHOTO.stat().st_size // 1024} KB)")
    print()

    identity_map = config.get("_identity_check", {})
    print(f"  Identity 检测: {identity_map}")
    print()

    # 3. 逐个分镜生成
    shots = config["shots"]
    global_style = config["global_style"]
    results_summary = []

    print(f"▸ 开始生成 {len(shots)} 个分镜...")
    print()

    for idx, shot in enumerate(shots):
        shot_id = shot.get("shot_id", f"shot_{idx+1:02d}")
        print(f"  [{idx+1}/{len(shots)}] {shot_id} ({shot.get('shot_type','')})")
        print(f"  {'─' * 40}")

        # 3a. 构建 prompt
        prompt = build_shot_prompt(shot, global_style)
        print(f"  Prompt ({len(prompt)}字): {prompt}")

        # 3b. 准备模板图（init_image）
        init_b64 = None
        template_path = TEMPLATE_DIR / list(sorted(TEMPLATE_DIR.glob("*.jpg")))[idx].name
        if template_path.exists():
            init_b64 = img_to_b64(template_path, max_size=2048, quality=85)
            print(f"  模板图: {template_path.name}")
        else:
            print(f"  ⚠ 模板图不存在: {template_path}")

        # 3c. 构建 face_urls
        face_urls = []
        use_alpha = identity_map.get("detected_type") in ("double", "single_male")
        use_beta = identity_map.get("detected_type") in ("double", "single_female")
        if use_alpha and male_b64:
            face_urls.append(male_b64)
        if use_beta and female_b64:
            face_urls.append(female_b64)
        print(f"  面部参考: {len(face_urls)} 张 (Alpha={use_alpha} Beta={use_beta})")

        # 3d. 调用 API
        print(f"  正在生成...", end=" ", flush=True)
        try:
            result_urls = call_grsai_generate(prompt, face_urls, init_b64)
            print(f"✅ 完成!")
            for r in result_urls:
                print(f"    结果: {r[:80]}...")
                results_summary.append({"shot": shot_id, "urls": result_urls, "prompt": prompt})
        except Exception as e:
            print(f"❌ 失败: {e}")

        print()

    # 4. 汇总
    print("=" * 60)
    print(f"  生成完成! {len(results_summary)}/{len(shots)} 个分镜成功")
    print("=" * 60)

    # 保存结果
    result_file = OUTPUT_DIR / "generation_result.json"
    with open(result_file, "w", encoding="utf-8") as f:
        json.dump({
            "theme": config["theme_name"],
            "shots": results_summary,
        }, f, ensure_ascii=False, indent=2)
    print(f"  结果已保存: {result_file}")


if __name__ == "__main__":
    main()
