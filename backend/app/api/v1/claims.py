"""Endpoints de siniestros, alta de expedientes e ingesta forense upload-pack."""

from __future__ import annotations

import json
import logging
import re
from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal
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
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import Settings, get_settings
from app.core.rate_limit import enforce_user_rate_limit
from app.core.security import get_current_user, get_tenant_db_session, require_roles
from app.models.ai_assessment import DictamenPericialIA
from app.models.claim import (
    FotoSiniestro,
    ItemPresupuestoTaller,
    PresupuestoTaller,
    Siniestro,
)
from app.models.enums import (
    AnguloFoto,
    LiquidacionEstado,
    PhysicalSeverity,
    PieceCode,
    PolizaEstado,
    SiniestroEstado,
    TechnicalAction,
    UserRole,
    VlmModelTier,
)
from app.models.identity import User
from app.models.policy import Vehiculo
from app.models.settlement import AuditLog
from app.schemas.claim import (
    ClaimAiAssessmentSummaryResponse,
    ClaimAiDetectionResponse,
    ClaimBudgetCreateRequest,
    ClaimBudgetItemResponse,
    ClaimBudgetResponse,
    ClaimCreateRequest,
    ClaimDetailResponse,
    ClaimListResponse,
    ClaimPhotoResponse,
    ClaimPolicyResponse,
    ClaimSettlementSummaryResponse,
    ClaimSummaryResponse,
    ClaimVehicleResponse,
    EvidenceUploadPackResponse,
    OnboardingPhotoResponse,
    ParsedBudgetDraftResponse,
    WorkshopListResponse,
    WorkshopOptionResponse,
)
from app.schemas.vision import AnalyzeDamageRequest, VisionDamageAssessmentResponse
from app.services.budget_ocr import (
    MAX_BUDGET_DOCUMENT_BYTES,
    BudgetDocumentTooLargeError,
    BudgetDocumentValidationError,
    BudgetOcrProviderUnavailableError,
    parse_budget_document,
)
from app.services.forensics import (
    ForensicAnalysisResult,
    ForensicsError,
    ForensicsPipeline,
    PayloadTooLargeError,
    get_forensics_pipeline,
)
from app.services.storage import (
    StorageAdapter,
    StorageError,
    StorageObjectNotFoundError,
    build_raw_object_key,
    build_webp_object_key,
    get_storage_adapter,
)
from app.services.vlm import VLMOrchestrator, get_vlm_orchestrator

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/claims", tags=["claims"])

_MAX_FILES_PER_PACK = 10
_JOB_TTL_SECONDS = 3600
_QUANT_2 = Decimal("0.01")
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]+")


def _sanitize_filename(raw_name: str | None, fallback_index: int) -> str:
    """Extrae basename seguro sin rutas ni caracteres de control (máx. 120 chars)."""
    candidate = (raw_name or "").replace("\\", "/").split("/")[-1]
    cleaned = _CONTROL_CHARS_RE.sub("", candidate).strip()
    if not cleaned:
        return f"archivo_{fallback_index}"
    return cleaned[:120]


def _parse_angles(raw_angles: list[str] | None, file_count: int) -> list[AnguloFoto]:
    """Normaliza ángulos enviados como campos repetidos, CSV o JSON array."""
    if not raw_angles:
        return [AnguloFoto.OTRO] * file_count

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
        return [AnguloFoto.OTRO] * file_count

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


def _photo_to_response(
    foto: FotoSiniestro,
    *,
    mask_internal_alerts: bool = False,
) -> ClaimPhotoResponse:
    """Serializa una entidad FotoSiniestro a su esquema público."""
    return ClaimPhotoResponse(
        id=foto.id,
        angulo=AnguloFoto(foto.angulo),
        image_url=f"/v1/claims/{foto.siniestro_id}/evidence/{foto.id}/image",
        mime_type=foto.mime_type,
        tamano_bytes_raw=foto.tamano_bytes_raw,
        tamano_bytes_webp=foto.tamano_bytes_webp,
        sha256_raw=foto.sha256_raw,
        server_timestamp_utc=foto.server_timestamp_utc,
        varianza_laplaciano=foto.varianza_laplaciano,
        brillo_medio=foto.brillo_medio,
        ela_score=foto.ela_score,
        validacion_forense_ok=foto.validacion_forense_ok,
        alerta_exif=False if mask_internal_alerts else foto.alerta_exif,
        alerta_ela=False if mask_internal_alerts else foto.alerta_ela,
        exif_fecha_captura=foto.exif_fecha_captura,
        exif_lat=foto.exif_lat,
        exif_lon=foto.exif_lon,
        exif_metadata_json=dict(foto.exif_metadata_json or {}),
        pii_rostros_difuminados=foto.pii_rostros_difuminados,
        has_embedding=foto.embedding_siglip_768 is not None,
    )


def _resolve_workshop_attribution(
    siniestro: Siniestro,
    latest_presup: PresupuestoTaller | None,
) -> tuple[str | None, UserRole | None, str | None, str | None]:
    """Resuelve creador y taller de origen para trazabilidad en bandeja y consola."""
    creator = siniestro.creado_por_user
    creado_por_nombre = creator.nombre_completo if creator is not None else None
    creado_por_rol = UserRole(creator.rol) if creator is not None else None
    taller_codigo = creator.taller_codigo if creator is not None else None
    if creator is not None and creator.rol == UserRole.TALLER.value:
        taller_origen_nombre = creator.nombre_completo
    elif latest_presup is not None:
        taller_origen_nombre = latest_presup.taller_nombre
    else:
        taller_origen_nombre = None
    return creado_por_nombre, creado_por_rol, taller_codigo, taller_origen_nombre


