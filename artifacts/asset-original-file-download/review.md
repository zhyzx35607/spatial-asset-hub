# 第二轮审查整改：功能撤回

审查结论：`cec1722417a0cf8a3403ab2081185f9d3b63e8d8`（2026-12-15 10:24:15 UTC）实施的空间素材打包功能已在 `75da68e` 撤回。没有可核验的证据证明实施前 P0 全套检查及 WorkBuddy 模型目录、模型切换、429／超时降级和脱敏回放均已通过，因此本分支不保留该功能，也不将其标记为已交付。

| 门槛 | 可核验状态 | 与功能提交的时间关系 |
| --- | --- | --- |
| P0 全套检查 | 未找到包含执行命令、结果、通过时间和对应提交 SHA 的实施前证据；当前不能证明通过。 | 不得以其他仓库或历史检查代替本次实施前验收。 |
| WorkBuddy 模型目录、切换、429／超时降级及脱敏回放 | `/data/factory-state/backlog.json` 中任务 `craft-xiaoxi-workbuddy-provider` 状态为 `running`，`acceptance`、`verification_result`、`passed_at` 均为空；记录的开始时间为 2026-12-15 10:38:32 UTC。 | 该任务开始时间晚于 `cec1722` 提交时间，且没有通过结果。 |
| 当前功能提交的页面验收 | 没有与 `cec1722` 对应的真实页面选择／下载日志或下载前截图。该提交新增的 `smoke_asset_bundle_download.py` 走 API 冒烟，不是所要求的真实页面验收。 | 缺少所选文件、未选文件排除、重名不覆盖、中文清单、缺失明确报错的页面证据。 |

本轮撤回提交 `75da68e` 仅恢复功能代码和 README 到父提交状态；本交付现为**撤回／未验收**。要重新实施，须先获得上述所有门槛的可验证通过证据，再重新提交功能及其对应 CI、真实浏览器下载日志和下载前截图。不得把撤回后的 CI 结果解释为功能验收通过。

下方原记录来自 2026-12-13 的旧功能版本，既不对应 `cec1722`，也不对应本轮撤回提交；现仅作历史存档，**不得作为本次交付或门槛通过证据**。目录中没有本次功能提交对应的截图。

---

# 历史记录（2026-12-13；对本次交付无效）

本轮仅修复既有冒烟脚本的房间入口并提交实测证据，没有扩展业务功能。种子房间没有可点击的 SVG 几何，脚本改用“房间设备清单”标签和“选择房间”下拉框，仍通过真实界面完成上传、勾选及下载；房间断言限定在当前房间正文，避免匹配下拉选项。

## 真实端到端执行

在 Python 3.12.3、Node.js 22.23.1 环境，完成前端生产构建后执行：

```bash
source .venv/round3-ci/bin/activate
python scripts/smoke_asset_original_file_download_ui.py
```

退出码为 **0**。脚本实际启动临时 SQLite 数据库上的 FastAPI 和生产版 Vue，使用 Chromium 登录并操作页面，不使用 API mock。完整 stdout 与同目录 `verification.json` 逐字一致，报告时间为 **2026-12-13T18:45:04.398569+00:00**。

- 打开脱敏示例房间 `STK-101`，确认五项资产；通过文件输入框上传两份同名 OBJ、一份 STL 和一份 glTF，逐项等待上传成功提示。
- 空选择时下载按钮禁用；真实空数组请求返回 HTTP 400，错误包含“请至少选择一项资产”。
- 勾选五项资产并点击下载，真实 POST 返回 HTTP 200，`exported_count=4`；界面提示“批量下载完成，共导出 4 个文件”和缺失编号 `EQ-STK-101-005`。
- ZIP 共五个条目：以下四份原文件及 `导出说明.csv`。脚本直接比较 ZIP 条目内容与示例源文件的完整字节，并检查扩展名、格式及非 PNG 签名。

| ZIP 中的实际文件名 | 字节数 | 与源文件逐字节相同 |
| --- | ---: | --- |
| `0001-EQ-STK-101-001-sample-triangle.obj` | 49 | 是 |
| `0002-EQ-STK-101-002-sample-triangle.obj` | 49 | 是 |
| `0003-EQ-STK-101-003-sample-triangle.stl` | 161 | 是 |
| `0004-EQ-STK-101-004-sample-triangle.gltf` | 1042 | 是 |

