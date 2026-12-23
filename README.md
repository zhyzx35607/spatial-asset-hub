# SpatialAssetHub 空间资产管理平台

SpatialAssetHub 是一套面向园区、办公楼和实验室的本地资产台账应用。它将园区、楼栋、楼层、房间与设备关联起来，集中管理空间资料、设备信息及设备生命周期记录，并支持按房间设备清单的当前筛选结果导出正式资产清单 CSV。数据保存在 SQLite 中，可通过 Docker Compose 快速启动，也可分别运行前后端进行开发。

仓库内的初始化数据是虚构的演示资料，不包含真实场地或资产信息。

## 快速上手

### 依赖环境

- 一键运行需要 Docker Engine 和 Docker Compose。使用本地开发方式时，需要 Python 3.11+、Node.js 22 和 npm。
- 后端依赖由 `backend/requirements.txt` 管理，前端依赖按 `frontend/package-lock.json` 锁定并使用 `npm ci` 安装。
- 运行浏览器冒烟测试还需要 Python Playwright 和可启动的 Chromium。Docker 与持续集成使用 Python 3.12。
- 只检查本机 `.gltf` 路径时，仅需 Python 3.11+ 标准库；不需要安装后端依赖、Node.js、浏览器或启动服务器。
- 本地 OBJ 材质／贴图检查和交付 ZIP 同样只需 Python 3.11+ 标准库；最小脱敏样例见 `examples/obj_delivery/`。
- OBJ 尺寸测量和面数预算命令随 `backend` 可编辑安装提供，无需启动网页应用。

### 不启动网页：检查本地 glTF

已有仓库副本和 Python 3.11+ 即可运行，无需 `pip install`。先在仓库根目录记录绝对路径，之后可从任意工作目录检查仓库外的模型。以下假定 Python 可通过 `python` 运行；若系统仅有 `python3`，将命令中的 `python` 改为 `python3`：

```bash
export SPATIAL_HUB_REPO="$(pwd -P)"
MODEL="$SPATIAL_HUB_REPO/examples/asset_download/sample-triangle.gltf"
python "$SPATIAL_HUB_REPO/spatial_asset_hub/asset_models/gltf_dependencies.py" "$MODEL"
python "$SPATIAL_HUB_REPO/spatial_asset_hub/asset_models/gltf_dependencies.py" "$MODEL" --json
```

上面的仓库样例使用内嵌缓冲区，无需配套文件；检查自己的资料时，将 `MODEL` 换为实际模型路径。相对路径按运行命令时的当前目录解释，所有路径变量都应保留双引号。检查与详情页共用既有检查实现，且只读、不改写模型或配套文件。缺件修复规则及仓库外模型的可复制示例见下方“本地模型路径检查（无需启动网页）”。若需使用网页上传、检查与下载离线包，再按以下步骤安装并启动应用。

### 不启动网页：打包本地 OBJ

从仓库根目录复制运行；输入是脱敏的三角形、MTL 和 ASCII PPM 贴图。所有输出放到新建的临时目录，不覆盖已有 ZIP：

```bash
export TMPDIR="${TMPDIR:-$(mktemp -d)}"
mkdir -p "$TMPDIR"
OBJ_WORK="$(mktemp -d "$TMPDIR/obj-delivery.XXXXXX")"
python3 -m spatial_asset_hub.asset_models.obj_dependencies \
  examples/obj_delivery/complete/model.obj \
  --root examples/obj_delivery/complete --output "$OBJ_WORK/complete.zip"
python3 -m zipfile -e "$OBJ_WORK/complete.zip" "$OBJ_WORK/unpacked"
printf '交付文件与解压目录：%s\n' "$OBJ_WORK"
```

完整解压后在本地工具中打开 `unpacked/model.obj`，保留 `materials/`、`textures/` 及 `交付清单.txt`。省略 `--output` 仅检查，加 `--json` 输出含引用来源与行号的 JSON。退出码为 `0`（依赖齐全）、`1`（缺件或受阻，不生成 ZIP）、`2`（参数、输入或输出错误）；输出路径必须尚不存在。缺 MTL／缺贴图样例、修复步骤和范围限制见 `examples/obj_delivery/README.md` 及下方“OBJ 材质、贴图检查与交付包”。

### 不启动网页：测量本地 OBJ 尺寸

在仓库根目录安装后端包即可使用正式命令；下面两行可直接复制运行，命令递归读取脱敏样例目录中的 OBJ：

```bash
python -m pip install -e backend
spatial-obj-dimensions examples/obj_dimensions
```

尺寸按 OBJ 当前坐标轴的包围盒计算。OBJ 未声明单位时，默认按“模型单位”报告；加 `--unit mm`、`--unit cm` 或 `--unit m` 可显式指定输入坐标单位，结果统一以米显示。目标尺寸用 `--target-size X Y Z` 提供，数值与输入坐标采用同一单位；命令逐轴报告是否超出目标空间。该命令只读输入文件，不会改写或缩放模型；详细边界与样例见下方“本地 OBJ 尺寸测量与目标空间比较”。

该目录刻意包含无顶点的边界样例，因此复制运行会同时报告其他文件并以非零状态提示该样例无法测量；这不会改写任何输入文件。

### 不启动网页：估算本地 OBJ 三角面预算

从仓库根目录安装正式命令并递归扫描样例目录。第一条报告目录内所有 OBJ；第二条只列出估算三角面数超过 3 的模型：

```bash
python -m pip install -e backend
spatial-obj-face-budget examples/obj_face_budget
spatial-obj-face-budget examples/obj_face_budget --max-triangles 3
```

命令只读文件，按每个 OBJ 多边形面的顶点数减 2 累计估算三角面数；传入 `--max-triangles` 后只列出严格超过该预算的文件，等于预算仍算达标。这不是几何引擎实际三角化或渲染后的精确面数，尤其不能替代对凹多边形、网格拓扑或建模软件修改器结果的检查。样例与估算边界见 `examples/obj_face_budget/README.md`。

### 本地启动

在第一个终端从仓库根目录准备虚拟环境并启动后端：

```bash
export SPATIAL_HUB_VENV="${TMPDIR:-/tmp}/venv/spatial-asset-hub"
mkdir -p "$(dirname "$SPATIAL_HUB_VENV")"
python3 -m venv "$SPATIAL_HUB_VENV"
source "$SPATIAL_HUB_VENV/bin/activate"
python -m pip install -r backend/requirements.txt
export SPATIAL_HUB_SESSION_SECRET="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
export SPATIAL_HUB_AUTH_USERS_JSON='{"demo-admin":{"password":"demo-admin-pass-local-only","role":"admin"},"demo-user1":{"password":"demo-user1-pass-local-only","role":"requester"}}'
export SPATIAL_HUB_COOKIE_SECURE=false
uvicorn app.main:app --app-dir backend --reload --host 0.0.0.0 --port 8000
```

在第二个终端启动前端开发服务器：

```bash
cd frontend
npm ci
npm run dev -- --host 0.0.0.0
```

浏览器访问 <http://localhost:5173/auth/login?next=/>，使用 `demo-admin` / `demo-admin-pass-local-only` 登录。后端接口文档位于 <http://localhost:8000/docs>。也可以按下方“安装与一键运行”使用 Docker Compose，在 <http://localhost:8000/auth/login?next=/> 访问应用。

### 格式筛选与导出最短路径

登录后打开首页的“房间设备清单”，选择房间并使用“按文件格式筛选”。`file_format` 按关联三维模型文件的扩展名匹配，不区分大小写，可带前导点。多个条件会同时生效；例如选择 `OBJ` 时，只显示当前房间中关联 OBJ 模型的设备。页面对应的正式房间清单接口如下：

```text
GET /api/rooms/{room_id}/inventory?file_format=OBJ
```

需要导出时，打开首页的“房间设备清单”，选择房间并设置设备状态或标签筛选，然后点击“导出资产清单 CSV”。导出范围是当前可见设备，不需要勾选，下载文件名为 `资产清单.csv`。也可以调用同一导出接口：

```bash
curl -X POST 'http://localhost:8000/api/assets/inventory/export.csv' \
  -H 'Content-Type: application/json' \
  -d '{"asset_ids":["EQ-A105-001","EQ-STK-101-002"]}' \
  -o '资产清单.csv'
```

筛选字段和 CSV 列定义见下方“资产目录筛选”和“导出正式资产清单 CSV”。

### 详情页下载与解压示例

登录后打开资产详情 `/assets/EQ-A105-001`。在“三维模型”区域导入或替换 `.gltf`，先点击“检查关联文件”，确认本地缓冲区和贴图齐全，再点击“下载离线包”。仓库中的 `examples/asset_download/sample-triangle.gltf` 使用内嵌 `data:` 缓冲区，可直接作为不需要外部依赖的示例。

浏览器下载 ZIP 后解压整个文件包，保留模型引用的相对目录：

```bash
python -m zipfile -e "模型离线包.zip" ./offline-model
```

然后在支持 glTF 的本地工具中打开 `offline-model/scene.gltf`。若模型包含 `buffers/` 或 `textures/` 等目录，请与主文件一起保留。详情页下载、依赖目录配置和缺件处理见下方“glTF 关联文件检查与离线包”。

### 最小冒烟命令

安装后端和前端依赖、完成前端构建后，可从仓库根目录运行以下命令。浏览器冒烟命令还需要已安装的 Playwright 和 Chromium：

```bash
(cd backend && python -m pytest -q)
(cd frontend && npm run test && npm run build)
python scripts/smoke_gltf_dependency_check.py
python scripts/smoke_gltf_offline_package.py
python3 scripts/smoke_spatial_obj_delivery.py
python scripts/smoke_asset_inventory_export.py
```

### 真实导入与预览回放

要验证“导入后能在列表找到、打开真实预览、刷新后仍可访问”，先安装后端依赖、Playwright 和前端依赖并构建正式前端；浏览器使用本机已安装的 Chromium，无需在 smoke 脚本中重复下载：

```bash
python -m pip install -r backend/requirements.txt playwright
(cd frontend && npm ci && npm run build)
python scripts/smoke_spatial_asset_ci_recovery.py
```

脚本启动真实本地应用，以临时 SQLite 数据库登录并上传 `backend/sample_data/models/workstation.obj`，随后检查资产借还列表中的文件信息和 PNG 缩略图、详情页预览，以及刷新后重新打开详情的预览。浏览器控制台错误、页面异常或 HTTP 5xx 都会使回放失败。每次运行会在 `$TMPDIR` 下新建 `spatial-asset-ci-recovery-*` 目录，保存 JSON 报告、服务日志及导入后、列表中和刷新后详情页的浏览器截图；请先将 `TMPDIR` 指向可写的临时目录。
CI 在 Chromium 浏览器 job 中运行同一烟测，并将报告、服务日志和截图作为 `spatial-asset-preview-recovery-evidence` artifact 保留 7 天。

## 功能亮点

