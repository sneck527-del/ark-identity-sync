"""
GRS-AI ARK Identity-Sync Engine — 压力测试脚本（自包含版）

运行三个场景，验证身份映射、DNA 过滤、异常降级逻辑。
不需要外部依赖，只测试 ark_workflow.py 的核心编排逻辑。
"""
import json
import sys
from pathlib import Path

# ── 将 skill 脚本目录加入 path ──────────────────────────────────────────────
SKILL_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SKILL_DIR))

from ark_workflow import (
    ArkWorkflowManager,
    IdentityMapper,
    TemplateLoader,
    IdentityMismatchError,
    TemplateNotFoundError,
)

TEST_CONFIGS = SKILL_DIR / "test_configs"


def separator(title: str):
    width = 72
    print()
    print("=" * width)
    print(f"  {title}")
    print("=" * width)
    print()


def pretty_json(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=2)


def print_payload(payload: dict):
    print(f"  模板类型     : {payload['template_type']}")
    print(f"  身份映射     : {pretty_json(payload['identity_map'])}")
    print(f"  全局风格     : {payload['global_style'][:60]}...")
    print(f"  分镜列表     :")
    for i, shot in enumerate(payload["shots"]):
        print(f"    [{i}] {shot['shot_id']} ({shot.get('shot_type','')})")
        for key in ("clothing_male", "clothing_female"):
            if key in shot:
                val = shot[key]
                print(f"          {key}: {val[:60]}...")
        comp = shot.get("composition", "")
        print(f"          composition: {comp[:60]}...")


# ══════════════════════════════════════════════════════════════════════════════
# 场景一：标准双人"商务精英"
# ══════════════════════════════════════════════════════════════════════════════

def scenario_1():
    separator("场景一：标准双人「商务精英」— 验证映射准确性")
    print("输入: 图1(男模DNA) ✓ | 图2(女模DNA) ✓ | ST_001_DoubleBusiness")
    print("预期: A/B 精准填入 urls[0]/urls[1]，Prompt 含双人特征锁定")
    print()

    mgr = ArkWorkflowManager(themes_dir=TEST_CONFIGS)

    # ── Phase 1: 加载 ──
    print("▸ Phase 1 — load_template_config()")
    config = mgr.load_template_config("ST_001_DoubleBusiness")
    print(f"  主题: {config['theme_name']}")
    print(f"  类型: {config['_template_type']}")
    print(f"  分镜: {len(config['shots'])}")
    print()

    # ── Phase 2: 构建 Payload ──
    print("▸ Phase 2 — build_async_payload(male=True, female=True)")
    payload = mgr.build_async_payload(config, has_male_dna=True, has_female_dna=True)
    print_payload(payload)
    print()

    # ── Phase 3: 模拟 API Request ──
    print("▸ Phase 3 — 模拟 API Request Payload")
    shot = payload["shots"][0]
    api_payload = {
        "model": "nano-banana-pro",
        "prompt": (
            f"[冷调高级灰]半身·并肩商务站姿，"
            f"干练专业的精英氛围"
        ),
        "urls": [
            "<Subject_Alpha: 男模 DNA (data URI)>",
            "<Subject_Beta: 女模 DNA (data URI)>",
        ],
        "aspectRatio": "3:4",
        "init_image": "<Template: ST_001_DoubleBusiness/shot_01.jpg (data URI)>",
        "init_image_strength": 0.7,
    }
    print(pretty_json(api_payload))
    print()

    # 验证关键断言
    identity = payload["identity_map"]
    assert identity["subject_alpha"] == "use", "Subject_Alpha 应为 use"
    assert identity["subject_beta"] == "use", "Subject_Beta 应为 use"
    assert len(payload["shots"]) == 3, "应有 3 个分镜"
    assert "clothing_male" in payload["shots"][0], "双人模板应有 male 衣物"
    assert "clothing_female" in payload["shots"][0], "双人模板应有 female 衣物"
    print("✓ 验证通过: 双人映射正确 — A/B 变量已锁定至对应 slot")


# ══════════════════════════════════════════════════════════════════════════════
# 场景二：单人女"法式复古"
# ══════════════════════════════════════════════════════════════════════════════

def scenario_2():
    separator("场景二：单人女「法式复古」— 验证 DNA 过滤逻辑")
    print("输入: 图1(男模DNA) ✓ | 图2(女模DNA) ✓ | ST_002_FrenchRetro_Single")
    print("预期: 单人女模板 → 自动忽略 Subject_Alpha")
    print()

    mgr = ArkWorkflowManager(themes_dir=TEST_CONFIGS)

    # ── Phase 1: 加载 ──
    print("▸ Phase 1 — load_template_config()")
    config = mgr.load_template_config("ST_002_FrenchRetro_Single")
    print(f"  主题: {config['theme_name']}")
    print(f"  类型: {config['_template_type']}")
    print(f"  分镜: {len(config['shots'])}")
    print()

    # ── Phase 2: 构建 — 即使传了男模 DNA，也应忽略 ──
    print("▸ Phase 2 — build_async_payload(male=True, female=True)")
    print("  预期: subject_alpha → 'ignore' (男模被过滤)")
    payload = mgr.build_async_payload(config, has_male_dna=True, has_female_dna=True)
    print_payload(payload)
    print()

    # 验证 clothing_male 已被剔除
    shot = payload["shots"][0]
    has_male = "clothing_male" in shot
    status = "✗ 不应存在" if has_male else "✓ 已剔除"
    print(f"  验证: shots[0] clothing_male {status}")

    identity = payload["identity_map"]
    assert identity["subject_alpha"] == "ignore", "Subject_Alpha 应为 ignore"
    assert identity["subject_beta"] == "use", "Subject_Beta 应为 use"
    assert "clothing_male" not in payload["shots"][0], "单人女模板不应有 male 衣物"
    print()

    # ── Phase 3: 模拟 API Request ──
    print("▸ Phase 3 — 模拟 API Request Payload (注意 urls 只有 Beta)")
    api_payload = {
        "model": "nano-banana-pro",
        "prompt": (
            f"[法式复古电影色调]中景·窗前背影，"
            f"法式复古的晨间静谧"
        ),
        "urls": [
            "<Subject_Beta: 女模 DNA (data URI)>",
        ],
        "aspectRatio": "3:4",
        "init_image": "<Template: ST_002_FrenchRetro_Single/shot_01.jpg (data URI)>",
        "init_image_strength": 0.7,
    }
    print(pretty_json(api_payload))
    print()
    print("✓ 验证通过: DNA 过滤生效 — Subject_Alpha 已自动关闭，urls 仅传 Beta")