`导出说明.csv` 对缺失资产标注“尚未上传原文件”，其他四项均标注“已导出”。两份原名均为 `sample-triangle.obj` 的文件以序号和资产编号消歧，两个条目及其字节都保留，未发生覆盖。以上六项检查全部通过；临时应用与数据库在执行结束后清理。

## 工作流原命令与结果

以下为 `.github/workflows/ci.yml` 三个测试任务在本地实际执行的全部 13 条原命令，均退出 **0**。工作目录与工作流一致，未替换为较小的测试子集。

| 工作目录 | 原命令 | 实测结果 |
| --- | --- | --- |
| `backend` | `pip install -r requirements.txt` | 安装成功 |
| `backend` | `pytest -v` | 182 passed |
| 仓库根目录 | `python -m pytest tests/test_asset_labels.py tests/test_label_sheet.py -q` | 9 passed |
| 仓库根目录 | `pip install -r examples/asset_labels/requirements-smoke.txt` | 安装成功 |
| 仓库根目录 | `python scripts/smoke-asset-labels.py` | A4、Letter、单张标签 PDF、二维码解码及真实资产详情均通过 |
| `backend` | `ruff check --select E9,F63,F7,F82 app tests benchmarks` | All checks passed! |
| `backend` | `python -m benchmarks.dxf_suite --output ../docs/dxf-benchmark-ci.json` | 30 个案例通过，生成文件无差异 |
| `frontend` | `npm ci` | 安装成功 |
| `frontend` | `npm run test` | 14 个文件、60 个测试通过 |
| `frontend` | `npm run build` | 类型检查与生产构建通过 |
| `spatial_backend/triangle_bvh` | `python -m compileall -q bvh_core` | 通过 |
| `spatial_backend/triangle_bvh` | `python -m unittest discover -s tests -v` | 6 个测试通过 |
| `spatial_backend/triangle_bvh` | `python -m bvh_core verify --seed 55 --triangles 20000 --queries 2000` | `status: ok`，查询与序列化校验通过 |

已有非阻断警告：`npm ci` 报告 13 个依赖漏洞（10 moderate、1 high、2 critical）；后端存在 httpx 弃用和重复 Operation ID 警告。本轮不升级无关依赖，也不把“测试通过”表述为“依赖无漏洞”。

Pages 部署任务只在 `main` 推送且仓库变量启用时触发。本地另以隔离临时目录按工作流实际命令构建静态沙箱、安装 Playwright Chromium，并通过 localhost 在 `/spatial-asset-hub/` 提供生产构建；工作流中的 curl 健康检查及 `node scripts/smoke-pages.mjs "$PAGES_URL"` 均退出 **0**。实测输出为：`PASS: room interactions, DXF workflow, planning and approvals, lifecycle dashboard, plus GeoJSON import, property filter, rectangle selection, map/result source-record links, and selected-only GeoJSON/CSV export while offline; zero browser errors or API calls`。本验证没有运行 GitHub Pages 配置、上传或远程部署 action，不代表线上发布。

## README 与既有测试的实际差异

以下为本任务前两轮已提交的累计差异，本轮没有再次修改这两个文件。基线 `a0764cd` 是首个任务提交的父提交，可用以下命令复核：

```bash
git -c diff.suppressBlankEmpty=true diff a0764cd..HEAD -- README.md frontend/tests/roomAssetMovement.spec.ts
```

`README.md` 增加 22 行：功能概述、上传/替换和 ZIP 操作、空选择/缺失/重名说明、脱敏示例及浏览器复现命令。既有测试增加 3 行、删除 2 行：普通申请人可以选择设备用于下载，但仍不能搬迁；隐藏搬迁按钮与从未调用搬迁 API 的断言保持不变。

````diff
diff --git a/README.md b/README.md
index d314437..74fbd79 100644
--- a/README.md
+++ b/README.md
@@ -9,6 +9,7 @@ SpatialAssetHub 是一套面向园区、办公楼和实验室的本地资产台
 - 解析 ASCII DXF 图纸，维护园区、楼栋、楼层、房间和设备层级，可按空间和属性筛选。
 - 在资产列表和资产详情查看房间、位置、维护、保修、使用说明、二维码和报修记录。
 - 为设备导入三维模型，在设备列表查看缩略图，在资产详情查看大图或下载原文件。
