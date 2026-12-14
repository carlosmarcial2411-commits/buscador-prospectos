import json

import httpx
import pytest

from prospectos.places import (
    FIELD_MASK_BUSQUEDA,
    ClientePlaces,
    ErrorPlaces,
    LimiteMensualAlcanzado,
    consultas_del_mes,
)
from tests.conftest import lugar_api


def cliente_con(respuestas, sesion, limite=900, pedidos=None):
    pedidos = pedidos if pedidos is not None else []
    cola = list(respuestas)

    def manejar(request: httpx.Request) -> httpx.Response:
        pedidos.append(request)
        return cola.pop(0)

    http = httpx.Client(transport=httpx.MockTransport(manejar))
    return ClientePlaces("CLAVE", sesion, limite, http=http)


def test_text_search_envia_field_mask_y_parsea(sesion):
    pedidos = []
    resp = httpx.Response(200, json={"places": [lugar_api("p1", "Jardinería López")]})
    cliente = cliente_con([resp], sesion, pedidos=pedidos)

    lugares, token = cliente.buscar_texto("jardinería en Houston, TX")

    req = pedidos[0]
    assert req.headers["X-Goog-FieldMask"] == FIELD_MASK_BUSQUEDA
    assert req.headers["X-Goog-Api-Key"] == "CLAVE"
    cuerpo = json.loads(req.content)
    assert cuerpo["regionCode"] == "US" and cuerpo["pageSize"] == 20
    assert token is None
    assert lugares[0].nombre == "Jardinería López"
    assert lugares[0].telefono == "(713) 555-0100"
    assert consultas_del_mes(sesion, "text_search") == 1


def test_tope_mensual_frena_antes_de_llamar(sesion):
    pedidos = []
    resp = httpx.Response(200, json={"places": []})
    cliente = cliente_con([resp], sesion, limite=1, pedidos=pedidos)
    cliente.buscar_texto("a")
    with pytest.raises(LimiteMensualAlcanzado):
        cliente.buscar_texto("b")
    assert len(pedidos) == 1


def test_error_de_google_se_informa(sesion):
    resp = httpx.Response(403, json={"error": {"message": "API key not valid"}})
    cliente = cliente_con([resp], sesion)
    with pytest.raises(ErrorPlaces, match="API key not valid"):
        cliente.buscar_texto("x")


def test_detalles_404_devuelve_none(sesion):
    cliente = cliente_con([httpx.Response(404, json={})], sesion)
    assert cliente.detalles("viejo") is None


def test_sin_clave_falla_con_mensaje_claro(sesion):
    with pytest.raises(ErrorPlaces, match="GOOGLE_MAPS_API_KEY"):
        ClientePlaces("", sesion, 900)
