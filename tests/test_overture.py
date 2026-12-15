"""Tests de la fuente Overture con un archivo Parquet local que imita su esquema."""

import duckdb
import httpx
import pytest
from openpyxl import load_workbook
from sqlalchemy import create_engine, inspect, text

from prospectos import servicio
from prospectos.db import crear_sesion
from prospectos.exportar import exportar
from prospectos.models import Prospecto
from prospectos.overture import ClienteOverture, ErrorOverture, patrones

CAJA_HOUSTON = (29.5, -95.8, 30.1, -95.0)  # sur, oeste, norte, este


def fila(
    id_,
    nombre,
    primaria,
    basica,
    conf=0.9,
    lon=-95.36,
    lat=29.75,
    estado="open",
    ds="meta",
    alt="x",
):
    return (
        f"('{id_}', {{'primary': '{nombre}'}}, "
        f"{{'primary': {primaria}, 'hierarchy': ['services'], 'alternates': ['{alt}']}}, "
        f"{basica}, {conf}, ['https://{id_}.com'], ['+1713555{id_[-4:]}'], ['hola@{id_}.com'], "
        "[{'freeform': '12 Main St', 'locality': 'Houston', "
        "'region': 'TX', 'postcode': '77002'}], "
        f"[{{'property': '', 'dataset': '{ds}', 'record_id': '1'}}], '{estado}', "
        f"{{'xmin': {lon}, 'xmax': {lon}, 'ymin': {lat}, 'ymax': {lat}}})"
    )


@pytest.fixture
def parquet(tmp_path):
    filas = [
        fila("a0001", "Sparkle Maids", "'house_cleaning_service'", "'home_service'"),
        fila("b0002", "Press Dry Cleaners", "'dry_cleaning'", "'dry_cleaning'"),  # se excluye
        fila(
            "c0003",
            "Houston Pros",
            "'commercial_service'",
            "NULL",
            ds="Foursquare",
            alt="janitorial_service",
        ),
        fila("d0004", "Dallas Clean Co", "'house_cleaning_service'", "NULL", lon=-96.8, lat=32.8),
        fila("e0005", "Old Maids", "'house_cleaning_service'", "NULL", estado="permanently_closed"),
        fila("f0006", "Dudosa Cleaning", "'house_cleaning_service'", "NULL", conf=0.3),
        fila("g0007", "Clean Eats", "'restaurant'", "'restaurant'"),  # restaurante: no es limpieza
        fila("h0008", "Limpieza Lopez", "NULL", "NULL"),  # sin categoría, coincide por nombre
        fila("i0009", "Southern Maid Donuts", "'donut_shop'", "'casual_eatery'"),  # comida
        fila("j0010", "Bella Bridesmaids", "NULL", "'fashion_and_apparel_store'"),  # "maid" suelto
        fila("k0011", "Maidas Belts", "NULL", "NULL"),  # "maid" dentro de otra palabra
        fila("l0012", "Pool Clean Supply", "'pool_cleaning'", "'home_service'"),  # piletas
        fila("m0013", "Brite Cleaning Store", "NULL", "'hardware_home_and_garden_store'"),  # tienda
    ]
    ruta = tmp_path / "places.parquet"
    con = duckdb.connect()
    con.execute(
        "COPY (SELECT * FROM (VALUES "
        + ", ".join(filas)
        + ") t(id, names, taxonomy, basic_category, confidence, websites, phones, emails, "
        "addresses, sources, operating_status, bbox)) TO '" + str(ruta) + "' (FORMAT parquet)"
    )
    con.close()
    return str(ruta)


class Geocodificador:
    def caja_de_ciudad(self, ciudad):
        return CAJA_HOUSTON


def cliente(ruta):
    return ClienteOverture(Geocodificador(), ruta=ruta, conectar=duckdb.connect)


def test_busca_en_la_ciudad_y_filtra(parquet):
    lugares, de_foursquare = cliente(parquet).buscar("limpieza", "Houston, TX")
    nombres = {lu.nombre for lu in lugares}
    assert nombres == {"Sparkle Maids", "Houston Pros", "Limpieza Lopez"}
    assert de_foursquare == {"ovr:c0003"}
    sparkle = next(lu for lu in lugares if lu.nombre == "Sparkle Maids")
    assert sparkle.place_id == "ovr:a0001"
    assert sparkle.telefono == "+17135550001"
    assert sparkle.sitio_web == "https://a0001.com"
    assert sparkle.email == "hola@a0001.com"
    assert sparkle.direccion == "12 Main St, Houston, TX, 77002"
    assert sparkle.tipo == "home_service"


def test_rubro_por_sinonimo_y_rubro_libre():
    cat, nom, excluir = patrones("house cleaning")
    assert "maid" in cat and "dry_clean" in excluir and nom.startswith(r"\b(")
    cat, nom, excluir = patrones("dog grooming")
    assert cat == "dog grooming" and nom == r"\b(dog grooming)\b" and excluir == []


def test_web_vacia_queda_sin_dato():
    from prospectos.overture import lugar_desde_fila

    lugar = lugar_desde_fila({"id": "x", "nombre": "X", "websites": ["", " "], "phones": None})
    assert lugar.sitio_web is None and lugar.telefono is None


def test_rubro_invalido():
    with pytest.raises(Exception, match="inválido"):
        patrones('"]];--')


