# glTF 本地路径首次使用审计

## 范围与基线

本记录基于 2026-12-19 05:45–05:51 UTC 的本地基线检查及 GitHub 公开页面快照，不保证此后仍是最新状态。基线提交为 `0d5936a247d1ca790802527657ea8948e1edcee9`。仓库为 shallow checkout，父提交 `51798a674bf8481436be9562ee892a89b9c20693` 的对象在本地不可用；历史变更范围通过公开提交补丁交叉核实，而不是假定本地已有完整历史。

本次 #60 的范围是本地 `.gltf` 路径首次使用及用户可见结果，不是重新实现已有依赖检查，也不是重复声称修复 #58 的 Triangle BVH checkout 问题。

## 历史修复与本次缺口

基线提交说明关联 `Closes #58`，描述 `Triangle BVH Query Backend` 在 `Checkout repository` 步骤的失败。公开提交补丁实际只有两项删除：mode `160000` 的 `.worker25` 和 `.worker26` gitlink；没有修改 glTF 检查器、API、模型详情页或工作流。

这能够确认历史清理的实现范围，不能替代那次 checkout 的完整失败日志。本轮未取得对应旧失败的完整日志，因此不把 gitlink 删除直接写成已经证明的完整根因，也不把本次路径入口改动归因为修复该历史失败。

## 已有正式链路

以下位置均按基线 `HEAD` 核对，避免将工作区新增实现误认为原有能力：

- `spatial_asset_hub/asset_models/gltf_dependencies.py` 已提供 `inspect_gltf_dependencies(model_id, filename, original, files_root)`，返回依赖状态、去重后的缺失文件和可复制文本；原模块没有 CLI、`main()` 或 `__main__` 入口。
- `GET /api/asset-models/{model_id}/dependencies` 从数据库取得模型，并用应用配置的模型文件根目录调用同一检查器；正式资源按模型编号子目录存放，不以进程当前目录作为依赖根目录。离线打包也复用该检查器。
- 模型详情页已有“检查依赖”按钮、依赖状态表格和缺失清单复制功能；`unchecked` 的提示不等同于文件存在。
- 底层原本已对 URI 进行严格百分号解码，并限制本地依赖留在模型目录内；已有测试覆盖中文、空格、重复引用、远程和内嵌资源、不安全路径等。不能把这次首次入口补齐描述成修复原有中文 URI 解码。

相关基线位置：`spatial_asset_hub/asset_models/api.py` 的依赖检查路由、`backend/app/room_audits.py` 的 `renderDependencies`、`backend/tests/test_gltf_dependencies.py` 的编码引用及安全路径测试。

## 首次使用复现

使用 Python 3.12.3，从模型目录以外的工作目录运行从基线提取的原模块，传入包含中文和空格的真实模型路径。模型引用了已存在的 `mesh%20data.bin` 和缺失的 `%E7%BC%BA%E5%A4%B1%20%E8%B4%B4%E5%9B%BE.png`。

| 操作 | 实测结果 |
| --- | --- |
| `python baseline_gltf_dependencies.py "…/中文 空格/7/模型.gltf"` | 退出码 0，标准输出和标准错误均为 0 字节；没有可见检查结果 |
| 导入相同基线模块，按正式参数调用 `inspect_gltf_dependencies` | `mesh data.bin` 为 `present`；`缺失 贴图.png` 为 `missing`；缺失文本正确包含中文文件名 |

因此复现到的是“把库模块当路径检查命令执行会静默结束”的入口缺口，而非底层不支持中文、空格或模型目录外调用。新入口应将模型文件路径显式映射到其依赖根目录，复用既有解析和安全约束，并提供首次使用者能看懂的结果与错误；正式模型存储/API 契约应继续兼容。

## 远端 CI 快照与访问边界

公开仓库为 `zhyzx35607/spatial-asset-hub`。2026-12-19 05:47 UTC 的运行列表快照中，最新显示为 **CI #163**（run `50446229879`），创建于 **2026-12-19 04:58:58 UTC**，结论为成功；提交 SHA 与上述基线完全一致。运行详情页显示：

| Job | 基线 #163 |
| --- | --- |
| Backend FastAPI & DXF Engine Tests | 成功 |
| Frontend Vue 3 Typecheck, Vitest & Build | 成功 |
| Triangle BVH Query Backend | 成功 |
| Linked Model Comparison Browser Smoke | 成功 |
| Deploy static offline demo to GitHub Pages | 跳过 |

同一列表当前页显示的最近一次失败为 **CI #145**（run `49969415855`，2026-12-17 03:39:24 UTC，PR #44）。本轮重新核对详情页，失败 job 为 `Linked Model Comparison Browser Smoke`，其余三个检查 job 成功，部署跳过。公开注解含 smoke 退出码 1；该 job 页面可见步骤名 `Verify asset catalog filtering and linked scene selection`，但正文日志要求登录，无法据此还原失败断言或根因。页面同时存在 checkout 收尾相关 git 退出码 128 的警告；警告不能推翻 job 结论，也不能冒充 #58 对应失败的完整证据。

