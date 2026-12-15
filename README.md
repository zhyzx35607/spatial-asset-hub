# SpatialAssetHub 空间资产管理平台

SpatialAssetHub 是一套面向园区、办公楼和实验室的本地资产台账应用。它将园区、楼栋、楼层、房间与设备关联起来，集中管理空间资料、设备信息及设备生命周期记录。数据保存在 SQLite 中，可通过 Docker Compose 快速启动，也可分别运行前后端进行开发。

仓库内的初始化数据是虚构的演示资料，不包含真实场地或资产信息。

## 功能亮点

- 解析 ASCII DXF 图纸，维护园区、楼栋、楼层、房间和设备层级，可按空间和属性筛选。
- 在资产列表和资产详情查看房间、位置、维护、保修、使用说明、二维码和报修记录。
- 在资产详情查看和管理资产标签，并在房间设备清单按标签筛选；标签保存在 SQLite 中，应用重启后仍会保留。
- 为设备导入三维模型，在设备列表查看缩略图，在资产详情查看大图或下载原文件；还可在房间设备清单中选中多台设备，预览并下载包含缩略图、名称和编号的 SVG 联系表。
- 在资产清单逐项上传或替换原文件，并勾选多项资产打包下载；支持任意扩展名，批量导出会列出缺失文件并自动区分重名文件。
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

浏览器访问 <http://localhost:8000/auth/login?next=/> 并登录。管理员账号为 `demo-admin` / `demo-admin-pass-local-only`，普通使用者账号为 `demo-user1` / `demo-user1-pass-local-only`。登录后的“RBAC 角色视角”仅用于界面演示，不会替代登录账号或授予借还权限。停止服务：

```bash
docker compose down
```

SQLite 数据保存在 Compose 配置的 `spatial-hub-data` 卷中。以上账号和 HTTP Cookie 设置仅适用于本机演示。部署到实际环境时，请配置独有的随机会话密钥、真实账号、HTTPS 和安全 Cookie。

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

### 模型对照样例与尺寸边界

仓库另提供两份外形和尺寸均不同的虚构 OBJ 模型，位于 [frontend/public/sample-data/models/](frontend/public/sample-data/models/README.md)，不含真实资产资料、材质或纹理。它们建议关联 STK-101 的两台演示设备，与上方用于格式回退验证的 A105 样例不同：

| 建议关联的资产 | 模型文件 | 宽 × 高 × 深（米） |
| --- | --- | --- |
| `EQ-STK-101-001`（研发工作站） | [comparison-workstation.obj](frontend/public/sample-data/models/comparison-workstation.obj) | 1.60 × 1.35 × 0.80 |
| `EQ-STK-101-002`（热成像巡检仪） | [comparison-inspection-camera.obj](frontend/public/sample-data/models/comparison-inspection-camera.obj) | 0.32 × 0.30 × 0.40 |

按上方的资产详情导入流程，为这两台设备分别上传对应的 OBJ 文件，再到“房间设备清单”选择 STK-101，即可查看不同轮廓的缩略图；也可按下节操作在“联系表”列勾选它们，预览并下载联系表。静态样例文件不会自动绑定或覆盖设备模型。开发服务器和正式构建均提供 `/sample-data/models/` 下的文件，无需远程 CDN。

[model-comparison.json](frontend/public/sample-data/models/model-comparison.json) 记录建议资产编号、文件 URL、顶点与三角面数量、包围盒及尺寸。两份模型的作者约定以米为单位，Y 轴向上、XZ 为地面，宽、高、深分别对应 X、Y、Z；这是虚构样例的设计说明，不是 OBJ 自带的单位信息。应用不会自动读取该清单或据此判定上传模型的真实单位；未知单位仍显示为“模型单位”，不能直接当作米或毫米。

**设备列表、资产详情和 SVG 联系表中的静态预览会分别自动适配画布，只能比较外观，不能用于同一世界比例下的大小比较或直接测量尺寸。** 联系表沿用这些缩略图，不会将模型按统一比例重新渲染；需要等比例比较时，必须保留原始几何尺寸，并先确认两份文件采用相同单位，不要分别归一化模型尺寸。

