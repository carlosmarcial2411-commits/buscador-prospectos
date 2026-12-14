"""Fuente TomTom Search API (plan gratuito sin tarjeta).

- Geocodifica la ciudad y busca negocios (POI) en un radio alrededor del centro.
- Tope diario propio por debajo del cupo gratuito; si TomTom igual corta, responde 429
  y no cobra nada.
- Los datos se tratan como los de Google: vencen y se renuevan por id.
"""

import time
from collections.abc import Callable
from datetime import UTC, datetime
from urllib.parse import quote

import httpx
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from prospectos.models import ConsultaApi
from prospectos.osm import normalizar
from prospectos.places import Lugar

URL_BASE = "https://api.tomtom.com/search/2"
ATRIBUCION_TOMTOM = "Datos de negocios: © TomTom"

# Los negocios en TomTom están en inglés: se traduce el rubro para buscar mejor.
TRADUCCIONES = {
    "jardineria": "landscaping",
    "limpieza": "house cleaning",
    "techos": "roofing contractor",
    "pintura": "painting contractor",
    "construccion": "construction contractor",
    "remodelacion": "remodeling contractor",
    "plomeria": "plumber",
    "electricidad": "electrician",
    "aire acondicionado": "hvac",
    "mudanzas": "moving company",
}


class ErrorTomTom(Exception):
    pass


class LimiteDiarioAlcanzado(Exception):
    pass


def consulta_en_ingles(rubro: str) -> str:
    clave = normalizar(rubro)
    for es, en in TRADUCCIONES.items():
        if es in clave:
            return en
    return rubro.strip()


def consultas_de_hoy(sesion: Session, cuando: datetime | None = None) -> int:
    cuando = cuando or datetime.now(UTC)
    inicio = cuando.replace(hour=0, minute=0, second=0, microsecond=0)
    return sesion.scalar(
        select(func.count(ConsultaApi.id)).where(
            ConsultaApi.tipo == "tomtom", ConsultaApi.fecha >= inicio
        )
    )


def lugar_desde_tomtom(r: dict) -> Lugar | None:
    poi = r.get("poi") or {}
    if not poi.get("name"):
        return None
    categorias = poi.get("categories") or []
    url = poi.get("url")
    if url and not url.startswith(("http://", "https://")):
        url = "http://" + url
    return Lugar(
        place_id=f"tomtom:{r['id']}",
        nombre=poi["name"],
        direccion=(r.get("address") or {}).get("freeformAddress"),
        telefono=poi.get("phone"),
        sitio_web=url,
        rating=None,
        cant_resenas=None,
        estado_negocio="OPERATIONAL",
        tipo=categorias[0] if categorias else None,
    )


class ClienteTomTom:
    def __init__(
        self,
        api_key: str,
        sesion: Session,
        limite_dia: int = 2000,
        http: httpx.Client | None = None,
        dormir: Callable[[float], None] = time.sleep,
    ) -> None:
        if not api_key:
            raise ErrorTomTom("Falta TOMTOM_API_KEY. Configurala en el archivo .env (ver README).")
        self.api_key = api_key
        self.sesion = sesion
        self.limite_dia = limite_dia
        self.http = http or httpx.Client(timeout=20)
        self.dormir = dormir

    def _get(self, ruta: str, params: dict, consulta: str) -> dict:
        if consultas_de_hoy(self.sesion) >= self.limite_dia:
            raise LimiteDiarioAlcanzado(
                f"Se alcanzó el tope de {self.limite_dia} consultas de TomTom por hoy."
            )
        try:
            resp = self.http.get(f"{URL_BASE}/{ruta}", params={**params, "key": self.api_key})
        except httpx.HTTPError as e:
            raise ErrorTomTom(f"No se pudo conectar con TomTom: {type(e).__name__}") from e
        self.sesion.add(ConsultaApi(tipo="tomtom", consulta=consulta[:300]))
        self.sesion.commit()
        self.dormir(0.25)  # el plan gratuito admite pocas consultas por segundo
        if resp.status_code == 429:
            raise LimiteDiarioAlcanzado("TomTom respondió 429: se agotó el cupo gratuito.")
        if resp.status_code in (401, 403):
            raise ErrorTomTom("TomTom rechazó la clave (401/403). Revisá TOMTOM_API_KEY.")
        if resp.status_code != 200:
            raise ErrorTomTom(f"TomTom respondió {resp.status_code}.")
        return resp.json()

    def centro_de_ciudad(self, ciudad: str) -> tuple[float, float]:
        data = self._get(
            f"geocode/{quote(ciudad)}.json", {"countrySet": "US", "limit": 1}, f"geo {ciudad}"
        )
        resultados = data.get("results") or []
        if not resultados:
            raise ErrorTomTom(f"TomTom no encontró la ciudad '{ciudad}'.")
        pos = resultados[0]["position"]
        return pos["lat"], pos["lon"]

    def buscar(
        self, rubro: str, ciudad: str, paginas: int = 1, radio_m: int = 40_000
    ) -> list[Lugar]:
        """Hasta `paginas` páginas de 100 negocios alrededor del centro de la ciudad."""
        lat, lon = self.centro_de_ciudad(ciudad)
        texto = consulta_en_ingles(rubro)
        lugares: list[Lugar] = []
        for pagina in range(max(1, min(paginas, 10))):
            data = self._get(
                f"poiSearch/{quote(texto)}.json",
                {
                    "countrySet": "US",
                    "lat": lat,
                    "lon": lon,
                    "radius": radio_m,
                    "limit": 100,
                    "ofs": pagina * 100,
                    "language": "en-US",
                },
                f"{texto} en {ciudad} p{pagina + 1}",
            )
            resultados = data.get("results") or []
            lugares += [lu for r in resultados if (lu := lugar_desde_tomtom(r))]
            total = (data.get("summary") or {}).get("totalResults", 0)
            if len(resultados) < 100 or (pagina + 1) * 100 >= total:
                break
        return lugares

    def detalles(self, place_id: str) -> Lugar | None:
        """Renueva un negocio guardado por su id de TomTom."""
        entity_id = place_id.removeprefix("tomtom:")
        data = self._get("place.json", {"entityId": entity_id}, f"place {entity_id}")
        resultados = data.get("results") or []
        return lugar_desde_tomtom(resultados[0]) if resultados else None
