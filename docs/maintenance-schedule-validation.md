# 保养计划验收记录

验证日期：2026-12-12

## HTTP 端到端烟测

在隔离 SQLite 数据库上启动真实 FastAPI HTTP 服务，并使用仓库种子目录中的既有演示资产 `EQ-STK-101-005`（空间 `STK-101`，设备类别“投影仪”）执行 `scripts/smoke_maintenance_schedule.py`。种子资产是虚构演示数据，并非生产或客户资产；烟测不访问、不修改生产数据。

烟测通过登录和 Cookie 校验后，创建逾期及未来保养计划，分别按空间、设备类别和到期状态筛选；完成逾期计划并检查完成历史和周期续排；最后验证筛选后的 CSV 导出包含目标资产和计划。隔离数据库为 `/tmp/maintenance-schedule-smoke-round2-final.sqlite`，计划备注和完成说明包含唯一标识 `maintenance-calendar-smoke-19af08b212`，可用于定位本次记录。2026-12-12 本地运行输出：

```text
维护日历 HTTP 冒烟验证通过：登录、已有资产、逾期/未来筛选、维护完成与历史、周期续排及 CSV 导出均已核验。
资产：EQ-STK-101-005 （STK-101，投影仪）。
烟测标识：maintenance-calendar-smoke-19af08b212。
计划：逾期 #1 (2026-12-11)；未来 #2 (2027-01-11)；续排 #3 (2026-12-29)；筛选导出 2 行。
```

复跑前先按 `README.md` 的本地开发说明启动带演示种子数据的后端，并配置仅用于本地演示的登录账号；烟测账号通过环境变量提供，不应写入记录或提交：

```sh
export BASE_URL=http://127.0.0.1:8000
read -r -p '烟测账号: ' SPATIAL_HUB_SMOKE_USERNAME
read -s -p '烟测密码: ' SPATIAL_HUB_SMOKE_PASSWORD; echo
export SPATIAL_HUB_SMOKE_USERNAME SPATIAL_HUB_SMOKE_PASSWORD
python3 scripts/smoke_maintenance_schedule.py --base-url "$BASE_URL"
unset SPATIAL_HUB_SMOKE_USERNAME SPATIAL_HUB_SMOKE_PASSWORD
```

## 网页帮助

`frontend/src/components/MaintenanceCalendar.vue` 已增加可展开的简体中文帮助，说明新建计划、组合筛选、完成与周期续排、导出清单。`frontend/tests/maintenanceCalendar.spec.ts` 覆盖帮助文案和 CSV 导出入口。

## CI 核验

### 与主分支差异及门禁

以 `origin/main`（`43a1f12`）为基线核对，功能分支仅改动 11 个文件：维护计划 API、前端日历、说明文档和烟测脚本；新增后端维护计划测试 281 行、前端测试 38 行，没有删除既有测试。`.github/workflows/ci.yml` 与主分支一致，三个既有任务、运行命令、6 分钟超时及部署条件均未删减或放宽：后端 pytest/资产标签测试与 PDF/QR 烟测/Ruff/DXF benchmark、前端 Vitest/typecheck/build、Triangle BVH compileall/unittest/verify 均保留。

工作流 `.github/workflows/ci.yml` 对推送到 `main` 和目标分支为 `main` 的 `pull_request` 启动后端、前端及 Triangle BVH 三个检查任务；Pages 部署仅在启用仓库变量后的 `main` 推送运行。按该工作流列出的命令在本地逐项执行，三组任务均通过，记录到的总耗时均少于 6 分钟：

| 工作流任务 | 本地结果 | 耗时 |
| --- | --- | ---: |
| Backend FastAPI & DXF Engine Tests：依赖安装、pytest、资产标签测试及 PDF/QR 冒烟、Ruff、DXF benchmark | 通过；主后端套件 170 项、资产标签测试 9 项通过，PDF/QR 与 DXF benchmark 成功 | 182 秒 |
| Frontend Vue 3 Typecheck, Vitest & Build：`npm ci`、`npm run test`、`npm run build` | 通过；Vitest 52 项通过，类型检查和生产构建成功 | 95 秒 |
| Triangle BVH Query Backend：compileall、unittest、指定 verify 命令 | 通过；6 项行为测试、20,000 三角形/2,000 查询验证成功 | 30 秒 |

远端 PR 检查也已核验：PR #6（目标分支 `main`）在提交 `192f8748d664d631d4e4f42d52afa972fabb1a31` 上触发 GitHub Actions run `49009447609`，工作流由 `pull_request` 事件启动。`Backend FastAPI & DXF Engine Tests`、`Frontend Vue 3 Typecheck, Vitest & Build`、`Triangle BVH Query Backend` 均为 `success`（3/3 全绿）；各任务配置的超时均为 6 分钟。Pages 部署因只允许 `main` 推送而在 PR 上跳过，符合工作流条件，不属于失败检查。

以上远端状态对应提交 `192f874`。本次验收记录更新会产生新提交并触发另一轮 PR 检查；应在合并前确认新提交的三个检查也全部完成并成功。

## 脱敏与密钥检查

仓库验收文档引用的脱敏脚本 `$GOAL_CARDS_DIR/scripts/desensitize_check.py` 在当前环境不可运行：`GOAL_CARDS_DIR` 未设置，且在可访问的 `/data`、`/root` 路径下未找到该脚本。提交前另用 Gitleaks 扫描提交内容；该检查不能替代缺失的项目脱敏脚本。
