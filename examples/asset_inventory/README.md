# 资产清单 CSV 示例

`asset_inventory.csv` 是资产清单导出的虚构展示数据，用于查看列顺序、UTF-8 BOM 和 CRLF 行结束符。五行覆盖可预览模型、已有模型但没有三角形数据、没有模型和中文资产名称。文件中的数字与模型文件名用于展示 CSV 结构，应用不会读取此文件，也不需要手动导入。

应用首次启动时会使用仓库内的 seed 数据创建 A105、A102 和 STK-101 房间及演示资产。房间 `STK-101` 包含 `EQ-STK-101-001` 至 `EQ-STK-101-005` 五件设备，导出页面会读取当前数据库中的模型记录。种子数据不会自动为这些设备创建模型，因而示例文件不会与某次运行的数据库导出结果完全相同。

## 启动应用

在仓库根目录打开两个终端。第一个终端创建虚拟环境并启动后端：

```bash
export SPATIAL_HUB_VENV="${TMPDIR:-/tmp}/venv/spatial-asset-hub-inventory"
mkdir -p "$(dirname "$SPATIAL_HUB_VENV")"
python3 -m venv "$SPATIAL_HUB_VENV"
source "$SPATIAL_HUB_VENV/bin/activate"
python -m pip install -r backend/requirements.txt
export SPATIAL_HUB_SESSION_SECRET="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
export SPATIAL_HUB_AUTH_USERS_JSON='{"demo-admin":{"password":"demo-admin-pass-local-only","role":"admin"},"demo-user1":{"password":"demo-user1-pass-local-only","role":"requester"}}'
export SPATIAL_HUB_COOKIE_SECURE=false
uvicorn app.main:app --app-dir backend --reload --host 0.0.0.0 --port 8000
```

第二个终端启动前端：

```bash
cd frontend
npm ci
npm run dev -- --host 0.0.0.0
```

打开 <http://localhost:5173/auth/login?next=/>，登录 `demo-admin` / `demo-admin-pass-local-only`。普通使用者也可以使用 `demo-user1` / `demo-user1-pass-local-only` 登录。进入首页的“房间设备清单”，选择 `STK-101`，按需设置设备状态和标签筛选。点击“导出资产清单 CSV”下载当前可见设备的正式 CSV。导出顺序跟随页面清单，导出操作不需要勾选设备。

## CSV 字段和预览状态

正式下载文件名为 `资产清单.csv`，编码为带 UTF-8 BOM 的 UTF-8，行结束符为 CRLF。六列按以下顺序排列：

| 列 | 内容 |
| --- | --- |
| `资产编号` | 设备的资产编号 |
| `资产名称` | 设备名称 |
| `文件名` | 关联三维模型的原始文件名，没有模型时为空 |
| `文件格式` | 文件扩展名的大写形式，没有模型时为空 |
| `文件大小（字节）` | 关联模型的原始字节数，没有模型时为空 |
| `当前预览状态` | `可预览` 表示三角形数据有值且非零，`不可预览` 表示已有模型但没有三角形数据，`无模型` 表示没有关联模型 |

模型字段来自资产当前关联的模型记录。页面的房间、设备状态和标签筛选会决定导出行，空筛选结果不会扩大导出范围。

## API 调用

登录会话建立后，可以直接调用 `POST /api/assets/inventory/export.csv`。`asset_ids` 数组最多包含 1000 个编号，服务端会去重并保留首次出现的顺序。未知编号不会生成数据行，空数组仍返回 CSV 表头。

```bash
curl -X POST 'http://localhost:8000/api/assets/inventory/export.csv' \
  -H 'Content-Type: application/json' \
  -d '{"asset_ids":["EQ-STK-101-001","EQ-STK-101-002","EQ-STK-101-003"]}' \
  -o '资产清单.csv'
```

## 自动验证

后端和前端依赖安装完成后，从仓库根目录运行接口与真实浏览器烟测：

```bash
python scripts/smoke_asset_inventory_export.py
```

脚本会在临时 SQLite 数据库中创建带模型和无模型的合成资产，检查 CSV 的字段、顺序、BOM、CRLF、预览状态和浏览器下载流程。脚本需要已安装 Playwright 和可启动的 Chromium，运行前可以按根目录 README 的命令安装前端依赖并执行 `npm run build`。
