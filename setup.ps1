# setup.ps1 — crea el entorno virtual e instala todas las dependencias
# Ejecutar una sola vez desde el directorio del proyecto:
#   .\setup.ps1

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

Write-Host "Creando entorno virtual (.venv) con Python 3.12..."
# Playwright necesita Python 3.10+ para tener wheels pre-compilados de greenlet en Windows.
# Si 'py -3.12' falla, cambia a la versión que tengas instalada (3.10 o superior).
py -3.12 -m venv .venv

Write-Host "Activando entorno virtual..."
& .\.venv\Scripts\Activate.ps1

Write-Host "Instalando dependencias Python..."
pip install --upgrade pip
pip install -r requirements.txt

Write-Host "Instalando Chromium para Playwright..."
playwright install chromium

Write-Host ""
Write-Host "Listo. Para usar el script:"
Write-Host "  .\.venv\Scripts\Activate.ps1"
Write-Host "  python canva_to_pdf.py <URL> salida.pdf"