- 解析 ASCII DXF 图纸，维护园区、楼栋、楼层、房间和设备层级，可按空间和属性筛选。
- 在资产列表和资产详情查看房间、位置、维护、保修、使用说明、二维码和报修记录。
- 在资产详情查看和管理资产标签，在资产目录组合筛选资产类型、标签、文件格式与预览状态，并在房间设备清单按标签筛选；标签保存在 SQLite 中，应用重启后仍会保留。
- 为设备导入三维模型，在设备列表查看缩略图，在资产详情查看大图或下载模型原文件；还可在房间设备清单中选中多台设备，预览并下载包含缩略图、名称和编号的 SVG 联系表，优先展示另行上传的图片原文件，并通过名称或缩略图打开资产详情。
- 在资产详情检查已上传 `.gltf` 模型引用的外部缓冲区和贴图，区分已找到、缺失、内嵌、远程未检查和不安全路径，并复制中文缺件清单；依赖齐备时可下载包含模型原文及所引用本地文件的离线 ZIP，检查和打包均不会修改模型原文件。
- 从同一清单导出自包含的 HTML 缩略图目录，离线按设备名称搜索，并查看资产编号、房间、类型、状态、标签、序列号和已有模型信息；导出不会修改源文件。
- 在“房间设备清单”的场景资产画廊中按房间浏览模型预览和资产基础信息，并跟随设备状态和标签筛选；可下载单个关联模型原文件，或选择可见模型卡片并打包下载模型 ZIP。画廊模型选择与下方表格批量操作相互独立。
- 在房间设备清单另行逐项上传或替换资产原文件，支持单项下载和批量 ZIP 归档；ZIP 附带包含资产名称、标签、房间、详情链接和导出状态的 CSV 清单，并自动区分重名文件、列出缺失原文件。
- 在首页“房间设备清单”按文件大小和 SHA-256 内容摘要分组审查重复原文件，并导出含重复组、资产编号、应用内路径和大小的 CSV；扫描只读，不会自动删除或移动资产。脱敏合成示例见 `examples/duplicate_assets/`。
- 在首页“房间设备清单”标签页审查已上传的 OBJ、STL、PLY 空间模型重复项，按 SHA-256 和字节数分组，并导出含重复组、摘要、重复数量、模型名称、格式、文件大小、处理建议和应用内下载路径的 CSV；仅供人工复核，不会自动删除或移动模型。
- 在“房间设备清单”的“按文件类型汇总”面板汇总资产原文件和三维模型元数据，按文件类型筛选并导出当前筛选的 CSV 清单；只读扫描，不修改原始资产文件。
- 在“房间设备清单”按房间、设备状态和标签筛选设备，并将当前可见设备的模型元数据导出为正式资产清单 CSV；导出顺序与清单一致，操作只读。
- 在“资产借还与到期”看板通过“登记借还”打开资产详情，并登记借出和归还：记录借用人、联系方式或备注、借出时间、预计归还日期，以及归还说明。
- 资产列表显示当前借用人和应还日期，支持“可借用”“借出中”“已逾期”筛选；空间筛选仍然可以叠加使用。
- 预计归还日期可以在借期间修改，用于登记延期；归还后当前状态恢复为可借用，完整借还历史按时间倒序保留。
- 支持房间盘点、房间内设备批量搬迁、楼层平面图定位、设备预约、维修工单、周期性保养计划、维护历史、保修和折旧汇总。
- 所有借还、资产和空间资料均写入 SQLite。应用重启后，当前借用状态、历史记录和空间归属保持一致。
- 批量生成资产二维码标签，支持 A4 或 Letter 网格、单张标签、标签尺寸、首张位置和标签文字设置，并可预览、打印或下载 PDF。

## 安装与一键运行

使用 Docker Compose 可以同时启动后端和前端服务；Docker 会在镜像中准备应用运行时，无需在主机单独安装 Node.js。以下命令使用主机上的 Python 3 生成随机会话密钥：

```bash
export SPATIAL_HUB_SESSION_SECRET="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
export SPATIAL_HUB_AUTH_USERS_JSON='{"demo-admin":{"password":"demo-admin-pass-local-only","role":"admin"},"demo-user1":{"password":"demo-user1-pass-local-only","role":"requester"}}'
export SPATIAL_HUB_COOKIE_SECURE=false
docker compose up --build
```

### 本地安装并验证

不使用 Docker 时，可在仓库根目录安装后端和前端依赖，构建前端后运行格式筛选与 CSV 导出冒烟测试：

```bash
export SPATIAL_HUB_VENV="${TMPDIR:-/tmp}/venv/spatial-asset-hub"
mkdir -p "$(dirname "$SPATIAL_HUB_VENV")"
python3 -m venv "$SPATIAL_HUB_VENV"
source "$SPATIAL_HUB_VENV/bin/activate"
python -m pip install -r backend/requirements.txt playwright
(cd frontend && npm ci && npm run build)
python scripts/smoke_asset_library_filters.py
python scripts/smoke_asset_inventory_export.py
python scripts/smoke_spatial_format_filter.py
```

三个脚本都会启动隔离的本地应用。前两个脚本验证浏览器页面，需要可启动的 Chromium（不会自动下载）；`smoke_spatial_format_filter.py` 直接调用正式 API，不依赖前端构建或浏览器。

浏览器访问 <http://localhost:8000/auth/login?next=/> 并登录。管理员账号为 `demo-admin` / `demo-admin-pass-local-only`，普通使用者账号为 `demo-user1` / `demo-user1-pass-local-only`。登录后的“RBAC 角色视角”仅用于界面演示，不会替代登录账号或授予借还权限。停止服务：

```bash
docker compose down
```

SQLite 数据保存在 Compose 配置的 `spatial-hub-data` 卷中。以上账号和 HTTP Cookie 设置仅适用于本机演示。部署到实际环境时，请配置独有的随机会话密钥、真实账号、HTTPS 和安全 Cookie。

服务启动后，在首页打开“房间设备清单”，选择房间并按需设置设备状态或标签筛选，点击“导出资产清单 CSV”即可下载当前清单。完整字段说明、接口调用和自动验证命令见下方“导出正式资产清单 CSV”。

## 场景资产画廊

打开首页顶部的“房间设备清单”，选择房间即可查看位于既有表格上方的“场景资产预览画廊”。“场景”沿用现有房间与设备的关联，不需要新建场景或重新登记资产。画廊与下方清单跟随当前房间和设备状态筛选；还可按标签筛选，多选标签时，带有任一所选标签的资产会显示。卡片展示模型预览、资产名称和基础信息。没有关联模型的资产仍显示在画廊中，但不能加入模型 ZIP；模型格式暂不支持预览或预览图加载失败时，仍可下载已关联的模型原文件。联系表、模型对比、资产原文件单项下载和批量 ZIP 下载入口继续保留。

勾选要下载的模型卡片，然后点击“下载所选模型 ZIP”。“全选模型”只选择当前画廊中可见且已关联模型原文件的资产；“清空选择”取消画廊中的模型选择。切换房间或调整设备状态、标签筛选后，已不再可见的模型会从画廊选择中移除，仍可见的已选模型会保留。该选择独立于下方表格的设备勾选：筛选不会把表格中的批量选择带入模型 ZIP。ZIP 包含可导出的所选模型原文件和 `导出说明.json`；清单按资产记录导出状态及归档文件名。不包含预览图或下方表格另行上传的资产原文件；资产原文件仍通过表格中的单项或批量下载入口获取。

使用 `admin` 或 `manager` 登录，为 STK-101 的 `EQ-STK-101-001` 和 `EQ-STK-101-002` 在资产详情的“三维模型”区域分别导入 `frontend/public/sample-data/models/comparison-workstation.obj` 和 `frontend/public/sample-data/models/comparison-inspection-camera.obj`，然后返回“房间设备清单”选择 STK-101，即可查看两种不同外形。样例文件不会自动关联资产，具体步骤与尺寸限制见下方“模型对照样例与尺寸边界”。

**模型原文件与资产原文件分别上传、分别保存：导入预览模型不会上传资产原文件。** 画廊卡片的“下载原文件”获取该卡片关联的**模型原文件**，与资产详情“三维模型”的下载一致，无需另外上传资产原文件。画廊的模型 ZIP 只包含已选择模型的原文件。下方表格的“上传/替换”和单项“下载原文件”处理另一份**资产原文件**；当前批量交接请使用“导出所选交接资产包”，ZIP 同时收录所选资产已有的原文件和模型，并附 `清单.csv`。这与仅含模型原文件的画廊模型 ZIP，以及下文保留的旧资产原文件批量 API 不同。可用 `examples/asset_download/` 中的 `sample-triangle.obj`、`sample-triangle.stl` 或 `sample-triangle.gltf` 演示资产原文件的单项下载。

未上传模型、格式暂不支持预览或预览图加载失败时，画廊仍保留资产名称、基础信息和相应提示。尚未关联模型的卡片会提示“尚未关联模型原文件”，且没有模型下载入口；格式暂不支持预览或预览图加载失败不等于模型原文件缺失，仍可下载已关联的原文件。当前筛选下没有可下载的关联模型时，ZIP 按钮不可用，并显示“当前筛选下没有可下载的关联模型”；房间有资产但没有关联模型时，卡片仍显示，表格中的资产原文件下载不受影响。若画廊没有卡片，提示会区分房间没有关联资产，或当前设备状态/标签筛选无匹配项；可调整筛选或为设备设置所属房间。下载请求失败时，画廊会显示接口返回的错误信息，不会触发 ZIP 下载；修正问题后可再次选择并下载。服务端会拒绝空选择、无效资产或不属于当前房间的资产；如果所选资产均无可下载模型原文件，也会返回明确错误。如果 ZIP 部分导出，`导出说明.json` 会记录缺失模型的状态（`模型不存在` 或 `模型原文件缺失`）。

真实浏览器冒烟测试使用临时数据验证画廊与下载功能。按下方 CI 复现命令安装后端依赖、Playwright 和 Chromium，并在 `frontend` 执行 `npm ci` 后，从仓库根目录运行：

```bash
(cd frontend && env -u GITHUB_ACTIONS npm run build)
TMPDIR="${TMPDIR:-/tmp}" python scripts/smoke_scene_asset_gallery.py
TMPDIR="${TMPDIR:-/tmp}" python scripts/smoke_scene_asset_bundle_recovery.py
TMPDIR="${TMPDIR:-/tmp}" python scripts/smoke_scene_asset_bundle.py
```

## 资产模型快速预览

`admin` 或 `manager` 可导入或替换模型，单个文件上限为 10 MiB。**OBJ 和 STL（ASCII 或二进制）支持预览**，系统按几何形状生成静态等距预览图，不显示材质或纹理；PLY 等其他格式会保留原文件，但不生成预览，并显示文件名、类型和“暂不支持预览”提示。缩略图和文件名随设备列表公开显示，查看详情大图或下载原文件需登录。

支持预览的模型会显示沿 X、Y、Z 模型坐标轴对齐的包围盒尺寸，并可切换包围盒显示；单位未知时标为“模型单位（文件未声明物理单位）”。比例参考以最长轴为 1，仅表示三轴的相对长度，不表示米或毫米。已烘焙到顶点坐标中的变换会计入尺寸；当前解析链不支持场景节点变换。

先按“安装与一键运行”或“本地开发”启动应用，再用 `demo-admin` 登录。演示设备未预置模型，可手动导入仓库中的两个样例：

1. 打开“资产借还与到期”中的“设备登记与二维码标签”，搜索 `EQ-A105-001`，点击设备名称 **Edge AI Workstation** 进入独立资产详情页，而不是点击“登记借还”。
2. 选择 [workstation.obj](backend/sample_data/models/workstation.obj)，点击“导入模型”（已有模型时为“替换模型”）。在详情页查看大图，返回并刷新列表查看缩略图。A105 的“房间设备清单”也显示该缩略图。
3. 用同样的方式为 `EQ-A105-002`（Thermal Inspection Camera）导入 [camera.ply](backend/sample_data/models/camera.ply)。对于不支持预览的格式，页面会提示“暂不支持预览”，仍保留文件名、类型和可下载的原文件。

模型尺寸和包围盒的真实浏览器冒烟测试可在仓库根目录运行：

```bash
export TMPDIR="${TMPDIR:-/tmp}"
bash scripts/smoke_model_dimensions.sh
```

### glTF 关联文件检查与离线包

#### 本地模型路径检查（无需启动网页）

