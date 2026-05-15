from __future__ import annotations

"""
ARK Identity-Sync Engine — Workflow Manager

高层编排类，封装 GRS-AI 身份映射工作流的完整生命周期：
  JSON 加载 → 身份锚定 → Prompt 构建 → 异步 API 调用 → 结果收集

依赖:
  - httpx (异步 HTTP)
  - 项目已有的 services/ai_generator.py (ShortPromptBuilder, GRSaiImageGenerationService)
  - 项目已有的 configs/themes/*.json (主题题库)

用法:
    manager = ArkWorkflowManager()
    results = await manager.execute(
        theme_id="golden_banquet",
        male_image_url="https://...",
        female_image_url="https://...",
        template_image_url="https://...",  # 可选
        shot_count=4,
    )
"""

import json
import asyncio
import logging
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)


# ══════════════════════════════════════════════════════════════════════════════
# 异常定义
# ══════════════════════════════════════════════════════════════════════════════

class ArkWorkflowError(Exception):
    """工作流执行过程中的基础异常。"""


class TemplateNotFoundError(ArkWorkflowError):
    """主题 JSON 未找到。"""


class IdentityMismatchError(ArkWorkflowError):
    """身份映射不匹配（如双人模板但缺少 DNA 图）。"""


class APICallError(ArkWorkflowError):
    """GRSai API 调用失败。"""


# ══════════════════════════════════════════════════════════════════════════════
# 模板加载器
# ══════════════════════════════════════════════════════════════════════════════

class TemplateLoader:
    """从 configs/themes/ 加载 JSON 主题配置。"""

    def __init__(self, themes_dir: Optional[Path] = None):
        self._themes_dir = themes_dir or (
            Path(__file__).resolve().parent.parent.parent
            / "ai-portrait-studio" / "configs" / "themes"
        )
        self._cache: dict[str, dict] = {}

    def load(self, theme_id: str) -> dict:
        """按 theme_id 加载主题 JSON。"""
        if theme_id in self._cache:
            return self._cache[theme_id]

        path = self._themes_dir / f"{theme_id}.json"
        if not path.exists():
            # 尝试模糊匹配
            found = list(self._themes_dir.glob(f"*{theme_id}*.json"))
            if not found:
                available = [p.stem for p in self._themes_dir.glob("*.json")]
                raise TemplateNotFoundError(
                    f"主题 '{theme_id}' 未找到。可用主题: {available}"
                )
            path = found[0]

        with open(path, encoding="utf-8") as f:
            config = json.load(f)

        self._cache[theme_id] = config
        return config

    def list_themes(self) -> list[dict]:
        """列出所有可用主题（仅元信息，不含分镜详情）。"""
        themes = []
        for path in sorted(self._themes_dir.glob("*.json")):
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            themes.append({
                "theme_id": data.get("theme_id", path.stem),
                "theme_name": data.get("theme_name", path.stem),
                "price": data.get("price", 0),
                "coverUrl": data.get("coverUrl", ""),
                "shot_count": len(data.get("shots", [])),
            })
        return themes


# ══════════════════════════════════════════════════════════════════════════════
# 身份映射器
# ══════════════════════════════════════════════════════════════════════════════

