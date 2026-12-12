"""Physical geometry, pagination, and printable QR coverage."""

from __future__ import annotations

import re

import pytest

from spatial_asset_hub.label_sheet import (
    build_label_layout,
    count_pages,
    iter_label_placements,
    paginate_labels,
    qr_matrix,
    qr_svg,
    render_labels_pdf,
)


def test_default_sheet_dimensions_match_common_label_stock() -> None:
    a4 = build_label_layout()
    letter = build_label_layout(paper_size="letter")
    small = build_label_layout(layout="small")

    assert (a4.columns, a4.rows, a4.labels_per_page) == (3, 9, 27)
    assert (letter.columns, letter.rows, letter.labels_per_page) == (3, 10, 30)
    assert (small.page_width_mm, small.page_height_mm, small.labels_per_page) == (50, 30, 1)


def test_sheet_fit_starting_position_and_page_placements() -> None:
    layout = build_label_layout(
        label_width_mm=40,
        label_height_mm=20,
        start_position=60,
    )
    assert (layout.columns, layout.rows, layout.labels_per_page) == (5, 12, 60)
    assert count_pages(2, layout) == 2

    placements = list(iter_label_placements(["last cell", "next page"], layout))
    assert placements[0][1].page_index == 0
    assert placements[0][1].slot_index == 59
    assert placements[0][1].x_mm == pytest.approx(170)
    assert placements[1][1].page_index == 1
    assert placements[1][1].slot_index == 0
    assert placements[1][1].x_mm == pytest.approx(layout.margin_left_mm)


def test_pagination_preserves_empty_used_sheet_positions_and_selection_order() -> None:
    layout = build_label_layout(label_width_mm=100, label_height_mm=100, start_position=3)

    pages = paginate_labels(["first", "second", "third", "fourth"], layout)

    assert pages == [
        [None, None, "first", "second"],
        ["third", "fourth", None, None],
    ]


def test_small_labels_each_use_their_own_page() -> None:
    layout = build_label_layout(layout="small", label_width_mm=50, label_height_mm=30)

    assert count_pages(3, layout) == 3
    assert paginate_labels(["a", "b", "c"], layout) == [["a"], ["b"], ["c"]]
    assert [placement.page_index for _, placement in iter_label_placements(["a", "b", "c"], layout)] == [0, 1, 2]


def test_qr_outputs_include_a_four_module_quiet_zone() -> None:
    payload = "https://hub.example/assets/EQ-123"

    matrix = qr_matrix(payload)
    svg = qr_svg(payload)

    assert len(matrix) == len(matrix[0])
    assert all(not any(row) for row in matrix[:4])
    assert all(not any(row[-4:]) for row in matrix)
    assert all(not matrix[row][column] for row in range(len(matrix)) for column in range(4))
    assert "<svg" in svg


def test_pdf_rendering_creates_printable_pages_for_sheet_and_single_labels() -> None:
    label = {"asset_id": "EQ-123", "name": "资产名称", "asset_url": "https://hub.example/assets/EQ-123"}
    sheet = build_label_layout(label_width_mm=100, label_height_mm=100, start_position=4)
    small = build_label_layout(layout="small")

    sheet_pdf = render_labels_pdf([label, label], sheet)
    small_pdf = render_labels_pdf([label, label], small)

    assert sheet_pdf.startswith(b"%PDF-")
    assert small_pdf.startswith(b"%PDF-")
    assert len(re.findall(rb"/Type\s*/Page\b", sheet_pdf)) == 2
    assert len(re.findall(rb"/Type\s*/Page\b", small_pdf)) == 2