### 联动模型对比

在首页打开“房间设备清单”，为恰好两台已上传原始 OBJ 或 STL 模型的设备勾选对比项，再点“开始联动对比”；可使用上表 STK-101 两台设备及其样例模型。窗口默认联动旋转和缩放；切换为“独立视角”可分别操作，点击“重置视角”可恢复视角。两个模型按共享世界尺度显示，保留原始尺寸差异，不会分别归一化；文件未注明单位时仍标为“单位未知”，不会推断米或毫米。此功能仅供视觉观察，不自动检测几何差异，也不证明模型对应的实际物理尺寸。原有单设备预览和原文件下载不变。

可在仓库根目录运行浏览器冒烟测试：

```bash
scripts/smoke_linked_model_comparison.sh
```

测试复用已安装的后端依赖、Python Playwright 和缓存 Chromium，默认构建前端；可传入输出目录，或用 `SMOKE_PYTHON`、`PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH` 指定运行环境。输出包含脱敏的 `report.json`、`run.log`、`exit-code.txt` 和局部页面截图；账号、口令、会话、服务地址、绝对路径及原始运行日志均不落入交付证据，临时数据库和日志退出时清理。烟测实际操作既有入口、联动/独立旋转和缩放、重置与重新联动，并校验共同尺度的投影、单模型预览、原文件下载及联系表离线打开。实际验收结果见 [验证记录](docs/linked-model-comparison-validation.md)。

### 联动模型对比恢复验证

从仓库根目录执行以下命令，需要 Python 3.11+、Node.js/npm 和已安装的 Chromium。虚拟环境、pip/npm 缓存及烟测的临时数据和证据均放在 `$TMPDIR`；无需先手动启动应用：

```bash
export TMPDIR="${TMPDIR:-/tmp}"
export PIP_CACHE_DIR="$TMPDIR/spatial-hub-ci-recovery/pip-cache"
export npm_config_cache="$TMPDIR/spatial-hub-ci-recovery/npm-cache"
python3 -m venv "$TMPDIR/venv/spatial-hub-ci-recovery"
source "$TMPDIR/venv/spatial-hub-ci-recovery/bin/activate"
python -m pip install -r backend/requirements.txt playwright
(cd frontend && npm ci && env -u GITHUB_ACTIONS npm run build)
python scripts/smoke_linked_comparison_ci_recovery.py --output-dir "$TMPDIR/linked-comparison-ci-recovery"
```

恢复脚本默认使用已构建的 `frontend/dist`，自动启动并清理后端，复用已安装的 Chromium，不下载浏览器。若需指定浏览器，在运行前将 `PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH` 或兼容变量 `SMOKE_CHROMIUM` 设为现有 Chromium 可执行文件的路径。可用 `--static-dir` 或 `SMOKE_STATIC_DIR` 指向其他前端构建目录；完整参数见 `python scripts/smoke_linked_comparison_ci_recovery.py --help`。依赖和前端均未变化时，可激活同一虚拟环境后直接重跑烟测。

### 联动模型对比 CI 失败复盘

