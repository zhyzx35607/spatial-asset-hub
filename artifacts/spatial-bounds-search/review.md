# 空间范围查询真实浏览器验收

真实启动 FastAPI、临时 SQLite 与生产版 Vue 前端，以本地 GeoJSON 和 Chromium 完成验收。默认构建模式和 `--skip-build` 模式均退出 0；两份运行报告分别位于临时目录 `asset-bounds-search-default-final/report.json` 与 `asset-bounds-search-skip-final/report.json`。

```bash
python -B scripts/smoke_asset_bounds_search.py --output-dir "$TMPDIR/asset-bounds-search-default-final"
python -B scripts/smoke_asset_bounds_search.py --skip-build --output-dir "$TMPDIR/asset-bounds-search-skip-final"
```

查询范围为西 120°、南 30°、东 121°、北 31°，结果为相交 2、范围外 1、空间未知 1。与东边界接触的多边形计入相交；地图和结果列表 ID 一致。Point 和 Polygon 原始 GeoJSON 与导入内容相同，`geometry: null` 记录单独显示且未伪造地图位置。无效经度输入显示中文错误并取消旧查询；清空恢复全部可定位记录；无相交范围得到 0/3/1。

两种模式的控制台错误、页面异常和 HTTP 5xx 均为 0。应用日志记录了正常 shutdown；临时数据库目录已清理，未发现烟测、Uvicorn 或 Chromium 残留进程。

结果截图：[范围查询结果.png](范围查询结果.png)。
