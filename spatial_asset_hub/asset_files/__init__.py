"""Original asset files and bounded raster-image previews."""

from __future__ import annotations

import io
import sqlite3
import warnings
from urllib.parse import quote

from PIL import Image, ImageOps

IMAGE_CONTENT_TYPES = {
    "BMP": "image/bmp",
    "GIF": "image/gif",
    "JPEG": "image/jpeg",
    "PNG": "image/png",
    "TIFF": "image/tiff",
    "WEBP": "image/webp",
}
MAX_IMAGE_PIXELS = 20_000_000
THUMBNAIL_SIZE = (320, 240)


def _check_image_size(image: Image.Image) -> None:
    if image.width * image.height > MAX_IMAGE_PIXELS:
        raise ValueError("图片像素数量超出缩略图处理上限。")


def image_content_type(file_data: bytes) -> str | None:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(file_data), formats=list(IMAGE_CONTENT_TYPES)) as image:
                _check_image_size(image)
                image.load()
                return IMAGE_CONTENT_TYPES[image.format]
    except (OSError, ValueError, Image.DecompressionBombError, Image.DecompressionBombWarning):
        return None


def build_image_thumbnail(file_data: bytes) -> bytes:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(file_data), formats=list(IMAGE_CONTENT_TYPES)) as image:
                _check_image_size(image)
                with ImageOps.exif_transpose(image) as preview:
                    preview.thumbnail(THUMBNAIL_SIZE, Image.Resampling.LANCZOS)
                    with Image.new("RGBA", preview.size) as thumbnail:
                        thumbnail.paste(preview.convert("RGBA"))
                        output = io.BytesIO()
                        thumbnail.save(output, format="PNG")
                        return output.getvalue()
    except (OSError, ValueError, Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise ValueError("原文件没有可用的图片缩略图。") from exc


def attach_image_previews(conn: sqlite3.Connection, assets: list[dict]) -> None:
    if not assets:
        return
    asset_ids = [asset["asset_id"] for asset in assets]
    placeholders = ",".join("?" for _ in asset_ids)
    rows = conn.execute(
        f"""SELECT asset_id, file_name, content_type FROM asset_original_files
            WHERE asset_id IN ({placeholders})""",
        asset_ids,
    )
    previews = {
        asset_id: {
            "filename": filename,
            "thumbnail_url": f"/api/assets/{quote(asset_id, safe='')}/original-file/thumbnail",
        }
        for asset_id, filename, content_type in rows
        if content_type.split(";", 1)[0].strip().lower() in IMAGE_CONTENT_TYPES.values()
    }
    for asset in assets:
        asset["image_preview"] = previews.get(asset["asset_id"])
