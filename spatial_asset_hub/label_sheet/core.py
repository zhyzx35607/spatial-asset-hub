"""Core layout and print rendering for physical asset QR labels."""

from __future__ import annotations

import io
import math
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import TypeVar

T = TypeVar("T")

_PAGE_DIMENSIONS_MM = {
    "a4": (210.0, 297.0),
    "letter": (215.9, 279.4),
}
_SHEET_DEFAULTS = {
    "a4": (63.5, 29.7, 2.5, 3.1),
    "letter": (66.675, 25.4, 3.175, 2.54),
}
_QR_BORDER_MODULES = 4


@dataclass(frozen=True, slots=True)
class LabelLayout:
    """Physical label and sheet dimensions, all measured in millimetres."""

    layout: str
    paper_size: str
    page_width_mm: float
    page_height_mm: float
    label_width_mm: float
    label_height_mm: float
    column_gap_mm: float
    row_gap_mm: float
    margin_left_mm: float
    margin_top_mm: float
    columns: int
    rows: int
    labels_per_page: int
    start_position: int

    def as_dict(self) -> dict[str, str | float | int]:
        """Return the layout fields used by the existing preview response."""
        return {
            "layout": self.layout,
            "paper_size": self.paper_size,
            "page_width_mm": self.page_width_mm,
            "page_height_mm": self.page_height_mm,
            "label_width_mm": self.label_width_mm,
            "label_height_mm": self.label_height_mm,
            "column_gap_mm": self.column_gap_mm,
            "row_gap_mm": self.row_gap_mm,
            "margin_left_mm": self.margin_left_mm,
            "margin_top_mm": self.margin_top_mm,
            "columns": self.columns,
            "rows": self.rows,
            "labels_per_page": self.labels_per_page,
            "start_position": self.start_position,
        }


@dataclass(frozen=True, slots=True)
class LabelPlacement:
    """Location of one label in a zero-based page and slot sequence."""

    page_index: int
    slot_index: int
    x_mm: float
    y_mm: float
    width_mm: float
    height_mm: float


def build_label_layout(
    *,
    layout: str = "sheet",
    paper_size: str = "a4",
    start_position: int = 1,
    label_width_mm: float | None = None,
    label_height_mm: float | None = None,
) -> LabelLayout:
    """Compute printable sheet geometry or one-label-per-page geometry.

    ``start_position`` is one-based and only affects sheet layouts. The
    defaults match the commonly available A4 and Letter label stock geometry.
    """
    if layout not in {"sheet", "small"}:
        raise ValueError("layout must be 'sheet' or 'small'.")
    if paper_size not in _PAGE_DIMENSIONS_MM:
        raise ValueError("paper_size must be 'a4' or 'letter'.")
    if isinstance(start_position, bool) or not isinstance(start_position, int) or start_position < 1:
        raise ValueError("start_position must be a positive integer.")

    if layout == "small":
        width = _dimension(label_width_mm, 50.0, "label_width_mm")
        height = _dimension(label_height_mm, 30.0, "label_height_mm")
        return LabelLayout(
            layout="small",
            paper_size="label",
            page_width_mm=width,
            page_height_mm=height,
            label_width_mm=width,
            label_height_mm=height,
            column_gap_mm=0.0,
            row_gap_mm=0.0,
            margin_left_mm=0.0,
            margin_top_mm=0.0,
            columns=1,
            rows=1,
            labels_per_page=1,
            start_position=1,
        )

    page_width, page_height = _PAGE_DIMENSIONS_MM[paper_size]
    default_width, default_height, column_gap, row_gap = _SHEET_DEFAULTS[paper_size]
    width = _dimension(label_width_mm, default_width, "label_width_mm")
    height = _dimension(label_height_mm, default_height, "label_height_mm")
    if width > page_width or height > page_height:
        raise ValueError("Label dimensions exceed the selected paper size.")

    columns = _fit_count(page_width, width, column_gap)
    rows = _fit_count(page_height, height, row_gap)
    labels_per_page = columns * rows
    if start_position > labels_per_page:
        raise ValueError(f"start_position must be between 1 and {labels_per_page}.")

    grid_width = columns * width + (columns - 1) * column_gap
    grid_height = rows * height + (rows - 1) * row_gap
    return LabelLayout(
        layout="sheet",
        paper_size=paper_size,
        page_width_mm=page_width,
        page_height_mm=page_height,
        label_width_mm=width,
        label_height_mm=height,
        column_gap_mm=column_gap,
        row_gap_mm=row_gap,
        margin_left_mm=(page_width - grid_width) / 2,
        margin_top_mm=(page_height - grid_height) / 2,
        columns=columns,
        rows=rows,
        labels_per_page=labels_per_page,
        start_position=start_position,
    )


