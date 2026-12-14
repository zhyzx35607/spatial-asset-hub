# 离线三维资产包实现与验证记录

验证日期：2026-12-14。

## 实现差异

- 资产详情页提供“查看离线包清单”入口。导入 `.gltf` 时可同时上传其目录中的依赖文件，保留所选目录下的 POSIX 相对路径；主 `.gltf` 不会重复计为依赖。
- 清单列出主文件、引用依赖、缺失依赖和不支持的引用，并报告 `complete`。仅完整的 glTF 依赖集可下载 ZIP；缺少依赖时详情页显示不完整警告并隐藏下载入口，下载 API 返回 HTTP 409。
- ZIP 包含主 glTF 与其实际引用且已上传的依赖，保留相对目录结构和上传字节，不纳入无关文件。GLB 仍作为单个原文件下载，不重新打包。
- glTF/GLB 当前没有三维渲染预览。以下验证覆盖详情页、依赖清单、下载和解压后的文件完整性，不代表已验证模型渲染或视觉重开。

本轮把示例缓冲和贴图分别放入 `geometry/`、`textures/`，并更新 glTF URI。后端测试核对清单与 ZIP 中的嵌套路径、文件字节及无关文件排除；浏览器烟测解析解压后 glTF 的真实 URI 并检查对应文件存在，也验证缺少贴图时 API 明确拒绝下载。

## CI 工作流

`.github/workflows/ci.yml` 配置 `pull_request`（目标分支 `main`）和推送到 `main` 两类触发。后端、前端和 BVH 三个必需 job 的 `timeout-minutes` 均为 6。Pages 部署是仅限 `main` 推送且启用仓库变量时执行的条件 job，不属于 PR 必需检查。

在仓库根目录按工作流逐项运行既有命令；三个 job 均退出码 0：

- 后端（`backend` 工作目录）：`pip install -r requirements.txt`、`pytest -v`（197 passed）、`python -m pytest tests/test_asset_labels.py tests/test_label_sheet.py -q`（9 passed）、`pip install -r examples/asset_labels/requirements-smoke.txt`、`python scripts/smoke-asset-labels.py`、`ruff check --select E9,F63,F7,F82 app tests benchmarks`、`python -m benchmarks.dxf_suite --output ../docs/dxf-benchmark-ci.json`。汇总退出码 0，实测 337 秒；PDF/二维码烟测通过、Ruff 显示 `All checks passed!`，DXF 基准 30 个样例均匹配 7 个房间。
- 前端（`frontend` 工作目录）：`npm ci`、`npm run test`（15 个测试文件、64 项通过）、`npm run build`。汇总退出码 0，实测 113 秒；Vue 类型检查和 Vite 生产构建通过。
- BVH（`spatial_backend/triangle_bvh` 工作目录）：`python -m compileall -q bvh_core`、`python -m unittest discover -s tests -v`（6 项通过）、`python -m bvh_core verify --seed 55 --triangles 20000 --queries 2000`。汇总退出码 0，实测 30 秒；验证结果为 `status: ok`。

## 离线资产包浏览器烟测

执行命令：

```sh
PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH=/root/.cache/ms-playwright/chromium-1255/chrome-linux64/chrome bash scripts/smoke_offline_asset_package.sh
```

退出码：0。报告状态为 `passed`，在隔离管理员会话中经真实资产列表打开 `EQ-A105-001` 与 `EQ-A105-002` 详情页。缺少贴图时页面标记不完整、隐藏 ZIP 链接、清单为 `complete=false`，下载 API 返回 409。上传完整依赖后浏览器下载并解压 ZIP，清单及压缩包路径为 `geometry/sample-textured-triangle.bin`、`textures/sample-texture.png` 和 `sample-textured-triangle.gltf`；解压后的两个 URI 均相对主文件可解析，逐项字节与上传内容一致，未打包无关文件。GLB 下载为 84 字节，与上传原文件完全一致。浏览器 console/page 错误和服务端 5xx 均为 0。

本次烟测报告：`/data/factory-tmp/auto-20261214-spatial-offline-asset-package/spatial-offline-asset-package.Q0HzTF/report.json`。截图、ZIP、解压目录和应用日志保存在同一临时烟测目录，未纳入提交。

## 提交前检查

提交前检查结果：`git diff --check` 通过；`gitleaks detect --source . --no-banner` 通过（扫描 6 个提交，未发现泄露）。借用另一个工作区的脱敏扫描器对当前仓库受跟踪源文件运行，并排除仓库内已跟踪的 Playwright 缓存后通过（289 个文件、私钥/Bearer/邮箱/手机号/本地路径均为 0 命中）；若把该生成缓存一并扫描会产生非项目误报。环境未设置 `$GOAL_CARDS_DIR`，本仓库也没有 `desensitize_check.py`。
