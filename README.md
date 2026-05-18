# canva-to-pdf

Convierte una presentación pública de Canva a PDF usando Playwright.

## Cómo funciona

Abre un navegador Chromium headless, navega a cada slide via hash de URL (`#1`, `#2`, …), oculta el chrome de Canva (header, barra de paginación, watermark) y captura cada slide como screenshot. Los slides se capturan en paralelo para mayor velocidad y se ensamblan en un único PDF.

## Instalación

Requiere **Python 3.10+** (probado con 3.12).

**Windows (PowerShell):**
```powershell
.\setup.ps1
```

**Linux / macOS:**
```bash
bash setup.sh
```

Esto crea el entorno virtual `.venv`, instala las dependencias y descarga Chromium.

## Uso

Activar el entorno primero:

```powershell
# Windows
.\.venv\Scripts\Activate.ps1

# Linux / macOS
source .venv/bin/activate
```

Convertir una presentación:

```bash
python canva_to_pdf.py <URL> [SALIDA.pdf]
```

**Ejemplos:**

```bash
# Básico
python canva_to_pdf.py https://www.canva.com/design/ABC123/view salida.pdf

# Más slides en paralelo (más rápido, más RAM)
python canva_to_pdf.py https://www.canva.com/design/ABC123/view salida.pdf --concurrent 10

# Ver el navegador mientras corre (útil para debug)
python canva_to_pdf.py https://www.canva.com/design/ABC123/view --headless false

# Guardar el HTML del slide 1 para inspeccionar el DOM
python canva_to_pdf.py https://www.canva.com/design/ABC123/view --dump-dom
```

## Opciones

| Opción | Default | Descripción |
|---|---|---|
| `--concurrent N` | `6` | Slides capturados en paralelo |
| `--headless` | `true` | `false` abre el navegador visible |
| `--timeout N` | `15` | Timeout de carga por slide (segundos) |
| `--slide-wait N` | `2.5` | Pausa post-JS por slide (segundos). Aumentar si queda chrome visible |
| `--dump-dom` | — | Guarda `canva_dom_dump.html` del slide 1 para debug |

## Dependencias

| Paquete | Uso |
|---|---|
| `playwright` | Automatización del navegador Chromium |
| `Pillow` | Conversión de screenshots PNG a PDF |
| `pypdf` | Verificación de páginas en el PDF final |

## Notas

- La URL puede tener o no el fragmento `#N` al final; el script lo ignora y siempre empieza desde `#1`.
- El total de slides se detecta automáticamente desde el atributo `aria-valuemax` del slider de navegación de Canva.
- Si el popup de cookies aparece, se acepta automáticamente en la carga inicial y las cookies se propagan a todas las capturas paralelas.
- Si el chrome de Canva sigue visible en algún slide, aumentar `--slide-wait` o correr con `--dump-dom` para identificar el selector y reportarlo.
