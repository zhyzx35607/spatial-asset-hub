# SpatialAssetHub 空间资产管理平台

SpatialAssetHub 是一个面向园区和办公空间的本地资产台账应用。它把楼栋、楼层、房间、设备和设备生命周期记录放在同一套界面中，使用 SQLite 保存数据，适合在内网或开发环境快速部署。仓库中的种子数据均为虚构演示数据，不包含真实场地资料。

## 功能亮点

- 解析 ASCII DXF 图纸，维护园区、楼栋、楼层、房间和设备层级，可按空间和属性筛选。
- 在资产列表和资产详情查看房间、位置、维护、保修、使用说明、二维码和报修记录。
- 在“资产借还与到期”看板通过“登记借还”打开资产详情，并登记借出和归还：记录借用人、联系方式或备注、借出时间、预计归还日期，以及归还说明。
- 资产列表显示当前借用人和应还日期，支持“可借用”“借出中”“已逾期”筛选；空间筛选仍然可以叠加使用。
- 预计归还日期可以在借期间修改，用于登记延期；归还后当前状态恢复为可借用，完整借还历史按时间倒序保留。
- 支持房间盘点、房间内设备批量搬迁、楼层平面图定位、资产二维码标签、设备预约、维修工单、维护历史、保修和折旧汇总。
- 所有借还、资产和空间资料均写入 SQLite。应用重启后，当前借用状态、历史记录和空间归属保持一致。

## 安装与一键运行

使用 Docker Compose 可以同时启动后端和前端服务；Docker 会在镜像中准备运行时，无需在主机单独安装 Python 或 Node.js：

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

SQLite 文件保存在 Compose 数据卷中。正式部署请使用独有的随机会话密钥、HTTPS 和安全 Cookie，不要沿用上面的演示密码。

### 分开启动后端和前端

后端开发服务器：

```bash
export TMPDIR="$PWD/.tmp"
mkdir -p "$TMPDIR/venv"
python3 -m venv "$TMPDIR/venv/spatial-asset-hub"
source "$TMPDIR/venv/spatial-asset-hub/bin/activate"
python -m pip install -r backend/requirements.txt
export SPATIAL_HUB_SESSION_SECRET="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
export SPATIAL_HUB_AUTH_USERS_JSON='{"demo-admin":{"password":"demo-admin-pass-local-only","role":"admin"},"demo-user1":{"password":"demo-user1-pass-local-only","role":"requester"}}'
export SPATIAL_HUB_COOKIE_SECURE=false
uvicorn app.main:app --app-dir backend --reload --host 0.0.0.0 --port 8000
```

前端开发服务器（另开终端）：

```bash
cd frontend
npm ci
npm run dev -- --host 0.0.0.0
```

前端开发地址为 <http://localhost:5173>；登录可访问 <http://localhost:5173/auth/login?next=/>，认证请求由 Vite 转发至后端。后端接口文档为 <http://localhost:8000/docs>。如需手机访问，把前端命令中的监听地址保留为 `0.0.0.0`，并在同一局域网中使用开发机的实际地址。

## 借出、延期与归还

1. 登录管理员后打开“资产借还与到期”，按园区、楼栋、楼层、房间或资产编号筛选设备。列表中的“借用状态”会显示“可借用”“借出中”或“已逾期”；借出设备同时显示当前借用人和预计归还日期。
2. 在设备行点击“登记借还”打开详情，再选择“登记借出”，填写借用人、联系方式或备注和预计归还日期。借出时间由应用记录，保存后列表立即显示当前借用人。
3. 借出期间需要延长使用时间时，在同一资产详情编辑预计归还日期并保存。修改只影响当前借用记录，不会删除原借出时间或历史记录；日期早于今天时，列表会进入“已逾期”筛选。
4. 设备归还时选择“登记归还”，填写归还说明后保存；实际归还时间由应用记录。资产会恢复为可借用，下一次借出前不会复用上一条当前记录。
5. 在资产详情的“借还历史”中按时间查看每次借出、延期和归还信息。归还后的记录仍可查询；应用重启后再次打开同一资产，历史和当前状态应保持一致。

借还记录不包含审批流。借用人可以是姓名、部门或团队名称，联系方式和备注用于现场交接说明。资产列表的空间筛选与借用状态筛选可以同时使用，方便先定位房间再查找逾期设备。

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
export TMPDIR="$PWD/.tmp"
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
- 仅用于开发的虚构样例位于 `backend/sample_data/` 与 `backend/app/seed.py`。

## 许可

本项目采用 MIT 许可证，详见 [LICENSE](LICENSE)。
