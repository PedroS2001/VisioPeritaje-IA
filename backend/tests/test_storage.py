"""Pruebas unitarias y de integración real en MinIO para StorageAdapter."""

from __future__ import annotations

import hashlib
import io
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from botocore.exceptions import ClientError

from app.core.config import Settings, get_settings
from app.services.storage import (
    ImmutableEvidenceError,
    InvalidStorageKeyError,
    LocalStorageAdapter,
    S3StorageAdapter,
    StorageIntegrityError,
    StorageObjectNotFoundError,
    StorageTier,
    build_raw_object_key,
    build_webp_object_key,
    create_storage_adapter,
)


def _client_error(code: str, operation_name: str) -> ClientError:
    return ClientError(
        {"Error": {"Code": code, "Message": f"Simulated {code}"}},
        operation_name,
    )


class _FakeS3Client:
    """Cliente S3 en memoria para probar S3StorageAdapter sin dependencia de red."""

    def __init__(self, *, precreated_buckets: tuple[str, ...] = ()) -> None:
        self.buckets: dict[str, dict[str, dict[str, Any]]] = {
            name: {} for name in precreated_buckets
        }
        self.created_buckets: list[str] = []

    def head_bucket(self, *, Bucket: str) -> dict[str, Any]:
        if Bucket not in self.buckets:
            raise _client_error("404", "HeadBucket")
        return {"ResponseMetadata": {"HTTPStatusCode": 200}}

    def create_bucket(self, *, Bucket: str, **_kwargs: Any) -> dict[str, Any]:
        if Bucket in self.buckets:
            raise _client_error("BucketAlreadyOwnedByYou", "CreateBucket")
        self.buckets[Bucket] = {}
        self.created_buckets.append(Bucket)
        return {"Location": f"/{Bucket}"}

    def head_object(self, *, Bucket: str, Key: str) -> dict[str, Any]:
        bucket = self.buckets.get(Bucket)
        if bucket is None:
            raise _client_error("NoSuchBucket", "HeadObject")
        obj = bucket.get(Key)
        if obj is None:
            raise _client_error("404", "HeadObject")
        return {
            "ContentLength": len(obj["body"]),
            "ContentType": obj["content_type"],
            "Metadata": dict(obj["metadata"]),
        }

    def put_object(
        self,
        *,
        Bucket: str,
        Key: str,
        Body: bytes,
        ContentType: str,
        Metadata: dict[str, str],
    ) -> dict[str, Any]:
        bucket = self.buckets.get(Bucket)
        if bucket is None:
            raise _client_error("NoSuchBucket", "PutObject")
        bucket[Key] = {
            "body": bytes(Body),
            "content_type": ContentType,
            "metadata": dict(Metadata),
        }
        return {"ETag": f'"{hashlib.md5(Body, usedforsecurity=False).hexdigest()}"'}

    def get_object(self, *, Bucket: str, Key: str) -> dict[str, Any]:
        bucket = self.buckets.get(Bucket)
        if bucket is None:
            raise _client_error("NoSuchBucket", "GetObject")
        obj = bucket.get(Key)
        if obj is None:
            raise _client_error("NoSuchKey", "GetObject")
        return {
            "Body": io.BytesIO(obj["body"]),
            "ContentType": obj["content_type"],
            "Metadata": dict(obj["metadata"]),
        }

    def delete_object(self, *, Bucket: str, Key: str) -> dict[str, Any]:
        bucket = self.buckets.get(Bucket)
        if bucket is not None:
            bucket.pop(Key, None)
        return {"DeleteMarker": True}