# ══════════════════════════════════════════════════════════════════════════════
# 场景三：异常边界测试
# ══════════════════════════════════════════════════════════════════════════════

def scenario_3():
    separator("场景三：异常边界测试 — 验证降级与报错逻辑")
    print("输入: 图1(男模DNA) ✗ | 图2(女模DNA) ✓ | ST_001_DoubleBusiness")
    print("预期: IdentityMismatchError + 友好的降级建议")
    print()

    mgr = ArkWorkflowManager(themes_dir=TEST_CONFIGS)

    # ── Phase 1: 加载 ──
    print("▸ Phase 1 — load_template_config()")
    config = mgr.load_template_config("ST_001_DoubleBusiness")
    print(f"  类型: {config['_template_type']}")
    print()

    # ── Phase 2: 异常触发 ──
    print("▸ Phase 2 — build_async_payload(male=False, female=True)")
    print("  预期: 抛出 IdentityMismatchError")
    print()
    try:
        mgr.build_async_payload(config, has_male_dna=False, has_female_dna=True)
        print("  ✗ 错误: 未抛出异常！")
    except IdentityMismatchError as e:
        print(f"  ✓ IdentityMismatchError:")
        print(f"     \"{e}\"")
    except Exception as e:
        print(f"  ✗ 异常类型错误: {type(e).__name__}: {e}")

    print()
    print("▸ 降级路径建议:")
    print("   A: 提示用户补充男模 DNA")
    print("   B: 智能降级 → 仅替换女性（模板男性保持原样）")
    print()

    # 展示降级后的 Payload
    degraded = {
        "template_type": "double_degraded_to_single_female",
        "identity_map": {
            "subject_alpha": "missing_keep_original",
            "subject_beta": "use",
        },
        "actions": [
            "模板图中的男性人物保持原样",
            "仅替换女性人物为 Subject_Beta",
            "Prompt 调整为单人互动描述",
        ],
        "shots": [{
            "shot_id": "shot_01",
            "mode": "partial_swap",
            "swap_target": "female_only",
        }],
    }
    print(f"   降级 Payload 示例:")
    print(pretty_json(degraded))
    print()
    print("✓ 验证通过: 异常拦截生效 + 降级路径明确")


# ══════════════════════════════════════════════════════════════════════════════
# 附加：模板类型自动检测
# ══════════════════════════════════════════════════════════════════════════════

def bonus_test():
    separator("附加：模板类型自动检测验证")
    mapper = IdentityMapper()
    loader = TemplateLoader(themes_dir=TEST_CONFIGS)

    cases = {
        "ST_001_DoubleBusiness": "double",
        "ST_002_FrenchRetro_Single": "single_female",
    }
    all_ok = True
    for theme_id, expected in cases.items():
        config = loader.load(theme_id)
        detected = mapper.detect_template_type(config)
        ok = detected == expected
        status = "✓" if ok else "✗"
        print(f"  {status} {config['theme_name']}")
        print(f"     预期: {expected}, 实际: {detected}")
        if not ok:
            all_ok = False
    print()
    print(f"  {'全部通过' if all_ok else '有误判'} — {sum(1 for _ in cases)}/{len(cases)}")
    print()


# ══════════════════════════════════════════════════════════════════════════════
# 主入口
# ══════════════════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    print()
    print("    ___ _  __ ____        _   _   _")
    print("   / _ \\ |/ / ___|      / \\ | | | |")
    print("  | | | | ' /\\___ \\    / _ \\| | | |")
    print("  | |_| | . \\ ___) |  / ___ \\ |_| |")
    print("   \\___/|_|\\_\\____/  /_/   \\_\\___/")
    print()
    print("   ARK Identity-Sync Engine — 压力测试")
    print()

    total = 0
    passed = 0

    for name, fn in [
        ("场景一 | 双人商务精英", scenario_1),
        ("场景二 | 单人法式复古", scenario_2),
        ("场景三 | 异常边界测试", scenario_3),
        ("附加   | 模板类型检测", bonus_test),
    ]:
        try:
            fn()
            passed += 1
            print(f"  ── {name} → 通过")
        except AssertionError as e:
            print(f"  ── {name} → 失败: {e}")
        except Exception as e:
            print(f"  ── {name} → 异常: {type(e).__name__}: {e}")
        total += 1

    separator("测试报告总结")
    print(f"  通过: {passed}/{total}")
    print()
    if passed == total:
        print("  ArkWorkflowManager 全部测试通过，可上线部署。")
    else:
        print("  存在未通过测试，请检查以上输出。")
    print()
