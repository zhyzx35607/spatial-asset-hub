# SpatialAssetHub 空间资产管理平台

SpatialAssetHub 是面向园区与办公空间的资产管理示例应用，提供 CAD 楼层空间台账、资产定位、借还、设备预约、盘点、审批和可打印的二维码标签。仓库中的园区与设备均为虚构演示数据，可在本地运行，不需要真实资产资料。

## 功能亮点

- 从 ASCII DXF 图纸识别房间，查看楼栋、楼层、房间和设备信息，并比较图纸版本。
- 按空间与属性筛选资产，查看楼层平面图；离线资产地图示例支持导入 GeoJSON、筛选和导出清单。
- 在房间平面图上传或替换图片，为设备新增、移动、移除位置标记；搜索设备可高亮对应标记，并可打开现有资产详情。
- 管理资产借还、到期状态、房间盘点、空间审批和定额规划；设备折旧支持录入购置日期、原值与使用年限，查看直线法当前估值，并按空间、类别和年份汇总后导出 CSV。
- 为设备安排保养日期、事项和负责人，并按日期与空间查看到期任务；完成任务时可登记下一次保养安排。
- 在资产详情登记和编辑维修、检查及更换部件记录，维护历史按日期排列，并可按类型和日期范围筛选；记录保留处理人、费用及处理内容，应用重启后仍可查看。
- 管理员可开放单件设备预约；使用者查看日程、提交和取消预约，设备管理员可查看预约列表。提交时会报告重叠记录，预约状态与实物借出状态分别展示。
- 在资产详情登记借用人、经办人、预计归还日期和备注，归还时完成登记；资产借用看板可按借用人、到期日和状态查找记录，并导出 CSV。
- 在真实资产创建和编辑表单记录保修厂商、保修开始日期和到期日期；资产列表可按保修状态筛选，详情页显示保修信息。
- 管理员可在房间设备清单中勾选多台设备，一次移动到其他房间；确认页会列出待移动设备和目标房间，完成后资产详情及目标房间的新盘点清单显示新位置，并保留最近一次搬迁的时间、原房间和目标房间。
- 在真实资产列表按房间筛选或搜索设备，跨房间勾选多项资产后批量生成 A4 网格页或单张标签。标签显示设备名称、资产编号和二维码；扫码进入该设备现有详情页，查看实际资料与当前状态。
- 在现有资产编辑表单维护设备使用说明及带标题的手册链接；可调整手册顺序、移除链接。扫描设备二维码打开原有资产详情页后，可直接查看说明并打开相应手册。
- 标签内容不包含序列号、借用人等私人字段。二维码只保存应用地址和资产编号，并沿用稳定资产详情路径。扫码访问资产详情仍需登录，成功后会回到对应设备页面；打印标签接口要求管理员或主管角色。

## 安装与运行

需要 Python 3.11 或更高版本、Node.js 22 和 npm。使用 Docker Compose 可一次启动前后端。下面的命令为本地演示生成会话密钥并配置管理员和使用者账号：

```bash
SPATIAL_HUB_SESSION_SECRET="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')" \
SPATIAL_HUB_AUTH_USERS_JSON='{"demo-admin":{"password":"demo-admin-pass-local-only","role":"admin"},"demo-user1":{"password":"demo-user1-pass-local-only","role":"requester"}}' \
SPATIAL_HUB_COOKIE_SECURE=false \
docker compose up --build
```

浏览器访问 <http://localhost:8000>，管理员使用 `demo-admin` / `demo-admin-pass-local-only` 登录，使用者使用 `demo-user1` / `demo-user1-pass-local-only` 登录。SQLite 数据保存在 Compose 数据卷中。停止服务使用 `docker compose down`。本地演示账号和 HTTP Cookie 配置仅供开发体验；正式部署应使用 HTTPS、保留 Secure Cookie，并通过受保护的部署配置设置独有密钥和账号。

也可以分别启动后端和前端进行开发：

```bash
# 终端一：后端 API
cd backend
export TMPDIR="$PWD/../.tmp"
mkdir -p "$TMPDIR"
dev_venv="$TMPDIR/venv/spatial-asset-hub"
python3 -m venv "$dev_venv"
source "$dev_venv/bin/activate"
pip install -r requirements.txt
export SPATIAL_HUB_SESSION_SECRET="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
export SPATIAL_HUB_AUTH_USERS_JSON='{"demo-admin":{"password":"demo-admin-pass-local-only","role":"admin"},"demo-user1":{"password":"demo-user1-pass-local-only","role":"requester"},"demo-user2":{"password":"demo-user2-pass-local-only","role":"requester"}}'
export SPATIAL_HUB_COOKIE_SECURE=false
uvicorn app.main:app --reload

# 终端二：前端开发服务器
cd frontend
npm ci
npm run dev -- --host 0.0.0.0
```

