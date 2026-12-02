from pathlib import Path

import pytest

from app.config import settings
from conftest import APIClient

PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c089"
    "0000000a49444154789c63000100000500010d0a2db40000000049454e44ae426082"
)


@pytest.fixture
def media_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(settings, "media_dir", str(tmp_path))
    monkeypatch.setattr(settings, "media_max_bytes", 64 * 1024)
    return tmp_path


def test_staff_can_upload_and_anyone_can_fetch_image(
    client: APIClient,
    admin_headers: dict[str, str],
    media_dir: Path,
) -> None:
    upload = client.post(
        "/api/media/images",
        headers=admin_headers,
        files={"file": ("dot.png", PNG, "image/png")},
    )
    assert upload.status_code == 200, upload.text
    body = upload.json()
    assert body["content_type"] == "image/png"
    assert body["url"].startswith("/api/media/images/")
    image_id = body["id"]
    assert len(image_id) == 32
    stored = list(media_dir.glob(f"{image_id}.png"))
    assert len(stored) == 1

    fetched = client.get(body["url"])
    assert fetched.status_code == 200
    assert fetched.content == PNG
    assert fetched.headers["content-type"].startswith("image/png")
    assert fetched.headers["x-content-type-options"] == "nosniff"

    head = client.request("HEAD", body["url"])
    assert head.status_code == 200
    assert not head.content
    assert head.headers["content-type"].startswith("image/png")


def test_moderator_can_upload_image(
    client: APIClient,
    create_user,
    auth_headers,
    media_dir: Path,
) -> None:
    create_user(username="mod", password="mod-pass", role="moderator")
    headers = auth_headers("mod", "mod-pass")
    upload = client.post(
        "/api/media/images",
        headers=headers,
        files={"file": ("dot.png", PNG, "image/png")},
    )
    assert upload.status_code == 200, upload.text


def test_participant_cannot_upload_image(
    client: APIClient,
    participant_headers: dict[str, str],
    media_dir: Path,
) -> None:
    upload = client.post(
        "/api/media/images",
        headers=participant_headers,
        files={"file": ("dot.png", PNG, "image/png")},
    )
    assert upload.status_code == 403


def test_anonymous_cannot_upload_image(client: APIClient, media_dir: Path) -> None:
    upload = client.post("/api/media/images", files={"file": ("dot.png", PNG, "image/png")})
    assert upload.status_code == 401


def test_upload_rejects_non_image_and_oversized_files(
    client: APIClient,
    admin_headers: dict[str, str],
    media_dir: Path,
) -> None:
    html = client.post(
        "/api/media/images",
        headers=admin_headers,
        files={"file": ("x.svg", b"<svg xmlns='http://www.w3.org/2000/svg'></svg>", "image/svg+xml")},
    )
    assert html.status_code == 400

    disguised = client.post(
        "/api/media/images",
        headers=admin_headers,
        files={"file": ("x.png", b"<script>alert(1)</script>", "image/png")},
    )
    assert disguised.status_code == 400

    too_large = client.post(
        "/api/media/images",
        headers=admin_headers,
        files={"file": ("big.png", PNG + (b"\x00" * (64 * 1024)), "image/png")},
    )
    assert too_large.status_code == 400


def test_unknown_or_invalid_image_id_returns_404(client: APIClient, media_dir: Path) -> None:
    missing = client.get("/api/media/images/" + ("a" * 32))
    assert missing.status_code == 404
    traversal = client.get("/api/media/images/../config")
    assert traversal.status_code == 404
    short = client.get("/api/media/images/not-an-id")
    assert short.status_code == 404
