"""Fuente gratuita: OpenStreetMap (Nominatim para la ciudad, Overpass para los negocios).

No necesita clave ni tarjeta. Reglas de uso que se respetan:
- Nominatim: User-Agent identificado, como máximo 1 pedido por segundo.
- Overpass: pocas consultas, con timeout y User-Agent identificado.
- Licencia ODbL: los datos se pueden guardar y usar citando
  "© colaboradores de OpenStreetMap" (se agrega en las exportaciones).
"""

import json
import re
import time
import unicodedata
from collections.abc import Callable

import httpx

from prospectos.places import Lugar

URL_NOMINATIM = "https://nominatim.openstreetmap.org/search"
# Servidores públicos de Overpass: se prueban en orden hasta que uno responda bien.
SERVIDORES_OVERPASS = (
    "https://overpass-api.de/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
)
ATRIBUCION_OSM = "© colaboradores de OpenStreetMap (licencia ODbL)"

# Rubro -> (etiquetas de OSM, palabras a buscar en el nombre del negocio)
RUBROS: dict[str, tuple[list[tuple[str, str]], list[str]]] = {
    "jardineria": ([("craft", "gardener")], ["landscap", "lawn", "jardin", "garden", "yard"]),
    "limpieza": ([("craft", "cleaning")], ["cleaning", "limpieza", "maid", "janitorial"]),
    "techos": ([("craft", "roofer")], ["roofing", "roofer", "techos"]),
    "pintura": ([("craft", "painter")], ["painting", "painter", "pintura"]),
    "construccion": ([("craft", "builder")], ["construction", "construccion", "remodel"]),
    "plomeria": ([("craft", "plumber")], ["plumbing", "plumber", "plomeria"]),
    "electricidad": ([("craft", "electrician")], ["electric"]),
    "aire acondicionado": ([("craft", "hvac")], ["hvac", "air condition", "heating"]),
}
SINONIMOS = {
    "landscaping": "jardineria",
    "lawn": "jardineria",
    "jardin": "jardineria",
    "cleaning": "limpieza",
    "maid": "limpieza",
    "roofing": "techos",
    "techo": "techos",
    "painting": "pintura",
    "construction": "construccion",
    "remodelacion": "construccion",
    "plumbing": "plomeria",
    "electric": "electricidad",
    "hvac": "aire acondicionado",
    "climatizacion": "aire acondicionado",
}


class ErrorOSM(Exception):
    pass


def normalizar(texto: str) -> str:
    sin_tildes = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    return sin_tildes.lower().strip()


def _seguro(texto: str) -> str:
    """Deja solo letras, números y espacios para armar la consulta sin inyecciones."""
    return re.sub(r"[^a-z0-9 ]", "", normalizar(texto))


def filtros_de_rubro(rubro: str) -> tuple[list[tuple[str, str]], list[str]]:
    clave = normalizar(rubro)
    for nombre, filtros in RUBROS.items():
        if nombre in clave:
            return filtros
    for sinonimo, nombre in SINONIMOS.items():
        if sinonimo in clave:
            return RUBROS[nombre]
    palabra = _seguro(rubro)
    if not palabra:
        raise ErrorOSM("Rubro vacío o inválido.")
    return [], [palabra]


def armar_consulta(area_id: int, rubro: str, timeout: int = 60) -> str:
    etiquetas, palabras = filtros_de_rubro(rubro)
    partes = [f'  nwr["{k}"="{v}"](area.a);' for k, v in etiquetas]
    if palabras:
        regex = "|".join(_seguro(p) for p in palabras)
        partes.append(f'  nwr["name"~"{regex}",i][~"^(craft|office|shop)$"~"."](area.a);')
    cuerpo = "\n".join(partes)
    return (
        f"[out:json][timeout:{timeout}];\n"
        f"area(id:{area_id})->.a;\n"
        f"(\n{cuerpo}\n);\n"
        "out center tags;"
    )


def _direccion(tags: dict) -> str | None:
    calle = " ".join(x for x in (tags.get("addr:housenumber"), tags.get("addr:street")) if x)
    resto = [tags.get("addr:city"), tags.get("addr:state"), tags.get("addr:postcode")]
    partes = [calle] + [x for x in resto if x]
    texto = ", ".join(p for p in partes if p)
    return texto or None


