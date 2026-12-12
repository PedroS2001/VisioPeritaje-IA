"""Endpoints de liquidación determinística CESVI, ajustes auditados y sign-off ERP."""

from __future__ import annotations

import logging
from uuid import UUID

from fastapi import APIRouter, Body, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import get_tenant_db_session, require_roles
from app.models.claim import Siniestro
from app.models.enums import UserRole
from app.models.identity import User
from app.models.settlement import AuditLog
from app.schemas.settlement import (
    ClaimAuditLogItemResponse,
    ClaimAuditLogListResponse,
    FraudClearRequest,
    SettlementAdjustRequest,
    SettlementCalculateRequest,
    SettlementResponse,
    SettlementSignOffRequest,
)
from app.services.settlement_engine import (
    adjust_settlement_with_audit,
    calculate_and_persist_settlement,
    clear_fraud_block_with_audit,
    sign_off_settlement_with_erp,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/claims", tags=["settlement"])


def _client_ip(request: Request) -> str | None:
    """Obtiene la IP de origen del cliente si está disponible."""
    return request.client.host if request.client else None


@router.post(
    "/{claim_id}/settlement/calculate",
    response_model=SettlementResponse,
    status_code=status.HTTP_200_OK,
)
async def calculate_claim_settlement(
    request: Request,
    claim_id: UUID,
    payload: SettlementCalculateRequest | None = Body(default=None),
    current_user: User = Depends(
        require_roles(UserRole.PERITO_AUDITOR, UserRole.GERENTE_ANTIFRAUDE)
    ),
    db: AsyncSession = Depends(get_tenant_db_session),
) -> SettlementResponse:
    """Calcula y persiste en ACID la liquidación CESVI/VIN, franquicia y DT 80%."""
    request_id = getattr(request.state, "request_id", None)
    settings = getattr(request.app.state, "settings", None)
    result = await calculate_and_persist_settlement(
        db,
        claim_id=claim_id,
        current_user=current_user,
        request_body=payload,
        settings=settings,
        request_id=request_id,
        ip_origen=_client_ip(request),
    )
    logger.info(
        "Liquidación determinística calculada",
        extra={
            "event": "settlement_calculated",
            "claim_id": str(claim_id),
            "settlement_id": str(result.id),
            "estado_liquidacion": result.estado_liquidacion.value,
            "total_baremo_cesvi": str(result.total_baremo_cesvi),
            "monto_a_indemnizar_neto": str(result.monto_a_indemnizar_neto),
            "es_destruccion_total": result.es_destruccion_total,
            "bloqueada_por_fraude": result.bloqueada_por_fraude,
        },
    )
    return result


@router.patch(
    "/{claim_id}/settlement/adjust",
    response_model=SettlementResponse,
    status_code=status.HTTP_200_OK,
)
async def adjust_claim_settlement(
    request: Request,
    claim_id: UUID,
    payload: SettlementAdjustRequest,
    current_user: User = Depends(
        require_roles(UserRole.PERITO_AUDITOR, UserRole.GERENTE_ANTIFRAUDE)
    ),
    db: AsyncSession = Depends(get_tenant_db_session),
) -> SettlementResponse:
    """Ajusta manualmente horas/paños/repuestos dejando traza inmutable en AuditLog."""
    request_id = getattr(request.state, "request_id", None)
    result = await adjust_settlement_with_audit(
        db,
        claim_id=claim_id,
        current_user=current_user,
        payload=payload,
        request_id=request_id,
        ip_origen=_client_ip(request),
    )
    logger.info(
        "Ajuste manual de liquidación registrado",
        extra={
            "event": "settlement_adjusted",
            "claim_id": str(claim_id),
            "settlement_id": str(result.id),
            "audit_log_id": str(result.audit_log_id) if result.audit_log_id else None,
            "total_baremo_cesvi": str(result.total_baremo_cesvi),
            "monto_a_indemnizar_neto": str(result.monto_a_indemnizar_neto),
        },
    )
    return result


@router.post(
    "/{claim_id}/sign-off",
    response_model=SettlementResponse,
    status_code=status.HTTP_200_OK,
)
async def sign_off_claim_settlement(
    request: Request,
    claim_id: UUID,
    payload: SettlementSignOffRequest,
    current_user: User = Depends(
        require_roles(UserRole.PERITO_AUDITOR, UserRole.GERENTE_ANTIFRAUDE)
    ),
    db: AsyncSession = Depends(get_tenant_db_session),
) -> SettlementResponse:
    """Resuelve el Human-in-the-Loop final, genera payload ERP y registra AuditLog."""
    request_id = getattr(request.state, "request_id", None)
    result = await sign_off_settlement_with_erp(
        db,
        claim_id=claim_id,
        current_user=current_user,
        payload=payload,
        request_id=request_id,
        ip_origen=_client_ip(request),
    )
    logger.info(
        "Sign-off de liquidación completado",
        extra={
            "event": "settlement_sign_off",
            "claim_id": str(claim_id),
            "settlement_id": str(result.id),
            "decision": payload.decision.value,
            "estado_siniestro": result.estado_siniestro.value,
            "estado_liquidacion": result.estado_liquidacion.value,
            "audit_log_id": str(result.audit_log_id) if result.audit_log_id else None,
        },
    )
    return result


@router.post(
    "/{claim_id}/fraud/clear",
    response_model=SettlementResponse,
    status_code=status.HTTP_200_OK,
)
async def clear_claim_fraud_block(
    request: Request,
    claim_id: UUID,
    payload: FraudClearRequest,
    current_user: User = Depends(require_roles(UserRole.GERENTE_ANTIFRAUDE)),
    db: AsyncSession = Depends(get_tenant_db_session),
) -> SettlementResponse:
    """Desestima un falso positivo antifraude EXC-03 exclusivamente por GERENTE_ANTIFRAUDE."""
    request_id = getattr(request.state, "request_id", None)
    settings = getattr(request.app.state, "settings", None)
    result = await clear_fraud_block_with_audit(
        db,
        claim_id=claim_id,
        current_user=current_user,
        payload=payload,
        settings=settings,
        request_id=request_id,
        ip_origen=_client_ip(request),
    )
    logger.info(
        "Alerta antifraude EXC-03 desestimada por gerencia antifraude",
        extra={
            "event": "antifraud_false_positive_cleared",
            "claim_id": str(claim_id),
            "settlement_id": str(result.id),
            "estado_siniestro": result.estado_siniestro.value,
            "estado_liquidacion": result.estado_liquidacion.value,
            "bloqueada_por_fraude": result.bloqueada_por_fraude,
            "audit_log_id": str(result.audit_log_id) if result.audit_log_id else None,
        },
    )
    return result


@router.get(
    "/{claim_id}/audit-logs",
    response_model=ClaimAuditLogListResponse,
    status_code=status.HTTP_200_OK,
)
async def list_claim_audit_logs(
    claim_id: UUID,
    current_user: User = Depends(
        require_roles(UserRole.PERITO_AUDITOR, UserRole.GERENTE_ANTIFRAUDE)
    ),
    db: AsyncSession = Depends(get_tenant_db_session),
) -> ClaimAuditLogListResponse:
    """Lista la bitácora AuditLog cronológica de un siniestro dentro del tenant."""
    exists = (
        await db.execute(
            select(Siniestro.id).where(
                Siniestro.id == claim_id,
                Siniestro.tenant_id == current_user.tenant_id,
            )
        )
    ).scalar_one_or_none()
    if exists is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Siniestro no encontrado.",
        )

    rows = (
        await db.execute(
            select(AuditLog, User.email, User.nombre_completo, User.rol)
            .outerjoin(User, AuditLog.user_id == User.id)
            .where(
                AuditLog.tenant_id == current_user.tenant_id,
                AuditLog.siniestro_id == claim_id,
            )
            .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
        )
    ).all()

    items = [
        ClaimAuditLogItemResponse(
            id=audit.id,
            siniestro_id=audit.siniestro_id,
            entidad=audit.entidad,
            entidad_id=audit.entidad_id,
            accion=audit.accion,
            motivo=audit.motivo,
            user_id=audit.user_id,
            user_email=user_email,
            user_nombre=user_nombre,
            user_rol=UserRole(user_rol) if user_rol else None,
            valores_anteriores_json=audit.valores_anteriores_json,
            valores_nuevos_json=audit.valores_nuevos_json,
            request_id=audit.request_id,
            ip_origen=audit.ip_origen,
            created_at=audit.created_at,
        )
        for audit, user_email, user_nombre, user_rol in rows
    ]
    return ClaimAuditLogListResponse(siniestro_id=claim_id, items=items, total=len(items))
