# 设备报修验证记录

验证日期：2026-12-09。

- `.tmp/venv/repair-checks/bin/python -m pytest backend/tests/test_repair_requests.py -q`：2 项通过。
- `cd frontend && npm run build`：`vue-tsc --noEmit` 与 Vite 构建通过，共 77 个模块。
- `.tmp/venv/repair-checks/bin/python scripts/smoke_repair_requests.py --output-dir .tmp/repair-requests-smoke`：真实应用与 Chromium 浏览器验证通过。使用者提交报修，管理员按空间和状态筛选并更新为处理中、已完成；应用重启后提交人仍可查看完整历史。验证前后设备、借出记录和预约信息一致。
- `.tmp/venv/repair-checks/bin/python scripts/smoke_repair_requests.py --help`：中文帮助正常显示。
- `git diff --check`：通过。
- 脱敏检查：扫描 175 个文件，0 个敏感信息发现。

浏览器阶段截图及机器可读核验结果保存在被忽略的 `.tmp/repair-requests-smoke/` 目录；可按根目录 README 中的命令重新生成。
