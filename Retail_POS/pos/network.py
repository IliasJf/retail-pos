"""Optional authenticated HTTP client for a central Retail POS host.
Set the Server URL in Settings on each cashier/admin workstation and restart.
"""
import base64
import json
from pathlib import Path
import requests
from .paths import DATA_DIR, IMAGE_DIR

CONFIG_PATH = DATA_DIR / "connection.json"
_TOKEN = None


def get_server_url():
    try:
        value = json.loads(CONFIG_PATH.read_text(encoding="utf-8")).get("server_url", "")
        return str(value).strip().rstrip("/")
    except Exception:
        return ""


def set_server_url(url):
    url = (url or "").strip().rstrip("/")
    if url and not (url.startswith("http://") or url.startswith("https://")):
        raise ValueError("Server URL must start with http:// or https://")
    CONFIG_PATH.write_text(json.dumps({"server_url": url}, indent=2), encoding="utf-8")
    return url


def get_local_preference(key, default=""):
    try:
        path = DATA_DIR / "preferences.json"
        return json.loads(path.read_text(encoding="utf-8")).get(key, default)
    except Exception:
        return default


def set_local_preference(key, value):
    path = DATA_DIR / "preferences.json"
    try:
        prefs = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        prefs = {}
    prefs[key] = value
    path.write_text(json.dumps(prefs, indent=2), encoding="utf-8")


def enabled():
    return bool(get_server_url())


def server_ok(timeout=3):
    """True when the central server answers its health check (multi-computer mode only)."""
    try:
        request("GET", "/health", timeout=timeout)
        return True
    except Exception:
        return False


def set_token(token):
    global _TOKEN
    _TOKEN = token


class ServerUnreachable(RuntimeError):
    """No answer from the server (network down, server off, timeout), as opposed to the server refusing."""


def request(method, path, *, json_data=None, params=None, timeout=15, raw=False):
    base = get_server_url()
    if not base:
        raise RuntimeError("No central POS server URL is configured.")
    headers = {}
    if _TOKEN:
        headers["Authorization"] = f"Bearer {_TOKEN}"
    try:
        response = requests.request(method, base + path, json=json_data, params=params, headers=headers, timeout=timeout)
        response.raise_for_status()
    except (requests.ConnectionError, requests.Timeout) as exc:
        raise ServerUnreachable(f"Cannot reach the POS server: {exc}") from exc
    except requests.RequestException as exc:
        detail = ""
        try:
            detail = response.json().get("detail", "")
        except Exception:
            pass
        raise RuntimeError(detail or f"Cannot reach the POS server: {exc}") from exc
    if raw:
        return response.content
    if response.status_code == 204 or not response.content:
        return None
    return response.json()


def image_payload(relative_path):
    if not relative_path:
        return None
    path = (DATA_DIR / relative_path).resolve()
    try:
        path.relative_to(IMAGE_DIR.resolve())
    except ValueError:
        return None
    if not path.exists():
        return None
    return {"filename": path.name, "data": base64.b64encode(path.read_bytes()).decode("ascii")}


def localize_product(product):
    if not product:
        return product
    result = dict(product)
    rel = result.get("image_path")
    if rel:
        target = (IMAGE_DIR / Path(rel).name).resolve()
        try:
            target.relative_to(IMAGE_DIR.resolve())
            if not target.exists():
                content = request("GET", "/media/" + Path(rel).name, raw=True)
                target.write_bytes(content)
            result["image_path"] = "product_images/" + target.name
        except Exception:
            result["image_path"] = None
    return result


def localize_products(rows):
    return [localize_product(r) for r in rows]
