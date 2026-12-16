"""Script automatizado de auditoría de seguridad OWASP y cero secretos (Entrega 2)."""

from __future__ import annotations

import argparse
import ast
import json
import re
import subprocess
import sys
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]

_BINARY_SUFFIXES = frozenset(
    {
        ".png",
        ".jpg",
        ".jpeg",
        ".webp",
        ".gif",
        ".ico",
        ".pdf",
        ".docx",
        ".xlsx",
        ".woff",
        ".woff2",
        ".ttf",
        ".pyc",
        ".pyo",
        ".zip",
    }
)

_SECRET_REGEXES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("google_api_key", re.compile(r"AIza[0-9A-Za-z\-_]{35}")),
    ("sk_api_key", re.compile(r"sk-(?:proj-|ant-)?[A-Za-z0-9\-_]{20,}")),
    ("github_token", re.compile(r"gh[pousr]_[A-Za-z0-9]{36,}")),
    ("aws_access_key", re.compile(r"AKIA[0-9A-Z]{16}")),
    (
        "private_key_block",
        re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY-----"),
    ),
)

_LITERAL_SECRET_ASSIGN_RE = re.compile(
    r"""\b(GEMINI_API_KEY|JWT_SECRET_KEY)\b\s*[:=]\s*["']([^"']{8,})["']"""
)

_SYNTHETIC_ALLOW_MARKERS = (
    "dummy",
    "testkey",
    "example",
    "placeholder",
    "change_me",
    "your_",
    "fake_",
)

_MONETARY_VISION_FIELDS = (
    "precio",
    "price",
    "costo_reparacion",
    "horas_chapa",
    "panos_pintura",
    "franquicia",
    "total_ars",
    "total_loss",
)


@dataclass(slots=True)
class AuditCheckResult:
    """Resultado individual de una comprobación de auditoría OWASP."""

    category: str
    name: str
    passed: bool
    detail: str


def _configure_utf8_stdio() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")


def _get_tracked_files(repo_root: Path) -> list[Path]:
    proc = subprocess.run(
        ["git", "ls-files", "-z"],
        cwd=repo_root,
        capture_output=True,
        check=True,
    )
    raw_items = proc.stdout.decode("utf-8", errors="replace").split("\x00")
    return [repo_root / item for item in raw_items if item]


def _is_sensitive_tracked_path(rel_posix: str) -> bool:
    name = rel_posix.rsplit("/", maxsplit=1)[-1]
    lower = rel_posix.lower()
    if name == ".env" or (name.startswith(".env.") and name != ".env.example"):
        return True
    if lower.endswith((".pem", ".key", ".p12", ".pfx")) or name == "id_rsa":
        return True
    if lower == "secrets" or lower.startswith("secrets/") or "/secrets/" in lower:
        return True
    return False


