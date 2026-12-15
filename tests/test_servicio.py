from datetime import UTC, datetime, timedelta

import httpx
import pytest
from openpyxl import load_workbook

from prospectos import servicio
from prospectos.exportar import exportar
from prospectos.places import ClientePlaces
from prospectos.puntaje import calcular_puntaje, parece_espanol
from tests.conftest import lugar_api


def cliente_fijo(sesion, paginas: list[dict]):
    cola = list(paginas)

    def manejar(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=cola.pop(0))

    return ClientePlaces(
        "K", sesion, 900, http=httpx.Client(transport=httpx.MockTransport(manejar))
    )


def cargar(sesion):
    paginas = [
        {
            "places": [
                lugar_api("p1", "Jardinería Hermanos López"),
                lugar_api(
                    "p2",
                    "Green Lawn Care",
                    nationalPhoneNumber="(713) 555-0199",
                    websiteUri="https://greenlawn.com",
                    userRatingCount=250,
                ),
            ],
            "nextPageToken": "T2",
        },
        {"places": [lugar_api("p3", "Sin Teléfono LLC", nationalPhoneNumber=None)]},
    ]
    return servicio.buscar(sesion, cliente_fijo(sesion, paginas), "jardinería", "Houston, TX", 3)


def test_buscar_pagina_y_puntua(sesion):
    r = cargar(sesion)
    assert (r.paginas, r.nuevos) == (2, 3)
    lista = servicio.listar(sesion)
    assert [p.place_id for p in lista] == ["p1", "p2", "p3"]
    assert lista[0].puntaje == 90  # teléfono + español + sin web + pocas reseñas
    assert lista[2].puntaje == 0


def test_buscar_de_nuevo_no_duplica(sesion):
    cargar(sesion)
    r = cargar(sesion)
    assert (r.nuevos, r.actualizados) == (0, 3)


def test_baja_es_permanente(sesion):
    cargar(sesion)
    p1 = servicio.listar(sesion)[0]
    servicio.marcar_no_contactar(sesion, p1.id, "pidió no llamar")
    assert p1.place_id not in [p.place_id for p in servicio.listar(sesion)]
    r = cargar(sesion)
    assert r.salteados_baja == 1
    with pytest.raises(ValueError, match="no ser contactado"):
        servicio.registrar_contacto(sesion, p1.id, "llamada", "x")


def test_contacto_cambia_estado_e_historial(sesion):
    cargar(sesion)
    p = servicio.listar(sesion)[0]
    servicio.registrar_contacto(sesion, p.id, "llamada", "pidió demo", nuevo_estado="interesado")
    assert p.estado == "interesado" and len(p.contactos) == 1


def test_purga_borra_datos_de_google_y_conserva_los_propios(sesion):
    cargar(sesion)
    p = servicio.listar(sesion)[0]
    p.notas = "llamar el lunes"
    sesion.commit()
    futuro = datetime.now(UTC) + timedelta(days=31)
    assert servicio.purgar_vencidos(sesion, futuro) == 3
    assert p.nombre is None and p.telefono is None
    assert p.place_id == "p1" and p.notas == "llamar el lunes"


def test_refrescar_renueva_por_place_id(sesion):
    cargar(sesion)
    servicio.purgar_vencidos(sesion, datetime.now(UTC) + timedelta(days=31))
    respuestas = [lugar_api("p1", "Jardinería Hermanos López"), None, None]

    def manejar(request: httpx.Request) -> httpx.Response:
        data = respuestas.pop(0)
        return httpx.Response(200, json=data) if data else httpx.Response(404)

    cliente = ClientePlaces(
        "K", sesion, 900, http=httpx.Client(transport=httpx.MockTransport(manejar))
    )
    renovados, perdidos = servicio.refrescar(sesion, {"google": cliente})
    assert (renovados, perdidos) == (1, 2)
    assert servicio.obtener(sesion, 1).telefono == "(713) 555-0100"


def test_exportar_excel_con_atribucion(sesion, tmp_path):
    cargar(sesion)
    archivo, _, _ = exportar(servicio.listar(sesion), tmp_path / "lista.xlsx")
    hoja = load_workbook(archivo).active
    assert hoja["C2"].value == "Jardinería Hermanos López"
    textos = [c.value for c in hoja["A"] if c.value]
    assert any("Google Maps" in str(t) for t in textos)


def test_puntaje_negocio_cerrado():
    puntaje, motivos = calcular_puntaje(
        telefono="1",
        sitio_web=None,
        cant_resenas=1,
        estado_negocio="CLOSED_PERMANENTLY",
        nombre="x",
        email=None,
    )
    assert puntaje == 0


@pytest.mark.parametrize(
    ("nombre", "esperado"),
    [
        ("Limpieza Martínez", True),
        ("Los Hermanos Roofing", True),
        ("Peña Painting", True),
        ("Green Lawn Care", False),
        ("Godinez House Cleaning", True),
        ("Castillo Cleaning House", True),
        ("De Leon Landscaping", True),
        ("Smith & Sons Landscaping", False),
    ],
)
def test_parece_espanol(nombre, esperado):
    assert parece_espanol(nombre) is esperado