匿名 REST 运行列表请求在 2026-12-19 05:47 UTC 返回 HTTP 403 `API rate limit exceeded`，剩余额度为 0；公开 HTML 的运行列表、两个运行详情、失败 job 页和提交补丁均返回 HTTP 200。REST 限流不等于所有 CI 页面不可访问，公开摘要可读也不等于完整日志可读。本审计未读取凭据、登录、安装环境、更新 Git refs 或修改远端状态。

旧的 `docs/gltf-offline-package-ci-audit.md` 记录的是更早时点的 #158 快照，不应继续称为本轮最新结果。上述 #163 的成功仅属于基线提交；本地检查和本文档均不能证明本次尚未提交的工作区变更已通过远端 CI。最终提交对应的远端运行仍需另行核实。

## 证据与验证

原始响应和复现材料仅存于临时证据目录，未纳入仓库；这里以 `$TMPDIR/validation/audit/` 代指该目录：

- `06-run-summary-and-entry-contract.log`：公开运行列表白名单摘要及既有入口契约。
- `08-baseline-first-use-reproduction.log`：旧模块静默执行与同一基线库调用成功的对照。
- `10-run-detail-whitelist.log`：#163、#145 的 job 名称及结论。
- `11-failure-job-access.log`：公开失败 job 页可读、正文日志要求登录的边界。
- `baseline-commit.body`、`latest-run.body`、`failure-run.body`、`failure-job.body`：未公开附带的原始补丁及页面响应。

原始响应可能带有访问元数据，不应直接复制到公开报告或上传为产物。

## 本次实现与本地验收

本次在既有检查模块增加直接传模型路径的中文命令入口，与正式 API 共用原有解析和安全边界；没有重新实现 URI 解码。新增缺件修复项保留所属模型、原始引用和预期本地位置，详情页直接展示并支持复制；本机命令显示本机绝对路径，API 继续使用配置根目录下的相对位置，避免暴露服务器路径。

2026-12-19 在仓库外的全新 Python 3.12 虚拟环境按 README 安装后端依赖，并原样执行新增的两个本地检查命令块。中文和空格模型路径在另一临时工作目录检查，齐全、移走贴图、补回后的退出码依次为 `0 → 1 → 0`。实际缺件输出如下，临时目录统一脱敏：

```text
模型：$TMPDIR/spatial-gltf-demo.临时名/模型 目录/场景 模型.gltf
检查结果：存在缺失或受阻的本地引用。
[已找到] 缓冲 数据.bin
[缺失] 贴图 目录/底色 图.png
模型：$TMPDIR/spatial-gltf-demo.临时名/模型 目录/场景 模型.gltf
引用 URI：%E8%B4%B4%E5%9B%BE%20%E7%9B%AE%E5%BD%95/%E5%BA%95%E8%89%B2%20%E5%9B%BE.png
预期路径：$TMPDIR/spatial-gltf-demo.临时名/模型 目录/贴图 目录/底色 图.png
远程引用仅列出，未检查其可用性；检查过程不访问网络。
```

上述命令为 `python "$SPATIAL_HUB_REPO/spatial_asset_hub/asset_models/gltf_dependencies.py" "$MODEL"`，工作目录为 `$TMPDIR/spatial-gltf-cwd.临时名`，缺件阶段退出码为 `1`，标准错误为空。完整命令、工作目录、退出码及未经截断的输出保存在 `$TMPDIR/validation/readme-path-first-use.log`；安装与快捷入口记录分别为 `readme-backend-install.log`、`readme-quick-start.log`。这些文件只作为本地证据，不提交含实际环境路径的原始日志。

全新环境另按 README 启动真实 `uvicorn app.main:app --app-dir backend --reload`，仅将监听地址改为回环地址、端口改为临时端口。健康检查、演示账号登录、登录后资产详情和前端依次返回 `200 / 303 / 200 / 200`；详情包含“检查关联文件”，服务最终正常停止，退出码 `0`。完整记录为 `readme-backend-http.log` 和 `readme-backend-server.log`。

保留原有测试断言与工作流，按 CI 命令执行的本地结果：

| 验证 | 结果 |
| --- | --- |
| `python scripts/smoke_gltf_path_first_use.py` | 通过；从临时工作目录隔离调用正式入口，验证绝对/相对路径三态、内嵌、远程及输入错误，每阶段逐字节核对只读 |
| 后端 `pytest -v` | 298 项通过，9 个既有警告 |
| glTF 相关回归 | 63 项通过 |
| 后端 CI Ruff、DXF benchmark | 全部退出 `0` |
| 前端 `npm run test` | 21 个文件、138 项通过 |
| 前端普通、Pages 和 API-backed 构建 | 全部退出 `0` |
| BVH 编译、行为测试、合成查询验证 | 全部退出 `0` |
| 资产标签测试、PDF/二维码真实冒烟 | 全部退出 `0` |
| 全部既有浏览器冒烟 | 全部通过；glTF 检查另验证修复表、真实剪贴板、旧 API 兼容与源文件保持 |

命令与完整输出均保存在 `$TMPDIR/validation/`；专项入口记录为 `gltf-path-first-use.log`，各项退出码见 `checks.tsv`。本地验收不能替代本次最终提交 SHA 对应的远端 CI，不能用上述基线 #163 的绿灯放行本次变更。