def _run_repo_hygiene_checks(repo_root: Path) -> list[AuditCheckResult]:
    results: list[AuditCheckResult] = []
    tracked_files = _get_tracked_files(repo_root)
    rel_paths = [p.relative_to(repo_root).as_posix() for p in tracked_files]

    # 1. .gitignore
    gitignore_path = repo_root / ".gitignore"
    gitignore_text = gitignore_path.read_text(encoding="utf-8") if gitignore_path.exists() else ""
    gitignore_lines = {line.strip() for line in gitignore_text.splitlines()}
    required_ignores = (".env", ".env.*", "*.pem", "*.key", "secrets/")
    missing_ignores = [item for item in required_ignores if item not in gitignore_lines]
    results.append(
        AuditCheckResult(
            category="API3_HYGIENE",
            name="gitignore_blocks_secrets",
            passed=not missing_ignores,
            detail=(
                "Reglas .env/.env.*/*.pem/*.key/secrets/ presentes en .gitignore"
                if not missing_ignores
                else f"Faltan reglas en .gitignore: {', '.join(missing_ignores)}"
            ),
        )
    )

    # 2. Cero archivos sensibles rastreados en Git
    sensitive_paths = [rel for rel in rel_paths if _is_sensitive_tracked_path(rel)]
    results.append(
        AuditCheckResult(
            category="API3_HYGIENE",
            name="zero_sensitive_tracked_files",
            passed=not sensitive_paths,
            detail=(
                f"0 archivos sensibles entre {len(rel_paths)} archivos rastreados"
                if not sensitive_paths
                else f"Archivos sensibles rastreados: {', '.join(sensitive_paths)}"
            ),
        )
    )

    # 3. .env.example usa placeholders seguros
    env_example_path = repo_root / ".env.example"
    env_example_text = (
        env_example_path.read_text(encoding="utf-8") if env_example_path.exists() else ""
    )
    has_placeholders = (
        "CHANGE_ME_GENERATE_WITH_OPENSSL_RAND_HEX_32" in env_example_text
        and "YOUR_GEMINI_API_KEY_HERE" in env_example_text
    )
    env_real_secret = any(pat.search(env_example_text) for _, pat in _SECRET_REGEXES)
    results.append(
        AuditCheckResult(
            category="API3_HYGIENE",
            name="env_example_placeholders_only",
            passed=env_example_path.exists() and has_placeholders and not env_real_secret,
            detail=(
                ".env.example presente con placeholders seguros y sin credenciales reales"
                if env_example_path.exists() and has_placeholders and not env_real_secret
                else ".env.example ausente o con valores inseguros"
            ),
        )
    )

    # 4. Escaneo de secretos reales en archivos de texto rastreados
    secret_findings: list[str] = []
    for abs_path, rel_posix in zip(tracked_files, rel_paths, strict=True):
        if not abs_path.is_file() or abs_path.suffix.lower() in _BINARY_SUFFIXES:
            continue
        text = abs_path.read_text(encoding="utf-8", errors="ignore")
        allow_synthetic = (
            rel_posix.startswith("backend/tests/")
            or rel_posix == "scripts/security_audit_check.py"
        )
        for lineno, line in enumerate(text.splitlines(), start=1):
            lowered_line = line.lower()
            for label, pattern in _SECRET_REGEXES:
                for match in pattern.finditer(line):
                    token_lower = match.group(0).lower()
                    if allow_synthetic and any(
                        marker in lowered_line or marker in token_lower
                        for marker in _SYNTHETIC_ALLOW_MARKERS
                    ):
                        continue
                    secret_findings.append(f"{rel_posix}:{lineno} ({label})")

            if (
                rel_posix.startswith("backend/app/")
                or rel_posix.startswith("frontend/src/")
            ):
                assign_match = _LITERAL_SECRET_ASSIGN_RE.search(line)
                if assign_match:
                    val_lower = assign_match.group(2).lower()
                    if not any(marker in val_lower for marker in _SYNTHETIC_ALLOW_MARKERS):
                        secret_findings.append(
                            f"{rel_posix}:{lineno} (literal_{assign_match.group(1)})"
                        )

    results.append(
        AuditCheckResult(
            category="API3_HYGIENE",
            name="zero_hardcoded_secrets_in_git",
            passed=not secret_findings,
            detail=(
                "0 claves reales detectadas en archivos rastreados"
                if not secret_findings
                else f"Posibles secretos detectados: {', '.join(secret_findings[:10])}"
            ),
        )
    )

    # 5. Frontend libre de referencias a variables secretas del servidor
    frontend_dir = repo_root / "frontend" / "src"
    forbidden_fe_vars = (
        "GEMINI_API_KEY",
        "JWT_SECRET_KEY",
        "DATABASE_URL",
        "S3_SECRET_KEY",
        "POSTGRES_PASSWORD",
    )
    fe_findings: list[str] = []
    if frontend_dir.exists():
        for fe_file in sorted(frontend_dir.rglob("*")):
            if not fe_file.is_file():
                continue
            fe_text = fe_file.read_text(encoding="utf-8", errors="ignore")
            for var_name in forbidden_fe_vars:
                if var_name in fe_text:
                    fe_findings.append(f"{fe_file.relative_to(repo_root).as_posix()}:{var_name}")
    results.append(
        AuditCheckResult(
            category="API3_HYGIENE",
            name="frontend_free_of_server_secrets",
            passed=frontend_dir.exists() and not fe_findings,
            detail=(
                "frontend/src no referencia secretos de backend"
                if frontend_dir.exists() and not fe_findings
                else f"Referencias prohibidas en frontend: {', '.join(fe_findings)}"
            ),
        )
    )
    return results


def _check_settlement_ast_no_float(settlement_path: Path) -> tuple[bool, str]:
    source = settlement_path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(settlement_path))
    violations: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, float):
            violations.append(f"linea {node.lineno}: literal float {node.value!r}")
        elif isinstance(node, ast.Name) and node.id == "float":
            violations.append(f"linea {node.lineno}: referencia a float")
    if violations:
        return False, f"Uso de float detectado: {', '.join(violations[:5])}"
    return True, "AST limpio: 0 referencias o literales float en settlement_engine.py"


