from spatial_asset_hub.asset_models.obj_dimensions import main


def test_cli_reports_dimensions_and_continues_after_empty_obj(tmp_path, capsys):
    (tmp_path / "negative.obj").write_text(
        "v -1000 -2000 -3000\nv 0 0 0\nv -500 -1000 -1500\n",
        encoding="utf-8",
    )
    (tmp_path / "empty.obj").write_text("# no vertices\n", encoding="utf-8")

    result = main(
        [str(tmp_path), "--unit", "mm", "--target-size", "500", "1000", "2000"]
    )

    output = capsys.readouterr()
    assert result == 1
    assert "文件：negative.obj" in output.out
    assert "顶点数：3" in output.out
    assert "包围盒尺寸：X 1 米，Y 2 米，Z 3 米" in output.out
    assert "X 轴超出 0.5 米" in output.out
    assert "Y 轴超出 1 米" in output.out
    assert "Z 轴超出 1 米" in output.out
    assert "无法测量：empty.obj：OBJ 文件没有顶点" in output.err


def test_cli_leaves_unknown_unit_as_model_coordinates(tmp_path, capsys):
    (tmp_path / "plane.obj").write_text(
        "v -2 1 0\nv 3 1 0\nv 0 1 0\n", encoding="utf-8"
    )

    result = main([str(tmp_path)])

    output = capsys.readouterr()
    assert result == 0
    assert "源单位：未指定" in output.out
    assert "包围盒尺寸：X 5 模型单位，Y 0 模型单位，Z 0 模型单位" in output.out
    assert "米" not in output.out


def test_cli_reports_unmeasurable_coordinate_range(tmp_path, capsys):
    (tmp_path / "overflow.obj").write_text(
        "v -1e308 0 0\nv 1e308 0 0\n",
        encoding="utf-8",
    )

    result = main([str(tmp_path)])

    output = capsys.readouterr()
    assert result == 1
    assert "无法测量：overflow.obj：模型坐标范围过大，无法测量尺寸" in output.err