def _claim_to_detail_response(
    siniestro: Siniestro,
    now: datetime,
    *,
    fraude_desestimado: bool = False,
    viewer_role: UserRole = UserRole.PERITO_AUDITOR,
) -> ClaimDetailResponse:
    """Construye la respuesta integral de detalle a partir de un Siniestro ya cargado."""
    vehiculo = siniestro.vehiculo
    poliza = vehiculo.poliza
    is_taller = viewer_role == UserRole.TALLER

    fotos_previas = sorted(
        vehiculo.fotos_inspeccion_previa,
        key=lambda item: item.tomada_en,
    )
    fotos_siniestro = sorted(
        siniestro.fotos,
        key=lambda item: item.server_timestamp_utc,
    )
    presupuestos = sorted(
        siniestro.presupuestos,
        key=lambda item: item.created_at,
        reverse=True,
    )
    dictamenes = sorted(
        siniestro.dictamenes_ia,
        key=lambda item: item.created_at,
        reverse=True,
    )
    liq = siniestro.liquidacion_oficial
    is_official_approved = (
        siniestro.estado == SiniestroEstado.LIQUIDADO_OFICIAL.value
        and liq is not None
        and liq.estado == LiquidacionEstado.APROBADA_OFICIAL.value
    )

    visible_estado = (
        SiniestroEstado.PENDIENTE_AUDITORIA_HUMANA
        if is_taller and siniestro.estado == SiniestroEstado.BLOQUEADO_ANTIFRAUDE.value
        else SiniestroEstado(siniestro.estado)
    )
    visible_reserva = (
        siniestro.reserva_economica_acid
        if (not is_taller or is_official_approved)
        else Decimal("0.00")
    )
    visible_liq = (
        ClaimSettlementSummaryResponse(
            id=liq.id,
            dictamen_ia_id=liq.dictamen_ia_id,
            presupuesto_taller_id=liq.presupuesto_taller_id,
            estado=LiquidacionEstado(liq.estado),
            total_presupuesto_taller=liq.total_presupuesto_taller,
            total_baremo_cesvi=liq.total_baremo_cesvi,
            ahorro_sobreprecio_detectado=liq.ahorro_sobreprecio_detectado,
            monto_franquicia_aplicada=liq.monto_franquicia_aplicada,
            monto_a_indemnizar_neto=liq.monto_a_indemnizar_neto,
            suma_asegurada_referencia=liq.suma_asegurada_referencia,
            ratio_destruccion_total_pct=liq.ratio_destruccion_total_pct,
            es_destruccion_total=liq.es_destruccion_total,
            bloqueada_por_fraude=liq.bloqueada_por_fraude,
            desglose_auditoria_json=list(liq.desglose_auditoria_json or []),
            aprobado_por_user_id=liq.aprobado_por_user_id,
            aprobado_en=liq.aprobado_en,
        )
        if liq is not None and (not is_taller or is_official_approved)
        else None
    )

    latest_presup = presupuestos[0] if presupuestos else None
    creado_por_nombre, creado_por_rol, taller_codigo, taller_origen_nombre = (
        _resolve_workshop_attribution(siniestro, latest_presup)
    )

    return ClaimDetailResponse(
        id=siniestro.id,
        numero_siniestro=siniestro.numero_siniestro,
        estado=visible_estado,
        creado_por_user_id=siniestro.creado_por_user_id,
        creado_por_nombre=creado_por_nombre,
        creado_por_rol=creado_por_rol,
        taller_codigo=taller_codigo,
        taller_origen_nombre=taller_origen_nombre,
        fecha_ocurrencia=siniestro.fecha_ocurrencia,
        fecha_denuncia=siniestro.fecha_denuncia,
        sla_vencimiento_art56=siniestro.sla_vencimiento_art56,
        sla_dias_restantes=(siniestro.sla_vencimiento_art56 - now).days,
        relato_denuncia=siniestro.relato_denuncia,
        ubicacion_lat=siniestro.ubicacion_lat,
        ubicacion_lon=siniestro.ubicacion_lon,
        reserva_economica_acid=visible_reserva,
        flag_sospecha_fraude=False if is_taller else siniestro.flag_sospecha_fraude,
        fraude_desestimado=False if is_taller else fraude_desestimado,
        flag_destruccion_total=siniestro.flag_destruccion_total,
        flag_alerta_exif=False if is_taller else siniestro.flag_alerta_exif,
        flag_requiere_fosa_mecanica=siniestro.flag_requiere_fosa_mecanica,
        twin_claim_id=None if is_taller else siniestro.twin_claim_id,
        vehiculo=ClaimVehicleResponse(
            id=vehiculo.id,
            vin=vehiculo.vin,
            patente=vehiculo.patente,
            marca=vehiculo.marca,
            modelo=vehiculo.modelo,
            version=vehiculo.version,
            anio=vehiculo.anio,
            color=vehiculo.color,
        ),
        poliza=ClaimPolicyResponse(
            id=poliza.id,
            numero_poliza=poliza.numero_poliza,
            asegurado_nombre=poliza.asegurado_nombre,
            estado=PolizaEstado(poliza.estado),
            cobertura_tipo=poliza.cobertura_tipo,
            suma_asegurada=poliza.suma_asegurada,
            tipo_franquicia=poliza.tipo_franquicia,
            valor_franquicia=poliza.valor_franquicia,
            vigencia_desde=poliza.vigencia_desde,
            vigencia_hasta=poliza.vigencia_hasta,
        ),
        fotos_inspeccion_previa=[
            OnboardingPhotoResponse(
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
            for foto in fotos_previas
        ],
        fotos=[
            _photo_to_response(foto, mask_internal_alerts=is_taller)
            for foto in fotos_siniestro
        ],
        presupuestos=[
            ClaimBudgetResponse(
                id=presup.id,
                taller_nombre=presup.taller_nombre,
                taller_cuit=presup.taller_cuit,
                numero_presupuesto=presup.numero_presupuesto,
                moneda=presup.moneda,
                total_presupuestado=presup.total_presupuestado,
                observaciones_taller=presup.observaciones_taller,
                created_at=presup.created_at,
                items=[
                    ClaimBudgetItemResponse(
                        id=item.id,
                        codigo_pieza=PieceCode(item.codigo_pieza),
                        descripcion_taller=item.descripcion_taller,
                        accion_cotizada=TechnicalAction(item.accion_cotizada),
                        horas_chapa_cotizadas=item.horas_chapa_cotizadas,
                        panos_pintura_cotizados=item.panos_pintura_cotizados,
                        costo_repuesto_cotizado=item.costo_repuesto_cotizado,
                        costo_mano_obra_cotizado=item.costo_mano_obra_cotizado,
                        subtotal_item_cotizado=item.subtotal_item_cotizado,
                    )
                    for item in presup.items
                ],
            )
            for presup in presupuestos
        ],
        dictamenes_ia=(
            []
            if is_taller
            else [
                ClaimAiAssessmentSummaryResponse(
                    id=dictamen.id,
                    vlm_backend=dictamen.vlm_backend,
                    vlm_model_tier=VlmModelTier(dictamen.vlm_model_tier),
                    vlm_model_name=dictamen.vlm_model_name,
                    latency_ms=dictamen.latency_ms,
                    prompt_tokens=dictamen.prompt_tokens,
                    completion_tokens=dictamen.completion_tokens,
                    total_tokens=dictamen.total_tokens,
                    telemetry_estimated_cost_usd=dictamen.telemetry_estimated_cost_usd,
                    max_cosine_similarity=dictamen.max_cosine_similarity,
                    duplicate_detected=dictamen.duplicate_detected,
                    twin_claim_id=dictamen.twin_claim_id,
                    created_at=dictamen.created_at,
                    detecciones=[
                        ClaimAiDetectionResponse(
                            id=det.id,
                            foto_siniestro_id=det.foto_siniestro_id,
                            codigo_pieza=PieceCode(det.codigo_pieza),
                            display_name=det.display_name,
                            severidad_fisica=PhysicalSeverity(det.severidad_fisica),
                            accion_tecnica_prescrita=TechnicalAction(det.accion_tecnica_prescrita),
                            requiere_reemplazo=det.requiere_reemplazo,
                            bounding_box_normalized=list(det.bounding_box_normalized or []),
                            presente_en_inspeccion_previa=det.presente_en_inspeccion_previa,
                            confianza_perceptual=det.confianza_perceptual,
                            notas_fisicas=det.notas_fisicas,
                        )
                        for det in dictamen.detecciones
                    ],
                )
                for dictamen in dictamenes
            ]
        ),
        liquidacion_oficial=visible_liq,
    )


async def _get_authorized_claim(
    db: AsyncSession,
    claim_id: UUID,
    current_user: User,
    *,
    load_details: bool = False,
) -> Siniestro:
    """Obtiene el siniestro dentro del tenant y aplica control de propiedad para TALLER."""
    stmt = select(Siniestro).where(
        Siniestro.id == claim_id,
        Siniestro.tenant_id == current_user.tenant_id,
    )
    if load_details:
        stmt = stmt.options(
            selectinload(Siniestro.vehiculo).selectinload(Vehiculo.poliza),
            selectinload(Siniestro.vehiculo).selectinload(Vehiculo.fotos_inspeccion_previa),
            selectinload(Siniestro.fotos),
            selectinload(Siniestro.presupuestos).selectinload(PresupuestoTaller.items),
            selectinload(Siniestro.dictamenes_ia).selectinload(DictamenPericialIA.detecciones),
            selectinload(Siniestro.liquidacion_oficial),
            selectinload(Siniestro.creado_por_user),
        )

    siniestro = (await db.execute(stmt)).scalar_one_or_none()
    if siniestro is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Siniestro no encontrado.",
        )

    if (
        current_user.rol == UserRole.TALLER.value
        and siniestro.creado_por_user_id != current_user.id
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="No tiene permisos para acceder a este siniestro.",
        )
    return siniestro


