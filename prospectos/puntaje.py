"""Puntaje de 0 a 100: qué tanto le sirve al negocio una recepcionista virtual.

Las reglas son simples y explicables: cada punto tiene un motivo que se guarda
junto al prospecto, así se puede revisar por qué quedó arriba o abajo.
"""

import re
import unicodedata

ARTICULOS = {"y", "los", "las", "el", "la", "de", "del"}
PALABRAS_FUERTES = {
    "jardineria",
    "limpieza",
    "construccion",
    "pintura",
    "techos",
    "servicios",
    "hermanos",
    "plomeria",
    "remodelacion",
    "mudanzas",
    "cercas",
    "jardines",
    "casas",
    "limpiezas",
    "pintores",
    "techeros",
}


def _normalizar(texto: str) -> str:
    sin_tildes = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    return sin_tildes.lower()


def parece_espanol(nombre: str | None) -> bool:
    if not nombre:
        return False
    if re.search(r"[ñÑáéíóúÁÉÍÓÚ]", nombre):
        return True
    palabras = set(re.findall(r"[a-z]+", _normalizar(nombre)))
    return bool(palabras & PALABRAS_FUERTES) or len(palabras & ARTICULOS) >= 2


def calcular_puntaje(
    *,
    telefono: str | None,
    sitio_web: str | None,
    cant_resenas: int | None,
    estado_negocio: str | None,
    nombre: str | None,
    email: str | None,
) -> tuple[int, list[str]]:
    if estado_negocio and estado_negocio != "OPERATIONAL":
        return 0, ["el negocio no figura como operativo"]
    if not telefono:
        return 0, ["sin teléfono: Sofía atiende llamadas, no aplica"]

    puntaje = 35
    motivos = ["tiene teléfono (+35)"]
    if parece_espanol(nombre):
        puntaje += 25
        motivos.append("nombre en español (+25)")
    if not sitio_web:
        puntaje += 15
        motivos.append("sin sitio web: poca atención digital (+15)")
    if cant_resenas is not None and cant_resenas < 30:
        puntaje += 15
        motivos.append("negocio chico, menos de 30 reseñas (+15)")
    if email:
        puntaje += 10
        motivos.append("mail de contacto disponible (+10)")
    return min(puntaje, 100), motivos
