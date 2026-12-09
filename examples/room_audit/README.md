# 房间资产盘点样例

演示房间为 **STK-101**，预期清单包含 `EQ-STK-101-001` 至 `EQ-STK-101-005` 五件虚构资产。样例把其中三件登记为已找到、一件登记为位置不符（发现位置选已有房间 A102）、一件登记为未找到。盘点状态、发现位置和备注保存在本次记录中，不会改写资产目录的原位置；未找到也不会自动标记为丢失。

## 启动独立演示

在仓库根目录打开两个终端。下面的 API 使用单独的 SQLite 文件，避免覆盖默认开发数据库。

终端一启动 API：

```bash
export TMPDIR="$PWD/.tmp"
mkdir -p "$TMPDIR/venv"
cd backend
dev_venv="$TMPDIR/venv/spatial-asset-hub"
python3 -m venv "$dev_venv"
source "$dev_venv/bin/activate"
pip install -r requirements.txt
SPATIAL_HUB_DB_PATH=../.tmp/room-stocktake-example.db \
  uvicorn app.main:app --host 127.0.0.1 --port 8000
```

终端二启动前端：

```bash
cd frontend
npm ci
npm run dev -- --host 127.0.0.1
```

打开 <http://127.0.0.1:5173>，在房间选择或盘点页面选择 `STK-101` 并创建盘点。使用资产编号搜索并逐件记录状态、发现位置和备注；页面显示已核实与未核实数量。可以先关闭或离开页面，再从进行中的盘点列表重新打开，已保存进度会保留。允许在仍有未核实项时完成盘点，完成后可查看或筛选未核实设备。

CSV 导出包含五件预期资产的完整结果，至少有“资产编号”“应在位置”“盘点状态”“发现位置”“备注”列。已找到、未找到和位置不符都各占一行；未找到状态仅表示此次现场未核实到设备，不会改写资产状态或原位置。

## API 烟测

确认 API 已在运行后，在仓库根目录执行。该脚本使用 `STK-101` 和五件演示资产，检查创建清单、保存并恢复进度、三种登记状态、完成后筛选和 CSV 内容，以及资产目录原位置不变。运行后，独立数据库中会留下盘点记录。

```bash
python3 scripts/smoke_room_inventory.py
```

查看可用参数与帮助：

```bash
python3 scripts/smoke_room_inventory.py --help
```

## 手机尺寸浏览器烟测

浏览器烟测使用 390 × 844 视口，通过实际页面创建和继续盘点，登记三件已找到、一件位置不符、一件未找到，完成后检查数量、状态筛选和五行 CSV 下载。先安装一次 Playwright 与 Chromium：

```bash
cd frontend
npm install --no-save --package-lock=false playwright@1.61.1
PLAYWRIGHT_BROWSERS_PATH="$PWD/.pw-browsers" npx playwright install chromium
cd ..
```

然后在仓库根目录运行：

```bash
PLAYWRIGHT_BROWSERS_PATH="$PWD/frontend/.pw-browsers" \
  node scripts/smoke-room-stocktake.mjs --base-url http://127.0.0.1:5173
```

运行 `--help` 可查看 `--base-url`、`--chromium` 和对应的环境变量。

```bash
node scripts/smoke-room-stocktake.mjs --help
```

## 代码检查

以下命令与仓库 CI 的后端、前端检查一致：

```bash
(cd backend && pytest -v && ruff check --select E9,F63,F7,F82 app tests benchmarks)
(cd frontend && npm ci && npm run test && npm run build)
```

停止 API 后，可删除 `.tmp/room-stocktake-example.db` 清理这份演示数据。
