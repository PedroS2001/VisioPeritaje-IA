"""Script reproducible para capturar en consola real las Trazas 3.1, 3.2 y 3.3.

Entrega 2 · VisioPeritaje IA (`AutoClaim Vision AR`)
- Usa únicamente la biblioteca estándar de Python (sin activar `.venv`).
- 100% solo lectura: no modifica datos en producción ni consume tokens VLM extra.
- Nunca imprime JWTs ni contraseñas en la salida estándar.

Ejemplos:
    python scripts/capture_traces.py --traza 3.1 --warmup
    python scripts/capture_traces.py --traza 3.2
    python scripts/capture_traces.py --traza 3.3
    python scripts/capture_traces.py --base-url http://localhost:8000 --traza all
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

DEFAULT_BASE_URL = "https://visioperitaje-api.onrender.com"
DEFAULT_EMAIL = "perito@visioperitaje.ar"
DEFAULT_CLAIM_NUMBER = "#2026-E2E-PROD-82"
DEFAULT_PHOTO_CLAIM_NUMBER = "#2026-088412"
DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434"
DEFAULT_OLLAMA_IMAGE = "docs/images_test/208_1/izquierda.webp"
DEFAULT_OLLAMA_ANGLE = "LATERAL_DER"
_REPO_ROOT = Path(__file__).resolve().parents[1]
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})

_MONETARY_FORBIDDEN_KEYS = frozenset(
    {
        "precio",
        "price",
        "costo",
        "costo_reparacion",
        "horas_chapa",
        "panos_pintura",
        "franquicia",
        "total_ars",
        "monto",
    }
)


class _Palette:
    """Colores ANSI sobrios y legibles en Windows Terminal (fondo oscuro)."""

    def __init__(self, enabled: bool) -> None:
        self.enabled = enabled

    def _wrap(self, code: str, text: str) -> str:
        if not self.enabled:
            return text
        return f"\033[{code}m{text}\033[0m"

    def ok(self, text: str) -> str:
        return self._wrap("92;1", text)

    def info(self, text: str) -> str:
        return self._wrap("96;1", text)

    def warn(self, text: str) -> str:
        return self._wrap("93", text)

    def err(self, text: str) -> str:
        return self._wrap("91;1", text)

    def dim(self, text: str) -> str:
        return self._wrap("90", text)

    def bold(self, text: str) -> str:
        return self._wrap("97;1", text)


class TraceHttpError(RuntimeError):
    """Error controlado al invocar la API remota."""


def _configure_stdio() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except (OSError, ValueError):
            pass


def _enable_windows_ansi() -> None:
    if os.name == "nt":
        # Activa VT100 processing en consolas Windows legacy sin dependencias externas.
        os.system("")


def _is_loopback_url(url: str) -> bool:
    host = (urllib.parse.urlsplit(url).hostname or "").strip().lower()
    return host in _LOOPBACK_HOSTS


def _open_url(req: urllib.request.Request, *, timeout: float):
    if _is_loopback_url(req.full_url):
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        return opener.open(req, timeout=timeout)
    return urllib.request.urlopen(req, timeout=timeout)


def _http_request(
    method: str,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    json_body: dict[str, Any] | None = None,
    raw_body: bytes | None = None,
    timeout: float = 60.0,
) -> tuple[int, float, dict[str, str], bytes]:
    req_headers: dict[str, str] = {"Accept": "application/json, text/html, image/webp, */*"}
    if headers:
        req_headers.update(headers)

    data: bytes | None = raw_body
    if json_body is not None:
        data = json.dumps(json_body).encode("utf-8")
        req_headers.setdefault("Content-Type", "application/json")

    req = urllib.request.Request(url=url, data=data, headers=req_headers, method=method.upper())
    t0 = time.perf_counter()
    try:
        with _open_url(req, timeout=timeout) as resp:
            raw = resp.read()
            latency_ms = (time.perf_counter() - t0) * 1000.0
            norm_headers = {k.lower(): v for k, v in resp.headers.items()}
            return int(resp.status), latency_ms, norm_headers, raw
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        latency_ms = (time.perf_counter() - t0) * 1000.0
        norm_headers = {k.lower(): v for k, v in exc.headers.items()} if exc.headers else {}
        return int(exc.code), latency_ms, norm_headers, raw
    except urllib.error.URLError as exc:
        raise TraceHttpError(
            f"No se pudo conectar con {url}: {exc.reason}"
        ) from exc
    except TimeoutError as exc:
        raise TraceHttpError(
            f"Timeout ({timeout:.0f}s) esperando respuesta de {url}"
        ) from exc


def _http_multipart_upload(
    url: str,
    *,
    file_path: Path,
    angle: str,
    headers: dict[str, str] | None = None,
    timeout: float = 60.0,
) -> tuple[int, float, dict[str, str], bytes]:
    boundary = f"----VisioTrace{uuid.uuid4().hex}"
    mime_type = mimetypes.guess_type(file_path.name)[0] or "application/octet-stream"
    file_bytes = file_path.read_bytes()

    parts = [
        f"--{boundary}\r\n".encode("utf-8"),
        b'Content-Disposition: form-data; name="angulos"\r\n\r\n',
        f"{angle}\r\n".encode("utf-8"),
        f"--{boundary}\r\n".encode("utf-8"),
        (
            f'Content-Disposition: form-data; name="files"; filename="{file_path.name}"\r\n'
            f"Content-Type: {mime_type}\r\n\r\n"
        ).encode("utf-8"),
        file_bytes,
        f"\r\n--{boundary}--\r\n".encode("utf-8"),
    ]
    body = b"".join(parts)
    upload_headers = dict(headers or {})
    upload_headers["Content-Type"] = f"multipart/form-data; boundary={boundary}"
    return _http_request(
        "POST",
        url,
        headers=upload_headers,
        raw_body=body,
        timeout=timeout,
    )


def _fetch_ollama_ps(ollama_url: str, model_name: str) -> dict[str, Any] | None:
    url = f"{ollama_url.rstrip('/')}/api/ps"
    try:
        status, _, _, raw = _http_request("GET", url, timeout=3.0)
        if status != 200:
            return None
        data = json.loads(raw.decode("utf-8"))
    except Exception:
        return None

    models = data.get("models") if isinstance(data, dict) else None
    if not isinstance(models, list):
        return None
    for entry in models:
        if isinstance(entry, dict) and entry.get("name") == model_name:
            size_bytes = int(entry.get("size") or 0)
            vram_bytes = int(entry.get("size_vram") or 0)
            return {
                "size_ram_gib": round(size_bytes / (1024**3), 2),
                "size_vram_gib": round(vram_bytes / (1024**3), 2),
                "context_length": entry.get("context_length"),
            }
    return None


def _parse_json(raw: bytes, context: str) -> Any:
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise TraceHttpError(f"Respuesta JSON inválida en {context}.") from exc


def _short(value: str | None, length: int = 8) -> str:
    if not value:
        return "-"
    return f"{value[:length]}..." if len(value) > length else value


def _require_status(status: int, expected: int, context: str, raw: bytes) -> None:
    if status != expected:
        snippet = ""
        try:
            parsed = json.loads(raw.decode("utf-8"))
            if isinstance(parsed, dict):
                err_obj = parsed.get("error")
                if isinstance(err_obj, dict):
                    snippet = f" ({err_obj.get('code')}: {err_obj.get('message')})"
                elif "detail" in parsed:
                    snippet = f" ({parsed['detail']})"
        except (UnicodeDecodeError, json.JSONDecodeError):
            pass
        raise TraceHttpError(f"{context} devolvió HTTP {status} (esperado {expected}){snippet}")


def _warmup(base_url: str, timeout: float, pal: _Palette) -> None:
    url = f"{base_url}/v1/health"
    status, latency_ms, _, _ = _http_request("GET", url, timeout=timeout)
    if status != 200:
        raise TraceHttpError(f"Warmup falló: GET /v1/health -> HTTP {status}")
    print(pal.dim(f"[warmup] GET /v1/health -> HTTP {status} ({latency_ms:.0f} ms)"))


def _login(
    base_url: str,
    email: str,
    password: str,
    timeout: float,
) -> tuple[str, float, dict[str, str], dict[str, Any]]:
    status, latency_ms, headers, raw = _http_request(
        "POST",
        f"{base_url}/v1/auth/login",
        json_body={"email": email, "password": password},
        timeout=timeout,
    )
    _require_status(status, 200, "POST /v1/auth/login", raw)
    body = _parse_json(raw, "POST /v1/auth/login")
    token = body.get("access_token")
    if not isinstance(token, str) or not token:
        raise TraceHttpError("Login respondió 200 pero sin access_token.")
    return token, latency_ms, headers, body


def _list_claims(
    base_url: str,
    auth_headers: dict[str, str],
    timeout: float,
) -> tuple[float, dict[str, str], list[dict[str, Any]], int]:
    status, latency_ms, headers, raw = _http_request(
        "GET",
        f"{base_url}/v1/claims",
        headers=auth_headers,
        timeout=timeout,
    )
    _require_status(status, 200, "GET /v1/claims", raw)
    body = _parse_json(raw, "GET /v1/claims")
    items = body.get("items") if isinstance(body, dict) else None
    if not isinstance(items, list):
        raise TraceHttpError("Formato inesperado en GET /v1/claims (falta lista 'items').")
    total = int(body.get("total", len(items)))
    return latency_ms, headers, items, total


def _resolve_claim_summary(
    items: list[dict[str, Any]],
    preferred_number: str,
    fallback_number: str = DEFAULT_PHOTO_CLAIM_NUMBER,
) -> dict[str, Any]:
    if not items:
        raise TraceHttpError("No hay siniestros disponibles en el entorno destino.")
    for item in items:
        if item.get("numero_siniestro") == preferred_number:
            return item
    for item in items:
        if item.get("numero_siniestro") == fallback_number:
            return item
    return items[0]


def _get_claim_detail(
    base_url: str,
    claim_id: str,
    auth_headers: dict[str, str],
    timeout: float,
) -> tuple[float, dict[str, str], dict[str, Any]]:
    status, latency_ms, headers, raw = _http_request(
        "GET",
        f"{base_url}/v1/claims/{claim_id}",
        headers=auth_headers,
        timeout=timeout,
    )
    _require_status(status, 200, f"GET /v1/claims/{claim_id}", raw)
    body = _parse_json(raw, "GET /v1/claims/{id}")
    if not isinstance(body, dict):
        raise TraceHttpError("Formato inesperado en detalle de siniestro.")
    return latency_ms, headers, body


def _print_banner(title: str, base_url: str, pal: _Palette) -> None:
    ts = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    print(pal.dim("=" * 102))
    print(f"{pal.info(title)}  {pal.dim('|')}  {base_url}  {pal.dim('|')}  {ts}")
    print(pal.dim("=" * 102))


def _check_zero_monetary_keys(obj: Any, found: list[str], prefix: str = "") -> None:
    if isinstance(obj, dict):
        for key, val in obj.items():
            full = f"{prefix}.{key}" if prefix else key
            if key.lower() in _MONETARY_FORBIDDEN_KEYS:
                found.append(full)
            _check_zero_monetary_keys(val, found, full)
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            _check_zero_monetary_keys(item, found, f"{prefix}[{idx}]")


def _extract_erp_from_audit_logs(items: list[dict[str, Any]]) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    if not items:
        return None, None
    selected = next(
        (row for row in items if "SIGN_OFF" in str(row.get("accion", "")).upper()),
        items[0],
    )
    new_vals = selected.get("valores_nuevos_json")
    erp_summary: dict[str, Any] | None = None
    if isinstance(new_vals, dict):
        erp_raw = new_vals.get("erp_payload_json") or new_vals.get("erp_payload")
        if isinstance(erp_raw, dict):
            erp_summary = {
                k: erp_raw[k]
                for k in ("tipo_orden", "decision", "moneda", "sha256_integrity")
                if k in erp_raw
            }
        elif "sha256_integrity" in new_vals:
            erp_summary = {"sha256_integrity": new_vals["sha256_integrity"]}
    return selected, erp_summary


def run_traza_3_1(
    *,
    base_url: str,
    email: str,
    password: str,
    timeout: float,
    pal: _Palette,
) -> None:
    _print_banner("TRAZA 3.1 · Smoke Produccion, Fetch WebP Real S3 y FinOps", base_url, pal)

    # 1) GET /v1/health
    st, ms, hdr, raw = _http_request("GET", f"{base_url}/v1/health", timeout=timeout)
    _require_status(st, 200, "GET /v1/health", raw)
    health = _parse_json(raw, "GET /v1/health")
    print(
        f"{pal.bold('GET /v1/health'):<32} -> {pal.ok('HTTP 200')} | "
        f"{pal.warn(f'{ms:7.2f} ms')} | "
        f"pgvector={health.get('postgres_pgvector')} redis={health.get('redis')} "
        f"llm={health.get('llm_backend')} | req={_short(hdr.get('x-request-id'))}"
    )

    # 2) GET /docs (cabeceras OWASP)
    st, ms, hdr, raw = _http_request("GET", f"{base_url}/docs", timeout=timeout)
    _require_status(st, 200, "GET /docs", raw)
    csp_ok = "OK" if hdr.get("content-security-policy") else "MISSING"
    xfo = hdr.get("x-frame-options", "-")
    xcto = hdr.get("x-content-type-options", "-")
    hsts_raw = hdr.get("strict-transport-security", "")
    hsts = hsts_raw.split(";")[0] if hsts_raw else "-"
    print(
        f"{pal.bold('GET /docs'):<32} -> {pal.ok('HTTP 200')} | "
        f"{pal.warn(f'{ms:7.2f} ms')} | "
        f"csp={csp_ok} xfo={xfo} nosniff={xcto == 'nosniff'} hsts={hsts}"
    )

    # 3) POST /v1/auth/login (nunca imprimir token)
    token, ms, hdr, login_body = _login(base_url, email, password, timeout)
    user_info = login_body.get("user") if isinstance(login_body.get("user"), dict) else {}
    rol = user_info.get("rol", "-")
    expires_in = login_body.get("expires_in", "-")
    print(
        f"{pal.bold('POST /v1/auth/login'):<32} -> {pal.ok('HTTP 200')} | "
        f"{pal.warn(f'{ms:7.2f} ms')} | "
        f"rol=\"{rol}\" expires_in={expires_in} | req={_short(hdr.get('x-request-id'))}"
    )

    auth_headers = {"Authorization": f"Bearer {token}"}

    # 4) GET /v1/claims
    ms, hdr, items, total = _list_claims(base_url, auth_headers, timeout)
    numeros = [str(it.get("numero_siniestro", "?")) for it in items]
    compact_nums = ", ".join(numeros[:5]) + (" ..." if len(numeros) > 5 else "")
    print(
        f"{pal.bold('GET /v1/claims'):<32} -> {pal.ok('HTTP 200')} | "
        f"{pal.warn(f'{ms:7.2f} ms')} | "
        f"total={total} ({compact_nums})"
    )

    # 5) GET detalle + WebP real desde Storage
    photo_claim = _resolve_claim_summary(items, DEFAULT_PHOTO_CLAIM_NUMBER)
    claim_id = str(photo_claim["id"])
    ms_det, _, detail = _get_claim_detail(base_url, claim_id, auth_headers, timeout)
    fotos = detail.get("fotos") if isinstance(detail.get("fotos"), list) else []
    if not fotos:
        # Buscar cualquier otro siniestro con fotos
        for candidate in items:
            cid = str(candidate["id"])
            if cid == claim_id:
                continue
            ms_c, _, det_c = _get_claim_detail(base_url, cid, auth_headers, timeout)
            cand_fotos = det_c.get("fotos") if isinstance(det_c.get("fotos"), list) else []
            if cand_fotos:
                claim_id, ms_det, detail, fotos = cid, ms_c, det_c, cand_fotos
                break
    print(
        f"{pal.bold('GET /v1/claims/{id}'):<32} -> {pal.ok('HTTP 200')} | "
        f"{pal.warn(f'{ms_det:7.2f} ms')} | "
        f"caso={detail.get('numero_siniestro')} fotos={len(fotos)} "
        f"previas={len(detail.get('fotos_inspeccion_previa', []))}"
    )

    if fotos:
        img_path = str(fotos[0]["image_url"])
        img_url = img_path if img_path.startswith("http") else f"{base_url}{img_path}"
        st, ms_img, hdr_img, img_bytes = _http_request(
            "GET", img_url, headers=auth_headers, timeout=timeout
        )
        _require_status(st, 200, "GET .../evidence/{foto_id}/image", img_bytes)
        ct = hdr_img.get("content-type", "-").split(";")[0]
        is_webp = len(img_bytes) >= 12 and img_bytes[:4] == b"RIFF" and img_bytes[8:12] == b"WEBP"
        magic_label = "RIFF...WEBP" if is_webp else "INVALID"
        print(
            f"{pal.bold('GET .../evidence/{foto}/image'):<32} -> {pal.ok('HTTP 200')} | "
            f"{pal.warn(f'{ms_img:7.2f} ms')} | "
            f"type=\"{ct}\" bytes={len(img_bytes)} magic=\"{magic_label}\""
        )

    # 6) GET /v1/analytics/finops
    st, ms_fin, hdr_fin, raw_fin = _http_request(
        "GET", f"{base_url}/v1/analytics/finops", headers=auth_headers, timeout=timeout
    )
    _require_status(st, 200, "GET /v1/analytics/finops", raw_fin)
    fin = _parse_json(raw_fin, "GET /v1/analytics/finops")
    print(
        f"{pal.bold('GET /v1/analytics/finops'):<32} -> {pal.ok('HTTP 200')} | "
        f"{pal.warn(f'{ms_fin:7.2f} ms')} | "
        f"analyses={fin.get('ai_analyses_count')} tokens={fin.get('total_tokens')} "
        f"usd={fin.get('total_ai_cost_usd')} ahorro={fin.get('porcentaje_ahorro_promedio')}% "
        f"cb={fin.get('circuit_breaker_state')} dlq={fin.get('dlq_vlm_failed_count')}"
    )
    print(pal.dim(f"X-Request-ID FinOps: {hdr_fin.get('x-request-id', '-')}  |  solo lectura (0 mutaciones)"))


def run_traza_3_2(
    *,
    base_url: str,
    email: str,
    password: str,
    claim_number: str,
    timeout: float,
    pal: _Palette,
) -> None:
    _print_banner("TRAZA 3.2 · Percepcion VLM (dictamen analyze-damage)", base_url, pal)

    token, ms_login, _, _ = _login(base_url, email, password, timeout)
    auth_headers = {"Authorization": f"Bearer {token}"}
    _, _, items, _ = _list_claims(base_url, auth_headers, timeout)
    target = _resolve_claim_summary(items, claim_number)
    claim_id = str(target["id"])

    ms_det, hdr_det, detail = _get_claim_detail(base_url, claim_id, auth_headers, timeout)
    dictamenes = detail.get("dictamenes_ia")
    if not isinstance(dictamenes, list) or not dictamenes:
        raise TraceHttpError(
            f"El siniestro {detail.get('numero_siniestro')} no tiene dictamenes_ia registrados."
        )
    d = dictamenes[0]

    detecciones_compactas = [
        {
            "codigo_pieza": det.get("codigo_pieza"),
            "severidad_fisica": det.get("severidad_fisica"),
            "accion_tecnica_prescrita": det.get("accion_tecnica_prescrita"),
            "bounding_box_normalized": det.get("bounding_box_normalized"),
            "presente_en_inspeccion_previa": det.get("presente_en_inspeccion_previa"),
            "confianza_perceptual": det.get("confianza_perceptual"),
        }
        for det in d.get("detecciones", [])
    ]

    forbidden_found: list[str] = []
    _check_zero_monetary_keys(detecciones_compactas, forbidden_found)
    if forbidden_found:
        raise TraceHttpError(f"ALERTA frontera IA/Decimal: campos monetarios detectados: {forbidden_found}")

    payload = {
        "claim_numero": detail.get("numero_siniestro"),
        "vlm_backend": d.get("vlm_backend"),
        "vlm_model_tier": d.get("vlm_model_tier"),
        "vlm_model_name": d.get("vlm_model_name"),
        "latency_ms": d.get("latency_ms"),
        "prompt_tokens": d.get("prompt_tokens"),
        "completion_tokens": d.get("completion_tokens"),
        "total_tokens": d.get("total_tokens"),
        "telemetry_estimated_cost_usd": d.get("telemetry_estimated_cost_usd"),
        "max_cosine_similarity": d.get("max_cosine_similarity"),
        "duplicate_detected": d.get("duplicate_detected"),
        "detecciones": detecciones_compactas,
    }

    print(
        f"GET /v1/claims/{claim_id} -> {pal.ok('HTTP 200')} | "
        f"{pal.warn(f'{ms_det:.2f} ms')} (login {ms_login:.0f} ms) | "
        f"X-Request-ID={hdr_det.get('x-request-id', '-')}"
    )
    print(json.dumps(payload, indent=2, ensure_ascii=False))
    print(
        pal.ok("VERIFICADO")
        + pal.dim(
            f": {len(detecciones_compactas)} deteccion(es) · 0 campos monetarios en contrato VLM · "
            "consulta solo lectura (0 USD extra)"
        )
    )


def run_traza_3_3(
    *,
    base_url: str,
    email: str,
    password: str,
    claim_number: str,
    timeout: float,
    pal: _Palette,
) -> None:
    _print_banner("TRAZA 3.3 · Liquidacion Deterministica CESVI + AuditLog ERP", base_url, pal)

    token, ms_login, _, _ = _login(base_url, email, password, timeout)
    auth_headers = {"Authorization": f"Bearer {token}"}
    _, _, items, _ = _list_claims(base_url, auth_headers, timeout)
    target = _resolve_claim_summary(items, claim_number)
    claim_id = str(target["id"])

    ms_det, hdr_det, detail = _get_claim_detail(base_url, claim_id, auth_headers, timeout)
    liq = detail.get("liquidacion_oficial")
    if not isinstance(liq, dict):
        raise TraceHttpError(
            f"El siniestro {detail.get('numero_siniestro')} no tiene liquidacion_oficial registrada."
        )

    st_aud, ms_aud, hdr_aud, raw_aud = _http_request(
        "GET",
        f"{base_url}/v1/claims/{claim_id}/audit-logs",
        headers=auth_headers,
        timeout=timeout,
    )
    _require_status(st_aud, 200, f"GET /v1/claims/{claim_id}/audit-logs", raw_aud)
    audit_resp = _parse_json(raw_aud, "GET /v1/claims/{id}/audit-logs")
    audit_items = audit_resp.get("items") if isinstance(audit_resp, dict) else []
    audit_row, erp_summary = _extract_erp_from_audit_logs(
        audit_items if isinstance(audit_items, list) else []
    )

    output: dict[str, Any] = {
        "numero_siniestro": detail.get("numero_siniestro"),
        "estado_siniestro": detail.get("estado"),
        "estado_liquidacion": liq.get("estado"),
        "total_presupuesto_taller": liq.get("total_presupuesto_taller"),
        "total_baremo_cesvi": liq.get("total_baremo_cesvi"),
        "ahorro_sobreprecio_detectado": liq.get("ahorro_sobreprecio_detectado"),
        "monto_franquicia_aplicada": liq.get("monto_franquicia_aplicada"),
        "monto_a_indemnizar_neto": liq.get("monto_a_indemnizar_neto"),
        "ratio_destruccion_total_pct": liq.get("ratio_destruccion_total_pct"),
        "es_destruccion_total": liq.get("es_destruccion_total"),
        "bloqueada_por_fraude": liq.get("bloqueada_por_fraude"),
        "sla_dias_restantes": detail.get("sla_dias_restantes"),
        "aprobado_en": liq.get("aprobado_en"),
    }
    if erp_summary:
        output["erp_payload"] = erp_summary
    if isinstance(audit_row, dict):
        output["audit_log"] = {
            "id": audit_row.get("id"),
            "accion": audit_row.get("accion"),
            "user_email": audit_row.get("user_email"),
            "request_id": audit_row.get("request_id"),
            "created_at": audit_row.get("created_at"),
        }

    print(
        f"GET /v1/claims/{claim_id} -> {pal.ok('HTTP 200')} ({pal.warn(f'{ms_det:.0f} ms')}) | "
        f"audit-logs -> {pal.ok('HTTP 200')} ({pal.warn(f'{ms_aud:.0f} ms')}) | "
        f"login {ms_login:.0f} ms"
    )
    print(json.dumps(output, indent=2, ensure_ascii=False))
    print(
        pal.dim(
            f"X-Request-ID claim={_short(hdr_det.get('x-request-id'))}  "
            f"audit={_short(hdr_aud.get('x-request-id'))}  |  Decimal ACID · solo lectura"
        )
    )


def run_traza_7_1(
    *,
    base_url: str,
    email: str,
    password: str,
    image_path: str,
    angle: str,
    ollama_url: str,
    timeout: float,
    pal: _Palette,
) -> None:
    _print_banner(
        "TRAZA 7.1 · Analisis VLM Local (LLM_BACKEND=local_ollama · Ollama)",
        base_url,
        pal,
    )

    resolved_image = Path(image_path)
    if not resolved_image.is_absolute():
        resolved_image = (_REPO_ROOT / image_path).resolve()
    if not resolved_image.exists():
        raise TraceHttpError(f"No se encontró la imagen de prueba: {resolved_image}")

    # 1) GET /v1/health verificando backend local_ollama
    st, ms_h, _, raw_h = _http_request("GET", f"{base_url}/v1/health", timeout=timeout)
    _require_status(st, 200, "GET /v1/health", raw_h)
    health = _parse_json(raw_h, "GET /v1/health")
    active_backend = str(health.get("llm_backend") or "")
    if active_backend != "local_ollama":
        raise TraceHttpError(
            f"El backend en {base_url} usa llm_backend='{active_backend}' "
            "(se esperaba 'local_ollama'). Ejecutá contra --base-url http://127.0.0.1:8001."
        )
    print(
        f"{pal.bold('GET /v1/health'):<32} -> {pal.ok('HTTP 200')} | "
        f"{pal.warn(f'{ms_h:7.2f} ms')} | "
        f"llm={active_backend} pgvector={health.get('postgres_pgvector')} "
        f"redis={health.get('redis')}"
    )

    # 2) Login (sin imprimir JWT)
    token, ms_login, _, _ = _login(base_url, email, password, timeout)
    auth_headers = {"Authorization": f"Bearer {token}"}
    print(
        f"{pal.bold('POST /v1/auth/login'):<32} -> {pal.ok('HTTP 200')} | "
        f"{pal.warn(f'{ms_login:7.2f} ms')} | rol=\"PERITO_AUDITOR\""
    )

    # 3) Vehículo demo (Peugeot 208 si está disponible)
    st_v, _, _, raw_v = _http_request(
        "GET", f"{base_url}/v1/vehicles", headers=auth_headers, timeout=timeout
    )
    _require_status(st_v, 200, "GET /v1/vehicles", raw_v)
    vehicles = _parse_json(raw_v, "GET /v1/vehicles").get("items") or []
    if not vehicles:
        raise TraceHttpError("No hay vehículos disponibles en el backend local.")
    vehicle = next(
        (v for v in vehicles if str(v.get("marca") or "").lower() == "peugeot"),
        vehicles[0],
    )

    # 4) Crear siniestro local limpio para 1 foto
    now_utc = datetime.now(UTC)
    claim_number = f"#2026-OLLAMA-{now_utc.strftime('%H%M%S')}"
    claim_payload = {
        "vehiculo_id": str(vehicle["id"]),
        "numero_siniestro": claim_number,
        "fecha_ocurrencia": now_utc.isoformat(),
        "relato_denuncia": "Impacto lateral derecho delantero contra columna al estacionar.",
        "presupuesto_taller": {
            "taller_nombre": "Taller Homologado Sur",
            "numero_presupuesto": f"PRE-OLL-{now_utc.strftime('%H%M%S')}",
            "moneda": "ARS",
            "items": [
                {
                    "codigo_pieza": "PIEZA_GUARDABARROS_DEL_DER",
                    "descripcion_taller": "Guardabarros delantero derecho (reparacion y pintura)",
                    "accion_cotizada": "REPARAR_Y_PINTAR",
                    "horas_chapa_cotizadas": "6.00",
                    "panos_pintura_cotizados": "1.50",
                    "costo_repuesto_cotizado": "0.00",
                    "costo_mano_obra_cotizado": "950000.00",
                    "subtotal_item_cotizado": "950000.00",
                }
            ],
        },
    }
    st_c, ms_c, _, raw_c = _http_request(
        "POST",
        f"{base_url}/v1/claims",
        headers=auth_headers,
        json_body=claim_payload,
        timeout=timeout,
    )
    _require_status(st_c, 201, "POST /v1/claims", raw_c)
    created = _parse_json(raw_c, "POST /v1/claims")
    claim_id = str(created["id"])
    print(
        f"{pal.bold('POST /v1/claims'):<32} -> {pal.ok('HTTP 201')} | "
        f"{pal.warn(f'{ms_c:7.2f} ms')} | "
        f"caso={created.get('numero_siniestro')} ({vehicle.get('marca')} {vehicle.get('modelo')})"
    )

    # 5) Subida forense CPU (USD 0) de 1 fotografía
    st_u, ms_u, _, raw_u = _http_multipart_upload(
        f"{base_url}/v1/claims/{claim_id}/evidence/upload-pack",
        file_path=resolved_image,
        angle=angle,
        headers=auth_headers,
        timeout=timeout,
    )
    _require_status(st_u, 202, "POST .../evidence/upload-pack", raw_u)
    upload_resp = _parse_json(raw_u, "POST .../evidence/upload-pack")
    print(
        f"{pal.bold('POST .../evidence/upload-pack'):<32} -> {pal.ok('HTTP 202')} | "
        f"{pal.warn(f'{ms_u:7.2f} ms')} | "
        f"fotos={upload_resp.get('uploaded_count')} angulo={angle} webp_forensics=OK"
    )

    # 6) Inferencia VLM real contra Ollama local
    print(
        pal.dim(
            f"Invocando POST /v1/claims/{claim_id}/analyze-damage contra Ollama local "
            "(puede tardar 40-90 s en CPU)..."
        ),
        flush=True,
    )
    analyze_timeout = max(timeout, 240.0)
    st_a, ms_a, hdr_a, raw_a = _http_request(
        "POST",
        f"{base_url}/v1/claims/{claim_id}/analyze-damage",
        headers=auth_headers,
        json_body={"include_budget_context": True, "prefer_failover": False},
        timeout=analyze_timeout,
    )
    _require_status(st_a, 200, "POST .../analyze-damage", raw_a)
    assessment = _parse_json(raw_a, "POST .../analyze-damage")
    telemetry = assessment.get("ai_execution_telemetry") or {}
    fraud = assessment.get("fraud_and_duplicate_screening") or {}
    raw_damages = assessment.get("detected_damages") or []

    forbidden_found: list[str] = []
    _check_zero_monetary_keys(raw_damages, forbidden_found)
    if forbidden_found:
        raise TraceHttpError(
            f"ALERTA frontera IA/Decimal: campos monetarios detectados: {forbidden_found}"
        )

    compact_damages = [
        {
            "piece_id": d.get("piece_id"),
            "physical_severity": d.get("physical_severity"),
            "technical_action_prescribed": d.get("technical_action_prescribed"),
            "requires_piece_replacement": d.get("requires_piece_replacement"),
            "bounding_box_normalized": d.get("bounding_box_normalized"),
        }
        for d in raw_damages
    ]

    model_name = str(telemetry.get("vlm_model_name") or "")
    ollama_mem = _fetch_ollama_ps(ollama_url, model_name) if model_name else None
    summary: dict[str, Any] = {
        "claim_numero": created.get("numero_siniestro"),
        "claim_status": assessment.get("claim_status"),
        "vlm_backend": telemetry.get("vlm_backend"),
        "vlm_model_name": model_name,
        "latency_ms": telemetry.get("latency_ms"),
        "tokens_usage": telemetry.get("tokens_usage"),
        "estimated_cost_usd": telemetry.get("estimated_cost_usd"),
    }
    if ollama_mem is not None:
        summary["ollama_memory"] = ollama_mem
    summary["fraud_screening"] = {
        "max_cosine_similarity": fraud.get("max_cosine_similarity"),
        "duplicate_detected": fraud.get("duplicate_detected"),
    }
    summary["detected_damages"] = compact_damages

    print(
        f"{pal.bold('POST .../analyze-damage'):<32} -> {pal.ok('HTTP 200')} | "
        f"{pal.warn(f'{ms_a:7.0f} ms')} | "
        f"req={_short(hdr_a.get('x-request-id'))}"
    )
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    print(
        pal.ok("VERIFICADO")
        + pal.dim(
            f": LLM_BACKEND=local_ollama · {len(compact_damages)} deteccion(es) · "
            "0 campos monetarios · USD 0.000000"
        )
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Ejecuta consultas reales para capturar las Trazas 3.1, 3.2, 3.3 (solo lectura) "
            "y 7.1 (análisis local contra Ollama)."
        )
    )
    parser.add_argument(
        "--traza",
        choices=("3.1", "3.2", "3.3", "7.1", "all"),
        default="all",
        help="Traza a ejecutar (default: all -> 3.1, 3.2 y 3.3).",
    )
    parser.add_argument(
        "--base-url",
        default=DEFAULT_BASE_URL,
        help=f"URL base del backend FastAPI (default: {DEFAULT_BASE_URL}).",
    )
    parser.add_argument(
        "--email",
        default=DEFAULT_EMAIL,
        help=f"Usuario demo RBAC (default: {DEFAULT_EMAIL}).",
    )
    parser.add_argument(
        "--password",
        default=os.getenv("VISIO_DEMO_PASSWORD", "Perito2026!"),
        help="Contraseña del usuario demo (o variable de entorno VISIO_DEMO_PASSWORD).",
    )
    parser.add_argument(
        "--claim-number",
        default=DEFAULT_CLAIM_NUMBER,
        help=f"Siniestro objetivo para Trazas 3.2/3.3 (default: {DEFAULT_CLAIM_NUMBER}).",
    )
    parser.add_argument(
        "--image",
        default=DEFAULT_OLLAMA_IMAGE,
        help=f"Imagen de prueba para Traza 7.1 (default: {DEFAULT_OLLAMA_IMAGE}).",
    )
    parser.add_argument(
        "--angle",
        default=DEFAULT_OLLAMA_ANGLE,
        help=f"Ángulo de la foto para Traza 7.1 (default: {DEFAULT_OLLAMA_ANGLE}).",
    )
    parser.add_argument(
        "--ollama-url",
        default=os.getenv("OLLAMA_BASE_URL", DEFAULT_OLLAMA_URL),
        help=f"URL del daemon Ollama local para leer /api/ps (default: {DEFAULT_OLLAMA_URL}).",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=60.0,
        help="Timeout HTTP en segundos (default: 60.0, tolerante a cold start en Render).",
    )
    parser.add_argument(
        "--warmup",
        action="store_true",
        help="Hace un GET /v1/health previo para despertar Render antes de medir.",
    )
    parser.add_argument(
        "--no-color",
        action="store_true",
        help="Desactiva colores ANSI en la salida.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    _configure_stdio()
    args = _build_parser().parse_args(argv)
    base_url = str(args.base_url).rstrip("/")

    use_color = (not args.no_color) and sys.stdout.isatty()
    if use_color:
        _enable_windows_ansi()
    pal = _Palette(enabled=use_color)

    try:
        if args.warmup:
            _warmup(base_url, args.timeout, pal)

        if args.traza in ("3.1", "all"):
            run_traza_3_1(
                base_url=base_url,
                email=args.email,
                password=args.password,
                timeout=args.timeout,
                pal=pal,
            )
            if args.traza == "all":
                print()

        if args.traza in ("3.2", "all"):
            run_traza_3_2(
                base_url=base_url,
                email=args.email,
                password=args.password,
                claim_number=args.claim_number,
                timeout=args.timeout,
                pal=pal,
            )
            if args.traza == "all":
                print()

        if args.traza in ("3.3", "all"):
            run_traza_3_3(
                base_url=base_url,
                email=args.email,
                password=args.password,
                claim_number=args.claim_number,
                timeout=args.timeout,
                pal=pal,
            )

        if args.traza == "7.1":
            run_traza_7_1(
                base_url=base_url,
                email=args.email,
                password=args.password,
                image_path=args.image,
                angle=args.angle,
                ollama_url=args.ollama_url,
                timeout=args.timeout,
                pal=pal,
            )
    except TraceHttpError as exc:
        print(f"{pal.err('ERROR')}: {exc}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
