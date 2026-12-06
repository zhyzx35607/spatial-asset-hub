# SpatialAssetHub 空间资产中枢

SpatialAssetHub 是面向园区和办公场所的空间与资产管理示例应用。它把楼宇、楼层、房间、设备台账和现场盘点放在同一套服务中；示例园区及设备数据均为虚构数据。

## 功能亮点

- **空间与图纸**：浏览园区、楼宇、楼层和房间；导入 ASCII DXF 平面图，查看解析后的房间面积、边界及版本差异，并按资产编号定位楼层图纸。
- **配额与审批**：按部门核算空间配额，生成可复现的房间配置方案；以版本校验管理空间调整申请及审批记录。
- **设备生命周期**：查询设备和所在房间，办理借出、归还和到期跟踪，打印设备二维码标签，查看折旧、利用率及维修时效报表。
- **按房间盘点**：从房间或楼层建立盘点，保存当时的应有设备清单；搜索资产编号并记录找到、未找到或位置不符。可从资产详情二维码页把设备加入当前盘点，刷新后继续处理，并筛选盘点状态、查看差异和导出 CSV。盘点记录不会自动修改设备原归属。
- **离线空间资产清单**：导入 GeoJSON，在本地地图上搜索、圈选和导出资产，无需地图瓦片服务。
- **资产标签**：为现有设备详情生成二维码标签，二维码仍指向设备详情页，可从该页进入盘点。

## 一键运行

需要 Docker Compose。克隆仓库后在根目录运行：

```bash
docker compose up --build
```

打开 <http://localhost:8000> 使用应用，打开 <http://localhost:8000/docs> 查看 API 文档。示例数据库会在首次启动时初始化，并保存在 Compose 数据卷中。停止服务：

```bash
docker compose down
```

## 本地开发

需要 Python 3.12 和 Node.js 22。分别在两个终端启动后端和前端：

```bash
cd backend
pip install -r requirements.txt
uvicorn app.main:app --reload
```

```bash
cd frontend
npm ci
npm run dev
```

后端默认监听 `http://localhost:8000`；前端开发服务器会代理 API 请求。可通过 `SPATIAL_HUB_DB_PATH` 指定 SQLite 数据库路径。未指定时，数据库写入 `backend/spatial_asset_hub.db`。

## 房间资产盘点示例

应用启动并完成示例数据初始化后，运行端到端烟测。它会创建 A105 盘点，记录一项找到和一项未找到，重新读取盘点后再从真实资产详情页把 A102 设备加入为位置不符，检查差异 CSV、统计和设备原归属：

```bash
python3 scripts/smoke_room_inventory.py
```

也可指定正在运行的服务地址：

```bash
python3 scripts/smoke_room_inventory.py --base-url http://localhost:8000
```

烟测使用的两个房间是 A105 和 A102。A105 有两项应有设备，A102 有一项用于验证跨房间位置差异；所有盘点结果均只写入盘点记录，不改变设备台账。

## 代码检查

后端测试、关键 Python 诊断和 DXF 基准检查：

```bash
cd backend
pytest -v
ruff check --select E9,F63,F7,F82 app tests benchmarks
python3 -m benchmarks.dxf_suite --output ../docs/dxf-benchmark.json
```

前端测试与生产构建：

```bash
cd frontend
npm ci
npm run test
npm run build
```

GitHub Actions 会在推送和拉取请求时运行上述后端与前端检查，也会验证三角形 BVH 查询实现。合并至 `main` 后，CI 会构建并发布前端离线演示。

## 系统结构

```mermaid
flowchart LR
  CAD[DXF 图纸] --> Parser[几何解析]
  Parser --> Ledger[SQLite 空间与设备台账]
  Ledger --> Quota[配额分析]
  Quota --> Planner[空间配置]
  Planner --> Approval[版本校验与审批]
  Ledger --> Inventory[现场资产盘点]
  Ledger --> Lifecycle[借还、折旧与报表]
  Browser[Vue 浏览器应用] <--> API[FastAPI]
  API --> Ledger
```

## 规划与图纸

部门空间定额按 `编制人数 × 人均标准 + 公共空间补贴` 计算。规划器为可调配房间生成确定性方案，优先减少搬迁，再减少楼层分散；公共空间和受保护房间保持固定。空间调整申请使用版本号校验，避免审批覆盖后续修改。

DXF 解析器支持闭合多段线、圆弧采样、块插入、图纸单位识别，以及隐藏和忽略图层处理。图纸差异按房间标签和多边形重叠关系比较，可识别面积变化、房间合并与拆分。合成基准包含 30 个图纸样例；运行 `python3 -m benchmarks.dxf_suite --output ../docs/dxf-benchmark.json` 可重新生成结果，详见 [DXF 基准说明](docs/dxf-benchmark.md)。

## 设备与空间数据

设备借还视图可按设备或借用人搜索，筛选可借、借出、逾期和即将到期记录，并记录借用人、归还日期、交接备注和借还历史。借用中的记录可导出为 CSV，借还数据保存在 SQLite 中。演示系统没有员工目录，借用人由经办人填写。设备折旧支持直线法、双倍余额递减法和年数总和法，可生成年度或月度台账。利用率快照在服务启动和空间台账变化后记录；维修 SLA 报表依据工单提交时间统计。

离线资产清单位于“空间资产地图与清单”。可加载 `frontend/src/data/demo-assets.geojson` 或导入 GeoJSON FeatureCollection，按属性搜索、在地图上圈选并将所选记录导出为 GeoJSON 或 CSV。

设备详情可生成 50 × 30 毫米标签或 A4/Letter 标签纸，设置应用基础 URL、预览打印版式并选择起始标签位置。二维码打开既有 `/assets/{资产编号}` 详情页，盘点时可从该页加入当前盘点，无需另行打印专用盘点码。

资产详情也可从空间图纸定位器打开，按资产编号或名称查询目录设备并查看其所在楼层；该操作不会修改设备归属。

设备借还持久化烟测使用独立数据库。先启动后端，再分别运行借出和归还阶段：

```bash
mkdir -p .tmp
cd backend
SPATIAL_HUB_DB_PATH=../.tmp/equipment-checkout.db uvicorn app.main:app
```

```bash
python3 scripts/smoke-equipment-checkout.py --base-url http://127.0.0.1:8000 --phase checkout --state-file .tmp/equipment-checkout-smoke.json
```

重启后端并使用同一数据库后运行：

```bash
python3 scripts/smoke-equipment-checkout.py --base-url http://127.0.0.1:8000 --phase return --state-file .tmp/equipment-checkout-smoke.json
```

仓库还保留较早的房间资产核查示例，详见 [`examples/room_audit/README.md`](examples/room_audit/README.md)。按房间或楼层建立、恢复并导出差异的盘点流程见上方“房间资产盘点示例”。

## 在线文档演示

仓库配置了 GitHub Pages 离线演示工作流。首次启用时，仓库管理员需在 **Settings → Pages → Build and deployment → Source** 选择 **GitHub Actions**，再从 Actions 页面重新运行 `main` 工作流。演示支持浏览器端 DXF 解析、图纸版本差异、房间配置计划和审批流程；在线静态演示不连接后端数据库。