此命令让 Vite 同时接受开发电脑本机和局域网设备的连接；手机扫码时，需在标签预览的“应用访问地址”填写开发电脑的局域网地址和 `5173` 端口。

本地演示账号为 `demo-admin` / `demo-admin-pass-local-only`（管理员）、`demo-user1` / `demo-user1-pass-local-only` 和 `demo-user2` / `demo-user2-pass-local-only`（预约使用者）。账号及角色由 `SPATIAL_HUB_AUTH_USERS_JSON` 配置；预约人身份取自登录会话，不由表单填写。后端会话密钥至少需要 32 字节；上述命令每次启动时生成随机本地密钥，并仅为 HTTP 开发环境关闭 Secure Cookie。正式部署应使用 HTTPS、保留 Secure Cookie，并通过受保护的部署配置设置独有密钥和账号。前端开发服务器通过同源代理转发 API、资产详情和 `/auth` 登录请求。若前后端不在同一主机，可通过 `VITE_API_BASE_URL` 配置前端访问 API 的地址；二维码主机名在打印预览的“应用访问地址”中单独配置。API 文档位于 <http://localhost:8000/docs>。

## 资产借用与归还

在应用中打开“资产借还与到期”，按资产编号搜索或选择房间，再打开资产详情登记借用人、经办人、预计归还日期和备注。资产当前已借出时，详情会显示现有借用信息；先登记归还，才能开始下一次借用。归还登记完成后，当前借用状态清空，借用历史仍保留。

资产列表上方可按“可借用”“借出中”“已逾期”和“即将到期”筛选设备，也可叠加房间筛选或搜索编号、名称和当前借用人。管理员可直接选择“借出中”快速查看所有在借设备；列表会显示当前借用人和预计归还日期。

扫描资产已有二维码会打开原有 `/assets/{资产编号}` 详情页，可查看当前借用人、归还日期和借用记录入口。二维码链接格式保持不变。借用看板支持按借用人搜索，并按到期日和状态查看清单；可导出当前借用 CSV 留档。

运行浏览器端到端冒烟验证时，先构建前端，再在临时 Python 环境安装后端依赖与 Playwright Chromium：

```bash
cd frontend
npm ci
npm run build
cd ..
export TMPDIR="$PWD/.tmp"
export PLAYWRIGHT_BROWSERS_PATH="$PWD/frontend/.pw-browsers"
mkdir -p "$TMPDIR/venv"
python3 -m venv "$TMPDIR/venv/asset-checkout-smoke"
source "$TMPDIR/venv/asset-checkout-smoke/bin/activate"
pip install -r backend/requirements.txt playwright
python -m playwright install chromium
python3 scripts/smoke_equipment_checkout_ui.py
```

脚本会使用隔离 SQLite 启动真实 FastAPI 应用和生产构建前端，通过浏览器完成借用登记、借出状态筛选、归还及历史记录查看；验证截图和 JSON 结果默认写入 `artifacts/asset-loans-ui/`。本地 HTTP 服务和临时数据库会在脚本结束时关闭和清理。既有手动接口流程见 [`docs/asset-loans-smoke.md`](docs/asset-loans-smoke.md)。

## 设备保修与到期筛选

登录后打开“资产保修管理”，在“新增资产”表单登记设备资料和保修厂商、开始日期、到期日期；选择列表中的资产可查看保修详情或编辑更新。列表可按“即将到期”“已过期”“保修有效”“未登记保修”筛选，也可查看全部资产。到期日在今天起 30 天内（含今天）为“即将到期”，早于今天为“已过期”，超过 30 天为“保修有效”，未填写到期日期为“未登记保修”。资产详情显示保修厂商和日期，便于安排续保或更换。

## 设备折旧估值与年度资产汇总

管理员或主管登录后，在“资产保修管理”中搜索并选中设备，点击“编辑”，填写购置日期、资产原值和使用年限后保存。三项折旧资料需一并填写；资产详情会显示购置日期、原值、累计折旧和当前估值。当前估值按月采用直线法计算，购置月份计入折旧，累计折旧不超过资产原值，折旧完成后估值为零。

