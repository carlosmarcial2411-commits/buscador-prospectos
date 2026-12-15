"""Exporta la lista de llamadas a Excel o CSV, con la atribución de cada fuente.

Dos modos:
- Interno (por defecto): todo lo que tenés, con estados y notas, para tu propio trabajo.
- Entrega a un cliente (`entrega=True`): solo datos de fuentes abiertas que se pueden
  entregar (OpenStreetMap y Overture), sin notas internas, con la fuente de cada dato,
  la fecha de verificación y una hoja con las licencias.
"""

import csv
from datetime import UTC, datetime
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from prospectos.models import Prospecto
from prospectos.osm import ATRIBUCION_OSM
from prospectos.overture import ATRIBUCION_FOURSQUARE, ATRIBUCION_OVERTURE
from prospectos.servicio import FUENTES_ENTREGABLES, NOMBRE_FUENTE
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
COLUMNAS_ENTREGA = (
    ("Negocio", "nombre", 34),
    ("Teléfono", "telefono", 16),
    ("Email", "email", 30),
    ("Sitio web", "sitio_web", 30),
    ("Dirección", "direccion", 40),
    ("Rubro", "rubro", 16),
    ("Ciudad", "ciudad", 16),
    ("Puntaje", "puntaje", 9),
    ("Por qué el puntaje", "motivos_puntaje", 50),
    ("Fuente de los datos", "nombre_fuente", 24),
    ("Email publicado en", "email_fuente", 30),
    ("Verificado el", "verificado_el", 14),
)
ESTADOS_FUERA_DE_ENTREGA = ("no_contactar", "descartado")

# Entregas en inglés, para clientes de EE. UU.
ENCABEZADOS_EN = {
    "Negocio": "Business",
    "Teléfono": "Phone",
    "Email": "Email",
    "Sitio web": "Website",
    "Dirección": "Address",
    "Rubro": "Niche",
    "Ciudad": "City",
    "Puntaje": "Score",
    "Por qué el puntaje": "Why this score",
    "Fuente de los datos": "Data source",
    "Email publicado en": "Email published at",
    "Verificado el": "Verified on",
}
MOTIVOS_EN = {
    "tiene teléfono": "has a phone number",
    "nombre en español o apellido hispano": "Spanish business name or Hispanic surname",
    "sin sitio web: poca atención digital": "no website: low online presence",
    "negocio chico, menos de 30 reseñas": "small business, under 30 reviews",
    "mail de contacto disponible": "contact email available",
    "el negocio no figura como operativo": "business not listed as operating",
}
TEXTOS_EN = {
    "Overture Maps (no figura en su web)": "Overture Maps (not shown on its website)",
    "Foursquare vía Overture Maps": "Foursquare via Overture Maps",
    # Rubros más comunes
    "limpieza": "Cleaning services",
    "jardineria": "Landscaping",
    "jardinería": "Landscaping",
    "techos": "Roofing",
    "pintura": "Painting",
    "construccion": "Construction",
    "construcción": "Construction",
    "plomeria": "Plumbing",
    "plomería": "Plumbing",
    "electricidad": "Electrical",
    "aire acondicionado": "HVAC",
}
ATRIBUCIONES_EN = {
    ATRIBUCION_OVERTURE: (
        "Business data: © Overture Maps Foundation, licensed under CDLA Permissive 2.0 "
        "(https://cdla.dev/permissive-2-0/)."
    ),
    ATRIBUCION_FOURSQUARE: (
        "Includes Foursquare Open Source Places data distributed by Overture Maps, licensed "
        "under Apache 2.0 (https://www.apache.org/licenses/LICENSE-2.0). The data was filtered "
        "and normalized for this list on the generation date."
    ),
    f"Datos de negocios: {ATRIBUCION_OSM}.": (
        "Business data: © OpenStreetMap contributors, licensed under ODbL "
        "(https://opendatacommons.org/licenses/odbl/)."
    ),
}


