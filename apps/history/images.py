"""Validate uploaded coil drawings and documents before they are stored as database BLOBs."""

import io
import zipfile
from pathlib import PurePath

from PIL import Image, UnidentifiedImageError

MAX_IMAGE_BYTES = 3 * 1024 * 1024
MAX_DOCUMENT_BYTES = 20 * 1024 * 1024
MAX_PIXELS = 40_000_000
FORMATS = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp", "GIF": "image/gif"}
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".jfif", ".webp", ".gif"}

OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
# extension -> (content type, how to recognise the file)；文件只提供下載，不在網頁上預覽。
DOCUMENTS = {
    ".pdf": ("application/pdf", "pdf"),
    ".doc": ("application/msword", "ole"),
    ".docx": ("application/vnd.openxmlformats-officedocument.wordprocessingml.document", "word/"),
    ".xls": ("application/vnd.ms-excel", "ole"),
    ".xlsx": ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "xl/"),
    ".ppt": ("application/vnd.ms-powerpoint", "ole"),
    ".pptx": ("application/vnd.openxmlformats-officedocument.presentationml.presentation", "ppt/"),
}
ACCEPT = ",".join([*FORMATS.values(), *DOCUMENTS])
SUPPORTED = "PNG、JPEG、WebP、GIF 圖片，或 PDF、Word、Excel、PowerPoint 文件"


def is_image(content_type):
    return content_type in FORMATS.values()


def read_limited(upload, limit, message):
    if upload.size > limit:
        raise ValueError(message)
    content = upload.read(limit + 1)
    if len(content) > limit:
        raise ValueError(message)
    return content


def read_image(upload):
    """Return (bytes, content_type, width, height); raise ValueError with a user-facing message."""
    name = upload.name or "圖片"
    content = read_limited(upload, MAX_IMAGE_BYTES, f"{name} 超過 3 MB，請壓縮後再上傳。")
    try:
        # 只讓允許的格式進入解析器：其他格式（BMP、TIFF、XBM…）的解碼器根本不會碰到上傳內容。
        with Image.open(io.BytesIO(content), formats=tuple(FORMATS)) as image:
            fmt, (width, height) = image.format, image.size
            if width * height > MAX_PIXELS:
                raise ValueError(f"{name} 解析度過大（上限 4000 萬像素）。")
            image.verify()
    except UnidentifiedImageError as error:
        raise ValueError(f"{name} 不是有效的圖片檔，或格式不支援，請使用 {SUPPORTED}。") from error
    except (OSError, SyntaxError, Image.DecompressionBombError) as error:
        raise ValueError(f"{name} 不是有效的圖片檔。") from error
    if fmt not in FORMATS:  # formats= 已限制，保留作為防呆
        raise ValueError(f"{name} 格式不支援，請使用 {SUPPORTED}。")
    return content, FORMATS[fmt], width, height


def looks_like(content, kind):
    if kind == "pdf":
        return b"%PDF-" in content[:1024]
    if kind == "ole":
        return content.startswith(OLE_MAGIC)
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            names = archive.namelist()
    except (zipfile.BadZipFile, ValueError):
        return False
    return "[Content_Types].xml" in names and any(item.startswith(kind) for item in names)


def read_document(upload, extension):
    """Return (bytes, content_type, 0, 0) for a PDF / Office file whose content matches its extension."""
    name = upload.name or "文件"
    content_type, kind = DOCUMENTS[extension]
    content = read_limited(upload, MAX_DOCUMENT_BYTES, f"{name} 超過 20 MB，請壓縮後再上傳。")
    if not looks_like(content, kind):
        raise ValueError(f"{name} 內容與副檔名 {extension} 不符，或檔案已損毀。")
    return content, content_type, 0, 0


def read_attachment(upload):
    """Images are validated with Pillow (and previewed); documents are checked by signature (download only)."""
    extension = PurePath(upload.name or "").suffix.lower()
    if extension in DOCUMENTS:
        return read_document(upload, extension)
    if extension and extension not in IMAGE_EXTENSIONS:
        raise ValueError(f"{upload.name} 格式不支援，請使用 {SUPPORTED}。")
    return read_image(upload)
