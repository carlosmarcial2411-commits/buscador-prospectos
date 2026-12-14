import httpx
import pytest

from prospectos import servicio
from prospectos.tomtom import (
    ClienteTomTom,
    ErrorTomTom,
    LimiteDiarioAlcanzado,
    consultas_de_hoy,
    consultas_en_ingles,
)

GEOCODE = {"results": [{"position": {"lat": 29.76, "lon": -95.37}}]}


def poi(i: int, nombre: str, **poi_extra) -> dict:
    datos = {"name": nombre, "phone": f"+1 713-555-{i:04d}", "categories": ["cleaning services"]}
    datos.update(poi_extra)
    return {
        "type": "POI",
        "id": f"ID{i}",
        "poi": {k: v for k, v in datos.items() if v is not None},
        "address": {"freeformAddress": f"{i} Main St, Houston, TX 77002"},
    }


def cliente(sesion, respuestas, pedidos=None, limite=2000):
    pedidos = pedidos if pedidos is not None else []
    cola = list(respuestas)

    def manejar(request: httpx.Request) -> httpx.Response:
        pedidos.append(request)
        return cola.pop(0)

    http = httpx.Client(transport=httpx.MockTransport(manejar))
    return ClienteTomTom("CLAVE", sesion, limite, http=http, dormir=lambda s: None)


def test_busca_traduce_y_pagina(sesion):
    pedidos = []
    pagina1 = {"summary": {"totalResults": 150}, "results": [poi(i, f"N{i}") for i in range(100)]}
    pagina2 = {
        "summary": {"totalResults": 150},
        "results": [poi(i, f"N{i}") for i in range(100, 150)],
    }
    c = cliente(
        sesion,
        [
            httpx.Response(200, json=GEOCODE),
            httpx.Response(200, json=pagina1),
            httpx.Response(200, json=pagina2),
        ],
        pedidos,
    )
    lugares = c.buscar("carpet cleaning", "Houston, TX", paginas=5)

    assert len(lugares) == 150 and len(pedidos) == 3  # se detiene al no haber más
    busqueda = pedidos[1].url
    assert "carpet%20cleaning" in str(busqueda) and busqueda.params["countrySet"] == "US"
    assert busqueda.params["lat"] == "29.76" and pedidos[2].url.params["ofs"] == "100"
    assert lugares[0].place_id == "tomtom:ID0" and lugares[0].telefono == "+1 713-555-0000"
    assert consultas_de_hoy(sesion) == 3


def test_url_sin_esquema_se_completa(sesion):
    datos = {"summary": {"totalResults": 1}, "results": [poi(1, "Sparkle", url="www.sparkle.com")]}
    c = cliente(sesion, [httpx.Response(200, json=GEOCODE), httpx.Response(200, json=datos)])
    assert c.buscar("cleaning", "Houston, TX")[0].sitio_web == "http://www.sparkle.com"


def test_tope_diario_frena_antes_de_llamar(sesion):
    pedidos = []
    c = cliente(sesion, [httpx.Response(200, json=GEOCODE)], pedidos, limite=1)
    with pytest.raises(LimiteDiarioAlcanzado):
        c.buscar("techos", "Houston, TX")
    assert len(pedidos) == 1


def test_429_de_tomtom(sesion):
    c = cliente(sesion, [httpx.Response(429)])
    with pytest.raises(LimiteDiarioAlcanzado, match="429"):
        c.buscar("techos", "Houston, TX")


def test_clave_invalida(sesion):
    c = cliente(sesion, [httpx.Response(403)])
    with pytest.raises(ErrorTomTom, match="clave"):
        c.buscar("techos", "Houston, TX")


def test_sin_clave(sesion):
    with pytest.raises(ErrorTomTom, match="TOMTOM_API_KEY"):
        ClienteTomTom("", sesion)


def test_traducciones():
    assert consultas_en_ingles("Jardinería")[0] == "landscaping"
    assert consultas_en_ingles("dentist") == ["dentist"]


def test_varias_variantes_sin_duplicados(sesion):
    pedidos = []
    resp_a = {"summary": {"totalResults": 2}, "results": [poi(1, "A"), poi(2, "B")]}
    resp_b = {"summary": {"totalResults": 2}, "results": [poi(2, "B"), poi(3, "C")]}
    vacia = {"summary": {"totalResults": 0}, "results": []}
    c = cliente(
        sesion,
        [
            httpx.Response(200, json=GEOCODE),
            httpx.Response(200, json=resp_a),
            httpx.Response(200, json=resp_b),
            httpx.Response(200, json=vacia),
            httpx.Response(200, json=vacia),
        ],
        pedidos,
    )
    lugares = c.buscar("limpieza", "Houston, TX")
    assert sorted(lu.place_id for lu in lugares) == ["tomtom:ID1", "tomtom:ID2", "tomtom:ID3"]
    assert len(pedidos) == 5  # geocodificación + 4 variantes


def test_guardar_tomtom_vence_y_se_refresca(sesion):
    datos = {"summary": {"totalResults": 1}, "results": [poi(7, "Limpieza Martínez")]}
    c = cliente(sesion, [httpx.Response(200, json=GEOCODE), httpx.Response(200, json=datos)])
    r = servicio.buscar_tomtom(sesion, c, "maid cleaning", "Houston, TX")
    p = servicio.listar(sesion)[0]
    assert r.nuevos == 1 and p.fuente == "tomtom" and p.datos_google_hasta is not None
    assert p.puntaje == 75  # teléfono + español + sin web

    from datetime import UTC, datetime, timedelta

    assert servicio.purgar_vencidos(sesion, datetime.now(UTC) + timedelta(days=31)) == 1
    assert p.nombre is None
    c2 = cliente(sesion, [httpx.Response(200, json={"results": [poi(7, "Limpieza Martínez")]})])
    assert servicio.refrescar(sesion, {"tomtom": c2}) == (1, 0)
    assert p.nombre == "Limpieza Martínez"
