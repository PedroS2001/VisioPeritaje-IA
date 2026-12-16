"""Endpoints de consulta, alta de vehículos asegurados y fotos de inspección previa."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.security import get_current_user, get_tenant_db_session, require_roles
from app.models.catalog import CatalogoRepuestosVin
from app.models.enums import AnguloFoto, FranquiciaTipo, PieceCode, PolizaEstado, UserRole
from app.models.identity import User
from app.models.policy import FotoInspeccionPrevia, Poliza, Vehiculo
from app.models.settlement import AuditLog
from app.schemas.claim import ClaimPolicyResponse, OnboardingPhotoResponse
from app.schemas.vehicle import (
    OnboardingPhotoListResponse,
    OnboardingPhotoUploadResponse,
    VehicleCreateRequest,
    VehicleListResponse,
    VehicleOemSegment,
    VehicleSummaryResponse,
)
from app.schemas.vision import PIECE_DISPLAY_NAMES
from app.services.forensics import (
    ForensicsError,
    ForensicsPipeline,
    PayloadTooLargeError,
    get_forensics_pipeline,
)
from app.services.storage import (
    StorageAdapter,
    StorageError,
    StorageObjectNotFoundError,
    build_onboarding_webp_object_key,
    get_storage_adapter,
)

router = APIRouter(prefix="/vehicles", tags=["vehicles"])

_MAX_ONBOARDING_FILES_PER_REQUEST = 10
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]+")

_OEM_PRICE_TABLES: dict[VehicleOemSegment, dict[PieceCode, Decimal]] = {
    "HATCHBACK": {
        PieceCode.PIEZA_PARAGOLPES_DEL: Decimal("580000.00"),
        PieceCode.PIEZA_PARAGOLPES_TRAS: Decimal("540000.00"),
        PieceCode.PIEZA_CAPOT: Decimal("790000.00"),
        PieceCode.PIEZA_GUARDABARROS_DEL_IZQ: Decimal("460000.00"),
        PieceCode.PIEZA_GUARDABARROS_DEL_DER: Decimal("460000.00"),
        PieceCode.PIEZA_PUERTA_DEL_IZQ: Decimal("720000.00"),
        PieceCode.PIEZA_PUERTA_DEL_DER: Decimal("720000.00"),
        PieceCode.PIEZA_PUERTA_TRAS_IZQ: Decimal("690000.00"),
        PieceCode.PIEZA_PUERTA_TRAS_DER: Decimal("690000.00"),
        PieceCode.PIEZA_PANEL_TRAS_IZQ: Decimal("760000.00"),
        PieceCode.PIEZA_OPTICA_DEL_IZQ: Decimal("315000.00"),
        PieceCode.PIEZA_OPTICA_DEL_DER: Decimal("315000.00"),
    },
    "SEDAN": {
        PieceCode.PIEZA_PARAGOLPES_DEL: Decimal("1150000.00"),
        PieceCode.PIEZA_PARAGOLPES_TRAS: Decimal("920000.00"),
        PieceCode.PIEZA_CAPOT: Decimal("1350000.00"),
        PieceCode.PIEZA_GUARDABARROS_DEL_IZQ: Decimal("980000.00"),
        PieceCode.PIEZA_GUARDABARROS_DEL_DER: Decimal("980000.00"),
        PieceCode.PIEZA_PUERTA_DEL_IZQ: Decimal("1100000.00"),
        PieceCode.PIEZA_PUERTA_DEL_DER: Decimal("1100000.00"),
        PieceCode.PIEZA_PUERTA_TRAS_IZQ: Decimal("1040000.00"),
        PieceCode.PIEZA_PUERTA_TRAS_DER: Decimal("1040000.00"),
        PieceCode.PIEZA_PANEL_TRAS_IZQ: Decimal("1080000.00"),
        PieceCode.PIEZA_OPTICA_DEL_IZQ: Decimal("820000.00"),
        PieceCode.PIEZA_OPTICA_DEL_DER: Decimal("820000.00"),
    },
    "PICKUP_SUV": {
        PieceCode.PIEZA_PARAGOLPES_DEL: Decimal("1240000.00"),
        PieceCode.PIEZA_PARAGOLPES_TRAS: Decimal("1120000.00"),
        PieceCode.PIEZA_CAPOT: Decimal("1680000.00"),
        PieceCode.PIEZA_GUARDABARROS_DEL_IZQ: Decimal("960000.00"),
        PieceCode.PIEZA_GUARDABARROS_DEL_DER: Decimal("960000.00"),
        PieceCode.PIEZA_PUERTA_DEL_IZQ: Decimal("1480000.00"),
        PieceCode.PIEZA_PUERTA_DEL_DER: Decimal("1480000.00"),
        PieceCode.PIEZA_PUERTA_TRAS_IZQ: Decimal("1390000.00"),
        PieceCode.PIEZA_PUERTA_TRAS_DER: Decimal("1390000.00"),
        PieceCode.PIEZA_PANEL_TRAS_IZQ: Decimal("1520000.00"),
        PieceCode.PIEZA_OPTICA_DEL_IZQ: Decimal("740000.00"),
        PieceCode.PIEZA_OPTICA_DEL_DER: Decimal("740000.00"),
    },
}


def _build_vehicle_description(vehiculo: Vehiculo) -> str:
    """Construye la etiqueta legible del vehículo (Marca Modelo Versión Año)."""
    parts = [vehiculo.marca, vehiculo.modelo]
    if vehiculo.version:
        parts.append(vehiculo.version)
    parts.append(str(vehiculo.anio))
    return " ".join(parts)


def _onboarding_photo_to_response(foto: FotoInspeccionPrevia) -> OnboardingPhotoResponse:
    """Serializa una fotografía de inspección previa con URL autenticada de descarga."""
    return OnboardingPhotoResponse(
        id=foto.id,
        vehiculo_id=foto.vehiculo_id,
        angulo=AnguloFoto(foto.angulo),
        image_url=f"/v1/vehicles/{foto.vehiculo_id}/onboarding-photos/{foto.id}/image",
        storage_key_webp=foto.storage_key_webp,
        sha256_hash=foto.sha256_hash,
        observaciones_alta=foto.observaciones_alta,
        danos_preexistentes_json=list(foto.danos_preexistentes_json or []),
        tomada_en=foto.tomada_en,
    )


def _sanitize_filename(raw_name: str | None, fallback_index: int) -> str:
    """Extrae basename seguro sin rutas ni caracteres de control (máx. 120 chars)."""
    candidate = (raw_name or "").replace("\\", "/").split("/")[-1]
    cleaned = _CONTROL_CHARS_RE.sub("", candidate).strip()
    if not cleaned:
        return f"inspeccion_{fallback_index}"
    return cleaned[:120]


def _parse_onboarding_angles(raw_angles: list[str] | None, file_count: int) -> list[AnguloFoto]:
    """Normaliza ángulos enviados como campos repetidos, CSV o JSON array."""
    default_angle = AnguloFoto.FRONTAL if file_count == 1 else AnguloFoto.OTRO
    if not raw_angles:
        return [default_angle] * file_count

    tokens: list[str] = []
    for entry in raw_angles:
        stripped = entry.strip()
        if not stripped:
            continue
        if stripped.startswith("[") and stripped.endswith("]"):
            try:
                parsed = json.loads(stripped)
            except json.JSONDecodeError as exc:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="Formato inválido en el campo 'angulos'.",
                ) from exc
            if not isinstance(parsed, list):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="El campo 'angulos' debe ser una lista de valores válidos.",
                )
            for item in parsed:
                item_str = str(item).strip()
                if item_str:
                    tokens.append(item_str)
            continue

        for part in stripped.split(","):
            cleaned_part = part.strip()
            if cleaned_part:
                tokens.append(cleaned_part)

    if not tokens:
        return [default_angle] * file_count

    if len(tokens) != file_count:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                f"La cantidad de ángulos ({len(tokens)}) debe coincidir con "
                f"la cantidad de archivos ({file_count})."
            ),
        )

    valid_values = ", ".join(member.value for member in AnguloFoto)
    resolved: list[AnguloFoto] = []
    for token in tokens:
        try:
            resolved.append(AnguloFoto(token.upper()))
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Ángulo de fotografía inválido: '{token}'. Permitidos: {valid_values}.",
            ) from exc
    return resolved


def _parse_preexisting_pieces(raw_pieces: str | None) -> list[dict[str, str]]:
    """Valida códigos PieceCode opcionales y genera estructura JSON de preexistencias."""
    if not raw_pieces or not raw_pieces.strip():
        return []

    stripped = raw_pieces.strip()
    raw_tokens: list[str] = []
    if stripped.startswith("[") and stripped.endswith("]"):
        try:
            parsed = json.loads(stripped)
        except json.JSONDecodeError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Formato inválido en 'danos_preexistentes_piezas'.",
            ) from exc
        if not isinstance(parsed, list):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="'danos_preexistentes_piezas' debe ser una lista de códigos de pieza.",
            )
        raw_tokens = [str(item).strip() for item in parsed if str(item).strip()]
    else:
        raw_tokens = [part.strip() for part in stripped.split(",") if part.strip()]

    valid_values = ", ".join(member.value for member in PieceCode)
    resolved: list[dict[str, str]] = []
    seen: set[PieceCode] = set()
    for token in raw_tokens:
        try:
            code = PieceCode(token.upper())
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=(
                    f"Código de pieza preexistente inválido: '{token}'. "
                    f"Permitidos: {valid_values}."
                ),
            ) from exc
        if code in seen:
            continue
        seen.add(code)
        resolved.append({"piece_id": code.value, "descripcion": PIECE_DISPLAY_NAMES[code]})
    return resolved


def _vehicle_to_response(
    vehiculo: Vehiculo,
    *,
    siniestros_count: int,
    oem_parts_count: int,
) -> VehicleSummaryResponse:
    """Serializa un Vehiculo junto con su póliza y estado de catálogo OEM."""
    poliza = vehiculo.poliza
    fotos_previas = sorted(
        vehiculo.fotos_inspeccion_previa,
        key=lambda item: item.tomada_en,
    )
    return VehicleSummaryResponse(
        id=vehiculo.id,
        vin=vehiculo.vin,
        patente=vehiculo.patente,
        marca=vehiculo.marca,
        modelo=vehiculo.modelo,
        version=vehiculo.version,
        anio=vehiculo.anio,
        color=vehiculo.color,
        vehiculo_descripcion=_build_vehicle_description(vehiculo),
        poliza=ClaimPolicyResponse(
            id=poliza.id,
            numero_poliza=poliza.numero_poliza,
            asegurado_nombre=poliza.asegurado_nombre,
            estado=PolizaEstado(poliza.estado),
            cobertura_tipo=poliza.cobertura_tipo,
            suma_asegurada=poliza.suma_asegurada,
            tipo_franquicia=FranquiciaTipo(poliza.tipo_franquicia),
            valor_franquicia=poliza.valor_franquicia,
            vigencia_desde=poliza.vigencia_desde,
            vigencia_hasta=poliza.vigencia_hasta,
        ),
        siniestros_count=siniestros_count,
        oem_parts_count=oem_parts_count,
        oem_catalog_ready=oem_parts_count >= len(PieceCode),
        onboarding_photos_count=len(fotos_previas),
        fotos_inspeccion_previa=[_onboarding_photo_to_response(foto) for foto in fotos_previas],
        created_at=vehiculo.created_at,
    )


@router.get("", response_model=VehicleListResponse)
async def list_vehicles(
    only_vigente: bool = Query(default=False),
    q: str | None = Query(default=None, max_length=80),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db_session),
) -> VehicleListResponse:
    """Lista los vehículos asegurados del tenant con su póliza y estado de catálogo OEM."""
    stmt = (
        select(Vehiculo)
        .join(Vehiculo.poliza)
        .options(
            selectinload(Vehiculo.poliza),
            selectinload(Vehiculo.siniestros),
            selectinload(Vehiculo.fotos_inspeccion_previa),
        )
        .where(Vehiculo.tenant_id == current_user.tenant_id)
    )
    if only_vigente:
        stmt = stmt.where(Poliza.estado == PolizaEstado.VIGENTE.value)

    search_text = q.strip() if q else ""
    if search_text:
        pattern = f"%{search_text}%"
        stmt = stmt.where(
            or_(
                Vehiculo.patente.ilike(pattern),
                Vehiculo.vin.ilike(pattern),
                Vehiculo.marca.ilike(pattern),
                Vehiculo.modelo.ilike(pattern),
                Poliza.numero_poliza.ilike(pattern),
                Poliza.asegurado_nombre.ilike(pattern),
            )
        )

    stmt = stmt.order_by(Vehiculo.created_at.desc(), Vehiculo.patente.asc())
    vehiculos = (await db.execute(stmt)).scalars().all()

    oem_rows = (
        await db.execute(
            select(
                CatalogoRepuestosVin.vin_prefijo_wmi_vds,
                func.count(CatalogoRepuestosVin.id),
            )
            .where(CatalogoRepuestosVin.tenant_id == current_user.tenant_id)
            .group_by(CatalogoRepuestosVin.vin_prefijo_wmi_vds)
        )
    ).all()
    oem_counts = {str(prefix): int(count) for prefix, count in oem_rows}

    items = [
        _vehicle_to_response(
            vehiculo,
            siniestros_count=len(vehiculo.siniestros),
            oem_parts_count=oem_counts.get(vehiculo.vin[:8], 0),
        )
        for vehiculo in vehiculos
    ]
    return VehicleListResponse(items=items, total=len(items))


@router.post("", response_model=VehicleSummaryResponse, status_code=status.HTTP_201_CREATED)
async def create_vehicle(
    payload: VehicleCreateRequest,
    current_user: User = Depends(
        require_roles(UserRole.PERITO_AUDITOR, UserRole.GERENTE_ANTIFRAUDE)
    ),
    db: AsyncSession = Depends(get_tenant_db_session),
) -> VehicleSummaryResponse:
    """Da de alta un vehículo asegurado, su póliza vigente y catálogo OEM base por segmento."""
    existing_vin = (
        await db.execute(
            select(Vehiculo.id).where(
                Vehiculo.tenant_id == current_user.tenant_id,
                func.upper(Vehiculo.vin) == payload.vin,
            )
        )
    ).scalar_one_or_none()
    if existing_vin is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Ya existe un vehículo registrado con ese VIN.",
        )

    existing_patente = (
        await db.execute(
            select(Vehiculo.id).where(
                Vehiculo.tenant_id == current_user.tenant_id,
                func.upper(Vehiculo.patente) == payload.patente,
            )
        )
    ).scalar_one_or_none()
    if existing_patente is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Ya existe un vehículo registrado con esa patente.",
        )

    existing_poliza = (
        await db.execute(
            select(Poliza.id).where(
                Poliza.tenant_id == current_user.tenant_id,
                func.upper(Poliza.numero_poliza) == payload.poliza.numero_poliza,
            )
        )
    ).scalar_one_or_none()
    if existing_poliza is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Ya existe una póliza registrada con ese número.",
        )

    now = datetime.now(UTC)
    vigencia_desde = payload.poliza.vigencia_desde or now
    vigencia_hasta = payload.poliza.vigencia_hasta or (vigencia_desde + timedelta(days=365))
    if vigencia_hasta <= vigencia_desde:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="'vigencia_hasta' debe ser posterior a 'vigencia_desde'.",
        )

    poliza = Poliza(
        tenant_id=current_user.tenant_id,
        numero_poliza=payload.poliza.numero_poliza,
        asegurado_nombre=payload.poliza.asegurado_nombre,
        estado=PolizaEstado.VIGENTE.value,
        cobertura_tipo=payload.poliza.cobertura_tipo,
        suma_asegurada=payload.poliza.suma_asegurada,
        tipo_franquicia=payload.poliza.tipo_franquicia.value,
        valor_franquicia=payload.poliza.valor_franquicia,
        vigencia_desde=vigencia_desde,
        vigencia_hasta=vigencia_hasta,
    )
    db.add(poliza)
    await db.flush()

    vehiculo = Vehiculo(
        tenant_id=current_user.tenant_id,
        poliza_id=poliza.id,
        vin=payload.vin,
        patente=payload.patente,
        marca=payload.marca,
        modelo=payload.modelo,
        version=payload.version,
        anio=payload.anio,
        color=payload.color,
    )
    db.add(vehiculo)
    await db.flush()

    vin_prefix = payload.vin[:8]
    existing_pieces = set(
        (
            await db.execute(
                select(CatalogoRepuestosVin.codigo_pieza).where(
                    CatalogoRepuestosVin.tenant_id == current_user.tenant_id,
                    CatalogoRepuestosVin.vin_prefijo_wmi_vds == vin_prefix,
                )
            )
        )
        .scalars()
        .all()
    )

    segment_prices = _OEM_PRICE_TABLES[payload.segmento_oem]
    for idx, piece in enumerate(PieceCode, start=1):
        if piece.value in existing_pieces:
            continue
        db.add(
            CatalogoRepuestosVin(
                tenant_id=current_user.tenant_id,
                vin_prefijo_wmi_vds=vin_prefix,
                marca=payload.marca,
                modelo=payload.modelo,
                anio=payload.anio,
                codigo_pieza=piece.value,
                numero_parte_oem=f"{vin_prefix[:6]}-{idx:03d}",
                descripcion_oem=(
                    f"{PIECE_DISPLAY_NAMES[piece]} Original {payload.marca} {payload.modelo}"
                ),
                precio_lista_oem_ars=segment_prices[piece],
                disponibilidad_stock=True,
            )
        )

    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Conflicto de integridad al registrar el vehículo o póliza.",
        ) from exc

    loaded = (
        await db.execute(
            select(Vehiculo)
            .options(
                selectinload(Vehiculo.poliza),
                selectinload(Vehiculo.fotos_inspeccion_previa),
            )
            .where(
                Vehiculo.id == vehiculo.id,
                Vehiculo.tenant_id == current_user.tenant_id,
            )
        )
    ).scalar_one()
    oem_count = int(
        (
            await db.execute(
                select(func.count(CatalogoRepuestosVin.id)).where(
                    CatalogoRepuestosVin.tenant_id == current_user.tenant_id,
                    CatalogoRepuestosVin.vin_prefijo_wmi_vds == vin_prefix,
                )
            )
        ).scalar_one()
    )
    return _vehicle_to_response(loaded, siniestros_count=0, oem_parts_count=oem_count)


@router.get("/{vehicle_id}/onboarding-photos", response_model=OnboardingPhotoListResponse)
async def list_vehicle_onboarding_photos(
    vehicle_id: UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db_session),
) -> OnboardingPhotoListResponse:
    """Lista las fotografías de inspección previa asociadas a un vehículo del tenant."""
    vehiculo = (
        await db.execute(
            select(Vehiculo)
            .options(selectinload(Vehiculo.fotos_inspeccion_previa))
            .where(
                Vehiculo.id == vehicle_id,
                Vehiculo.tenant_id == current_user.tenant_id,
            )
        )
    ).scalar_one_or_none()
    if vehiculo is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Vehículo no encontrado.",
        )

    fotos = sorted(vehiculo.fotos_inspeccion_previa, key=lambda item: item.tomada_en)
    items = [_onboarding_photo_to_response(foto) for foto in fotos]
    return OnboardingPhotoListResponse(vehiculo_id=vehiculo.id, items=items, total=len(items))


@router.post(
    "/{vehicle_id}/onboarding-photos",
    response_model=OnboardingPhotoUploadResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_vehicle_onboarding_photos(
    request: Request,
    vehicle_id: UUID,
    files: list[UploadFile] = File(...),
    angulos: list[str] | None = Form(default=None),
    observaciones_alta: str | None = Form(default=None, max_length=1000),
    danos_preexistentes_piezas: str | None = Form(default=None),
    current_user: User = Depends(
        require_roles(UserRole.PERITO_AUDITOR, UserRole.GERENTE_ANTIFRAUDE)
    ),
    db: AsyncSession = Depends(get_tenant_db_session),
    forensics: ForensicsPipeline = Depends(get_forensics_pipeline),
    storage: StorageAdapter = Depends(get_storage_adapter),
) -> OnboardingPhotoUploadResponse:
    """Valida en CPU (USD 0), normaliza a WebP 1024x1024 y guarda fotos de inspección previa."""
    vehiculo = (
        await db.execute(
            select(Vehiculo).where(
                Vehiculo.id == vehicle_id,
                Vehiculo.tenant_id == current_user.tenant_id,
            )
        )
    ).scalar_one_or_none()
    if vehiculo is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Vehículo no encontrado.",
        )

    if not files:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Debe adjuntar al menos una fotografía de inspección previa.",
        )
    if len(files) > _MAX_ONBOARDING_FILES_PER_REQUEST:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                f"Máximo {_MAX_ONBOARDING_FILES_PER_REQUEST} fotografías por envío "
                "de inspección previa."
            ),
        )

    parsed_angles = _parse_onboarding_angles(angulos, len(files))
    preexisting_items = _parse_preexisting_pieces(danos_preexistentes_piezas)
    clean_observaciones = observaciones_alta.strip() if observaciones_alta else None
    clean_observaciones = clean_observaciones or None

    now_utc = datetime.now(UTC)
    created_photos: list[FotoInspeccionPrevia] = []

    for idx, upload in enumerate(files):
        safe_name = _sanitize_filename(upload.filename, idx + 1)
        try:
            raw_bytes = await upload.read(forensics.max_upload_size_bytes + 1)
        finally:
            await upload.close()

        if len(raw_bytes) > forensics.max_upload_size_bytes:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=(
                    f"El archivo '{safe_name}' excede el máximo permitido de "
                    f"{forensics.max_upload_size_bytes} bytes."
                ),
            )

        try:
            forensic_result = await forensics.process_image_async(
                raw_bytes,
                claim_report_date=now_utc,
            )
        except PayloadTooLargeError as exc:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=str(exc),
            ) from exc
        except ForensicsError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=str(exc),
            ) from exc

        photo_id = uuid4()
        webp_key = build_onboarding_webp_object_key(
            current_user.tenant_id,
            vehiculo.id,
            photo_id,
        )
        try:
            stored_webp = await storage.put_webp(
                webp_key,
                forensic_result.webp_bytes,
                content_type="image/webp",
                metadata={
                    "vehiculo_id": str(vehiculo.id),
                    "foto_previa_id": str(photo_id),
                    "angulo": parsed_angles[idx].value,
                    "filename": safe_name,
                },
                server_timestamp_utc=forensic_result.server_timestamp_utc,
            )
        except StorageError as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="No se pudo almacenar la fotografía de inspección previa.",
            ) from exc

        foto = FotoInspeccionPrevia(
            id=photo_id,
            tenant_id=current_user.tenant_id,
            vehiculo_id=vehiculo.id,
            angulo=parsed_angles[idx].value,
            storage_key_webp=stored_webp.storage_key,
            sha256_hash=stored_webp.sha256,
            observaciones_alta=clean_observaciones,
            danos_preexistentes_json=preexisting_items,
            tomada_en=forensic_result.exif_fecha_captura or now_utc,
        )
        db.add(foto)
        created_photos.append(foto)

    await db.flush()

    request_id = getattr(request.state, "request_id", None)
    ip_origen = request.client.host if request.client else None
    db.add(
        AuditLog(
            id=uuid4(),
            tenant_id=current_user.tenant_id,
            user_id=current_user.id,
            siniestro_id=None,
            entidad="vehiculos",
            entidad_id=str(vehiculo.id),
            accion="VEHICLE_ONBOARDING_PHOTOS_UPLOADED",
            motivo=clean_observaciones or "Carga de fotografías de inspección previa.",
            valores_anteriores_json=None,
            valores_nuevos_json={
                "vehiculo_id": str(vehiculo.id),
                "patente": vehiculo.patente,
                "uploaded_count": len(created_photos),
                "angulos": [foto.angulo for foto in created_photos],
                "danos_preexistentes_count": len(preexisting_items),
            },
            request_id=request_id,
            ip_origen=ip_origen,
        )
    )
    await db.flush()

    return OnboardingPhotoUploadResponse(
        vehiculo_id=vehiculo.id,
        uploaded_count=len(created_photos),
        fotos=[_onboarding_photo_to_response(foto) for foto in created_photos],
    )


@router.get("/{vehicle_id}/onboarding-photos/{photo_id}/image")
async def get_vehicle_onboarding_photo_image(
    vehicle_id: UUID,
    photo_id: UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db_session),
    storage: StorageAdapter = Depends(get_storage_adapter),
) -> Response:
    """Sirve la fotografía WebP de inspección previa de póliza con validación SHA-256."""
    foto = (
        await db.execute(
            select(FotoInspeccionPrevia).where(
                FotoInspeccionPrevia.id == photo_id,
                FotoInspeccionPrevia.vehiculo_id == vehicle_id,
                FotoInspeccionPrevia.tenant_id == current_user.tenant_id,
            )
        )
    ).scalar_one_or_none()
    if foto is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Fotografía de inspección previa no encontrada.",
        )

    try:
        retrieved = await storage.get_by_storage_key(
            foto.storage_key_webp,
            expected_sha256=foto.sha256_hash,
        )
    except StorageObjectNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Archivo de inspección previa no encontrado en el almacenamiento.",
        ) from exc
    except StorageError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Error al recuperar la fotografía de inspección previa.",
        ) from exc

    return Response(
        content=retrieved.data,
        media_type=retrieved.content_type,
        headers={
            "Cache-Control": "private, max-age=300",
            "ETag": f'"{retrieved.sha256}"',
            "X-Evidence-SHA256": retrieved.sha256,
        },
    )