def _dimension(value: float | None, default: float, name: str) -> float:
    dimension = default if value is None else float(value)
    if not math.isfinite(dimension) or dimension <= 0:
        raise ValueError(f"{name} must be a finite positive number.")
    if dimension > 210.0 and name == "label_width_mm":
        raise ValueError("label_width_mm must not exceed 210 mm.")
    if dimension > 297.0 and name == "label_height_mm":
        raise ValueError("label_height_mm must not exceed 297 mm.")
    return dimension


def _fit_count(page_dimension: float, label_dimension: float, gap: float) -> int:
    # A tiny tolerance avoids losing a column due to binary float rounding
    # when dimensions exactly match a physical sheet boundary.
    count = math.floor((page_dimension + gap) / (label_dimension + gap) + 1e-12)
    return max(1, count)


def count_pages(label_count: int, layout: LabelLayout) -> int:
    """Return the number of pages needed, including the starting sheet offset."""
    if isinstance(label_count, bool) or not isinstance(label_count, int) or label_count < 0:
        raise ValueError("label_count must be a non-negative integer.")
    if label_count == 0:
        return 0
    if layout.layout == "small":
        return label_count
    occupied = layout.start_position - 1 + label_count
    return (occupied + layout.labels_per_page - 1) // layout.labels_per_page


def paginate_labels(labels: Sequence[T], layout: LabelLayout) -> list[list[T | None]]:
    """Place labels into row-major sheet slots, preserving empty starter slots."""
    if not labels:
        return []
    if layout.layout == "small":
        return [[label] for label in labels]

    pages: list[list[T | None]] = [
        [None] * layout.labels_per_page for _ in range(count_pages(len(labels), layout))
    ]
    first_slot = layout.start_position - 1
    for label_index, label in enumerate(labels):
        absolute_slot = first_slot + label_index
        page_index, slot_index = divmod(absolute_slot, layout.labels_per_page)
        pages[page_index][slot_index] = label
    return pages


def iter_label_placements(
    labels: Iterable[T], layout: LabelLayout
) -> Iterator[tuple[T, LabelPlacement]]:
    """Yield each input label with its physical PDF placement."""
    for label_index, label in enumerate(labels):
        if layout.layout == "small":
            yield label, LabelPlacement(
                page_index=label_index,
                slot_index=0,
                x_mm=0.0,
                y_mm=0.0,
                width_mm=layout.label_width_mm,
                height_mm=layout.label_height_mm,
            )
            continue

        absolute_slot = layout.start_position - 1 + label_index
        page_index, slot_index = divmod(absolute_slot, layout.labels_per_page)
        column = slot_index % layout.columns
        row = slot_index // layout.columns
        x_mm = layout.margin_left_mm + column * (layout.label_width_mm + layout.column_gap_mm)
        y_mm = (
            layout.page_height_mm
            - layout.margin_top_mm
            - layout.label_height_mm
            - row * (layout.label_height_mm + layout.row_gap_mm)
        )
        yield label, LabelPlacement(
            page_index=page_index,
            slot_index=slot_index,
            x_mm=x_mm,
            y_mm=y_mm,
            width_mm=layout.label_width_mm,
            height_mm=layout.label_height_mm,
        )


def _qr_code(payload: str, box_size: int = 1):
    if not isinstance(payload, str) or not payload:
        raise ValueError("QR payload must be a non-empty string.")
    import qrcode

    code = qrcode.QRCode(
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=box_size,
        border=_QR_BORDER_MODULES,
    )
    code.add_data(payload)
    code.make(fit=True)
    return code


