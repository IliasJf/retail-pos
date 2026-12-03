"""Persistent application paths. Override RETAIL_POS_DATA_DIR for testing or portable installs."""
import os
from pathlib import Path


def get_data_dir() -> Path:
    override = os.environ.get("RETAIL_POS_DATA_DIR")
    if override:
        root = Path(override).expanduser()
    elif os.name == "nt":
        root = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "RetailPOS"
    elif os.sys.platform == "darwin":
        root = Path.home() / "Library" / "Application Support" / "RetailPOS"
    else:
        root = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "retail-pos"
    root.mkdir(parents=True, exist_ok=True)
    (root / "product_images").mkdir(exist_ok=True)
    (root / "backups").mkdir(exist_ok=True)
    return root


DATA_DIR = get_data_dir()
DB_PATH = DATA_DIR / "retail_pos.db"
IMAGE_DIR = DATA_DIR / "product_images"
BACKUP_DIR = DATA_DIR / "backups"
