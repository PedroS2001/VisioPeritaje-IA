"""Generación y parseo estricto en Decimal de planillas Excel oficiales de Baremo CESVI."""

from __future__ import annotations

import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from io import BytesIO
from typing import Any

import openpyxl
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from app.models.catalog import BaremoCesvi
from app.models.enums import PhysicalSeverity, PieceCode, TechnicalAction
from app.schemas.admin import BaremoExcelImportErrorRow
from app.schemas.vision import PIECE_DISPLAY_NAMES

MAX_BAREMO_EXCEL_BYTES = 5 * 1024 * 1024  # 5 MB
MAX_BAREMO_EXCEL_ROWS = 2000
_MAX_REPORTED_ERRORS = 50
_QUANT_2 = Decimal("0.01")
_MAX_DECIMAL_14_2 = Decimal("999999999999.99")
_XLSX_ZIP_MAGIC = b"PK\x03\x04"

BAREMO_EXCEL_COLUMNS: tuple[str, ...] = (
    "codigo_pieza",
    "severidad_dano",
    "accion_oficial",
    "horas_chapa_baremo",
    "panos_pintura_baremo",
    "tarifa_hora_chapa_ars",
    "tarifa_pano_pintura_ars",
    "version_baremo",
)

_REQUIRED_COLUMNS: tuple[str, ...] = (
    "codigo_pieza",
    "severidad_dano",
    "accion_oficial",
    "horas_chapa_baremo",
    "panos_pintura_baremo",
    "tarifa_hora_chapa_ars",
    "tarifa_pano_pintura_ars",
)

_HEADER_ALIASES: dict[str, str] = {
    "codigo_pieza": "codigo_pieza",
    "pieza": "codigo_pieza",
    "severidad_dano": "severidad_dano",
    "severidad": "severidad_dano",
    "accion_oficial": "accion_oficial",
    "accion": "accion_oficial",
    "horas_chapa_baremo": "horas_chapa_baremo",
    "horas_chapa": "horas_chapa_baremo",
    "panos_pintura_baremo": "panos_pintura_baremo",
    "panos_pintura": "panos_pintura_baremo",
    "tarifa_hora_chapa_ars": "tarifa_hora_chapa_ars",
    "tarifa_hora_chapa": "tarifa_hora_chapa_ars",
    "tarifa_pano_pintura_ars": "tarifa_pano_pintura_ars",
    "tarifa_pano_pintura": "tarifa_pano_pintura_ars",
    "version_baremo": "version_baremo",
    "version": "version_baremo",
}


@dataclass(frozen=True, slots=True)
class ParsedBaremoExcelRow:
    """Fila validada del Excel CESVI lista para persistirse en PostgreSQL."""

    codigo_pieza: PieceCode
    severidad_dano: PhysicalSeverity
    accion_oficial: TechnicalAction
    horas_chapa_baremo: Decimal
    panos_pintura_baremo: Decimal
    tarifa_hora_chapa_ars: Decimal
    tarifa_pano_pintura_ars: Decimal
    version_baremo: str


