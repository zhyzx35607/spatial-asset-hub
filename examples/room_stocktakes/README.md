# 房间资产盘点样例

演示房间 `STK-101` 位于应用随附的虚构种子数据中，含五件原创样例资产。`rooms.csv` 和 `assets.csv` 分别列出空间与资产资料，内容与后端自动初始化的数据一致。两个 CSV 用于查看和复核样例，不需要手动导入。

## 打开房间查看设备状态

登录后打开“房间设备清单”，选择 `STK-101`，即可查看房间当前分配的五件设备、借用情况、待维护状态和房间汇总。用“全部设备、未借出、借用中、待维护、已逾期、即将到期”筛选设备，点击设备即可打开现有 `/assets/{资产编号}` 详情页。清单使用资产、借用与维护现有数据；房间清单页本身不会创建副本记录。

五件设备为：研发工作站、热成像巡检仪、便携校准平板、网络分析仪和移动投影设备。此处用于查看设备所在房间；下面的“房间盘点”则会另行保存某一次现场核对的快照和结果，两者用途不同。

首次启动的演示数据库还会使用现有借还和维修记录展示设备当前状态：热成像巡检仪 `EQ-STK-101-002` 处于借出中，网络分析仪 `EQ-STK-101-004` 有待处理维修工单。页面汇总应显示房间资产共 5 件、借用中 1 件、待维护 1 件。借用和维修记录由种子数据初始化，不是房间设备清单重复创建；数据库中已有对应记录时，初始化不会再添加同类演示记录。

| 资产编号 | 资产名称 | 示例盘点结果 |
| --- | --- | --- |
| `EQ-STK-101-001` | 研发工作站 | 已找到 |
| `EQ-STK-101-002` | 热成像巡检仪 | 已找到 |
| `EQ-STK-101-003` | 便携校准平板 | 已找到 |
| `EQ-STK-101-004` | 网络分析仪 | 未找到，备注为“现场盘点记录 4” |
| `EQ-STK-101-005` | 移动投影设备 | 位置不符，发现位置为 A102，备注为“现场盘点记录 5” |

样例将前三件登记为已找到，第四件登记为未找到，第五件登记为位置不符。预期清单在创建盘点时保存为快照。离开页面后可从进行中的记录继续；结束盘点后可筛选未核实资产并导出全部预期资产的 CSV。导出的状态、发现位置和备注属于盘点记录，不会改写资产房间归属，也不会把未找到设备标记为丢失。

## 启动隔离演示

在仓库根目录打开两个终端。该示例把 SQLite 数据库放在被忽略的 `.tmp` 目录中，避免覆盖默认开发数据库。后端会在首次启动时自动创建演示房间及五件样例资产。

终端一启动 API：

```bash
export TMPDIR="$PWD/.tmp"
mkdir -p "$TMPDIR/venv"
cd backend
dev_venv="$TMPDIR/venv/spatial-asset-hub-stocktakes"
python3 -m venv "$dev_venv"
source "$dev_venv/bin/activate"
pip install -r requirements.txt
SPATIAL_HUB_DB_PATH=../.tmp/room-stocktakes-example.sqlite3 \
  uvicorn app.main:app --host 127.0.0.1 --port 8000
```

终端二启动前端：

```bash
cd frontend
npm ci
npm run dev -- --host 127.0.0.1
```

打开 <http://127.0.0.1:5173>，进入“房间盘点”，选择 `STK-101` 并创建盘点。可按资产编号搜索，逐件登记状态、发现位置和备注。页面会显示已登记数量和未核实数量。完成本次盘点后，打开结果查看或筛选未核实条目，并下载 CSV。

CSV 包含“是否预期资产”“盘点状态”“盘点范围”“资产编号”“资产名称”“资产类型”“序列号”“预期位置”“发现位置”和“备注”列。首次盘点尚未核实的条目，其导出状态为“待核实”。

## API 烟测

保持上述 API 运行，在仓库根目录另开终端执行。脚本会通过实际 HTTP 接口创建盘点，登记三件已找到、一件未找到和一件位置不符，重新请求明细模拟续盘，完成记录并核对筛选结果、CSV 五行内容和原资产位置未被改写。该脚本会在隔离数据库中留下已完成的盘点记录。

```bash
python3 scripts/smoke_room_inventory.py --base-url http://127.0.0.1:8000
```

查看命令帮助：

```bash
python3 scripts/smoke_room_inventory.py --help
```

## 手机浏览器烟测

保持前后端运行。首次运行时从 `frontend` 目录安装 Playwright 与 Chromium：

```bash
cd frontend
npm install --no-save --package-lock=false playwright@1.61.1
PLAYWRIGHT_BROWSERS_PATH="$PWD/.pw-browsers" npx playwright install chromium
cd ..
```

在仓库根目录执行真实浏览器流程：

```bash
PLAYWRIGHT_BROWSERS_PATH="$PWD/frontend/.pw-browsers" \
  node scripts/smoke-room-stocktake.mjs --base-url http://127.0.0.1:5173
```

浏览器以 390 × 844 手机视口打开应用，登记前三件后离开并关闭页面，再重新进入同一条进行中的盘点，核对保存的备注和汇总。之后登记另外两件，检查已找到 3 件、未找到 1 件、位置不符 1 件、未核实 0 件，筛选各状态并下载、解析五件资产的 CSV。接着再创建第二条盘点，只登记两件后结束，确认页面显示三件未核实资产及其预期位置，并核对导出 CSV 仍包含五件资产和“待核实”状态。脚本会在隔离数据库中留下这两条已完成记录。可通过 `node scripts/smoke-room-stocktake.mjs --help` 查看 `--base-url`、`--chromium` 和对应环境变量。

## 代码检查

下面命令与仓库 GitHub Actions 后端和前端检查一致：

```bash
(cd backend && pytest -v && ruff check --select E9,F63,F7,F82 app tests benchmarks)
(cd frontend && npm ci && npm run test && npm run build)
```

停止服务后，示例数据库位于 `.tmp/room-stocktakes-example.sqlite3`，可按需删除。
