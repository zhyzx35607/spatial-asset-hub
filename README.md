# SpatialAssetHub 空间资产管理平台

SpatialAssetHub 是面向园区与办公空间的资产管理示例应用，提供 CAD 楼层空间台账、资产定位、借还、盘点、审批和可打印的二维码标签。仓库中的园区与设备均为虚构演示数据，可在本地运行，不需要真实资产资料。

## 功能亮点

- 从 ASCII DXF 图纸识别房间，查看楼栋、楼层、房间和设备信息，并比较图纸版本。
- 按空间与属性筛选资产，查看楼层平面图；离线资产地图示例支持导入 GeoJSON、筛选和导出清单。
- 管理资产借还、到期状态、房间盘点、空间审批、定额规划、折旧和维修 SLA。
- 在资产详情登记借用人、经办人、预计归还日期和备注，归还时完成登记；资产借用看板可按借用人、到期日和状态查找记录，并导出 CSV。
- 在资产列表按房间筛选并勾选多项资产，生成 A4 网格页或单张标签。预览会按所选顺序显示资产名称、编号和二维码；扫码打开应用现有资产详情链接。
- 标签内容不包含序列号、借用人等私人字段。二维码只保存应用地址和资产记录 ID；打开链接时沿用目标应用正常的登录与访问控制。

## 安装与运行

需要 Python 3.12、Node.js 22 和 npm。使用 Docker Compose 可一次启动前后端：

```bash
docker compose up --build
```

浏览器访问 <http://localhost:8000>。SQLite 数据保存在 Compose 数据卷中。停止服务使用 `docker compose down`。

也可以分别启动后端和前端进行开发：

```bash
# 终端一：后端 API
cd backend
dev_venv="${TMPDIR:-/tmp}/venv/spatial-asset-hub"
python3 -m venv "$dev_venv"
source "$dev_venv/bin/activate"
pip install -r requirements.txt
uvicorn app.main:app --reload

# 终端二：前端开发服务器
cd frontend
npm ci
npm run dev
```

前端开发服务器默认使用本地 API 配置。若前后端不在同一主机，可通过 `VITE_API_BASE_URL` 配置 API 地址；标签二维码默认使用当前应用地址，也可在打印预览中调整基础地址。API 文档位于 <http://localhost:8000/docs>。

## 资产借用与归还

在应用中打开“资产借还与到期”，按资产编号搜索或选择房间，再打开资产详情登记借用人、经办人、预计归还日期和备注。资产当前已借出时，详情会显示现有借用信息；先登记归还，才能开始下一次借用。归还登记完成后，当前借用状态清空，借用历史仍保留。

扫描资产已有二维码会打开原有 `/assets/{资产编号}` 详情页，可查看当前借用人、归还日期和借用记录入口。二维码链接格式保持不变。借用看板支持按借用人搜索，并按到期日和状态查看清单；可导出当前借用 CSV 留档。

本地端到端冒烟步骤见 [`docs/asset-loans-smoke.md`](docs/asset-loans-smoke.md)。

## 打印资产二维码标签

在“资产借还与到期”资产清单中选择房间并勾选设备，然后打开批量标签预览；也可以从资产详情打开单张标签。选择 A4 标签网格或单张标签版式，在预览中检查分页和内容，再通过浏览器打印对话框保存为 PDF 或发送到打印机。标签尺寸和名称、编号显示方式可在预览设置中调整。A4 标签纸打印前请按纸张模板核对网格尺寸、页边距和缩放比例。

演示数据使用 A105、A102、A201 等虚构房间，不会创建盘点记录、借还记录或修改资产目录。扫描链接仅带有资产记录 ID，不会把借用人、序列号等私人资料编码到二维码中。二维码目标是所配置的应用地址；手机必须能够访问该地址，正常登录和访问权限仍由应用处理。

开发者可按 [`examples/asset_labels/README.md`](examples/asset_labels/README.md) 启动隔离的演示实例，并使用真实二维码解码工具检查生成的 PDF。

## 主要模块

### 空间与图纸

纯 Python ASCII DXF 解析器支持闭合多段线、圆弧采样、块插入、绘图单位识别，以及门窗和消防通道元数据提取。图纸差异分析空间重叠、标签变更、房间拆分和合并。CAD 坐标按提供的比例换算为米。

### 资产与流程

空间台账支持批量导入导出、资产定位、借还和到期视图。房间盘点会保存清单快照和差异，不改动资产目录分配。审批流程支持草稿、权限校验和版本冲突检查。折旧报表支持直线法、双倍余额递减法和年数总和法，可按年或月导出 JSON、CSV 与可打印报表。

### 规划与演示

定额规划按部门人数、标准和公共辅房补贴计算空间额度，优化时优先减少搬迁，再减少楼层分散。静态离线沙盒可在没有 API 时演示图纸解析、房间分配和审批状态变化；LLM 适配器为可选配置。

## 检查与测试

运行与 GitHub Actions 一致的前后端检查：

```bash
(cd backend && pytest -v && ruff check --select E9,F63,F7,F82 app tests benchmarks)
(cd frontend && npm ci && npm run test && npm run build)
```

DXF 基准套件可独立运行：

```bash
cd backend
python -m benchmarks.dxf_suite --output ../docs/dxf-benchmark.json
```

基准输入由仓库提供的合成图纸构成，不含真实场地资料。资产标签 PDF 的端到端演示与二维码解码步骤见 [`examples/asset_labels/README.md`](examples/asset_labels/README.md)。

## 静态演示部署

CI 可将纯前端离线沙盒发布到 GitHub Pages。首次部署时，仓库管理员需要在 **Settings → Pages → Build and deployment → Source** 选择 **GitHub Actions**，再重新运行 `main` 分支工作流。公开演示地址为 <https://zhyzx35607.github.io/spatial-asset-hub/>；该静态版本不连接私有后端。