def _en(valor):
    """Traduce al inglés los textos fijos que genera el programa."""
    if not isinstance(valor, str):
        return valor
    if valor in TEXTOS_EN:
        return TEXTOS_EN[valor]
    for es, en in MOTIVOS_EN.items():
        valor = valor.replace(es, en)
    return valor


def _valor(p: Prospecto, campo: str):
    if campo == "nombre_fuente":
        return NOMBRE_FUENTE.get(p.fuente, p.fuente)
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
    if fuentes & {"overture", "overture_fsq"}:
        textos.append(ATRIBUCION_OVERTURE)
    if "overture_fsq" in fuentes:
        textos.append(ATRIBUCION_FOURSQUARE)
    return textos


def para_entrega(
    prospectos: list[Prospecto], solo_verificados: bool = False
) -> tuple[list[Prospecto], int]:
    """Filtra lo que se puede entregar a un cliente. Devuelve (entregables, excluidos)."""
    entregables = [
        p
        for p in prospectos
        if p.fuente in FUENTES_ENTREGABLES
        and p.estado not in ESTADOS_FUERA_DE_ENTREGA
        and p.nombre
        and (p.verificado_el is not None or not solo_verificados)
    ]
    return entregables, len(prospectos) - len(entregables)


def exportar(
    prospectos: list[Prospecto],
    archivo: Path,
    entrega: bool = False,
    solo_verificados: bool = False,
    ingles: bool = False,
) -> tuple[Path, int, int]:
    """Escribe el archivo. Devuelve (archivo, filas exportadas, filas excluidas).

    `ingles` (solo con `entrega`) escribe encabezados, motivos y licencias en inglés.
    """
    excluidos = 0
    if entrega:
        prospectos, excluidos = para_entrega(prospectos, solo_verificados)
        columnas = COLUMNAS_ENTREGA
    else:
        prospectos = [p for p in prospectos if p.estado != "no_contactar"]
        columnas = COLUMNAS
    ingles = ingles and entrega
    fecha = f"{'Generated on' if ingles else 'Generado el'} {datetime.now(UTC):%Y-%m-%d}"
    titulos = [ENCABEZADOS_EN.get(c[0], c[0]) if ingles else c[0] for c in columnas]
    textos_licencia = [ATRIBUCIONES_EN.get(t, t) if ingles else t for t in atribuciones(prospectos)]

    def fila(p: Prospecto) -> list:
        valores = [_valor(p, c[1]) for c in columnas]
        return [_en(v) for v in valores] if ingles else valores

    if archivo.suffix.lower() == ".csv":
        with archivo.open("w", newline="", encoding="utf-8-sig") as f:
            escritor = csv.writer(f)
            escritor.writerow(titulos)
            for p in prospectos:
                escritor.writerow(fila(p))
            escritor.writerow([])
            for texto in textos_licencia:
                escritor.writerow([texto])
            escritor.writerow([fecha])
        return archivo, len(prospectos), excluidos

    libro = Workbook()
    hoja = libro.active
    hoja.title = "Leads" if ingles else "Prospectos"
    hoja.append(titulos)
    for celda in hoja[1]:
        celda.font = Font(bold=True, color="FFFFFF")
        celda.fill = PatternFill("solid", fgColor="1F4E78")
    for p in prospectos:
        hoja.append(fila(p))
    for i, (_, _, ancho) in enumerate(columnas, start=1):
        hoja.column_dimensions[get_column_letter(i)].width = ancho
    hoja.freeze_panes = "B2" if entrega else "C2"
    hoja.auto_filter.ref = f"A1:{get_column_letter(len(columnas))}{len(prospectos) + 1}"
    if entrega:
        licencias = libro.create_sheet("Sources and licenses" if ingles else "Fuentes y licencias")
        licencias.column_dimensions["A"].width = 140
        for texto in [*textos_licencia, "", fecha]:
            licencias.append([texto])
    else:
        hoja.append([])
        for texto in textos_licencia:
            hoja.append([texto])
        hoja.append([fecha])
    libro.save(archivo)
    return archivo, len(prospectos), excluidos
