"""Reusable geometry, pagination, and printable QR label generation."""

from .core import (
    LabelLayout,
    LabelPlacement,
    build_label_layout,
    count_pages,
    iter_label_placements,
    paginate_labels,
    qr_matrix,
    qr_svg,
    render_labels_pdf,
)

__all__ = [
    "LabelLayout",
    "LabelPlacement",
    "build_label_layout",
    "count_pages",
    "iter_label_placements",
    "paginate_labels",
    "qr_matrix",
    "qr_svg",
    "render_labels_pdf",
]
