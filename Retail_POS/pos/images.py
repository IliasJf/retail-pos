from pathlib import Path
from uuid import uuid4
from PIL import Image, ImageOps
from .paths import DATA_DIR, IMAGE_DIR


def absolute_image_path(relative_path):
    if not relative_path:
        return None
    path = (DATA_DIR / relative_path).resolve()
    try:
        path.relative_to(IMAGE_DIR.resolve())
    except ValueError:
        return None
    return path if path.exists() else None


def save_product_image(source_path):
    """Validate, normalize, resize and store an uploaded/captured product photo."""
    if not source_path:
        return None
    source = Path(source_path)
    if not source.is_file():
        raise ValueError("The selected image file does not exist.")
    try:
        with Image.open(source) as im:
            im = ImageOps.exif_transpose(im).convert("RGB")
            im.thumbnail((1400, 1400))
            filename = f"{uuid4().hex}.jpg"
            target = IMAGE_DIR / filename
            im.save(target, "JPEG", quality=88, optimize=True)
    except Exception as exc:
        raise ValueError(f"Could not read that image. Use JPG, PNG or WEBP. Details: {exc}") from exc
    return f"product_images/{filename}"


def remove_product_image(relative_path):
    path = absolute_image_path(relative_path)
    if path:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
