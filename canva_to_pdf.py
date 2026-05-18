#!/usr/bin/env python3
"""
canva_to_pdf.py — Convierte una presentación pública de Canva a PDF.

Canva renderiza un slide a la vez via hash de URL (#1, #2, …).
Al superar el último slide, Canva redirige de vuelta a #1 — esa es la
señal de parada. Los slides se capturan en paralelo (chunks de N workers).

Uso:
    python canva_to_pdf.py <URL> [SALIDA.pdf] [opciones]

Opciones:
    --concurrent N    Slides capturados en paralelo (default: 6)
    --headless false  Abre el navegador visible (debug)
    --dump-dom        Guarda canva_dom_dump.html del slide 1
    --timeout N       Timeout de carga por slide en segundos (default: 15)
    --slide-wait N    Pausa extra por slide en segundos (default: 1.5)

Ejemplos:
    python canva_to_pdf.py https://www.canva.com/design/ABC123/view salida.pdf
    python canva_to_pdf.py https://www.canva.com/design/ABC123/view --concurrent 8
    python canva_to_pdf.py https://www.canva.com/design/ABC123/view --headless false
"""

import sys
import argparse
import asyncio
from io import BytesIO
from pathlib import Path

from playwright.async_api import async_playwright, Browser
from pypdf import PdfReader
from PIL import Image

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Convierte una presentación pública de Canva a PDF",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument("url", help="URL pública de Canva")
    parser.add_argument("output", nargs="?", default="presentacion.pdf")
    parser.add_argument("--concurrent", type=int, default=6,
                        help="Slides capturados en paralelo (default: 6)")
    parser.add_argument("--headless", choices=["true", "false"], default="true")
    parser.add_argument("--dump-dom", action="store_true",
                        help="Guarda canva_dom_dump.html del primer slide")
    parser.add_argument("--timeout", type=int, default=15,
                        help="Timeout de carga por slide en segundos (default: 15)")
    parser.add_argument("--slide-wait", type=float, default=2.5,
                        help="Pausa post-JS por slide en segundos (default: 2.5). "
                             "Aumentar si el chrome de Canva sigue visible.")
    return parser.parse_args()


def get_base_url(url: str) -> str:
    """
    Quita el fragmento #N para obtener la URL base.
    Funciona con o sin hash: .../view?params#2 -> .../view?params
    """
    return url.split("#")[0]


# ---------------------------------------------------------------------------
# Captura de un slide (corre en su propio contexto de browser)
# ---------------------------------------------------------------------------

# CSS injection: persiste aunque Canva re-renderice componentes (React/Vue)
_HIDE_CHROME_CSS = """
    header             { display: none !important; }
    .V5ZeDQ._8K36tA   { display: none !important; }
"""

# JS para elementos dinámicos que no podemos fijar con selectores estáticos
# (overlays con z-index alto que varían por presentación)
_HIDE_CHROME_JS = """
() => {
    const hide = el => el && el.style.setProperty('display', 'none', 'important');

    // Barra de navegación inferior — desde el slider hasta su contenedor draggable
    const slider = document.querySelector('[role="slider"][aria-valuemax]');
    if (slider) hide(slider.closest('[draggable="false"]'));

    // Overlays de Canva con z-index alto (watermark, branding)
    for (const el of document.body.children) {
        const zi = parseInt(window.getComputedStyle(el).zIndex, 10);
        if (!isNaN(zi) && zi >= 5) hide(el);
    }
}
"""


async def capture_one(
    browser: Browser,
    base_url: str,
    slide_num: int,
    timeout_ms: int,
    slide_wait: float,
    storage_state: dict | None = None,
) -> tuple[int, bytes | None]:
    """
    Navega al slide N, oculta el chrome de Canva via JS + inactividad del mouse,
    y retorna (slide_num, png_bytes).
    """
    ctx = await browser.new_context(
        viewport={"width": 1920, "height": 1080},
        user_agent=USER_AGENT,
        storage_state=storage_state,  # hereda cookies aceptadas
    )
    page = await ctx.new_page()
    try:
        try:
            await page.goto(
                f"{base_url}#{slide_num}",
                wait_until="domcontentloaded",
                timeout=timeout_ms,
            )
        except Exception:
            pass

        # Esperar a que las imágenes y assets terminen de cargar (networkidle).
        # Timeout corto: si Canva sigue con requests de telemetría, no esperamos forever.
        try:
            await page.wait_for_load_state("networkidle", timeout=6_000)
        except Exception:
            pass

        # 1) CSS injection — persiste aunque React/Vue re-renderice el componente
        await page.add_style_tag(content=_HIDE_CHROME_CSS)

        # 2) JS para overlays dinámicos (z-index alto) que no tienen clase fija
        await page.evaluate(_HIDE_CHROME_JS)

        # 3) Mover el mouse fuera del área de contenido para simular inactividad
        await page.mouse.move(0, 0)

        # 4) Espera final para animaciones de fade-out restantes
        await asyncio.sleep(slide_wait)

        png = await page.screenshot()
        return slide_num, png
    finally:
        await ctx.close()


# ---------------------------------------------------------------------------
# Loop de captura paralela
# ---------------------------------------------------------------------------

async def accept_cookies(page) -> None:
    """Intenta aceptar el popup de cookies de Canva si aparece."""
    selectors = [
        'button:has-text("Accept all")',
        'button:has-text("Accept")',
        'button:has-text("Acepto")',
        'button:has-text("Aceptar")',
        '[data-testid="accept-cookies"]',
        '[aria-label*="cookie" i] button',
        '[class*="cookie" i] button',
        '[id*="cookie" i] button',
    ]
    for sel in selectors:
        try:
            btn = await page.query_selector(sel)
            if btn and await btn.is_visible():
                await btn.click()
                await asyncio.sleep(0.8)
                return
        except Exception:
            continue


