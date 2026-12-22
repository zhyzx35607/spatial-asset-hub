#!/usr/bin/env python3
"""运行真实资产重复审核入口的端到端冒烟验证。"""

from __future__ import annotations

import json

from smoke_asset_duplicate_review import verify


def main() -> None:
    print(json.dumps(verify(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
