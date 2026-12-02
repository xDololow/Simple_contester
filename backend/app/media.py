from __future__ import annotations

import re
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile
from fastapi.responses import FileResponse

from .auth import require_staff
from .config import settings
from .models import User

router = APIRouter()

IMAGE_ID_RE = re.compile(r"^[0-9a-f]{32}$")
CONTENT_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
}


def media_root() -> Path:
    path = Path(settings.media_dir)
    if not path.is_absolute():
        path = Path.cwd() / path
    path.mkdir(parents=True, exist_ok=True)
    return path.resolve()


def detect_image_type(data: bytes) -> tuple[str, str] | None:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png", ".png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg", ".jpg"
    if data.startswith(b"GIF87a") or data.startswith(b"GIF89a"):
        return "image/gif", ".gif"
    if len(data) >= 12 and data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return "image/webp", ".webp"
    return None


def find_image(image_id: str) -> tuple[Path, str] | None:
    if not IMAGE_ID_RE.fullmatch(image_id):
        return None
    root = media_root()
    for ext, content_type in CONTENT_TYPES.items():
        path = (root / f"{image_id}{ext}").resolve()
        try:
            path.relative_to(root)
        except ValueError:
            return None
        if path.is_file():
            return path, content_type
    return None


@router.post("/api/media/images")
async def upload_image(file: UploadFile = File(...), _: User = Depends(require_staff)) -> dict[str, str]:
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="Empty file")
    if len(data) > settings.media_max_bytes:
        raise HTTPException(status_code=400, detail="Image is too large")
    detected = detect_image_type(data)
    if detected is None:
        raise HTTPException(status_code=400, detail="Only PNG, JPEG, GIF, or WebP images are allowed")
    content_type, ext = detected
    image_id = uuid.uuid4().hex
    path = media_root() / f"{image_id}{ext}"
    path.write_bytes(data)
    return {"id": image_id, "url": f"/api/media/images/{image_id}", "content_type": content_type}


def _image_headers(content_type: str) -> dict[str, str]:
    return {
        "Content-Type": content_type,
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "public, max-age=31536000, immutable",
        "Content-Disposition": "inline",
    }


@router.get("/api/media/images/{image_id}")
def get_image(image_id: str) -> FileResponse:
    found = find_image(image_id)
    if found is None:
        raise HTTPException(status_code=404, detail="Image not found")
    path, content_type = found
    return FileResponse(path, media_type=content_type, headers=_image_headers(content_type))


@router.head("/api/media/images/{image_id}")
def head_image(image_id: str) -> Response:
    found = find_image(image_id)
    if found is None:
        raise HTTPException(status_code=404, detail="Image not found")
    path, content_type = found
    headers = _image_headers(content_type)
    headers["Content-Length"] = str(path.stat().st_size)
    return Response(status_code=200, headers=headers)
