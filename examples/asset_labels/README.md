# 资产二维码标签端到端演示

本示例使用仓库初始化的虚构房间 A105、A102、A201，不需要真实资产资料。`example-selection.json` 记录了示例房间顺序、应用地址和 A4 第 4 个标签位的选择。二维码沿用应用的 `asset_id` 详情深链，不会创建新的标签或资产记录。

## 启动演示应用

在仓库根目录打开两个终端。第一个终端使用独立 SQLite 文件启动 API：

```bash
mkdir -p .tmp
cd backend
export SPATIAL_HUB_SESSION_SECRET="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
export SPATIAL_HUB_AUTH_USERS_JSON='{"demo-admin":{"password":"demo-pass-local-only","role":"admin"}}'
export SPATIAL_HUB_COOKIE_SECURE=false
SPATIAL_HUB_DB_PATH=../.tmp/asset-labels-example.db uvicorn app.main:app --host 127.0.0.1 --port 8000
```

该命令每次启动时生成随机本地会话密钥；`COOKIE_SECURE=false` 仅用于本机 HTTP 演示。登录账号为 `demo-admin` / `demo-pass-local-only`。

第二个终端启动前端开发服务器：

```bash
cd frontend
npm ci
npm run dev -- --host 127.0.0.1
```

打开 <http://127.0.0.1:5173>，登录演示账号，进入“资产借还与到期”，按房间筛选并勾选所需设备，再点击批量打印标签。也可从单个资产详情打开标签打印。选择 A4 网格或单张标签版式，配置二维码使用的应用基础地址、标签宽高、名称和编号显示方式，再检查分页和首个标签位置。默认尺寸为 A4 网格 63.5 × 29.7 毫米、单张标签 50 × 30 毫米。较长名称最多显示两行并裁切，不会遮挡二维码。

应用基础地址应当是扫描设备能够访问的 URL。本机演示默认填写 `http://127.0.0.1:5173`，同网段手机测试时使用 `npm run dev -- --host 0.0.0.0` 启动前端，并将地址改为开发电脑的局域网地址。扫码只携带应用地址和资产 ID，沿用 `/assets/{资产编号}` 详情路径；标签不编码序列号、借用人等私人字段。未登录时会先进入现有登录页，登录成功后返回对应设备详情；生产环境应通过 HTTPS 使用 Secure Cookie，并配置真实账号与专用会话密钥。

## 生成 PDF 并解码二维码

安装 PDF 渲染和真实二维码解码依赖，然后运行端到端烟测：

```bash
python -m pip install -r backend/requirements.txt -r examples/asset_labels/requirements-smoke.txt
python scripts/smoke-asset-labels.py
```

脚本读取演示房间，在运行中的 API 上预览并导出 A4、Letter 与单张标签 PDF；使用 `pypdfium2` 检查页数、纸张尺寸，使用 `zxing-cpp` 解码标签二维码，并逐个访问生成的资产链接和对应 API 记录。默认 A4 示例把标签放在第 4 格以演示已使用部分标签纸的起始位置。打印前也可在标签设置中选取打印机纸张模板，并在浏览器打印对话框中保存 PDF。

`example-selection.json` 可作为演示选择清单。需要覆盖房间顺序或二维码应用地址时，可运行：

```bash
python scripts/smoke-asset-labels.py \
  --api-url http://127.0.0.1:8000 \
  --asset-ids EQ-A105-001,EQ-A105-002,EQ-A102-001 \
  --application-base-url https://assets.example.com \
  --output .tmp/asset-labels-a4.pdf
```

用手机或二维码扫描器读取导出的 PDF 标签，并打开至少一个链接，确认进入对应资产详情。完成后停止前后端进程，并删除 `.tmp/asset-labels-example.db` 和导出的 PDF。
