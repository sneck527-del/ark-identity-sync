"""Wrapper: run test_generation on 海湾 config with 2 shots only"""
import json
from pathlib import Path

import sys
sys.path.insert(0, r"C:\Users\Administrator\.claude\skills\grs-ai-ark\scripts")

import test_generation

# Load and trim config
base = Path(r"E:\code\小红书主页连接高清图片提取\新建文件夹\主页作品\永强Yongqiang\图文作品")
dirs = [d for d in base.iterdir() if d.is_dir() and "68c30131" in d.name]
jpath = dirs[0] / "_theme_config.json"
print(f"Config: {jpath}")

with open(jpath, encoding="utf-8") as f:
    cfg = json.load(f)
cfg["shots"] = cfg["shots"][:1]  # 先跑1张看效果

tmp = jpath.parent / "_theme_config_test.json"
with open(tmp, "w", encoding="utf-8") as f:
    json.dump(cfg, f, ensure_ascii=False, indent=2)

test_generation.JSON_CONFIG = tmp
test_generation.TEMPLATE_DIR = tmp.parent
test_generation.main()
