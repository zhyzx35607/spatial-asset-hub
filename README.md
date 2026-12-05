# SpatialAssetHub v2.0

A campus spatial digital-twin sandbox for CAD-derived room ledgers, deterministic quota planning, asset depreciation and approval workflows. The sample campus is fictional.

## Run locally

- Backend: `cd backend && pip install -r requirements.txt && uvicorn app.main:app --reload`
- Frontend: `cd frontend && npm ci && npm run dev`
- Single-container deployment: `docker compose up --build`

FastAPI serves the built frontend and API on port 8000. SQLite data persists in the Compose volume. OpenAPI examples are available at `/docs`.

## Architecture

```mermaid
flowchart LR
  CAD[ASCII DXF revisions] --> Parser[Pure Python geometry parser]
  Parser --> Ledger[SQLite spatial ledger]
  Ledger --> Quota[Quota analysis]
  Quota --> Optimizer[Deterministic MILP allocation]
  Optimizer --> Drafts[Version-checked draft approvals]
  Ledger --> Assets[Depreciation and SLA analytics]
  Browser[Vue offline or live workspace] <--> API[FastAPI]
  API --> Ledger
```

## Planning model

For department `d`, the hard quota is `q_d = headcount_d × rate_d + allowance_d`. Allocation variables `x(r,d)` are binary, each movable room is assigned once, and each department's assigned area must not exceed `q_d`. The MILP uses lexicographic weights to minimize moved rooms before floor fragmentation. Public meeting spaces and protected room IDs remain fixed. The offline browser solver uses deterministic depth-first branch-and-bound for reproducible small-demo scenarios.

## CAD and lifecycle

The ASCII DXF parser expands closed polylines, sampled circles/arcs and block inserts, honors hidden and ignored layers, reads drawing units and returns door/window/egress features. Diff reports compare polygon overlap and label identity, including multi-room merges and splits. CAD measurements use the supplied scale to meter, independent of the reported source unit.

Depreciation supports straight-line, double-declining balance and sum-of-years-digits schedules in annual and monthly periods. Export JSON, CSV, or a printable HTML report from `/api/reports/depreciation.{format}`. Utilization snapshots are recorded on service startup and room ledger changes. Maintenance SLA reporting uses the configured request window.

## Benchmark evidence

Run `cd backend && python -m benchmarks.dxf_suite --output ../docs/dxf-benchmark.json` to generate 30 deterministic concave, L/U corridor, nested-noise, rotated-room and multi-layer fixtures. The checked-in run records 210 matched labels, a maximum error below 0.0001 m², and meter unit detection. The CI workflow reruns the generator. See [per-fixture results](docs/dxf-benchmark.md).

## Static demo

Before the first deployment, a repository administrator must set **Settings → Pages → Build and deployment → Source** to **GitHub Actions**. After saving, rerun CI on `main` from the Actions tab. The GitHub Actions workflow publishes the frontend-only sandbox to GitHub Pages at `https://zhyzx35607.github.io/spatial-asset-hub/`. It supports browser DXF parsing, multi-revision diff, room allocation planning and demo workflow transitions without a running API. The LLM adapter remains optional and is enabled only with runtime configuration.

## Asset map shortlist

Open **空间资产地图与清单** in the app and load the included `frontend/src/data/demo-assets.geojson` sample, or import a GeoJSON FeatureCollection of point and polygon assets. Search a property, draw a rectangle on the offline map, and add matching records to the shortlist. Each result opens its imported properties, while the shortlist exports selected records as GeoJSON and a compact CSV index. No map tile service is required.

## Equipment checkout

The **资产借还与到期** view uses the existing equipment catalog, including workstations, cameras, tablets, and other shared items. Search by asset details or borrower, filter available, checked-out, overdue, and due-soon equipment, then check items out with a due date and handover notes or record their return. Asset records show their current borrower and link to checkout history; active loans export as CSV. Borrower names are entered directly because this demo has no staff directory.

To verify persistence across a restart, run the API against an isolated development database, then run the checkout phase, restart the API with the same database, and run the return phase:

```bash
mkdir -p .tmp
cd backend
SPATIAL_HUB_DB_PATH=../.tmp/equipment-checkout.db python -m uvicorn app.main:app
```

In a second terminal from the repository root:

```bash
python3 scripts/smoke-equipment-checkout.py --base-url http://127.0.0.1:8000 --phase checkout --state-file .tmp/equipment-checkout-smoke.json
```

Restart the API with the same database, then run:

```bash
python3 scripts/smoke-equipment-checkout.py --base-url http://127.0.0.1:8000 --phase return --state-file .tmp/equipment-checkout-smoke.json
```

## Room asset audits

Open **Room audit** to start or resume a checklist for a room. The audit snapshots the room’s assigned equipment, lets staff search the catalog or enter an exact asset ID, and saves Found, Not found, Unexpected, and brief observation records without changing catalog assignments. A completed audit links to catalog records and exports a discrepancy CSV. The seeded example uses A105 and includes the focused API and 390 × 844 browser smoke in [`examples/room_audit/README.md`](examples/room_audit/README.md).

## Asset QR labels

Select equipment from the **Equipment checkout** catalog or open an equipment detail to print a label. Choose a 50 × 30 mm label or an A4/Letter sheet, configure the application base URL, preview the sheet, and select its first label position. The QR opens the existing mobile-friendly `/assets/{asset_id}` detail page, and each label prints the equipment name and readable asset ID. The seeded EQ-A105-001, EQ-A105-002, and EQ-A102-001 example and PDF/QR decoder smoke are in [`examples/asset_labels/README.md`](examples/asset_labels/README.md).