+- 在资产清单逐项上传或替换原文件，并勾选多项资产打包下载；支持任意扩展名，批量导出会列出缺失文件并自动区分重名文件。
 - 在“资产借还与到期”看板通过“登记借还”打开资产详情，并登记借出和归还：记录借用人、联系方式或备注、借出时间、预计归还日期，以及归还说明。
 - 资产列表显示当前借用人和应还日期，支持“可借用”“借出中”“已逾期”筛选；空间筛选仍然可以叠加使用。
 - 预计归还日期可以在借期间修改，用于登记延期；归还后当前状态恢复为可借用，完整借还历史按时间倒序保留。
@@ -70,6 +71,27 @@ Linux 主机若缺少 Chromium 系统依赖，可将浏览器安装命令改为

 也可从资产详情页打开单台设备的标签打印窗口。版式支持 A4、Letter 和单张标签，单张默认尺寸为 50 × 30 毫米。“标签尺寸”提供 40 × 20、50 × 30、70 × 40 毫米预设，也可自定义宽高。资产名称和编号可按需显示。

+## 上传与批量下载资产原文件
+
+1. 登录 `admin` 或 `manager` 账号，打开资产清单。在对应设备行点击“上传/替换”，选择该设备的原文件；再次上传会替换该设备已保存的文件。后端不按扩展名限制上传，按原始字节保存文件。
+2. 勾选一项或多项设备，点击“下载所选原文件”获取 ZIP。请至少勾选一项；没有选择时按钮不可用，空选择请求也会被拒绝。
+3. ZIP 中的 `导出说明.csv` 会逐项说明导出结果，并列出资产不存在或尚未上传原文件的项目。多个原文件同名时，导出会在文件名前加序号和资产编号，避免重名覆盖。
+
+`examples/asset_download/` 提供三个不含真实资产信息的最小几何示例，可用于演示上传和下载：`sample-triangle.obj`、ASCII 格式的 `sample-triangle.stl`，以及 glTF 2.0 JSON 格式的 `sample-triangle.gltf`。这些示例展示常见格式，不构成扩展名限制。
+
+可用真实浏览器复现批量下载验收。脚本会启动临时数据库上的 FastAPI 和已构建的 Vue 前端，通过“房间设备清单”上传脱敏样例、勾选资产并下载 ZIP，核对解压后的原始字节、格式、同名文件区分和未上传提示，同时检查空选择会被拒绝。运行结果写入 `artifacts/asset-original-file-download/verification.json`：
+
+```bash
+python3 -m venv .venv/asset-original-download
+source .venv/asset-original-download/bin/activate
+python -m pip install -r backend/requirements.txt playwright
+python -m playwright install chromium
+(cd frontend && npm ci && npm run build)
+python scripts/smoke_asset_original_file_download_ui.py
+```
+
+Linux 主机若缺少 Chromium 系统依赖，可将浏览器安装命令改为 `python -m playwright install --with-deps chromium`。
+
 ## 借出、延期与归还

 1. 登录后打开“资产借还与到期”，按园区、楼栋、楼层、房间或资产编号筛选设备。列表显示可借用、在借或逾期状态，也会显示在借设备的借用人和预计归还日期。
diff --git a/frontend/tests/roomAssetMovement.spec.ts b/frontend/tests/roomAssetMovement.spec.ts
index 531ba28..d8aa6c6 100644
--- a/frontend/tests/roomAssetMovement.spec.ts
+++ b/frontend/tests/roomAssetMovement.spec.ts
@@ -166,13 +166,14 @@ describe('房间设备批量搬迁权限', () => {
     wrapper.unmount()
   })

-  it('普通申请人看不到设备选择框和搬迁入口', async () => {
+  it('普通申请人可选择设备下载原文件，但看不到搬迁入口', async () => {
     const wrapper = mount(RoomAssetInventoryPage, {
       props: { live: true, rooms, floors, currentRole: 'requester', currentActor: 'requester.lin' },
     })
     await flushPromises()

-    expect(wrapper.find('input[aria-label="选择设备 激光测距仪（EQ-101）"]').exists()).toBe(false)
+    expect(wrapper.find('input[aria-label="选择设备 激光测距仪（EQ-101）"]').exists()).toBe(true)
+    expect(wrapper.find('button.download-button').exists()).toBe(true)
     expect(wrapper.find('button.move-button').exists()).toBe(false)
     expect(spatialApi.moveAssets).not.toHaveBeenCalled()
     wrapper.unmount()
````
