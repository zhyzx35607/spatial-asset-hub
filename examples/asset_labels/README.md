# 资产二维码标签端到端演示

本示例使用仓库初始化的虚构房间 A105、A102、A201，不需要真实资产资料。`example-selection.json` 记录了跨房间的三台演示设备和 A4 第 4 个标签位的选择。二维码沿用 `/assets/{资产编号}` 稳定详情链接，不会创建新的标签或资产记录。

## 启动演示应用

在仓库根目录打开两个终端。先在第一个终端创建放在临时目录中的 Python 环境并安装依赖，然后使用独立 SQLite 文件启动 API：

```bash
export TMPDIR="$PWD/.tmp"
mkdir -p "$TMPDIR"
label_venv="$TMPDIR/venv/spatial-asset-labels"
python3 -m venv "$label_venv"
source "$label_venv/bin/activate"
python -m pip install -r backend/requirements.txt -r examples/asset_labels/requirements-smoke.txt
mkdir -p .tmp
cd backend
export SPATIAL_HUB_SESSION_SECRET="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
export SPATIAL_HUB_AUTH_USERS_JSON='{"demo-admin":{"password":"demo-pass-local-only","role":"admin"}}'
export SPATIAL_HUB_COOKIE_SECURE=false
SPATIAL_HUB_DB_PATH=../.tmp/asset-labels-example.db uvicorn app.main:app --host 127.0.0.1 --port 8000
```

该命令每次启动时生成随机本地会话密钥；`COOKIE_SECURE=false` 仅用于本机 HTTP 演示。登录账号为 `demo-admin` / `demo-pass-local-only`。

第二个终端启动前端开发服务器（首次运行时安装前端依赖）：

```bash
cd frontend
npm ci
npm run dev -- --host 127.0.0.1
```

打开 <http://127.0.0.1:5173>，登录 `demo-admin` / `demo-pass-local-only`，进入“资产借还与到期”。先选择 A105，勾选 `EQ-A105-001`（Edge AI Workstation）和 `EQ-A105-002`（Thermal Inspection Camera）；再选择 A102，勾选 `EQ-A102-001`（Portable Calibration Tablet）。房间筛选变化不会清除此前勾选的设备，页面应显示已勾选 3 台。点击“打印所选标签”后选择 A4 网格，把首张标签位置设为第 4 格。检查预览中三件设备的名称、编号、二维码和页数。也可从单个资产详情打开标签打印。标签宽高、名称和编号显示均可调整；默认尺寸为 A4 网格 63.5 × 29.7 毫米、单张标签 50 × 30 毫米。名称最多排两行并在文字区域裁切，不会占用二维码位置。

如需实际打印验证，在预览点击“浏览器打印 / 另存为 PDF”，于浏览器对话框选择 A4 纸、100% 缩放并关闭页眉页脚，保存为 PDF。该选择从第 4 格开始，3 个标签应全部位于同一页的第 4 至第 6 格。也可以用界面上的“下载 PDF”导出；正式贴纸打印前应按实际标签纸模板核对尺寸、间距和页边距。

应用基础地址应当是扫描设备能够访问的 URL。本机演示默认填写 `http://127.0.0.1:5173`，同网段手机测试时使用 `npm run dev -- --host 0.0.0.0` 启动前端，并将地址改为开发电脑的局域网地址。扫码只携带应用地址和资产 ID，沿用 `/assets/{资产编号}` 详情路径；标签不编码序列号、借用人等私人字段。未登录时会先进入现有登录页，登录成功后返回对应设备详情；生产环境应通过 HTTPS 使用 Secure Cookie，并配置真实账号与专用会话密钥。

## 生成 PDF 并解码二维码

在安装了上述依赖的 Python 环境中运行端到端烟测。脚本会临时启动真实 FastAPI 应用并使用临时数据库，不依赖手动准备真实资产：

```bash
python scripts/smoke-asset-labels.py
```

脚本读取演示房间，在运行中的 API 上预览并导出 A4、Letter 与单张标签 PDF；使用 `pypdfium2` 检查页数、纸张尺寸，使用真实二维码解码器 `zxing-cpp` 读取标签，再逐个访问二维码链接和对应 API 记录。默认 A4 示例把标签放在第 4 格，检查部分使用过的标签纸上的起始位置。运行结束应看到 `PASS`，并确认三条二维码都解码为各自资产的 `/assets/{资产编号}` 地址。

`example-selection.json` 可作为演示选择清单。需要覆盖房间顺序或二维码应用地址时，可运行：

```bash
python scripts/smoke-asset-labels.py \
  --api-url http://127.0.0.1:8000 \
  --asset-ids EQ-A105-001,EQ-A105-002,EQ-A102-001 \
  --application-base-url https://assets.example.com \
  --output .tmp/asset-labels-a4.pdf
```

用手机或二维码扫描器读取导出的 PDF 标签，并打开至少一个链接，确认进入对应资产详情。完成后停止前后端进程，并删除 `.tmp/asset-labels-example.db` 和导出的 PDF。

二维码中的目标地址必须能从手机访问。局域网测试请让前端监听 `0.0.0.0`，并在打印预览中把“应用访问地址”改为开发电脑的局域网地址；`127.0.0.1` 只适用于运行浏览器的本机。未登录扫码会进入现有登录页，登录后回到二维码对应的资产详情，继续受原有账户权限控制。标签和二维码均不包含序列号、借用人或借还记录；本流程只筛选和打印目录中的设备，不执行盘点或借还。