本地命令将 `.gltf` 所在目录作为配套文件根目录，支持中文、空格和 URI 百分号转义。例如模型中的 `textures/%E5%BA%95%E8%89%B2%20%E5%9B%BE.png` 对应模型旁的 `textures/底色 图.png`，磁盘文件名不是带 `%20` 的字符串；命令行传入的模型路径本身使用正常文件路径，不要改成 URI。

默认输出中文检查结果和补件说明；`--json` 输出结构化结果，其中 `repair_items` 的每项包含 `model`、原始 `uri`、`expected_path`，`repair_text` 是可复制的中文补件清单。本地命令中的 `expected_path` 是应放置文件的本机绝对路径：从原始交付资料找回对应文件，保持目录结构放到该位置后，再运行同一命令复查。检查不会自动下载、复制或生成缺件，也不会修改模型 URI。被阻止的引用应由资料提供者修正，不能靠把文件放到模型目录外来绕过检查。

退出码：`0` 表示本地引用齐全（允许内嵌资源）；`1` 表示存在本地缺件或被阻止的引用；`2` 表示输入错误，例如模型不存在、不是 `.gltf`、无法读取或 JSON 无效。`data:` 及图片 `bufferView` 属于内嵌资源，无需另建图片文件；其所属缓冲区若仍是外部文件，仍需补齐。远程引用仅标为未检查，绝不联网；退出码 `0` 不保证远程资源可用，也不代表模型内容、贴图渲染或离线打包已经通过验证。

以下完整示例从仓库根目录复制执行即可，仅使用标准库。它在系统临时目录生成合法三角形模型、外置缓冲区及 PNG 贴图，使用中文和空格路径、转义 URI，并切换到另一个临时工作目录检查绝对路径和相对路径。`mv` 仅用于人工模拟缺件及恢复，检查命令本身始终只读：

```bash
export SPATIAL_HUB_REPO="$(pwd -P)"
export GLTF_DEMO="$(mktemp -d "${TMPDIR:-/tmp}/spatial-gltf-demo.XXXXXX")"
GLTF_WORK="$(mktemp -d "${TMPDIR:-/tmp}/spatial-gltf-cwd.XXXXXX")"
(
set -eu
python - <<'PY'
import base64
import json
import os
from pathlib import Path
from urllib.parse import quote

root = Path(os.environ["GLTF_DEMO"]) / "模型 目录"
(root / "贴图 目录").mkdir(parents=True)
sample = Path(os.environ["SPATIAL_HUB_REPO"]) / "examples/asset_download/sample-triangle.gltf"
document = json.loads(sample.read_text(encoding="utf-8"))
buffer = document["buffers"][0]
(root / "缓冲 数据.bin").write_bytes(base64.b64decode(buffer["uri"].split(",", 1)[1]))
buffer["uri"] = quote("缓冲 数据.bin")
image = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGMwbToBAAJvAYA+lmcTAAAAAElFTkSuQmCC"
(root / "贴图 目录/底色 图.png").write_bytes(base64.b64decode(image))
document["images"] = [{"uri": quote("贴图 目录/底色 图.png")}]
(root / "场景 模型.gltf").write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
PY
MODEL="$GLTF_DEMO/模型 目录/场景 模型.gltf"
cd "$GLTF_WORK"
python "$SPATIAL_HUB_REPO/spatial_asset_hub/asset_models/gltf_dependencies.py" "$MODEL"
REL_MODEL="$(python -c 'import os, sys; print(os.path.relpath(sys.argv[1]))' "$MODEL")"
python "$SPATIAL_HUB_REPO/spatial_asset_hub/asset_models/gltf_dependencies.py" "$REL_MODEL" --json
mv "$GLTF_DEMO/模型 目录/贴图 目录/底色 图.png" "$GLTF_DEMO/底色 图.png"
missing_exit=0
python "$SPATIAL_HUB_REPO/spatial_asset_hub/asset_models/gltf_dependencies.py" "$MODEL" || missing_exit=$?
test "$missing_exit" -eq 1
printf '缺件检查退出码：1（符合预期）。\n'
mv "$GLTF_DEMO/底色 图.png" "$GLTF_DEMO/模型 目录/贴图 目录/底色 图.png"
python "$SPATIAL_HUB_REPO/spatial_asset_hub/asset_models/gltf_dependencies.py" "$MODEL"
)
```

首次与恢复后应返回 `0`；移走贴图后应返回 `1`，补件清单应指向临时示例中的 `模型 目录/贴图 目录/底色 图.png`。临时示例保留供核对；完成后可在仓库目录执行 `rm -rf -- "$GLTF_DEMO" "$GLTF_WORK"` 清理。标准库专项冒烟可从任意目录运行 `TMPDIR="${TMPDIR:-/tmp}" python "$SPATIAL_HUB_REPO/scripts/smoke_gltf_path_first_use.py"`，其中 `TMPDIR` 必须为仓库外已存在的临时目录，无需安装网页或浏览器依赖。

#### 在详情页检查已上传模型

打开真实资产详情页 `/assets/{asset_id}`，在“三维模型”区域使用“检查关联文件”，查看当前关联 `.gltf` 的检查结果；点击“复制中文缺件清单”可复制模型、原始 URI 和预期目标位置，便于交接补齐。网页/API 的目标位置相对于配置的配套根目录，不暴露服务器绝对路径，与上面本地命令输出本机绝对路径的用途不同。模型仍通过该区域原有的“导入模型”或“替换模型”上传，不是通过房间清单的资产原文件入口上传。导入或替换需要 `admin` 或 `manager` 权限，查看和检查沿用模型详情的登录权限。

检查读取既有上传数据库中保存的模型原文，仅解析 `.gltf` JSON 的 `buffers` 和 `images` 引用，不扩展 `.glb` 检查、格式转换或三维贴图渲染。它只检查本地配套文件是否存在，不验证缓冲区长度、图片内容、材质或模型能否正确渲染，也不会修复或改写模型、移动配套文件。

**配套文件由部署者放到后端文件系统中，界面目前只上传模型本身。** 为后端配置 `SPATIAL_HUB_MODEL_FILES_ROOT`，将每个模型的配套文件放在其下的 `<model_id>/` 目录，保持 `.gltf` 引用的相对目录结构。未配置时，根目录默认为当前 SQLite 数据库所在目录下的 `model-files/`。`model_id` 可从模型上传接口 `PUT /api/assets/{asset_id}/model` 返回的 `download_url`（例如 `/api/asset-models/42/download`）取得，其中末尾数字 `42` 是模型 ID，不是资产编号；每次上传替换会分配新的模型 ID，须为新 ID 重新放置配套文件。模型 JSON 原文保存在数据库中，无需再复制到此目录。

例如，为虚构资产 `EQ-A105-001` 上传脱敏示例文件 `scene.gltf`，响应包含 `{"download_url":"/api/asset-models/42/download", ...}`，模型的 URI 分别为 `buffers/scene.bin` 与 `textures/base-color.png`，则目录应为：

```text
SPATIAL_HUB_MODEL_FILES_ROOT/
└── 42/
    ├── buffers/
    │   └── scene.bin
    └── textures/
        └── base-color.png
```

补齐文件后再次点击“检查关联文件”即可重新读取当前状态。`data:` URI 和通过 `bufferView` 内嵌的图片无需单独提供外部文件；若该 `bufferView` 所属缓冲区仍引用外部 `.bin`，则仍需提供该 `.bin`。`http`、`https` 远程引用显示为未检查，检查过程不会联网，不能据此判定远程文件存在。绝对路径、越出模型目录的相对路径或指向模型目录外的符号链接引用会被阻止，模型目录本身也不得为符号链接；不读取被阻止引用的目标，也不在结果中暴露服务器绝对路径。中文缺件清单只列出本地缺失文件；“未发现缺失文件”不代表远程引用、被阻止的引用或文件内容已通过验证。

#### 从详情页下载与解压使用

1. 启动本地应用并登录，在资产详情 `/assets/EQ-A105-001` 的“三维模型”区域导入或替换 `.gltf`；配套文件按上面的模型 ID 目录交由部署者放置。已有模型可直接进入下一步。仓库的 `examples/asset_download/sample-triangle.gltf` 是使用 `data:` 内嵌缓冲区的最小样例，不需要外部文件，也不包含外置贴图。
2. 点击“检查关联文件”，确认模型引用的本地缓冲区和贴图均已找到，再点击同一区域的“下载离线包”。下载沿用模型查看权限，登录的 `admin`、`manager`、`requester`、`auditor` 均可操作，无需房间清单的批量选择。
3. 浏览器收到 ZIP 后解压整个文件包，不要只取出 `.gltf`。以下示例使用页面下载名 `模型离线包.zip`；若浏览器调整了重名文件的名称，请替换为实际文件名：

   ```bash
   python -m zipfile -e "模型离线包.zip" ./offline-model
   ```

   对应上述脱敏示例，解压结果为：

   ```text
   offline-model/
   ├── scene.gltf
   ├── buffers/
   │   └── scene.bin
   └── textures/
       └── base-color.png
   ```

4. 在支持 glTF 的本地工具中导入 `offline-model/scene.gltf`，保持 `buffers/`、`textures/` 与主文件的相对位置。包内不附带查看器；本功能不增加网页 glTF 贴图渲染能力，也不保证源模型内容本身有效。

本节的 `.gltf` 离线包使用 `GET /api/asset-models/{model_id}/offline-package`，同一接口也支持下一节介绍的 OBJ 交付包。glTF ZIP 根目录保存经过安全文件名处理的模型原文件，其字节和 URI 不改写，所引用的本地依赖按原有相对目录归档；不会递归打包整个模型目录，不包含未被引用的文件、其他模型、预览图或资产原文件。

**缺件时不会生成或下载不完整的 ZIP。** 每次点击“下载离线包”都会先检查关联文件；若预检查发现本地缺件、远程引用或不安全引用，页面显示失败说明及相应引用清单，不请求 ZIP 接口。预检查通过后，接口仍会重新检查并读取依赖；任一本地文件缺失、读取时消失或无法安全读取，或仍含远程引用、不安全引用、与主模型文件名冲突的依赖，均以 HTTP `409` 拒绝打包。请补齐缺件或修正模型引用后重试；远程资源不会自动下载，不能仅凭“未发现缺失文件”认定可离线使用。非 `.gltf` 或无效 glTF JSON 返回 HTTP `422`。原有“下载原文件”入口仍然可用，且检查、成功打包和缺件拒绝均不会修改保存的模型原文。

#### 浏览器烟测与证据输出

可从仓库根目录运行真实浏览器验证，需要 Python 3.11+、`backend/requirements.txt` 中的后端依赖、Python Playwright、已有前端构建，以及已安装且能启动的 Chromium。准备前端依赖和构建时使用 Node.js 22 与 npm；烟测本身不安装依赖、不构建前端、不下载浏览器，会自行启动和清理临时后端，无需预先启动应用。复用已有的 Playwright 浏览器时，先将 `PLAYWRIGHT_BROWSERS_PATH` 设置为其现有缓存目录；也可用 `PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH` 指向已有的 Chromium。以下命令优先沿用现有 `$TMPDIR`（应位于仓库外），未设置时通过 `mktemp -d` 创建系统临时目录，将新建虚拟环境、依赖缓存和测试夹具保留在该目录内；依赖和前端构建已就绪时，可跳过对应安装、构建步骤：