async def test_local_adapter_write_read_raw_and_webp_exact_bytes(tmp_path: Path) -> None:
    """LocalStorageAdapter separa raw/webp y recupera bytes idénticos con SHA-256."""
    adapter = LocalStorageAdapter(base_path=tmp_path)
    raw_bytes = b"\xff\xd8\xff\xe0RAW_ORIGINAL_EVIDENCE_BYTES_123456"
    webp_bytes = b"RIFF\x10\x00\x00\x00WEBPVP8 WEBP_NORMALIZED_1024"
    expected_raw_sha = hashlib.sha256(raw_bytes).hexdigest()
    expected_webp_sha = hashlib.sha256(webp_bytes).hexdigest()
    ts = datetime(2026, 12, 8, 18, 0, 0, tzinfo=UTC)

    stored_raw = await adapter.put_raw(
        "evidence-raw/tenant-1/claim-1/frontal.jpg",
        raw_bytes,
        content_type="image/jpeg",
        metadata={"claim_id": "claim-1"},
        server_timestamp_utc=ts,
    )
    stored_webp = await adapter.put_webp(
        "tenant-1/claim-1/frontal_1024.webp",
        webp_bytes,
        content_type="image/webp",
        server_timestamp_utc=ts,
    )

    assert stored_raw.tier == StorageTier.RAW
    assert stored_raw.object_key == "tenant-1/claim-1/frontal.jpg"
    assert stored_raw.storage_key == "evidence-raw/tenant-1/claim-1/frontal.jpg"
    assert stored_raw.sha256 == expected_raw_sha
    assert stored_raw.server_timestamp_utc == ts

    assert stored_webp.tier == StorageTier.WEBP
    assert stored_webp.storage_key == "evidence-webp/tenant-1/claim-1/frontal_1024.webp"
    assert stored_webp.sha256 == expected_webp_sha

    got_raw = await adapter.get_raw(
        "tenant-1/claim-1/frontal.jpg",
        expected_sha256=expected_raw_sha,
    )
    got_raw_by_key = await adapter.get_by_storage_key(stored_raw.storage_key)
    got_webp = await adapter.get_by_storage_key(stored_webp.storage_key)

    assert got_raw.data == raw_bytes
    assert got_raw_by_key.data == raw_bytes
    assert got_webp.data == webp_bytes
    assert await adapter.exists(StorageTier.RAW, stored_raw.object_key) is True
    assert await adapter.exists(StorageTier.WEBP, stored_webp.object_key) is True
    assert await adapter.healthcheck() is True


async def test_local_adapter_worm_immutability_and_webp_overwrite(tmp_path: Path) -> None:
    """evidence-raw es inmutable (WORM) mientras evidence-webp permite regeneración y borrado."""
    adapter = LocalStorageAdapter(base_path=tmp_path)
    original = b"original-immutable-payload"
    tampered = b"modified-payload"

    first = await adapter.put_raw("2026/frontal.jpg", original, content_type="image/jpeg")
    # Reintento idempotente con los mismos bytes no falla ni sobreescribe
    second = await adapter.put_raw("2026/frontal.jpg", original, content_type="image/jpeg")
    assert second.sha256 == first.sha256

    with pytest.raises(ImmutableEvidenceError):
        await adapter.put_raw("2026/frontal.jpg", tampered, content_type="image/jpeg")

    await adapter.put_webp("2026/frontal_1024.webp", b"webp-v1")
    await adapter.put_webp("2026/frontal_1024.webp", b"webp-v2")
    got_webp = await adapter.get_webp("2026/frontal_1024.webp")
    assert got_webp.data == b"webp-v2"

    assert await adapter.delete_webp("2026/frontal_1024.webp") is True
    assert await adapter.delete_webp("2026/frontal_1024.webp") is False
    with pytest.raises(StorageObjectNotFoundError):
        await adapter.get_webp("2026/frontal_1024.webp")


async def test_local_adapter_detects_tampering_and_blocks_traversal(tmp_path: Path) -> None:
    """Detecta manipulación en disco (SHA-256) y rechaza claves con path traversal."""
    adapter = LocalStorageAdapter(base_path=tmp_path)
    payload = b"clean-evidence-bytes"
    stored = await adapter.put_raw("claim/photo.jpg", payload, content_type="image/jpeg")

    with pytest.raises(StorageIntegrityError):
        await adapter.get_raw("claim/photo.jpg", expected_sha256="0" * 64)

    # Corromper archivo en disco sin actualizar sidecar
    target_file = tmp_path / "evidence-raw" / "claim" / "photo.jpg"
    target_file.write_bytes(b"corrupted-evidence-bytes")
    with pytest.raises(StorageIntegrityError):
        await adapter.get_raw(stored.object_key)

    invalid_keys = [
        "",
        "   ",
        "../secret.jpg",
        "claim/../../etc/passwd",
        "/etc/passwd",
        r"claim\photo.jpg",
        "claim\x00photo.jpg",
        "C:/Windows/win.ini",
        "claim//photo.jpg",
        "claim/./photo.jpg",
    ]
    for bad_key in invalid_keys:
        with pytest.raises(InvalidStorageKeyError):
            await adapter.get_raw(bad_key)

    with pytest.raises(InvalidStorageKeyError):
        await adapter.get_by_storage_key("unknown-bucket/claim/photo.jpg")


