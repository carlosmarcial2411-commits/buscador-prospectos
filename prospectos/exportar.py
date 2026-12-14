"""Exporta la lista de llamadas a Excel o CSV, con la atribución de cada fuente."""

import csv
from datetime import UTC, datetime
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from prospectos.models import Prospecto
from prospectos.osm import ATRIBUCION_OSM
from prospectos.tomtom import ATRIBUCION_TOMTOM

ATRIBUCION_GOOGLE = (
    "Datos de Google Maps: válidos hasta la fecha de la columna 'Datos válidos hasta'."
)
COLUMNAS = (
    ("ID", "id", 6),
    ("Puntaje", "puntaje", 9),
    ("Negocio", "nombre", 34),
    ("Teléfono", "telefono", 16),
    ("Email", "email", 30),
    ("Sitio web", "sitio_web", 30),
    ("Dirección", "direccion", 40),
    ("Rubro", "rubro", 16),
    ("Ciudad", "ciudad", 16),
    ("Fuente", "fuente", 10),
    ("Reseñas", "cant_resenas", 9),
    ("Rating", "rating", 8),
    ("Estado", "estado", 14),
    ("Notas", "notas", 30),
    ("Por qué el puntaje", "motivos_puntaje", 50),
    ("Datos válidos hasta", "datos_google_hasta", 18),
)


def _valor(p: Prospecto, campo: str):
    valor = getattr(p, campo)
    if isinstance(valor, datetime):
        return valor.strftime("%Y-%m-%d")
    return valor


def atribuciones(prospectos: list[Prospecto]) -> list[str]:
    fuentes = {p.fuente for p in prospectos}
    textos = []
    if "google" in fuentes:
        textos.append(ATRIBUCION_GOOGLE)
    if "tomtom" in fuentes:
        textos.append(ATRIBUCION_TOMTOM)
    if "osm" in fuentes:
        textos.append(f"Datos de negocios: {ATRIBUCION_OSM}.")
    return textos


def exportar(prospectos: list[Prospecto], archivo: Path) -> Path:
    prospectos = [p for p in prospectos if p.estado != "no_contactar"]
    if archivo.suffix.lower() == ".csv":
        with archivo.open("w", newline="", encoding="utf-8-sig") as f:
            escritor = csv.writer(f)
            escritor.writerow([c[0] for c in COLUMNAS])
            for p in prospectos:
                escritor.writerow([_valor(p, c[1]) for c in COLUMNAS])
            escritor.writerow([])
            for texto in atribuciones(prospectos):
                escritor.writerow([texto])
        return archivo

    libro = Workbook()
    hoja = libro.active
    hoja.title = "Prospectos"
    hoja.append([c[0] for c in COLUMNAS])
    for celda in hoja[1]:
        celda.font = Font(bold=True, color="FFFFFF")
        celda.fill = PatternFill("solid", fgColor="1F4E78")
    for p in prospectos:
        hoja.append([_valor(p, c[1]) for c in COLUMNAS])
    for i, (_, _, ancho) in enumerate(COLUMNAS, start=1):
        hoja.column_dimensions[get_column_letter(i)].width = ancho
    hoja.freeze_panes = "C2"
    hoja.auto_filter.ref = f"A1:{get_column_letter(len(COLUMNAS))}{len(prospectos) + 1}"
    hoja.append([])
    for texto in atribuciones(prospectos):
        hoja.append([texto])
    hoja.append([f"Generado el {datetime.now(UTC):%Y-%m-%d}"])
    libro.save(archivo)
    return archivo