```bash
export TMPDIR="${TMPDIR:-$(mktemp -d)}"
mkdir -p "$TMPDIR"
export TMP="$TMPDIR" TEMP="$TMPDIR"
export PIP_CACHE_DIR="$TMPDIR/pip-cache" npm_config_cache="$TMPDIR/npm-cache" XDG_CACHE_HOME="$TMPDIR/cache"
export PYTHONDONTWRITEBYTECODE=1
python3 -m venv "$TMPDIR/venv/gltf-dependency-check"
source "$TMPDIR/venv/gltf-dependency-check/bin/activate"
python -m pip install -r backend/requirements.txt playwright
(cd frontend && npm ci && env -u GITHUB_ACTIONS npm run build)
python scripts/smoke_gltf_dependency_check.py
python scripts/smoke_gltf_offline_package.py
```

构建时取消 `GITHUB_ACTIONS` 是为了连接真实后端，而不是生成静态演示模式。脚本默认使用 `frontend/dist`，也可通过 `SMOKE_STATIC_DIR` 指向已有前端构建目录。两个脚本均使用隔离的临时 SQLite 数据库和虚构模型，不会覆盖现有业务数据库。

- `smoke_gltf_dependency_check.py` 在真实浏览器中上传模型，依次检查配套文件完整、移走贴图后显示缺件、补回后恢复完整，同时验证中文缺件清单和检查前后模型原文件的 SHA-256 不变。产物默认保存在 `$TMPDIR/gltf-dependency-check-smoke/`，包含页面截图、实际接口响应与验证报告。
- `smoke_gltf_offline_package.py` 从真实详情页下载 ZIP，逐一解析包中 glTF 的本地缓冲区和嵌套贴图 URI，核对依赖字节，并检查无关文件未被打包；随后移走贴图，验证页面预检查显示缺件、不请求 ZIP 且浏览器未触发下载，并另外调用离线包接口验证 HTTP `409`。成功与拒绝操作前后均校验模型原文件 SHA-256 不变，并记录控制台错误、页面错误、HTTP `5xx` 和外部请求。
- 离线包烟测产物默认位于 `$TMPDIR/gltf-offline-package-smoke/`：`offline-package.zip`、`01-package-downloaded.png`、`02-missing-texture-rejected.png`、`browser-errors.json`、`browser-events.json`、`missing-texture-api-response.json`、`report.json` 和 `app.log`；失败时尽可能另存 `failure.png`。`report.json` 记录归档成员、URI 解析、哈希和缺件拒绝响应。可在单次运行前设置 `SMOKE_OUTPUT_DIR` 自定义证据目录，该目录必须位于仓库外的 `$TMPDIR` 内；若分别运行两个脚本，应使用不同目录以免覆盖同名报告。通过与否以本次报告及退出码为准，这里不预设验收结果。

### OBJ 材质、贴图检查与交付包

正式本地入口为 `python3 -m spatial_asset_hub.asset_models.obj_dependencies 模型.obj --root 资产根目录 --output 新文件.zip`。主模型必须位于 `--root` 内；命令只读取该根目录内被引用的普通文件，只有全部依赖齐全且安全时，才生成包含原始 OBJ、MTL、贴图和中文 `交付清单.txt` 的 ZIP。原始字节与相对目录均不改写，不会递归收集无关文件。省略 `--output` 只检查；`--json` 可与检查或打包一起使用。已有输出文件不会被覆盖。

检查结果逐项给出引用来源与行号、原始引用、预期路径及缺失／受阻原因。例如，完整样例的 MTL 来源为 `model.obj:1`，贴图来源为 `materials/model.mtl:3`；缺失 MTL 时无法继续检查其内部贴图，请先补齐 MTL 再检查。完整、缺 MTL、缺贴图三组最小样例与临时目录修复流程见 `examples/obj_delivery/README.md`。

支持范围与边界：

- OBJ／MTL 使用 UTF-8，可带 BOM，支持反斜杠续行及 `#` 注释；路径中的 `#` 或空格应放在引号内。`mtllib` 可引用多个文件，例如 `mtllib materials/a.mtl "materials/b c.mtl"`，有空格的 MTL 路径必须加引号。
- 识别 MTL 的 `map_*`、`bump`、`disp`、`decal`、`refl`、`norm` 贴图引用，并解析常见选项 `-o`、`-s`、`-t`、`-mm`、`-bm`、`-boost`、`-texres`、`-blendu`、`-blendv`、`-cc`、`-clamp`、`-imfchan`、`-type`、`-colorspace`、`-halo`；未知或参数不完整的选项会阻断交付，不能视为已检查齐全。
- MTL 路径相对于引用它的 OBJ，贴图路径相对于引用它的 MTL 目录；`..` 仅在规范化后仍位于资产根目录内时允许。例如样例的 `materials/model.mtl` 引用 `../textures/checker.ppm`。
- 绝对路径、反斜杠路径、越出根目录的路径、符号链接和网络引用只报告位置，不读取、不打包、不访问网络；这些情况均不生成交付 ZIP。路径分隔符请用 `/`，不是用反斜杠转义文件名。
- 本功能检查文件依赖，不校验 `usemtl` 名称是否已定义，不解码／验证图片，也不保证材质渲染正确。网页仍是几何预览，不新增贴图渲染能力；样例的 ASCII PPM 只是小型合法贴图文件，不代表任意本地查看器都支持该格式。

#### 在已有详情页检查和下载 OBJ

登录资产详情，在“三维模型”区域上传 `examples/obj_delivery/complete/model.obj`，使用现有“检查关联文件”和“下载离线包”按钮。网页仍只上传模型本身；部署者应在启动后端前配置 `SPATIAL_HUB_MODEL_FILES_ROOT`，再将配套文件放到该目录下的 `<model_id>/`，保持 OBJ／MTL 引用的目录结构：

```text
SPATIAL_HUB_MODEL_FILES_ROOT/
└── <model_id>/
    ├── materials/
    │   └── model.mtl
    └── textures/
        └── checker.ppm
```

**OBJ 原始字节由上传接口保存在数据库中，无需再复制 `model.obj` 到配套目录。** 未配置变量时，配套根目录默认为当前 SQLite 数据库所在目录下的 `model-files/`。`model_id` 来自上传响应 `download_url` 中 `/api/asset-models/<model_id>/download` 的数字，不是资产编号；每次替换模型会分配新 ID，须为新 ID 配齐文件。详情页的正式接口仍为 `GET /api/asset-models/{model_id}/dependencies` 和 `GET /api/asset-models/{model_id}/offline-package`。

缺 MTL、缺贴图或引用受阻时，详情页显示中文补件信息，离线包接口返回 HTTP `409`，不生成不完整包；补齐后重新检查、下载即可。成功包中保留 `model.obj`、`materials/model.mtl`、`textures/checker.ppm` 和中文交付清单，需完整解压再打开 OBJ。检查、打包和拒绝操作均不会修改已上传模型或配套文件；原有“下载原文件”仍然可用。

从仓库根目录运行专项 smoke（仅需 Python 3.11+ 标准库，无需后端／前端／浏览器）：

```bash
export TMPDIR="${TMPDIR:-$(mktemp -d)}"
mkdir -p "$TMPDIR"
python3 scripts/smoke_spatial_obj_delivery.py
```

### 本地 OBJ 尺寸测量与目标空间比较

安装 `backend` 后，从仓库根目录对目录递归测量 OBJ；无单位参数时使用模型坐标数值，显式指定单位后统一将尺寸换算为米：

```bash
spatial-obj-dimensions examples/obj_dimensions
spatial-obj-dimensions examples/obj_dimensions --unit mm --target-size 1200 900 800
```

`--target-size X Y Z` 的三个目标尺寸与输入坐标使用同一单位；未指定 `--unit` 时目标值也按模型单位解释。报告基于模型现有 X/Y/Z 坐标轴方向的包围盒，并逐轴指出是否超出目标空间及超出量；不会旋转模型来寻找更优朝向，也不进行碰撞检测。该工具只读测量并比较尺寸，不会对 OBJ 做缩放、重定位或其他几何变换，也不会更新应用里的模型、资产记录或仓库样例清单。

最小脱敏样例位于 `examples/obj_dimensions/`：`known-1000-edge.obj` 的包围盒边长为 1000，`negative-coordinates.obj` 含负坐标，`planar.obj` 是一个平面（一个包围盒尺寸为 0），`empty-vertices.obj` 不含顶点。OBJ 本身不携带可靠的单位声明；只有在确认输入坐标单位后才应传 `--unit`，否则将输出视为模型单位，不要直接解释为米或毫米。

### 模型对照样例与尺寸边界

仓库另提供两份外形和尺寸均不同的虚构 OBJ 模型，位于 [frontend/public/sample-data/models/](frontend/public/sample-data/models/README.md)，不含真实资产资料、材质或纹理。它们建议关联 STK-101 的两台演示设备，与上方用于格式回退验证的 A105 样例不同：

| 建议关联的资产 | 模型文件 | 宽 × 高 × 深（米） |
| --- | --- | --- |
| `EQ-STK-101-001`（研发工作站） | [comparison-workstation.obj](frontend/public/sample-data/models/comparison-workstation.obj) | 1.60 × 1.35 × 0.80 |
| `EQ-STK-101-002`（热成像巡检仪） | [comparison-inspection-camera.obj](frontend/public/sample-data/models/comparison-inspection-camera.obj) | 0.32 × 0.30 × 0.40 |

按下节的资产详情导入流程，为这两台设备分别上传对应的 OBJ 文件，再到“房间设备清单”选择 STK-101，即可查看不同轮廓的缩略图；也可在“联系表”列勾选它们，预览并下载联系表。静态样例文件不会自动绑定或覆盖设备模型。开发服务器和正式构建均提供 `/sample-data/models/` 下的文件，无需远程 CDN。

[model-comparison.json](frontend/public/sample-data/models/model-comparison.json) 记录建议资产编号、文件 URL、顶点与三角面数量、包围盒及尺寸。两份模型的作者约定以米为单位，Y 轴向上、XZ 为地面，宽、高、深分别对应 X、Y、Z；这是虚构样例的设计说明，不是 OBJ 自带的单位信息。应用不会自动读取该清单或据此判定上传模型的真实单位；未知单位仍显示为“模型单位”，不能直接当作米或毫米。

**设备列表、资产详情和 SVG 联系表中的静态预览会分别自动适配画布，只能比较外观，不能用于同一世界比例下的大小比较或直接测量尺寸。** 联系表沿用这些缩略图，不会将模型按统一比例重新渲染；需要等比例比较时，必须保留原始几何尺寸，并先确认两份文件采用相同单位，不要分别归一化模型尺寸。

### 联动模型对比

按顺序准备、关联模型并进行对比：

1. 以 `admin` 或 `manager` 登录，在“资产借还与到期”→“设备登记与二维码标签”搜索 `EQ-STK-101-001` 和 `EQ-STK-101-002`，点击各自的设备名称进入详情（不要点“登记借还”）。在“三维模型”区域分别选择上表对应的 OBJ 样例，点击“导入模型”或“替换模型”。静态样例不会自动绑定；OBJ、STL 可预览，PLY 仅保留原文件，不能用于联动对比。
2. 回到首页打开“房间设备清单”，选择 STK-101，在独立的“联动模型对比”候选区恰好勾选这两台设备，再点“开始联动对比”。对比勾选与资产原文件批量下载／移动、联系表勾选相互独立。
3. 对比窗口默认显示“已联动视角”，旋转或缩放任一模型会同时调整两侧；切换“独立视角”可分别操作，重新联动时以左侧当前视角为准，“重置视角”恢复默认视角。两个模型共享世界尺度，不会分别归一化；文件未注明单位时不会推断米或毫米。此功能仅用于视觉观察，不自动检测几何差异，也不证明模型对应的实际物理尺寸。
4. 按需选择相应下载，注意三类文件不同：画廊卡片和资产详情“三维模型”区域的“下载原文件”是导入的**模型原文件**；房间设备清单下方表格的“上传/替换”“下载原文件”及批量 ZIP 针对**另行上传的资产原文件**，导入模型不会替代这项上传；表格“联系表”列勾选后，在下方预览并点“下载 SVG 联系表”，得到内嵌缩略图、可离线打开的 `设备联系表.svg`，它不是模型或资产原文件归档，也不是等比例测量图。

