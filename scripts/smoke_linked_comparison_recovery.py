#!/usr/bin/env python3
"""复用完整浏览器验收，验证模型关联、联动对比和文件下载回读。"""

import sys


def main(argv=None):
    sys.dont_write_bytecode = True
    from smoke_linked_model_comparison import main as run_browser_smoke

    return run_browser_smoke(argv)


if __name__ == "__main__":
    sys.exit(main())
