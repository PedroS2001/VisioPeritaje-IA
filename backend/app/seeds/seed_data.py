"""Dataset seed idempotente: Tenant demo, usuarios RBAC, Baremo CESVI, VIN y 4 casos demo."""

from __future__ import annotations

import asyncio
import json
import math
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid5

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.database import create_db_engine, create_session_factory, set_tenant_context
from app.core.security import hash_password
from app.models import (
    AnguloFoto,
    BaremoCesvi,
    CatalogoRepuestosVin,
    DeteccionPiezaIA,
    DictamenPericialIA,
    FotoInspeccionPrevia,
    FotoSiniestro,
    FranquiciaTipo,
    ItemAuditStatus,
    ItemPresupuestoTaller,
    LiquidacionEstado,
    LiquidacionOficial,
    PhysicalSeverity,
    PieceCode,
    Poliza,
    PolizaEstado,
    PresupuestoTaller,
    Siniestro,
    SiniestroEstado,
    TechnicalAction,
    Tenant,
    User,
    UserRole,
    Vehiculo,
    VlmModelTier,
)

SEED_NAMESPACE = UUID("6f4e2a10-9c3d-4e7b-a123-890123456789")


def _stable_uuid(key: str) -> UUID:
    """Genera un UUIDv5 determinístico a partir de una clave simbólica."""
    return uuid5(SEED_NAMESPACE, key)


DEMO_TENANT_ID = _stable_uuid("tenant:visioperitaje-ar")
DEMO_TENANT_SLUG = "visioperitaje-ar"
DEMO_TENANT_NOMBRE = "VisioPeritaje Seguros S.A."

USER_PERITO_ID = _stable_uuid("user:perito@visioperitaje.ar")
USER_TALLER_ID = _stable_uuid("user:taller@redhomologada.ar")
USER_FRAUDE_ID = _stable_uuid("user:fraude@visioperitaje.ar")

CASE_1_ID = _stable_uuid("siniestro:#2026-088412")
CASE_2_ID = _stable_uuid("siniestro:#2026-088415")
CASE_3_ID = _stable_uuid("siniestro:#2026-088419")
CASE_4_ID = _stable_uuid("siniestro:#2026-088422")

TARIFA_HORA_CHAPA_ARS = Decimal("40000.00")
TARIFA_PANO_PINTURA_ARS = Decimal("90000.00")
BAREMO_VERSION = "CESVI-AR-2026.1"


@dataclass(frozen=True, slots=True)
class DemoUserCredential:
    """Credencial de usuario demo para documentación, seeds y pruebas E2E."""

    id: UUID
    email: str
    password: str
    nombre_completo: str
    rol: UserRole
    taller_codigo: str | None = None


DEMO_USERS_CREDENTIALS: tuple[DemoUserCredential, ...] = (
    DemoUserCredential(
        id=USER_PERITO_ID,
        email="perito@visioperitaje.ar",
        password="Perito2026!",
        nombre_completo="Pedro (Perito Senior)",
        rol=UserRole.PERITO_AUDITOR,
        taller_codigo=None,
    ),
    DemoUserCredential(
        id=USER_TALLER_ID,
        email="taller@redhomologada.ar",
        password="Taller2026!",
        nombre_completo="Taller Homologado Central",
        rol=UserRole.TALLER,
        taller_codigo="TAL-CABA-01",
    ),
    DemoUserCredential(
        id=USER_FRAUDE_ID,
        email="fraude@visioperitaje.ar",
        password="Fraude2026!",
        nombre_completo="Laura Gerencia Antifraude",
        rol=UserRole.GERENTE_ANTIFRAUDE,
        taller_codigo=None,
    ),
)

_OPTIC_PIECES = frozenset({PieceCode.PIEZA_OPTICA_DEL_IZQ, PieceCode.PIEZA_OPTICA_DEL_DER})
_BUMPER_PIECES = frozenset({PieceCode.PIEZA_PARAGOLPES_DEL, PieceCode.PIEZA_PARAGOLPES_TRAS})
_LARGE_PANEL_PIECES = frozenset(
    {
        PieceCode.PIEZA_CAPOT,
        PieceCode.PIEZA_PUERTA_DEL_IZQ,
        PieceCode.PIEZA_PUERTA_DEL_DER,
        PieceCode.PIEZA_PUERTA_TRAS_IZQ,
        PieceCode.PIEZA_PUERTA_TRAS_DER,
    }
)


def _baremo_rule_spec(
    piece: PieceCode,
    severity: PhysicalSeverity,
) -> tuple[TechnicalAction, Decimal, Decimal]:
    """Devuelve (accion_oficial, horas_chapa, panos_pintura) determinísticos por pieza/severidad."""
    exact_overrides: dict[
        tuple[PieceCode, PhysicalSeverity], tuple[TechnicalAction, Decimal, Decimal]
    ] = {
        (
            PieceCode.PIEZA_GUARDABARROS_DEL_IZQ,
            PhysicalSeverity.ABOLLADURA_MEDIA_SIN_PLIEGUE_ESTRUCTURAL,
        ): (TechnicalAction.REPARAR_Y_PINTAR, Decimal("4.00"), Decimal("1.00")),
        (
            PieceCode.PIEZA_PARAGOLPES_DEL,
            PhysicalSeverity.RAYON_SUPERFICIAL,
        ): (TechnicalAction.REPARAR_Y_PINTAR, Decimal("0.00"), Decimal("1.00")),
        (
            PieceCode.PIEZA_PUERTA_DEL_DER,
            PhysicalSeverity.ABOLLADURA_MEDIA_SIN_PLIEGUE_ESTRUCTURAL,
        ): (TechnicalAction.REPARAR_Y_PINTAR, Decimal("5.00"), Decimal("1.00")),
        (
            PieceCode.PIEZA_CAPOT,
            PhysicalSeverity.PLIEGUE_ESTRUCTURAL_O_ROTURA,
        ): (TechnicalAction.REEMPLAZAR, Decimal("6.00"), Decimal("1.50")),
        (
            PieceCode.PIEZA_PARAGOLPES_DEL,
            PhysicalSeverity.PLIEGUE_ESTRUCTURAL_O_ROTURA,
        ): (TechnicalAction.REEMPLAZAR, Decimal("4.00"), Decimal("1.50")),
        (
            PieceCode.PIEZA_GUARDABARROS_DEL_IZQ,
            PhysicalSeverity.PLIEGUE_ESTRUCTURAL_O_ROTURA,
        ): (TechnicalAction.REEMPLAZAR, Decimal("5.00"), Decimal("1.00")),
        (
            PieceCode.PIEZA_GUARDABARROS_DEL_DER,
            PhysicalSeverity.PLIEGUE_ESTRUCTURAL_O_ROTURA,
        ): (TechnicalAction.REEMPLAZAR, Decimal("5.00"), Decimal("1.00")),
        (
            PieceCode.PIEZA_PUERTA_DEL_IZQ,
            PhysicalSeverity.PLIEGUE_ESTRUCTURAL_O_ROTURA,
        ): (TechnicalAction.REEMPLAZAR, Decimal("6.00"), Decimal("1.50")),
        (
            PieceCode.PIEZA_PUERTA_DEL_DER,
            PhysicalSeverity.PLIEGUE_ESTRUCTURAL_O_ROTURA,
        ): (TechnicalAction.REEMPLAZAR, Decimal("6.00"), Decimal("1.50")),
    }
    if (piece, severity) in exact_overrides:
        return exact_overrides[(piece, severity)]

    if piece in _OPTIC_PIECES:
        if severity == PhysicalSeverity.RAYON_SUPERFICIAL:
            return (TechnicalAction.PULIR_Y_ABRILLANTAR, Decimal("0.50"), Decimal("0.00"))
        if severity == PhysicalSeverity.ABOLLADURA_LEVE_SIN_PLIEGUE:
            return (TechnicalAction.PULIR_Y_ABRILLANTAR, Decimal("1.00"), Decimal("0.00"))
        if severity == PhysicalSeverity.ABOLLADURA_MEDIA_SIN_PLIEGUE_ESTRUCTURAL:
            return (TechnicalAction.REEMPLAZAR, Decimal("1.50"), Decimal("0.00"))
        return (TechnicalAction.REEMPLAZAR, Decimal("2.00"), Decimal("0.00"))

    if severity == PhysicalSeverity.RAYON_SUPERFICIAL:
        if piece in _BUMPER_PIECES:
            return (TechnicalAction.REPARAR_Y_PINTAR, Decimal("0.00"), Decimal("1.00"))
        return (TechnicalAction.PULIR_Y_ABRILLANTAR, Decimal("1.00"), Decimal("0.50"))

    if severity == PhysicalSeverity.ABOLLADURA_LEVE_SIN_PLIEGUE:
        return (TechnicalAction.REPARAR_Y_PINTAR, Decimal("2.50"), Decimal("1.00"))

    if severity == PhysicalSeverity.ABOLLADURA_MEDIA_SIN_PLIEGUE_ESTRUCTURAL:
        if piece in _LARGE_PANEL_PIECES:
            return (TechnicalAction.REPARAR_Y_PINTAR, Decimal("5.00"), Decimal("1.00"))
        return (TechnicalAction.REPARAR_Y_PINTAR, Decimal("4.00"), Decimal("1.00"))

    # PLIEGUE_ESTRUCTURAL_O_ROTURA para resto de piezas
    if piece in _LARGE_PANEL_PIECES:
        return (TechnicalAction.REEMPLAZAR, Decimal("6.00"), Decimal("1.50"))
    return (TechnicalAction.REEMPLAZAR, Decimal("5.00"), Decimal("1.00"))


