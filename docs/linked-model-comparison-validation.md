# 联动模型对比 CI 验证记录

本记录按 2026 年 12 月 14 日取得的 GitHub Actions 日志整理；本地成功不能代替对应提交 SHA 的远端必需检查成功。

## 远端失败与修复

- 运行 #114 的 PR 合并提交为 `b5c868141de87e9d8261029929ac7d957d77f76e`。完整浏览器 job 日志在[运行 #114 浏览器检查](https://github.com/zhyzx35607/spatial-asset-hub/actions/runs/49347251155/job/151858404536)，失败点是 `offline_contact_sheet`：冒烟测试把详情页预览图片与 SVG 联系表中的 PNG 比较，但两者不是同一数据源。脚本现从模型上传响应中的 `thumbnail_url` 读取应比较的 PNG 字节，再验证联系表嵌入字节完全相等；原文件下载字节相等和离线联系表断言也保留。
- 随后的运行 #115 检查提交 `42fe790f96ea274dd2089ff197d3378d39268f7b`。浏览器 job [完整日志](https://github.com/zhyzx35607/spatial-asset-hub/actions/runs/49358668684/job/151899395168)确认测试尚未启动：`python -m playwright install --with-deps chromium` 在 Ubuntu 26.04 runner 上更新 apt 索引后尝试下载 36.3 MB 系统包（20 个升级、10 个新装），下载字体包耗时过长，六分钟 job 超时取消。这个运行的前端、后端和 BVH 三项均成功，详见[前端](https://github.com/zhyzx35607/spatial-asset-hub/actions/runs/49358668684/job/151899394386)、[后端](https://github.com/zhyzx35607/spatial-asset-hub/actions/runs/49358668684/job/151899394790)及[BVH](https://github.com/zhyzx35607/spatial-asset-hub/actions/runs/49358668684/job/151899394966) job 日志。
- 本次只将浏览器安装命令改为 `python -m playwright install chromium`，避免在六分钟 job 内更新系统包；Playwright Chromium 安装和浏览器回归仍运行。未删减 job、测试步骤、分支触发、失败阻断或 Pages 对全部四项检查的 `needs`。

## 复现命令

从仓库根目录运行；Python 依赖应先按工作流安装。浏览器 job 的关键命令与 `.github/workflows/ci.yml` 一致：

```bash
python -m playwright install chromium
(cd frontend && npm ci)
(cd frontend && env -u GITHUB_ACTIONS npm run build)
SMOKE_SKIP_BUILD=1 TMPDIR="${RUNNER_TEMP:-/tmp}" \
  scripts/smoke_linked_model_comparison.sh "${RUNNER_TEMP:-/tmp}/linked-model-comparison"
```

完整 CI 还按工作流运行以下原有命令，不能用单独的浏览器烟测替代：

```bash
(cd backend && pytest -v)
python -m pytest tests/test_asset_labels.py tests/test_label_sheet.py -q
pip install -r examples/asset_labels/requirements-smoke.txt
python scripts/smoke-asset-labels.py
(cd backend && ruff check --select E9,F63,F7,F82 app tests benchmarks)
(cd backend && python -m benchmarks.dxf_suite --output ../docs/dxf-benchmark-ci.json)
(cd frontend && npm ci && npm run test && npm run build)
(cd spatial_backend/triangle_bvh && python -m compileall -q bvh_core)
(cd spatial_backend/triangle_bvh && python -m unittest discover -s tests -v)
(cd spatial_backend/triangle_bvh && python -m bvh_core verify --seed 55 --triangles 20000 --queries 2000)
```

## 已实跑结果

在本地按 workflow 原命令运行后，浏览器烟测报告 `report.json` 为 `passed`，15 项检查全部通过：真实 API 健康检查、两份上传模型缩略图、两模型恰好选择、联动/独立视角和重置、共享比例、原文件下载字节相等、联系表下载、PNG 字节相等、断网打开且外部请求为零、浏览器错误为零、证据脱敏。完整 smoke 命令如下：

```bash
SMOKE_SKIP_BUILD=1 TMPDIR=/tmp/linked-model-comparison-r3 \
  scripts/smoke_linked_model_comparison.sh /tmp/linked-model-comparison-r3/linked-model-comparison
```

报告路径为 `/tmp/linked-model-comparison-r3/linked-model-comparison/report.json`。该实跑结果仅说明本地回归成功；必须继续核对本次推送 SHA 的 GitHub Actions 结果，才能报告远端 CI 全绿。