2026 年 12 月 14 日核对了两次失败运行及其提交 SHA：[#114 `b5c8681`](https://github.com/zhyzx35607/spatial-asset-hub/actions/runs/49347251155) 的浏览器烟测错误地拿详情页预览与联系表 PNG 比较；它们不是同一数据源。修复后测试从上传响应的 `thumbnail_url` 读取预期缩略图，并保留联系表内嵌 PNG 字节相等、原文件下载字节相等和联系表离线打开断言。随后 [#115 `42fe790`](https://github.com/zhyzx35607/spatial-asset-hub/actions/runs/49358668684) 的浏览器步骤尚未进入测试，就因 `playwright install --with-deps chromium` 在 apt 系统包下载阶段耗尽 6 分钟 job 限时而取消；现改为只安装 Chromium 浏览器，不在该 job 更新系统包。没有删除 CI job、测试、失败阻断或 Pages 对四个检查的依赖。完整日志链接、各 job 结果和 SHA 见[验证记录](docs/linked-model-comparison-validation.md)。

从仓库根目录按 `.github/workflows/ci.yml` 复现当前分支适用的四个 CI job（需 Python、Node/npm 和 Playwright 支持的 Chromium 环境；Pages 部署仅在 `main` 推送且启用 `ENABLE_GITHUB_PAGES` 时适用）：

```bash
(cd backend && pip install -r requirements.txt)
(cd backend && pytest -v)
python -m pytest tests/test_asset_labels.py tests/test_label_sheet.py -q
pip install -r examples/asset_labels/requirements-smoke.txt
python scripts/smoke-asset-labels.py
(cd backend && ruff check --select E9,F63,F7,F82 app tests benchmarks)
(cd backend && python -m benchmarks.dxf_suite --output ../docs/dxf-benchmark-ci.json)
(cd frontend && npm ci)
(cd frontend && npm run test)
(cd frontend && GITHUB_ACTIONS=true npm run build)
(cd spatial_backend/triangle_bvh && python -m compileall -q bvh_core)
(cd spatial_backend/triangle_bvh && python -m unittest discover -s tests -v)
(cd spatial_backend/triangle_bvh && python -m bvh_core verify --seed 55 --triangles 20000 --queries 2000)
pip install -r backend/requirements.txt playwright
python -m playwright install chromium
(cd frontend && npm ci)
(cd frontend && env -u GITHUB_ACTIONS npm run build)
SMOKE_SKIP_BUILD=1 TMPDIR="${RUNNER_TEMP:-/tmp}" scripts/smoke_linked_model_comparison.sh "${RUNNER_TEMP:-/tmp}/linked-model-comparison"
TMPDIR="${RUNNER_TEMP:-/tmp}" python scripts/smoke_asset_contact_sheet.py
```

此前联动恢复验证实跑：后端 192 项通过，资产标签测试 9 项通过且 PDF/二维码烟测成功，前端 106 项通过并构建成功，BVH 6 项通过且合成查询验证为 `ok`；联动浏览器烟测报告为 `passed`（15/15），其中包含缩略图字节相等、原文件下载字节相等、离线联系表、零外部请求、零浏览器错误及证据脱敏。此为此前的本地结果，不代表最终推送 SHA 的 GitHub Actions 检查成功；远端验收状态以[该 SHA 的 Actions 结果](docs/linked-model-comparison-validation.md)为准。

### 生成模型联系表

“设备联系表”可作为当前房间设备的缩略图索引：先在“房间设备清单”按状态或标签筛选，再选择当前可见的设备，集中浏览模型预览、文件信息并打开资产详情；没有可用预览的设备也可加入。

在仓库根目录复制运行“安装与一键运行”中的 Docker Compose 命令，打开 <http://localhost:8000/auth/login?next=/> 并以 `demo-admin` 登录；也可按“本地开发”启动后访问 <http://localhost:5173/auth/login?next=/>。演示设备未预置模型，下面的 A105 人工操作示例用同一份仓库内的虚构 OBJ 样例准备两台设备，仅验证批量生成，不用于外观或尺寸对照，也不需要真实资产资料。

1. 在“资产借还与到期”的“设备登记与二维码标签”中，分别搜索 `EQ-A105-001`（Edge AI Workstation）和 `EQ-A105-002`（Thermal Inspection Camera），点击设备名称进入资产详情。
2. 为这两台设备分别选择 [workstation.obj](backend/sample_data/models/workstation.obj)，点击“导入模型”或“替换模型”，确认详情页均出现预览图。若之前给第二台设备导入过 `camera.ply`，本示例需要将它替换为 `workstation.obj`；两个设备共用同一份演示模型仅用于验证联系表。
3. 回到首页，打开顶部“房间设备清单”，将“当前房间”设为 A105，并选择“全部设备”。在表格的“联系表”列分别勾选 `EQ-A105-001` 和 `EQ-A105-002`；也可用“全选可见项（含无预览）”选择筛选后显示的所有设备（包括未上传模型或不支持预览的设备），再用“取消当前可见项”或“清空联系表选择”调整。此选择与打印标签、批量下载/移动和联动模型对比的勾选相互独立。
4. 清单下方的“设备联系表”随选择立即显示卡片，无需再点击生成按钮。卡片包含模型缩略图、设备名称和资产编号；已上传模型时还显示文件名、格式和可用的三角形数量。可预览模型提供“打开模型预览”，在新页打开原生 PNG 大图；点击“查看资产详情”可定位到对应设备详情并下载原文件。
5. 点击“下载 SVG 联系表”，保存 `设备联系表.svg`。导出的联系表包含缩略图、设备名称和资产编号，图片内嵌在 SVG 中，可在浏览器离线打开查看。

卡片会区分“尚未上传模型文件，无法生成预览”、模型格式（如 PLY）“暂不支持预览”和“预览图加载失败”，不会用无关图片代替。OBJ 或 STL 可生成模型缩略图；不支持预览的文件仍保留文件名、格式及详情入口。导出 SVG 时，没有预览的设备显示“暂无预览图”占位。

联系表和下载仅包含当前可见且已勾选的设备；标签筛选隐藏的设备暂不加入联系表，取消标签筛选后保留的勾选会重新显示。切换房间或状态筛选会清空联系表选择。没有可见的已选设备时不能下载。

真实浏览器端到端验收：在仓库根目录、已激活的 Python 虚拟环境中运行以下命令，准备后端依赖、Playwright Chromium 和 API 模式前端构建，再通过 Python 入口验收联系表、模型预览与原文件下载：

```bash
python -m pip install -r backend/requirements.txt playwright
python -m playwright install chromium
(cd frontend && npm ci && env -u GITHUB_ACTIONS npm run build)
python scripts/smoke_asset_contact_sheet.py
```

已安装 Playwright Chromium 时可跳过浏览器安装；若缓存不在默认位置，先设置 `PLAYWRIGHT_BROWSERS_PATH`。依赖和前端代码未变时，再次运行只需最后一条 Python 命令，不需要配置 `SMOKE_PLAYWRIGHT_MODULE` 或单独安装 Node 版 Playwright。界面下载格式仍为 SVG。

脚本使用 STK-101 的五台演示设备，通过真实详情页表单上传以下仓库素材，不使用模拟 API 或替代图片：

| 资产入口 | 真实上传的脱敏样例 | 联系表预期 |
| --- | --- | --- |
| `/assets/EQ-STK-101-001`（研发工作站） | [workstation.obj](backend/sample_data/models/workstation.obj)，6523 字节 | 真实 PNG 缩略图、预览及详情链接 |
| `/assets/EQ-STK-101-002`（热成像巡检仪） | [camera.ply](backend/sample_data/models/camera.ply)，1523 字节，原样上传、不转换 OBJ | “模型格式 PLY 暂不支持预览。”及详情链接 |
| `/assets/EQ-STK-101-003`、`/assets/EQ-STK-101-004`、`/assets/EQ-STK-101-005` | 不上传模型 | “尚未上传模型文件，无法生成预览。”及各自详情链接 |

这些文件是真正进入应用上传流程的虚构几何样例，并非真实资产资料。脚本自动启动临时 SQLite 数据库与仅监听本机的应用，生成随机登录凭据和会话密钥，退出时清理数据库、日志和下载文件。它实际打开全部五个详情新窗口并核对资产编号，解码预览 PNG，下载并离线打开五卡 SVG，检查中文文本可见、内嵌图片与源缩略图字节相等、零外部请求，并逐字节核对原文件上传/下载。

2026 年 12 月 15 日本地执行 `python scripts/smoke_asset_contact_sheet.py` 退出码为 0，成功标准输出如下（仅摘录验收字段，省略时间、资产清单及原文件校验字段）：

```json
{
  "status": "passed",
  "checks": [
    "real_form_obj_and_unsupported_ply_uploads",
    "bulk_select_and_deselect_all_five_visible_assets_including_fallbacks",
    "obj_thumbnail_metadata_and_ply_or_missing_model_placeholders",
    "model_preview_link_opens_valid_png",
    "all_five_contact_sheet_detail_links_open_matching_assets",
    "svg_contains_all_cards_embedded_png_and_four_placeholders",
    "svg_renders_offline_with_visible_text_and_zero_external_requests",
    "original_file_upload_and_download_match_source_bytes",
    "zero_console_page_and_server_errors"
  ],
  "thumbnail": {
    "width": 200,
    "height": 150,
    "bytes": 8807
  },
  "svg": {
    "cards": 5,
    "embedded_pngs": 1,
    "placeholders": 4,
    "offline_external_requests": 0
  },
  "browser_errors": {
    "console_errors": [],
    "page_errors": [],
    "server_errors": []
  }
}
```

本轮按工作流原样执行四个适用 job 的全部 19 条 `run` 命令，退出码均为 0：后端 197 项、标签测试 9 项、前端 109 项、BVH 6 项通过，PDF/二维码烟测、DXF 基准、BVH 查询、两种前端构建、联动模型及联系表浏览器烟测均成功。此为本地验证，不宣称远端 Actions 或条件不适用的 Pages 部署通过。

检查完整性以任务前提交 `fe36c56` 为基线：工作流仅增加联系表烟测四行，保留 `main`/`ai/**` 推送触发、既有命令、超时、失败阻断及 Pages 依赖；联动对比测试仅将刷新按钮定位改为稳定的 `data-testid`，行为断言未变；原有 SVG 下载和失败阻断断言区块逐字节保留，旧的统一占位提示断言改为三个更精确的中文提示断言，并新增全选、筛选、详情和预览链接检查。其余测试及既有联系表、联动浏览器烟测脚本均未修改。原任务完整差异可用 `git diff --binary fe36c56 e38ef40` 查看；含本轮审查补证的完整差异使用 `git diff --binary fe36c56 HEAD`。

原有的单设备模型预览冒烟测试仍可在同一虚拟环境中单独运行：

```bash
(cd frontend && npm run build)
python scripts/smoke_asset_model_preview_ui.py
```

该 Python 脚本同样复用已有浏览器，自定义可执行文件时使用 `PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH`；前端未变时可跳过构建。真实页面截图保存在 `artifacts/asset-model-preview-ui/`。

## 管理资产标签

在“资产借还与到期”的“设备登记与二维码标签”中搜索设备，点击设备名称打开资产详情页，在“资产标签”区域查看标签。`admin` 和 `manager` 可添加、编辑或删除标签；其他已登录角色仅可查看。空白标签会被忽略，重复标签会合并；每台资产最多保存 100 个标签，每个标签最多 100 个字符。标签保存在 SQLite 中，应用重启后仍会保留。

## 房间设备清单按标签筛选

在首页打开“房间设备清单”，选择房间；先按需选择设备状态，再在“按标签筛选”中勾选一个或多个标签。多标签采用任一匹配：设备带有至少一个已选标签就会显示；取消所有标签后恢复当前清单。房间设备清单没有文本搜索框；如需按名称、编号或借用人查找，可在“资产借还与到期”的“设备登记与二维码标签”区域使用“搜索设备”。

筛选后可在设备行点击“下载原文件”下载单台文件，或勾选要导出的资产后点击“下载所选原文件”批量打包下载。二维码标签打印使用独立的标签勾选框和“打印所选标签”按钮。

## 批量打印资产二维码标签

`admin` 或 `manager` 角色可预览和导出标签 PDF。以下步骤使用演示管理员账号 `demo-admin`。

1. 在“资产借还与到期”页面将房间设为 A105，勾选 `EQ-A105-001`。切换到 STK-101，再勾选 `EQ-STK-101-002` 和 `EQ-STK-101-004`。切换房间会保留已选设备，页面应显示“已勾选 3 台”。
2. 点击“打印所选标签”。如需用手机扫码，在“应用访问地址”填入手机可访问的局域网应用地址（如 `http://192.168.1.20:8000`，请换成实际地址）或正式应用网址。
3. 选择“A4/Letter 网格”和 A4 纸张，保留默认标签尺寸 63.5 × 29.7 毫米，将“首张标签位置”设为 26。默认每页 27 格，预览第 1 页使用第 26、27 格，点击“下一页”可查看第 2 页第 1 格的第三张标签。
4. 点击“下载 PDF”，或选择“浏览器打印 / 另存为 PDF”。浏览器打印时选择对应纸张尺寸、100% 缩放并关闭页眉页脚。打印前可对照标签纸检查尺寸、间距和页边距。
5. 用手机扫描标签，按提示登录后即可在账号权限范围内打开对应资产详情。二维码仅编码由应用访问地址和资产编号组成的资产详情链接。

也可从资产详情页打开单台设备的标签打印窗口。版式支持 A4、Letter 和单张标签，单张默认尺寸为 50 × 30 毫米。“标签尺寸”提供 40 × 20、50 × 30、70 × 40 毫米预设，也可自定义宽高。资产名称和编号可按需显示。

## 上传与批量下载资产原文件

1. 登录 `admin` 或 `manager` 账号，打开资产清单。在对应设备行点击“上传/替换”，选择该设备的原文件；再次上传会替换该设备已保存的文件。后端不按扩展名限制上传，按原始字节保存文件。
2. 勾选一项或多项设备，点击“下载所选原文件”获取 ZIP。请至少勾选一项；没有选择时按钮不可用，空选择请求也会被拒绝。
3. ZIP 中的 `导出说明.csv` 会逐项说明导出结果，并列出资产不存在或尚未上传原文件的项目。多个原文件同名时，导出会在文件名前加序号和资产编号，避免重名覆盖。

`examples/asset_download/` 提供三个不含真实资产信息的最小几何示例，可用于演示上传和下载：`sample-triangle.obj`、ASCII 格式的 `sample-triangle.stl`，以及 glTF 2.0 JSON 格式的 `sample-triangle.gltf`。这些示例展示常见格式，不构成扩展名限制。

可用真实浏览器复现批量下载验收。脚本会启动临时数据库上的 FastAPI 和已构建的 Vue 前端，通过“房间设备清单”上传脱敏样例、勾选资产并下载 ZIP，核对解压后的原始字节、格式、同名文件区分和未上传提示，同时检查空选择会被拒绝。运行结果写入 `$TMPDIR/asset-original-file-download/verification.json`：

```bash
export TMPDIR="${TMPDIR:-/tmp}"
mkdir -p "$TMPDIR/venv/asset-original-download"
python3 -m venv "$TMPDIR/venv/asset-original-download"
source "$TMPDIR/venv/asset-original-download/bin/activate"
python -m pip install -r backend/requirements.txt playwright
(cd frontend && npm ci && npm run build)
python scripts/smoke_asset_original_file_download_ui.py --output "$TMPDIR/asset-original-file-download/verification.json"
```

复用已安装的 Playwright Chromium；若缓存不在默认位置，可设置 `PLAYWRIGHT_BROWSERS_PATH`，或用 `PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH` 指向已安装的 Chromium。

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

在第二个终端启动前端：

```bash
cd frontend
npm ci
npm run dev -- --host 0.0.0.0
```

前端开发地址为 <http://localhost:5173>；登录可访问 <http://localhost:5173/auth/login?next=/>，认证请求由 Vite 转发至后端。后端接口文档为 <http://localhost:8000/docs>。如需手机访问，把前端命令中的监听地址保留为 `0.0.0.0`，并在同一局域网中使用开发机的实际地址。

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
