# glTF 离线打包 CI 审计记录

## 审计快照

本记录基于 2026-12-18 19:12–19:14 UTC 访问 GitHub 公开页面和 REST API 的结果，不保证此后仍是最新状态。执行本地比对时，工作区 `HEAD` 为 `29b6432`。

公开工作流运行列表在 19:12:27 UTC 返回共 158 次运行。最新运行是 [CI #158](https://github.com/zhyzx35607/spatial-asset-hub/actions/runs/50358394819)，提交 `29b6432e3cdc0764ea73122047ac8a5901406771`，于 2026-12-18 18:15:25 UTC 创建并以 `success` 结束。该运行的提交 SHA 与本地 `HEAD` 一致。

截至同一公开运行列表快照，最近一次失败是 [CI #145](https://github.com/zhyzx35607/spatial-asset-hub/actions/runs/49969415855)，提交 `9c124a8507c9454bf4829647578200f30423dd5e`，为 2026-12-17 03:39:24 UTC 的 pull request 运行。可访问的 job 元数据显示：`Linked Model Comparison Browser Smoke` 失败；`Triangle BVH Query Backend`、`Backend FastAPI & DXF Engine Tests` 和 `Frontend Vue 3 Typecheck, Vitest & Build` 成功；`Deploy static offline demo to GitHub Pages` 跳过。随后 [CI #146](https://github.com/zhyzx35607/spatial-asset-hub/actions/runs/49977721719) 在提交 `0a28987730e7fecc1dca29c2c87cdffdfdef1d33` 上于 2026-12-17 04:41:54 UTC 成功。

## 日志访问限制

当前环境没有 GitHub CLI 登录凭据（`gh auth status` 显示未登录）。匿名公开 REST API 可读取上述运行摘要和 #145 的 job 元数据，但于 2026-12-18 19:14:09 UTC 请求失败 job 的日志时返回 HTTP 403，响应为 `Must have admin rights to Repository.`。GitHub 页面也要求登录后查看日志。因此这里只能确认 #145 的失败 job 名称，无法确认具体失败断言、异常堆栈或根因；不能据此把后续代码更改认定为该次失败的修复。

2026-12-18 19:48–19:52 UTC 再次尝试检查运行列表、#145 job 和日志时，匿名 API 均返回 HTTP 403 `API rate limit exceeded`，剩余额度为 0，报告的重置时间为 20:25:57 UTC；三个 GitHub 网页请求均在 40 秒后超时。该次复核不能确认当前最新运行，也不能补足 #145 的根因。原历史快照中的日志权限错误与本轮 API 限流是两次不同的访问限制。记录和响应保存在 `$TMPDIR/validation/github-recheck-final.log` 及相邻证据文件中。

## 本地复核范围

原工作流共有 5 个 job，平台均为 `ubuntu-latest`，原配置没有平台矩阵。完整命令、工作目录和环境记录在 `$TMPDIR/validation/workflow-structure-final.log`。解析工作流 YAML 并移除本次新增的离线打包浏览器烟测和证据上传步骤后，与基线 `HEAD` 配置相同；没有缩减原检查或改变成功条件。独立三角 BVH 工作流命令在 Python 3.12.3 下均通过，结果见 `$TMPDIR/validation/triangle-bvh-final.log`。

本地检查和浏览器烟测结果不代表新提交已在 GitHub Actions 通过。最终提交 SHA 对应的远端运行及必需检查，须在推送后另行核实；本记录不把历史 #158 的成功状态或本地结果当作该提交的远端 CI 证据。

## 本次工作流变更

`.github/workflows/ci.yml` 新增离线打包浏览器烟测，以及 `if: always()` 的证据上传步骤。烟测写入 runner 临时目录并使用已构建的 `frontend/dist`；上传仅匹配证据目录中的 `*.json`、`*.png` 和 `*.zip`，保留 7 天，不匹配 `app.log`。

已将当前 YAML 与 `HEAD` 版本解析后，移除这两个新增步骤并完整比较：全部 5 个 job 的配置及原步骤相等，现有触发范围和 Pages 依赖未改变。`git diff --check -- .github/workflows/ci.yml` 通过。该配置检查不代表本次新烟测已经在远端 CI 运行。
