# 资产借还浏览器冒烟流程

此流程通过 Chromium 操作实际运行的 FastAPI 与生产构建版 Vue 页面，验证资产借出登记、按借出状态筛选、实际归还和历史记录。脚本使用隔离的临时数据库和管理员账号，默认选择演示资产 `EQ-A105-002`，结束后自动停止应用并清理临时数据。

## 环境准备

从仓库根目录执行以下命令。Python 虚拟环境放在 `$TMPDIR/venv` 下，前端构建产物由 Vite 写入 `frontend/dist`。

```bash
python_temp_dir="${TMPDIR:-/tmp}"
python3 -m venv "$python_temp_dir/venv/asset-checkout"
source "$python_temp_dir/venv/asset-checkout/bin/activate"
python3 -m pip install -r backend/requirements.txt playwright
python3 -m playwright install chromium
(cd frontend && npm ci && npm run build)
```

如果 Linux 缺少 Chromium 系统依赖，可改用 `python3 -m playwright install --with-deps chromium` 安装浏览器及其系统依赖。脚本默认使用 Playwright 安装的 Chromium；若需指定已安装的 Chromium，可设置 `PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH`。

## 运行真实应用 smoke

```bash
python3 scripts/smoke_equipment_checkout_ui.py
```

脚本会启动真实应用进程并登录隔离管理员账号，在资产借还看板中找到 `EQ-A105-002`，填写借用人、预计归还日期和借出备注并登记借出。预计归还日设在 30 天后，以便设备稳定出现在“借出中”筛选结果中。随后脚本通过页面筛选出借出设备，确认当前借用人和当前登录会话的经办人，再登记实际归还。

验证会确认归还后的资产当前状态恢复为“可借用”，借出详情中的当前借用记录被清除，历史中保留借用人、会话归还经办人和归还备注；同时检查借用记录“已归还”筛选。完成后会在 `artifacts/asset-loans-ui/` 保存三个阶段的页面截图和 `verification.json`，记录实际接口响应与验证项。

演示资产编号可通过 `--asset-id` 指定，产物目录可通过 `--output-dir` 指定；默认临时数据库和产物均写入系统临时目录，也可显式指定 `$TMPDIR` 下的目录。查看命令帮助可运行：

```bash
python3 scripts/smoke_equipment_checkout_ui.py --help
```
