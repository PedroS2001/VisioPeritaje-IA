"""Endpoints administrativos multi-tenant para Baremo CESVI (Excel), Catálogo OEM y Usuarios."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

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
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import get_tenant_db_session, hash_password, require_roles
from app.models.catalog import BaremoCesvi, CatalogoRepuestosVin
from app.models.enums import PieceCode, UserRole
from app.models.identity import User
from app.models.settlement import AuditLog
from app.schemas.admin import (
    AdminUserCreateRequest,
    AdminUserListResponse,
    AdminUserResponse,
    AdminUserUpdateRequest,
    BaremoBulkTariffUpdateRequest,
    BaremoBulkTariffUpdateResponse,
    BaremoExcelImportResponse,
    BaremoRuleCreateRequest,
    BaremoRuleListResponse,
    BaremoRuleResponse,
    BaremoRuleUpdateRequest,
    OemPartCreateRequest,
    OemPartListResponse,
    OemPartResponse,
    OemPartUpdateRequest,
)
from app.services.baremo_excel import (
    MAX_BAREMO_EXCEL_BYTES,
    BaremoExcelValidationError,
    generate_baremo_template_xlsx,
    parse_baremo_excel_bytes,
)

router = APIRouter(prefix="/admin", tags=["admin"])


def _json_safe_dict(payload: dict[str, Any] | None) -> dict[str, Any] | None:
    if payload is None:
        return None
    sanitized: dict[str, Any] = {}
    for key, value in payload.items():
        if isinstance(value, Decimal):
            sanitized[key] = str(value)
        elif isinstance(value, UUID):
            sanitized[key] = str(value)
        else:
            sanitized[key] = value
    return sanitized


def _record_audit_log(
    db: AsyncSession,
    *,
    current_user: User,
    request: Request,
    entidad: str,
    entidad_id: str,
    accion: str,
    motivo: str | None = None,
    valores_anteriores: dict[str, Any] | None = None,
    valores_nuevos: dict[str, Any] | None = None,
) -> None:
    request_id = getattr(request.state, "request_id", None)
    client_ip = request.client.host if request.client else None
    db.add(
        AuditLog(
            tenant_id=current_user.tenant_id,
            user_id=current_user.id,
            siniestro_id=None,
            entidad=entidad[:80],
            entidad_id=entidad_id[:64],
            accion=accion[:80],
            motivo=motivo,
            valores_anteriores_json=_json_safe_dict(valores_anteriores),
            valores_nuevos_json=_json_safe_dict(valores_nuevos),
            request_id=request_id,
            ip_origen=client_ip,
        )
    )


def _baremo_snapshot(rule: BaremoCesvi) -> dict[str, Any]:
    return {
        "codigo_pieza": rule.codigo_pieza,
        "severidad_dano": rule.severidad_dano,
        "accion_oficial": rule.accion_oficial,
        "horas_chapa_baremo": str(rule.horas_chapa_baremo),
        "panos_pintura_baremo": str(rule.panos_pintura_baremo),
        "tarifa_hora_chapa_ars": str(rule.tarifa_hora_chapa_ars),
        "tarifa_pano_pintura_ars": str(rule.tarifa_pano_pintura_ars),
        "version_baremo": rule.version_baremo,
        "vigente": rule.vigente,
    }


def _oem_snapshot(part: CatalogoRepuestosVin) -> dict[str, Any]:
    return {
        "vin_prefijo_wmi_vds": part.vin_prefijo_wmi_vds,
        "marca": part.marca,
        "modelo": part.modelo,
        "anio": part.anio,
        "codigo_pieza": part.codigo_pieza,
        "numero_parte_oem": part.numero_parte_oem,
        "descripcion_oem": part.descripcion_oem,
        "precio_lista_oem_ars": str(part.precio_lista_oem_ars),
        "disponibilidad_stock": part.disponibilidad_stock,
    }


def _user_snapshot(user: User) -> dict[str, Any]:
    return {
        "email": user.email,
        "nombre_completo": user.nombre_completo,
        "rol": user.rol,
        "taller_codigo": user.taller_codigo,
        "activo": user.activo,
    }


# ---------------------------------------------------------------------------
# Baremo CESVI + Importación/Plantilla Excel
# ---------------------------------------------------------------------------


@router.get("/baremo", response_model=BaremoRuleListResponse)
async def list_baremo_rules(
    version_baremo: str | None = Query(default=None, max_length=32),
    only_vigente: bool = Query(default=True),
    codigo_pieza: PieceCode | None = Query(default=None),
    current_user: User = Depends(
        require_roles(UserRole.PERITO_AUDITOR, UserRole.GERENTE_ANTIFRAUDE)
    ),
    db: AsyncSession = Depends(get_tenant_db_session),
) -> BaremoRuleListResponse:
    """Lista reglas del baremo CESVI dentro del tenant autenticado."""
    stmt = select(BaremoCesvi).where(BaremoCesvi.tenant_id == current_user.tenant_id)
    if only_vigente:
        stmt = stmt.where(BaremoCesvi.vigente.is_(True))
    if version_baremo:
        stmt = stmt.where(BaremoCesvi.version_baremo == version_baremo.strip())
    if codigo_pieza is not None:
        stmt = stmt.where(BaremoCesvi.codigo_pieza == codigo_pieza.value)

    stmt = stmt.order_by(
        BaremoCesvi.vigente.desc(),
        BaremoCesvi.version_baremo.desc(),
        BaremoCesvi.codigo_pieza.asc(),
        BaremoCesvi.severidad_dano.asc(),
    )
    rows = (await db.execute(stmt)).scalars().all()

    versions_rows = (
        await db.execute(
            select(BaremoCesvi.version_baremo, BaremoCesvi.vigente)
            .where(BaremoCesvi.tenant_id == current_user.tenant_id)
            .order_by(BaremoCesvi.vigente.desc(), BaremoCesvi.version_baremo.desc())
        )
    ).all()
    versions: list[str] = []
    seen_versions: set[str] = set()
    active_version: str | None = None
    for ver, is_vig in versions_rows:
        if ver not in seen_versions:
            seen_versions.add(ver)
            versions.append(ver)
        if is_vig and active_version is None:
            active_version = ver

    return BaremoRuleListResponse(
        items=[BaremoRuleResponse.model_validate(row) for row in rows],
        total=len(rows),
        versions=versions,
        active_version=active_version,
    )


@router.get("/baremo/template-xlsx")
async def download_baremo_template_xlsx(
    current_user: User = Depends(
        require_roles(UserRole.PERITO_AUDITOR, UserRole.GERENTE_ANTIFRAUDE)
    ),
    db: AsyncSession = Depends(get_tenant_db_session),
) -> Response:
    """Descarga un libro Excel (.xlsx) oficial pre-cargado con el baremo CESVI vigente."""
    rows = (
        (
            await db.execute(
                select(BaremoCesvi)
                .where(
                    BaremoCesvi.tenant_id == current_user.tenant_id,
                    BaremoCesvi.vigente.is_(True),
                )
                .order_by(BaremoCesvi.codigo_pieza.asc(), BaremoCesvi.severidad_dano.asc())
            )
        )
        .scalars()
        .all()
    )
    xlsx_bytes = generate_baremo_template_xlsx(rows)
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": 'attachment; filename="baremo_cesvi_oficial.xlsx"',
            "Cache-Control": "no-store",
        },
    )


@router.post("/baremo/import-excel", response_model=BaremoExcelImportResponse)
async def import_baremo_excel(
    request: Request,
    file: UploadFile = File(...),
    version_baremo: str | None = Form(default=None),
    replace_active_version: bool = Form(default=True),
    current_user: User = Depends(require_roles(UserRole.GERENTE_ANTIFRAUDE)),
    db: AsyncSession = Depends(get_tenant_db_session),
) -> BaremoExcelImportResponse:
    """Importa un Excel oficial (.xlsx) de baremo CESVI exclusivo para GERENTE_ANTIFRAUDE."""
    raw_bytes = await file.read(MAX_BAREMO_EXCEL_BYTES + 1)
    if len(raw_bytes) > MAX_BAREMO_EXCEL_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="El archivo Excel excede el límite máximo permitido de 5 MB.",
        )

    try:
        parsed_rows = parse_baremo_excel_bytes(raw_bytes, override_version=version_baremo)
    except BaremoExcelValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "message": exc.message,
                "errors": [err.model_dump() for err in exc.errors],
            },
        ) from exc

    target_versions = sorted({row.version_baremo for row in parsed_rows})
    primary_version = target_versions[0]
    imported_keys = {
        (row.codigo_pieza.value, row.severidad_dano.value, row.version_baremo)
        for row in parsed_rows
    }

    deactivated_previous_count = 0
    if replace_active_version:
        previous_active_rows = (
            (
                await db.execute(
                    select(BaremoCesvi).where(
                        BaremoCesvi.tenant_id == current_user.tenant_id,
                        BaremoCesvi.vigente.is_(True),
                    )
                )
            )
            .scalars()
            .all()
        )
        for prev_rule in previous_active_rows:
            prev_key = (
                prev_rule.codigo_pieza,
                prev_rule.severidad_dano,
                prev_rule.version_baremo,
            )
            if prev_key not in imported_keys:
                prev_rule.vigente = False
                deactivated_previous_count += 1

    existing_target_rows = (
        (
            await db.execute(
                select(BaremoCesvi).where(
                    BaremoCesvi.tenant_id == current_user.tenant_id,
                    BaremoCesvi.version_baremo.in_(target_versions),
                )
            )
        )
        .scalars()
        .all()
    )
    existing_by_key = {
        (rule.codigo_pieza, rule.severidad_dano, rule.version_baremo): rule
        for rule in existing_target_rows
    }

    inserted_count = 0
    updated_count = 0
    for row in parsed_rows:
        key = (row.codigo_pieza.value, row.severidad_dano.value, row.version_baremo)
        existing = existing_by_key.get(key)
        if existing is not None:
            existing.accion_oficial = row.accion_oficial.value
            existing.horas_chapa_baremo = row.horas_chapa_baremo
            existing.panos_pintura_baremo = row.panos_pintura_baremo
            existing.tarifa_hora_chapa_ars = row.tarifa_hora_chapa_ars
            existing.tarifa_pano_pintura_ars = row.tarifa_pano_pintura_ars
            existing.vigente = True
            updated_count += 1
        else:
            new_rule = BaremoCesvi(
                tenant_id=current_user.tenant_id,
                codigo_pieza=row.codigo_pieza.value,
                severidad_dano=row.severidad_dano.value,
                accion_oficial=row.accion_oficial.value,
                horas_chapa_baremo=row.horas_chapa_baremo,
                panos_pintura_baremo=row.panos_pintura_baremo,
                tarifa_hora_chapa_ars=row.tarifa_hora_chapa_ars,
                tarifa_pano_pintura_ars=row.tarifa_pano_pintura_ars,
                version_baremo=row.version_baremo,
                vigente=True,
            )
            db.add(new_rule)
            inserted_count += 1

    clean_filename = (file.filename or "baremo_cesvi.xlsx").strip()[:160]
    _record_audit_log(
        db,
        current_user=current_user,
        request=request,
        entidad="baremo_cesvi",
        entidad_id=primary_version,
        accion="BAREMO_EXCEL_IMPORTED",
        motivo=f"Importación oficial Excel CESVI ({clean_filename})",
        valores_nuevos={
            "filename": clean_filename,
            "version_baremo": primary_version,
            "total_rows_processed": len(parsed_rows),
            "inserted_count": inserted_count,
            "updated_count": updated_count,
            "deactivated_previous_count": deactivated_previous_count,
            "replace_active_version": replace_active_version,
        },
    )

    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Conflicto de integridad al persistir el baremo importado desde Excel.",
        ) from exc

    return BaremoExcelImportResponse(
        version_baremo=primary_version,
        filename=clean_filename,
        total_rows_processed=len(parsed_rows),
        inserted_count=inserted_count,
        updated_count=updated_count,
        deactivated_previous_count=deactivated_previous_count,
        replace_active_version=replace_active_version,
        imported_at=datetime.now(UTC),
    )


@router.post(
    "/baremo",
    response_model=BaremoRuleResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_baremo_rule(
    payload: BaremoRuleCreateRequest,
    request: Request,
    current_user: User = Depends(require_roles(UserRole.GERENTE_ANTIFRAUDE)),
    db: AsyncSession = Depends(get_tenant_db_session),
) -> BaremoRuleResponse:
    """Crea una regla individual de baremo CESVI con trazabilidad en AuditLog."""
    rule = BaremoCesvi(
        tenant_id=current_user.tenant_id,
        codigo_pieza=payload.codigo_pieza.value,
        severidad_dano=payload.severidad_dano.value,
        accion_oficial=payload.accion_oficial.value,
        horas_chapa_baremo=payload.horas_chapa_baremo,
        panos_pintura_baremo=payload.panos_pintura_baremo,
        tarifa_hora_chapa_ars=payload.tarifa_hora_chapa_ars,
        tarifa_pano_pintura_ars=payload.tarifa_pano_pintura_ars,
        version_baremo=payload.version_baremo,
        vigente=payload.vigente,
    )
    db.add(rule)
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Ya existe una regla CESVI para esa pieza, severidad y versión en este tenant."
            ),
        ) from exc

    _record_audit_log(
        db,
        current_user=current_user,
        request=request,
        entidad="baremo_cesvi",
        entidad_id=str(rule.id),
        accion="BAREMO_RULE_CREATED",
        motivo=payload.motivo or "Alta manual de regla baremo CESVI",
        valores_nuevos=_baremo_snapshot(rule),
    )
    await db.commit()
    await db.refresh(rule)
    return BaremoRuleResponse.model_validate(rule)


@router.patch("/baremo/{rule_id}", response_model=BaremoRuleResponse)
async def update_baremo_rule(
    rule_id: UUID,
    payload: BaremoRuleUpdateRequest,
    request: Request,
    current_user: User = Depends(require_roles(UserRole.GERENTE_ANTIFRAUDE)),
    db: AsyncSession = Depends(get_tenant_db_session),
) -> BaremoRuleResponse:
    """Actualiza parámetros técnicos o tarifas ARS de una regla CESVI existente."""
    rule = (
        await db.execute(
            select(BaremoCesvi).where(
                BaremoCesvi.id == rule_id,
                BaremoCesvi.tenant_id == current_user.tenant_id,
            )
        )
    ).scalar_one_or_none()
    if rule is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Regla CESVI no encontrada en el tenant actual.",
        )

    before = _baremo_snapshot(rule)
    if payload.accion_oficial is not None:
        rule.accion_oficial = payload.accion_oficial.value
    if payload.horas_chapa_baremo is not None:
        rule.horas_chapa_baremo = payload.horas_chapa_baremo
    if payload.panos_pintura_baremo is not None:
        rule.panos_pintura_baremo = payload.panos_pintura_baremo
    if payload.tarifa_hora_chapa_ars is not None:
        rule.tarifa_hora_chapa_ars = payload.tarifa_hora_chapa_ars
    if payload.tarifa_pano_pintura_ars is not None:
        rule.tarifa_pano_pintura_ars = payload.tarifa_pano_pintura_ars
    if payload.vigente is not None:
        rule.vigente = payload.vigente

    _record_audit_log(
        db,
        current_user=current_user,
        request=request,
        entidad="baremo_cesvi",
        entidad_id=str(rule.id),
        accion="BAREMO_RULE_UPDATED",
        motivo=payload.motivo or "Actualización de regla baremo CESVI",
        valores_anteriores=before,
        valores_nuevos=_baremo_snapshot(rule),
    )
    await db.commit()
    await db.refresh(rule)
    return BaremoRuleResponse.model_validate(rule)


@router.post("/baremo/bulk-tariffs", response_model=BaremoBulkTariffUpdateResponse)
async def bulk_update_baremo_tariffs(
    payload: BaremoBulkTariffUpdateRequest,
    request: Request,
    current_user: User = Depends(require_roles(UserRole.GERENTE_ANTIFRAUDE)),
    db: AsyncSession = Depends(get_tenant_db_session),
) -> BaremoBulkTariffUpdateResponse:
    """Actualiza masivamente el valor hora chapa y/o paño pintura en reglas CESVI vigentes."""
    stmt = select(BaremoCesvi).where(
        BaremoCesvi.tenant_id == current_user.tenant_id,
        BaremoCesvi.vigente.is_(True),
    )
    if payload.version_baremo:
        stmt = stmt.where(BaremoCesvi.version_baremo == payload.version_baremo)

    rules = (await db.execute(stmt)).scalars().all()
    if not rules:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No se encontraron reglas CESVI vigentes para actualizar.",
        )

    for rule in rules:
        if payload.tarifa_hora_chapa_ars is not None:
            rule.tarifa_hora_chapa_ars = payload.tarifa_hora_chapa_ars
        if payload.tarifa_pano_pintura_ars is not None:
            rule.tarifa_pano_pintura_ars = payload.tarifa_pano_pintura_ars

    _record_audit_log(
        db,
        current_user=current_user,
        request=request,
        entidad="baremo_cesvi",
        entidad_id=payload.version_baremo or "ALL_VIGENTE",
        accion="BAREMO_BULK_TARIFFS_UPDATED",
        motivo=payload.motivo,
        valores_nuevos={
            "updated_count": len(rules),
            "version_baremo": payload.version_baremo,
            "tarifa_hora_chapa_ars": (
                str(payload.tarifa_hora_chapa_ars)
                if payload.tarifa_hora_chapa_ars is not None
                else None
            ),
            "tarifa_pano_pintura_ars": (
                str(payload.tarifa_pano_pintura_ars)
                if payload.tarifa_pano_pintura_ars is not None
                else None
            ),
        },
    )
    await db.commit()

    return BaremoBulkTariffUpdateResponse(
        updated_count=len(rules),
        version_baremo=payload.version_baremo,
        tarifa_hora_chapa_ars=payload.tarifa_hora_chapa_ars,
        tarifa_pano_pintura_ars=payload.tarifa_pano_pintura_ars,
        updated_at=datetime.now(UTC),
    )


# ---------------------------------------------------------------------------
# Catálogo OEM por VIN (WMI + VDS)
# ---------------------------------------------------------------------------


@router.get("/oem-parts", response_model=OemPartListResponse)
async def list_oem_parts(
    q: str | None = Query(default=None, max_length=120),
    vin_prefijo: str | None = Query(default=None, max_length=8),
    codigo_pieza: PieceCode | None = Query(default=None),
    current_user: User = Depends(
        require_roles(UserRole.PERITO_AUDITOR, UserRole.GERENTE_ANTIFRAUDE)
    ),
    db: AsyncSession = Depends(get_tenant_db_session),
) -> OemPartListResponse:
    """Lista repuestos OEM indexados por prefijo VIN dentro del tenant."""
    stmt = select(CatalogoRepuestosVin).where(
        CatalogoRepuestosVin.tenant_id == current_user.tenant_id
    )
    if vin_prefijo:
        stmt = stmt.where(
            CatalogoRepuestosVin.vin_prefijo_wmi_vds == vin_prefijo.strip().upper()
        )
    if codigo_pieza is not None:
        stmt = stmt.where(CatalogoRepuestosVin.codigo_pieza == codigo_pieza.value)
    if q and q.strip():
        like_term = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                CatalogoRepuestosVin.vin_prefijo_wmi_vds.ilike(like_term),
                CatalogoRepuestosVin.marca.ilike(like_term),
                CatalogoRepuestosVin.modelo.ilike(like_term),
                CatalogoRepuestosVin.numero_parte_oem.ilike(like_term),
                CatalogoRepuestosVin.descripcion_oem.ilike(like_term),
            )
        )

    stmt = stmt.order_by(
        CatalogoRepuestosVin.marca.asc(),
        CatalogoRepuestosVin.modelo.asc(),
        CatalogoRepuestosVin.vin_prefijo_wmi_vds.asc(),
        CatalogoRepuestosVin.codigo_pieza.asc(),
    )
    rows = (await db.execute(stmt)).scalars().all()
    return OemPartListResponse(
        items=[OemPartResponse.model_validate(row) for row in rows],
        total=len(rows),
    )


@router.post(
    "/oem-parts",
    response_model=OemPartResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_oem_part(
    payload: OemPartCreateRequest,
    request: Request,
    current_user: User = Depends(require_roles(UserRole.GERENTE_ANTIFRAUDE)),
    db: AsyncSession = Depends(get_tenant_db_session),
) -> OemPartResponse:
    """Da de alta un repuesto oficial OEM por prefijo VIN con registro en AuditLog."""
    part = CatalogoRepuestosVin(
        tenant_id=current_user.tenant_id,
        vin_prefijo_wmi_vds=payload.vin_prefijo_wmi_vds,
        marca=payload.marca,
        modelo=payload.modelo,
        anio=payload.anio,
        codigo_pieza=payload.codigo_pieza.value,
        numero_parte_oem=payload.numero_parte_oem,
        descripcion_oem=payload.descripcion_oem,
        precio_lista_oem_ars=payload.precio_lista_oem_ars,
        disponibilidad_stock=payload.disponibilidad_stock,
    )
    db.add(part)
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Ya existe un repuesto OEM para ese prefijo VIN y código de pieza.",
        ) from exc

    _record_audit_log(
        db,
        current_user=current_user,
        request=request,
        entidad="catalogo_repuestos_vin",
        entidad_id=str(part.id),
        accion="OEM_PART_CREATED",
        motivo=payload.motivo or "Alta de repuesto OEM por VIN",
        valores_nuevos=_oem_snapshot(part),
    )
    await db.commit()
    await db.refresh(part)
    return OemPartResponse.model_validate(part)


@router.patch("/oem-parts/{part_id}", response_model=OemPartResponse)
async def update_oem_part(
    part_id: UUID,
    payload: OemPartUpdateRequest,
    request: Request,
    current_user: User = Depends(require_roles(UserRole.GERENTE_ANTIFRAUDE)),
    db: AsyncSession = Depends(get_tenant_db_session),
) -> OemPartResponse:
    """Actualiza precio lista, número de parte o disponibilidad de un repuesto OEM."""
    part = (
        await db.execute(
            select(CatalogoRepuestosVin).where(
                CatalogoRepuestosVin.id == part_id,
                CatalogoRepuestosVin.tenant_id == current_user.tenant_id,
            )
        )
    ).scalar_one_or_none()
    if part is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Repuesto OEM no encontrado en el tenant actual.",
        )

    before = _oem_snapshot(part)
    if payload.marca is not None:
        part.marca = payload.marca
    if payload.modelo is not None:
        part.modelo = payload.modelo
    if payload.anio is not None:
        part.anio = payload.anio
    if payload.numero_parte_oem is not None:
        part.numero_parte_oem = payload.numero_parte_oem
    if payload.descripcion_oem is not None:
        part.descripcion_oem = payload.descripcion_oem
    if payload.precio_lista_oem_ars is not None:
        part.precio_lista_oem_ars = payload.precio_lista_oem_ars
    if payload.disponibilidad_stock is not None:
        part.disponibilidad_stock = payload.disponibilidad_stock

    _record_audit_log(
        db,
        current_user=current_user,
        request=request,
        entidad="catalogo_repuestos_vin",
        entidad_id=str(part.id),
        accion="OEM_PART_UPDATED",
        motivo=payload.motivo or "Actualización de repuesto OEM por VIN",
        valores_anteriores=before,
        valores_nuevos=_oem_snapshot(part),
    )
    await db.commit()
    await db.refresh(part)
    return OemPartResponse.model_validate(part)


# ---------------------------------------------------------------------------
# ABM Usuarios del Tenant (Exclusivo GERENTE_ANTIFRAUDE)
# ---------------------------------------------------------------------------


@router.get("/users", response_model=AdminUserListResponse)
async def list_admin_users(
    current_user: User = Depends(require_roles(UserRole.GERENTE_ANTIFRAUDE)),
    db: AsyncSession = Depends(get_tenant_db_session),
) -> AdminUserListResponse:
    """Lista los usuarios del tenant actual sin exponer credenciales."""
    users = (
        (
            await db.execute(
                select(User)
                .where(User.tenant_id == current_user.tenant_id)
                .order_by(User.activo.desc(), User.rol.asc(), User.nombre_completo.asc())
            )
        )
        .scalars()
        .all()
    )
    return AdminUserListResponse(
        items=[AdminUserResponse.model_validate(user) for user in users],
        total=len(users),
    )


@router.post(
    "/users",
    response_model=AdminUserResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_admin_user(
    payload: AdminUserCreateRequest,
    request: Request,
    current_user: User = Depends(require_roles(UserRole.GERENTE_ANTIFRAUDE)),
    db: AsyncSession = Depends(get_tenant_db_session),
) -> AdminUserResponse:
    """Crea un usuario con hash Argon2id dentro del tenant y registra AuditLog sin claves."""
    user = User(
        tenant_id=current_user.tenant_id,
        email=payload.email,
        password_hash=hash_password(payload.password),
        nombre_completo=payload.nombre_completo,
        rol=payload.rol.value,
        taller_codigo=payload.taller_codigo,
        activo=payload.activo,
    )
    db.add(user)
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Ya existe un usuario registrado con ese correo electrónico.",
        ) from exc

    _record_audit_log(
        db,
        current_user=current_user,
        request=request,
        entidad="users",
        entidad_id=str(user.id),
        accion="USER_CREATED",
        motivo=f"Alta de usuario {user.rol}",
        valores_nuevos=_user_snapshot(user),
    )
    await db.commit()
    await db.refresh(user)
    return AdminUserResponse.model_validate(user)


@router.patch("/users/{user_id}", response_model=AdminUserResponse)
async def update_admin_user(
    user_id: UUID,
    payload: AdminUserUpdateRequest,
    request: Request,
    current_user: User = Depends(require_roles(UserRole.GERENTE_ANTIFRAUDE)),
    db: AsyncSession = Depends(get_tenant_db_session),
) -> AdminUserResponse:
    """Edita rol, estado activo o resetea contraseña de un usuario del tenant."""
    user = (
        await db.execute(
            select(User).where(
                User.id == user_id,
                User.tenant_id == current_user.tenant_id,
            )
        )
    ).scalar_one_or_none()
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Usuario no encontrado en el tenant actual.",
        )

    if user.id == current_user.id:
        if payload.activo is False:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="No puede desactivar su propio usuario mientras tiene sesión activa.",
            )
        if payload.rol is not None and payload.rol != UserRole.GERENTE_ANTIFRAUDE:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="No puede degradar su propio rol de Gerente Antifraude.",
            )

    effective_role = payload.rol if payload.rol is not None else UserRole(user.rol)
    if "taller_codigo" in payload.model_fields_set:
        candidate_taller = payload.taller_codigo
    else:
        candidate_taller = user.taller_codigo

    if effective_role == UserRole.TALLER:
        if not candidate_taller:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Los usuarios con rol TALLER requieren taller_codigo obligatorio.",
            )
        resolved_taller: str | None = candidate_taller.strip().upper()
    else:
        resolved_taller = None

    before = _user_snapshot(user)
    if payload.nombre_completo is not None:
        user.nombre_completo = payload.nombre_completo
    user.rol = effective_role.value
    user.taller_codigo = resolved_taller
    if payload.activo is not None:
        user.activo = payload.activo

    password_reset = False
    if payload.password is not None:
        user.password_hash = hash_password(payload.password)
        password_reset = True

    after = _user_snapshot(user)
    if password_reset:
        after["password_reset"] = True

    _record_audit_log(
        db,
        current_user=current_user,
        request=request,
        entidad="users",
        entidad_id=str(user.id),
        accion="USER_UPDATED",
        motivo=payload.motivo or "Actualización administrativa de usuario",
        valores_anteriores=before,
        valores_nuevos=after,
    )
    await db.commit()
    await db.refresh(user)
    return AdminUserResponse.model_validate(user)