可在仓库根目录运行浏览器冒烟测试：

```bash
scripts/smoke_linked_model_comparison.sh
```

测试复用已安装的后端依赖、Python Playwright 和缓存 Chromium，默认构建前端；可传入输出目录，或用 `SMOKE_PYTHON`、`PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH` 指定运行环境。输出包含脱敏的 `report.json`、`run.log`、`exit-code.txt` 和局部页面截图；账号、口令、会话、服务地址、绝对路径及原始运行日志均不落入交付证据，临时数据库和日志退出时清理。烟测实际操作既有入口、联动/独立旋转和缩放、重置与重新联动，并校验共同尺度的投影、单模型预览、原文件下载及联系表离线打开。实际验收结果见 [验证记录](docs/linked-model-comparison-validation.md)。

### 联动模型对比恢复验证

从仓库根目录执行恢复烟测，需要 Python 3.11+、`backend/requirements.txt` 和 Python Playwright 依赖、已有前端构建（默认 `frontend/dist`），以及已安装且可启动的 Playwright Chromium。Node.js/npm 仅在需要安装前端依赖并重新构建时需要。恢复入口本身不安装 Python/Node 依赖、不构建前端、不下载浏览器；它自动启动并清理隔离后端，无需手动启动应用。以下示例将虚拟环境、pip/npm 缓存、临时数据及证据放在 `$TMPDIR`，并复用已有 Chromium 缓存：

```bash
export TMPDIR="${TMPDIR:-/tmp}"
export PIP_CACHE_DIR="$TMPDIR/spatial-hub-ci-recovery/pip-cache"
export npm_config_cache="$TMPDIR/spatial-hub-ci-recovery/npm-cache"
export PLAYWRIGHT_BROWSERS_PATH="${PLAYWRIGHT_BROWSERS_PATH:-$HOME/.cache/ms-playwright}"
python3 -m venv "$TMPDIR/venv/spatial-hub-ci-recovery"
source "$TMPDIR/venv/spatial-hub-ci-recovery/bin/activate"
python -m pip install -r backend/requirements.txt playwright
(cd frontend && npm ci && env -u GITHUB_ACTIONS npm run build)
python scripts/smoke_linked_comparison_recovery.py --output-dir "$TMPDIR/linked-comparison-recovery"
```

若 Chromium 缓存不在默认的 `$HOME/.cache/ms-playwright`，请将 `PLAYWRIGHT_BROWSERS_PATH` 设为已有缓存路径，或将 `PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH`（兼容变量 `SMOKE_CHROMIUM`）设为已有 Chromium 可执行文件；此恢复步骤不下载浏览器。输出目录可用 `--output-dir` 指定，也可用 `SMOKE_OUTPUT_DIR` 设置，或省略参数让脚本在 `$TMPDIR` 创建目录；支持兼容的位置输出目录，但不能与 `--output-dir` 同时使用。可用 `--static-dir` 或 `SMOKE_STATIC_DIR` 指向其他现有前端构建目录。完整参数见 `python scripts/smoke_linked_comparison_recovery.py --help`。结果目录包含脱敏的 `report.json`、`exit-code.txt` 和局部页面截图，不包含 shell 入口写出的 `run.log`；依赖、浏览器和构建未变化时，可激活同一虚拟环境并保留浏览器缓存设置后直接重跑烟测。

### 联动模型对比 CI 失败复盘