打开“设备折旧年度汇总”，按空间、资产类别和年份筛选并点击“查询报告”。报告按年度、空间和类别列出设备数、资产原值、本年折旧、累计折旧和年末账面价值，同时显示当前筛选结果的汇总。点击“导出筛选结果 CSV”可下载同一筛选结果，文件可用表格软件打开。举例来说，为 `EQ-STK-101-001` 录入购置日期 `2024-01-01`、原值 `12000` 元和使用年限 `5` 年后，2025 年本年折旧为 `2400` 元；可选择该设备的空间、类别和 2025 年，核对年度汇总及 CSV。

运行端到端 API 烟测可在隔离 SQLite 中启动应用、登录管理员、为 `STK-101` 和 `A105` 的三台演示设备写入折旧资料，并检查资产详情估值、空间/类别/年份筛选和 CSV 汇总：

```bash
python3 scripts/smoke_asset_depreciation.py
```

烟测结束会自动清理临时数据库。后端精简功能测试可运行 `cd backend && python -m pytest -q tests/test_asset_warranty.py -k asset_depreciation`。

## 设备使用说明与手册链接

在“资产保修管理”中搜索并选中已有设备，点击列表或详情中的“编辑”即可在现有资产编辑表单的“简要说明”中维护使用说明；无需创建新资产。管理员或主管可以添加带标题和网址的手册链接，并使用“上移”“下移”调整顺序、“移除”删除链接。链接可使用 `https://`、`http://` 或应用内绝对路径。保存后，扫码设备标签上的二维码仍进入原有 `/assets/{资产编号}` 详情页，详情中直接显示对应设备的说明和手册入口。查看说明需要登录；编辑需要管理员或主管权限。

验证时使用测试设备，在既有编辑表单写入设备操作说明，并添加标题为“离心机快速操作手册（本地示例）”、链接为 `/sample-data/centrifuge-quick-guide.html` 的本地手册；保存后用该设备二维码打开同一资产详情，核对说明文字和手册标题、顺序及链接。浏览器端到端验证脚本为 [`scripts/smoke_asset_quick_guides_ui.py`](scripts/smoke_asset_quick_guides_ui.py)，运行前需构建前端并安装 Playwright Chromium。

## 设备保养计划与到期清单

打开真实资产详情页（例如 `/assets/EQ-STK-101-005`），在“设备保养安排”中填写下次保养日期、保养事项和负责人，点击“新增保养安排”。待保养计划可在详情页编辑，也可点击“标记保养完成”；完成时填写下一次日期、事项和负责人即可同时创建下一项计划，下一次日期留空则只记录本次完成。

从资产详情点击“打开保养到期清单”，或在应用顶部打开“保养计划与到期清单”，可按开始日期、结束日期、空间和状态筛选任务。清单显示计划日期、设备、空间、保养事项、负责人和状态；点击设备名称或“查看资产”可返回对应资产详情。完成清单中的任务后，默认的“待保养”视图会更新；若填写了下一次安排，新任务也会出现在清单中。

## 预约共享设备

登录后打开“设备预约”，管理员或主管可为投影仪、相机等单件资产开放或关闭预约。使用者可以查看设备已有占用、填写开始时间、结束时间和用途，并在“我的预约”查看或取消自己的记录；管理员和主管可查看设备预约列表。提交时服务端会检查实际时间区间，重叠时明确显示冲突设备、使用者和时段；首条记录结束的时刻可作为下一条记录的开始时刻。取消的预约不再占用时段。预约不会改变资产当前借出或实物状态。

### 双用户预约操作冒烟

下面流程使用独立本地数据库和三个演示账号。若已按“安装与运行”启动服务，请先停止后端，并使用以下配置重新启动，以便两个使用者都能登录且重启后数据库路径固定：

```bash
cd backend
export TMPDIR="$PWD/../.tmp"
mkdir -p "$TMPDIR"
export SPATIAL_HUB_DB_PATH="$TMPDIR/equipment-reservations.sqlite3"
export SPATIAL_HUB_SESSION_SECRET="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
export SPATIAL_HUB_AUTH_USERS_JSON='{"demo-admin":{"password":"demo-admin-pass-local-only","role":"admin"},"demo-user1":{"password":"demo-user1-pass-local-only","role":"requester"},"demo-user2":{"password":"demo-user2-pass-local-only","role":"requester"}}'
export SPATIAL_HUB_COOKIE_SECURE=false
uvicorn app.main:app --reload
```