async def detect_total_slides(page) -> int | None:
    """
    Lee aria-valuemax del slider de navegación de Canva.
    El DOM expone: <div role="slider" aria-valuemax="38" aria-valuemin="1" ...>
    Retorna el total o None si no se encuentra.
    """
    try:
        value = await page.get_attribute('[role="slider"][aria-valuemax]', "aria-valuemax")
        if value and value.isdigit():
            return int(value)
    except Exception:
        pass
    return None


async def capture_all_slides(
    browser: Browser,
    base_url: str,
    total: int,
    timeout_ms: int,
    slide_wait: float,
    max_concurrent: int,
    storage_state: dict | None = None,
) -> list[bytes]:
    """
    Captura los `total` slides en paralelo usando chunks de max_concurrent tareas.
    El orden final está garantizado por el dict de resultados indexado por slide_num.
    """
    results: dict[int, bytes] = {}

    for chunk_start in range(1, total + 1, max_concurrent):
        chunk = list(range(chunk_start, min(chunk_start + max_concurrent, total + 1)))

        tasks = [
            asyncio.create_task(
                capture_one(browser, base_url, n, timeout_ms, slide_wait, storage_state)
            )
            for n in chunk
        ]

        chunk_results = await asyncio.gather(*tasks, return_exceptions=True)

        for num, result in zip(chunk, chunk_results):
            if isinstance(result, Exception):
                print(f"  [{num}] ERROR: {result}")
                continue
            _, png = result
            if png is not None:
                results[num] = png
                print(f"  [{num}/{total}] OK", flush=True)
            else:
                print(f"  [{num}/{total}] omitido (sin contenido)")

    return [results[i] for i in sorted(results.keys())]


# ---------------------------------------------------------------------------
# PDF
# ---------------------------------------------------------------------------

def screenshots_to_pdf(png_list: list[bytes], output_path: str) -> None:
    """Convierte lista de PNG (bytes) a un único PDF con Pillow, respetando orientación."""
    images = [Image.open(BytesIO(png)).convert("RGB") for png in png_list]

    w, h = images[0].size
    print(f"  Dimensiones de referencia: {w}x{h}px ({'landscape' if w > h else 'portrait'})")

    first, rest = images[0], images[1:]
    first.save(
        output_path,
        "PDF",
        save_all=bool(rest),
        append_images=rest,
        resolution=96,  # 96 DPI -> pagina de w/96 x h/96 pulgadas
    )


def report_result(output_path: str, captured: int) -> None:
    path = Path(output_path)
    if not path.exists() or path.stat().st_size == 0:
        print(f"Error: el PDF no se genero en {path.resolve()}")
        sys.exit(1)
    try:
        pages_in_pdf = len(PdfReader(str(path)).pages)
    except Exception:
        pages_in_pdf = "?"
    print(f"\nPDF guardado: {path.resolve()}")
    print(f"Slides capturados: {captured} | Paginas en PDF: {pages_in_pdf}")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

async def run(args: argparse.Namespace) -> None:
    headless = args.headless != "false"
    base_url = get_base_url(args.url)
    timeout_ms = args.timeout * 1000

    print(f"URL base: {base_url}")
    print(f"Headless: {headless} | Concurrencia: {args.concurrent}\n")

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=headless,
            slow_mo=80 if not headless else 0,
        )

        # Carga inicial con networkidle para que el JS de Canva inicialice
        print("Carga inicial del slide 1...")
        init_ctx = await browser.new_context(
            viewport={"width": 1920, "height": 1080},
            user_agent=USER_AGENT,
        )
        init_page = await init_ctx.new_page()
        try:
            await init_page.goto(f"{base_url}#1", wait_until="networkidle", timeout=60_000)
        except Exception:
            print("  Timeout de carga inicial, continuando...")
        await asyncio.sleep(2)

        # Aceptar cookies para que no aparezcan en las capturas paralelas
        await accept_cookies(init_page)

        if args.dump_dom:
            dom_path = Path("canva_dom_dump.html")
            dom_path.write_text(await init_page.content(), encoding="utf-8")
            print(f"  DOM guardado: {dom_path.resolve()}")

        # Detectar total de slides desde el slider de navegación de Canva
        total = await detect_total_slides(init_page)
        if total:
            print(f"  Total de slides detectado: {total}")
        else:
            print("  No se pudo detectar el total via aria-valuemax.")
            print("  Usa --dump-dom para inspeccionar el DOM y reportar el issue.")
            await init_ctx.close()
            await browser.close()
            sys.exit(1)

        # Guardar cookies/storage para que los contextos paralelos las hereden
        # y el popup de cookies no vuelva a aparecer en cada captura
        storage_state = await init_ctx.storage_state()
        await init_ctx.close()

        print(f"\nCapturando {total} slides en paralelo (max {args.concurrent} concurrentes)...\n")
        png_list = await capture_all_slides(
            browser, base_url, total, timeout_ms, args.slide_wait, args.concurrent,
            storage_state=storage_state,
        )

        await browser.close()

    if not png_list:
        print("Error: no se capturo ningun slide.")
        sys.exit(1)

    print(f"\nGenerando PDF con {len(png_list)} pagina(s)...")
    screenshots_to_pdf(png_list, args.output)
    report_result(args.output, len(png_list))


def main() -> None:
    args = parse_args()
    asyncio.run(run(args))


if __name__ == "__main__":
    main()
