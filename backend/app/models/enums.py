"""Enumeraciones cerradas del dominio VisioPeritaje IA y helpers de constraints SQL."""

from enum import StrEnum


class UserRole(StrEnum):
    """Roles RBAC soportados por la plataforma."""

    TALLER = "TALLER"
    PERITO_AUDITOR = "PERITO_AUDITOR"
    GERENTE_ANTIFRAUDE = "GERENTE_ANTIFRAUDE"


class PolizaEstado(StrEnum):
    """Estados operativos de una póliza automotor."""

    VIGENTE = "VIGENTE"
    SUSPENDIDA = "SUSPENDIDA"
    ANULADA = "ANULADA"
    VENCIDA = "VENCIDA"


class FranquiciaTipo(StrEnum):
    """Modalidad contractual de deducción de franquicia."""

    FIJA = "FIJA"
    PORCENTUAL_SUMA = "PORCENTUAL_SUMA"
    PORCENTUAL_DANO = "PORCENTUAL_DANO"


class SiniestroEstado(StrEnum):
    """Ciclo de vida del siniestro desde la denuncia hasta la liquidación."""

    BORRADOR = "BORRADOR"
    EVIDENCIA_CARGADA = "EVIDENCIA_CARGADA"
    EN_ANALISIS_IA = "EN_ANALISIS_IA"
    PENDIENTE_AUDITORIA_HUMANA = "PENDIENTE_AUDITORIA_HUMANA"
    BLOQUEADO_ANTIFRAUDE = "BLOQUEADO_ANTIFRAUDE"
    DESTRUCCION_TOTAL = "DESTRUCCION_TOTAL"
    DERIVADO_PERITAJE_MANUAL = "DERIVADO_PERITAJE_MANUAL"
    LIQUIDADO_OFICIAL = "LIQUIDADO_OFICIAL"
    RECHAZADO = "RECHAZADO"


class AnguloFoto(StrEnum):
    """Ángulos guiados de captura para inspección previa y siniestro."""

    FRONTAL = "FRONTAL"
    TRASERA = "TRASERA"
    LATERAL_IZQ = "LATERAL_IZQ"
    LATERAL_DER = "LATERAL_DER"
    DETALLE_DANO = "DETALLE_DANO"
    TABLERO_KM = "TABLERO_KM"
    OTRO = "OTRO"


class PieceCode(StrEnum):
    """Catálogo cerrado de 12 piezas exteriores alineado con el baremo CESVI."""

    PIEZA_PARAGOLPES_DEL = "PIEZA_PARAGOLPES_DEL"
    PIEZA_PARAGOLPES_TRAS = "PIEZA_PARAGOLPES_TRAS"
    PIEZA_CAPOT = "PIEZA_CAPOT"
    PIEZA_GUARDABARROS_DEL_IZQ = "PIEZA_GUARDABARROS_DEL_IZQ"
    PIEZA_GUARDABARROS_DEL_DER = "PIEZA_GUARDABARROS_DEL_DER"
    PIEZA_PUERTA_DEL_IZQ = "PIEZA_PUERTA_DEL_IZQ"
    PIEZA_PUERTA_DEL_DER = "PIEZA_PUERTA_DEL_DER"
    PIEZA_PUERTA_TRAS_IZQ = "PIEZA_PUERTA_TRAS_IZQ"
    PIEZA_PUERTA_TRAS_DER = "PIEZA_PUERTA_TRAS_DER"
    PIEZA_PANEL_TRAS_IZQ = "PIEZA_PANEL_TRAS_IZQ"
    PIEZA_OPTICA_DEL_IZQ = "PIEZA_OPTICA_DEL_IZQ"
    PIEZA_OPTICA_DEL_DER = "PIEZA_OPTICA_DEL_DER"


class PhysicalSeverity(StrEnum):
    """Severidades físicas observables por visión artificial (sin montos)."""

    RAYON_SUPERFICIAL = "RAYON_SUPERFICIAL"
    ABOLLADURA_LEVE_SIN_PLIEGUE = "ABOLLADURA_LEVE_SIN_PLIEGUE"
    ABOLLADURA_MEDIA_SIN_PLIEGUE_ESTRUCTURAL = "ABOLLADURA_MEDIA_SIN_PLIEGUE_ESTRUCTURAL"
    PLIEGUE_ESTRUCTURAL_O_ROTURA = "PLIEGUE_ESTRUCTURAL_O_ROTURA"


class TechnicalAction(StrEnum):
    """Acción técnica prescrita sobre la pieza dañada."""

    PULIR_Y_ABRILLANTAR = "PULIR_Y_ABRILLANTAR"
    REPARAR_Y_PINTAR = "REPARAR_Y_PINTAR"
    REEMPLAZAR = "REEMPLAZAR"
    SIN_DANO_NO_INTERVENIR = "SIN_DANO_NO_INTERVENIR"


class VlmModelTier(StrEnum):
    """Nivel y proveedor de inferencia VLM registrado en telemetría FinOps."""

    TIER_1_FLASH_V25 = "TIER_1_FLASH_V25"
    TIER_2_PRO_V25 = "TIER_2_PRO_V25"
    LOCAL_OLLAMA = "LOCAL_OLLAMA"
    MOCK = "MOCK"


class ItemAuditStatus(StrEnum):
    """Resultado determinístico del cruce de un ítem contra baremo CESVI y VIN."""

    APROBADO_BAREMO = "APROBADO_BAREMO"
    OBJECION_AUTOMATICA_BAREMO = "OBJECION_AUTOMATICA_BAREMO"
    AJUSTADO_PANOS = "AJUSTADO_PANOS"
    RECHAZADO_PIEZA_INTACTA = "RECHAZADO_PIEZA_INTACTA"
    EXCLUIDO_PREEXISTENCIA = "EXCLUIDO_PREEXISTENCIA"


class LiquidacionEstado(StrEnum):
    """Estado de resolución financiera de una liquidación oficial."""

    BORRADOR = "BORRADOR"
    PENDIENTE_SIGN_OFF = "PENDIENTE_SIGN_OFF"
    BLOQUEADA_ANTIFRAUDE = "BLOQUEADA_ANTIFRAUDE"
    DESTRUCCION_TOTAL = "DESTRUCCION_TOTAL"
    APROBADA_OFICIAL = "APROBADA_OFICIAL"
    RECHAZADA = "RECHAZADA"


def enum_values_sql(enum_cls: type[StrEnum]) -> str:
    """Serializa los valores de un StrEnum para cláusulas CHECK (...) en PostgreSQL."""
    quoted = ", ".join(f"'{member.value}'" for member in enum_cls)
    return f"({quoted})"