在另一个终端运行前端开发服务器：

```bash
cd frontend
npm ci
npm run dev
```

浏览器访问 <http://127.0.0.1:5173/auth/login?next=/>，管理员登录后打开“设备预约”，为演示投影仪 `EQ-STK-101-005` 开放预约。从两个互相隔离的浏览器窗口（例如普通窗口和无痕窗口）分别登录 `demo-user1` 和 `demo-user2`，打开同一设备的预约日程。选择未来一个小时段，例如 10:00–11:00：

1. `demo-user1` 预约 10:00–11:00，确认记录显示在“我的预约”及管理员列表中。
2. `demo-user2` 尝试预约 10:30–11:30，页面应拒绝提交并展示 `demo-user1` 的冲突时段；再预约相邻的 11:00–12:00，应成功。
3. `demo-user1` 从“我的预约”取消 10:00–11:00。`demo-user2` 随即预约已释放的 10:00–11:00，应成功。
4. 停止后端并使用相同的 `SPATIAL_HUB_DB_PATH` 和上述账号配置重新启动。登录后检查 `demo-user2` 的两条有效预约仍在，“我的预约”只显示当前登录用户的记录；管理员列表还能核对取消记录。设备的借出状态应保持原样。

测试日期和时间请按实际操作时刻调整为未来时段。重新启动后端时如更换了会话密钥，浏览器需要重新登录；预约数据仍保存在指定的 SQLite 文件中。

## 打开房间查看设备状态

日常巡查时打开“房间设备清单”，从房间下拉框选择空间；也可在空间图上点击房间，再从房间抽屉进入“查看房间设备”。页面会立即列出房间当前分配的设备名称、资产编号、借用状态和已有维护状态，并汇总设备总数、借用中和待维护等关键数量。借用与维护信息直接读取现有记录，不创建重复数据。

可用“全部设备、未借出、借用中、待维护、已逾期、即将到期”快速筛选。点击设备行即可进入原有 `/assets/{资产编号}` 详情页，继续查看设备资料或处理借还、维护事项。虚构样例空间 `STK-101` 有五件演示设备；初始化数据中热成像巡检仪 `EQ-STK-101-002` 已借出，网络分析仪 `EQ-STK-101-004` 有待处理维修工单，因此可直接验证借用与待维护汇总。启动方法和完整资产清单见 [`examples/room_stocktakes/README.md`](examples/room_stocktakes/README.md)。

## 批量移动房间设备

管理员打开“房间设备清单”并选择来源房间，在设备行勾选要搬迁的设备，也可使用表头复选框选择当前清单中的设备。点击“移动到其他房间”，在确认窗口选择目标房间；窗口会列出来源房间、目标房间、每台设备的名称、资产编号和借用状态。核对无误后点击“确认移动 N 台设备”。

移动成功后，页面会自动切换到目标房间并刷新清单，来源房间中已搬迁的设备随即移除。资产详情 `/assets/{资产编号}` 会显示当前房间，以及最近一次位置变更的时间、原房间和目标房间。每台设备都会保存一条位置变更记录，借用与维护记录继续关联原设备。打开房间盘点并为目标房间创建新盘点时，可核对最新设备清单；已经创建的盘点仍保留创建时的预期清单快照。

### 批量搬迁浏览器冒烟

下面的验收会启动带生产构建前端的真实应用，使用临时 SQLite 数据库创建两个房间和三台示例设备，再通过管理员页面完成搬迁。它会核对确认页、来源和目标房间清单、三台资产详情中的统一搬迁时间及原/目标房间，并保存页面截图和 `verification.json`。先在仓库根目录运行：

```bash
export TMPDIR="$PWD/.tmp"
mkdir -p "$TMPDIR"
export PLAYWRIGHT_BROWSERS_PATH="$TMPDIR/playwright-browsers"
python3 -m venv "$TMPDIR/venv/asset-movements-smoke"
source "$TMPDIR/venv/asset-movements-smoke/bin/activate"
python3 -m pip install -r backend/requirements.txt playwright
python3 -m playwright install chromium
(cd frontend && npm ci && npm run build)
python3 scripts/smoke_asset_movements_ui.py
python3 scripts/smoke_asset_movements_ui.py --help
```