class BaremoExcelValidationError(ValueError):
    """Error estructurado de validación al procesar un archivo Excel de baremo CESVI."""

    def __init__(
        self,
        message: str,
        errors: list[BaremoExcelImportErrorRow] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.errors = errors or []


def _normalize_header(raw_header: Any) -> str:
    if raw_header is None:
        return ""
    text = unicodedata.normalize("NFKD", str(raw_header).strip().lower())
    ascii_only = "".join(ch for ch in text if not unicodedata.combining(ch))
    normalized = ascii_only.replace("-", "_").replace(" ", "_")
    while "__" in normalized:
        normalized = normalized.replace("__", "_")
    normalized = normalized.strip("_")
    return _HEADER_ALIASES.get(normalized, normalized)


def _parse_non_negative_decimal(raw_value: Any, *, column_name: str) -> Decimal:
    if raw_value is None or isinstance(raw_value, bool):
        raise ValueError(f"Valor obligatorio numérico faltante en {column_name}.")

    if isinstance(raw_value, Decimal):
        dec = raw_value
    elif isinstance(raw_value, int):
        dec = Decimal(raw_value)
    elif isinstance(raw_value, str):
        cleaned = (
            raw_value.strip()
            .replace("$", "")
            .replace("ARS", "")
            .replace("ars", "")
            .replace("\u00a0", "")
            .replace(" ", "")
        )
        if not cleaned:
            raise ValueError(f"Celda vacía en {column_name}.")
        if "," in cleaned and "." in cleaned:
            if cleaned.rfind(",") > cleaned.rfind("."):
                cleaned = cleaned.replace(".", "").replace(",", ".")
            else:
                cleaned = cleaned.replace(",", "")
        elif "," in cleaned:
            parts = cleaned.split(",")
            if len(parts) == 2 and len(parts[1]) <= 4:
                cleaned = f"{parts[0]}.{parts[1]}"
            else:
                cleaned = cleaned.replace(",", "")
        try:
            dec = Decimal(cleaned)
        except InvalidOperation as exc:
            raise ValueError(f"Formato numérico inválido '{raw_value}' en {column_name}.") from exc
    else:
        try:
            dec = Decimal(str(raw_value).strip())
        except InvalidOperation as exc:
            raise ValueError(f"Formato numérico inválido '{raw_value}' en {column_name}.") from exc

    if not dec.is_finite():
        raise ValueError(f"El valor de {column_name} debe ser finito.")
    if dec < Decimal("0.00"):
        raise ValueError(f"El valor de {column_name} no puede ser negativo.")
    if dec > _MAX_DECIMAL_14_2:
        raise ValueError(f"El valor de {column_name} excede el límite permitido.")
    return dec.quantize(_QUANT_2, rounding=ROUND_HALF_UP)


def generate_baremo_template_xlsx(
    rows: Sequence[BaremoCesvi],
    *,
    default_version: str = "CESVI-AR-2026.1",
) -> bytes:
    """Genera un libro Excel (.xlsx) oficial pre-cargado con el baremo vigente y guía de códigos."""
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = "Baremo_CESVI"

    header_font = Font(bold=True, color="FFFFFF")
    header_fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")

    sheet.append(list(BAREMO_EXCEL_COLUMNS))
    for col_idx in range(1, len(BAREMO_EXCEL_COLUMNS) + 1):
        cell = sheet.cell(row=1, column=col_idx)
        cell.font = header_font
        cell.fill = header_fill

    if rows:
        for rule in rows:
            sheet.append(
                [
                    str(rule.codigo_pieza),
                    str(rule.severidad_dano),
                    str(rule.accion_oficial),
                    Decimal(rule.horas_chapa_baremo).quantize(_QUANT_2, rounding=ROUND_HALF_UP),
                    Decimal(rule.panos_pintura_baremo).quantize(_QUANT_2, rounding=ROUND_HALF_UP),
                    Decimal(rule.tarifa_hora_chapa_ars).quantize(_QUANT_2, rounding=ROUND_HALF_UP),
                    Decimal(rule.tarifa_pano_pintura_ars).quantize(
                        _QUANT_2, rounding=ROUND_HALF_UP
                    ),
                    rule.version_baremo,
                ]
            )
    else:
        for piece in PieceCode:
            for severity in PhysicalSeverity:
                sheet.append(
                    [
                        piece.value,
                        severity.value,
                        TechnicalAction.REPARAR_Y_PINTAR.value,
                        Decimal("2.00"),
                        Decimal("1.00"),
                        Decimal("40000.00"),
                        Decimal("90000.00"),
                        default_version,
                    ]
                )

    for col_idx, col_name in enumerate(BAREMO_EXCEL_COLUMNS, start=1):
        col_letter = get_column_letter(col_idx)
        width = max(len(col_name) + 4, 24)
        if col_name in {"codigo_pieza", "severidad_dano", "accion_oficial"}:
            width = 42
        sheet.column_dimensions[col_letter].width = width

    ref_sheet = workbook.create_sheet(title="Catalogo_Referencia")
    ref_sheet.append(["Tipo", "Codigo_Oficial", "Descripcion"])
    for col_idx in range(1, 4):
        cell = ref_sheet.cell(row=1, column=col_idx)
        cell.font = header_font
        cell.fill = header_fill

    for piece in PieceCode:
        ref_sheet.append(
            ["codigo_pieza", piece.value, PIECE_DISPLAY_NAMES.get(piece, piece.value)]
        )
    for severity in PhysicalSeverity:
        ref_sheet.append(
            ["severidad_dano", severity.value, severity.value.replace("_", " ").title()]
        )
    for action in TechnicalAction:
        ref_sheet.append(["accion_oficial", action.value, action.value.replace("_", " ").title()])

    ref_sheet.column_dimensions["A"].width = 20
    ref_sheet.column_dimensions["B"].width = 44
    ref_sheet.column_dimensions["C"].width = 42

    buffer = BytesIO()
    workbook.save(buffer)
    workbook.close()
    return buffer.getvalue()


def parse_baremo_excel_bytes(
    raw_bytes: bytes,
    *,
    override_version: str | None = None,
) -> list[ParsedBaremoExcelRow]:
    """Valida y parsea un archivo .xlsx de baremo CESVI aplicando Decimal estricto al centavo."""
    if not raw_bytes:
        raise BaremoExcelValidationError("El archivo Excel enviado está vacío.")
    if len(raw_bytes) > MAX_BAREMO_EXCEL_BYTES:
        raise BaremoExcelValidationError(
            "El archivo Excel excede el límite máximo permitido de 5 MB."
        )
    if not raw_bytes.startswith(_XLSX_ZIP_MAGIC):
        raise BaremoExcelValidationError(
            "Formato inválido: debe subir un archivo Excel válido (.xlsx)."
        )

    cleaned_override_version: str | None = None
    if override_version is not None:
        stripped_override = override_version.strip()
        if stripped_override:
            if len(stripped_override) > 32:
                raise BaremoExcelValidationError(
                    "version_baremo no puede superar los 32 caracteres.",
                    errors=[
                        BaremoExcelImportErrorRow(
                            row=1,
                            column="version_baremo",
                            message="La versión especificada excede 32 caracteres.",
                        )
                    ],
                )
            cleaned_override_version = stripped_override

    default_fallback_version = f"CESVI-AR-{datetime.now(UTC):%Y.%m.%d}"

    try:
        workbook = openpyxl.load_workbook(
            BytesIO(raw_bytes),
            read_only=True,
            data_only=True,
        )
    except Exception as exc:
        raise BaremoExcelValidationError(
            "No se pudo leer el archivo Excel (.xlsx). Verifique que no esté dañado ni encriptado."
        ) from exc

    try:
        if "Baremo_CESVI" in workbook.sheetnames:
            worksheet = workbook["Baremo_CESVI"]
        else:
            worksheet = workbook.active

        if worksheet is None:
            raise BaremoExcelValidationError("El libro Excel no contiene hojas válidas.")

        rows_iter = worksheet.iter_rows(values_only=True)
        try:
            raw_headers = next(rows_iter)
        except StopIteration as exc:
            raise BaremoExcelValidationError(
                "La hoja Excel no contiene encabezados en la fila 1."
            ) from exc

        column_index: dict[str, int] = {}
        for idx, raw_header in enumerate(raw_headers):
            canonical = _normalize_header(raw_header)
            if canonical and canonical not in column_index:
                column_index[canonical] = idx

        missing_cols = [col for col in _REQUIRED_COLUMNS if col not in column_index]
        if missing_cols:
            raise BaremoExcelValidationError(
                "Faltan columnas obligatorias en el Excel CESVI.",
                errors=[
                    BaremoExcelImportErrorRow(
                        row=1,
                        column=col,
                        message=f"Columna obligatoria '{col}' ausente en fila 1.",
                    )
                    for col in missing_cols
                ],
            )

        parsed_rows: list[ParsedBaremoExcelRow] = []
        errors: list[BaremoExcelImportErrorRow] = []
        seen_keys: dict[tuple[PieceCode, PhysicalSeverity, str], int] = {}

        def _append_error(row_num: int, column: str, msg: str) -> None:
            if len(errors) < _MAX_REPORTED_ERRORS:
                errors.append(
                    BaremoExcelImportErrorRow(row=row_num, column=column, message=msg)
                )

        def _cell(row_values: tuple[Any, ...], col_name: str) -> Any:
            idx = column_index.get(col_name)
            if idx is None or idx >= len(row_values):
                return None
            return row_values[idx]

        for row_num, row_values in enumerate(rows_iter, start=2):
            if row_values is None or all(
                cell is None or (isinstance(cell, str) and not cell.strip())
                for cell in row_values
            ):
                continue

            if len(parsed_rows) >= MAX_BAREMO_EXCEL_ROWS:
                _append_error(
                    row_num,
                    "archivo",
                    (
                        f"Se superó el máximo permitido de {MAX_BAREMO_EXCEL_ROWS} "
                        "filas por importación."
                    ),
                )
                break

            row_valid = True

            raw_piece = _cell(row_values, "codigo_pieza")
            piece_str = str(raw_piece).strip().upper() if raw_piece is not None else ""
            try:
                piece = PieceCode(piece_str)
            except ValueError:
                _append_error(
                    row_num,
                    "codigo_pieza",
                    f"Pieza inválida '{raw_piece}'. Consulte la hoja Catalogo_Referencia.",
                )
                row_valid = False
                piece = PieceCode.PIEZA_CAPOT

            raw_sev = _cell(row_values, "severidad_dano")
            sev_str = str(raw_sev).strip().upper() if raw_sev is not None else ""
            try:
                severity = PhysicalSeverity(sev_str)
            except ValueError:
                _append_error(
                    row_num,
                    "severidad_dano",
                    f"Severidad inválida '{raw_sev}'. Consulte la hoja Catalogo_Referencia.",
                )
                row_valid = False
                severity = PhysicalSeverity.RAYON_SUPERFICIAL

            raw_action = _cell(row_values, "accion_oficial")
            action_str = str(raw_action).strip().upper() if raw_action is not None else ""
            try:
                action = TechnicalAction(action_str)
            except ValueError:
                _append_error(
                    row_num,
                    "accion_oficial",
                    f"Acción oficial inválida '{raw_action}'.",
                )
                row_valid = False
                action = TechnicalAction.REPARAR_Y_PINTAR

            parsed_decimals: dict[str, Decimal] = {}
            for dec_col in (
                "horas_chapa_baremo",
                "panos_pintura_baremo",
                "tarifa_hora_chapa_ars",
                "tarifa_pano_pintura_ars",
            ):
                try:
                    parsed_decimals[dec_col] = _parse_non_negative_decimal(
                        _cell(row_values, dec_col),
                        column_name=dec_col,
                    )
                except ValueError as exc:
                    _append_error(row_num, dec_col, str(exc))
                    row_valid = False

            raw_ver = _cell(row_values, "version_baremo")
            if cleaned_override_version is not None:
                row_version = cleaned_override_version
            elif raw_ver is not None and str(raw_ver).strip():
                row_version = str(raw_ver).strip()
                if len(row_version) > 32:
                    _append_error(
                        row_num,
                        "version_baremo",
                        "La versión excede el máximo de 32 caracteres.",
                    )
                    row_valid = False
            else:
                row_version = default_fallback_version

            if not row_valid:
                continue

            dup_key = (piece, severity, row_version)
            if dup_key in seen_keys:
                _append_error(
                    row_num,
                    "codigo_pieza",
                    (
                        f"Combinación duplicada ({piece.value}, {severity.value}, {row_version}); "
                        f"ya declarada en fila {seen_keys[dup_key]}."
                    ),
                )
                continue
            seen_keys[dup_key] = row_num

            parsed_rows.append(
                ParsedBaremoExcelRow(
                    codigo_pieza=piece,
                    severidad_dano=severity,
                    accion_oficial=action,
                    horas_chapa_baremo=parsed_decimals["horas_chapa_baremo"],
                    panos_pintura_baremo=parsed_decimals["panos_pintura_baremo"],
                    tarifa_hora_chapa_ars=parsed_decimals["tarifa_hora_chapa_ars"],
                    tarifa_pano_pintura_ars=parsed_decimals["tarifa_pano_pintura_ars"],
                    version_baremo=row_version,
                )
            )

        if errors:
            raise BaremoExcelValidationError(
                f"El archivo Excel contiene {len(errors)} error(es) de validación.",
                errors=errors,
            )

        if not parsed_rows:
            raise BaremoExcelValidationError(
                "El archivo Excel no contiene filas de reglas CESVI para importar."
            )

        return parsed_rows
    finally:
        workbook.close()
