"""
Script Reproducible de Generacion de PDF Oficial - Entrega 2
UTN FRBA · Curso de Inteligencia Artificial para Programadores
Nivel 2: Desarrollo de Software en Co-Work
Proyecto: VisioPeritaje IA (AutoClaim Vision AR)
"""

from __future__ import annotations

import os
import pathlib
import pypdf
from playwright.sync_api import sync_playwright

WORKSPACE = pathlib.Path(__file__).parent.resolve()
HTML_FILE = WORKSPACE / "Entrega_2_VisioPeritaje_IA.html"
OUTPUT_PDF = WORKSPACE / "VisioPeritaje_IA_Entrega_2_Pedro_Seneriz.pdf"


def _launch_browser(playwright):
    try:
        return playwright.chromium.launch(channel="msedge")
    except Exception:
        return playwright.chromium.launch()


def generate_pdf() -> pathlib.Path:
    if not HTML_FILE.exists():
        raise FileNotFoundError(f"No se encuentra el archivo HTML maestro: {HTML_FILE}")

    temp_cover_pdf = WORKSPACE / ".tmp_portada_e2.pdf"
    temp_body_pdf = WORKSPACE / ".tmp_body_e2.pdf"

    print("[1/4] Renderizando Pagina 1 (Portada Oficial + Tabla Obligatoria de Acceso Directo)...")
    with sync_playwright() as p:
        browser = _launch_browser(p)

        page_cover = browser.new_page()
        page_cover.goto(HTML_FILE.as_uri(), wait_until="networkidle")
        page_cover.evaluate("() => document.fonts && document.fonts.ready")
        page_cover.wait_for_timeout(800)
        cover_overflow = page_cover.evaluate(
            """() => {
                const el = document.querySelector('.cover-page');
                if (!el) return null;
                return { scrollHeight: el.scrollHeight, clientHeight: el.clientHeight };
            }"""
        )
        if cover_overflow and cover_overflow["scrollHeight"] > cover_overflow["clientHeight"] + 2:
            raise RuntimeError(
                f"La portada (Pagina 1) desborda verticalmente: {cover_overflow}"
            )
        if cover_overflow:
            print(
                f"      Portada OK: scrollHeight={cover_overflow['scrollHeight']}px / clientHeight={cover_overflow['clientHeight']}px"
            )
        page_cover.pdf(
            path=str(temp_cover_pdf),
            format="A4",
            print_background=True,
            display_header_footer=False,
            page_ranges="1",
            margin={"top": "0", "bottom": "0", "left": "0", "right": "0"},
        )
        page_cover.close()

        print("[2/4] Renderizando Paginas 2+ (Ficha Tecnica y Secciones del Informe)...")
        page_body = browser.new_page()
        page_body.goto(HTML_FILE.as_uri(), wait_until="networkidle")
        page_body.evaluate("() => document.fonts && document.fonts.ready")
        page_body.wait_for_function(
            "() => window.__mermaidReady === true || document.querySelectorAll('.mermaid').length === 0",
            timeout=15000,
        )
        mermaid_status = page_body.evaluate(
            """() => {
                const blocks = Array.from(document.querySelectorAll('.mermaid'));
                const svgs = blocks.map((el) => {
                    const svg = el.querySelector('svg');
                    if (!svg) return { ok: false, w: 0, h: 0 };
                    const r = svg.getBoundingClientRect();
                    return { ok: r.width > 0 && r.height > 0, w: Math.round(r.width), h: Math.round(r.height) };
                });
                return {
                    error: window.__mermaidError || null,
                    count: blocks.length,
                    svgs,
                };
            }"""
        )
        if mermaid_status["error"]:
            raise RuntimeError(f"Error renderizando Mermaid: {mermaid_status['error']}")
        if any(not s["ok"] for s in mermaid_status["svgs"]):
            raise RuntimeError(
                f"Algun diagrama Mermaid no genero SVG valido: {mermaid_status['svgs']}"
            )
        print(
            f"      Mermaid OK: {mermaid_status['count']} diagramas renderizados -> {mermaid_status['svgs']}"
        )
        img_status = page_body.evaluate(
            """() => {
                const imgs = Array.from(document.querySelectorAll('img'));
                const broken = imgs
                    .filter((img) => !img.complete || img.naturalWidth === 0)
                    .map((img) => img.getAttribute('src') || img.alt || 'unknown');
                return { total: imgs.length, broken };
            }"""
        )
        if img_status["broken"]:
            raise RuntimeError(
                f"Algunas imagenes no cargaron correctamente: {img_status['broken']}"
            )
        print(f"      Imagenes OK: {img_status['total']} imagenes verificadas (naturalWidth > 0)")
        page_body.add_style_tag(
            content="""
            @media print {
              .cover-page {
                height: 256mm !important;
                min-height: 256mm !important;
                padding: 8mm !important;
                overflow: hidden !important;
              }
            }
            """
        )
        page_body.wait_for_timeout(800)

        header_html = """
        <div style="font-family: 'Inter', -apple-system, sans-serif; font-size: 7.5pt; color: #64748b; width: 100%; padding: 0 14mm 3px 14mm; display: flex; justify-content: space-between; border-bottom: 1px solid #cbd5e1;">
            <span style="font-weight: 700; color: #1e3a8a;">UTN FRBA · Centro de e-Learning</span>
            <span>Curso IA para Programadores — Entrega 2: Nivel 2 (Co-Work)</span>
            <span style="font-weight: 700; color: #0f172a;">VisioPeritaje IA</span>
        </div>
        """

        footer_html = """
        <div style="font-family: 'Inter', -apple-system, sans-serif; font-size: 7.5pt; color: #64748b; width: 100%; padding: 3px 14mm 0 14mm; display: flex; justify-content: space-between; border-top: 1px solid #cbd5e1;">
            <span>Trabajo de Fin de Ciclo · Aplicación Real y Auditoría de Silicio</span>
            <span>Autor: Pedro Seneriz</span>
            <span>Página <span class="pageNumber"></span> de <span class="totalPages"></span></span>
        </div>
        """

        page_body.pdf(
            path=str(temp_body_pdf),
            format="A4",
            print_background=True,
            display_header_footer=True,
            header_template=header_html,
            footer_template=footer_html,
            margin={"top": "18mm", "bottom": "18mm", "left": "14mm", "right": "14mm"},
        )
        page_body.close()
        browser.close()

    print("[3/4] Ensamblando PDF oficial final...")
    reader_cover = pypdf.PdfReader(str(temp_cover_pdf))
    reader_body = pypdf.PdfReader(str(temp_body_pdf))

    writer = pypdf.PdfWriter()
    writer.add_page(reader_cover.pages[0])
    for idx in range(1, len(reader_body.pages)):
        writer.add_page(reader_body.pages[idx])

    with open(OUTPUT_PDF, "wb") as fh:
        writer.write(fh)

    for tmp in (temp_cover_pdf, temp_body_pdf):
        if tmp.exists():
            os.remove(tmp)

    final_reader = pypdf.PdfReader(str(OUTPUT_PDF))
    size_kb = OUTPUT_PDF.stat().st_size / 1024
    print(f"[4/4] PDF generado exitosamente: {OUTPUT_PDF.name}")
    print(f"      Paginas totales: {len(final_reader.pages)}")
    print(f"      Tamano: {size_kb:.1f} KB")
    return OUTPUT_PDF


if __name__ == "__main__":
    generate_pdf()