@router.post(
    "/budgets/parse-document",
    response_model=ParsedBudgetDraftResponse,
    status_code=status.HTTP_200_OK,
)
async def parse_budget_document_endpoint(
    request: Request,
    file: UploadFile = File(...),
    current_user: User = Depends(
        require_roles(UserRole.TALLER, UserRole.PERITO_AUDITOR, UserRole.GERENTE_ANTIFRAUDE)
    ),
    _db: AsyncSession = Depends(get_tenant_db_session),
) -> ParsedBudgetDraftResponse:
    """Extrae un borrador estructurado de presupuesto desde PDF o foto con defensa LLM01."""
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    await enforce_user_rate_limit(
        request,
        user_id=current_user.id,
        scope="budget_ocr_user",
        limit=settings.rate_limit_analyze_per_minute,
        window_seconds=60,
    )

    raw_bytes = await file.read(MAX_BUDGET_DOCUMENT_BYTES + 1)
    if len(raw_bytes) > MAX_BUDGET_DOCUMENT_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="El documento supera el límite máximo permitido de 10 MB.",
        )

    try:
        result = await parse_budget_document(
            raw_bytes=raw_bytes,
            filename=file.filename,
            settings=settings,
        )
    except BudgetDocumentTooLargeError as exc:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=str(exc),
        ) from exc
    except BudgetDocumentValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    except BudgetOcrProviderUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc

    logger.info(
        "Presupuesto parseado vía OCR estructurado",
        extra={
            "event": "budget_document_parsed",
            "user_id": str(current_user.id),
            "tenant_id": str(current_user.tenant_id),
            "llm_backend": result.llm_backend,
            "items_count": len(result.items),
            "prompt_injection_detected": result.prompt_injection_detected,
            "pii_masked": result.pii_masked,
            "latency_ms": result.latency_ms,
        },
    )
    return result


