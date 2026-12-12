# 资产二维码标签端到端演示

本示例使用仓库初始化的虚构房间 A105 和 STK-101。`example-selection.json` 记录了 A105 的 1 台设备和 STK-101 的 5 台设备中的 2 台，并从 A4 第 26 格开始打印。二维码沿用 `/assets/{资产编号}` 资产详情链接。

## 启动演示应用

在仓库根目录打开两个终端。先在第一个终端创建放在临时目录中的 Python 环境并安装依赖，然后使用独立 SQLite 文件启动 API：

```bash
export TMPDIR="${TMPDIR:-/tmp}"
mkdir -p "$TMPDIR/venv/spatial-asset-labels"
label_venv="$TMPDIR/venv/spatial-asset-labels"
python3 -m venv "$label_venv"
source "$label_venv/bin/activate"
python -m pip install -r backend/requirements.txt -r examples/asset_labels/requirements-smoke.txt
cd backend
export SPATIAL_HUB_SESSION_SECRET="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
export SPATIAL_HUB_AUTH_USERS_JSON='{"demo-admin":{"password":"demo-pass-local-only","role":"admin"}}'
export SPATIAL_HUB_COOKIE_SECURE=false
SPATIAL_HUB_DB_PATH="$TMPDIR/asset-labels-example.db" uvicorn app.main:app --host 127.0.0.1 --port 8000
```

该命令每次启动时生成随机本地会话密钥；`COOKIE_SECURE=false` 仅用于本机 HTTP 演示。登录账号为 `demo-admin` / `demo-pass-local-only`。

第二个终端启动前端开发服务器（首次运行时安装前端依赖）：

```bash
cd frontend
npm ci
npm run dev -- --host 127.0.0.1
```

打开 <http://127.0.0.1:5173>，登录 `demo-admin` / `demo-pass-local-only`，进入“资产借还与到期”。选择 A105 并勾选 `EQ-A105-001`（Edge AI Workstation），再切换到 STK-101 并勾选 `EQ-STK-101-002`（热成像巡检仪）和 `EQ-STK-101-004`（网络分析仪）。网络分析仪带有待处理维修工单。切换房间时会保留已选资产，页面应显示“已勾选 3 台”。

点击“打印所选标签”，选择 A4 网格并保留默认标签尺寸 63.5 × 29.7 毫米，将“首张标签位置”设为 26。默认每页有 27 格，前两张标签位于第 1 页第 26、27 格，第三张标签位于第 2 页第 1 格。点击“下一页”检查第三张标签的名称、编号和二维码。也可从单台资产详情打开标签打印，调整标签宽高及名称、编号的显示。单张标签默认尺寸为 50 × 30 毫米，名称最多排两行并在文字区域裁切。

点击“下载 PDF”导出两页文件，或选择“浏览器打印 / 另存为 PDF”，在浏览器对话框选择 A4 纸、100% 缩放并关闭页眉页脚。打印前按实际标签纸模板核对尺寸、间距和页边距。

应用访问地址必须能由扫描设备访问。本机演示使用 `http://127.0.0.1:5173`，此地址只适用于运行浏览器的电脑。同网段手机测试时，使用 `npm run dev -- --host 0.0.0.0` 启动前端，并在预览中填写开发电脑的局域网地址。二维码只携带该应用地址和资产编号，沿用 `/assets/{资产编号}` 详情路径；标签不包含序列号、借用人等私人字段。未登录时会进入现有登录页，登录后返回对应设备详情。生产环境应使用 HTTPS 和 Secure Cookie，并配置真实账号及专用会话密钥。

## 生成 PDF 并解码二维码

另开终端，在仓库根目录激活上述 Python 环境并运行端到端冒烟测试。脚本会用临时数据库启动 FastAPI 应用。

```bash
source "${TMPDIR:-/tmp}/venv/spatial-asset-labels/bin/activate"
python scripts/smoke-asset-labels.py
```

脚本读取 A105 和 STK-101 的演示资产，在 API 中预览并导出 A4、Letter 与单张标签 PDF。它使用 `pypdfium2` 检查页数和纸张尺寸，通过 `zxing-cpp` 读取标签并核对格位，再逐个访问二维码链接和对应 API 记录。默认 A4 示例应有两页，首张标签位于第 26 格。单张标签 PDF 应有 3 页。运行结束应看到 `PASS`，三条二维码应解码为各自资产的 `/assets/{资产编号}` 地址。

以下命令使用正在运行的演示前后端，将 A4 PDF 保存到临时目录。`--asset-ids` 指定排版顺序，`--application-base-url` 指定二维码中的应用地址。

```bash
SPATIAL_HUB_SMOKE_USERNAME=demo-admin \
SPATIAL_HUB_SMOKE_PASSWORD=demo-pass-local-only \
python scripts/smoke-asset-labels.py \
  --api-url http://127.0.0.1:8000 \
  --asset-ids EQ-A105-001,EQ-STK-101-002,EQ-STK-101-004 \
  --application-base-url http://127.0.0.1:5173 \
  --output "${TMPDIR:-/tmp}/asset-labels-a4.pdf"
```

用手机验证时，将 `--application-base-url` 换成手机可访问的应用地址后重新导出。扫码并按提示登录，确认链接进入对应资产详情。完成后停止前后端进程，可删除临时目录中的 `asset-labels-example.db` 和导出的 PDF。