_VIN_CATALOG_MODELS: tuple[dict[str, Any], ...] = (
    {
        "vin_prefijo": "8AD2C5F2",
        "marca": "Peugeot",
        "modelo": "208",
        "anio": 2023,
        "oem_prefix": "PG208-23",
        "precios": {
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
    },
    {
        "vin_prefijo": "8AP359A2",
        "marca": "Volkswagen",
        "modelo": "Cronos",
        "anio": 2022,
        "oem_prefix": "VWCR-22",
        "precios": {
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
    },
    {
        "vin_prefijo": "8AJBA3CD",
        "marca": "Toyota",
        "modelo": "Hilux",
        "anio": 2024,
        "oem_prefix": "TOHIL-24",
        "precios": {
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
    },
)

_PIECE_DISPLAY_NAMES: dict[PieceCode, str] = {
    PieceCode.PIEZA_PARAGOLPES_DEL: "Paragolpes Delantero",
    PieceCode.PIEZA_PARAGOLPES_TRAS: "Paragolpes Trasero",
    PieceCode.PIEZA_CAPOT: "Capot Delantero",
    PieceCode.PIEZA_GUARDABARROS_DEL_IZQ: "Guardabarros Delantero Izquierdo",
    PieceCode.PIEZA_GUARDABARROS_DEL_DER: "Guardabarros Delantero Derecho",
    PieceCode.PIEZA_PUERTA_DEL_IZQ: "Puerta Delantera Izquierda",
    PieceCode.PIEZA_PUERTA_DEL_DER: "Puerta Delantera Derecha",
    PieceCode.PIEZA_PUERTA_TRAS_IZQ: "Puerta Trasera Izquierda",
    PieceCode.PIEZA_PUERTA_TRAS_DER: "Puerta Trasera Derecha",
    PieceCode.PIEZA_PANEL_TRAS_IZQ: "Panel Lateral Trasero Izquierdo",
    PieceCode.PIEZA_OPTICA_DEL_IZQ: "Óptica Delantera Izquierda",
    PieceCode.PIEZA_OPTICA_DEL_DER: "Óptica Delantera Derecha",
}


def _build_unit_vector_768(bucket: int) -> list[float]:
    """Construye un vector unitario ortogonal de 768 dimensiones en bloques disjuntos."""
    vec = [0.0] * 768
    start = bucket * 192
    end = start + 192
    weight = 1.0 / math.sqrt(192)
    for idx in range(start, end):
        vec[idx] = weight
    return vec


def _blend_unit_vectors(
    base: list[float],
    ortho: list[float],
    cosine_target: float,
) -> list[float]:
    """Combina dos vectores unitarios ortogonales para obtener similitud coseno exacta."""
    alpha = cosine_target
    beta = math.sqrt(max(0.0, 1.0 - alpha * alpha))
    combined = [alpha * b + beta * o for b, o in zip(base, ortho, strict=True)]
    norm = math.sqrt(sum(val * val for val in combined))
    return [val / norm for val in combined]


async def _upsert_baremo_and_vin(session: AsyncSession) -> None:
    """Inserta de forma idempotente las 48 reglas CESVI y los 36 repuestos OEM por VIN."""
    existing_baremos = {
        (row.codigo_pieza, row.severidad_dano, row.version_baremo): row
        for row in (await session.execute(select(BaremoCesvi))).scalars().all()
    }
    for piece in PieceCode:
        for severity in PhysicalSeverity:
            key = (piece.value, severity.value, BAREMO_VERSION)
            if key in existing_baremos:
                continue
            accion, horas, panos = _baremo_rule_spec(piece, severity)
            session.add(
                BaremoCesvi(
                    id=_stable_uuid(f"baremo:{BAREMO_VERSION}:{piece.value}:{severity.value}"),
                    tenant_id=DEMO_TENANT_ID,
                    codigo_pieza=piece.value,
                    severidad_dano=severity.value,
                    accion_oficial=accion.value,
                    horas_chapa_baremo=horas,
                    panos_pintura_baremo=panos,
                    tarifa_hora_chapa_ars=TARIFA_HORA_CHAPA_ARS,
                    tarifa_pano_pintura_ars=TARIFA_PANO_PINTURA_ARS,
                    version_baremo=BAREMO_VERSION,
                    vigente=True,
                )
            )

    existing_vin_items = {
        (row.vin_prefijo_wmi_vds, row.codigo_pieza): row
        for row in (await session.execute(select(CatalogoRepuestosVin))).scalars().all()
    }
    for model_spec in _VIN_CATALOG_MODELS:
        vin_prefijo = model_spec["vin_prefijo"]
        for idx, piece in enumerate(PieceCode, start=1):
            vin_key = (vin_prefijo, piece.value)
            if vin_key in existing_vin_items:
                continue
            session.add(
                CatalogoRepuestosVin(
                    id=_stable_uuid(f"vin:{vin_prefijo}:{piece.value}"),
                    tenant_id=DEMO_TENANT_ID,
                    vin_prefijo_wmi_vds=vin_prefijo,
                    marca=model_spec["marca"],
                    modelo=model_spec["modelo"],
                    anio=model_spec["anio"],
                    codigo_pieza=piece.value,
                    numero_parte_oem=f"{model_spec['oem_prefix']}-{idx:03d}",
                    descripcion_oem=(
                        f"{_PIECE_DISPLAY_NAMES[piece]} Original "
                        f"{model_spec['marca']} {model_spec['modelo']}"
                    ),
                    precio_lista_oem_ars=model_spec["precios"][piece],
                    disponibilidad_stock=True,
                )
            )


async def _ensure_poliza_and_vehiculo(
    session: AsyncSession,
    *,
    poliza_id: UUID,
    numero_poliza: str,
    asegurado_nombre: str,
    suma_asegurada: Decimal,
    valor_franquicia: Decimal,
    vehiculo_id: UUID,
    vin: str,
    patente: str,
    marca: str,
    modelo: str,
    version: str,
    anio: int,
    color: str,
    now: datetime,
) -> None:
    """Crea póliza y vehículo si aún no existen."""
    poliza = await session.get(Poliza, poliza_id)
    if poliza is None:
        session.add(
            Poliza(
                id=poliza_id,
                tenant_id=DEMO_TENANT_ID,
                numero_poliza=numero_poliza,
                asegurado_nombre=asegurado_nombre,
                estado=PolizaEstado.VIGENTE.value,
                cobertura_tipo="TODO_RIESGO_CON_FRANQUICIA",
                suma_asegurada=suma_asegurada,
                tipo_franquicia=FranquiciaTipo.FIJA.value,
                valor_franquicia=valor_franquicia,
                vigencia_desde=now - timedelta(days=180),
                vigencia_hasta=now + timedelta(days=185),
            )
        )
        await session.flush()

    vehiculo = await session.get(Vehiculo, vehiculo_id)
    if vehiculo is None:
        session.add(
            Vehiculo(
                id=vehiculo_id,
                tenant_id=DEMO_TENANT_ID,
                poliza_id=poliza_id,
                vin=vin,
                patente=patente,
                marca=marca,
                modelo=modelo,
                version=version,
                anio=anio,
                color=color,
            )
        )
        await session.flush()


async def _seed_4_demo_cases(session: AsyncSession, now: datetime) -> None:
    """Inserta los 4 siniestros demo canónicos con su cadena completa de evidencias."""
    vec_case1 = _build_unit_vector_768(0)
    vec_case2 = _build_unit_vector_768(1)
    vec_case3 = _build_unit_vector_768(2)
    vec_ortho_for_4 = _build_unit_vector_768(3)
    vec_case4 = _blend_unit_vectors(vec_case1, vec_ortho_for_4, cosine_target=0.96)

    # ------------------------------------------------------------------
    # CASO 1: #2026-088412 · Peugeot 208 Feline MT 2023 (Wireframe 2)
    # ------------------------------------------------------------------
    p1_id = _stable_uuid("poliza:04-9812491")
    v1_id = _stable_uuid("vehiculo:AF-324-KP")
    await _ensure_poliza_and_vehiculo(
        session,
        poliza_id=p1_id,
        numero_poliza="04-9812491",
        asegurado_nombre="Martín Echeverría",
        suma_asegurada=Decimal("13000000.00"),
        valor_franquicia=Decimal("120000.00"),
        vehiculo_id=v1_id,
        vin="8AD2C5F29PG088412",
        patente="AF-324-KP",
        marca="Peugeot",
        modelo="208",
        version="Feline MT",
        anio=2023,
        color="Gris Artense",
        now=now,
    )

    if await session.get(Siniestro, CASE_1_ID) is None:
        denuncia_1 = now - timedelta(days=7)
        session.add(
            Siniestro(
                id=CASE_1_ID,
                tenant_id=DEMO_TENANT_ID,
                vehiculo_id=v1_id,
                creado_por_user_id=USER_TALLER_ID,
                numero_siniestro="#2026-088412",
                estado=SiniestroEstado.PENDIENTE_AUDITORIA_HUMANA.value,
                fecha_ocurrencia=denuncia_1 - timedelta(days=1),
                fecha_denuncia=denuncia_1,
                sla_vencimiento_art56=denuncia_1 + timedelta(days=30),
                relato_denuncia=(
                    "Roce lateral delantero izquierdo contra columna de cochera al maniobrar. "
                    "Afectación de guardabarros y paragolpes delantero; óptica intacta."
                ),
                ubicacion_lat=Decimal("-34.603722"),
                ubicacion_lon=Decimal("-58.381592"),
                reserva_economica_acid=Decimal("220000.00"),
                flag_sospecha_fraude=False,
                flag_destruccion_total=False,
                flag_alerta_exif=False,
                flag_requiere_fosa_mecanica=False,
            )
        )
        await session.flush()

        session.add(
            FotoInspeccionPrevia(
                id=_stable_uuid("foto_previa:case1"),
                tenant_id=DEMO_TENANT_ID,
                vehiculo_id=v1_id,
                angulo=AnguloFoto.FRONTAL.value,
                storage_key_webp="evidence-webp/onboarding/AF-324-KP-frontal.webp",
                sha256_hash="1111111111111111111111111111111111111111111111111111111111111111",
                observaciones_alta="Inspección de suscripción aprobada sin daños preexistentes.",
                danos_preexistentes_json=[],
                tomada_en=now - timedelta(days=180),
            )
        )
        foto_1_id = _stable_uuid("foto_siniestro:case1")
        session.add(
            FotoSiniestro(
                id=foto_1_id,
                tenant_id=DEMO_TENANT_ID,
                siniestro_id=CASE_1_ID,
                angulo=AnguloFoto.FRONTAL.value,
                s3_key_raw="evidence-raw/2026-088412/frontal.jpg",
                s3_key_webp_1024="evidence-webp/2026-088412/frontal_1024.webp",
                mime_type="image/webp",
                tamano_bytes_raw=1_840_220,
                tamano_bytes_webp=198_450,
                sha256_raw="aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
                server_timestamp_utc=denuncia_1,
                varianza_laplaciano=Decimal("142.6000"),
                brillo_medio=Decimal("128.4000"),
                ela_score=Decimal("1.8500"),
                validacion_forense_ok=True,
                alerta_exif=False,
                alerta_ela=False,
                exif_fecha_captura=denuncia_1,
                exif_lat=Decimal("-34.603722"),
                exif_lon=Decimal("-58.381592"),
                exif_metadata_json={"camera": "Pixel 8", "software": "Android Camera"},
                pii_rostros_difuminados=0,
                embedding_siglip_768=vec_case1,
            )
        )
        await session.flush()

        presup_1_id = _stable_uuid("presupuesto:case1")
        session.add(
            PresupuestoTaller(
                id=presup_1_id,
                tenant_id=DEMO_TENANT_ID,
                siniestro_id=CASE_1_ID,
                taller_nombre="Taller Homologado Central",
                taller_cuit="30-71458921-9",
                numero_presupuesto="PRE-2026-88412",
                moneda="ARS",
                total_presupuestado=Decimal("1420000.00"),
                observaciones_taller=(
                    "Presupuesto incluye reemplazo de guardabarros, 2.5 paños en paragolpes "
                    "y sustitución preventiva de óptica izquierda."
                ),
            )
        )
        await session.flush()
        session.add_all(
            [
                ItemPresupuestoTaller(
                    id=_stable_uuid("item_presup:case1:1"),
                    tenant_id=DEMO_TENANT_ID,
                    presupuesto_id=presup_1_id,
                    codigo_pieza=PieceCode.PIEZA_GUARDABARROS_DEL_IZQ.value,
                    descripcion_taller="Sustitución guardabarros delantero izquierdo OEM + pintura",
                    accion_cotizada=TechnicalAction.REEMPLAZAR.value,
                    horas_chapa_cotizadas=Decimal("6.00"),
                    panos_pintura_cotizados=Decimal("2.00"),
                    costo_repuesto_cotizado=Decimal("650000.00"),
                    costo_mano_obra_cotizado=Decimal("190000.00"),
                    subtotal_item_cotizado=Decimal("840000.00"),
                ),
                ItemPresupuestoTaller(
                    id=_stable_uuid("item_presup:case1:2"),
                    tenant_id=DEMO_TENANT_ID,
                    presupuesto_id=presup_1_id,
                    codigo_pieza=PieceCode.PIEZA_PARAGOLPES_DEL.value,
                    descripcion_taller="Pintura paragolpes delantero (2.5 paños)",
                    accion_cotizada=TechnicalAction.REPARAR_Y_PINTAR.value,
                    horas_chapa_cotizadas=Decimal("0.00"),
                    panos_pintura_cotizados=Decimal("2.50"),
                    costo_repuesto_cotizado=Decimal("0.00"),
                    costo_mano_obra_cotizado=Decimal("225000.00"),
                    subtotal_item_cotizado=Decimal("225000.00"),
                ),
                ItemPresupuestoTaller(
                    id=_stable_uuid("item_presup:case1:3"),
                    tenant_id=DEMO_TENANT_ID,
                    presupuesto_id=presup_1_id,
                    codigo_pieza=PieceCode.PIEZA_OPTICA_DEL_IZQ.value,
                    descripcion_taller="Reemplazo preventivo completo óptica delantera izquierda",
                    accion_cotizada=TechnicalAction.REEMPLAZAR.value,
                    horas_chapa_cotizadas=Decimal("1.00"),
                    panos_pintura_cotizados=Decimal("0.00"),
                    costo_repuesto_cotizado=Decimal("315000.00"),
                    costo_mano_obra_cotizado=Decimal("40000.00"),
                    subtotal_item_cotizado=Decimal("355000.00"),
                ),
            ]
        )

        dictamen_1_id = _stable_uuid("dictamen:case1")
        session.add(
            DictamenPericialIA(
                id=dictamen_1_id,
                tenant_id=DEMO_TENANT_ID,
                siniestro_id=CASE_1_ID,
                vlm_backend="gemini",
                vlm_model_tier=VlmModelTier.TIER_1_FLASH_V25.value,
                vlm_model_name="gemini-3-flash-preview",
                latency_ms=1420,
                prompt_tokens=1850,
                completion_tokens=410,
                total_tokens=2260,
                telemetry_estimated_cost_usd=Decimal("0.002100"),
                max_cosine_similarity=Decimal("0.0400"),
                duplicate_detected=False,
                raw_structured_response_json={
                    "claim_id": str(CASE_1_ID),
                    "detected_damages_count": 2,
                },
            )
        )
        await session.flush()
        session.add_all(
            [
                DeteccionPiezaIA(
                    id=_stable_uuid("det:case1:1"),
                    tenant_id=DEMO_TENANT_ID,
                    dictamen_id=dictamen_1_id,
                    foto_siniestro_id=foto_1_id,
                    codigo_pieza=PieceCode.PIEZA_GUARDABARROS_DEL_IZQ.value,
                    display_name="Guardabarros Delantero Izquierdo",
                    severidad_fisica=(
                        PhysicalSeverity.ABOLLADURA_MEDIA_SIN_PLIEGUE_ESTRUCTURAL.value
                    ),
                    accion_tecnica_prescrita=TechnicalAction.REPARAR_Y_PINTAR.value,
                    requiere_reemplazo=False,
                    bounding_box_normalized=[0.36, 0.22, 0.74, 0.54],
                    presente_en_inspeccion_previa=False,
                    confianza_perceptual=Decimal("0.9400"),
                    notas_fisicas="Abolladura media sin pliegue del nervio estructural.",
                ),
                DeteccionPiezaIA(
                    id=_stable_uuid("det:case1:2"),
                    tenant_id=DEMO_TENANT_ID,
                    dictamen_id=dictamen_1_id,
                    foto_siniestro_id=foto_1_id,
                    codigo_pieza=PieceCode.PIEZA_PARAGOLPES_DEL.value,
                    display_name="Paragolpes Delantero",
                    severidad_fisica=PhysicalSeverity.RAYON_SUPERFICIAL.value,
                    accion_tecnica_prescrita=TechnicalAction.REPARAR_Y_PINTAR.value,
                    requiere_reemplazo=False,
                    bounding_box_normalized=[0.54, 0.10, 0.88, 0.34],
                    presente_en_inspeccion_previa=False,
                    confianza_perceptual=Decimal("0.9600"),
                    notas_fisicas="Rayón superficial con desprendimiento parcial de laca.",
                ),
            ]
        )

        session.add(
            LiquidacionOficial(
                id=_stable_uuid("liquidacion:case1"),
                tenant_id=DEMO_TENANT_ID,
                siniestro_id=CASE_1_ID,
                dictamen_ia_id=dictamen_1_id,
                presupuesto_taller_id=presup_1_id,
                estado=LiquidacionEstado.PENDIENTE_SIGN_OFF.value,
                total_presupuesto_taller=Decimal("1420000.00"),
                total_baremo_cesvi=Decimal("340000.00"),
                ahorro_sobreprecio_detectado=Decimal("1080000.00"),
                monto_franquicia_aplicada=Decimal("120000.00"),
                monto_a_indemnizar_neto=Decimal("220000.00"),
                suma_asegurada_referencia=Decimal("13000000.00"),
                ratio_destruccion_total_pct=Decimal("2.62"),
                es_destruccion_total=False,
                bloqueada_por_fraude=False,
                desglose_auditoria_json=[
                    {
                        "codigo_pieza": PieceCode.PIEZA_GUARDABARROS_DEL_IZQ.value,
                        "status": ItemAuditStatus.OBJECION_AUTOMATICA_BAREMO.value,
                        "cotizado_ars": "840000.00",
                        "homologado_ars": "250000.00",
                    },
                    {
                        "codigo_pieza": PieceCode.PIEZA_PARAGOLPES_DEL.value,
                        "status": ItemAuditStatus.AJUSTADO_PANOS.value,
                        "cotizado_ars": "225000.00",
                        "homologado_ars": "90000.00",
                    },
                    {
                        "codigo_pieza": PieceCode.PIEZA_OPTICA_DEL_IZQ.value,
                        "status": ItemAuditStatus.RECHAZADO_PIEZA_INTACTA.value,
                        "cotizado_ars": "355000.00",
                        "homologado_ars": "0.00",
                    },
                ],
            )
        )

    # ------------------------------------------------------------------
    # CASO 2: #2026-088415 · VW Cronos Precision 2022 (Destrucción Total >= 80%)
    # ------------------------------------------------------------------
    p2_id = _stable_uuid("poliza:04-9812515")
    v2_id = _stable_uuid("vehiculo:AG-112-TR")
    await _ensure_poliza_and_vehiculo(
        session,
        poliza_id=p2_id,
        numero_poliza="04-9812515",
        asegurado_nombre="Julieta Ferreyra",
        suma_asegurada=Decimal("10000000.00"),
        valor_franquicia=Decimal("150000.00"),
        vehiculo_id=v2_id,
        vin="8AP359A29NU088415",
        patente="AG-112-TR",
        marca="Volkswagen",
        modelo="Cronos",
        version="Precision 1.8 AT",
        anio=2022,
        color="Blanco Cristal",
        now=now,
    )

    if await session.get(Siniestro, CASE_2_ID) is None:
        denuncia_2 = now - timedelta(days=5)
        session.add(
            Siniestro(
                id=CASE_2_ID,
                tenant_id=DEMO_TENANT_ID,
                vehiculo_id=v2_id,
                creado_por_user_id=USER_TALLER_ID,
                numero_siniestro="#2026-088415",
                estado=SiniestroEstado.DESTRUCCION_TOTAL.value,
                fecha_ocurrencia=denuncia_2 - timedelta(days=1),
                fecha_denuncia=denuncia_2,
                sla_vencimiento_art56=denuncia_2 + timedelta(days=30),
                relato_denuncia=(
                    "Impacto frontal severo en autopista con deformación estructural de frente, "
                    "capot, ambos guardabarros, ópticas y puerta delantera izquierda."
                ),
                ubicacion_lat=Decimal("-34.615800"),
                ubicacion_lon=Decimal("-58.433300"),
                reserva_economica_acid=Decimal("10000000.00"),
                flag_sospecha_fraude=False,
                flag_destruccion_total=True,
                flag_alerta_exif=False,
                flag_requiere_fosa_mecanica=True,
            )
        )
        await session.flush()

        session.add(
            FotoInspeccionPrevia(
                id=_stable_uuid("foto_previa:case2"),
                tenant_id=DEMO_TENANT_ID,
                vehiculo_id=v2_id,
                angulo=AnguloFoto.FRONTAL.value,
                storage_key_webp="evidence-webp/onboarding/AG-112-TR-frontal.webp",
                sha256_hash="2222222222222222222222222222222222222222222222222222222222222222",
                observaciones_alta="Unidad en estado impecable al alta de póliza.",
                danos_preexistentes_json=[],
                tomada_en=now - timedelta(days=180),
            )
        )
        foto_2_id = _stable_uuid("foto_siniestro:case2")
        session.add(
            FotoSiniestro(
                id=foto_2_id,
                tenant_id=DEMO_TENANT_ID,
                siniestro_id=CASE_2_ID,
                angulo=AnguloFoto.FRONTAL.value,
                s3_key_raw="evidence-raw/2026-088415/frontal.jpg",
                s3_key_webp_1024="evidence-webp/2026-088415/frontal_1024.webp",
                mime_type="image/webp",
                tamano_bytes_raw=2_150_400,
                tamano_bytes_webp=224_110,
                sha256_raw="bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
                server_timestamp_utc=denuncia_2,
                varianza_laplaciano=Decimal("164.2000"),
                brillo_medio=Decimal("119.8000"),
                ela_score=Decimal("1.4200"),
                validacion_forense_ok=True,
                alerta_exif=False,
                alerta_ela=False,
                exif_fecha_captura=denuncia_2,
                exif_lat=Decimal("-34.615800"),
                exif_lon=Decimal("-58.433300"),
                exif_metadata_json={"camera": "Samsung S24", "software": "OneUI"},
                pii_rostros_difuminados=1,
                embedding_siglip_768=vec_case2,
            )
        )
        await session.flush()

        presup_2_id = _stable_uuid("presupuesto:case2")
        session.add(
            PresupuestoTaller(
                id=presup_2_id,
                tenant_id=DEMO_TENANT_ID,
                siniestro_id=CASE_2_ID,
                taller_nombre="Taller Homologado Central",
                taller_cuit="30-71458921-9",
                numero_presupuesto="PRE-2026-88415",
                moneda="ARS",
                total_presupuestado=Decimal("9450000.00"),
                observaciones_taller="Presupuesto integral por colisión frontal severa.",
            )
        )
        await session.flush()

        case2_pieces_budget = (
            (PieceCode.PIEZA_CAPOT, "6.00", "1.50", "1420000.00", "400000.00", "1820000.00"),
            (
                PieceCode.PIEZA_PARAGOLPES_DEL,
                "4.00",
                "1.50",
                "1210000.00",
                "310000.00",
                "1520000.00",
            ),
            (
                PieceCode.PIEZA_GUARDABARROS_DEL_IZQ,
                "5.00",
                "1.00",
                "1020000.00",
                "310000.00",
                "1330000.00",
            ),
            (
                PieceCode.PIEZA_GUARDABARROS_DEL_DER,
                "5.00",
                "1.00",
                "1020000.00",
                "310000.00",
                "1330000.00",
            ),
            (
                PieceCode.PIEZA_OPTICA_DEL_IZQ,
                "2.00",
                "0.00",
                "860000.00",
                "90000.00",
                "950000.00",
            ),
            (
                PieceCode.PIEZA_OPTICA_DEL_DER,
                "2.00",
                "0.00",
                "860000.00",
                "90000.00",
                "950000.00",
            ),
            (
                PieceCode.PIEZA_PUERTA_DEL_IZQ,
                "6.00",
                "1.50",
                "1150000.00",
                "400000.00",
                "1550000.00",
            ),
        )
        session.add_all(
            [
                ItemPresupuestoTaller(
                    id=_stable_uuid(f"item_presup:case2:{idx}"),
                    tenant_id=DEMO_TENANT_ID,
                    presupuesto_id=presup_2_id,
                    codigo_pieza=piece.value,
                    descripcion_taller=f"Reemplazo {_PIECE_DISPLAY_NAMES[piece]} OEM",
                    accion_cotizada=TechnicalAction.REEMPLAZAR.value,
                    horas_chapa_cotizadas=Decimal(horas),
                    panos_pintura_cotizados=Decimal(panos),
                    costo_repuesto_cotizado=Decimal(rep),
                    costo_mano_obra_cotizado=Decimal(mo),
                    subtotal_item_cotizado=Decimal(sub),
                )
                for idx, (piece, horas, panos, rep, mo, sub) in enumerate(
                    case2_pieces_budget, start=1
                )
            ]
        )

        dictamen_2_id = _stable_uuid("dictamen:case2")
        session.add(
            DictamenPericialIA(
                id=dictamen_2_id,
                tenant_id=DEMO_TENANT_ID,
                siniestro_id=CASE_2_ID,
                vlm_backend="gemini",
                vlm_model_tier=VlmModelTier.TIER_2_PRO_V25.value,
                vlm_model_name="gemini-3-flash-preview",
                latency_ms=2380,
                prompt_tokens=2100,
                completion_tokens=690,
                total_tokens=2790,
                telemetry_estimated_cost_usd=Decimal("0.011400"),
                max_cosine_similarity=Decimal("0.0300"),
                duplicate_detected=False,
                raw_structured_response_json={
                    "claim_id": str(CASE_2_ID),
                    "detected_damages_count": 7,
                },
            )
        )
        await session.flush()
        session.add_all(
            [
                DeteccionPiezaIA(
                    id=_stable_uuid(f"det:case2:{idx}"),
                    tenant_id=DEMO_TENANT_ID,
                    dictamen_id=dictamen_2_id,
                    foto_siniestro_id=foto_2_id,
                    codigo_pieza=piece.value,
                    display_name=_PIECE_DISPLAY_NAMES[piece],
                    severidad_fisica=PhysicalSeverity.PLIEGUE_ESTRUCTURAL_O_ROTURA.value,
                    accion_tecnica_prescrita=TechnicalAction.REEMPLAZAR.value,
                    requiere_reemplazo=True,
                    bounding_box_normalized=[0.18, 0.12, 0.85, 0.88],
                    presente_en_inspeccion_previa=False,
                    confianza_perceptual=Decimal("0.9700"),
                    notas_fisicas="Pliegue estructural severo y rotura de anclajes.",
                )
                for idx, (piece, *_rest) in enumerate(case2_pieces_budget, start=1)
            ]
        )

        session.add(
            LiquidacionOficial(
                id=_stable_uuid("liquidacion:case2"),
                tenant_id=DEMO_TENANT_ID,
                siniestro_id=CASE_2_ID,
                dictamen_ia_id=dictamen_2_id,
                presupuesto_taller_id=presup_2_id,
                estado=LiquidacionEstado.DESTRUCCION_TOTAL.value,
                total_presupuesto_taller=Decimal("9450000.00"),
                total_baremo_cesvi=Decimal("8985000.00"),
                ahorro_sobreprecio_detectado=Decimal("465000.00"),
                monto_franquicia_aplicada=Decimal("0.00"),
                monto_a_indemnizar_neto=Decimal("10000000.00"),
                suma_asegurada_referencia=Decimal("10000000.00"),
                ratio_destruccion_total_pct=Decimal("89.85"),
                es_destruccion_total=True,
                bloqueada_por_fraude=False,
                desglose_auditoria_json=[
                    {
                        "codigo_pieza": piece.value,
                        "status": ItemAuditStatus.APROBADO_BAREMO.value,
                        "nota": "EXC-07 Destrucción Total superada (89.85% >= 80.00%)",
                    }
                    for piece, *_rest in case2_pieces_budget
                ],
            )
        )

    # ------------------------------------------------------------------
    # CASO 3: #2026-088419 · Toyota Hilux SRX 2024 (Preexistencia)
    # ------------------------------------------------------------------
    p3_id = _stable_uuid("poliza:04-9812519")
    v3_id = _stable_uuid("vehiculo:AF-901-MM")
    await _ensure_poliza_and_vehiculo(
        session,
        poliza_id=p3_id,
        numero_poliza="04-9812519",
        asegurado_nombre="Agropecuaria Los Robles SRL",
        suma_asegurada=Decimal("42000000.00"),
        valor_franquicia=Decimal("150000.00"),
        vehiculo_id=v3_id,
        vin="8AJBA3CD9R1088419",
        patente="AF-901-MM",
        marca="Toyota",
        modelo="Hilux",
        version="SRX 2.8 4x4 AT",
        anio=2024,
        color="Plata Metálico",
        now=now,
    )

    if await session.get(Siniestro, CASE_3_ID) is None:
        denuncia_3 = now - timedelta(days=12)
        session.add(
            Siniestro(
                id=CASE_3_ID,
                tenant_id=DEMO_TENANT_ID,
                vehiculo_id=v3_id,
                creado_por_user_id=USER_PERITO_ID,
                numero_siniestro="#2026-088419",
                estado=SiniestroEstado.PENDIENTE_AUDITORIA_HUMANA.value,
                fecha_ocurrencia=denuncia_3 - timedelta(days=2),
                fecha_denuncia=denuncia_3,
                sla_vencimiento_art56=denuncia_3 + timedelta(days=30),
                relato_denuncia=(
                    "Impacto lateral derecho sobre puerta delantera en estacionamiento. "
                    "El taller también incluyó reparación del paragolpes trasero."
                ),
                ubicacion_lat=Decimal("-32.944242"),
                ubicacion_lon=Decimal("-60.650539"),
                reserva_economica_acid=Decimal("140000.00"),
                flag_sospecha_fraude=False,
                flag_destruccion_total=False,
                flag_alerta_exif=False,
                flag_requiere_fosa_mecanica=False,
            )
        )
        await session.flush()

        session.add(
            FotoInspeccionPrevia(
                id=_stable_uuid("foto_previa:case3"),
                tenant_id=DEMO_TENANT_ID,
                vehiculo_id=v3_id,
                angulo=AnguloFoto.TRASERA.value,
                storage_key_webp="evidence-webp/onboarding/AF-901-MM-trasera.webp",
                sha256_hash="3333333333333333333333333333333333333333333333333333333333333333",
                observaciones_alta=(
                    "Abolladura preexistente en paragolpes trasero registrada al suscribir."
                ),
                danos_preexistentes_json=[
                    {
                        "piece_id": PieceCode.PIEZA_PARAGOLPES_TRAS.value,
                        "physical_severity": PhysicalSeverity.ABOLLADURA_LEVE_SIN_PLIEGUE.value,
                        "observacion": "Abolladura preexistente registrada al alta de póliza",
                    }
                ],
                tomada_en=now - timedelta(days=180),
            )
        )
        foto_3_id = _stable_uuid("foto_siniestro:case3")
        session.add(
            FotoSiniestro(
                id=foto_3_id,
                tenant_id=DEMO_TENANT_ID,
                siniestro_id=CASE_3_ID,
                angulo=AnguloFoto.LATERAL_DER.value,
                s3_key_raw="evidence-raw/2026-088419/lateral_der.jpg",
                s3_key_webp_1024="evidence-webp/2026-088419/lateral_der_1024.webp",
                mime_type="image/webp",
                tamano_bytes_raw=1_920_000,
                tamano_bytes_webp=205_000,
                sha256_raw="cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc",
                server_timestamp_utc=denuncia_3,
                varianza_laplaciano=Decimal("151.4000"),
                brillo_medio=Decimal("135.2000"),
                ela_score=Decimal("1.6000"),
                validacion_forense_ok=True,
                alerta_exif=False,
                alerta_ela=False,
                exif_fecha_captura=denuncia_3,
                exif_lat=Decimal("-32.944242"),
                exif_lon=Decimal("-60.650539"),
                exif_metadata_json={"camera": "iPhone 15", "software": "iOS 18"},
                pii_rostros_difuminados=0,
                embedding_siglip_768=vec_case3,
            )
        )
        await session.flush()

        presup_3_id = _stable_uuid("presupuesto:case3")
        session.add(
            PresupuestoTaller(
                id=presup_3_id,
                tenant_id=DEMO_TENANT_ID,
                siniestro_id=CASE_3_ID,
                taller_nombre="Chapistería Litoral",
                taller_cuit="30-70981234-5",
                numero_presupuesto="PRE-2026-88419",
                moneda="ARS",
                total_presupuestado=Decimal("1150000.00"),
                observaciones_taller="Incluye puerta delantera derecha y paragolpes trasero.",
            )
        )
        await session.flush()
        session.add_all(
            [
                ItemPresupuestoTaller(
                    id=_stable_uuid("item_presup:case3:1"),
                    tenant_id=DEMO_TENANT_ID,
                    presupuesto_id=presup_3_id,
                    codigo_pieza=PieceCode.PIEZA_PUERTA_DEL_DER.value,
                    descripcion_taller="Reparación y pintura puerta delantera derecha",
                    accion_cotizada=TechnicalAction.REPARAR_Y_PINTAR.value,
                    horas_chapa_cotizadas=Decimal("9.00"),
                    panos_pintura_cotizados=Decimal("2.00"),
                    costo_repuesto_cotizado=Decimal("210000.00"),
                    costo_mano_obra_cotizado=Decimal("540000.00"),
                    subtotal_item_cotizado=Decimal("750000.00"),
                ),
                ItemPresupuestoTaller(
                    id=_stable_uuid("item_presup:case3:2"),
                    tenant_id=DEMO_TENANT_ID,
                    presupuesto_id=presup_3_id,
                    codigo_pieza=PieceCode.PIEZA_PARAGOLPES_TRAS.value,
                    descripcion_taller="Desabollado y pintura paragolpes trasero",
                    accion_cotizada=TechnicalAction.REPARAR_Y_PINTAR.value,
                    horas_chapa_cotizadas=Decimal("4.00"),
                    panos_pintura_cotizados=Decimal("2.00"),
                    costo_repuesto_cotizado=Decimal("60000.00"),
                    costo_mano_obra_cotizado=Decimal("340000.00"),
                    subtotal_item_cotizado=Decimal("400000.00"),
                ),
            ]
        )

        dictamen_3_id = _stable_uuid("dictamen:case3")
        session.add(
            DictamenPericialIA(
                id=dictamen_3_id,
                tenant_id=DEMO_TENANT_ID,
                siniestro_id=CASE_3_ID,
                vlm_backend="gemini",
                vlm_model_tier=VlmModelTier.TIER_1_FLASH_V25.value,
                vlm_model_name="gemini-3-flash-preview",
                latency_ms=1380,
                prompt_tokens=1790,
                completion_tokens=430,
                total_tokens=2220,
                telemetry_estimated_cost_usd=Decimal("0.002050"),
                max_cosine_similarity=Decimal("0.0200"),
                duplicate_detected=False,
                raw_structured_response_json={
                    "claim_id": str(CASE_3_ID),
                    "detected_damages_count": 2,
                },
            )
        )
        await session.flush()
        session.add_all(
            [
                DeteccionPiezaIA(
                    id=_stable_uuid("det:case3:1"),
                    tenant_id=DEMO_TENANT_ID,
                    dictamen_id=dictamen_3_id,
                    foto_siniestro_id=foto_3_id,
                    codigo_pieza=PieceCode.PIEZA_PUERTA_DEL_DER.value,
                    display_name="Puerta Delantera Derecha",
                    severidad_fisica=(
                        PhysicalSeverity.ABOLLADURA_MEDIA_SIN_PLIEGUE_ESTRUCTURAL.value
                    ),
                    accion_tecnica_prescrita=TechnicalAction.REPARAR_Y_PINTAR.value,
                    requiere_reemplazo=False,
                    bounding_box_normalized=[0.30, 0.35, 0.78, 0.68],
                    presente_en_inspeccion_previa=False,
                    confianza_perceptual=Decimal("0.9500"),
                    notas_fisicas="Abolladura nueva compatible con impacto lateral.",
                ),
                DeteccionPiezaIA(
                    id=_stable_uuid("det:case3:2"),
                    tenant_id=DEMO_TENANT_ID,
                    dictamen_id=dictamen_3_id,
                    foto_siniestro_id=foto_3_id,
                    codigo_pieza=PieceCode.PIEZA_PARAGOLPES_TRAS.value,
                    display_name="Paragolpes Trasero",
                    severidad_fisica=PhysicalSeverity.ABOLLADURA_LEVE_SIN_PLIEGUE.value,
                    accion_tecnica_prescrita=TechnicalAction.REPARAR_Y_PINTAR.value,
                    requiere_reemplazo=False,
                    bounding_box_normalized=[0.60, 0.72, 0.88, 0.96],
                    presente_en_inspeccion_previa=True,
                    confianza_perceptual=Decimal("0.9200"),
                    notas_fisicas="Coincide con marca previa en inspección de suscripción.",
                ),
            ]
        )

        session.add(
            LiquidacionOficial(
                id=_stable_uuid("liquidacion:case3"),
                tenant_id=DEMO_TENANT_ID,
                siniestro_id=CASE_3_ID,
                dictamen_ia_id=dictamen_3_id,
                presupuesto_taller_id=presup_3_id,
                estado=LiquidacionEstado.PENDIENTE_SIGN_OFF.value,
                total_presupuesto_taller=Decimal("1150000.00"),
                total_baremo_cesvi=Decimal("290000.00"),
                ahorro_sobreprecio_detectado=Decimal("860000.00"),
                monto_franquicia_aplicada=Decimal("150000.00"),
                monto_a_indemnizar_neto=Decimal("140000.00"),
                suma_asegurada_referencia=Decimal("42000000.00"),
                ratio_destruccion_total_pct=Decimal("0.69"),
                es_destruccion_total=False,
                bloqueada_por_fraude=False,
                desglose_auditoria_json=[
                    {
                        "codigo_pieza": PieceCode.PIEZA_PUERTA_DEL_DER.value,
                        "status": ItemAuditStatus.OBJECION_AUTOMATICA_BAREMO.value,
                        "cotizado_ars": "750000.00",
                        "homologado_ars": "290000.00",
                    },
                    {
                        "codigo_pieza": PieceCode.PIEZA_PARAGOLPES_TRAS.value,
                        "status": ItemAuditStatus.EXCLUIDO_PREEXISTENCIA.value,
                        "cotizado_ars": "400000.00",
                        "homologado_ars": "0.00",
                    },
                ],
            )
        )

    # ------------------------------------------------------------------
    # CASO 4: #2026-088422 · Peugeot 208 Allure Pack 2023 (Fraude pgvector)
    # ------------------------------------------------------------------
    p4_id = _stable_uuid("poliza:04-9812522")
    v4_id = _stable_uuid("vehiculo:AE-550-ZX")
    await _ensure_poliza_and_vehiculo(
        session,
        poliza_id=p4_id,
        numero_poliza="04-9812522",
        asegurado_nombre="Lucas Valdivia",
        suma_asegurada=Decimal("12500000.00"),
        valor_franquicia=Decimal("120000.00"),
        vehiculo_id=v4_id,
        vin="8AD2C5F24PG088422",
        patente="AE-550-ZX",
        marca="Peugeot",
        modelo="208",
        version="Allure Pack",
        anio=2023,
        color="Gris Artense",
        now=now,
    )

    if await session.get(Siniestro, CASE_4_ID) is None:
        denuncia_4 = now - timedelta(days=2)
        session.add(
            Siniestro(
                id=CASE_4_ID,
                tenant_id=DEMO_TENANT_ID,
                vehiculo_id=v4_id,
                creado_por_user_id=USER_PERITO_ID,
                numero_siniestro="#2026-088422",
                estado=SiniestroEstado.BLOQUEADO_ANTIFRAUDE.value,
                fecha_ocurrencia=denuncia_4 - timedelta(days=1),
                fecha_denuncia=denuncia_4,
                sla_vencimiento_art56=denuncia_4 + timedelta(days=30),
                relato_denuncia=(
                    "Colisión frontal izquierda en rotonda. Evidencia marcada por similitud "
                    "vectorial pgvector >= 0.88 con siniestro #2026-088412 y anomalía EXIF."
                ),
                ubicacion_lat=Decimal("-34.588900"),
                ubicacion_lon=Decimal("-58.409900"),
                reserva_economica_acid=Decimal("0.00"),
                flag_sospecha_fraude=True,
                flag_destruccion_total=False,
                flag_alerta_exif=True,
                flag_requiere_fosa_mecanica=False,
                twin_claim_id=CASE_1_ID,
            )
        )
        await session.flush()

        session.add(
            FotoInspeccionPrevia(
                id=_stable_uuid("foto_previa:case4"),
                tenant_id=DEMO_TENANT_ID,
                vehiculo_id=v4_id,
                angulo=AnguloFoto.FRONTAL.value,
                storage_key_webp="evidence-webp/onboarding/AE-550-ZX-frontal.webp",
                sha256_hash="4444444444444444444444444444444444444444444444444444444444444444",
                observaciones_alta="Inspección inicial sin observaciones.",
                danos_preexistentes_json=[],
                tomada_en=now - timedelta(days=180),
            )
        )
        foto_4_id = _stable_uuid("foto_siniestro:case4")
        session.add(
            FotoSiniestro(
                id=foto_4_id,
                tenant_id=DEMO_TENANT_ID,
                siniestro_id=CASE_4_ID,
                angulo=AnguloFoto.FRONTAL.value,
                s3_key_raw="evidence-raw/2026-088422/frontal_crop.jpg",
                s3_key_webp_1024="evidence-webp/2026-088422/frontal_crop_1024.webp",
                mime_type="image/webp",
                tamano_bytes_raw=1_620_000,
                tamano_bytes_webp=184_200,
                sha256_raw="dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd",
                server_timestamp_utc=denuncia_4,
                varianza_laplaciano=Decimal("138.9000"),
                brillo_medio=Decimal("140.1000"),
                ela_score=Decimal("3.8000"),
                validacion_forense_ok=True,
                alerta_exif=True,
                alerta_ela=False,
                exif_fecha_captura=denuncia_4 - timedelta(days=45),
                exif_lat=None,
                exif_lon=None,
                exif_metadata_json={"software": "Adobe Photoshop 25.0", "warning": "EXC-02"},
                pii_rostros_difuminados=0,
                embedding_siglip_768=vec_case4,
            )
        )
        await session.flush()

        presup_4_id = _stable_uuid("presupuesto:case4")
        session.add(
            PresupuestoTaller(
                id=presup_4_id,
                tenant_id=DEMO_TENANT_ID,
                siniestro_id=CASE_4_ID,
                taller_nombre="Taller Externo Norte",
                taller_cuit="30-71882233-1",
                numero_presupuesto="PRE-2026-88422",
                moneda="ARS",
                total_presupuestado=Decimal("980000.00"),
                observaciones_taller="Reemplazo guardabarros delantero izquierdo.",
            )
        )
        await session.flush()
        session.add(
            ItemPresupuestoTaller(
                id=_stable_uuid("item_presup:case4:1"),
                tenant_id=DEMO_TENANT_ID,
                presupuesto_id=presup_4_id,
                codigo_pieza=PieceCode.PIEZA_GUARDABARROS_DEL_IZQ.value,
                descripcion_taller="Reemplazo guardabarros delantero izquierdo + pintura",
                accion_cotizada=TechnicalAction.REEMPLAZAR.value,
                horas_chapa_cotizadas=Decimal("7.00"),
                panos_pintura_cotizados=Decimal("2.00"),
                costo_repuesto_cotizado=Decimal("680000.00"),
                costo_mano_obra_cotizado=Decimal("300000.00"),
                subtotal_item_cotizado=Decimal("980000.00"),
            )
        )

        dictamen_4_id = _stable_uuid("dictamen:case4")
        session.add(
            DictamenPericialIA(
                id=dictamen_4_id,
                tenant_id=DEMO_TENANT_ID,
                siniestro_id=CASE_4_ID,
                vlm_backend="gemini",
                vlm_model_tier=VlmModelTier.TIER_1_FLASH_V25.value,
                vlm_model_name="gemini-3-flash-preview",
                latency_ms=1510,
                prompt_tokens=1820,
                completion_tokens=390,
                total_tokens=2210,
                telemetry_estimated_cost_usd=Decimal("0.002080"),
                max_cosine_similarity=Decimal("0.9600"),
                duplicate_detected=True,
                twin_claim_id=CASE_1_ID,
                raw_structured_response_json={
                    "claim_id": str(CASE_4_ID),
                    "duplicate_detected": True,
                    "twin_claim_number": "#2026-088412",
                },
            )
        )
        await session.flush()
        session.add(
            DeteccionPiezaIA(
                id=_stable_uuid("det:case4:1"),
                tenant_id=DEMO_TENANT_ID,
                dictamen_id=dictamen_4_id,
                foto_siniestro_id=foto_4_id,
                codigo_pieza=PieceCode.PIEZA_GUARDABARROS_DEL_IZQ.value,
                display_name="Guardabarros Delantero Izquierdo",
                severidad_fisica=(
                    PhysicalSeverity.ABOLLADURA_MEDIA_SIN_PLIEGUE_ESTRUCTURAL.value
                ),
                accion_tecnica_prescrita=TechnicalAction.REPARAR_Y_PINTAR.value,
                requiere_reemplazo=False,
                bounding_box_normalized=[0.35, 0.21, 0.75, 0.55],
                presente_en_inspeccion_previa=False,
                confianza_perceptual=Decimal("0.9300"),
                notas_fisicas="Imagen altamente similar a #2026-088412 (EXC-03).",
            )
        )

        session.add(
            LiquidacionOficial(
                id=_stable_uuid("liquidacion:case4"),
                tenant_id=DEMO_TENANT_ID,
                siniestro_id=CASE_4_ID,
                dictamen_ia_id=dictamen_4_id,
                presupuesto_taller_id=presup_4_id,
                estado=LiquidacionEstado.BLOQUEADA_ANTIFRAUDE.value,
                total_presupuesto_taller=Decimal("980000.00"),
                total_baremo_cesvi=Decimal("0.00"),
                ahorro_sobreprecio_detectado=Decimal("980000.00"),
                monto_franquicia_aplicada=Decimal("0.00"),
                monto_a_indemnizar_neto=Decimal("0.00"),
                suma_asegurada_referencia=Decimal("12500000.00"),
                ratio_destruccion_total_pct=Decimal("0.00"),
                es_destruccion_total=False,
                bloqueada_por_fraude=True,
                desglose_auditoria_json=[
                    {
                        "codigo_pieza": PieceCode.PIEZA_GUARDABARROS_DEL_IZQ.value,
                        "status": ItemAuditStatus.OBJECION_AUTOMATICA_BAREMO.value,
                        "nota": "EXC-03 Bloqueo Antifraude por similitud coseno pgvector = 0.9600",
                    }
                ],
            )
        )


async def seed_demo_data(
    session_factory: async_sessionmaker[AsyncSession],
) -> dict[str, int]:
    """Ejecuta el seed idempotente del tenant demo, catálogos y 4 siniestros."""
    now = datetime.now(UTC)
    async with session_factory() as session, session.begin():
        await set_tenant_context(session, DEMO_TENANT_ID)

        tenant = await session.get(Tenant, DEMO_TENANT_ID)
        if tenant is None:
            session.add(
                Tenant(
                    id=DEMO_TENANT_ID,
                    slug=DEMO_TENANT_SLUG,
                    nombre=DEMO_TENANT_NOMBRE,
                    activo=True,
                )
            )
            await session.flush()

        for cred in DEMO_USERS_CREDENTIALS:
            existing_user = (
                await session.execute(
                    select(User).where(func.lower(User.email) == cred.email.lower())
                )
            ).scalar_one_or_none()
            if existing_user is None:
                session.add(
                    User(
                        id=cred.id,
                        tenant_id=DEMO_TENANT_ID,
                        email=cred.email,
                        password_hash=hash_password(cred.password),
                        nombre_completo=cred.nombre_completo,
                        rol=cred.rol.value,
                        taller_codigo=cred.taller_codigo,
                        activo=True,
                    )
                )
        await session.flush()

        await _upsert_baremo_and_vin(session)
        await session.flush()

        await _seed_4_demo_cases(session, now=now)
        await session.flush()

        users_count = int(
            (
                await session.execute(
                    select(func.count()).select_from(User).where(User.tenant_id == DEMO_TENANT_ID)
                )
            ).scalar_one()
        )
        baremo_count = int(
            (
                await session.execute(
                    select(func.count())
                    .select_from(BaremoCesvi)
                    .where(BaremoCesvi.tenant_id == DEMO_TENANT_ID)
                )
            ).scalar_one()
        )
        vin_count = int(
            (
                await session.execute(
                    select(func.count())
                    .select_from(CatalogoRepuestosVin)
                    .where(CatalogoRepuestosVin.tenant_id == DEMO_TENANT_ID)
                )
            ).scalar_one()
        )
        claims_count = int(
            (
                await session.execute(
                    select(func.count())
                    .select_from(Siniestro)
                    .where(Siniestro.tenant_id == DEMO_TENANT_ID)
                )
            ).scalar_one()
        )

    return {
        "tenants": 1,
        "users": users_count,
        "baremo_cesvi": baremo_count,
        "catalogo_repuestos_vin": vin_count,
        "siniestros": claims_count,
    }


async def _run_cli() -> None:
    """Punto de entrada CLI para ejecutar el seed contra DATABASE_URL configurado."""
    settings = get_settings()
    engine = create_db_engine(settings)
    session_factory = create_session_factory(engine)
    try:
        summary = await seed_demo_data(session_factory)
        print(json.dumps({"status": "ok", "seed_summary": summary}))
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(_run_cli())