@router.get("/workshops", response_model=WorkshopListResponse)
async def list_active_workshops(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db_session),
) -> WorkshopListResponse:
    """Lista los talleres homologados activos del tenant para selección sin error de tipeo."""
    stmt = (
        select(User)
        .where(
            User.tenant_id == current_user.tenant_id,
            User.rol == UserRole.TALLER.value,
            User.activo.is_(True),
        )
        .order_by(User.nombre_completo.asc(), User.taller_codigo.asc())
    )
    workshops = (await db.execute(stmt)).scalars().all()
    items = [
        WorkshopOptionResponse(
            id=w.id,
            nombre_completo=w.nombre_completo,
            taller_codigo=w.taller_codigo,
        )
        for w in workshops
    ]
    return WorkshopListResponse(items=items, total=len(items))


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
            selectinload(Siniestro.creado_por_user),
        )
        .where(Siniestro.tenant_id == current_user.tenant_id)
        .order_by(Siniestro.numero_siniestro.asc())
    )
    is_taller = current_user.rol == UserRole.TALLER.value
    if is_taller:
        if estado == SiniestroEstado.BLOQUEADO_ANTIFRAUDE:
            return ClaimListResponse(items=[], total=0)
        stmt = stmt.where(Siniestro.creado_por_user_id == current_user.id)
        if estado == SiniestroEstado.PENDIENTE_AUDITORIA_HUMANA:
            stmt = stmt.where(
                Siniestro.estado.in_(
                    [
                        SiniestroEstado.PENDIENTE_AUDITORIA_HUMANA.value,
                        SiniestroEstado.BLOQUEADO_ANTIFRAUDE.value,
                    ]
                )
            )
        elif estado is not None:
            stmt = stmt.where(Siniestro.estado == estado.value)
    elif estado is not None:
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
        is_official_approved = (
            siniestro.estado == SiniestroEstado.LIQUIDADO_OFICIAL.value
            and liquidacion is not None
            and liquidacion.estado == LiquidacionEstado.APROBADA_OFICIAL.value
        )
        visible_estado = (
            SiniestroEstado.PENDIENTE_AUDITORIA_HUMANA
            if is_taller and siniestro.estado == SiniestroEstado.BLOQUEADO_ANTIFRAUDE.value
            else SiniestroEstado(siniestro.estado)
        )
        vehiculo_parts = [vehiculo.marca, vehiculo.modelo]
        if vehiculo.version:
            vehiculo_parts.append(vehiculo.version)
        vehiculo_parts.append(str(vehiculo.anio))
        creado_por_nombre, creado_por_rol, taller_codigo, taller_origen_nombre = (
            _resolve_workshop_attribution(siniestro, latest_presup)
        )

        items.append(
            ClaimSummaryResponse(
                id=siniestro.id,
                numero_siniestro=siniestro.numero_siniestro,
                estado=visible_estado,
                fecha_ocurrencia=siniestro.fecha_ocurrencia,
                fecha_denuncia=siniestro.fecha_denuncia,
                sla_vencimiento_art56=siniestro.sla_vencimiento_art56,
                sla_dias_restantes=(siniestro.sla_vencimiento_art56 - now).days,
                patente=vehiculo.patente,
                vehiculo_descripcion=" ".join(vehiculo_parts),
                numero_poliza=poliza.numero_poliza,
                suma_asegurada=poliza.suma_asegurada,
                valor_franquicia=poliza.valor_franquicia,
                reserva_economica_acid=(
                    siniestro.reserva_economica_acid
                    if (not is_taller or is_official_approved)
                    else Decimal("0.00")
                ),
                total_presupuestado=(
                    latest_presup.total_presupuestado if latest_presup is not None else None
                ),
                total_baremo_cesvi=(
                    liquidacion.total_baremo_cesvi
                    if liquidacion is not None and (not is_taller or is_official_approved)
                    else None
                ),
                monto_a_indemnizar_neto=(
                    liquidacion.monto_a_indemnizar_neto
                    if liquidacion is not None and (not is_taller or is_official_approved)
                    else None
                ),
                flag_sospecha_fraude=False if is_taller else siniestro.flag_sospecha_fraude,
                flag_destruccion_total=siniestro.flag_destruccion_total,
                flag_alerta_exif=False if is_taller else siniestro.flag_alerta_exif,
                twin_claim_id=None if is_taller else siniestro.twin_claim_id,
                creado_por_nombre=creado_por_nombre,
                creado_por_rol=creado_por_rol,
                taller_codigo=taller_codigo,
                taller_origen_nombre=taller_origen_nombre,
            )
        )

    return ClaimListResponse(items=items, total=len(items))