def qr_matrix(payload: str) -> tuple[tuple[bool, ...], ...]:
    """Return a QR module matrix with four quiet-zone modules on each edge."""
    return tuple(tuple(bool(module) for module in row) for row in _qr_code(payload).get_matrix())


def qr_svg(payload: str) -> str:
    """Render a crisp SVG QR code suitable for browser previews and printing."""
    from qrcode.image.svg import SvgPathImage

    image = _qr_code(payload, box_size=4).make_image(image_factory=SvgPathImage)
    return image.to_string(encoding="unicode")


def render_labels_pdf(
    labels: Sequence[Mapping[str, object]],
    layout: LabelLayout,
    *,
    show_name: bool = True,
    show_code: bool = True,
) -> bytes:
    """Render labels as a vector PDF at their computed physical dimensions."""
    if not labels:
        raise ValueError("At least one label is required to create a PDF.")

    from reportlab.lib.colors import black, white
    from reportlab.lib.pagesizes import A4, letter
    from reportlab.lib.units import mm
    from reportlab.lib.utils import simpleSplit
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    from reportlab.pdfgen import canvas

    if "STSong-Light" not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))

    output = io.BytesIO()
    if layout.layout == "small":
        page_size = (layout.page_width_mm * mm, layout.page_height_mm * mm)
    else:
        page_size = A4 if layout.paper_size == "a4" else letter
    pdf = canvas.Canvas(output, pagesize=page_size)
    page_width, page_height = page_size
    current_page = 0

    for label, placement in iter_label_placements(labels, layout):
        while current_page < placement.page_index:
            pdf.showPage()
            current_page += 1
        x = placement.x_mm * mm
        y = placement.y_mm * mm
        width = placement.width_mm * mm
        height = placement.height_mm * mm
        _draw_label(
            pdf,
            label,
            x,
            y,
            width,
            height,
            show_name,
            show_code,
            mm,
            black,
            white,
            simpleSplit,
        )
    pdf.save()
    return output.getvalue()


def _draw_label(
    pdf,
    label: Mapping[str, object],
    x: float,
    y: float,
    width: float,
    height: float,
    show_name: bool,
    show_code: bool,
    mm: float,
    black,
    white,
    simple_split,
) -> None:
    asset_url = str(label["asset_url"])
    matrix = qr_matrix(asset_url)
    qr_limit = min(20 * mm, height * 0.8, width * 0.4)
    module_size = qr_limit / len(matrix)
    qr_size = module_size * len(matrix)
    qr_x = x + 3 * mm
    qr_y = y + (height - qr_size) / 2

    pdf.saveState()
    clip_path = pdf.beginPath()
    clip_path.rect(x, y, width, height)
    pdf.clipPath(clip_path, stroke=0, fill=0)
    pdf.setFillColor(white)
    pdf.rect(qr_x, qr_y, qr_size, qr_size, stroke=0, fill=1)
    pdf.setFillColor(black)
    for row_index, row in enumerate(matrix):
        for column_index, is_dark in enumerate(row):
            if is_dark:
                pdf.rect(
                    qr_x + column_index * module_size,
                    qr_y + (len(matrix) - row_index - 1) * module_size,
                    module_size,
                    module_size,
                    stroke=0,
                    fill=1,
                )

    text_x = qr_x + qr_size + 2.5 * mm
    text_width = x + width - text_x - 2.5 * mm
    text_clip = pdf.beginPath()
    text_clip.rect(text_x, y + 2 * mm, text_width, height - 4 * mm)
    pdf.clipPath(text_clip, stroke=0, fill=0)
    font_size = 8.5 if height > 30 * mm else 6.5
    line_y = y + height - 7 * mm
    if show_name:
        pdf.setFont("STSong-Light", font_size)
        name_lines = simple_split(str(label.get("name", "")), "STSong-Light", font_size, text_width)
        for line in name_lines[:2]:
            pdf.drawString(text_x, line_y, line)
            line_y -= (font_size + 1) * 0.42 * mm
    if show_code:
        pdf.setFont("STSong-Light", 8 if height > 30 * mm else 6.5)
        pdf.drawString(text_x, max(y + 5 * mm, line_y - 1.2 * mm), f"资产编号 {label['asset_id']}")
    pdf.restoreState()
