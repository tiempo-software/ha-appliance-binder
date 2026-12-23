"""File handling: sniffing, names, image processing, archives."""

from pathlib import Path
import zipfile

from PIL import Image
import pytest

from custom_components.appliance_binder import files as fs
from custom_components.appliance_binder.models import Appliance

from .conftest import MINIMAL_PDF


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        (MINIMAL_PDF, "application/pdf"),
        (b"\xff\xd8\xff\xe0" + b"\0" * 20, "image/jpeg"),
        (b"\x89PNG\r\n\x1a\n" + b"\0" * 20, "image/png"),
        (b"RIFF\0\0\0\0WEBPVP8 " + b"\0" * 10, "image/webp"),
    ],
)
def test_sniff_known(header: bytes, expected: str) -> None:
    result = fs.sniff(header)
    assert result is not None
    assert result[0] == expected


@pytest.mark.parametrize(
    "header",
    [
        b"<!DOCTYPE html><html>",
        b"<?xml version='1.0'?><svg xmlns='http://www.w3.org/2000/svg'/>",
        b"PK\x03\x04",
        b"",
        b"GIF89a",
    ],
)
def test_sniff_rejects(header: bytes) -> None:
    assert fs.sniff(header) is None


@pytest.mark.parametrize(
    ("original", "ext", "expected"),
    [
        ("Manual.pdf", "pdf", "Manual.pdf"),
        ("../../etc/passwd", "pdf", "passwd.pdf"),
        ('evil"\r\nX: y.pdf', "pdf", "evilX_ y.pdf"),
        ("", "jpg", "file.jpg"),
        ("photo.HEIC", "jpg", "photo.HEIC.jpg"),
        ("naïve résumé.pdf", "pdf", "naïve résumé.pdf"),
    ],
)
def test_safe_download_name(original: str, ext: str, expected: str) -> None:
    assert fs.safe_download_name(original, ext) == expected


def test_ingest_pdf(tmp_path: Path) -> None:
    root = tmp_path / "root"
    src = tmp_path / "upload.bin"
    src.write_bytes(MINIMAL_PDF)
    stored = fs.ingest_file(
        root, "01APPLIANCE0000000000000001", src, "Manual.pdf", "manual"
    )
    assert stored.kind == "document"
    assert stored.extension == "pdf"
    assert stored.document_type == "manual"
    assert stored.original_name == "Manual.pdf"
    final = fs.file_path(root, stored)
    assert final.read_bytes() == MINIMAL_PDF
    assert not src.exists()
    assert final.name == f"{stored.file_id}.pdf"
    assert len(stored.file_id) == 32


def test_ingest_rejects_html_named_pdf(tmp_path: Path) -> None:
    root = tmp_path / "root"
    src = tmp_path / "evil.pdf"
    src.write_bytes(b"<html><script>alert(1)</script></html>")
    with pytest.raises(fs.UnsupportedFileTypeError):
        fs.ingest_file(root, "01APPLIANCE0000000000000001", src, "evil.pdf", "manual")


