"""Bounded visual verification for existing browser and report receipts."""
import base64
import hashlib
from io import BytesIO
import math
import re

from fastapi import HTTPException
from PIL import Image, ImageChops

from ..config import settings
from .client_admin_service import ClientAdminService
from .client_settings_store import atomic_json

PDF_LIMIT = 192_000


def compare_screenshots(before, after, *, noise_threshold=16):
    def decode(data):
        try:
            binary = base64.b64decode(data, validate=True)
            if len(binary) > 8_000_000:
                raise ValueError
            with Image.open(BytesIO(binary), formats=["JPEG", "PNG"]) as image:
                if image.width * image.height > 16_000_000:
                    raise ValueError
                return image.convert("RGB")
        except (ValueError, OSError, Image.DecompressionBombError):
            raise HTTPException(422, "Screenshot is invalid or exceeds comparison limits") from None

    a, b = decode(before), decode(after)
    if a.size != b.size:
        return {"comparison": "viewport_changed", "before_size": list(a.size), "after_size": list(b.size)}
    width, height = a.size
    red, green, blue = ImageChops.difference(a, b).split()
    channel_maximum = ImageChops.lighter(ImageChops.lighter(red, green), blue)
    mask = channel_maximum.point(lambda value: 255 if value > noise_threshold else 0)
    changed = mask.histogram()[255]
    regions = []
    cell = max(32, math.ceil(max(width, height) / 10))
    for y in range(0, height, cell):
        for x in range(0, width, cell):
            bounds = (x, y, min(width, x + cell), min(height, y + cell))
            pixels = mask.crop(bounds).histogram()[255]
            if pixels:
                regions.append({"x": x, "y": y, "width": bounds[2] - x, "height": bounds[3] - y,
                                "changed_pixels": pixels})
    return {"comparison": "changed" if changed else "unchanged", "size": [width, height],
            "noise_threshold": noise_threshold, "changed_fraction": round(changed / (width * height), 6),
            "regions": sorted(regions, key=lambda region: -region["changed_pixels"])[:8]}


def _pdf_path(artifact_id):
    if not re.fullmatch(r"[a-f0-9]{64}", artifact_id):
        raise HTTPException(404, "Report artifact not found")
    return settings.state_path / "artifacts" / f"visual-pdf-{artifact_id}.json"


def store_pdf(client_name, encoded, *, expected_sha256=None):
    client = ClientAdminService()._client(client_name)
    revision = ClientAdminService.revision(client)
    try:
        raw = base64.b64decode(encoded, validate=True)
        if len(raw) > PDF_LIMIT or not raw.startswith(b"%PDF-"):
            raise ValueError
    except (ValueError, TypeError):
        raise HTTPException(422, "Report PDF capture is invalid or exceeds the size limit") from None
    digest = hashlib.sha256(raw).hexdigest()
    if expected_sha256 is not None and digest != expected_sha256:
        raise HTTPException(409, "Captured report differs from the checked PDF")
    artifact_id = hashlib.sha256(f"visual-pdf:{revision}:{digest}".encode()).hexdigest()
    path = _pdf_path(artifact_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_json(path, {"client_name": client["name"], "revision": revision, "blob": encoded, "sha256": digest})
    return {"uri": f"odoo-mcp://report-artifacts/{artifact_id}", "sha256": digest, "bytes": len(raw)}


def read_pdf(artifact_id):
    import json

    try:
        record = json.loads(_pdf_path(artifact_id).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise HTTPException(404, "Report artifact expired or was not found") from None
    client = ClientAdminService()._client(record["client_name"])
    if ClientAdminService.revision(client) != record["revision"]:
        raise HTTPException(409, "Report artifact belongs to an outdated client configuration")
    return record["blob"]
