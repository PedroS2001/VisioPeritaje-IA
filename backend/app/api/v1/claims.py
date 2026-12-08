"""Endpoints de consulta y listado de siniestros protegidos por JWT, RBAC y RLS."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.security import get_current_user, get_tenant_db_session
from app.models.claim import Siniestro
from app.models.enums import SiniestroEstado, UserRole
from app.models.identity import User
from app.models.policy import Vehiculo
from app.schemas.claim import ClaimListResponse, ClaimSummaryResponse

router = APIRouter(prefix="/claims", tags=["claims"])


@router.get("", response_model=ClaimListResponse)
async def list_claims(
    estado: SiniestroEstado | None = None,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db_session),
) -> ClaimListResponse:
    """Lista los siniestros visibles del tenant con aislamiento RBAC para talleres."""
    stmt = (
        select(Siniestro)
        .options(
            selectinload(Siniestro.vehiculo).selectinload(Vehiculo.poliza),
            selectinload(Siniestro.presupuestos),
            selectinload(Siniestro.liquidacion_oficial),
        )
        .order_by(Siniestro.numero_siniestro.asc())
    )
    if current_user.rol == UserRole.TALLER.value:
        stmt = stmt.where(Siniestro.creado_por_user_id == current_user.id)
    if estado is not None:
        stmt = stmt.where(Siniestro.estado == estado.value)

    siniestros = (await db.execute(stmt)).scalars().all()
    now = datetime.now(UTC)
    items: list[ClaimSummaryResponse] = []
    for siniestro in siniestros:
        vehiculo = siniestro.vehiculo
        poliza = vehiculo.poliza
        latest_presup = (
            max(siniestro.presupuestos, key=lambda p: p.created_at)
            if siniestro.presupuestos
            else None
        )
        liquidacion = siniestro.liquidacion_oficial
        vehiculo_parts = [vehiculo.marca, vehiculo.modelo]
        if vehiculo.version:
            vehiculo_parts.append(vehiculo.version)
        vehiculo_parts.append(str(vehiculo.anio))

        items.append(
            ClaimSummaryResponse(
                id=siniestro.id,
                numero_siniestro=siniestro.numero_siniestro,
                estado=SiniestroEstado(siniestro.estado),
                fecha_ocurrencia=siniestro.fecha_ocurrencia,
                fecha_denuncia=siniestro.fecha_denuncia,
                sla_vencimiento_art56=siniestro.sla_vencimiento_art56,
                sla_dias_restantes=(siniestro.sla_vencimiento_art56 - now).days,
                patente=vehiculo.patente,
                vehiculo_descripcion=" ".join(vehiculo_parts),
                numero_poliza=poliza.numero_poliza,
                suma_asegurada=poliza.suma_asegurada,
                valor_franquicia=poliza.valor_franquicia,
                reserva_economica_acid=siniestro.reserva_economica_acid,
                total_presupuestado=(
                    latest_presup.total_presupuestado if latest_presup is not None else None
                ),
                total_baremo_cesvi=(
                    liquidacion.total_baremo_cesvi if liquidacion is not None else None
                ),
                monto_a_indemnizar_neto=(
                    liquidacion.monto_a_indemnizar_neto if liquidacion is not None else None
                ),
                flag_sospecha_fraude=siniestro.flag_sospecha_fraude,
                flag_destruccion_total=siniestro.flag_destruccion_total,
                flag_alerta_exif=siniestro.flag_alerta_exif,
                twin_claim_id=siniestro.twin_claim_id,
            )
        )

    return ClaimListResponse(items=items, total=len(items))