def test_deterministic_key_builders() -> None:
    """Los builders determinísticos validan SHA-256/extensión y formatean claves limpias."""
    sha = "a" * 64
    raw_key = build_raw_object_key("tenant-1", "claim-99", sha.upper(), ".JPG")
    webp_key = build_webp_object_key("tenant-1", "claim-99", "foto-7")
    assert raw_key == f"tenant-1/claim-99/{sha}.jpg"
    assert webp_key == "tenant-1/claim-99/foto-7_1024.webp"

    with pytest.raises(InvalidStorageKeyError):
        build_raw_object_key("tenant-1", "claim-99", "not-a-sha", "jpg")


async def test_s3_adapter_with_fake_client_buckets_worm_and_integrity() -> None:
    """S3StorageAdapter crea buckets faltantes, separa tiers, aplica WORM y valida SHA-256."""
    fake_client = _FakeS3Client()
    adapter = S3StorageAdapter(client=fake_client)

    raw_bytes = b"\x89PNG\r\n\x1a\nRAW_PNG_PAYLOAD"
    webp_bytes = b"RIFF\x12\x00\x00\x00WEBPVP8 WEBP_PAYLOAD"

    stored_raw = await adapter.put_raw(
        "2026-088412/frontal.png",
        raw_bytes,
        content_type="image/png",
        metadata={"Origen": "taller-app"},
    )
    stored_webp = await adapter.put_webp("2026-088412/frontal_1024.webp", webp_bytes)

    assert set(fake_client.created_buckets) == {"evidence-raw", "evidence-webp"}
    assert stored_raw.storage_key == "evidence-raw/2026-088412/frontal.png"
    assert stored_webp.storage_key == "evidence-webp/2026-088412/frontal_1024.webp"

    # WORM: mismo payload idempotente, distinto payload rechazado
    await adapter.put_raw("2026-088412/frontal.png", raw_bytes, content_type="image/png")
    with pytest.raises(ImmutableEvidenceError):
        await adapter.put_raw("2026-088412/frontal.png", b"other-bytes", content_type="image/png")

    got_raw = await adapter.get_by_storage_key(
        stored_raw.storage_key,
        expected_sha256=stored_raw.sha256,
    )
    got_webp = await adapter.get_webp("evidence-webp/2026-088412/frontal_1024.webp")
    assert got_raw.data == raw_bytes
    assert got_raw.metadata["origen"] == "taller-app"
    assert got_webp.data == webp_bytes
    assert await adapter.healthcheck() is True

    # Simular corrupción silenciosa en S3
    fake_client.buckets["evidence-raw"]["2026-088412/frontal.png"]["body"] = b"bitrot"
    with pytest.raises(StorageIntegrityError):
        await adapter.get_raw("2026-088412/frontal.png")

    with pytest.raises(StorageObjectNotFoundError):
        await adapter.get_webp("2026-088412/missing.webp")


def test_create_storage_adapter_factory_selection(tmp_path: Path) -> None:
    """La factory selecciona S3StorageAdapter o LocalStorageAdapter según STORAGE_BACKEND."""
    s3_adapter = create_storage_adapter(Settings(storage_backend="s3"))
    minio_adapter = create_storage_adapter(Settings(storage_backend="minio"))
    local_adapter = create_storage_adapter(
        Settings(storage_backend="local", local_storage_path=str(tmp_path))
    )

    assert isinstance(s3_adapter, S3StorageAdapter)
    assert isinstance(minio_adapter, S3StorageAdapter)
    assert isinstance(local_adapter, LocalStorageAdapter)

    with pytest.raises(ValueError):
        create_storage_adapter(Settings(storage_backend="ftp"))


