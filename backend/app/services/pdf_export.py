"""Generación determinística de PDF oficial para Dictamen Pericial y Orden de Reparación."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from hashlib import sha256
from typing import Literal

from fpdf import FPDF

from app.models.claim import Siniestro
from app.models.enums import ItemAuditStatus
from app.models.policy import Poliza, Vehiculo
from app.models.settlement import LiquidacionOficial
from app.schemas.settlement import SlaArt56StatusResponse

DocumentKind = Literal["DICTAMEN_PERICIAL", "ORDEN_REPARACION"]

_QUANT_2 = Decimal("0.01")

_LATIN1_REPLACEMENTS: tuple[tuple[str, str], ...] = (
    ("—", "-"),
    ("–", "-"),
    ("•", "*"),
    ("≥", ">="),
    ("≤", "<="),
    ("→", "->"),
    ("“", '"'),
    ("”", '"'),
    ("‘", "'"),
    ("’", "'"),
    ("°", "o"),
)

_ITEM_STATUS_SHORT: dict[str, str] = {
    ItemAuditStatus.APROBADO_BAREMO.value: "Aprobado",
    ItemAuditStatus.OBJECION_AUTOMATICA_BAREMO.value: "Objecion CESVI",
    ItemAuditStatus.AJUSTADO_PANOS.value: "Ajustado Panos",
    ItemAuditStatus.RECHAZADO_PIEZA_INTACTA.value: "Rechazado",
    ItemAuditStatus.EXCLUIDO_PREEXISTENCIA.value: "Excluido EXC-04",
}


def _latin1_safe(value: object) -> str:
    """Normaliza caracteres Unicode para compatibilidad estricta con fuentes Helvetica Latin-1."""
    text = str(value) if value is not None else ""
    for src, dst in _LATIN1_REPLACEMENTS:
        text = text.replace(src, dst)
    return text.encode("latin-1", errors="replace").decode("latin-1")


def _dec2(value: object) -> Decimal:
    """Convierte cualquier valor decimal/numérico serializado a Decimal con 2 decimales."""
    if value is None:
        return Decimal("0.00")
    return Decimal(str(value)).quantize(_QUANT_2, rounding=ROUND_HALF_UP)


def _fmt_ars(value: object) -> str:
    """Formatea un importe Decimal en pesos argentinos ($ 1.234.567,89)."""
    amount = _dec2(value)
    sign = "-" if amount < Decimal("0.00") else ""
    abs_val = abs(amount)
    raw = f"{abs_val:,.2f}"
    parts = raw.split(".")
    integer_part = parts[0].replace(",", ".")
    decimal_part = parts[1]
    return f"{sign}$ {integer_part},{decimal_part}"


def _fmt_num(value: object) -> str:
    """Formatea una magnitud Decimal de taller/baremo con separador decimal coma."""
    amount = _dec2(value)
    return f"{amount:.2f}".replace(".", ",")


def _fmt_dt(value: datetime | None) -> str:
    """Formatea una fecha/hora UTC legible para el documento PDF."""
    if value is None:
        return "-"
    utc_dt = value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)
    return utc_dt.strftime("%d/%m/%Y %H:%M UTC")


def _extract_erp_sha256(liquidacion: LiquidacionOficial) -> str:
    """Obtiene el hash sha256_integrity del payload ERP si la liquidación ya fue aprobada."""
    payload = liquidacion.erp_payload_json
    if isinstance(payload, dict):
        digest = payload.get("sha256_integrity")
        if isinstance(digest, str) and digest.strip():
            return digest.strip()
    return "PENDIENTE DE APROBACION OFICIAL"


def _shorten(text: str, max_len: int) -> str:
    clean = _latin1_safe(text).strip()
    if len(clean) <= max_len:
        return clean
    return f"{clean[: max_len - 3]}..."


class _VisioOfficialPdf(FPDF):
    """Documento A4 con pie paginado estandarizado para auditoría legal."""

    def __init__(self, doc_title: str, claim_number: str) -> None:
        super().__init__(orientation="P", unit="mm", format="A4")
        self._doc_title = _latin1_safe(doc_title)
        self._claim_number = _latin1_safe(claim_number)
        self.set_auto_page_break(auto=True, margin=16)
        self.set_margins(14, 14, 14)

    def header(self) -> None:
        self.set_fill_color(15, 23, 42)
        self.rect(14, 10, 182, 16, style="F")
        self.set_xy(17, 12)
        self.set_font("Helvetica", style="B", size=11)
        self.set_text_color(248, 250, 252)
        self.cell(120, 6, "VisioPeritaje IA | AutoClaim Vision AR")
        self.set_font("Helvetica", style="B", size=9)
        self.set_text_color(56, 189, 248)
        self.cell(56, 6, self._claim_number, align="R", new_x="LMARGIN", new_y="NEXT")
        self.set_x(17)
        self.set_font("Helvetica", style="", size=9)
        self.set_text_color(203, 213, 225)
        self.cell(176, 5, self._doc_title, new_x="LMARGIN", new_y="NEXT")
        self.set_y(30)
        self.set_text_color(15, 23, 42)

    def footer(self) -> None:
        self.set_y(-12)
        self.set_font("Helvetica", style="", size=7)
        self.set_text_color(100, 116, 139)
        self.cell(
            130,
            5,
            _latin1_safe(
                "Documento emitido por motor determinístico Decimal CESVI - Art. 56 Ley 17.418"
            ),
        )
        self.cell(52, 5, f"Pagina {self.page_no()}/{{nb}}", align="R")


def _write_section_title(pdf: FPDF, title: str) -> None:
    pdf.ln(2)
    pdf.set_fill_color(241, 245, 249)
    pdf.set_font("Helvetica", style="B", size=9)
    pdf.set_text_color(15, 23, 42)
    pdf.cell(182, 6, f"  {_latin1_safe(title)}", fill=True, new_x="LMARGIN", new_y="NEXT")
    pdf.ln(1)


def _write_kv_pair(
    pdf: FPDF,
    left_label: str,
    left_val: str,
    right_label: str,
    right_val: str,
) -> None:
    pdf.set_font("Helvetica", style="B", size=8)
    pdf.set_text_color(71, 85, 105)
    pdf.cell(34, 5, _latin1_safe(left_label))
    pdf.set_font("Helvetica", style="", size=8)
    pdf.set_text_color(15, 23, 42)
    pdf.cell(57, 5, _shorten(left_val, 34))
    pdf.set_font("Helvetica", style="B", size=8)
    pdf.set_text_color(71, 85, 105)
    pdf.cell(34, 5, _latin1_safe(right_label))
    pdf.set_font("Helvetica", style="", size=8)
    pdf.set_text_color(15, 23, 42)
    pdf.cell(57, 5, _shorten(right_val, 34), new_x="LMARGIN", new_y="NEXT")


def render_settlement_pdf(
    *,
    doc_kind: DocumentKind,
    siniestro: Siniestro,
    vehiculo: Vehiculo,
    poliza: Poliza,
    liquidacion: LiquidacionOficial,
    sla_status: SlaArt56StatusResponse,
) -> tuple[bytes, str]:
    """Genera el PDF determinístico del dictamen pericial o de la orden oficial de reparación."""
    is_order = doc_kind == "ORDEN_REPARACION"
    doc_title = (
        "ORDEN OFICIAL DE REPARACION - TALLER HOMOLOGADO"
        if is_order
        else "DICTAMEN PERICIAL OFICIAL Y LIQUIDACION CESVI"
    )
    pdf = _VisioOfficialPdf(doc_title=doc_title, claim_number=siniestro.numero_siniestro)
    pdf.alias_nb_pages()
    pdf.add_page()

    # 1. Datos del expediente y vehículo
    _write_section_title(pdf, "1. Identificación del Expediente y Vehículo")
    _write_kv_pair(
        pdf,
        "Siniestro:",
        siniestro.numero_siniestro,
        "Estado expediente:",
        str(siniestro.estado),
    )
    _write_kv_pair(
        pdf,
        "Patente:",
        vehiculo.patente,
        "VIN:",
        vehiculo.vin,
    )
    _write_kv_pair(
        pdf,
        "Vehículo:",
        f"{vehiculo.marca} {vehiculo.modelo} ({vehiculo.anio})",
        "Póliza:",
        f"{poliza.numero_poliza} ({poliza.cobertura_tipo})",
    )
    _write_kv_pair(
        pdf,
        "Asegurado:",
        poliza.asegurado_nombre,
        "SLA Art. 56:",
        f"{sla_status.dias_restantes} dias ({sla_status.semaforo.value})",
    )
    _write_kv_pair(
        pdf,
        "Estado liquidación:",
        str(liquidacion.estado),
        "Fecha aprobación:",
        _fmt_dt(liquidacion.aprobado_en),
    )

    # 2. Resumen financiero determinístico
    _write_section_title(pdf, "2. Resumen Financiero Determinístico (ARS)")
    if is_order:
        _write_kv_pair(
            pdf,
            "Total autorizado CESVI:",
            _fmt_ars(liquidacion.total_baremo_cesvi),
            "Presupuesto taller:",
            _fmt_ars(liquidacion.total_presupuesto_taller),
        )
        _write_kv_pair(
            pdf,
            "Franquicia póliza:",
            f"{_fmt_ars(liquidacion.monto_franquicia_aplicada)} ({poliza.tipo_franquicia})",
            "Neto indemnizable:",
            _fmt_ars(liquidacion.monto_a_indemnizar_neto),
        )
    else:
        _write_kv_pair(
            pdf,
            "Presupuesto taller:",
            _fmt_ars(liquidacion.total_presupuesto_taller),
            "Homologado CESVI:",
            _fmt_ars(liquidacion.total_baremo_cesvi),
        )
        _write_kv_pair(
            pdf,
            "Ahorro sobreprecio:",
            _fmt_ars(liquidacion.ahorro_sobreprecio_detectado),
            "Franquicia aplicada:",
            f"{_fmt_ars(liquidacion.monto_franquicia_aplicada)} ({poliza.tipo_franquicia})",
        )
        _write_kv_pair(
            pdf,
            "Neto a indemnizar:",
            _fmt_ars(liquidacion.monto_a_indemnizar_neto),
            "Suma asegurada:",
            _fmt_ars(liquidacion.suma_asegurada_referencia),
        )
        dt_label = (
            f"{_fmt_num(liquidacion.ratio_destruccion_total_pct)}% - DESTRUCCION TOTAL (>= 80%)"
            if liquidacion.es_destruccion_total
            else f"{_fmt_num(liquidacion.ratio_destruccion_total_pct)}% - REPARABLE (< 80%)"
        )
        fraud_label = (
            "BLOQUEADO EXC-03" if liquidacion.bloqueada_por_fraude else "SIN BLOQUEO ACTIVO"
        )
        _write_kv_pair(pdf, "Ratio DT 80%:", dt_label, "Antifraude:", fraud_label)

    # 3. Desglose ítem por ítem
    section_items_title = (
        "3. Tareas y Repuestos Autorizados para Reparación"
        if is_order
        else "3. Desglose de Auditoría por Pieza (Taller vs. Baremo CESVI)"
    )
    _write_section_title(pdf, section_items_title)

    raw_lines = list(liquidacion.desglose_auditoria_json or [])
    pdf.set_fill_color(30, 41, 59)
    pdf.set_text_color(248, 250, 252)
    pdf.set_font("Helvetica", style="B", size=7)

    if is_order:
        pdf.cell(48, 6, " Pieza", fill=True)
        pdf.cell(24, 6, "Accion", fill=True)
        pdf.cell(18, 6, "Chapa (h)", fill=True, align="R")
        pdf.cell(18, 6, "Panos", fill=True, align="R")
        pdf.cell(32, 6, "Repuesto OEM", fill=True)
        pdf.cell(42, 6, "Homologado ARS ", fill=True, align="R", new_x="LMARGIN", new_y="NEXT")
    else:
        pdf.cell(42, 6, " Pieza", fill=True)
        pdf.cell(26, 6, "Estado", fill=True)
        pdf.cell(22, 6, "Accion", fill=True)
        pdf.cell(30, 6, "Taller ARS", fill=True, align="R")
        pdf.cell(31, 6, "CESVI ARS", fill=True, align="R")
        pdf.cell(31, 6, "Desvio ARS ", fill=True, align="R", new_x="LMARGIN", new_y="NEXT")

    pdf.set_font("Helvetica", style="", size=7)
    pdf.set_text_color(15, 23, 42)

    if not raw_lines:
        pdf.cell(
            182,
            6,
            _latin1_safe("Sin ítems auditados registrados en esta liquidación."),
            border=1,
            new_x="LMARGIN",
            new_y="NEXT",
        )
    else:
        for idx, line in enumerate(raw_lines):
            if not isinstance(line, dict):
                continue
            status_raw = str(line.get("status", ""))
            if is_order and status_raw in (
                ItemAuditStatus.EXCLUIDO_PREEXISTENCIA.value,
                ItemAuditStatus.RECHAZADO_PIEZA_INTACTA.value,
            ):
                continue

            piece_name = str(line.get("display_name") or line.get("codigo_pieza") or "-")
            action_raw = str(
                line.get("accion_oficial") or line.get("accion_cotizada") or "-"
            )
            bg = (248, 250, 252) if idx % 2 == 0 else (255, 255, 255)
            pdf.set_fill_color(*bg)

            if is_order:
                chapa_h = _fmt_num(line.get("horas_chapa_baremo"))
                panos = _fmt_num(line.get("panos_pintura_baremo"))
                oem_code = str(line.get("numero_parte_oem") or "S/Repuesto")
                hom_ars = _fmt_ars(line.get("homologado_ars"))
                pdf.cell(48, 6, f" {_shorten(piece_name, 26)}", border=1, fill=True)
                pdf.cell(24, 6, _shorten(action_raw, 13), border=1, fill=True)
                pdf.cell(18, 6, chapa_h, border=1, fill=True, align="R")
                pdf.cell(18, 6, panos, border=1, fill=True, align="R")
                pdf.cell(32, 6, _shorten(oem_code, 18), border=1, fill=True)
                pdf.cell(
                    42,
                    6,
                    f"{hom_ars} ",
                    border=1,
                    fill=True,
                    align="R",
                    new_x="LMARGIN",
                    new_y="NEXT",
                )
            else:
                status_label = _ITEM_STATUS_SHORT.get(status_raw, status_raw)
                cot_ars = _fmt_ars(line.get("cotizado_ars"))
                hom_ars = _fmt_ars(line.get("homologado_ars"))
                desvio_ars = _fmt_ars(line.get("desvio_ars"))
                pdf.cell(42, 6, f" {_shorten(piece_name, 23)}", border=1, fill=True)
                pdf.cell(26, 6, _shorten(status_label, 15), border=1, fill=True)
                pdf.cell(22, 6, _shorten(action_raw, 12), border=1, fill=True)
                pdf.cell(30, 6, cot_ars, border=1, fill=True, align="R")
                pdf.cell(31, 6, hom_ars, border=1, fill=True, align="R")
                pdf.cell(
                    31,
                    6,
                    f"{desvio_ars} ",
                    border=1,
                    fill=True,
                    align="R",
                    new_x="LMARGIN",
                    new_y="NEXT",
                )

    # 4. Bloque de integridad ERP y trazabilidad
    _write_section_title(pdf, "4. Trazabilidad e Integridad Criptográfica ERP")
    erp_sha256 = _extract_erp_sha256(liquidacion)
    pdf.set_font("Helvetica", style="B", size=8)
    pdf.cell(52, 5, _latin1_safe("Liquidación ID:"))
    pdf.set_font("Helvetica", style="", size=8)
    pdf.cell(130, 5, str(liquidacion.id), new_x="LMARGIN", new_y="NEXT")

    pdf.set_font("Helvetica", style="B", size=8)
    pdf.cell(52, 5, _latin1_safe("Hash ERP sha256_integrity:"))
    pdf.set_font("Helvetica", style="", size=8)
    pdf.cell(130, 5, _latin1_safe(erp_sha256), new_x="LMARGIN", new_y="NEXT")

    pdf.set_font("Helvetica", style="B", size=8)
    pdf.cell(52, 5, _latin1_safe("Emitido en:"))
    pdf.set_font("Helvetica", style="", size=8)
    pdf.cell(130, 5, _fmt_dt(datetime.now(UTC)), new_x="LMARGIN", new_y="NEXT")

    raw_pdf = bytes(pdf.output())
    pdf_sha256 = sha256(raw_pdf).hexdigest()
    return raw_pdf, pdf_sha256
