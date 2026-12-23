# 重复资源核对样例

此目录仅包含合成内容，可用于理解重复资源审查结果，不对应真实资产或主机文件系统路径。

- `calibration-record-a.txt` 与 `calibration-record-copy.txt` 内容完全相同，`other-record.txt` 内容不同。它们示意重复原文件审查。
- `synthetic-triangle.obj` 与 `synthetic-triangle-copy.obj` 内容逐字节相同，`synthetic-triangle-near.obj` 只改动一个顶点坐标，内容摘要不同。
- `synthetic-tetrahedron.stl` 和 `synthetic-points.ply` 是独立格式样例，不会与 OBJ 重复组匹配。
- `duplicate-review.csv` 展示重复原文件报告字段，`spatial-model-duplicate-review.csv` 展示空间模型报告字段、SHA-256、处理建议和应用内下载路径。

正式入口位于首页“房间设备清单”中的重复原文件及已存储三维模型审查面板。示例 CSV 中的编号和下载路径仅用于展示字段格式。这些文件不会自动导入资产库，审查操作也不会删除、替换或移动文件。
