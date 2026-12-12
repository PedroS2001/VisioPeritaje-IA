"""Endpoints de consulta y alta de vehículos asegurados, póliza vigente y catálogo OEM."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.security import get_current_user, get_tenant_db_session, require_roles
from app.models.catalog import CatalogoRepuestosVin
from app.models.enums import FranquiciaTipo, PieceCode, PolizaEstado, UserRole
from app.models.identity import User
from app.models.policy import Poliza, Vehiculo
from app.schemas.claim import ClaimPolicyResponse
from app.schemas.vehicle import (
    VehicleCreateRequest,
    VehicleListResponse,
    VehicleOemSegment,
    VehicleSummaryResponse,
)
from app.schemas.vision import PIECE_DISPLAY_NAMES

router = APIRouter(prefix="/vehicles", tags=["vehicles"])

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


def _vehicle_to_response(
    vehiculo: Vehiculo,
    *,
    siniestros_count: int,
    oem_parts_count: int,
) -> VehicleSummaryResponse:
    """Serializa un Vehiculo junto con su póliza y estado de catálogo OEM."""
    poliza = vehiculo.poliza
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
    current_user: User = Depends(require_roles(UserRole.PERITO_AUDITOR)),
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
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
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
            .options(selectinload(Vehiculo.poliza))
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