默认验收输出位于 `artifacts/asset-movements-ui`，可用 `--output-dir` 指定其他目录；如系统已安装 Chromium，也可通过 `PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH` 指定其可执行文件。验收脚本在 `.tmp` 下创建并清理隔离数据库，结束时会关闭应用进程。

API 测试使用隔离数据库，覆盖管理员批量移动、移动后房间归属与位置历史查询，以及非管理员权限和过期来源清单冲突：

```bash
cd backend
python -m pytest -q tests/test_asset_movements.py
```

## 按房间开展资产盘点

管理员可从空间筛选或盘点页面选择房间并创建盘点。创建时会把当时属于该房间的资产资料保存为本次预期清单；之后资产目录发生调整，不会改变这份清单。打开未完成的记录即可继续上次进度。

盘点页面适合手机现场操作：可按资产编号搜索，逐项登记“已找到”“未找到”或“位置不符”，并填写发现位置和备注。完成数量与未核实数量会随记录更新；仍有未核实设备时也可结束本次盘点，之后查看或筛选这些条目。结束盘点不会自动把未找到设备标记为丢失，也不会根据发现位置改写资产目录中的房间归属。

导出的 CSV 覆盖本次快照中的全部预期资产，包含资产编号、预期位置、盘点状态、发现位置和备注，便于保留完整结果并继续核查。五件虚构资产位于演示房间 `STK-101`，编号为 `EQ-STK-101-001` 至 `EQ-STK-101-005`。运行应用、查看资产样例以及执行 API 和 390 × 844 手机视口浏览器烟测的步骤见 [`examples/room_stocktakes/README.md`](examples/room_stocktakes/README.md)。API 烟测可通过 `python3 scripts/smoke_room_inventory.py --help` 查看帮助，浏览器烟测可通过 `node scripts/smoke-room-stocktake.mjs --help` 查看选项和环境变量。

## 在空间平面图上定位设备

管理员在“楼层资产定位”选择房间后，可以上传 PNG/JPEG 平面图；再次上传会替换图片并保留已保存的位置标记。在“未标记设备”中选择设备并点击平面图添加标记。点击标记后可查看设备资料、通过“移动标记”在新位置再次点击，或用“移除标记”删除位置。搜索当前房间的设备编号、名称或序列号时，匹配的已标记设备会在图上高亮；匹配但未标记的设备会出现在“未标记设备”列表。设备信息卡的“打开设备详情”链接沿用现有 `/assets/{资产编号}` 路由。

可运行后端 API 烟测验证隔离数据库和真实种子目录中的 `STK-101` 五件设备。它会上传并替换图纸、标记并移动 `EQ-STK-101-001`、新增再移除 `EQ-STK-101-002`，检查图纸替换后位置仍保存、搜索可查到设备，以及现有资产详情 API 和页面可访问；结束前会移除剩余标记。它不启动浏览器，也不验证像素级高亮或页面交互。

```bash
python3 -m pip install -r backend/requirements.txt
PYTHONPATH=backend python3 scripts/smoke_floorplan_map.py
```

前端交互需在管理员登录的浏览器中单独确认：进入“楼层资产定位”并选 `STK-101`；上传图片后为 `EQ-STK-101-001` 标记位置，再用“移动标记”调整位置并移除另一个测试标记。搜索已标记编号应高亮地图标记；搜索未标记编号应显示在未标记列表；点击标记并打开设备详情应进入相同编号的现有资产详情页。新建隔离演示实例时可使用前述本地演示启动命令和管理员账号。仓库后端生命周期测试为 `backend/tests/test_floorplan_map.py`，运行命令为 `cd backend && pytest -q tests/test_floorplan_map.py`。

## 打印资产二维码标签

管理员登录后打开“资产借还与到期”，在设备清单中按房间筛选或搜索资产名称、编号，勾选要贴标的设备。切换房间不会清除已选设备，也可点击“全选当前结果”批量选择当前筛选结果。点击“打印所选标签”进入预览；也可从房间操作入口按房间勾选设备，或从单台资产详情打开标签打印。每张标签包含设备名称、资产编号和二维码。

预览中选择 A4/Letter 网格或单张标签，确认名称、资产编号、二维码和分页后，使用“浏览器打印 / 另存为 PDF”打印或保存。可调整标签尺寸及名称、编号的显示方式；默认尺寸为 A4 网格 63.5 × 29.7 毫米、单张标签 50 × 30 毫米。打印标签纸前按纸张模板核对网格尺寸、页边距，并在打印对话框选择实际纸张和 100% 缩放。

