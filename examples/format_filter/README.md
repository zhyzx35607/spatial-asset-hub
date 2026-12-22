# 多格式资产筛选示例

这个目录是一个独立的资产目录夹具，用于演示文件格式和预览状态的组合筛选，以及资产清单 CSV 的列和行顺序。四项资产、三个 ASCII 模型文件和所有预期结果都放在本目录中，不需要启动后端、安装第三方库或使用浏览器。

## 夹具内容

| 资产编号 | 资产名称 | 模型文件 | `file_format` | `preview_status` | CSV 中的当前预览状态 |
| --- | --- | --- | --- | --- | --- |
| `FF-NONE-004` | 无模型资产 | 无 | 空 | `missing` | `无模型` |
| `FF-OBJ-001` | 巡检支架 | `models/inspection.obj` | `OBJ` | `available` | `可预览` |
| `FF-PLY-003` | 相机点云 | `models/camera.ply` | `PLY` | `missing` | `不可预览` |
| `FF-STL-002` | 工装夹具 | `models/fixture.stl` | `STL` | `available` | `可预览` |

`OBJ` 和 `STL` 文件包含三角面，可以作为可预览模型示例。`PLY` 文件代表已有模型但当前没有可用预览的格式。`FF-NONE-004` 没有关联模型，仍会出现在完整资产目录中。

`assets.json` 是资产清单。模型路径相对于本目录，`model_size_bytes` 记录模型原始字节数。`expected_filters.json` 列出每个筛选组合预期返回的资产编号。模型文件是短小的 ASCII 文本，便于直接查看和复制夹具。

## 组合筛选

正式设备登记列表接口可以同时接收两个条件：

```text
GET /api/equipment-checkout/assets?file_format=OBJ&preview_status=missing
```

`file_format` 根据模型文件扩展名匹配，忽略大小写，也接受带前导点的写法，例如 `.sTl`。没有模型的资产没有文件格式，因此不会匹配任何格式条件。`preview_status=available` 只选择有可用预览的模型，`preview_status=missing` 选择没有可用预览的模型，包含 `PLY` 示例和无模型资产。两个条件同时设置时采用 AND 逻辑。这个夹具中的 `OBJ` 加 `missing` 组合预期为空交集。

`expected_filters.json` 还覆盖不设置条件、单独按格式、单独按预览状态，以及带点号和混合大小写的格式值。预期编号始终按照 `assets.json` 的资产顺序排列。该顺序按后端 `list_assets()` 使用的资产编号升序排列。

无模型资产在列表中保留资产编号和名称，模型文件名、格式和大小为空。它属于 `preview_status=missing`，但 CSV 的当前预览状态单独写为 `无模型`，用于区分已有模型但不可预览的 `不可预览`。

## CSV 预期

`expected_inventory.csv` 模拟正式资产清单导出，使用 UTF-8 BOM 和 CRLF 行结束符。六列及顺序如下：

| 列 | 含义 |
| --- | --- |
| `资产编号` | 资产编号 |
| `资产名称` | 资产名称 |
| `文件名` | 关联模型的原始文件名，无模型时为空 |
| `文件格式` | 模型扩展名的大写形式，无模型时为空 |
| `文件大小（字节）` | 模型原始字节数，无模型时为空 |
| `当前预览状态` | `可预览`、`不可预览` 或 `无模型` |

CSV 行顺序跟随 `assets.json` 中的资产顺序。验证脚本会重新读取模型字节数，检查扩展名和清单字段，并逐项核对筛选交集、表头和 CSV 行。

## 验证

在仓库根目录运行：

```bash
python examples/format_filter/verify.py
```

也可以从本目录运行 `python verify.py`。脚本只使用 Python 标准库，成功时输出资产数量、筛选组合数量和 CSV 行数，失败时返回非零状态并指出不一致的字段。

验证正式 FastAPI 入口和导出行为（需要安装 `backend/requirements.txt`，无需前端或浏览器）：

```bash
python scripts/smoke_spatial_format_filter.py
```

这个入口会先执行上述夹具验证，再在隔离应用中上传合成模型并调用列表和 CSV 导出 API。脚本的关键断言是：

- 列表匹配数量等于预期，且实际资产编号集合与预期完全一致、没有重复。
- CSV 资产编号数量及集合与该组预期完全一致，因此没有额外的非匹配资产。
- 空交集的列表结果为 `[]`，导出结果严格等于六列表头行 `rows == [CSV_HEADER]`。
- 运行前后全量比较输入目录的相对文件路径和逐文件 SHA-256；任一文件新增、删除或内容变化都会失败。

一次本地实跑（`TMPDIR=/dev/shm/spatial-format-filter-ci-temp python scripts/smoke_spatial_format_filter.py`）通过：8 组匹配数量为 `4, 1, 1, 1, 2, 2, 0, 1`，无匹配组数为 `1`；导出仅包含匹配资产，空结果仅导出表头。前后均为 `8` 个输入文件，前后快照 SHA-256 完全相同，证明文件集合和内容一致。该 smoke 已加入 `.github/workflows/ci.yml` 的 `linked-model-browser-smoke` job。