@router.post("", response_model=ClaimDetailResponse, status_code=status.HTTP_201_CREATED)
async def create_claim(
    request: Request,
    payload: ClaimCreateRequest,
    current_user: User = Depends(
        require_roles(UserRole.TALLER, UserRole.PERITO_AUDITOR, UserRole.GERENTE_ANTIFRAUDE)
    ),
    db: AsyncSession = Depends(get_tenant_db_session),
) -> ClaimDetailResponse:
    """Crea un expediente de siniestro calculando el vencimiento SLA Art. 56 (30 días)."""
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    await enforce_user_rate_limit(
        request,
        user_id=current_user.id,
        scope="claims_create_user",
        limit=settings.rate_limit_claims_per_hour,
        window_seconds=3600,
    )

    vehiculo_stmt = (
        select(Vehiculo)
        .options(selectinload(Vehiculo.poliza))
        .where(Vehiculo.tenant_id == current_user.tenant_id)
    )
    if payload.vehiculo_id is not None:
        vehiculo_stmt = vehiculo_stmt.where(Vehiculo.id == payload.vehiculo_id)
    else:
        vehiculo_stmt = vehiculo_stmt.where(func.upper(Vehiculo.patente) == payload.patente)

    vehiculo = (await db.execute(vehiculo_stmt)).scalar_one_or_none()
    if vehiculo is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Vehículo no encontrado para el tenant autenticado.",
        )
    if (
        payload.vehiculo_id is not None
        and payload.patente is not None
        and vehiculo.patente.upper() != payload.patente
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="La patente indicada no coincide con el vehículo seleccionado.",
        )

    if vehiculo.poliza.estado != PolizaEstado.VIGENTE.value:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                f"La póliza {vehiculo.poliza.numero_poliza} no está vigente "
                f"(estado actual: {vehiculo.poliza.estado})."
            ),
        )

    now = datetime.now(UTC)
    fecha_denuncia = payload.fecha_denuncia or now
    if payload.fecha_ocurrencia > fecha_denuncia:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="'fecha_ocurrencia' no puede ser posterior a 'fecha_denuncia'.",
        )

    sla_vencimiento = fecha_denuncia + timedelta(days=30)
    numero_siniestro = (
        payload.numero_siniestro
        if payload.numero_siniestro is not None
        else f"#{fecha_denuncia.year}-{uuid4().hex[:6].upper()}"
    )

    existing_claim = (
        await db.execute(
            select(Siniestro.id).where(
                Siniestro.tenant_id == current_user.tenant_id,
                Siniestro.numero_siniestro == numero_siniestro,
            )
        )
    ).scalar_one_or_none()
    if existing_claim is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Ya existe un siniestro registrado con número '{numero_siniestro}'.",
        )

    siniestro = Siniestro(
        tenant_id=current_user.tenant_id,
        vehiculo_id=vehiculo.id,
        creado_por_user_id=current_user.id,
        numero_siniestro=numero_siniestro,
        estado=SiniestroEstado.BORRADOR.value,
        fecha_ocurrencia=payload.fecha_ocurrencia,
        fecha_denuncia=fecha_denuncia,
        sla_vencimiento_art56=sla_vencimiento,
        relato_denuncia=payload.relato_denuncia,
        ubicacion_lat=payload.ubicacion_lat,
        ubicacion_lon=payload.ubicacion_lon,
        reserva_economica_acid=payload.reserva_economica_acid,
    )
    db.add(siniestro)
    await db.flush()

    if payload.presupuesto_taller is not None:
        budget_in = payload.presupuesto_taller
        total_presup = sum(
            (item.subtotal_item_cotizado for item in budget_in.items),
            Decimal("0.00"),
        ).quantize(_QUANT_2, rounding=ROUND_HALF_UP)
        presupuesto = PresupuestoTaller(
            tenant_id=current_user.tenant_id,
            siniestro_id=siniestro.id,
            taller_nombre=budget_in.taller_nombre,
            taller_cuit=budget_in.taller_cuit,
            numero_presupuesto=budget_in.numero_presupuesto,
            moneda=budget_in.moneda,
            total_presupuestado=total_presup,
            observaciones_taller=budget_in.observaciones_taller,
        )
        db.add(presupuesto)
        await db.flush()

        for item_in in budget_in.items:
            db.add(
                ItemPresupuestoTaller(
                    tenant_id=current_user.tenant_id,
                    presupuesto_id=presupuesto.id,
                    codigo_pieza=item_in.codigo_pieza.value,
                    descripcion_taller=item_in.descripcion_taller,
                    accion_cotizada=item_in.accion_cotizada.value,
                    horas_chapa_cotizadas=item_in.horas_chapa_cotizadas,
                    panos_pintura_cotizados=item_in.panos_pintura_cotizados,
                    costo_repuesto_cotizado=item_in.costo_repuesto_cotizado,
                    costo_mano_obra_cotizado=item_in.costo_mano_obra_cotizado,
                    subtotal_item_cotizado=item_in.subtotal_item_cotizado,
                )
            )

    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Conflicto de integridad al registrar el siniestro.",
        ) from exc

    loaded = await _get_authorized_claim(db, siniestro.id, current_user, load_details=True)
    return _claim_to_detail_response(
        loaded,
        now,
        viewer_role=UserRole(current_user.rol),
    )


@router.get("/{claim_id}", response_model=ClaimDetailResponse)
async def get_claim_detail(
    claim_id: UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db_session),
) -> ClaimDetailResponse:
    """Devuelve el expediente integral del siniestro con fotos, presupuestos, IA y liquidación."""
    siniestro = await _get_authorized_claim(db, claim_id, current_user, load_details=True)
    fraude_desestimado = False
    if not siniestro.flag_sospecha_fraude:
        latest_dictamen = max(
            siniestro.dictamenes_ia,
            key=lambda item: item.created_at,
            default=None,
        )
        clear_stmt = (
            select(AuditLog)
            .where(
                AuditLog.tenant_id == current_user.tenant_id,
                AuditLog.siniestro_id == claim_id,
                AuditLog.accion == "ANTIFRAUD_FALSE_POSITIVE_CLEARED",
            )
            .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
        )
        last_clear = (await db.execute(clear_stmt)).scalars().first()
        if last_clear is not None and (
            latest_dictamen is None or last_clear.created_at >= latest_dictamen.created_at
        ):
            fraude_desestimado = True

    return _claim_to_detail_response(
        siniestro,
        datetime.now(UTC),
        fraude_desestimado=fraude_desestimado,
        viewer_role=UserRole(current_user.rol),
    )