def _run_static_owasp_checks(repo_root: Path) -> list[AuditCheckResult]:
    results: list[AuditCheckResult] = []

    # Vector LLM01
    sanitizer_path = repo_root / "backend/app/services/vlm/sanitizer.py"
    sanitizer_text = sanitizer_path.read_text(encoding="utf-8")
    llm01_sanitizer_ok = all(
        token in sanitizer_text
        for token in (
            "<untrusted_document_text>",
            "SYSTEM_PROMPT_PERITAJE_VISUAL",
            "def sanitize_untrusted_text(",
        )
    )
    results.append(
        AuditCheckResult(
            category="LLM01",
            name="vlm_prompt_sanitizer_present",
            passed=llm01_sanitizer_ok,
            detail="sanitizer.py encapsula texto externo en <untrusted_document_text>",
        )
    )

    vision_path = repo_root / "backend/app/schemas/vision.py"
    vision_text = vision_path.read_text(encoding="utf-8")
    vision_tree = ast.parse(vision_text, filename=str(vision_path))
    vision_field_names: set[str] = set()
    for node in ast.walk(vision_tree):
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            vision_field_names.add(node.target.id)
    leaked_monetary = [f for f in _MONETARY_VISION_FIELDS if f in vision_field_names]
    vision_ok = 'extra="forbid"' in vision_text and not leaked_monetary
    results.append(
        AuditCheckResult(
            category="LLM01",
            name="vision_schema_forbids_extra_and_money",
            passed=vision_ok,
            detail=(
                "vision.py aplica ConfigDict(extra='forbid') con 0 campos monetarios"
                if vision_ok
                else f"Violación en vision.py: campos={leaked_monetary}"
            ),
        )
    )

    budget_ocr_path = repo_root / "backend/app/services/budget_ocr.py"
    budget_ocr_text = budget_ocr_path.read_text(encoding="utf-8")
    ocr_ok = "sanitize_untrusted_text" in budget_ocr_text
    results.append(
        AuditCheckResult(
            category="LLM01",
            name="budget_ocr_uses_sanitizer",
            passed=ocr_ok,
            detail="budget_ocr.py sanitiza y encapsula texto OCR contra LLM01",
        )
    )

    # Vector API3
    main_path = repo_root / "backend/app/main.py"
    main_text = main_path.read_text(encoding="utf-8")
    required_headers = (
        "X-Content-Type-Options",
        "X-Frame-Options",
        "Referrer-Policy",
        "Content-Security-Policy",
        "Permissions-Policy",
        "Cache-Control",
        "Strict-Transport-Security",
    )
    missing_hdrs = [h for h in required_headers if h not in main_text]
    has_global_handler = (
        "@application.exception_handler(Exception)" in main_text
        and "traceback.format_exc" not in main_text
    )
    results.append(
        AuditCheckResult(
            category="API3",
            name="main_security_headers_and_safe_500",
            passed=has_global_handler and not missing_hdrs,
            detail=(
                "main.py registra handler 500 seguro y las 7 cabeceras OWASP"
                if has_global_handler and not missing_hdrs
                else f"Faltan controles en main.py: {missing_hdrs}"
            ),
        )
    )

    migration_path = repo_root / "backend/alembic/versions/0001_initial_schema.py"
    migration_text = migration_path.read_text(encoding="utf-8")
    rls_ok = (
        "ENABLE ROW LEVEL SECURITY" in migration_text
        and "FORCE ROW LEVEL SECURITY" in migration_text
    )
    results.append(
        AuditCheckResult(
            category="API3",
            name="alembic_rls_enable_and_force",
            passed=rls_ok,
            detail="0001_initial_schema.py habilita y fuerza RLS multi-tenant",
        )
    )

    settlement_ok, settlement_detail = _check_settlement_ast_no_float(
        repo_root / "backend/app/services/settlement_engine.py"
    )
    results.append(
        AuditCheckResult(
            category="API3",
            name="settlement_engine_zero_float_ast",
            passed=settlement_ok,
            detail=settlement_detail,
        )
    )

    # Vector Privacidad (Ley 25.326)
    logging_text = (repo_root / "backend/app/core/logging.py").read_text(encoding="utf-8")
    forensics_text = (repo_root / "backend/app/services/forensics.py").read_text(encoding="utf-8")
    privacy_ok = (
        "def mask_pii(" in logging_text
        and "class JsonFormatter" in logging_text
        and "pii_rostros_difuminados" in forensics_text
        and "1024" in forensics_text
    )
    results.append(
        AuditCheckResult(
            category="PRIVACY",
            name="pii_masking_and_face_blur_controls",
            passed=privacy_ok,
            detail="logging.py (mask_pii/JsonFormatter) y forensics.py (blur PII) presentes",
        )
    )

    # Vector API4
    rate_limit_text = (repo_root / "backend/app/core/rate_limit.py").read_text(encoding="utf-8")
    config_text = (repo_root / "backend/app/core/config.py").read_text(encoding="utf-8")
    api4_ok = (
        "_REDIS_FIXED_WINDOW_LUA" in rate_limit_text
        and "Retry-After" in rate_limit_text
        and "_InMemoryRateLimitStore" in rate_limit_text
        and "max_upload_size_mb: int = 15" in config_text
        and 'vlm_max_cost_per_claim_usd: Decimal = Decimal("0.025")' in config_text
    )
    results.append(
        AuditCheckResult(
            category="API4",
            name="rate_limit_lua_payload_and_finops_caps",
            passed=api4_ok,
            detail="Rate limiter Lua/Redis + fallback memoria + tope 15 MB + USD 0.025 activos",
        )
    )
    return results