二维码使用应用现有 `/assets/{资产编号}` 详情路径，并由“应用访问地址”决定主机名。扫码打开对应设备详情，可查看所在房间、当前借用状态与借用人、维护或报修状态，以及设备使用说明和带标题的手册链接；若尚未登录，先完成登录即可返回该资产详情。二维码仅包含应用地址和资产编号，不含序列号、借用人等私人资料。预览地址必须能由手机访问，且对应主机需提供现有资产详情路由。地址输入框可直接修改；默认取当前应用地址，也可在前端启动前通过 `VITE_APP_BASE_URL` 预设。配置 `VITE_API_BASE_URL` 时，默认链接会使用该 API 地址。预览与 PDF 导出需要管理员或主管权限。

### 用手机访问并扫码

若使用前后端分开运行的开发模式，后端保持监听 `127.0.0.1:8000`，前端开发服务器需允许局域网设备连接。在 `frontend` 目录运行 `npm run dev -- --host 0.0.0.0`。手机和开发电脑连接同一网络后，在标签预览的“应用访问地址”中填写手机可访问的开发电脑地址，例如 `http://192.168.1.20:5173`，再生成并打印标签或保存为 PDF。示例中的地址须替换为开发电脑当前的局域网地址；不要填写 `localhost` 或 `127.0.0.1`，它们会指向手机本身。前端开发服务器会把 `/assets`、`/auth` 和 `/api` 请求转发到本机后端。

若使用 Docker Compose 一体化运行，可在同一网络中的手机上访问映射的 `8000` 端口，并在标签预览填写 `http://192.168.1.20:8000` 这类地址。仅用于局域网试用时，Compose 启动需设置 `SPATIAL_HUB_COOKIE_SECURE=false`；正式环境请配置可由手机访问的 HTTPS 域名并保留 Secure Cookie。打印前可先用手机扫描屏幕预览中的二维码，确认地址可达、登录后能返回对应设备详情，再导出 PDF 或打印标签。

正式部署或前后端使用不同主机时，“应用访问地址”应填写手机可访问且提供现有资产详情路由的应用地址；`VITE_API_BASE_URL` 用于配置前端 API 请求的后端地址，标签预览中的地址单独决定二维码链接。打印后用手机相机或二维码扫描器读取实际标签，确认打开的编号与标签一致；按提示登录后应返回该资产详情，并能看到已有报修入口。可先用屏幕预览测试，确认跳转正常后再批量打印。

可用演示资产验证跨房间的部分选择：在 A105 勾选 `EQ-A105-001`，切换到 STK-101 后再从 5 台资产中勾选 `EQ-STK-101-002`、`EQ-STK-101-004`，已勾选数量应为 3；网络分析仪 `EQ-STK-101-004` 带有待处理维修工单。打开 A4 预览后可把首张标签位置设为第 4 格，预览应为一页；点击“浏览器打印 / 另存为 PDF”，在打印对话框选择 A4、100% 缩放并关闭浏览器页眉页脚，保存后检查 PDF 中 3 个标签的位置、文字和二维码。开发者可按 [`examples/asset_labels/README.md`](examples/asset_labels/README.md) 启动隔离的演示实例，并运行 `python scripts/smoke-asset-labels.py` 检查 PDF 页数、页面尺寸、二维码解码结果和对应资产详情。

本轮实测结果和手机实机扫码限制见 [`docs/asset-label-validation.md`](docs/asset-label-validation.md)。

## 资产维护历史

在资产详情的“维护历史”区域，管理员和主管可以登记维修、检查或更换部件记录，也可以编辑已有记录。每条记录包含维护类型、事项、日期、费用、处理内容和处理人。历史按日期倒序显示，并可按维护类型、开始日期和结束日期筛选；有查看权限的使用者也可以查看完整时间线。

### 使用步骤

1. 启动应用并登录管理员或主管账号，在资产列表打开设备详情，或直接访问 `/assets/{资产编号}`。
2. 在“维护历史”区域填写维护类型、维护事项、维护日期、费用、处理内容和处理人，然后保存。
3. 在时间线查看记录；需要更正时点击“编辑”，修改信息后保存。
4. 使用维护类型和日期范围筛选记录。使用者可打开同一资产详情查看记录。

维护记录关联设备资产编号并保存到 SQLite 数据库。应用重启后重新打开该设备详情，仍可查看已保存的时间线。

### 维护历史真实浏览器烟测