def test_guarda_con_su_licencia_y_no_vence(sesion, parquet):
    r = servicio.buscar_overture(sesion, cliente(parquet), "limpieza", "Houston, TX")
    assert r.nuevos == 3
    fuentes = {p.nombre: p.fuente for p in sesion.query(Prospecto)}
    assert fuentes["Houston Pros"] == "overture_fsq"
    assert fuentes["Sparkle Maids"] == "overture"
    p = sesion.query(Prospecto).filter_by(nombre="Sparkle Maids").one()
    assert p.datos_google_hasta is None
    assert p.email_fuente == "Overture Maps"
    assert servicio.purgar_vencidos(sesion) == 0


def test_entrega_solo_fuentes_abiertas_con_licencias(sesion, parquet, tmp_path):
    servicio.buscar_overture(sesion, cliente(parquet), "limpieza", "Houston, TX")
    sesion.add(
        Prospecto(
            place_id="tt:1",
            fuente="tomtom",
            rubro="limpieza",
            ciudad="Houston, TX",
            nombre="TomTom Clean",
            notas="nota interna",
        )
    )
    sesion.commit()
    lopez = sesion.query(Prospecto).filter_by(nombre="Limpieza Lopez").one()
    servicio.marcar_no_contactar(sesion, lopez.id)
    sparkle = sesion.query(Prospecto).filter_by(nombre="Sparkle Maids").one()
    servicio.verificar(sesion, [sparkle.id], "web y teléfono ok")

    archivo, exportados, excluidos = exportar(
        servicio.listar(sesion, limite=100), tmp_path / "entrega.xlsx", entrega=True
    )
    assert (exportados, excluidos) == (2, 1)  # TomTom afuera; la baja ni se lista
    libro = load_workbook(archivo)
    hoja = libro["Prospectos"]
    encabezados = [c.value for c in hoja[1]]
    assert "Notas" not in encabezados and "Estado" not in encabezados
    filas = {
        f[0]: dict(zip(encabezados, f, strict=True)) for f in hoja.iter_rows(2, values_only=True)
    }
    assert set(filas) == {"Sparkle Maids", "Houston Pros"}
    assert filas["Sparkle Maids"]["Fuente de los datos"] == "Overture Maps"
    assert filas["Sparkle Maids"]["Verificado el"]
    assert filas["Houston Pros"]["Verificado el"] is None
    licencias = " ".join(str(c.value) for c in libro["Fuentes y licencias"]["A"] if c.value)
    assert "CDLA Permissive 2.0" in licencias and "Apache 2.0" in licencias

    _, exportados, _ = exportar(
        servicio.listar(sesion, limite=100), tmp_path / "v.csv", entrega=True, solo_verificados=True
    )
    assert exportados == 1


def test_verificar_agrega_nota(sesion):
    p = Prospecto(place_id="ovr:x", fuente="overture", rubro="r", ciudad="c", nombre="X")
    sesion.add(p)
    sesion.commit()
    servicio.verificar(sesion, [p.id], "teléfono ok")
    assert p.verificado_el is not None
    assert "teléfono ok" in p.notas
    with pytest.raises(ValueError):
        servicio.verificar(sesion, [999])


def test_ultima_version_desde_el_catalogo():
    def manejar(request):
        return httpx.Response(200, json={"latest": "2026-11-18.0"})

    c = ClienteOverture(Geocodificador(), http=httpx.Client(transport=httpx.MockTransport(manejar)))
    assert c.release_actual() == "2026-11-18.0"
    assert c._ruta().endswith("release/2026-11-18.0/theme=places/type=place/*")

    def malo(request):
        return httpx.Response(200, json={"latest": "../../etc"})

    c = ClienteOverture(Geocodificador(), http=httpx.Client(transport=httpx.MockTransport(malo)))
    with pytest.raises(ErrorOverture):
        c.release_actual()


def test_error_de_consulta_se_informa(tmp_path):
    c = cliente(str(tmp_path / "no-existe.parquet"))
    with pytest.raises(ErrorOverture, match="Falló la consulta"):
        c.buscar("limpieza", "Houston, TX")


def test_migra_una_base_vieja(tmp_path):
    url = f"sqlite:///{tmp_path / 'vieja.db'}"
    motor = create_engine(url)
    with motor.begin() as con:
        con.execute(text("CREATE TABLE prospectos (id INTEGER PRIMARY KEY, place_id VARCHAR(300))"))
    crear_sesion(url)
    columnas = {c["name"] for c in inspect(create_engine(url)).get_columns("prospectos")}
    assert "verificado_el" in columnas


def test_entrega_en_ingles(sesion, parquet, tmp_path):
    servicio.buscar_overture(sesion, cliente(parquet), "limpieza", "Houston, TX")
    archivo, exportados, _ = exportar(
        servicio.listar(sesion, limite=100), tmp_path / "en.xlsx", entrega=True, ingles=True
    )
    libro = load_workbook(archivo)
    hoja = libro["Leads"]
    encabezados = [c.value for c in hoja[1]]
    assert encabezados[:3] == ["Business", "Phone", "Email"]
    rubros = {f[encabezados.index("Niche")] for f in hoja.iter_rows(2, values_only=True)}
    assert rubros == {"Cleaning services"}
    motivos = {f[encabezados.index("Why this score")] for f in hoja.iter_rows(2, values_only=True)}
    assert any("has a phone number" in m for m in motivos)
    assert not any("teléfono" in m for m in motivos)
    licencias = " ".join(str(c.value) for c in libro["Sources and licenses"]["A"] if c.value)
    assert "licensed under CDLA Permissive 2.0" in licencias
    assert "Apache 2.0" in licencias
