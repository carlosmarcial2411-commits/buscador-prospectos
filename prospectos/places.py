"""Cliente de la API oficial de Google Places (New).

Usa solo endpoints oficiales con clave propia: no hace scraping de Google Maps.
Cada pedido se registra para no pasar el tope mensual configurado.
"""

from dataclasses import dataclass
from datetime import UTC, datetime

import httpx
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from prospectos.models import ConsultaApi

URL_TEXT_SEARCH = "https://places.googleapis.com/v1/places:searchText"
URL_DETALLES = "https://places.googleapis.com/v1/places/{place_id}"

# Pedir solo los campos que se usan: Google cobra según los campos pedidos.
CAMPOS = (
    "id",
    "displayName",
    "formattedAddress",
    "nationalPhoneNumber",
    "websiteUri",
    "rating",
    "userRatingCount",
    "businessStatus",
    "primaryType",
)
FIELD_MASK_BUSQUEDA = ",".join(f"places.{c}" for c in CAMPOS) + ",nextPageToken"
FIELD_MASK_DETALLES = ",".join(CAMPOS)


class LimiteMensualAlcanzado(Exception):
    pass


class ErrorPlaces(Exception):
    pass


@dataclass
class Lugar:
    place_id: str
    nombre: str | None
    direccion: str | None
    telefono: str | None
    sitio_web: str | None
    rating: float | None
    cant_resenas: int | None
    estado_negocio: str | None
    tipo: str | None
    email: str | None = None

    @classmethod
    def desde_api(cls, data: dict) -> "Lugar":
        return cls(
            place_id=data["id"],
            nombre=(data.get("displayName") or {}).get("text"),
            direccion=data.get("formattedAddress"),
            telefono=data.get("nationalPhoneNumber"),
            sitio_web=data.get("websiteUri"),
            rating=data.get("rating"),
            cant_resenas=data.get("userRatingCount"),
            estado_negocio=data.get("businessStatus"),
            tipo=data.get("primaryType"),
        )


def consultas_del_mes(sesion: Session, tipo: str, cuando: datetime | None = None) -> int:
    cuando = cuando or datetime.now(UTC)
    inicio = cuando.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return sesion.scalar(
        select(func.count(ConsultaApi.id)).where(
            ConsultaApi.tipo == tipo, ConsultaApi.fecha >= inicio
        )
    )


class ClientePlaces:
    def __init__(
        self,
        api_key: str,
        sesion: Session,
        limite_mes: int,
        http: httpx.Client | None = None,
    ) -> None:
        if not api_key:
            raise ErrorPlaces(
                "Falta GOOGLE_MAPS_API_KEY. Configurala en el archivo .env (ver README)."
            )
        self.api_key = api_key
        self.sesion = sesion
        self.limite_mes = limite_mes
        self.http = http or httpx.Client(timeout=20)

    def _controlar_tope(self, tipo: str) -> None:
        usadas = consultas_del_mes(self.sesion, tipo)
        if usadas >= self.limite_mes:
            raise LimiteMensualAlcanzado(
                f"Se alcanzó el tope de {self.limite_mes} consultas de '{tipo}' este mes. "
                "Se frena para no generar costos."
            )

    def _registrar(self, tipo: str, consulta: str, resultados: int) -> None:
        self.sesion.add(ConsultaApi(tipo=tipo, consulta=consulta[:300], resultados=resultados))
        self.sesion.commit()

    def _headers(self, field_mask: str) -> dict[str, str]:
        return {
            "X-Goog-Api-Key": self.api_key,
            "X-Goog-FieldMask": field_mask,
            "Content-Type": "application/json",
        }

    @staticmethod
    def _revisar(resp: httpx.Response) -> dict:
        if resp.status_code != 200:
            try:
                mensaje = resp.json().get("error", {}).get("message", resp.text)
            except ValueError:
                mensaje = resp.text
            raise ErrorPlaces(f"Google respondió {resp.status_code}: {mensaje}")
        return resp.json()

    def buscar_texto(
        self, texto: str, page_token: str | None = None
    ) -> tuple[list[Lugar], str | None]:
        """Una página de resultados (hasta 20) de Text Search."""
        self._controlar_tope("text_search")
        cuerpo: dict = {
            "textQuery": texto,
            "languageCode": "es",
            "regionCode": "US",
            "pageSize": 20,
        }
        if page_token:
            cuerpo["pageToken"] = page_token
        resp = self.http.post(
            URL_TEXT_SEARCH, json=cuerpo, headers=self._headers(FIELD_MASK_BUSQUEDA)
        )
        data = self._revisar(resp)
        lugares = [Lugar.desde_api(p) for p in data.get("places", [])]
        self._registrar("text_search", texto, len(lugares))
        return lugares, data.get("nextPageToken")

    def detalles(self, place_id: str) -> Lugar | None:
        """Renueva los datos de un lugar guardado. Devuelve None si ya no existe."""
        self._controlar_tope("place_details")
        resp = self.http.get(
            URL_DETALLES.format(place_id=place_id),
            params={"languageCode": "es", "regionCode": "US"},
            headers=self._headers(FIELD_MASK_DETALLES),
        )
        if resp.status_code == 404:
            self._registrar("place_details", place_id, 0)
            return None
        data = self._revisar(resp)
        self._registrar("place_details", place_id, 1)
        return Lugar.desde_api(data)