async def test_minio_live_write_read_exact_bytes_and_immutability() -> None:
    """Prueba de integración real contra MinIO: escritura/lectura idéntica y WORM."""
    settings = get_settings()
    if settings.storage_backend.strip().lower() in {"local", "filesystem"}:
        pytest.skip("STORAGE_BACKEND=local activo; prueba en vivo contra MinIO omitida en CI.")

    adapter = create_storage_adapter(settings)
    assert isinstance(adapter, S3StorageAdapter)
    assert await adapter.healthcheck() is True

    run_id = uuid4().hex
    raw_key = f"tests/{run_id}/original.jpg"
    webp_key = f"tests/{run_id}/normalized_1024.webp"
    raw_bytes = f"MINIO-RAW-EVIDENCE-{run_id}-".encode() + bytes(range(256)) * 4
    webp_bytes = f"RIFF-WEBP-1024-{run_id}".encode() + b"\x00\x01\x02\x03" * 32

    try:
        stored_raw = await adapter.put_raw(
            raw_key,
            raw_bytes,
            content_type="image/jpeg",
            metadata={"test_run": run_id},
        )
        stored_webp = await adapter.put_webp(
            webp_key,
            webp_bytes,
            content_type="image/webp",
            metadata={"test_run": run_id},
        )

        got_raw = await adapter.get_raw(raw_key, expected_sha256=stored_raw.sha256)
        got_raw_by_storage_key = await adapter.get_by_storage_key(stored_raw.storage_key)
        got_webp = await adapter.get_webp(webp_key, expected_sha256=stored_webp.sha256)
        got_webp_by_storage_key = await adapter.get_by_storage_key(stored_webp.storage_key)

        assert got_raw.data == raw_bytes
        assert got_raw_by_storage_key.data == raw_bytes
        assert got_raw.sha256 == hashlib.sha256(raw_bytes).hexdigest()

        assert got_webp.data == webp_bytes
        assert got_webp_by_storage_key.data == webp_bytes
        assert got_webp.sha256 == hashlib.sha256(webp_bytes).hexdigest()

        # Idempotencia con bytes idénticos y bloqueo WORM con bytes distintos
        await adapter.put_raw(raw_key, raw_bytes, content_type="image/jpeg")
        with pytest.raises(ImmutableEvidenceError):
            await adapter.put_raw(raw_key, b"tampered-bytes", content_type="image/jpeg")
    finally:
        await adapter.delete_webp(webp_key)
        await adapter._delete_object(adapter.bucket_raw, raw_key)


async def test_s3_adapter_skips_bucket_creation_when_disabled() -> None:
    """Con auto_create_buckets=False, put_webp/get_webp no llaman head_bucket ni create_bucket."""
    fake_client = _FakeS3Client(precreated_buckets=("evidence-raw", "evidence-webp"))
    calls: list[str] = []

    def _forbidden_head_bucket(*, Bucket: str) -> dict[str, Any]:
        calls.append(f"head_bucket:{Bucket}")
        raise AssertionError(
            "No debe invocar head_bucket en put/get cuando auto_create_buckets=False"
        )

    def _forbidden_create_bucket(*, Bucket: str, **_kwargs: Any) -> dict[str, Any]:
        calls.append(f"create_bucket:{Bucket}")
        raise AssertionError("No debe invocar create_bucket cuando auto_create_buckets=False")

    fake_client.head_bucket = _forbidden_head_bucket  # type: ignore[method-assign]
    fake_client.create_bucket = _forbidden_create_bucket  # type: ignore[method-assign]

    adapter = S3StorageAdapter(
        bucket_raw="evidence-raw",
        bucket_webp="evidence-webp",
        auto_create_buckets=False,
        client=fake_client,
    )

    stored = await adapter.put_webp("t1/c1/foto_1024.webp", b"RIFF-WEBP-BYTES")
    retrieved = await adapter.get_webp("t1/c1/foto_1024.webp", expected_sha256=stored.sha256)
    assert retrieved.data == b"RIFF-WEBP-BYTES"
    assert calls == []