class IdentityMapper:
    """根据主题配置和用户上传的 DNA 图片，确定身份映射方案。"""

    @staticmethod
    def detect_template_type(theme_config: dict) -> str:
        """检测模板类型：double / single_female / single_male。

        通过检查 JSON 中 shots[] 的衣物字段来判断。
        """
        shots = theme_config.get("shots", [])
        if not shots:
            raise ArkWorkflowError("主题配置中没有分镜 (shots)")

        first_shot = shots[0]
        has_male = bool(first_shot.get("clothing_male"))
        has_female = bool(first_shot.get("clothing_female"))

        if has_male and has_female:
            return "double"
        elif has_female and not has_male:
            return "single_female"
        elif has_male and not has_female:
            return "single_male"
        else:
            # 无衣物描述，用 composition 中的关键词推断
            composition = first_shot.get("composition", "")
            male_keywords = ["新郎", "先生", "男士", "他", "西装", "礼服"]
            female_keywords = ["新娘", "女士", "她", "婚纱", "头纱", "裙"]
            has_male_infer = any(kw in composition for kw in male_keywords)
            has_female_infer = any(kw in composition for kw in female_keywords)
            if has_male_infer and has_female_infer:
                return "double"
            elif has_female_infer:
                return "single_female"
            else:
                return "single_male"

    @staticmethod
    def validate_identity(
        template_type: str,
        has_male_dna: bool,
        has_female_dna: bool,
    ) -> tuple[str, str]:
        """校验身份映射合法性。

        Returns:
            (male_action, female_action) — 对每张 DNA 图的处理方式:
              "use" — 正常使用
              "ignore" — 忽略
              "required_missing" — 需要但缺失（会抛异常）

        Raises:
            IdentityMismatchError: 当双人模板缺少必要的 DNA 图时
        """
        male_action = "use" if has_male_dna else "required_missing"
        female_action = "use" if has_female_dna else "required_missing"

        if template_type == "double":
            if not has_male_dna and not has_female_dna:
                raise IdentityMismatchError(
                    "双人模板需要男模 DNA 和女模 DNA。当前两者都缺失。"
                )
            if not has_male_dna:
                raise IdentityMismatchError(
                    "双人模板需要男模 DNA (图1)，但未上传。"
                    "建议降级为单人女模板，仅使用女模 DNA。"
                )
            if not has_female_dna:
                raise IdentityMismatchError(
                    "双人模板需要女模 DNA (图2)，但未上传。"
                    "建议降级为单人男模板，仅使用男模 DNA。"
                )
            return "use", "use"

        elif template_type == "single_female":
            if not has_female_dna:
                raise IdentityMismatchError("单人女模板需要女模 DNA (图2)，但未上传。")
            male_action = "ignore"
            female_action = "use"
            return male_action, female_action

        else:  # single_male
            if not has_male_dna:
                raise IdentityMismatchError("单人男模板需要男模 DNA (图1)，但未上传。")
            male_action = "use"
            female_action = "ignore"
            return male_action, female_action


# ══════════════════════════════════════════════════════════════════════════════
# GRS-AI API 客户端（独立实现，也可复用 services/ai_generator.py）
# ══════════════════════════════════════════════════════════════════════════════

class GRSaiAsyncClient:
    """GRSai Nano Banana Pro 异步客户端。

    建议优先复用项目中已有的 GRSaiImageGenerationService（services/ai_generator.py）。
    此类作为独立参考实现，适用于需要自定义 payload 的场景。

    注意: httpx 为惰性导入，仅在使用 generate() 时加载。
    """

    BASE_URL = "https://api.grs.ai/v1/draw/nano-banana"

    def __init__(self, api_key: str):
        self._headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        }

    async def generate(
        self,
        prompt: str,
        face_urls: list[str],
        init_image_b64: Optional[str] = None,
        aspect_ratio: str = "3:4",
    ) -> list[str]:
        """提交生图任务并等待结果（SSE 流式）。"""
        import httpx

        payload = {
            "model": "nano-banana-pro",
            "prompt": prompt,
            "urls": face_urls,
            "aspectRatio": aspect_ratio,
            "shutProgress": False,
        }
        if init_image_b64:
            payload["init_image"] = init_image_b64
            payload["init_image_strength"] = 0.7

        timeout = httpx.Timeout(connect=30.0, read=None, write=60.0, pool=30.0)

        for attempt in range(3):
            try:
                async with httpx.AsyncClient(timeout=timeout, verify=False) as client:
                    async with client.stream(
                        "POST", self.BASE_URL, headers=self._headers, json=payload
                    ) as resp:
                        return await self._parse_sse(resp)
            except Exception as e:
                logger.warning(f"GRSai attempt {attempt + 1} failed: {e}")
                if attempt < 2:
                    await asyncio.sleep(2 ** attempt)

        raise APICallError("GRSai API 调用失败（已重试 3 次）")

    @staticmethod
    async def _parse_sse(resp) -> list[str]:
        """解析 SSE 流，提取结果 URL。"""
        async for line in resp.aiter_lines():
            if not line.strip() or not line.startswith("data:"):
                continue
            data = json.loads(line[5:].strip())
            status = data.get("status", "")
            if status == "succeeded":
                results = data.get("results") or []
                urls = [r["url"] for r in results if r.get("url")]
                if data.get("url"):
                    urls.append(data["url"])
                if not urls:
                    raise APICallError("任务成功但未返回图片 URL")
                return urls
            elif status == "failed":
                reason = data.get("failure_reason") or data.get("error") or "未知错误"
                raise APICallError(f"GRSai 任务失败: {reason}")
        raise APICallError("SSE 流意外结束")


