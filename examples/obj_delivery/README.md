# OBJ 材质、贴图检查与交付示例

本目录只有虚构的单三角形、简短 MTL 和 2 × 2 ASCII PPM 棋盘贴图，不含真实资产资料。正式 CLI 只用 Python 3.11+ 标准库，无需安装依赖、启动网页或连接网络。以下命令均从仓库根目录运行；输入样例只读，输出和修复副本均放在新建的 `$TMPDIR` 子目录中。

## 三组样例

| 目录 | 文件与预期结果 |
| --- | --- |
| `complete/` | `model.obj`、`materials/model.mtl`、`textures/checker.ppm` 均齐全；退出 `0`，可生成交付 ZIP。 |
| `missing_mtl/` | 只有 `model.obj`；报告 `model.obj:1` 引用的 `materials/model.mtl` 缺失，退出 `1`，不生成 ZIP。 |
| `missing_texture/` | 有 `model.obj` 和 `materials/model.mtl`；报告 `materials/model.mtl:3` 引用的 `../textures/checker.ppm` 缺失，预期路径为 `textures/checker.ppm`，退出 `1`，不生成 ZIP。 |

三份 OBJ 和两份 MTL 分别逐字节相同，差别仅在配套文件是否存在。MTL 相对于 OBJ 定位，贴图相对于 MTL 所在目录定位，因此 `materials/model.mtl` 中的 `../textures/checker.ppm` 合法且仍在资产根目录内。缺 MTL 时尚不能得知其中有哪些贴图，请补回 MTL 后再次检查。

## 完整检查、打包和解压

复制运行以下命令。`mktemp -d` 每次创建新目录，`complete.zip` 尚不存在；CLI 不会覆盖已有文件：

```bash
export TMPDIR="${TMPDIR:-$(mktemp -d)}"
mkdir -p "$TMPDIR"
OBJ_WORK="$(mktemp -d "$TMPDIR/obj-delivery.XXXXXX")"
python3 -m spatial_asset_hub.asset_models.obj_dependencies \
  examples/obj_delivery/complete/model.obj \
  --root examples/obj_delivery/complete --output "$OBJ_WORK/complete.zip"
python3 -m zipfile -l "$OBJ_WORK/complete.zip"
python3 -m zipfile -e "$OBJ_WORK/complete.zip" "$OBJ_WORK/unpacked"
printf '本次交付与修复目录：%s\n' "$OBJ_WORK"
```

解压结果：

```text
unpacked/
├── model.obj
├── materials/
│   └── model.mtl
├── textures/
│   └── checker.ppm
└── 交付清单.txt
```

在支持 OBJ／MTL 和 PPM 的本地工具中打开 `unpacked/model.obj`，不要单独移动模型、材质或贴图。ZIP 保留三份输入的原始字节与相对目录，中文清单列出归档文件和引用来源行号；不收集无关文件、不改写引用、不携带查看器。

只检查而不生成包，或获得 JSON：

```bash
python3 -m spatial_asset_hub.asset_models.obj_dependencies \
  examples/obj_delivery/complete/model.obj --root examples/obj_delivery/complete
python3 -m spatial_asset_hub.asset_models.obj_dependencies \
  examples/obj_delivery/complete/model.obj --root examples/obj_delivery/complete --json
```

`--json` 也可与 `--output` 同用，但仍须指定尚不存在的输出文件。JSON 中的 `dependencies` 含 `source`、`line`、`reference`、`path`、`status`、`reason`，`missing_files` 是缺件路径，`repair_text` 是中文补件说明，`ready` 表示是否可交付。

## 缺件拒绝和修复

沿用上一步的 `OBJ_WORK`。下面预期两次退出码均为 `1`，两个 ZIP 均不存在；用 `||` 保存预期失败，兼容开启 `set -e` 的终端：

