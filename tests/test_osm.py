import httpx
import pytest

from prospectos import servicio
from prospectos.exportar import exportar
from prospectos.osm import ClienteOSM, ErrorOSM, armar_consulta, filtros_de_rubro, lugar_desde_osm

NOMINATIM = [
    {"osm_type": "node", "osm_id": 1},
    {"osm_type": "relation", "osm_id": 2688911},
]
OVERPASS = {
    "elements": [
        {
            "type": "node",
            "id": 101,
            "tags": {
                "name": "Limpieza Martínez",
                "craft": "cleaning",
                "phone": "+1 713 555 0101",
                "email": "info@limpiezamartinez.com",
                "addr:housenumber": "12",
                "addr:street": "Main St",
                "addr:city": "Houston",
                "addr:state": "TX",
            },
        },
        {
            "type": "way",
            "id": 202,
            "center": {"lat": 29.7, "lon": -95.3},
            "tags": {"name": "Sparkle Maids", "shop": "cleaning", "website": "https://sp.com"},
        },
        {"type": "node", "id": 303, "tags": {"craft": "cleaning"}},  # sin nombre: se ignora
    ]
}


def cliente_osm(pedidos=None, overpass=OVERPASS, estado_overpass=200):
    pedidos = pedidos if pedidos is not None else []

    def manejar(request: httpx.Request) -> httpx.Response:
        pedidos.append(request)
        if "nominatim" in request.url.host:
            return httpx.Response(200, json=NOMINATIM)
        return httpx.Response(estado_overpass, json=overpass)

    pausas: list[float] = []
    c = ClienteOSM(
        "Test/1.0 (+yo@test.com)",
        httpx.Client(transport=httpx.MockTransport(manejar)),
        pausas.append,
    )
    c.pausas = pausas
    return c


def test_busca_y_respeta_politicas():
    pedidos = []
    c = cliente_osm(pedidos)
    lugares = c.buscar("limpieza de casas", "Houston, TX")

    assert [lu.place_id for lu in lugares] == ["osm:node/101", "osm:way/202"]
    assert lugares[0].email == "info@limpiezamartinez.com"
    assert lugares[0].direccion == "12 Main St, Houston, TX"
    assert c.pausas == [1.0]  # 1 pedido por segundo a Nominatim
    assert all(r.headers["User-Agent"].startswith("Test/1.0") for r in pedidos)
    consulta = httpx.QueryParams(pedidos[1].content.decode())["data"]
    assert "area(id:3602688911)" in consulta and '"craft"="cleaning"' in consulta


def test_ciudad_inexistente():
    def manejar(request):
        return httpx.Response(200, json=[])

    c = ClienteOSM("UA", httpx.Client(transport=httpx.MockTransport(manejar)), lambda s: None)
    with pytest.raises(ErrorOSM, match="No se encontró"):
        c.buscar("techos", "Ciudad Falsa")


def test_si_todos_los_servidores_fallan_lo_dice():
    with pytest.raises(ErrorOSM, match="Ningún servidor") as e:
        cliente_osm(estado_overpass=429).buscar("techos", "Houston, TX")
    assert "saturado (429)" in str(e.value)


def test_pasa_al_siguiente_servidor_si_uno_falla():
    respuestas = [
        httpx.Response(200, json={"error": "Your queries are banned"}),
        httpx.Response(
            200,
            text="<html><p>Error: runtime error: open64: 2 No such file</p></html>",
            headers={"content-type": "text/html"},
        ),
        httpx.Response(200, json=OVERPASS),
    ]
    usados = []

    def manejar(request: httpx.Request) -> httpx.Response:
        if "nominatim" in request.url.host:
            return httpx.Response(200, json=NOMINATIM)
        usados.append(request.url.host)
        return respuestas.pop(0)

    c = ClienteOSM("UA", httpx.Client(transport=httpx.MockTransport(manejar)), lambda s: None)
    assert len(c.buscar("limpieza", "Houston, TX")) == 2
    assert len(usados) == 3


def test_rubros_y_sinonimos():
    assert filtros_de_rubro("Jardinería")[0] == [("craft", "gardener")]
    assert filtros_de_rubro("roofing")[0] == [("craft", "roofer")]
    assert filtros_de_rubro("tattoo") == ([], ["tattoo"])


def test_consulta_no_permite_inyeccion():
    consulta = armar_consulta(1, 'x"](area.a);out;')
    assert '"](area.a);out;' not in consulta.split("nwr")[1]


def test_lugar_desde_osm_cerrado():
    lugar = lugar_desde_osm({"type": "node", "id": 1, "tags": {"name": "X", "disused": "yes"}})
    assert lugar.estado_negocio == "CLOSED_PERMANENTLY"


def test_guardar_osm_no_vence_y_toma_email(sesion, tmp_path):
    r = servicio.buscar_osm(sesion, cliente_osm(), "limpieza", "Houston, TX")
    assert r.nuevos == 2
    p = servicio.listar(sesion)[0]
    assert p.fuente == "osm" and p.datos_google_hasta is None
    assert p.email == "info@limpiezamartinez.com" and p.email_revisado
    assert servicio.purgar_vencidos(sesion) == 0
    hoja, _, _ = exportar(servicio.listar(sesion), tmp_path / "l.xlsx")
    from openpyxl import load_workbook

    textos = [str(c.value) for c in load_workbook(hoja).active["A"] if c.value]
    assert any("OpenStreetMap" in t for t in textos)
    assert not any("Google" in t for t in textos)