@router.post(
    "/{claim_id}/evidence/upload-pack",
    response_model=EvidenceUploadPackResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def upload_evidence_pack(
    request: Request,
    claim_id: UUID,
    files: list[UploadFile] = File(...),
    angulos: list[str] | None = Form(default=None),
    current_user: User = Depends(
        require_roles(UserRole.TALLER, UserRole.PERITO_AUDITOR, UserRole.GERENTE_ANTIFRAUDE)
    ),
    db: AsyncSession = Depends(get_tenant_db_session),
    storage: StorageAdapter = Depends(get_storage_adapter),
    forensics: ForensicsPipeline = Depends(get_forensics_pipeline),
) -> EvidenceUploadPackResponse:
    """Valida fotos en CPU a costo USD 0, persiste evidencia inmutable/WebP y encola análisis."""
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    await enforce_user_rate_limit(
        request,
        user_id=current_user.id,
        scope="evidence_upload_user",
        limit=settings.rate_limit_upload_per_minute,
        window_seconds=60,
    )

    siniestro = await _get_authorized_claim(db, claim_id, current_user)

    if not files or len(files) > _MAX_FILES_PER_PACK:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Debe enviar entre 1 y {_MAX_FILES_PER_PACK} archivos por lote.",
        )

    parsed_angulos = _parse_angles(angulos, len(files))

    # Pasada 1: validación forense CPU previa a Storage o BD (fail-fast atómico)
    analyzed_items: list[tuple[AnguloFoto, str, bytes, ForensicAnalysisResult]] = []
    for idx, upload in enumerate(files):
        safe_name = _sanitize_filename(upload.filename, idx)
        angulo = parsed_angulos[idx]
        try:
            raw_bytes = await upload.read(forensics.max_upload_size_bytes + 1)
        finally:
            await upload.close()

        if len(raw_bytes) > forensics.max_upload_size_bytes:
            err = PayloadTooLargeError(len(raw_bytes), forensics.max_upload_size_bytes)
            err.details.update({"file_index": idx, "filename": safe_name, "angulo": angulo.value})
            raise err

        try:
            result = await forensics.process_image_async(
                raw_bytes,
                claim_report_date=siniestro.fecha_denuncia,
                claim_occurrence_date=siniestro.fecha_ocurrencia,
                declared_lat=siniestro.ubicacion_lat,
                declared_lon=siniestro.ubicacion_lon,
            )
        except ForensicsError as exc:
            exc.details.update({"file_index": idx, "filename": safe_name, "angulo": angulo.value})
            raise

        analyzed_items.append((angulo, safe_name, raw_bytes, result))

    # Pasada 2: persistir evidencia original inmutable y copia WebP 1024x1024 en Object Storage
    stored_records: list[tuple[UUID, AnguloFoto, ForensicAnalysisResult, str, str]] = []
    uploaded_webp_keys: list[str] = []
    try:
        for angulo, safe_name, raw_bytes, result in analyzed_items:
            foto_id = uuid4()
            raw_obj_key = build_raw_object_key(
                current_user.tenant_id,
                siniestro.id,
                result.sha256_raw,
                result.raw_extension,
            )
            webp_obj_key = build_webp_object_key(
                current_user.tenant_id,
                siniestro.id,
                foto_id,
            )
            common_meta = {
                "claim_id": str(siniestro.id),
                "foto_id": str(foto_id),
                "angulo": angulo.value,
                "filename": safe_name,
            }
            stored_raw = await storage.put_raw(
                raw_obj_key,
                raw_bytes,
                content_type=result.mime_type,
                metadata=common_meta,
                server_timestamp_utc=result.server_timestamp_utc,
            )
            stored_webp = await storage.put_webp(
                webp_obj_key,
                result.webp_bytes,
                content_type="image/webp",
                metadata=common_meta,
                server_timestamp_utc=result.server_timestamp_utc,
            )
            uploaded_webp_keys.append(webp_obj_key)
            stored_records.append(
                (foto_id, angulo, result, stored_raw.storage_key, stored_webp.storage_key)
            )
    except Exception:
        for webp_key in uploaded_webp_keys:
            try:
                await storage.delete_webp(webp_key)
            except Exception:
                logger.warning(
                    "No se pudo limpiar derivado WebP tras fallo de storage",
                    extra={"event": "upload_pack_cleanup_failed"},
                )
        raise

    # Pasada 3: transacción ACID en PostgreSQL antes de encolar el job asíncrono
    created_photos: list[FotoSiniestro] = []
    any_exif_alert = False
    any_ela_alert = False

    for foto_id, angulo, result, raw_storage_key, webp_storage_key in stored_records:
        foto = FotoSiniestro(
            id=foto_id,
            tenant_id=current_user.tenant_id,
            siniestro_id=siniestro.id,
            angulo=angulo.value,
            s3_key_raw=raw_storage_key,
            s3_key_webp_1024=webp_storage_key,
            mime_type="image/webp",
            tamano_bytes_raw=result.tamano_bytes_raw,
            tamano_bytes_webp=result.tamano_bytes_webp,
            sha256_raw=result.sha256_raw,
            server_timestamp_utc=result.server_timestamp_utc,
            varianza_laplaciano=result.varianza_laplaciano,
            brillo_medio=result.brillo_medio,
            ela_score=result.ela_score,
            validacion_forense_ok=result.validacion_forense_ok,
            alerta_exif=result.alerta_exif,
            alerta_ela=result.alerta_ela,
            exif_fecha_captura=result.exif_fecha_captura,
            exif_lat=result.exif_lat,
            exif_lon=result.exif_lon,
            exif_metadata_json=result.exif_metadata_json,
            pii_rostros_difuminados=result.pii_rostros_difuminados,
        )
        db.add(foto)
        created_photos.append(foto)
        any_exif_alert = any_exif_alert or result.alerta_exif
        any_ela_alert = any_ela_alert or result.alerta_ela

    if any_exif_alert:
        siniestro.flag_alerta_exif = True
    if siniestro.estado == SiniestroEstado.BORRADOR.value:
        siniestro.estado = SiniestroEstado.EVIDENCIA_CARGADA.value

    await db.flush()
    photo_responses = [_photo_to_response(foto) for foto in created_photos]
    estado_final = SiniestroEstado(siniestro.estado)
    await db.commit()

    # Pasada 4: encolar job en Redis con degradación elegante si Redis no responde
    job_id = str(uuid4())
    queue_status: Literal["QUEUED", "DEGRADED_INLINE"] = "QUEUED"
    redis_client = getattr(request.app.state, "redis_client", None)
    if redis_client is None:
        queue_status = "DEGRADED_INLINE"
    else:
        job_payload = json.dumps(
            {
                "job_id": job_id,
                "tenant_id": str(current_user.tenant_id),
                "claim_id": str(siniestro.id),
                "foto_ids": [str(foto.id) for foto in created_photos],
                "enqueued_at_utc": datetime.now(UTC).isoformat(),
            }
        )
        try:
            await redis_client.rpush("queue:evidence_analysis", job_payload)
            if hasattr(redis_client, "ltrim"):
                await redis_client.ltrim("queue:evidence_analysis", -500, -1)
            await redis_client.set(
                f"job:{job_id}",
                json.dumps(
                    {
                        "status": "QUEUED",
                        "claim_id": str(siniestro.id),
                        "uploaded_count": len(created_photos),
                    }
                ),
                ex=_JOB_TTL_SECONDS,
            )
        except Exception:
            queue_status = "DEGRADED_INLINE"
            logger.warning(
                "Redis no disponible al encolar upload-pack; degradando a DEGRADED_INLINE",
                extra={"event": "upload_pack_redis_degraded", "claim_id": str(siniestro.id)},
            )

    return EvidenceUploadPackResponse(
        job_id=job_id,
        claim_id=siniestro.id,
        estado_siniestro=estado_final,
        queue_status=queue_status,
        uploaded_count=len(photo_responses),
        alerta_exif_detectada=any_exif_alert,
        alerta_ela_detectada=any_ela_alert,
        fotos=photo_responses,
    )