以下烟测会构建前端，通过 Chromium 打开真实应用，为演示设备新增维护记录，停止并重启应用后重新打开设备详情，确认记录仍可查看。脚本使用 `.tmp` 下的隔离数据库和演示账号，结束后自动清理临时数据。首次运行需安装 Python 与前端依赖及 Chromium：

```bash
export TMPDIR="$PWD/.tmp"
mkdir -p "$TMPDIR"
python3 -m venv "$TMPDIR/venv"
"$TMPDIR/venv/bin/python" -m pip install -r backend/requirements.txt playwright
PLAYWRIGHT_BROWSERS_PATH="$TMPDIR/ms-playwright" "$TMPDIR/venv/bin/python" -m playwright install chromium
(cd frontend && npm ci && npm run build)
PLAYWRIGHT_BROWSERS_PATH="$TMPDIR/ms-playwright" "$TMPDIR/venv/bin/python" scripts/smoke_maintenance_history_ui.py
```

## 设备报修与维修记录

### 从资产详情提交报修

使用者登录后可在设备详情填写故障描述并提交报修，记录会关联当前设备，提交人取自现有登录会话。设备详情会标出尚未完成的报修，并保留报修状态与处理备注，提交人可随时回看自己的处理进度。管理员和主管可在“报修处理”中按空间与状态筛选、更新进度并查看完整处理历史。状态包括“待处理”“处理中”和“已完成”；提交与处理报修均保持设备状态、房间归属、借出和预约信息不变。

1. 使用者以 `demo-user1` 登录，打开 `/assets/EQ-STK-101-005`，在“故障描述”中填写设备问题，点击“提交报修”。
2. 在另一个独立浏览器窗口以 `demo-admin` 登录，点击页面顶部“报修处理”，按空间 `STK-101` 和状态“待处理”筛选。填写“处理说明”，将状态改为“处理中”并点击“保存进度”。处理完成后，再填写说明并保存为“已完成”。
3. 使用者回到原设备详情，在“报修进度与历史记录”中查看故障描述、当前状态和处理记录。

### 报修处理自动冒烟

从仓库根目录运行以下命令。先创建或激活 Python 虚拟环境，安装后端依赖和 Playwright 浏览器，再构建前端。无需另行启动开发服务器；脚本会启动真实应用进程，创建独立临时数据库及演示账号，并在验证后清理数据库。

```bash
python3 -m venv .tmp/venv/repair-requests
source .tmp/venv/repair-requests/bin/activate
python3 -m pip install -r backend/requirements.txt playwright
python3 -m playwright install chromium
(cd frontend && npm ci && npm run build)
python3 scripts/smoke_repair_requests.py --output-dir artifacts/repair-requests
python3 scripts/smoke_repair_requests.py --help
```

脚本通过两个独立浏览器会话验证使用者提交、管理员按空间和状态筛选、记录处理进度，以及应用重启后提交人回看完整历史。它会预先创建非空的借出和预约记录，并核对整个流程前后的设备、借出和预约数据完全一致。默认输出目录为 `artifacts/repair-requests`，包含四个阶段的浏览器截图和 `verification.json`；可通过 `--output-dir` 指定其他目录。Linux 环境若缺少 Chromium 系统依赖，可运行 `python3 -m playwright install --with-deps chromium` 安装。

### 维修工单

原有“设备报修与维修记录”维修看板用于指定处理人、登记实际费用及维修后的设备状态，与上述使用现有登录身份的“报修处理”入口分别保存记录。需要这些维修管理信息时，可以从设备详情选择“登记报修 / 打开维修看板”，在维修看板中预选该设备。设备详情可从“资产借还与到期”列表打开，也可直接访问 `/assets/EQ-A105-001` 或 `/assets/EQ-A102-001`；房间详情里的“查看此空间维修工单”会按房间筛选看板。

看板按“待处理 → 处理中 → 已完成”流转。指定处理人接单；处理中由处理人、管理员或主管补充记录和结单。结单必须填写实际费用并明确选择维修后设备状态。结单只更新设备状态，不改动设备房间归属、借还记录或空间使用状态。

### 浏览器冒烟流程

先按“安装与运行”启动后端和前端开发服务器，并确认页面顶部显示“FastAPI 实时引擎在线”。将角色视角设为 `requester`，当前成员设为李工 `maintainer.li`，再打开 `/assets/EQ-A105-001`：

