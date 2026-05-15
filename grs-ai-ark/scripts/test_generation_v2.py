"""
ARK 身份映射端到端测试 — V2 版 (gpt-image-2-vip 提交+轮询模式)

流程:
  1. 模板图 → images[0]（作为底图）
  2. 男模 DNA → images[1]（面部身份源）
  3. 女模 DNA → images[2]（面部身份源）
  4. 提交 → 轮询 → 获取结果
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
GEN_URL = f"{API_BASE}/v1/api/generate"
RESULT_URL = f"{API_BASE}/v1/api/result"
HEADERS = {
    "Content-Type": "application/json",
    "Authorization": f"Bearer {API_KEY}",
}
POLL_INTERVAL = 10
MAX_POLL_TIME = 600

# ── 路径 ─────────────────────────────────────────────────────────────────────
MALE_PHOTO = Path(r"D:\桌面\1\男模特.png")
FEMALE_PHOTO = Path(r"D:\桌面\1\女模特.png")
OUTPUT_DIR = Path(r"C:\Users\Administrator\.claude\skills\grs-ai-ark\scripts\outputs")
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


def img_to_b64(path: Path, max_size: int = 2048, quality: int = 92) -> str:
    """图片 → 缩放 → JPEG base64 data URI。"""
    img = Image.open(path).convert("RGB")
    w, h = img.size
    if max(w, h) > max_size:
        ratio = max_size / max(w, h)
        img = img.resize((int(w * ratio), int(h * ratio)), Image.LANCZOS)
    buf = BytesIO()
    img.save(buf, format="JPEG", quality=quality)
    return f"data:image/jpeg;base64,{base64.b64encode(buf.getvalue()).decode()}"


def build_face_swap_prompt(has_male: bool, has_female: bool) -> str:
    """构建换脸指令（复制自 V1 grsai.py 的 build_face_swap_prompt）。"""
    parts = ["FACE SWAP task. Image 1 is the base wedding photo."]
    if has_male and has_female:
        parts.append(
            "Image 2 is the male face identity source."
            " Image 3 is the female face identity source."
            " Replace ONLY the facial identity of the MAN with identity from image 2."
            " Replace ONLY the facial identity of the WOMAN with identity from image 3."
        )
    elif has_male:
        parts.append(
            "Image 2 is the male face identity source."
            " Replace ONLY the facial identity of the man with identity from image 2."
        )
    elif has_female:
        parts.append(
            "Image 2 is the female face identity source."
            " Replace ONLY the facial identity of the woman with identity from image 2."
        )
    parts.append(
        "CRITICAL: The new face's skin color, warmth, and brightness must EXACTLY"
        " match the neck, ears, and body skin visible in image 1."
        " Blend seamlessly at the jawline — no visible seam or color boundary."
        " The face must look like it naturally belongs to the body."
    )
    parts.append(
        "CRITICAL: Do NOT change the facial expression from image 1."
        " The expression details — smile intensity, eye openness, mouth curvature —"
        " must remain EXACTLY as in image 1."
        " Only the face identity changes (face shape, eyes, nose, mouth, skin, jaw)."
        " Do NOT change: pose, body, hands, clothes, hair, background, lighting, color tone."
        " Result must be a seamless real photo with unified skin tone."
    )
    return " ".join(parts)


def submit_generate(
    prompt: str,
    images: list[str],
    aspect_ratio: str = "1920x2560",
    model: str = "gpt-image-2",
) -> str:
    """提交生成任务 → 返回 task_id。"""
    payload = {
        "model": model,
        "prompt": prompt,
        "images": images,
        "aspectRatio": aspect_ratio,
        "replyType": "async",
    }
    for attempt in range(3):
        try:
            resp = httpx.post(GEN_URL, headers=HEADERS, json=payload, timeout=120)
            if resp.status_code == 200:
                result = resp.json()
                status = result.get("status")
                if status in ("running", "succeeded"):
                    return result["id"]
                raise RuntimeError(f"API returned status={status}: {resp.text[:200]}")
            raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:200]}")
        except Exception as e:
            if attempt < 2:
                time.sleep(3)
            else:
                raise RuntimeError(f"提交失败: {e}")


def poll_result(task_id: str) -> list[str]:
    """轮询任务结果 → 返回图片 URL 列表。"""
    elapsed = 0
    while elapsed < MAX_POLL_TIME:
        try:
            resp = httpx.get(RESULT_URL, headers=HEADERS, params={"id": task_id}, timeout=30)
            if resp.status_code == 200:
                body = resp.json()
                status = body.get("status")

                if status == "succeeded":
                    results = body.get("results", [])
                    urls = [r["url"] for r in results if r.get("url")]
                    if urls:
                        return urls
                    raise RuntimeError("任务成功但未返回图片")

                elif status == "failed":
                    raise RuntimeError(f"任务失败: {body.get('error', 'unknown')}")

                elif status == "violation":
                    raise RuntimeError(f"违规: {body.get('error', 'unknown')}")

                else:
                    progress = body.get("progress", "")
                    pct = body.get("progress_rate", "")
                    prog_text = f"{progress} {pct}" if progress else f"{elapsed}s"
                    print(f"  ⏳ 进度: {prog_text}", end="\r")
        except RuntimeError:
            raise
        except Exception as e:
            print(f"  ⚠ 轮询错误: {e}")

        time.sleep(POLL_INTERVAL)
        elapsed += POLL_INTERVAL

    raise RuntimeError("轮询超时")


def main():
    print("=" * 60)
    print("  ARK Identity-Sync — V1 API 端到端测试")
    print("  (gpt-image-2, 提交+轮询)")
    print("=" * 60)
    print()

    # 1. 加载模板图片
    print("▸ 准备模板图片...")
    template_dir = Path(r"E:\code\小红书主页连接高清图片提取\新建文件夹\主页作品\永强Yongqiang\图文作品\68ad3a4b000000001d01742b爱是甘拜下风")
    template_images = sorted(template_dir.glob("*.jpg"))
    print(f"  模板目录: {template_dir.name}")
    print(f"  共 {len(template_images)} 张模板图")
    print()

    # 2. 加载模特 DNA
    print("▸ 加载模特照片...")
    male_b64 = img_to_b64(MALE_PHOTO)
    female_b64 = img_to_b64(FEMALE_PHOTO)
    print(f"  男模: {MALE_PHOTO.name}")
    print(f"  女模: {FEMALE_PHOTO.name}")
    print()

    # 3. 构建换脸 prompt
    prompt = build_face_swap_prompt(has_male=True, has_female=True)
    print(f"▸ 换脸 Prompt ({len(prompt)} 字):")
    print(f"  {prompt[:150]}...")
    print()

    # 4. 只跑第1张做验证
    shot_idx = 0
    template_img = template_images[shot_idx]
    print(f"▸ 分镜 {shot_idx + 1}/{len(template_images)}: {template_img.name}")
    print(f"  {'─' * 40}")

    # 4a. 三张图按顺序编码
    template_b64 = img_to_b64(template_img, max_size=2048, quality=92)
    images = [template_b64, male_b64, female_b64]
    print(f"  images[0]: 模板图 ({template_img.name})")
    print(f"  images[1]: 男模 DNA")
    print(f"  images[2]: 女模 DNA")
    print()

    # 4b. 提交
    print(f"  提交任务...", end=" ", flush=True)
    task_id = submit_generate(prompt, images)
    print(f"✅ task_id={task_id[:20]}...")
    print()

    # 4c. 轮询
    print(f"  轮询结果...")
    result_urls = poll_result(task_id)
    print(f"  ✅ 完成!")
    for url in result_urls:
        print(f"    结果: {url}")
    print()

    # 5. 汇总
    print("=" * 60)
    print(f"  生成完成!")
    print("=" * 60)

    result = {
        "template": template_img.name,
        "prompt": prompt,
        "result_urls": result_urls,
    }
    result_file = OUTPUT_DIR / "result_v1.json"
    with open(result_file, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(f"  结果已保存: {result_file}")


if __name__ == "__main__":
    main()