def _http_get(
    opener: urllib.request.OpenerDirector,
    url: str,
    *,
    timeout: float,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, str], str]:
    req = urllib.request.Request(url, headers=headers or {}, method="GET")
    try:
        with opener.open(req, timeout=timeout) as resp:
            raw_headers = {k.lower(): v for k, v in resp.headers.items()}
            body = resp.read().decode("utf-8", errors="replace")
            return resp.status, raw_headers, body
    except urllib.error.HTTPError as err:
        raw_headers = {k.lower(): v for k, v in err.headers.items()}
        body = err.read().decode("utf-8", errors="replace")
        return err.code, raw_headers, body


def _missing_standard_owasp_headers(headers: dict[str, str], *, is_https: bool) -> list[str]:
    missing: list[str] = []
    if headers.get("x-content-type-options", "").lower() != "nosniff":
        missing.append("X-Content-Type-Options!=nosniff")
    if headers.get("x-frame-options", "").upper() != "DENY":
        missing.append("X-Frame-Options!=DENY")
    if headers.get("referrer-policy", "").lower() != "strict-origin-when-cross-origin":
        missing.append("Referrer-Policy")
    if "frame-ancestors 'none'" not in headers.get("content-security-policy", "").lower():
        missing.append("Content-Security-Policy(frame-ancestors)")
    if "camera=()" not in headers.get("permissions-policy", "").lower():
        missing.append("Permissions-Policy")
    if is_https and "max-age=31536000" not in headers.get("strict-transport-security", "").lower():
        missing.append("Strict-Transport-Security")
    return missing