def test_ingest_rejects_too_large(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(fs.MAX_BYTES_BY_KIND, "document", 10)
    root = tmp_path / "root"
    src = tmp_path / "big.pdf"
    src.write_bytes(MINIMAL_PDF)
    with pytest.raises(fs.UploadTooLargeError):
        fs.ingest_file(root, "01APPLIANCE0000000000000001", src, "big.pdf", "manual")
    assert not src.exists()


def test_ingest_photo_strips_exif_and_rotates(
    tmp_path: Path, jpeg_bytes: bytes
) -> None:
    root = tmp_path / "root"
    src = tmp_path / "photo.jpg"
    src.write_bytes(jpeg_bytes)
    stored = fs.ingest_file(root, "01APPLIANCE0000000000000001", src, "photo.jpg", None)
    assert stored.kind == "photo"
    assert stored.document_type is None
    assert stored.content_type == "image/jpeg"
    with Image.open(fs.file_path(root, stored)) as image:
        # Orientation 6 rotates the 120x60 source to 60x120.
        assert (image.width, image.height) == (60, 120)
        assert not image.getexif()
    assert (stored.width, stored.height) == (60, 120)


def test_ingest_png_keeps_alpha(tmp_path: Path, png_bytes: bytes) -> None:
    root = tmp_path / "root"
    src = tmp_path / "p.png"
    src.write_bytes(png_bytes)
    stored = fs.ingest_file(root, "01APPLIANCE0000000000000001", src, "p.png", None)
    assert stored.content_type == "image/png"
    assert stored.extension == "png"


def test_ingest_downscales(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(fs, "IMAGE_MAX_EDGE", 100)
    root = tmp_path / "root"
    src = tmp_path / "big.jpg"
    Image.new("RGB", (400, 200)).save(src, format="JPEG")
    stored = fs.ingest_file(root, "01APPLIANCE0000000000000001", src, "big.jpg", None)
    assert (stored.width, stored.height) == (100, 50)


def test_build_archive(tmp_path: Path) -> None:
    root = tmp_path / "root"
    appliance_id = "01APPLIANCE0000000000000001"
    files = []
    for name in ("Manual.pdf", "Manual.pdf", "Receipt.pdf"):
        src = tmp_path / "u.bin"
        src.write_bytes(MINIMAL_PDF)
        files.append(fs.ingest_file(root, appliance_id, src, name, "manual"))
    appliance = Appliance(
        subentry_id="s",
        appliance_id=appliance_id,
        name="Dish/washer",
        category="dishwasher",
    )
    appliance.files = files
    dst = tmp_path / "out.zip"
    fs.build_archive(root, appliance, dst, area_name="Kitchen")
    with zipfile.ZipFile(dst) as archive:
        names = sorted(archive.namelist())
        assert names == ["Manual-2.pdf", "Manual.pdf", "Receipt.pdf", "appliance.json"]
        metadata = archive.read("appliance.json")
        assert b'"name": "Dish/washer"' in metadata
        assert b'"area": "Kitchen"' in metadata
        assert b'"website"' in metadata
    assert fs.archive_name(appliance) == "Dish_washer.zip"


def test_validate_storage_dir(hass, tmp_path: Path) -> None:
    media = Path(hass.config.media_dirs["local"])
    media.mkdir(parents=True, exist_ok=True)
    ok = fs.validate_storage_dir(hass, str(media / "binder"))
    assert ok == (media / "binder").resolve()
    with pytest.raises(fs.InvalidStorageDirError):
        fs.validate_storage_dir(hass, str(tmp_path.parent / "elsewhere"))
    with pytest.raises(fs.InvalidStorageDirError):
        fs.validate_storage_dir(hass, "relative/path")
    with pytest.raises(fs.InvalidStorageDirError):
        fs.validate_storage_dir(hass, "/etc")


def test_validate_storage_dir_follows_symlinks(hass, tmp_path: Path) -> None:
    """A link inside the media folder that points outside it is refused."""
    media = Path(hass.config.media_dirs["local"])
    media.mkdir(parents=True, exist_ok=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    (media / "escape").symlink_to(outside, target_is_directory=True)
    with pytest.raises(fs.InvalidStorageDirError):
        fs.validate_storage_dir(hass, str(media / "escape" / "binder"))
    # A link that stays inside the media folder is fine.
    (media / "real").mkdir()
    (media / "alias").symlink_to(media / "real", target_is_directory=True)
    assert (
        fs.validate_storage_dir(hass, str(media / "alias"))
        == (media / "real").resolve()
    )


def test_ensure_root_custom_missing(tmp_path: Path) -> None:
    with pytest.raises(fs.StorageUnavailableError):
        fs.ensure_root(tmp_path / "nas" / "binder", create=False)
    fs.ensure_root(tmp_path / "default" / "binder", create=True)
    assert (tmp_path / "default" / "binder" / fs.TMP_DIRNAME).is_dir()


def test_appliance_dir_rejects_bad_ids(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="invalid appliance id"):
        fs.appliance_dir(tmp_path, "../etc")


def test_validate_storage_dir_rejects_config_dir(hass, tmp_path: Path) -> None:
    """The config directory holds www/, which is served without auth."""
    www = Path(hass.config.path("www")) / "binder"
    with pytest.raises(fs.InvalidStorageDirError):
        fs.validate_storage_dir(hass, str(www))
    with pytest.raises(fs.InvalidStorageDirError):
        fs.validate_storage_dir(hass, hass.config.path(".storage"))


def test_sweep_temp_removes_only_old_files(tmp_path: Path) -> None:
    import os  # noqa: PLC0415
    import time  # noqa: PLC0415

    root = tmp_path / "root"
    tmp = root / fs.TMP_DIRNAME
    tmp.mkdir(parents=True)
    old = tmp / "upload-old"
    old.write_bytes(b"x")
    stale = time.time() - 2 * 3600
    os.utime(old, (stale, stale))
    fresh = tmp / "upload-fresh"
    fresh.write_bytes(b"y")

    assert fs.sweep_temp(root) == 1
    assert not old.exists()
    assert fresh.exists()
    assert fs.sweep_temp(tmp_path / "missing") == 0


def test_stored_file_from_dict_ignores_unknown_keys() -> None:
    from custom_components.appliance_binder.models import StoredFile  # noqa: PLC0415

    data = {
        "file_id": "a" * 32,
        "appliance_id": "01JFAKEAPPLIANCE0000000001",
        "kind": "document",
        "document_type": "manual",
        "original_name": "m.pdf",
        "content_type": "application/pdf",
        "extension": "pdf",
        "size": 1,
        "sha256": "0" * 64,
        "uploaded_at": "2026-12-22T00:00:00+00:00",
        "added_in_a_later_version": True,
    }
    stored = StoredFile.from_dict(data)
    assert stored.file_id == "a" * 32
    assert stored.width is None