1. 选择“登记报修 / 打开维修看板”，确认设备已预选；故障描述填写“机箱风扇运转时有间歇性异响”，发现时间填 `2026-12-08T09:30`，处理人选择李工，可附一张图片，然后提交报修。
2. 在看板打开新工单，点击“接单”；补充记录“更换机箱风扇并完成连续运行测试”。实际费用填 `168.50` 元，维修后设备状态明确选择“观察使用”，填写完成说明后结单。
3. 当前成员切换为王工 `maintainer.wang`，打开 `/assets/EQ-A102-001`。登记“触控笔划线时偶发偏移”，发现时间填 `2026-12-08T10:15`，处理人选择王工。接单后记录“校准触控面板并完成连续书写测试”，实际费用填 `42.50` 元，明确选择“暂不可用”后结单。
4. 在维修看板依次选择房间 A102、处理人王工和状态“已完成”，确认只显示平板工单，再点击“下载筛选结果 CSV”。CSV 应包含该工单、`42.50` 元和“暂不可用”。两个设备详情页应分别显示结单状态和维修记录。

### 可执行 API 冒烟

该命令使用临时 SQLite 数据库和仓库内的虚构种子资产，不会修改本地开发数据库。测试会完整创建并完成上述两台设备的工单，检查接单权限、处理记录、费用和结单状态、房间/处理人/状态筛选、CSV 下载，以及设备房间归属、借还记录和空间状态保持不变：

```bash
cd backend
python -m pytest -q tests/test_maintenance_orders.py
```

维修数据保存在应用 SQLite 数据库；正式环境重启后仍可从设备详情和维修看板查看。

## 主要模块

### 空间与图纸

纯 Python ASCII DXF 解析器支持闭合多段线、圆弧采样、块插入、绘图单位识别，以及门窗和消防通道元数据提取。图纸差异分析空间重叠、标签变更、房间拆分和合并。CAD 坐标按提供的比例换算为米。

### 资产与流程

空间台账支持批量导入导出、资产定位、借还和到期视图。房间盘点会保存清单快照和差异，不改动资产目录分配。审批流程支持草稿、权限校验和版本冲突检查。房间折旧 API 按房间资产原值生成直线法、双倍余额递减法或年数总和法的年度或月度折旧排程，可输出 JSON、CSV 或 HTML；设备年度资产汇总则按设备折旧资料提供直线法估值，并支持按空间、类别和年份筛选及 CSV 导出。

### 规划与演示

定额规划按部门人数、标准和公共辅房补贴计算空间额度，优化时优先减少搬迁，再减少楼层分散。静态离线沙盒可在没有 API 时演示图纸解析、房间分配和审批状态变化；LLM 适配器为可选配置。

## 检查与测试

按 GitHub Actions 工作流运行完整检查（需要 Python 3.12、Node.js 22）：

```bash
export TMPDIR="$PWD/.tmp"
mkdir -p "$TMPDIR"
check_venv="$TMPDIR/venv/spatial-asset-hub-checks"
python3 -m venv "$check_venv"
source "$check_venv/bin/activate"
pip install -r backend/requirements.txt
(cd backend && pytest -v)
python -m pytest tests/test_asset_labels.py -q
pip install -r examples/asset_labels/requirements-smoke.txt
python scripts/smoke-asset-labels.py
(cd backend && ruff check --select E9,F63,F7,F82 app tests benchmarks)
(cd backend && python -m benchmarks.dxf_suite --output ../docs/dxf-benchmark-ci.json)
(cd frontend && npm ci && npm run test && npm run build)
(cd spatial_backend/triangle_bvh && python -m compileall -q bvh_core && python -m unittest discover -s tests -v && python -m bvh_core verify --seed 55 --triangles 20000 --queries 2000)
```

DXF 基准套件可独立运行：

```bash
cd backend
python -m benchmarks.dxf_suite --output ../docs/dxf-benchmark.json
```

基准输入由仓库提供的合成图纸构成，不含真实场地资料。资产标签 PDF 的端到端演示与二维码解码步骤见 [`examples/asset_labels/README.md`](examples/asset_labels/README.md)。

## 静态演示部署

CI 可将纯前端离线沙盒发布到 GitHub Pages。首次部署时，仓库管理员需要在 **Settings → Pages → Build and deployment → Source** 选择 **GitHub Actions**，再重新运行 `main` 分支工作流。公开演示地址为 <https://zhyzx35607.github.io/spatial-asset-hub/>；该静态版本不连接私有后端。