def _run_live_http_checks(base_url: str, timeout: float) -> list[AuditCheckResult]:
    results: list[AuditCheckResult] = []
    clean_base = base_url.rstrip("/")
    is_https = clean_base.lower().startswith("https://")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    # 1. GET /v1/health
    try:
        code, hdrs, body = _http_get(
            opener,
            f"{clean_base}/v1/health",
            timeout=timeout,
            headers={"X-Request-ID": "owasp-audit-health"},
        )
        payload = json.loads(body)
        missing = _missing_standard_owasp_headers(hdrs, is_https=is_https)
        if "default-src 'none'" not in hdrs.get("content-security-policy", "").lower():
            missing.append("CSP(default-src 'none')")
        if "no-store" not in hdrs.get("cache-control", "").lower():
            missing.append("Cache-Control(no-store)")
        if hdrs.get("x-request-id") != "owasp-audit-health":
            missing.append("X-Request-ID")
        passed = (
            code == 200
            and payload.get("postgres_pgvector") is True
            and payload.get("redis") is True
            and not missing
        )
        detail = (
            "HTTP 200, postgres_pgvector=true, redis=true y headers OWASP completos"
            if passed
            else f"code={code}, missing={missing}, payload={payload}"
        )
    except Exception as exc:
        passed = False
        detail = f"Error consultando /v1/health: {type(exc).__name__}: {exc}"
    results.append(AuditCheckResult("LIVE_HTTP", "health_and_owasp_headers", passed, detail))

    # 2. GET /docs
    try:
        code, hdrs, _body = _http_get(opener, f"{clean_base}/docs", timeout=timeout)
        missing = _missing_standard_owasp_headers(hdrs, is_https=is_https)
        passed = code == 200 and not missing
        detail = (
            "Swagger /docs HTTP 200 con X-Frame-Options: DENY y CSP frame-ancestors 'none'"
            if passed
            else f"code={code}, missing={missing}"
        )
    except Exception as exc:
        passed = False
        detail = f"Error consultando /docs: {type(exc).__name__}: {exc}"
    results.append(AuditCheckResult("LIVE_HTTP", "swagger_docs_headers", passed, detail))

    # 3. GET /v1/claims sin JWT -> 401 + WWW-Authenticate + JSON tipado sin Traceback
    try:
        code, hdrs, body = _http_get(
            opener,
            f"{clean_base}/v1/claims",
            timeout=timeout,
            headers={"X-Request-ID": "owasp-audit-claims-401"},
        )
        payload = json.loads(body)
        err_obj = payload.get("error", {})
        missing = _missing_standard_owasp_headers(hdrs, is_https=is_https)
        if "no-store" not in hdrs.get("cache-control", "").lower():
            missing.append("Cache-Control(no-store)")
        if hdrs.get("www-authenticate") != "Bearer":
            missing.append("WWW-Authenticate!=Bearer")
        passed = (
            code == 401
            and err_obj.get("code") == "HTTP_401"
            and bool(err_obj.get("request_id"))
            and "Traceback" not in body
            and not missing
        )
        detail = (
            "GET /v1/claims sin token -> HTTP 401 con WWW-Authenticate: Bearer y headers OWASP"
            if passed
            else f"code={code}, missing={missing}, body={body[:160]}"
        )
    except Exception as exc:
        passed = False
        detail = f"Error consultando /v1/claims: {type(exc).__name__}: {exc}"
    results.append(AuditCheckResult("LIVE_HTTP", "unauthenticated_claims_401", passed, detail))

    # 4. GET /v1/analytics/finops sin JWT -> 401 + headers OWASP
    try:
        code, hdrs, _body = _http_get(
            opener,
            f"{clean_base}/v1/analytics/finops",
            timeout=timeout,
        )
        missing = _missing_standard_owasp_headers(hdrs, is_https=is_https)
        passed = code == 401 and not missing
        detail = (
            "GET /v1/analytics/finops sin token -> HTTP 401 y headers OWASP"
            if passed
            else f"code={code}, missing={missing}"
        )
    except Exception as exc:
        passed = False
        detail = f"Error consultando /v1/analytics/finops: {type(exc).__name__}: {exc}"
    results.append(AuditCheckResult("LIVE_HTTP", "unauthenticated_finops_401", passed, detail))

    return results


def main(argv: list[str] | None = None) -> int:
    """Punto de entrada CLI de la auditoría automatizada OWASP."""
    _configure_utf8_stdio()
    parser = argparse.ArgumentParser(
        description="Auditoría automatizada OWASP (LLM01, API3, Privacidad, API4) y cero secretos."
    )
    parser.add_argument(
        "--base-url",
        default="http://127.0.0.1:8000",
        help="URL base del backend FastAPI en vivo (default: http://127.0.0.1:8000).",
    )
    parser.add_argument(
        "--skip-live",
        action="store_true",
        help="Omite las verificaciones HTTP en vivo (útil en CI estático sin servidor).",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=5.0,
        help="Timeout HTTP por solicitud en segundos (default: 5.0).",
    )
    parser.add_argument(
        "--json-out",
        type=Path,
        default=None,
        help="Ruta opcional para exportar el reporte completo en JSON.",
    )
    args = parser.parse_args(argv)

    checks: list[AuditCheckResult] = []
    checks.extend(_run_repo_hygiene_checks(_REPO_ROOT))
    checks.extend(_run_static_owasp_checks(_REPO_ROOT))
    if not args.skip_live:
        checks.extend(_run_live_http_checks(args.base_url, args.timeout))

    total = len(checks)
    passed_count = sum(1 for item in checks if item.passed)
    failed_count = total - passed_count

    print(f"=== VisioPeritaje IA · Auditoría OWASP ({datetime.now(UTC).isoformat()}) ===")
    for item in checks:
        status_tag = "PASS" if item.passed else "FAIL"
        print(f"[{status_tag}] [{item.category}] {item.name}: {item.detail}")
    print(f"Resumen: {passed_count}/{total} checks OK ({failed_count} fallos)")

    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        report = {
            "generated_at_utc": datetime.now(UTC).isoformat(),
            "base_url": None if args.skip_live else args.base_url,
            "skip_live": bool(args.skip_live),
            "summary": {
                "total": total,
                "passed": passed_count,
                "failed": failed_count,
                "ok": failed_count == 0,
            },
            "checks": [asdict(item) for item in checks],
        }
        args.json_out.write_text(
            json.dumps(report, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

    return 0 if failed_count == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