2026 年 12 月 14 日核对了两次失败运行及其提交 SHA：[#114 `b5c8681`](https://github.com/zhyzx35607/spatial-asset-hub/actions/runs/49347251155) 的浏览器烟测错误地拿详情页预览与联系表 PNG 比较；它们不是同一数据源。修复后测试从上传响应的 `thumbnail_url` 读取预期缩略图，并保留联系表内嵌 PNG 字节相等、原文件下载字节相等和联系表离线打开断言。随后 [#115 `42fe790`](https://github.com/zhyzx35607/spatial-asset-hub/actions/runs/49358668684) 的浏览器步骤尚未进入测试，就因 `playwright install --with-deps chromium` 在 apt 系统包下载阶段耗尽 6 分钟 job 限时而取消；现改为只安装 Chromium 浏览器，不在该 job 更新系统包。没有删除 CI job、测试、失败阻断或 Pages 对四个检查的依赖。完整日志链接、各 job 结果和 SHA 见[验证记录](docs/linked-model-comparison-validation.md)。

从仓库根目录按 `.github/workflows/ci.yml` 复现全部 CI 命令（需 Python、Node/npm 和 Playwright 支持的 Chromium 环境）：

```bash
pip install -r backend/requirements.txt
(cd backend && pytest -v)
python -m pytest tests/test_asset_labels.py tests/test_label_sheet.py -q
pip install -r examples/asset_labels/requirements-smoke.txt
python scripts/smoke-asset-labels.py
(cd backend && ruff check --select E9,F63,F7,F82 app tests benchmarks)
(cd backend && python -m benchmarks.dxf_suite --output ../docs/dxf-benchmark-ci.json)
(cd frontend && npm ci)
(cd frontend && npm run test)
(cd frontend && npm run build)
(cd spatial_backend/triangle_bvh && python -m compileall -q bvh_core)
(cd spatial_backend/triangle_bvh && python -m unittest discover -s tests -v)
(cd spatial_backend/triangle_bvh && python -m bvh_core verify --seed 55 --triangles 20000 --queries 2000)
pip install -r backend/requirements.txt playwright
python -m playwright install chromium
(cd frontend && npm ci)
(cd frontend && env -u GITHUB_ACTIONS npm run build)
SMOKE_SKIP_BUILD=1 TMPDIR="${RUNNER_TEMP:-/tmp}" scripts/smoke_linked_model_comparison.sh "${RUNNER_TEMP:-/tmp}/linked-model-comparison"
TMPDIR="${RUNNER_TEMP:-/tmp}" python scripts/smoke_scene_asset_gallery.py
TMPDIR="${RUNNER_TEMP:-/tmp}" python scripts/smoke_asset_filter.py
TMPDIR="${RUNNER_TEMP:-/tmp}" SMOKE_STATIC_DIR="$(pwd)/frontend/dist" python scripts/smoke_asset_contact_sheet.py "${RUNNER_TEMP:-/tmp}/asset-contact-sheet-smoke"
TMPDIR="${RUNNER_TEMP:-/tmp}" python scripts/smoke_asset_preview_catalog.py
TMPDIR="${RUNNER_TEMP:-/tmp}" python scripts/smoke_asset_type_inventory.py
TMPDIR="${RUNNER_TEMP:-/tmp}" python scripts/smoke_asset_duplicate_review.py
TMPDIR="${RUNNER_TEMP:-/tmp}" python scripts/smoke_gltf_dependency_check.py
```

历史 PR #19 的本地完整工作流记录为：后端 192 项通过，资产标签测试 9 项通过且 PDF/二维码烟测成功，前端 106 项通过并构建成功，BVH 6 项通过且合成查询验证为 `ok`；当时的联动浏览器烟测报告为 `passed`（15/15）。这些数字属于历史 #19，不是本次任务的完整 CI 结果，也不证明 GitHub Actions 全绿。

2026 年 12 月 16 日，在当前主线基线提交 `e8b6844` 上另用上述恢复入口完成一次本地浏览器烟测：`$TMPDIR/linked-comparison-recovery-baseline/report.json` 为 `passed`，15 项检查全部通过。这只记录该基线的本地烟测结果；完整 CI 及远端检查状态仍以[验证记录](docs/linked-model-comparison-validation.md)和对应 SHA 的 GitHub Actions 为准。

### 生成图片与模型联系表

图片沿用已有的资产原文件上传入口：以 `admin` 或 `manager` 登录，在“房间设备清单”选择房间，在设备所在行的“原文件”列点击“上传/替换”，选择 PNG、JPEG 等图片（也支持 WebP、GIF、BMP、TIFF）。Pillow 图片预览处理上限为 20,000,000 像素；超出上限时不提供图片预览，但已上传的原文件仍可下载。再勾选该行的“联系表”，清单下方即显示图片缩略图、设备名称和资产编号；同一设备同时有图片原文件和模型预览时，联系表优先使用图片。点击联系表中的设备名称或缩略图可打开原资产详情。图片无需导入“三维模型”，也不会替换关联的模型原文件；“下载 SVG 联系表”仍将图片内嵌，下载后可离线查看，打开详情链接则仍需访问并登录原应用。

“联系表”表头的“全选当前结果”复选框可一次选择当前筛选结果中的全部资产，包括仅有模型预览或没有预览图的设备，适合生成完整的预览总览。“全选图片”仍只选择当前可见且有图片预览（`image_preview`）的资产。取消勾选只移除对应的当前可见资产，保留被标签筛选隐藏的选择；取消“全选图片”也保留逐项勾选的仅模型设备。这些操作均不改变打印标签、原文件下载或批量移动的选择。

在仓库根目录复制运行“安装与一键运行”中的 Docker Compose 命令，打开 <http://localhost:8000/auth/login?next=/> 并以 `demo-admin` 登录；也可按“本地开发”启动后访问 <http://localhost:5173/auth/login?next=/>。演示设备未预置模型，下面的 A105 人工操作示例适用于尚未上传图片原文件的设备，用同一份仓库内的虚构 OBJ 样例准备两台设备，仅验证批量生成，不用于外观或尺寸对照，也不需要真实资产资料。

1. 在“资产借还与到期”的“设备登记与二维码标签”中，分别搜索 `EQ-A105-001`（Edge AI Workstation）和 `EQ-A105-002`（Thermal Inspection Camera），点击设备名称进入资产详情。
2. 为这两台设备分别选择 [workstation.obj](backend/sample_data/models/workstation.obj)，点击“导入模型”或“替换模型”，确认详情页均出现预览图。若之前给第二台设备导入过 `camera.ply`，本示例需要将它替换为 `workstation.obj`；两个设备共用同一份演示模型仅用于验证联系表。
3. 回到首页，打开顶部“房间设备清单”，将“当前房间”设为 A105，并选择“全部设备”。在表格的“联系表”列逐项勾选 `EQ-A105-001` 和 `EQ-A105-002`；此模型示例不使用“全选图片”，也不要使用打印标签或批量移动的勾选框。
4. 清单下方的“设备联系表”随选择立即显示两张卡片，包含模型缩略图、设备名称和资产编号，无需再点击生成按钮。点击“下载 SVG 联系表”，保存 `设备联系表.svg`；图片内嵌在 SVG 中，可在浏览器离线打开查看。

既没有可预览图片原文件、也没有可用模型缩略图的设备仍可加入联系表，卡片以“暂无预览图”占位；OBJ 或 STL 才能提供模型缩略图。未选择设备时不能下载。联系表选择仅作用于当前清单，切换房间或状态筛选会清空选择。

### 导出可离线搜索的 HTML 缩略图目录

在首页顶部打开“房间设备清单”，选择房间及需要的筛选条件，在设备表格“联系表”列勾选要导出的设备，或使用“全选当前结果”一次加入当前结果中的全部设备（包括仅有模型预览或没有预览图的设备）。清单下方“设备联系表”随选择更新，点击“下载离线 HTML 目录”保存 `设备预览目录.html`。用浏览器直接打开该文件，即可离线按设备名称搜索所选设备，并查看缩略图、资产编号、房间、类型、状态、标签、序列号和已有模型信息。名称搜索忽略大小写，清空搜索恢复全部条目；导出只读取预览图，不修改图片或模型源文件。

没有预览图的条目显示“暂无预览图”；读取预览图失败时显示“预览图无法读取，未嵌入”，其他设备仍正常导出。预览图、样式和搜索脚本均嵌入 HTML，不需要联网或保持原应用运行；目录只包含本次所选设备的预览和基本信息，不含图片或模型原文件，也不提供离线编辑或三维交互。它是导出时的快照，不会自动跟随原清单更新，不能替代原文件备份。

脱敏合成示例的数据与说明见 [examples/asset_contact_sheet/](examples/asset_contact_sheet/README.md)，真实烟测会读取其中的 `assets.json`；仓库不预置导出的 HTML。先完成下文的依赖安装与 API 生产前端构建，并确认 `TMPDIR` 是仓库外已存在且可写的临时目录，再从仓库根目录运行以下一条命令生成示例：

```bash
TMPDIR="${TMPDIR:-/tmp}" python scripts/smoke_asset_contact_sheet.py
```

命令同时验证 SVG 联系表和离线 HTML 目录；完成后可用浏览器直接打开 `${TMPDIR:-/tmp}/asset-contact-sheet-smoke/catalog/asset-preview-catalog.html`。烟测使用临时生成的 PNG/JPEG 图片，真实登录、上传并导出目录，在禁网浏览器中验证名称搜索、元数据和缺图提示，并核对导出前后的原文件下载字节及源文件 SHA-256。仍可用 `TMPDIR="${TMPDIR:-/tmp}" python scripts/smoke_asset_preview_catalog.py` 单独验证 HTML 目录，其产物保留在 `${TMPDIR:-/tmp}/asset-preview-catalog-smoke/`。

联系表与离线目录真实浏览器冒烟测试（在仓库根目录运行，需要 Python、Node.js/npm 和本机已有的 Chromium；先准备依赖与 API 生产前端，`TMPDIR` 必须为仓库外已存在且可写的临时目录，烟测使用隔离的临时数据库并自动启动、清理后端）：

```bash
export TMPDIR="${TMPDIR:-/tmp}"
mkdir -p "$TMPDIR/venv/spatial-hub-ui-smoke"
python3 -m venv "$TMPDIR/venv/spatial-hub-ui-smoke"
source "$TMPDIR/venv/spatial-hub-ui-smoke/bin/activate"
python -m pip install -r backend/requirements.txt playwright
(cd frontend && npm ci && env -u GITHUB_ACTIONS npm run build)
python scripts/smoke_asset_contact_sheet.py
```

该入口自动定位当前 Python 环境中的 Playwright，并复用本机已安装的 Chromium；烟测本身不安装依赖、不构建前端，也不下载浏览器。若缓存不在默认位置，可先设置 `PLAYWRIGHT_BROWSERS_PATH`，或用 `PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH` 指向已安装的 Chromium。默认复用 `frontend/dist`，也可设置 `SMOKE_STATIC_DIR` 指向其他已有的 API 生产构建目录。再次运行时只需激活同一虚拟环境；依赖和前端未变时，可跳过上述安装与构建命令。

该入口先通过真实页面登录、上传临时 PNG/JPEG 资产原文件并使用“全选图片”加入联系表，检查缩略图实际解码、设备名称和编号、名称及缩略图打开原资产详情，以及下载 SVG 的图片内嵌和离线可见性；再验证包含缺图条目的离线 HTML 目录，同时检查浏览器控制台错误和页面异常。数据库、测试图片和后端日志写入 `$TMPDIR` 下独立的临时工作目录，结束时自动清理；验证产物保留在 `$TMPDIR/asset-contact-sheet-smoke/`，包括 `contact-sheet.svg`、`contact-sheet.png`、`contact-sheet-ui.png`、`report.json`、`browser-errors.json` 及 `catalog/` 下的 HTML、报告和截图。PNG 截图仅为验证证据，界面下载格式分别为 SVG 联系表和 HTML 目录。

原有的模型联系表冒烟测试保留，可在同一虚拟环境中单独运行：

```bash
export PYTHON="$(command -v python)"
export SMOKE_PLAYWRIGHT_MODULE="$(python -c 'from pathlib import Path; import playwright; print(Path(playwright.__file__).parent / "driver/package/index.mjs")')"
node frontend/smoke/asset-contact-sheet.mjs "$TMPDIR/asset-contact-sheet-model-smoke"
```

这个 Node.js 入口同样仅使用预构建前端并复用已有浏览器，使用 `PLAYWRIGHT_BROWSERS_PATH`、`PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH` 或兼容变量 `SMOKE_CHROMIUM` 自定义浏览器位置。`SMOKE_PLAYWRIGHT_MODULE` 复用 Python Playwright 自带的 JavaScript 模块，无需另装前端 Playwright 依赖。

模型烟测与上述 A105 人工示例不同：脚本通过真实上传表单为 `EQ-STK-101-001` 和 `EQ-STK-101-002` 导入不同的可预览模型，使用 `backend/sample_data/models/workstation.obj` 和由 `camera.ply` 临时转换的 OBJ，而非新增的 `comparison-*.obj` 对照样例。随后勾选联系表并下载，再离线打开 SVG，验证内嵌缩略图、设备名称和编号；不验证统一比例下的模型尺寸。模型烟测同样在结束时清理 `$TMPDIR` 下的临时数据库、模型夹具和日志，验证产物保留在 `$TMPDIR/asset-contact-sheet-model-smoke/`，包括下载的 `contact-sheet.svg`、离线渲染证据 `contact-sheet.png`、页面截图 `contact-sheet-ui.png`、`report.json` 和 `browser-errors.json`；PNG 仅为测试证据，界面下载格式仍为 SVG。

原有的单设备模型预览冒烟测试仍可在同一虚拟环境中单独运行：

```bash
(cd frontend && npm run build)
python scripts/smoke_asset_model_preview_ui.py
```

该 Python 脚本同样复用已有浏览器，自定义可执行文件时使用 `PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH`；前端未变时可跳过构建。真实页面截图保存在 `artifacts/asset-model-preview-ui/`。

## 管理资产标签

在“资产借还与到期”的“设备登记与二维码标签”中搜索设备，点击设备名称打开资产详情页，在“资产标签”区域查看标签。`admin` 和 `manager` 可添加、编辑或删除标签；其他已登录角色仅可查看。空白标签会被忽略，重复标签会合并；每台资产最多保存 100 个标签，每个标签最多 100 个字符。标签保存在 SQLite 中，应用重启后仍会保留。

## 资产目录筛选

在“资产借还与到期”的“设备登记与二维码标签”中，可组合使用设备状态、资产类型、标签、文件格式、预览状态、房间和“搜索设备”筛选。文件格式按资产关联模型文件的扩展名缩小结果；预览状态可查找已有可用预览或尚无可用预览的资产。多个条件同时设置时采用同时匹配（AND），仅显示符合全部条件的设备。列表会实时显示当前筛选结果数量；调整任一条件后，结果和数量会随之更新。

点击“清除筛选”可将这些筛选条件恢复为默认值并重新显示完整目录；若只需放宽部分条件，可将对应筛选恢复为“全部”，其余条件会继续生效。没有匹配资产时显示“没有符合筛选条件的设备。”，可调整或清除筛选条件后重试。筛选只改变列表展示范围，不修改资产、标签或文件。点击设备名称仍可打开原有资产详情，已关联模型的预览与原文件下载沿用原入口和权限；“房间设备清单”中的资产原文件单项下载、批量 ZIP 下载和标签打印也保持原有流程。

设备登记列表通过 `GET /api/equipment-checkout/assets` 查询，支持 `file_format` 和 `preview_status`，也可与设备状态、类型、标签及搜索词组合使用。例如，查找 OBJ 格式且尚无预览的资产：

```text
GET /api/equipment-checkout/assets?file_format=OBJ&preview_status=missing
```

`file_format` 按关联模型文件扩展名匹配（不区分大小写，可带前导点）；`preview_status=available` 表示已有可用预览，`preview_status=missing` 表示没有可用预览，包括未上传模型或不支持生成预览的格式。多个条件同时匹配，没有结果时返回空数组 `[]`。页面的“清除筛选”会清空条件并重新加载完整列表。

从仓库根目录运行真实应用入口的资产格式与预览筛选冒烟测试：

```bash
python scripts/smoke_asset_library_filters.py
```

该脚本启动隔离的本地应用，使用合成 OBJ、STL、PLY 与无模型资产检查筛选、数量、空结果和清除恢复；需先在 `frontend` 目录构建前端，并在当前 Python 环境安装后端依赖与 Playwright。脚本复用已安装的 Chromium，不会下载浏览器。

需要直接验证正式筛选 API 与“仅导出匹配资产”行为时，运行无浏览器的 API 冒烟测试：

```bash
python scripts/smoke_spatial_format_filter.py
```

脚本用临时 SQLite 数据库、临时模型目录和合成资产启动隔离 FastAPI 应用，并覆盖 `GET /api/equipment-checkout/assets` 与 `POST /api/assets/inventory/export.csv`。成功输出应显示 8 组匹配数 `4, 1, 1, 1, 2, 2, 0, 1`、1 组无匹配；每组导出只含匹配资产，空结果返回 `[]` 且 CSV 仅有六列表头。运行前后会对 `examples/format_filter/` 下所有输入文件的相对路径集合和 SHA-256 内容摘要作全量比较。

## 房间设备清单按标签筛选

在首页打开“房间设备清单”，选择房间；先按需选择设备状态，再在“按标签筛选”中勾选一个或多个标签。多标签采用任一匹配：设备带有至少一个已选标签就会显示；取消所有标签后恢复当前清单。房间设备清单没有文本搜索框；如需按名称、编号或借用人查找，可在“资产借还与到期”的“设备登记与二维码标签”区域使用“搜索设备”。

筛选后可在设备行点击“下载原文件”单独下载资产原文件；勾选资产后点击“导出所选交接资产包”批量导出原文件、模型及 `清单.csv`。上方画廊的“下载所选模型 ZIP”是独立的模型下载。旧资产原文件批量 API 仍保留，但不是当前清单的批量入口。二维码标签打印使用独立的标签勾选框和“打印所选标签”按钮。

## 导出正式资产清单 CSV

登录首页后打开“房间设备清单”，选择房间，按需设置设备状态和“按标签筛选”，然后点击“导出资产清单 CSV”。导出范围是当前房间按状态和标签筛选后显示的全部设备，无需勾选。多个标签采用任一匹配，清单中的设备顺序会用于 CSV 行顺序。加载中、正在导出或没有匹配设备时按钮不可用，筛选结果为空时不会扩大导出范围。

CSV 下载文件名为 `资产清单.csv`，编码为带 UTF-8 BOM 的 UTF-8，行结束符为 CRLF。每行记录设备和关联三维模型的元数据，原始文件内容不会进入 CSV，导出过程不会修改资产、模型或源文件。字段如下。

| 字段 | 含义 |
| --- | --- |
| `资产编号` | 设备的资产编号 |
| `资产名称` | 设备名称 |
| `文件名` | 关联三维模型的原始文件名，没有模型时为空 |
| `文件格式` | 模型文件扩展名的大写形式，没有扩展名时为 `未知格式`，没有模型时为空 |
| `文件大小（字节）` | 关联三维模型原始字节数，没有模型时为空 |
| `当前预览状态` | 有三角形数据时为 `可预览`，有模型但没有三角形数据时为 `不可预览`，没有模型时为 `无模型` |

接口地址为 `POST /api/assets/inventory/export.csv`。请求体使用 `asset_ids` 数组，最多接收 1000 个资产编号。服务端会去重并保留每个编号首次出现的位置，未知资产编号不会生成数据行。空数组仍返回包含上述六列表头的 CSV。

```bash
curl -X POST 'http://localhost:8000/api/assets/inventory/export.csv' \
  -H 'Content-Type: application/json' \
  -d '{"asset_ids":["EQ-A105-001","EQ-STK-101-002"]}' \
  -o '资产清单.csv'
```

接口允许 `admin`、`manager`、`requester` 和 `auditor` 角色，调用时需要登录会话。浏览器页面会按当前房间设备清单的可见设备编号发起同一接口请求。

要验证接口、字段编码和真实浏览器下载，可在仓库根目录安装后端依赖、Playwright 以及前端依赖并构建前端。机器上需要已有可启动的 Chromium，脚本不会下载浏览器。

```bash
python -m pip install -r backend/requirements.txt playwright
(cd frontend && npm ci && npm run build)
python scripts/smoke_asset_inventory_export.py
```

## 房间设备清单按文件类型汇总

在首页打开“房间设备清单”，点击“刷新清单”以重新读取资源信息；上传或替换资产原文件、更新三维模型后，刷新可查看最新汇总。在“按文件类型汇总”面板中选择文件类型，下方显示匹配数量及资源名称、资产编号和相对路径；没有匹配项时面板会明确提示无匹配资源。点击“导出当前筛选 CSV”仅导出当前文件类型筛选结果。

CSV 每行对应一项资源，表头为 `文件类型`、`资源名称`、`资产编号`、`文件名`、`相对路径`、`资源类别`。面板读取全部资产原文件及三维模型元数据，不读取或导出文件内容；导出路径为应用内相对路由，不暴露服务器绝对路径。汇总、筛选和导出均为只读操作，不会修改、移动或删除原始资产文件；CSV 字段会按 CSV 格式转义，并防止文本内容被表格软件解释为公式。

## 批量打印资产二维码标签

`admin` 或 `manager` 角色可预览和导出标签 PDF。以下步骤使用演示管理员账号 `demo-admin`。

1. 在“资产借还与到期”页面将房间设为 A105，勾选 `EQ-A105-001`。切换到 STK-101，再勾选 `EQ-STK-101-002` 和 `EQ-STK-101-004`。切换房间会保留已选设备，页面应显示“已勾选 3 台”。
2. 点击“打印所选标签”。如需用手机扫码，在“应用访问地址”填入手机可访问的局域网应用地址（如 `http://192.168.1.20:8000`，请换成实际地址）或正式应用网址。
3. 选择“A4/Letter 网格”和 A4 纸张，保留默认标签尺寸 63.5 × 29.7 毫米，将“首张标签位置”设为 26。默认每页 27 格，预览第 1 页使用第 26、27 格，点击“下一页”可查看第 2 页第 1 格的第三张标签。
4. 点击“下载 PDF”，或选择“浏览器打印 / 另存为 PDF”。浏览器打印时选择对应纸张尺寸、100% 缩放并关闭页眉页脚。打印前可对照标签纸检查尺寸、间距和页边距。
5. 用手机扫描标签，按提示登录后即可在账号权限范围内打开对应资产详情。二维码仅编码由应用访问地址和资产编号组成的资产详情链接。

也可从资产详情页打开单台设备的标签打印窗口。版式支持 A4、Letter 和单张标签，单张默认尺寸为 50 × 30 毫米。“标签尺寸”提供 40 × 20、50 × 30、70 × 40 毫米预设，也可自定义宽高。资产名称和编号可按需显示。

## 上传、单项下载与批量素材归档

在首页打开“房间设备清单”，按需选择房间、设备状态或标签，在下方表格使用设备行内的资产原文件操作。当前批量交接入口是“导出所选交接资产包”，ZIP 同时收录所选资产已有的资产原文件和三维模型，并附 `清单.csv`；上方画廊的“下载所选模型 ZIP”只包含所选模型原文件。以下 `asset-original-files.zip` 与 `导出说明.csv` 则说明仍保留的旧资产原文件批量 API，不是当前清单的批量按钮：

### 所选资产原文件与预览打包下载

在首页打开“房间设备清单”，于下方设备表格勾选多项资产，然后点击“下载所选资产包”，即可下载 `asset-selected-bundle.zip`。页面会在下载完成后提示缺少预览图的资产编号；没有可用预览时仍会导出原文件。ZIP 按资产名称组织独立目录，并附顺序号和资产编号以区分重名；每个目录收录已有的资产原文件，以及可生成的 PNG 预览。也可调用 `POST /api/assets/selected-bundle`（JSON 请求体为 `{"asset_ids":["EQ-STK-101-001"]}`）；响应头 `X-Missing-Preview-Asset-Ids` 会列出缺少预览的资产编号，`X-Missing-Asset-Ids` 列出原文件缺失的资产。单项预览与资产原文件下载入口仍保留；此包不包含三维模型，与上方“导出所选交接资产包”的内容不同。

### 按内容审查重复资源

在首页打开“房间设备清单”，点击“审查重复原文件”展开分组面板。扫描对象是资产原文件，不包含三维模型；只有文件大小和 SHA-256 内容摘要都相同的原文件才会被归为一组，文件名和存储位置不同不会影响匹配。每组列出大小、摘要、资产编号、文件名和应用内原文件路径，点击面板中的“下载 CSV”即可导出人工核对清单。重复只表示文件内容相同，不代表资产记录重复；审查为只读操作，不会自动删除、替换或移动文件。

脱敏合成样例位于 `examples/duplicate_assets/`：两个校准记录文件内容一致，另一个内容不同；`duplicate-review.csv` 展示导出字段和应用内路径格式。样例不会被自动导入资产库。

专项冒烟脚本会启动真实 FastAPI 服务，构建前端通过本机 Chromium 登录并操作审查面板，使用临时 SQLite 数据库和样例文件验证相同内容归组、不同内容不误报、CSV 下载及源文件未变。运行需 Python 3.11+、`backend/requirements.txt` 依赖、Playwright 和可用的 Chromium；脚本不会下载浏览器。先安装依赖并构建 API 版前端：

```bash
python -m pip install -r backend/requirements.txt playwright
cd frontend && env -u GITHUB_ACTIONS npm ci && env -u GITHUB_ACTIONS npm run build
cd ..
python scripts/smoke_asset_duplicate_review.py
```

### 按内容审查重复空间模型

在首页打开“房间设备清单”标签页，点击“审查已存储三维模型重复项”进入空间模型重复审查。审查对象仅限应用中已上传并保存的 OBJ、STL、PLY 三维模型，不会扫描任意主机文件系统目录，也不包含另行上传的资产原文件。只有模型原始字节的 SHA-256 摘要和字节数都相同才会归入同一重复组，文件名或格式不同不影响内容匹配。

界面及导出 CSV 的字段为 `重复组`、`SHA-256`、`重复数量`、`模型名称`、`格式`、`文件大小（字节）`、`处理建议` 和 `路径`。每组标注一项“建议保留”，其余标注为“清理候选”；这些标记仅供人工核对，清理前应由人员检查相关资产及模型用途。`路径` 为应用内模型下载路径，格式为 `/api/asset-models/{model_id}/download`。面板对应的只读接口为：

```text
GET /api/assets/spatial-model-duplicate-review
```

该审查只读取应用已保存的模型内容，不会删除、替换或移动任何模型，也不会改动数据库中的模型记录。合成样例及报告样式位于 `examples/duplicate_assets/`，其中的示例文件不会自动导入资产库。专项冒烟检查会启动应用并验证空间模型重复分组和报告内容，命令为：

```bash
python scripts/smoke_spatial_duplicate_assets.py
```

1. `admin` 或 `manager` 可点击“上传/替换”选择设备原文件；再次上传会替换该设备已保存的文件。单个文件上限为 50 MiB，不限制扩展名，应用按原始字节保存。
2. 已登录的 `admin`、`manager`、`requester` 和 `auditor` 可点击“下载原文件”直接下载单台设备文件。没有原文件时会提示无法下载。
3. 旧版页面曾通过“下载所选原文件”调用该 API：表头复选框“选择当前可见设备”可快速选择当前显示的设备，行级复选框用于逐项调整。接口要求至少选择一项，最多接收 1000 个资产编号；空选择会被拒绝。当前页面请使用“导出所选交接资产包”。

旧批量 API 返回的 `asset-original-files.zip` 内含有原始文件的资产文件及 `导出说明.csv`。文件内容保持上传时的原始字节；文件名采用 `序号-资产编号-原文件名`（例如 `0001-EQ-STK-101-001-inspection.obj`），同名原文件也不会互相覆盖。CSV 使用 UTF-8 编码并包含每个请求资产的一行，列如下：

| CSV 列 | 内容 |
| --- | --- |
| `资产编号` | 请求归档的资产编号。 |
| `资产名称` | 当前资产名称；资产不存在时留空。 |
| `标签` | 当前资产标签，以顿号分隔；无标签时留空。 |
| `来源/房间` | 当前房间编码和名称，格式为“编码 · 名称”；未分配房间时为“未分配”。 |
| `详情链接` | 应用内相对链接 `/assets/{资产编号}`，资产编号经过 URL 编码。 |
| `归档文件名` | 已写入 ZIP 的文件名；未导出时留空。 |
| `导出状态` | `已导出`、`尚未上传原文件` 或 `资产不存在`。 |

因此，可根据 `导出状态` 找出缺失文件；“尚未上传原文件”和“资产不存在”的项目也会保留在 CSV 中。旧版页面完成批量下载后会显示已导出数量和未导出的资产编号；筛选或切换房间后，已勾选但暂时隐藏的设备仍会包含在该旧版批量下载中。

对应的登录后 HTTP 接口为：`PUT /api/assets/{asset_id}/original-file`（multipart 字段 `file`，仅 `admin`、`manager` 可上传或替换）、`GET /api/assets/{asset_id}/original-file`（下载单项文件），以及仍保留的旧批量接口 `POST /api/assets/original-files/batch-download`（JSON 请求体 `{"asset_ids":["EQ-STK-101-001"]}`，返回仅含资产原文件的 ZIP）。批量响应的 `X-Exported-Count` 和 `X-Missing-Asset-Ids` 标头分别提供导出数量和未导出的资产编号；空选择会返回 HTTP 400。当前房间设备清单的批量交接按钮使用新的交接包导出功能。

`examples/asset_download/` 提供三个不含真实资产信息的最小几何示例，可用于演示上传和下载：`sample-triangle.obj`、ASCII 格式的 `sample-triangle.stl`，以及 glTF 2.0 JSON 格式的 `sample-triangle.gltf`。这些示例展示常见格式，不构成扩展名限制。

可运行 HTTP 冒烟脚本验收上传、单项下载和旧批量 API 归档。脚本会启动使用临时数据库的 FastAPI，通过接口上传脱敏样例并下载 ZIP，核对原始字节、格式、同名文件区分、`导出说明.csv` 七列内容及缺失状态，同时检查空选择会被拒绝。脚本默认将验证报告打印到标准输出；使用 `--output` 可另存 JSON 报告：

```bash
export TMPDIR="${TMPDIR:-/tmp}"
mkdir -p "$TMPDIR/venv/asset-bundle-download"
python3 -m venv "$TMPDIR/venv/asset-bundle-download"
source "$TMPDIR/venv/asset-bundle-download/bin/activate"
python -m pip install -r backend/requirements.txt
python scripts/smoke_asset_bundle_download.py --output "$TMPDIR/asset-bundle-download/verification.json"
```

该脚本不需要构建前端或安装浏览器；其 JSON 报告会写入 `$TMPDIR/asset-bundle-download/verification.json`。

## 导出资产交接包

1. 在首页打开“房间设备清单”，选择要交接的设备，然后点击“导出所选交接资产包”。
2. 下载的 ZIP 在 `资源/` 中收录所选资产已有的原文件和三维模型；`清单.csv` 按资源分别列出资产编号、名称、类型、序列号、标签、房间、资源类别、原文件名、归档相对路径、媒体类型或格式及状态。
3. 交付前核对清单中的状态和归档路径。缺少原文件或模型的资产仍会在清单中注明；重名资源会保存到不同归档路径。导出不会修改源文件。
4. 登录后也可调用 `POST /api/assets/handoff-pack`，JSON 请求体为 `{"asset_ids":["EQ-STK-101-001"]}`；仅 `admin`、`manager`、`requester` 和 `auditor` 可访问，最多接收 1000 个资产编号，空选择返回 HTTP 400。响应为 `asset-handoff-pack.zip`；`X-Exported-Count` 表示已归档文件数，`X-Missing-Count` 表示缺失资源项数，`X-Missing-Asset-Ids` 列出至少有一项资源缺失的资产编号。

## 借出、延期与归还

1. 登录管理员后打开“资产借还与到期”，按园区、楼栋、楼层、房间或资产编号筛选设备。列表中的“借用状态”会显示“可借用”“借出中”或“已逾期”；借出设备同时显示当前借用人和预计归还日期。
2. 在设备行点击“登记借还”打开详情，再选择“登记借出”，填写借用人、联系方式或备注和预计归还日期。借出时间由应用记录，保存后列表立即显示当前借用人。
3. 借出期间需要延长使用时间时，在同一资产详情编辑预计归还日期并保存。修改只影响当前借用记录，不会删除原借出时间或历史记录；日期早于今天时，列表会进入“已逾期”筛选。
4. 设备归还时选择“登记归还”，填写归还说明后保存；实际归还时间由应用记录。资产会恢复为可借用，下一次借出前不会复用上一条当前记录。
5. 在资产详情的“借还历史”中按时间查看每次借出、延期和归还信息。归还后的记录仍可查询；应用重启后再次打开同一资产，历史和当前状态应保持一致。

借还记录不包含审批流。借用人可以是姓名、部门或团队名称，联系方式和备注用于现场交接说明。资产列表的空间筛选与借用状态筛选可以同时使用，方便先定位房间再查找逾期设备。

## 功能验证

可按以下步骤验证完整借还状态及历史在服务重启后保持一致：

1. 登录管理员账号，创建或选择一台演示资产，记下资产编号和房间。
2. 在资产详情登记借出，填写借用人和未来的预计归还日期。回到资产列表选择“在借”，确认借用人和日期已显示。
3. 将预计归还日期改为过去日期，选择“逾期”，确认该资产出现在筛选结果中。
4. 登记归还并填写说明，确认状态恢复为可借用，再检查详情中的借出、延期和归还历史。
5. 重启后端并重新打开资产列表和详情，确认房间、当前状态和历史记录仍然一致。

后端与前端测试使用临时 SQLite 数据库，不会覆盖开发数据：

```bash
export TMPDIR="${TMPDIR:-/tmp}"
mkdir -p "$TMPDIR/venv/checks"
python3 -m venv "$TMPDIR/venv/checks"
source "$TMPDIR/venv/checks/bin/activate"
python -m pip install -r backend/requirements.txt
(cd backend && python -m pytest -q)
(cd frontend && npm ci && npm run test && npm run build)
```

资产标签端到端演示和二维码验证步骤见 [`examples/asset_labels/README.md`](examples/asset_labels/README.md)。

## 本地开发

需要 Python 3.11+（Docker 与持续集成使用 3.12）、Node.js 22 和 npm。以下命令均从仓库根目录开始；后端依赖由 `backend/requirements.txt` 安装，前端依赖按 `frontend/package-lock.json` 锁定版本安装。

在第一个终端启动后端：

```bash
export TMPDIR="${TMPDIR:-/tmp}"
mkdir -p "$TMPDIR/venv/spatial-asset-hub"
python3 -m venv "$TMPDIR/venv/spatial-asset-hub"
source "$TMPDIR/venv/spatial-asset-hub/bin/activate"
python -m pip install -r backend/requirements.txt
export SPATIAL_HUB_SESSION_SECRET="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
export SPATIAL_HUB_AUTH_USERS_JSON='{"demo-admin":{"password":"demo-admin-pass-local-only","role":"admin"},"demo-user1":{"password":"demo-user1-pass-local-only","role":"requester"}}'
export SPATIAL_HUB_COOKIE_SECURE=false
uvicorn app.main:app --app-dir backend --reload --host 0.0.0.0 --port 8000
```

在第二个终端回到仓库根目录后启动前端：

```bash
cd frontend
npm ci
npm run dev -- --host 0.0.0.0
```

前端开发地址为 <http://localhost:5173>；登录可访问 <http://localhost:5173/auth/login?next=/>，认证请求由 Vite 转发至后端。后端接口文档为 <http://localhost:8000/docs>。如需手机访问，把前端命令中的监听地址保留为 `0.0.0.0`，并在同一局域网中使用开发机的实际地址。

默认开发数据库为 `backend/spatial_asset_hub.db`，重启后保留数据；如需隔离数据，可在启动后端前设置已有的 `SPATIAL_HUB_DB_PATH`。glTF 配套文件默认放在 `backend/model-files/<model_id>/`；若更改数据库位置，默认配套根目录也随之变为该数据库所在目录下的 `model-files/`，也可在启动前用 `SPATIAL_HUB_MODEL_FILES_ROOT` 明确指定配套根目录。建议为自定义路径使用绝对路径，且不要将真实业务资料加入仓库。以上演示账号、口令与非安全 Cookie 仅适用于本机开发。

## 保养计划、周期与历史

“保养计划与到期清单”用于安排预防性保养，与“设备报修与维修记录”中的故障维修工单分开管理。计划记录关联设备，包含计划日期、保养周期（天）、上次维护日期、维护说明和负责人；设备类别来自资产台账的设备类型。待保养计划可编辑，完成记录会保留完成时间、经办人和完成说明，下一次计划与本次记录关联，不会覆盖此前的保养历史。

### 操作示例

1. 登录后打开“保养计划与到期清单”，点击“新增保养安排”，选择设备，填写下次保养日期、周期（例如 `30` 天）、可选的上次维护日期、维护说明和负责人，然后保存。
2. 用日期范围、空间、设备类别和到期状态缩小清单；到期状态可查看即将到期或已逾期计划，也可按待保养、已完成或全部状态查看。日期范围、空间、类别和状态可以组合筛选。
3. 保养完成时，在对应计划点击“标记完成”，填写本次完成说明并确认。系统会将本次计划标记为已完成并保留历史，同时从完成日期起按该计划的周期自动生成下一条待保养计划；无需手动新增下一条计划。
4. 点击“下载筛选结果 CSV”，导出与当前日期范围、空间、设备类别及状态筛选一致的计划清单。需要查看单台设备的保养安排和完成历史时，可从清单打开该设备。

### 接口摘要

- `GET /api/maintenance-calendar` 查询保养计划，支持 `from_date`、`to_date`、`room_id`、`asset_type`、`due_status` 和 `status` 筛选。
- `GET /api/maintenance-calendar/export.csv` 按相同筛选条件导出 CSV。
- `GET /api/maintenance-calendar/assets/{asset_id}` 查询单台设备及其保养计划历史。
- `POST /api/maintenance-calendar` 新增计划；`PUT /api/maintenance-calendar/{schedule_id}` 编辑待保养计划。
- `POST /api/maintenance-calendar/{schedule_id}/complete` 登记完成说明并完成计划，系统据保养周期排入下一次计划。

清单默认显示今天至未来 30 天内到期的计划；开始日期不设限制，因此逾期计划也会显示。可自行调整日期范围；选择“已逾期”可查看全部逾期计划，到期状态筛选也可与手动设置的日期范围、空间、设备类别及计划状态组合使用。“已逾期”表示计划日期早于当前日期。上述接口需要登录；读写权限按应用角色配置执行。

## 最小功能验证

以下步骤使用真实应用和隔离数据库完成一次借出、逾期、归还及重启检查：

1. 启动应用并登录管理员，选择一台预置演示资产（例如 `EQ-A105-002`），记录其资产编号和房间。
2. 在列表点击“登记借还”打开资产详情，再选择“登记借出”，填写借用人和未来的预计归还日期；回到资产列表选择“借出中”，确认借用人和日期出现。
3. 编辑预计归还日期为过去的日期，选择“已逾期”，确认同一资产出现在筛选结果中。
4. 登记归还并填写归还说明，确认列表状态恢复为可借用；打开详情核对借还历史仍包含刚才的借出、延期和归还记录。
5. 重启后端，再次打开资产列表和详情，确认房间、当前状态和历史记录没有变化。

也可以运行真实应用的 Chromium 浏览器冒烟测试：按[资产借还浏览器冒烟流程](docs/asset-loans-smoke.md)安装 Playwright 与 Chromium 并构建前端，然后从仓库根目录运行 `python3 scripts/smoke_equipment_checkout_ui.py`。

代码检查和精简测试（Python 3.12、Node.js 22）：

```bash
export TMPDIR="${TMPDIR:-/tmp}"
export PIP_CACHE_DIR="$TMPDIR/spatial-hub-checks/pip-cache"
export npm_config_cache="$TMPDIR/spatial-hub-checks/npm-cache"
mkdir -p "$TMPDIR/venv/checks"
python3 -m venv "$TMPDIR/venv/checks"
source "$TMPDIR/venv/checks/bin/activate"
python -m pip install -r backend/requirements.txt
(cd backend && python -m pytest -q)
(cd backend && ruff check --select E9,F63,F7,F82 app tests benchmarks)
python -m pytest tests/test_asset_labels.py -q
python -m pip install -r examples/asset_labels/requirements-smoke.txt
python scripts/smoke-asset-labels.py
(cd backend && python -m benchmarks.dxf_suite --output ../docs/dxf-benchmark-ci.json)
(cd frontend && npm ci && npm run test && npm run build)
(
  cd spatial_backend/triangle_bvh
  python -m compileall -q bvh_core
  python -m unittest discover -s tests -v
  python -m bvh_core verify --seed 55 --triangles 20000 --queries 2000
)
```

上述命令与 GitHub Actions 的后端、前端和 BVH 检查保持一致。仓库变量 `ENABLE_GITHUB_PAGES` 设为 `true` 时，推送到 `main` 后会继续部署 Pages 离线演示；未配置 Pages 的仓库默认跳过部署，不影响 CI 检查结果。借还功能的接口和浏览器冒烟脚本位于 `backend/tests/`、`frontend/tests/` 和 `scripts/`；测试使用临时 SQLite，不会覆盖开发数据。

## 数据与目录

- 默认数据库：`backend/spatial_asset_hub.db`；可用 `SPATIAL_HUB_DB_PATH` 指定其他路径。
- 后端入口：`backend/app/main.py`，提供空间、资产、借还和生命周期接口。
- 借还模块：`spatial_asset_hub/asset_checkout/`，负责借出、延期、归还、状态计算和历史查询。
- 前端入口：`frontend/src/App.vue`；资产列表、详情和空间筛选共用同一套实时接口。
- 仅用于开发的虚构样例位于 `backend/sample_data/` 与 `backend/app/seed.py`；模型对照 OBJ、尺寸清单和坐标约定位于 `frontend/public/sample-data/models/`。

## 许可

本项目采用 MIT 许可证，详见 [LICENSE](LICENSE)。
