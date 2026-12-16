"""Adaptador de almacenamiento de evidencia (S3/MinIO y fallback filesystem local)."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import tempfile
import threading
from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any
from uuid import UUID

import boto3
from botocore.client import Config
from botocore.exceptions import BotoCoreError, ClientError
from fastapi import Request

from app.core.config import Settings, get_settings

_SAFE_META_KEY_RE = re.compile(r"[^a-z0-9_-]+")
_SAFE_SEGMENT_PART_RE = re.compile(r"[^A-Za-z0-9._-]+")
_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")
_NOT_FOUND_CODES = frozenset({"404", "NoSuchKey", "NoSuchBucket", "NotFound"})
_ACCESS_DENIED_CODES = frozenset({"403", "AccessDenied", "Forbidden"})
_BUCKET_EXISTS_CODES = frozenset({"BucketAlreadyOwnedByYou", "BucketAlreadyExists"})

logger = logging.getLogger(__name__)


class StorageError(Exception):
    """Error base de la capa de almacenamiento de evidencia."""


class InvalidStorageKeyError(StorageError):
    """Clave de objeto inválida o insegura (p. ej. path traversal)."""


class StorageObjectNotFoundError(StorageError):
    """El objeto solicitado no existe en el almacenamiento."""


class ImmutableEvidenceError(StorageError):
    """Intento de sobreescribir evidencia inmutable (WORM) en evidence-raw/."""


class StorageIntegrityError(StorageError):
    """El hash SHA-256 recuperado no coincide con el esperado o registrado."""


class StorageTier(StrEnum):
    """Tiers lógicos de almacenamiento definidos por la arquitectura."""

    RAW = "raw"
    WEBP = "webp"


@dataclass(frozen=True, slots=True)
class StoredObject:
    """Metadatos de un objeto almacenado en el tier RAW o WEBP."""

    tier: StorageTier
    bucket: str
    object_key: str
    storage_key: str
    sha256: str
    size_bytes: int
    content_type: str
    server_timestamp_utc: datetime
    metadata: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class RetrievedObject:
    """Contenido binario y metadatos verificados de un objeto recuperado."""

    tier: StorageTier
    bucket: str
    object_key: str
    storage_key: str
    data: bytes
    sha256: str
    size_bytes: int
    content_type: str
    metadata: dict[str, str] = field(default_factory=dict)


def normalize_object_key(key: str, *, bucket_prefix: str | None = None) -> str:
    """Valida y normaliza una clave de objeto bloqueando path traversal e inyecciones."""
    if not isinstance(key, str):
        raise InvalidStorageKeyError("La clave de objeto debe ser una cadena de texto.")

    candidate = key.strip()
    if not candidate:
        raise InvalidStorageKeyError("La clave de objeto no puede estar vacía.")
    if "\x00" in candidate or "\\" in candidate or ":" in candidate:
        raise InvalidStorageKeyError("La clave de objeto contiene caracteres no permitidos.")
    if candidate.startswith("/"):
        raise InvalidStorageKeyError("La clave de objeto no puede ser una ruta absoluta.")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in candidate):
        raise InvalidStorageKeyError("La clave de objeto contiene caracteres de control.")

    if bucket_prefix:
        prefix = f"{bucket_prefix.strip().strip('/')}/"
        if prefix != "/" and candidate.startswith(prefix):
            candidate = candidate[len(prefix) :]

    if not candidate or candidate.endswith("/"):
        raise InvalidStorageKeyError("La clave de objeto debe apuntar a un archivo válido.")

    segments = candidate.split("/")
    for segment in segments:
        if not segment or segment in {".", ".."}:
            raise InvalidStorageKeyError("La clave de objeto contiene segmentos inválidos.")

    return "/".join(segments)


def parse_storage_key(
    storage_key: str,
    *,
    bucket_raw: str,
    bucket_webp: str,
) -> tuple[StorageTier, str, str]:
    """Descompone una clave canónica '<bucket>/<object_key>' en tier, bucket y object_key."""
    if not isinstance(storage_key, str):
        raise InvalidStorageKeyError("storage_key debe ser una cadena de texto.")
    raw_prefix = f"{bucket_raw}/"
    webp_prefix = f"{bucket_webp}/"
    candidate = storage_key.strip()
    if candidate.startswith(raw_prefix):
        obj_key = normalize_object_key(candidate[len(raw_prefix) :])
        return StorageTier.RAW, bucket_raw, obj_key
    if candidate.startswith(webp_prefix):
        obj_key = normalize_object_key(candidate[len(webp_prefix) :])
        return StorageTier.WEBP, bucket_webp, obj_key
    raise InvalidStorageKeyError(
        f"storage_key debe iniciar con '{raw_prefix}' o '{webp_prefix}'."
    )


def _sanitize_path_token(value: str | UUID, *, label: str) -> str:
    cleaned = _SAFE_SEGMENT_PART_RE.sub("_", str(value).strip()).strip("._-")
    if not cleaned or cleaned in {".", ".."}:
        raise InvalidStorageKeyError(f"Segmento inválido para {label}.")
    return cleaned


def build_raw_object_key(
    tenant_id: str | UUID,
    claim_id: str | UUID,
    sha256_hex: str,
    extension: str,
) -> str:
    """Construye clave determinística e inmutable para evidencia cruda."""
    normalized_sha = sha256_hex.strip().lower()
    if not _SHA256_HEX_RE.match(normalized_sha):
        raise InvalidStorageKeyError("sha256_hex debe ser un hash SHA-256 hexadecimal válido.")
    ext = extension.strip().lstrip(".").lower()
    if not ext or not ext.isalnum() or len(ext) > 10:
        raise InvalidStorageKeyError("Extensión de archivo inválida para clave raw.")
    t_part = _sanitize_path_token(tenant_id, label="tenant_id")
    c_part = _sanitize_path_token(claim_id, label="claim_id")
    return f"{t_part}/{c_part}/{normalized_sha}.{ext}"


def build_webp_object_key(
    tenant_id: str | UUID,
    claim_id: str | UUID,
    foto_id: str | UUID,
) -> str:
    """Construye clave determinística para copia normalizada WebP 1024x1024."""
    t_part = _sanitize_path_token(tenant_id, label="tenant_id")
    c_part = _sanitize_path_token(claim_id, label="claim_id")
    f_part = _sanitize_path_token(foto_id, label="foto_id")
    return f"{t_part}/{c_part}/{f_part}_1024.webp"


def build_onboarding_webp_object_key(
    tenant_id: str | UUID,
    vehicle_id: str | UUID,
    photo_id: str | UUID,
) -> str:
    """Construye clave determinística para fotos WebP de inspección previa de póliza."""
    t_part = _sanitize_path_token(tenant_id, label="tenant_id")
    v_part = _sanitize_path_token(vehicle_id, label="vehicle_id")
    p_part = _sanitize_path_token(photo_id, label="photo_id")
    return f"{t_part}/onboarding/{v_part}/{p_part}_1024.webp"


def _compute_sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _normalize_timestamp(ts: datetime | None) -> datetime:
    if ts is None:
        return datetime.now(UTC)
    if ts.tzinfo is None:
        return ts.replace(tzinfo=UTC)
    return ts.astimezone(UTC)


def _parse_timestamp_or_default(raw_value: str | None, fallback: datetime) -> datetime:
    if not raw_value:
        return fallback
    try:
        parsed = datetime.fromisoformat(raw_value)
    except ValueError:
        return fallback
    return _normalize_timestamp(parsed)


def _sanitize_metadata(
    *,
    sha256: str,
    server_timestamp_utc: datetime,
    extra: Mapping[str, Any] | None = None,
) -> dict[str, str]:
    sanitized: dict[str, str] = {}
    if extra:
        for raw_key, raw_val in extra.items():
            clean_key = _SAFE_META_KEY_RE.sub("_", str(raw_key).strip().lower()).strip("_")
            if not clean_key or clean_key in {"sha256", "server_timestamp_utc"}:
                continue
            ascii_val = str(raw_val).encode("ascii", errors="ignore").decode("ascii").strip()
            if ascii_val:
                sanitized[clean_key] = ascii_val[:256]
    sanitized["sha256"] = sha256
    sanitized["server_timestamp_utc"] = server_timestamp_utc.isoformat()
    return sanitized


def _validate_upload_payload(data: bytes, content_type: str) -> tuple[str, str]:
    if not isinstance(data, (bytes, bytearray, memoryview)) or len(data) == 0:
        raise ValueError("El payload binario a almacenar no puede estar vacío.")
    clean_ct = (content_type or "application/octet-stream").strip() or "application/octet-stream"
    raw_bytes = bytes(data)
    return _compute_sha256(raw_bytes), clean_ct


def _verify_integrity(
    data: bytes,
    metadata: Mapping[str, str],
    expected_sha256: str | None,
) -> str:
    actual_sha = _compute_sha256(data)
    recorded_sha = metadata.get("sha256", "").strip().lower()
    if recorded_sha and actual_sha != recorded_sha:
        raise StorageIntegrityError(
            "Integridad comprometida: el SHA-256 almacenado no coincide con los bytes."
        )
    if expected_sha256 is not None:
        expected_norm = expected_sha256.strip().lower()
        if actual_sha != expected_norm:
            raise StorageIntegrityError(
                "Integridad comprometida: el SHA-256 recuperado difiere del esperado."
            )
    return actual_sha


class StorageAdapter(ABC):
    """Interfaz abstracta para almacenamiento de evidencia raw (WORM) y WebP normalizada."""

    @property
    @abstractmethod
    def bucket_raw(self) -> str:
        """Nombre del bucket/directorio de evidencia cruda inmutable."""

    @property
    @abstractmethod
    def bucket_webp(self) -> str:
        """Nombre del bucket/directorio de copias normalizadas WebP 1024x1024."""

    @property
    @abstractmethod
    def backend_name(self) -> str:
        """Identificador del backend activo ('s3' o 'local')."""

    def bucket_for_tier(self, tier: StorageTier) -> str:
        """Resuelve el nombre de bucket/carpeta asociado a un StorageTier."""
        return self.bucket_raw if tier == StorageTier.RAW else self.bucket_webp

    def format_storage_key(self, tier: StorageTier, object_key: str) -> str:
        """Construye la clave canónica '<bucket>/<object_key>' para persistir en BD."""
        return f"{self.bucket_for_tier(tier)}/{object_key}"

    @abstractmethod
    async def put_raw(
        self,
        key: str,
        data: bytes,
        *,
        content_type: str = "application/octet-stream",
        metadata: Mapping[str, str] | None = None,
        server_timestamp_utc: datetime | None = None,
    ) -> StoredObject:
        """Almacena evidencia original inmutable (WORM) bajo evidence-raw/."""

    @abstractmethod
    async def put_webp(
        self,
        key: str,
        data: bytes,
        *,
        content_type: str = "image/webp",
        metadata: Mapping[str, str] | None = None,
        server_timestamp_utc: datetime | None = None,
    ) -> StoredObject:
        """Almacena copia normalizada WebP 1024x1024 bajo evidence-webp/."""

    @abstractmethod
    async def get_raw(
        self,
        key: str,
        *,
        expected_sha256: str | None = None,
    ) -> RetrievedObject:
        """Recupera evidencia cruda verificando su hash SHA-256."""

    @abstractmethod
    async def get_webp(
        self,
        key: str,
        *,
        expected_sha256: str | None = None,
    ) -> RetrievedObject:
        """Recupera copia normalizada WebP verificando su hash SHA-256."""

    async def get_by_storage_key(
        self,
        storage_key: str,
        *,
        expected_sha256: str | None = None,
    ) -> RetrievedObject:
        """Resuelve '<bucket>/<object_key>' y recupera el objeto del tier correspondiente."""
        tier, _bucket, object_key = parse_storage_key(
            storage_key,
            bucket_raw=self.bucket_raw,
            bucket_webp=self.bucket_webp,
        )
        if tier == StorageTier.RAW:
            return await self.get_raw(object_key, expected_sha256=expected_sha256)
        return await self.get_webp(object_key, expected_sha256=expected_sha256)

    @abstractmethod
    async def exists(self, tier: StorageTier, key: str) -> bool:
        """Indica si existe un objeto en el tier y clave indicados."""

    @abstractmethod
    async def delete_webp(self, key: str) -> bool:
        """Elimina una copia derivada en evidence-webp/ (raw permanece inmutable)."""

    @abstractmethod
    async def healthcheck(self) -> bool:
        """Verifica conectividad y disponibilidad de buckets RAW y WEBP."""

    @abstractmethod
    async def _delete_object(self, bucket: str, object_key: str) -> bool:
        """Eliminación interna restringida a limpieza controlada en pruebas de integración."""


class S3StorageAdapter(StorageAdapter):
    """Adaptador compatible con MinIO, AWS S3 y Supabase Storage vía boto3."""

    def __init__(
        self,
        *,
        bucket_raw: str = "evidence-raw",
        bucket_webp: str = "evidence-webp",
        endpoint_url: str | None = None,
        region_name: str = "us-east-1",
        access_key: str = "",
        secret_key: str = "",
        auto_create_buckets: bool = True,
        client: Any | None = None,
    ) -> None:
        self._bucket_raw = bucket_raw.strip()
        self._bucket_webp = bucket_webp.strip()
        self._endpoint_url = (endpoint_url or "").strip() or None
        self._region_name = region_name.strip() or "us-east-1"
        self._auto_create_buckets = auto_create_buckets
        self._buckets_ensured = False
        self._ensure_lock = threading.Lock()

        if client is not None:
            self._client = client
        else:
            client_kwargs: dict[str, Any] = {
                "service_name": "s3",
                "region_name": self._region_name,
                "config": Config(
                    signature_version="s3v4",
                    s3={"addressing_style": "path"} if self._endpoint_url else {},
                    connect_timeout=5,
                    read_timeout=15,
                    retries={"max_attempts": 2, "mode": "standard"},
                ),
            }
            if self._endpoint_url:
                client_kwargs["endpoint_url"] = self._endpoint_url
            if access_key:
                client_kwargs["aws_access_key_id"] = access_key
            if secret_key:
                client_kwargs["aws_secret_access_key"] = secret_key
            self._client = boto3.client(**client_kwargs)

    @property
    def bucket_raw(self) -> str:
        return self._bucket_raw

    @property
    def bucket_webp(self) -> str:
        return self._bucket_webp

    @property
    def backend_name(self) -> str:
        return "s3"

    @staticmethod
    def _error_code(exc: ClientError) -> str:
        return str(exc.response.get("Error", {}).get("Code", ""))

    def _ensure_buckets_sync(self) -> None:
        if self._buckets_ensured:
            return
        with self._ensure_lock:
            if self._buckets_ensured:
                return
            if not self._auto_create_buckets:
                self._buckets_ensured = True
                return
            for bucket in (self._bucket_raw, self._bucket_webp):
                try:
                    self._client.head_bucket(Bucket=bucket)
                except ClientError as exc:
                    code = self._error_code(exc)
                    if code not in _NOT_FOUND_CODES:
                        raise StorageError(
                            f"Error al verificar bucket S3 '{bucket}': {code}"
                        ) from exc
                    try:
                        if self._endpoint_url or self._region_name == "us-east-1":
                            self._client.create_bucket(Bucket=bucket)
                        else:
                            self._client.create_bucket(
                                Bucket=bucket,
                                CreateBucketConfiguration={
                                    "LocationConstraint": self._region_name
                                },
                            )
                    except ClientError as create_exc:
                        create_code = self._error_code(create_exc)
                        if create_code not in _BUCKET_EXISTS_CODES:
                            raise StorageError(
                                f"No se pudo crear bucket S3 '{bucket}': {create_code}"
                            ) from create_exc
                except BotoCoreError as exc:
                    raise StorageError(f"Error de conexión S3 al verificar '{bucket}'.") from exc
            self._buckets_ensured = True

    def _put_object_sync(
        self,
        *,
        tier: StorageTier,
        key: str,
        data: bytes,
        content_type: str,
        metadata: Mapping[str, str] | None,
        server_timestamp_utc: datetime | None,
        immutable: bool,
    ) -> StoredObject:
        bucket = self.bucket_for_tier(tier)
        object_key = normalize_object_key(key, bucket_prefix=bucket)
        raw_bytes = bytes(data)
        sha256, clean_ct = _validate_upload_payload(raw_bytes, content_type)
        ts_utc = _normalize_timestamp(server_timestamp_utc)
        clean_meta = _sanitize_metadata(
            sha256=sha256,
            server_timestamp_utc=ts_utc,
            extra=metadata,
        )

        self._ensure_buckets_sync()

        if immutable:
            existing = self._head_object_sync(bucket, object_key)
            if existing is not None:
                existing_meta = {k.lower(): str(v) for k, v in existing.get("Metadata", {}).items()}
                existing_sha = existing_meta.get("sha256", "").strip().lower()
                if not existing_sha:
                    retrieved = self._get_object_sync(
                        tier=tier,
                        bucket=bucket,
                        object_key=object_key,
                        expected_sha256=None,
                    )
                    existing_sha = retrieved.sha256
                if existing_sha != sha256:
                    raise ImmutableEvidenceError(
                        f"El objeto inmutable '{bucket}/{object_key}' ya existe con otro hash."
                    )
                existing_ts = _parse_timestamp_or_default(
                    existing_meta.get("server_timestamp_utc"),
                    ts_utc,
                )
                return StoredObject(
                    tier=tier,
                    bucket=bucket,
                    object_key=object_key,
                    storage_key=f"{bucket}/{object_key}",
                    sha256=sha256,
                    size_bytes=int(existing.get("ContentLength", len(raw_bytes))),
                    content_type=str(existing.get("ContentType", clean_ct)),
                    server_timestamp_utc=existing_ts,
                    metadata=existing_meta or clean_meta,
                )

        try:
            self._client.put_object(
                Bucket=bucket,
                Key=object_key,
                Body=raw_bytes,
                ContentType=clean_ct,
                Metadata=clean_meta,
            )
        except (ClientError, BotoCoreError) as exc:
            raise StorageError(f"Error al escribir objeto S3 '{bucket}/{object_key}'.") from exc

        return StoredObject(
            tier=tier,
            bucket=bucket,
            object_key=object_key,
            storage_key=f"{bucket}/{object_key}",
            sha256=sha256,
            size_bytes=len(raw_bytes),
            content_type=clean_ct,
            server_timestamp_utc=ts_utc,
            metadata=clean_meta,
        )

    def _head_object_sync(self, bucket: str, object_key: str) -> dict[str, Any] | None:
        try:
            return dict(self._client.head_object(Bucket=bucket, Key=object_key))
        except ClientError as exc:
            if self._error_code(exc) in _NOT_FOUND_CODES:
                return None
            raise StorageError(f"Error al consultar metadatos S3 '{bucket}/{object_key}'.") from exc
        except BotoCoreError as exc:
            raise StorageError(
                f"Error de conexión S3 en head_object '{bucket}/{object_key}'."
            ) from exc

    def _get_object_sync(
        self,
        *,
        tier: StorageTier,
        bucket: str,
        object_key: str,
        expected_sha256: str | None,
    ) -> RetrievedObject:
        self._ensure_buckets_sync()
        try:
            response = self._client.get_object(Bucket=bucket, Key=object_key)
        except ClientError as exc:
            if self._error_code(exc) in _NOT_FOUND_CODES:
                raise StorageObjectNotFoundError(
                    f"Objeto no encontrado en S3: '{bucket}/{object_key}'."
                ) from exc
            raise StorageError(f"Error al leer objeto S3 '{bucket}/{object_key}'.") from exc
        except BotoCoreError as exc:
            raise StorageError(f"Error de conexión S3 al leer '{bucket}/{object_key}'.") from exc

        body = response["Body"]
        try:
            raw_bytes = bytes(body.read())
        finally:
            close_fn = getattr(body, "close", None)
            if callable(close_fn):
                close_fn()

        meta = {str(k).lower(): str(v) for k, v in response.get("Metadata", {}).items()}
        actual_sha = _verify_integrity(raw_bytes, meta, expected_sha256)
        content_type = str(response.get("ContentType") or "application/octet-stream")
        return RetrievedObject(
            tier=tier,
            bucket=bucket,
            object_key=object_key,
            storage_key=f"{bucket}/{object_key}",
            data=raw_bytes,
            sha256=actual_sha,
            size_bytes=len(raw_bytes),
            content_type=content_type,
            metadata=meta,
        )

    def _exists_sync(self, tier: StorageTier, key: str) -> bool:
        bucket = self.bucket_for_tier(tier)
        object_key = normalize_object_key(key, bucket_prefix=bucket)
        self._ensure_buckets_sync()
        return self._head_object_sync(bucket, object_key) is not None

    def _delete_object_sync(self, bucket: str, object_key: str) -> bool:
        self._ensure_buckets_sync()
        existed = self._head_object_sync(bucket, object_key) is not None
        if not existed:
            return False
        try:
            self._client.delete_object(Bucket=bucket, Key=object_key)
        except (ClientError, BotoCoreError) as exc:
            raise StorageError(f"Error al eliminar objeto S3 '{bucket}/{object_key}'.") from exc
        return True

    def _healthcheck_sync(self) -> bool:
        try:
            self._ensure_buckets_sync()
            for bucket in (self._bucket_raw, self._bucket_webp):
                try:
                    self._client.head_bucket(Bucket=bucket)
                except ClientError as exc:
                    code = self._error_code(exc)
                    if not self._auto_create_buckets and code in _ACCESS_DENIED_CODES:
                        self._client.list_objects_v2(Bucket=bucket, MaxKeys=1)
                        logger.warning(
                            "head_bucket devolvió %s para '%s', pero list_objects_v2 respondió OK.",
                            code,
                            bucket,
                            extra={"event": "storage_healthcheck_fallback_ok"},
                        )
                    else:
                        raise
            return True
        except Exception:
            return False

    async def put_raw(
        self,
        key: str,
        data: bytes,
        *,
        content_type: str = "application/octet-stream",
        metadata: Mapping[str, str] | None = None,
        server_timestamp_utc: datetime | None = None,
    ) -> StoredObject:
        return await asyncio.to_thread(
            self._put_object_sync,
            tier=StorageTier.RAW,
            key=key,
            data=data,
            content_type=content_type,
            metadata=metadata,
            server_timestamp_utc=server_timestamp_utc,
            immutable=True,
        )

    async def put_webp(
        self,
        key: str,
        data: bytes,
        *,
        content_type: str = "image/webp",
        metadata: Mapping[str, str] | None = None,
        server_timestamp_utc: datetime | None = None,
    ) -> StoredObject:
        return await asyncio.to_thread(
            self._put_object_sync,
            tier=StorageTier.WEBP,
            key=key,
            data=data,
            content_type=content_type,
            metadata=metadata,
            server_timestamp_utc=server_timestamp_utc,
            immutable=False,
        )

    async def get_raw(
        self,
        key: str,
        *,
        expected_sha256: str | None = None,
    ) -> RetrievedObject:
        object_key = normalize_object_key(key, bucket_prefix=self._bucket_raw)
        return await asyncio.to_thread(
            self._get_object_sync,
            tier=StorageTier.RAW,
            bucket=self._bucket_raw,
            object_key=object_key,
            expected_sha256=expected_sha256,
        )

    async def get_webp(
        self,
        key: str,
        *,
        expected_sha256: str | None = None,
    ) -> RetrievedObject:
        object_key = normalize_object_key(key, bucket_prefix=self._bucket_webp)
        return await asyncio.to_thread(
            self._get_object_sync,
            tier=StorageTier.WEBP,
            bucket=self._bucket_webp,
            object_key=object_key,
            expected_sha256=expected_sha256,
        )

    async def exists(self, tier: StorageTier, key: str) -> bool:
        return await asyncio.to_thread(self._exists_sync, tier, key)

    async def delete_webp(self, key: str) -> bool:
        object_key = normalize_object_key(key, bucket_prefix=self._bucket_webp)
        return await asyncio.to_thread(self._delete_object_sync, self._bucket_webp, object_key)

    async def healthcheck(self) -> bool:
        return await asyncio.to_thread(self._healthcheck_sync)

    async def _delete_object(self, bucket: str, object_key: str) -> bool:
        clean_key = normalize_object_key(object_key, bucket_prefix=bucket)
        return await asyncio.to_thread(self._delete_object_sync, bucket, clean_key)


class LocalStorageAdapter(StorageAdapter):
    """Adaptador de respaldo en filesystem local para tests unitarios y CI."""

    def __init__(
        self,
        *,
        base_path: str | Path = "./storage_local",
        bucket_raw: str = "evidence-raw",
        bucket_webp: str = "evidence-webp",
    ) -> None:
        self._root = Path(base_path).resolve()
        self._bucket_raw = bucket_raw.strip()
        self._bucket_webp = bucket_webp.strip()

    @property
    def root_path(self) -> Path:
        return self._root

    @property
    def bucket_raw(self) -> str:
        return self._bucket_raw

    @property
    def bucket_webp(self) -> str:
        return self._bucket_webp

    @property
    def backend_name(self) -> str:
        return "local"

    def _resolve_paths(self, bucket: str, object_key: str) -> tuple[Path, Path]:
        bucket_root = (self._root / bucket).resolve()
        meta_root = (self._root / ".meta" / bucket).resolve()
        data_path = (bucket_root / object_key).resolve()
        meta_path = (meta_root / f"{object_key}.json").resolve()
        if not data_path.is_relative_to(bucket_root) or not meta_path.is_relative_to(meta_root):
            raise InvalidStorageKeyError("La ruta resuelta escapa del directorio del bucket.")
        return data_path, meta_path

    def _ensure_dirs_sync(self) -> None:
        (self._root / self._bucket_raw).mkdir(parents=True, exist_ok=True)
        (self._root / self._bucket_webp).mkdir(parents=True, exist_ok=True)
        (self._root / ".meta" / self._bucket_raw).mkdir(parents=True, exist_ok=True)
        (self._root / ".meta" / self._bucket_webp).mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _atomic_write(target: Path, content: bytes) -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=".tmp_", dir=str(target.parent))
        tmp_path = Path(tmp_name)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(content)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_path, target)
        except Exception:
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)
            raise

    def _read_sidecar(self, meta_path: Path) -> dict[str, Any]:
        if not meta_path.exists():
            return {}
        try:
            parsed = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise StorageIntegrityError("Sidecar de metadatos corrupto en storage local.") from exc
        if not isinstance(parsed, dict):
            raise StorageIntegrityError("Formato inválido en sidecar de metadatos.")
        return parsed

    def _put_sync(
        self,
        *,
        tier: StorageTier,
        key: str,
        data: bytes,
        content_type: str,
        metadata: Mapping[str, str] | None,
        server_timestamp_utc: datetime | None,
        immutable: bool,
    ) -> StoredObject:
        bucket = self.bucket_for_tier(tier)
        object_key = normalize_object_key(key, bucket_prefix=bucket)
        raw_bytes = bytes(data)
        sha256, clean_ct = _validate_upload_payload(raw_bytes, content_type)
        ts_utc = _normalize_timestamp(server_timestamp_utc)
        clean_meta = _sanitize_metadata(
            sha256=sha256,
            server_timestamp_utc=ts_utc,
            extra=metadata,
        )

        self._ensure_dirs_sync()
        data_path, meta_path = self._resolve_paths(bucket, object_key)

        if immutable and data_path.exists():
            sidecar = self._read_sidecar(meta_path)
            existing_meta = dict(sidecar.get("metadata", {}))
            existing_sha = str(existing_meta.get("sha256", "")).strip().lower()
            if not existing_sha:
                existing_sha = _compute_sha256(data_path.read_bytes())
            if existing_sha != sha256:
                raise ImmutableEvidenceError(
                    f"El objeto inmutable '{bucket}/{object_key}' ya existe con otro hash."
                )
            existing_ts = _parse_timestamp_or_default(
                existing_meta.get("server_timestamp_utc"),
                ts_utc,
            )
            return StoredObject(
                tier=tier,
                bucket=bucket,
                object_key=object_key,
                storage_key=f"{bucket}/{object_key}",
                sha256=sha256,
                size_bytes=data_path.stat().st_size,
                content_type=str(sidecar.get("content_type") or clean_ct),
                server_timestamp_utc=existing_ts,
                metadata=existing_meta or clean_meta,
            )

        sidecar_payload = {
            "content_type": clean_ct,
            "metadata": clean_meta,
        }
        self._atomic_write(data_path, raw_bytes)
        self._atomic_write(meta_path, json.dumps(sidecar_payload).encode("utf-8"))

        return StoredObject(
            tier=tier,
            bucket=bucket,
            object_key=object_key,
            storage_key=f"{bucket}/{object_key}",
            sha256=sha256,
            size_bytes=len(raw_bytes),
            content_type=clean_ct,
            server_timestamp_utc=ts_utc,
            metadata=clean_meta,
        )

    def _get_sync(
        self,
        *,
        tier: StorageTier,
        bucket: str,
        object_key: str,
        expected_sha256: str | None,
    ) -> RetrievedObject:
        data_path, meta_path = self._resolve_paths(bucket, object_key)
        if not data_path.is_file():
            raise StorageObjectNotFoundError(
                f"Objeto no encontrado en storage local: '{bucket}/{object_key}'."
            )

        raw_bytes = data_path.read_bytes()
        sidecar = self._read_sidecar(meta_path)
        meta = {str(k).lower(): str(v) for k, v in sidecar.get("metadata", {}).items()}
        actual_sha = _verify_integrity(raw_bytes, meta, expected_sha256)
        content_type = str(sidecar.get("content_type") or "application/octet-stream")
        return RetrievedObject(
            tier=tier,
            bucket=bucket,
            object_key=object_key,
            storage_key=f"{bucket}/{object_key}",
            data=raw_bytes,
            sha256=actual_sha,
            size_bytes=len(raw_bytes),
            content_type=content_type,
            metadata=meta,
        )

    def _exists_sync(self, tier: StorageTier, key: str) -> bool:
        bucket = self.bucket_for_tier(tier)
        object_key = normalize_object_key(key, bucket_prefix=bucket)
        data_path, _ = self._resolve_paths(bucket, object_key)
        return data_path.is_file()

    def _delete_object_sync(self, bucket: str, object_key: str) -> bool:
        data_path, meta_path = self._resolve_paths(bucket, object_key)
        existed = data_path.is_file()
        if data_path.exists():
            data_path.unlink(missing_ok=True)
        if meta_path.exists():
            meta_path.unlink(missing_ok=True)
        return existed

    def _healthcheck_sync(self) -> bool:
        try:
            self._ensure_dirs_sync()
            return True
        except OSError:
            return False

    async def put_raw(
        self,
        key: str,
        data: bytes,
        *,
        content_type: str = "application/octet-stream",
        metadata: Mapping[str, str] | None = None,
        server_timestamp_utc: datetime | None = None,
    ) -> StoredObject:
        return await asyncio.to_thread(
            self._put_sync,
            tier=StorageTier.RAW,
            key=key,
            data=data,
            content_type=content_type,
            metadata=metadata,
            server_timestamp_utc=server_timestamp_utc,
            immutable=True,
        )

    async def put_webp(
        self,
        key: str,
        data: bytes,
        *,
        content_type: str = "image/webp",
        metadata: Mapping[str, str] | None = None,
        server_timestamp_utc: datetime | None = None,
    ) -> StoredObject:
        return await asyncio.to_thread(
            self._put_sync,
            tier=StorageTier.WEBP,
            key=key,
            data=data,
            content_type=content_type,
            metadata=metadata,
            server_timestamp_utc=server_timestamp_utc,
            immutable=False,
        )

    async def get_raw(
        self,
        key: str,
        *,
        expected_sha256: str | None = None,
    ) -> RetrievedObject:
        object_key = normalize_object_key(key, bucket_prefix=self._bucket_raw)
        return await asyncio.to_thread(
            self._get_sync,
            tier=StorageTier.RAW,
            bucket=self._bucket_raw,
            object_key=object_key,
            expected_sha256=expected_sha256,
        )

    async def get_webp(
        self,
        key: str,
        *,
        expected_sha256: str | None = None,
    ) -> RetrievedObject:
        object_key = normalize_object_key(key, bucket_prefix=self._bucket_webp)
        return await asyncio.to_thread(
            self._get_sync,
            tier=StorageTier.WEBP,
            bucket=self._bucket_webp,
            object_key=object_key,
            expected_sha256=expected_sha256,
        )

    async def exists(self, tier: StorageTier, key: str) -> bool:
        return await asyncio.to_thread(self._exists_sync, tier, key)

    async def delete_webp(self, key: str) -> bool:
        object_key = normalize_object_key(key, bucket_prefix=self._bucket_webp)
        return await asyncio.to_thread(self._delete_object_sync, self._bucket_webp, object_key)

    async def healthcheck(self) -> bool:
        return await asyncio.to_thread(self._healthcheck_sync)

    async def _delete_object(self, bucket: str, object_key: str) -> bool:
        clean_key = normalize_object_key(object_key, bucket_prefix=bucket)
        return await asyncio.to_thread(self._delete_object_sync, bucket, clean_key)


def create_storage_adapter(settings: Settings | None = None) -> StorageAdapter:
    """Instancia el StorageAdapter configurado por STORAGE_BACKEND."""
    cfg = settings or get_settings()
    backend = cfg.storage_backend.strip().lower()
    if backend in {"s3", "minio", "supabase"}:
        return S3StorageAdapter(
            bucket_raw=cfg.s3_bucket_raw,
            bucket_webp=cfg.s3_bucket_webp,
            endpoint_url=cfg.s3_endpoint_url,
            region_name=cfg.s3_region,
            access_key=cfg.s3_access_key,
            secret_key=cfg.s3_secret_key,
            auto_create_buckets=cfg.s3_auto_create_buckets,
        )
    if backend in {"local", "filesystem"}:
        return LocalStorageAdapter(
            base_path=cfg.local_storage_path,
            bucket_raw=cfg.s3_bucket_raw,
            bucket_webp=cfg.s3_bucket_webp,
        )
    raise ValueError(
        f"STORAGE_BACKEND no soportado: '{cfg.storage_backend}'. Use 's3' o 'local'."
    )


def get_storage_adapter(request: Request) -> StorageAdapter:
    """Dependencia FastAPI que resuelve el StorageAdapter desde app.state."""
    adapter: StorageAdapter | None = getattr(request.app.state, "storage_adapter", None)
    if adapter is None:
        settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
        adapter = create_storage_adapter(settings)
        request.app.state.storage_adapter = adapter
    return adapter