@router.get("/{claim_id}/evidence/{foto_id}/image")
async def get_evidence_image(
    claim_id: UUID,
    foto_id: UUID,
    variant: Literal["webp", "raw"] = Query(default="webp"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_tenant_db_session),
    storage: StorageAdapter = Depends(get_storage_adapter),
) -> Response:
    """Sirve la evidencia WebP anonimizada (o RAW para perito/antifraude) con hash SHA-256."""
    await _get_authorized_claim(db, claim_id, current_user)

    if variant == "raw" and current_user.rol == UserRole.TALLER.value:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "El acceso a evidencia original sin anonimizar está restringido "
                "a peritos y gerencia antifraude."
            ),
        )

    foto = (
        await db.execute(
            select(FotoSiniestro).where(
                FotoSiniestro.id == foto_id,
                FotoSiniestro.siniestro_id == claim_id,
                FotoSiniestro.tenant_id == current_user.tenant_id,
            )
        )
    ).scalar_one_or_none()
    if foto is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Evidencia fotográfica no encontrada.",
        )

    storage_key = foto.s3_key_raw if variant == "raw" else foto.s3_key_webp_1024
    expected_sha = foto.sha256_raw if variant == "raw" else None

    try:
        retrieved = await storage.get_by_storage_key(storage_key, expected_sha256=expected_sha)
    except StorageObjectNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Archivo de evidencia no encontrado en el almacenamiento.",
        ) from exc
    except StorageError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Error al recuperar la evidencia desde el almacenamiento.",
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


@router.post(
    "/{claim_id}/analyze-damage",
    response_model=VisionDamageAssessmentResponse,
    status_code=status.HTTP_200_OK,
)
async def analyze_claim_damage(
    request: Request,
    claim_id: UUID,
    payload: AnalyzeDamageRequest | None = None,
    current_user: User = Depends(
        require_roles(
            UserRole.PERITO_AUDITOR,
            UserRole.GERENTE_ANTIFRAUDE,
        )
    ),
    db: AsyncSession = Depends(get_tenant_db_session),
    storage: StorageAdapter = Depends(get_storage_adapter),
    orchestrator: VLMOrchestrator = Depends(get_vlm_orchestrator),
) -> VisionDamageAssessmentResponse:
    """Ejecuta el pipeline resiliente de análisis perceptual VLM y screening antifraude."""
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    await enforce_user_rate_limit(
        request,
        user_id=current_user.id,
        scope="vlm_analyze_user",
        limit=settings.rate_limit_analyze_per_minute,
        window_seconds=60,
    )

    siniestro = await _get_authorized_claim(db, claim_id, current_user, load_details=True)
    effective_payload = payload or AnalyzeDamageRequest()
    request_id = getattr(request.state, "request_id", "-")

    result = await orchestrator.analyze_claim_damage(
        db=db,
        storage=storage,
        siniestro=siniestro,
        current_user=current_user,
        payload=effective_payload,
        request_id=request_id,
    )

    logger.info(
        "Análisis perceptual de daños completado",
        extra={
            "event": "analyze_damage_completed",
            "claim_id": str(siniestro.id),
            "dictamen_id": str(result.dictamen_id) if result.dictamen_id else None,
            "claim_status": result.claim_status.value if result.claim_status else None,
            "vlm_backend": result.ai_execution_telemetry.vlm_backend,
            "vlm_model_tier": result.ai_execution_telemetry.vlm_model_tier.value,
            "fallback_triggered": result.ai_execution_telemetry.fallback_triggered,
            "circuit_breaker_state": result.ai_execution_telemetry.circuit_breaker_state,
            "degraded_reason": result.ai_execution_telemetry.degraded_reason,
            "duplicate_detected": result.fraud_and_duplicate_screening.duplicate_detected,
        },
    )
    return result