# ══════════════════════════════════════════════════════════════════════════════
# 高层编排器 — ArkWorkflowManager
# ══════════════════════════════════════════════════════════════════════════════

class ArkWorkflowManager:
    """ARK 身份映射工作流管理器。

    三阶段执行:
      1. load_template_config()  — 加载 JSON 主题 + 检测模板类型
      2. build_async_payload()   — 组装身份映射 payload
      3. execute_task()          — 异步执行（或批量执行所有分镜）

    使用方式:
        mgr = ArkWorkflowManager(themes_dir=Path("configs/themes"))
        result = await mgr.execute(
            theme_id="golden_banquet",
            male_image_url="https://...",
            female_image_url="https://...",
        )
    """

    def __init__(
        self,
        themes_dir: Optional[Path] = None,
        api_key: Optional[str] = None,
    ):
        self.loader = TemplateLoader(themes_dir)
        self.mapper = IdentityMapper()
        self._api_key = api_key

    # ── 阶段 1: 加载配置 ─────────────────────────────────────────────────

    def load_template_config(self, theme_id: str) -> dict:
        """读取主题 JSON 并检测模板类型。

        Returns:
            主题配置 dict（含 theme_id, shots, global_style 等）

        Raises:
            TemplateNotFoundError: 主题不存在
        """
        config = self.loader.load(theme_id)
        template_type = self.mapper.detect_template_type(config)
        logger.info(
            "模板加载: %s (%s) | 类型: %s | 分镜数: %d",
            config.get("theme_name", theme_id),
            theme_id,
            template_type,
            len(config.get("shots", [])),
        )
        # 附加检测结果到配置中
        config["_template_type"] = template_type
        return config

    # ── 阶段 2: 构建 Payload ─────────────────────────────────────────────

    def build_async_payload(
        self,
        theme_config: dict,
        has_male_dna: bool = False,
        has_female_dna: bool = False,
    ) -> dict:
        """身份映射 + 构建 API 请求参数。

        Args:
            theme_config: load_template_config 的返回值
            has_male_dna: 是否上传了图1（男模）
            has_female_dna: 是否上传了图2（女模）

        Returns:
            payload 字典:
            {
                "shots": [...],      # 过滤后的分镜列表
                "identity_map": {...}, # 身份映射说明
                "template_type": str,  # 检测到的模板类型
            }

        Raises:
            IdentityMismatchError: 映射不合法
        """
        template_type = theme_config.get("_template_type") or \
            self.mapper.detect_template_type(theme_config)

        male_action, female_action = self.mapper.validate_identity(
            template_type, has_male_dna, has_female_dna,
        )

        shots = theme_config.get("shots", [])
        payload = {
            "template_type": template_type,
            "identity_map": {
                "subject_alpha": male_action,
                "subject_beta": female_action,
            },
            "shots": [],
            "global_style": theme_config.get("global_style", ""),
        }

        # 根据身份映射过滤/标记分镜
        for shot in shots:
            mapped_shot = dict(shot)
            if template_type == "double":
                # 双人: 保留所有完整分镜
                pass
            elif template_type == "single_female":
                # 单人女: 移除男性衣物描述，保留女性部分
                mapped_shot.pop("clothing_male", None)
            elif template_type == "single_male":
                # 单人男: 移除女性衣物描述
                mapped_shot.pop("clothing_female", None)

            payload["shots"].append(mapped_shot)

        logger.info(
            "Payload 构建完成: %s | Alpha=%s, Beta=%s | %d shots",
            template_type, male_action, female_action, len(payload["shots"]),
        )
        return payload

    # ── 阶段 3: 执行 ─────────────────────────────────────────────────────

    async def execute_task(
        self,
        payload: dict,
        male_image_url: str,
        female_image_url: str,
        init_image_urls: Optional[list[str]] = None,
        shot_count: Optional[int] = None,
    ) -> list[str]:
        """异步执行身份映射生成。

        每张分镜调用一次 GRSai API。建议使用项目中已有的
        `dynamic_generate_async()`，本方法为独立参考实现。

        Args:
            payload: build_async_payload 的返回值
            male_image_url: 男模 DNA 图片 URL（为空时跳过）
            female_image_url: 女模 DNA 图片 URL
            init_image_urls: 模板图 URL 列表，与 shots 对应
            shot_count: 生成张数（默认全部）

        Returns:
            所有分镜的生成结果 URL 列表
        """
        from services.ai_generator import (
            ImageService,
            ShortPromptBuilder,
            GRSaiImageGenerationService,
        )

        identity = payload["identity_map"]
        shots = payload["shots"]
        if shot_count:
            shots = shots[:shot_count]

        builder = ShortPromptBuilder()
        generator = GRSaiImageGenerationService()
        all_results: list[str] = []

        for idx, shot in enumerate(shots):
            shot_id = shot.get("shot_id", f"shot_{idx + 1:02d}")
            logger.info("生成分镜 %s (%d/%d)", shot_id, idx + 1, len(shots))

            # 构建 prompt
            prompt = builder.build_shot_prompt(shot, {"global_style": payload["global_style"]})

            # 身份映射：决定使用哪张 DNA
            use_male = identity.get("subject_alpha") == "use"
            use_female = identity.get("subject_beta") == "use"
            male_url = male_image_url if use_male else ""
            female_url = female_image_url if use_female else ""

            # 模板图
            init_url = None
            if init_image_urls and idx < len(init_image_urls):
                init_url = init_image_urls[idx]

            # 生成
            try:
                result = await generator.generate(
                    prompt=prompt,
                    male_image_url=male_url,
                    female_image_url=female_url,
                    init_image_url=init_url,
                )
                all_results.extend(result)
            except Exception as e:
                raise APICallError(f"分镜 {shot_id} 生成失败: {e}") from e

        return all_results

    # ── 一键执行 ─────────────────────────────────────────────────────────

    async def execute(
        self,
        theme_id: str,
        male_image_url: str = "",
        female_image_url: str = "",
        init_image_urls: Optional[list[str]] = None,
        shot_count: Optional[int] = None,
    ) -> list[str]:
        """一键执行完整工作流: 加载 → 映射 → 生成。

        这是最常用的入口方法。三张图的关系:
          - male_image_url   → 图1: Subject_Alpha (男模 DNA)
          - female_image_url → 图2: Subject_Beta  (女模 DNA)
          - init_image_urls  → 图3: 模板原图列表 (锁构图/服装)

        Args:
            theme_id: 主题 ID（对应 configs/themes/{theme_id}.json）
            male_image_url: 男模 DNA 图 URL（单人女模板可留空）
            female_image_url: 女模 DNA 图 URL（单人男模板可留空）
            init_image_urls: 模板图 URL 列表（可选，从 theme JSON 中自动读取）
            shot_count: 生成张数（默认全部）

        Returns:
            图片 URL 列表
        """
        # 阶段 1: 加载
        config = self.load_template_config(theme_id)

        # 阶段 2: 构建
        has_male = bool(male_image_url)
        has_female = bool(female_image_url)
        payload = self.build_async_payload(config, has_male, has_female)

        # 自动从主题配置中读取模板图
        if not init_image_urls:
            init_image_urls = config.get("sample_images", [])

        # 阶段 3: 执行
        return await self.execute_task(
            payload=payload,
            male_image_url=male_image_url,
            female_image_url=female_image_url,
            init_image_urls=init_image_urls,
            shot_count=shot_count,
        )


# ══════════════════════════════════════════════════════════════════════════════
# 快捷入口 — 供 Celery Task / CLI 调用
# ══════════════════════════════════════════════════════════════════════════════

def sync_execute(
    theme_id: str,
    male_image_url: str = "",
    female_image_url: str = "",
    init_image_urls: Optional[list[str]] = None,
    shot_count: Optional[int] = None,
) -> list[str]:
    """同步版本 execute（供 Celery Worker、CLI 等同步环境使用）。"""
    import concurrent.futures

    coro = ArkWorkflowManager().execute(
        theme_id=theme_id,
        male_image_url=male_image_url,
        female_image_url=female_image_url,
        init_image_urls=init_image_urls,
        shot_count=shot_count,
    )
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(asyncio.run, coro)
        return future.result()