```bash
for sample in missing_mtl missing_texture; do
  status=0
  python3 -m spatial_asset_hub.asset_models.obj_dependencies \
    "examples/obj_delivery/$sample/model.obj" \
    --root "examples/obj_delivery/$sample" --output "$OBJ_WORK/$sample.zip" || status=$?
  printf '%s 退出码：%s（预期为 1）\n' "$sample" "$status"
  test "$status" -eq 1
  test ! -e "$OBJ_WORK/$sample.zip"
done
```

仅在临时目录中修复缺 MTL 的副本，原始样例保持不变；贴图也一并补齐：

```bash
cp -R examples/obj_delivery/missing_mtl "$OBJ_WORK/repaired"
cp -R examples/obj_delivery/complete/materials \
  examples/obj_delivery/complete/textures "$OBJ_WORK/repaired/"
python3 -m spatial_asset_hub.asset_models.obj_dependencies \
  "$OBJ_WORK/repaired/model.obj" --root "$OBJ_WORK/repaired" \
  --output "$OBJ_WORK/repaired.zip" --json
```

最后一次预期退出 `0`。实际资料应按报告的来源文件、行号和预期路径补齐，而不是随意替换材质或贴图。只有贴图缺失时，保留现有 MTL，在报告预期的 `textures/` 目录补齐对应文件后重查即可。

## 解析范围和安全边界

- OBJ／MTL 为 UTF-8，可带 BOM，支持反斜杠续行和 `#` 注释；名称中的空格或 `#` 应加引号。`mtllib` 可指定多个文件，有空格的路径必须加引号，例如 `mtllib materials/a.mtl "materials/b c.mtl"`。
- MTL 识别 `map_*`、`bump`、`disp`、`decal`、`refl`、`norm`，支持常见贴图选项 `-o`、`-s`、`-t`、`-mm`、`-bm`、`-boost`、`-texres`、`-blendu`、`-blendv`、`-cc`、`-clamp`、`-imfchan`、`-type`、`-colorspace`、`-halo`；未知选项或无效参数会阻断交付。
- `..` 仅允许在规范化后仍处于 `--root` 内的依赖引用中使用；主模型选择路径不得包含 `..`。绝对路径、含反斜杠的路径、根目录外路径、符号链接、网络引用只提示，不读取、不打包、不联网，且阻止交付。目录分隔符使用 `/`，不支持用反斜杠转义名称。
- 依赖齐全不等于模型可正确渲染：不验证 `usemtl` 名称、不解码／验证图片、不保证材质渲染效果，也不会为网页增加贴图预览。此处 PPM 是合法的纯文本图片，但并非所有查看器都支持。
- 退出码 `0` 表示依赖齐全（提供 `--output` 时已写入新 ZIP）；`1` 表示缺件、远程或受阻引用，未交付；`2` 表示参数、输入或输出错误，包括已有输出文件。

## 已有网页入口

在资产详情“三维模型”区域上传 `complete/model.obj`，仍通过“检查关联文件”和“下载离线包”操作。网页只上传模型本身；部署者把 `complete/materials/`、`complete/textures/` 放到后端 `SPATIAL_HUB_MODEL_FILES_ROOT/<model_id>/`，保持相对结构。OBJ 字节由上传接口保存，不需要再复制 `model.obj`。未配置时根目录为 SQLite 数据库所在目录下的 `model-files/`；替换上传会获得新 `model_id`，不能沿用旧 ID 的配套目录。

`model_id` 是上传响应 `download_url` 中 `/api/asset-models/<model_id>/download` 的数字，不是资产编号。正式接口为 `GET /api/asset-models/{model_id}/dependencies` 和 `GET /api/asset-models/{model_id}/offline-package`；缺件或受阻时离线包返回 HTTP `409`，不提供不完整 ZIP。部署及其他 glTF 用法见仓库根目录 `README.md`。

专项 smoke 命令（仅需 Python 3.11+ 标准库，无需后端／前端／浏览器）：

```bash
export TMPDIR="${TMPDIR:-$(mktemp -d)}"
mkdir -p "$TMPDIR"
python3 scripts/smoke_spatial_obj_delivery.py
```