def lugar_desde_osm(elemento: dict) -> Lugar | None:
    tags = elemento.get("tags", {})
    if not tags.get("name"):
        return None
    tipo = next((f"{k}={tags[k]}" for k in ("craft", "office", "shop") if k in tags), None)
    estado = "CLOSED_PERMANENTLY" if tags.get("disused") == "yes" else "OPERATIONAL"
    return Lugar(
        place_id=f"osm:{elemento['type']}/{elemento['id']}",
        nombre=tags["name"],
        direccion=_direccion(tags),
        telefono=tags.get("phone") or tags.get("contact:phone"),
        sitio_web=tags.get("website") or tags.get("contact:website") or tags.get("url"),
        rating=None,
        cant_resenas=None,
        estado_negocio=estado,
        tipo=tipo,
        email=tags.get("email") or tags.get("contact:email"),
    )


class ClienteOSM:
    def __init__(
        self,
        user_agent: str,
        http: httpx.Client | None = None,
        dormir: Callable[[float], None] = time.sleep,
        servidores: tuple[str, ...] = SERVIDORES_OVERPASS,
    ) -> None:
        self.user_agent = user_agent
        self.http = http or httpx.Client(timeout=90, headers={"User-Agent": user_agent})
        self.dormir = dormir
        self.servidores = servidores

    def _buscar_ciudad(self, ciudad: str) -> dict:
        """Primer resultado de Nominatim que sea un límite administrativo (relation)."""
        try:
            resp = self.http.get(
                URL_NOMINATIM,
                params={"q": ciudad, "format": "jsonv2", "limit": 5, "countrycodes": "us"},
                headers={"User-Agent": self.user_agent},
            )
        except httpx.HTTPError as e:
            raise ErrorOSM(f"No se pudo conectar con Nominatim: {e}") from e
        if resp.status_code != 200:
            raise ErrorOSM(f"Nominatim respondió {resp.status_code}.")
        self.dormir(1.0)  # política de Nominatim: máximo 1 pedido por segundo
        for r in resp.json():
            if r.get("osm_type") == "relation":
                return r
        raise ErrorOSM(f"No se encontró la ciudad '{ciudad}' en OpenStreetMap.")

    def area_de_ciudad(self, ciudad: str) -> int:
        """Devuelve el id de área de Overpass para una ciudad de EE. UU."""
        return 3_600_000_000 + int(self._buscar_ciudad(ciudad)["osm_id"])

    def caja_de_ciudad(self, ciudad: str) -> tuple[float, float, float, float]:
        """Devuelve el recuadro de la ciudad como (sur, oeste, norte, este)."""
        sur, norte, oeste, este = (float(x) for x in self._buscar_ciudad(ciudad)["boundingbox"])
        return sur, oeste, norte, este

    def _consultar(self, url: str, consulta: str) -> list[dict]:
        """Devuelve los elementos o lanza ErrorOSM con el motivo del fallo."""
        try:
            resp = self.http.post(
                url, data={"data": consulta}, headers={"User-Agent": self.user_agent}
            )
        except httpx.HTTPError as e:
            raise ErrorOSM(f"sin conexión ({type(e).__name__})") from e
        if resp.status_code == 429:
            raise ErrorOSM("saturado (429)")
        if resp.status_code != 200:
            raise ErrorOSM(f"respondió {resp.status_code}")
        try:
            data = resp.json()
        except (ValueError, json.JSONDecodeError):
            # Overpass devuelve una página HTML cuando la consulta falla en el servidor
            texto = re.sub(r"<[^>]+>|\s+", " ", resp.text)
            hallado = re.search(r"Error\s*:\s*(.+)", texto)
            motivo = hallado.group(1).strip()[:120] if hallado else "respuesta inválida"
            raise ErrorOSM(motivo) from None
        if "error" in data:
            raise ErrorOSM(str(data["error"])[:120])
        if "runtime error" in data.get("remark", ""):
            raise ErrorOSM(data["remark"][:120])
        return data.get("elements", [])

    def buscar(self, rubro: str, ciudad: str) -> list[Lugar]:
        consulta = armar_consulta(self.area_de_ciudad(ciudad), rubro)
        fallos = []
        for url in self.servidores:
            try:
                elementos = self._consultar(url, consulta)
            except ErrorOSM as e:
                fallos.append(f"{httpx.URL(url).host}: {e}")
                continue
            lugares = [lugar_desde_osm(e) for e in elementos]
            return [lugar for lugar in lugares if lugar is not None]
        raise ErrorOSM(
            "Ningún servidor público de OpenStreetMap respondió bien. Probá más tarde.\n  "
            + "\n  ".join(fallos)
        )
