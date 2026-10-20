"""Validate uploaded coil drawings before they are stored as database BLOBs."""

import io

from PIL import Image, UnidentifiedImageError

MAX_IMAGE_BYTES = 3 * 1024 * 1024
MAX_IMAGES_PER_RECORD = 8
MAX_PIXELS = 40_000_000
FORMATS = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp", "GIF": "image/gif"}


def read_image(upload):
    """Return (bytes, content_type, width, height); raise ValueError with a user-facing message."""
    name = upload.name or "圖片"
    if upload.size > MAX_IMAGE_BYTES:
        raise ValueError(f"{name} 超過 3 MB，請壓縮後再上傳。")
    content = upload.read(MAX_IMAGE_BYTES + 1)
    if len(content) > MAX_IMAGE_BYTES:
        raise ValueError(f"{name} 超過 3 MB，請壓縮後再上傳。")
    try:
        with Image.open(io.BytesIO(content)) as image:
            fmt, (width, height) = image.format, image.size
            if width * height > MAX_PIXELS:
                raise ValueError(f"{name} 解析度過大（上限 4000 萬像素）。")
            image.verify()
    except (UnidentifiedImageError, OSError, SyntaxError, Image.DecompressionBombError) as error:
        raise ValueError(f"{name} 不是有效的圖片檔。") from error
    if fmt not in FORMATS:
        raise ValueError(f"{name} 格式不支援，請使用 PNG、JPEG、WebP 或 GIF。")
    return content, FORMATS[fmt], width, height