_BUDGET_SUPPLEMENT_BLOCKED_STATES = frozenset(
    {
        SiniestroEstado.LIQUIDADO_OFICIAL.value,
        SiniestroEstado.RECHAZADO.value,
        SiniestroEstado.BLOQUEADO_ANTIFRAUDE.value,
        SiniestroEstado.DESTRUCCION_TOTAL.value,
    }
)


@router.post(
    "/{claim_id}/budgets",
    response_model=ClaimBudgetResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_claim_budget_supplement(
    request: Request,
    claim_id: UUID,
    payload: ClaimBudgetCreateRequest,
    current_user: User = Depends(
        require_roles(UserRole.TALLER, UserRole.PERITO_AUDITOR, UserRole.GERENTE_ANTIFRAUDE)
    ),
    db: AsyncSession = Depends(get_tenant_db_session),
) -> ClaimBudgetResponse:
    """Registra una ampliación o versión revisada de presupuesto con traza en AuditLog."""
    siniestro = await _get_authorized_claim(db, claim_id, current_user, load_details=True)

    if siniestro.estado in _BUDGET_SUPPLEMENT_BLOCKED_STATES:
        detail = (
            "El expediente se encuentra en revisión técnica y no admite "
            "ampliaciones en este momento."
            if current_user.rol == UserRole.TALLER.value
            and siniestro.estado == SiniestroEstado.BLOQUEADO_ANTIFRAUDE.value
            else (
                "No se pueden cargar ampliaciones sobre un siniestro en estado "
                f"'{siniestro.estado}'."
            )
        )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=detail,
        )

    total_presup = sum(
        (item.subtotal_item_cotizado for item in payload.items),
        Decimal("0.00"),
    ).quantize(_QUANT_2, rounding=ROUND_HALF_UP)

    presupuesto = PresupuestoTaller(
        tenant_id=current_user.tenant_id,
        siniestro_id=siniestro.id,
        taller_nombre=payload.taller_nombre,
        taller_cuit=payload.taller_cuit,
        numero_presupuesto=payload.numero_presupuesto,
        moneda=payload.moneda,
        total_presupuestado=total_presup,
        observaciones_taller=payload.observaciones_taller,
    )
    db.add(presupuesto)
    await db.flush()

    created_items: list[ItemPresupuestoTaller] = []
    for item_in in payload.items:
        orm_item = ItemPresupuestoTaller(
            tenant_id=current_user.tenant_id,
            presupuesto_id=presupuesto.id,
            codigo_pieza=item_in.codigo_pieza.value,
            descripcion_taller=item_in.descripcion_taller,
            accion_cotizada=item_in.accion_cotizada.value,
            horas_chapa_cotizadas=item_in.horas_chapa_cotizadas,
            panos_pintura_cotizados=item_in.panos_pintura_cotizados,
            costo_repuesto_cotizado=item_in.costo_repuesto_cotizado,
            costo_mano_obra_cotizado=item_in.costo_mano_obra_cotizado,
            subtotal_item_cotizado=item_in.subtotal_item_cotizado,
        )
        db.add(orm_item)
        created_items.append(orm_item)

    await db.flush()

    previous_budget = (
        max(siniestro.presupuestos, key=lambda p: p.created_at)
        if siniestro.presupuestos
        else None
    )
    request_id = getattr(request.state, "request_id", None)
    client_ip = request.client.host if request.client else None
    db.add(
        AuditLog(
            tenant_id=current_user.tenant_id,
            user_id=current_user.id,
            siniestro_id=siniestro.id,
            entidad="presupuestos_taller",
            entidad_id=str(presupuesto.id),
            accion="BUDGET_SUPPLEMENT_CREATED",
            motivo=(
                payload.observaciones_taller
                or f"Ampliación de presupuesto {payload.numero_presupuesto}"
            ),
            valores_anteriores_json=(
                {
                    "presupuesto_id": str(previous_budget.id),
                    "numero_presupuesto": previous_budget.numero_presupuesto,
                    "total_presupuestado": str(previous_budget.total_presupuestado),
                }
                if previous_budget is not None
                else None
            ),
            valores_nuevos_json={
                "presupuesto_id": str(presupuesto.id),
                "numero_presupuesto": presupuesto.numero_presupuesto,
                "total_presupuestado": str(presupuesto.total_presupuestado),
                "items_count": len(created_items),
            },
            request_id=request_id,
            ip_origen=client_ip,
        )
    )

    await db.commit()
    await db.refresh(presupuesto)
    for item_obj in created_items:
        await db.refresh(item_obj)

    return ClaimBudgetResponse(
        id=presupuesto.id,
        taller_nombre=presupuesto.taller_nombre,
        taller_cuit=presupuesto.taller_cuit,
        numero_presupuesto=presupuesto.numero_presupuesto,
        moneda=presupuesto.moneda,
        total_presupuestado=presupuesto.total_presupuestado,
        observaciones_taller=presupuesto.observaciones_taller,
        created_at=presupuesto.created_at,
        items=[
            ClaimBudgetItemResponse(
                id=item.id,
                codigo_pieza=PieceCode(item.codigo_pieza),
                descripcion_taller=item.descripcion_taller,
                accion_cotizada=TechnicalAction(item.accion_cotizada),
                horas_chapa_cotizadas=item.horas_chapa_cotizadas,
                panos_pintura_cotizados=item.panos_pintura_cotizados,
                costo_repuesto_cotizado=item.costo_repuesto_cotizado,
                costo_mano_obra_cotizado=item.costo_mano_obra_cotizado,
                subtotal_item_cotizado=item.subtotal_item_cotizado,
            )
            for item in created_items
        ],
    )