## 本地运行与部署

- 后端：`cd backend && pip install -r requirements.txt && uvicorn app.main:app --reload`
- 前端：`cd frontend && npm ci && npm run dev`
- 单容器部署：`docker compose up --build`

FastAPI 在 8000 端口同时提供 API 与构建后的前端静态资源。SQLite 数据保存在 Compose 数据卷中。OpenAPI 示例位于 `/docs`。

## 系统架构

```mermaid
flowchart LR
  CAD[ASCII DXF revisions] --> Parser[Pure Python geometry parser]
  Parser --> Ledger[SQLite spatial ledger]
  Ledger --> Quota[Quota analysis]
  Quota --> Optimizer[Deterministic MILP allocation]
  Optimizer --> Drafts[Version-checked draft approvals]
  Ledger --> Assets[Depreciation and SLA analytics]
  Browser[Vue offline or live workspace] <--> API[FastAPI]
  API --> Ledger
```

## 规划模型

部门定额为 `q_d = 编制人数_d × 人均标准_d + 公共辅房补贴_d`。二元分配变量 `x(r,d)` 保证每个可调配房间至多分配一次，且部门空间面积不超过定额。MILP 通过词典序权重先减少搬迁房间数，再减少楼层分散程度。公共会议空间和受保护房间保持不变。离线浏览器规划器使用确定性分支定界求解演示规模问题。

## CAD 与资产生命周期

ASCII DXF 解析器展开闭合多段线、圆/圆弧离散采样和块插入，支持隐藏/忽略图层、图纸单位识别，并提取门窗/消防通道元数据。差异报告基于多边形 IoU 识别面积、标签变化和合并/拆分关系。CAD 坐标按提供的米制比例换算，报告源图单位。

折旧提供直线法、双倍余额递减法和年数总和法，支持年度/月度台账。通过 `/api/reports/depreciation.{format}` 导出 JSON、CSV 或可打印 HTML。利用率快照在服务启动和房间台账变更后记录，维修 SLA 基于工单提交时间计算。

## DXF 压测结果

运行 `cd backend && python -m benchmarks.dxf_suite --output ../docs/dxf-benchmark.json` 生成 30 套确定性凹形、L/U 型走廊、内嵌噪声、旋转房间、多图层 DXF 夹具。当前结果为 210 个标签全部匹配，面积误差低于 `1e-4 ㎡`，并正确检测米制单位。CI 会重新运行基准生成器。

## 静态离线沙盒

首次部署前，仓库管理员须将 **Settings → Pages → Build and deployment → Source** 设置为 **GitHub Actions**，然后在 Actions 页重新运行 `main` 的 CI。GitHub Actions 将纯前端沙盒发布至 GitHub Pages，地址为 `https://zhyzx35607.github.io/spatial-asset-hub/`。无后端时可在浏览器解析 DXF、对比图纸版本、规划房间分配并演示审批状态流转。LLM 适配器为可选功能，仅在运行环境配置后启用。

## 空间资产地图清单

在应用中打开“空间资产地图与清单”，加载 `frontend/src/data/demo-assets.geojson` 示例，或导入点和面资产的 GeoJSON FeatureCollection。可按属性搜索、在离线地图上拖动绘制矩形并将匹配记录加入清单。结果卡片展示导入记录的属性，清单可导出所选记录的 GeoJSON 和精简 CSV 索引，无需在线地图瓦片服务。

## 设备借还

“资产借还与到期”使用现有设备目录中的工作站、相机、平板等共享设备。可按设备信息或借用人搜索，筛选可借用、借出中、逾期和即将到期的设备，并记录借用人、归还日期与交接备注，或办理归还。设备详情会显示当前借用人并链接到借用历史，当前借用记录可导出为 CSV。由于演示系统没有员工目录，借用人姓名由经办人填写。

如需验证重启后的数据持久性，请使用独立开发数据库运行 API，先运行借出阶段，再用同一个数据库重启 API 后运行归还阶段。启动命令如下：

```bash
mkdir -p .tmp
cd backend
SPATIAL_HUB_DB_PATH=../.tmp/equipment-checkout.db python -m uvicorn app.main:app
```

在仓库根目录的另一个终端运行：

```bash
python3 scripts/smoke-equipment-checkout.py --base-url http://127.0.0.1:8000 --phase checkout --state-file .tmp/equipment-checkout-smoke.json
```

重启 API 后再运行：

```bash
python3 scripts/smoke-equipment-checkout.py --base-url http://127.0.0.1:8000 --phase return --state-file .tmp/equipment-checkout-smoke.json
```

## 房间资产盘点

打开 **Room audit**，即可为房间创建或续做盘点清单。清单读取该房间已分配的设备，支持目录搜索或精确资产编号查询，并保存 Found、Not found、Unexpected 结果和简短观察记录，不会改动资产目录分配。完成后可打开资产目录详情并导出差异 CSV。示例使用 A105 房间，并在 [`examples/room_audit/README.md`](examples/room_audit/README.md) 提供 API 检查与 390 × 844 浏览器烟测步骤。

## 资产二维码标签

在 **Equipment checkout** 设备目录中选择设备，或打开设备详情，即可打印标签。可选择 50 × 30 毫米小标签或 A4/Letter 标签纸，配置应用基础 URL、预览版式并设置起始标签位置。二维码会打开现有移动友好的 `/assets/{asset_id}` 详情页，标签上会打印设备名称和可读资产编号。EQ-A105-001、EQ-A105-002、EQ-A102-001 示例和 PDF/二维码解码烟测位于 [`examples/asset_labels/README.md`](examples/asset_labels/README.md)。
