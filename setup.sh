#!/usr/bin/env bash
# setup.sh — crea el entorno virtual e instala todas las dependencias
# Ejecutar una sola vez desde el directorio del proyecto:
#   bash setup.sh

set -euo pipefail

echo "Creando entorno virtual (.venv)..."
python3 -m venv .venv

echo "Activando entorno virtual..."
source .venv/bin/activate

echo "Instalando dependencias Python..."
pip install --upgrade pip
pip install -r requirements.txt

echo "Instalando Chromium para Playwright..."
playwright install chromium

echo ""
echo "Listo. Para usar el script:"
echo "  source .venv/bin/activate"
echo "  python canva_to_pdf.py <URL> salida.pdf"
