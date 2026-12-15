"""Comandos de consola: `python -m prospectos --help`."""

from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table

from prospectos import servicio
from prospectos.config import get_settings
from prospectos.db import crear_sesion
from prospectos.emails import BuscadorEmails
from prospectos.exportar import exportar as exportar_archivo
from prospectos.osm import ClienteOSM, ErrorOSM
from prospectos.overture import ClienteOverture, ErrorOverture
from prospectos.places import ClientePlaces, ErrorPlaces, LimiteMensualAlcanzado, consultas_del_mes
from prospectos.tomtom import ClienteTomTom, ErrorTomTom, LimiteDiarioAlcanzado, consultas_de_hoy

ERRORES_FUENTE = (
    ErrorPlaces,
    LimiteMensualAlcanzado,
    ErrorOSM,
    ErrorOverture,
    ErrorTomTom,
    LimiteDiarioAlcanzado,
)

app = typer.Typer(
    help="Buscador de clientes potenciales en EE. UU. (Overture, TomTom, OpenStreetMap, Google).",
    no_args_is_help=True,
)
consola = Console()


def _sesion():
    return crear_sesion(get_settings().database_url)()


def _cliente(sesion) -> ClientePlaces:
    s = get_settings()
    return ClientePlaces(s.google_maps_api_key, sesion, s.limite_consultas_mes)


def _cliente_tomtom(sesion) -> ClienteTomTom:
    s = get_settings()
    return ClienteTomTom(s.tomtom_api_key, sesion, s.limite_tomtom_dia)


def _salir_con_error(mensaje: str) -> None:
    consola.print(f"[red]{mensaje}[/red]")
    raise typer.Exit(1)


@app.command()
def buscar(
    rubro: Annotated[str, typer.Option(help="Ej.: 'jardinería', 'limpieza', 'techos'")],
    ciudad: Annotated[str, typer.Option(help="Ej.: 'Houston, TX'")],
    fuente: Annotated[
        str,
        typer.Option(
            help="'overture' (abierta, se puede entregar a clientes), 'tomtom', 'osm' o 'google'"
        ),
    ] = "tomtom",
    paginas: Annotated[
        int, typer.Option(min=1, max=10, help="TomTom: páginas de 100; Google: de 20 (máx. 3)")
    ] = 1,
    limite: Annotated[int, typer.Option(min=1, max=5000, help="Overture: máximo de lugares")] = 500,
):
    """Busca negocios por rubro y ciudad y los guarda sin duplicados."""
    s = get_settings()
    with _sesion() as sesion:
        try:
            if fuente == "tomtom":
                r = servicio.buscar_tomtom(
                    sesion,
                    _cliente_tomtom(sesion),
                    rubro,
                    ciudad,
                    paginas,
                    s.dias_vencimiento_google,
                )
            elif fuente == "google":
                r = servicio.buscar(
                    sesion, _cliente(sesion), rubro, ciudad, paginas, s.dias_vencimiento_google
                )
            elif fuente == "osm":
                _exigir_email_contacto()
                r = servicio.buscar_osm(sesion, ClienteOSM(s.user_agent), rubro, ciudad)
            elif fuente == "overture":
                _exigir_email_contacto()
                consola.print("Consultando Overture Maps (puede tardar unos minutos)...")
                cliente = ClienteOverture(ClienteOSM(s.user_agent), s.overture_release or None)
                r = servicio.buscar_overture(sesion, cliente, rubro, ciudad, limite)
            else:
                _salir_con_error("Fuente inválida: usá 'overture', 'tomtom', 'osm' o 'google'.")
        except ERRORES_FUENTE as e:
            _salir_con_error(str(e))
    consola.print(
        f"Fuente: {fuente} | nuevos: {r.nuevos} | actualizados: {r.actualizados}"
        f" | salteados por baja: {r.salteados_baja}"
    )


def _exigir_email_contacto() -> None:
    if get_settings().email_contacto.endswith("example.com"):
        _salir_con_error(
            "Configurá EMAIL_CONTACTO en .env: se usa para identificarte ante los sitios."
        )


@app.command()
def emails(limite: Annotated[int, typer.Option(help="Sitios a revisar en esta tanda")] = 20):
    """Busca el mail público en el sitio web de cada negocio (respeta robots.txt)."""
    s = get_settings()
    _exigir_email_contacto()
    buscador = BuscadorEmails(s.user_agent, s.pausa_entre_pedidos, s.paginas_por_sitio)
    with _sesion() as sesion:
        for p, motivo in servicio.completar_emails(sesion, buscador, limite):
            consola.print(f"#{p.id} {p.nombre}: {p.email or '-'} ({motivo})")


@app.command("listar")
def listar_cmd(
    estado: Annotated[str | None, typer.Option(help="Filtrar por estado")] = None,
    min_puntaje: Annotated[int, typer.Option(help="Puntaje mínimo")] = 0,
    limite: int = 30,
):
    """Muestra los prospectos ordenados por puntaje."""
    with _sesion() as sesion:
        filas = servicio.listar(sesion, estado, min_puntaje, limite)
    tabla = Table("ID", "Pts", "Negocio", "Teléfono", "Email", "Ciudad", "Fuente", "Estado")
    for p in filas:
        tabla.add_row(
            str(p.id),
            str(p.puntaje),
            p.nombre or "(datos vencidos)",
            p.telefono or "-",
            p.email or "-",
            p.ciudad,
            p.fuente,
            p.estado,
        )
    consola.print(tabla)


@app.command()
def ver(prospecto_id: int):
    """Muestra el detalle y el historial de un prospecto."""
    with _sesion() as sesion:
        try:
            p = servicio.obtener(sesion, prospecto_id)
        except ValueError as e:
            _salir_con_error(str(e))
        consola.print(f"[bold]#{p.id} {p.nombre or '(datos vencidos: usá refrescar)'}[/bold]")
        for etiqueta, valor in (
            ("Teléfono", p.telefono),
            ("Email", p.email),
            ("Sitio", p.sitio_web),
            ("Dirección", p.direccion),
            ("Reseñas", p.cant_resenas),
            ("Estado", p.estado),
            ("Puntaje", f"{p.puntaje} ({p.motivos_puntaje})"),
            ("Notas", p.notas),
        ):
            consola.print(f"  {etiqueta}: {valor if valor not in (None, '') else '-'}")
        for c in p.contactos:
            consola.print(f"  - {c.fecha:%Y-%m-%d} {c.canal}: {c.resultado}. {c.nota}")


@app.command()
def contacto(
    prospecto_id: int,
    canal: Annotated[str, typer.Option(help="llamada, whatsapp, email…")],
    resultado: Annotated[str, typer.Option(help="Ej.: 'no atendió', 'pidió info'")],
    nota: str = "",
    estado: Annotated[str | None, typer.Option(help="Nuevo estado (opcional)")] = None,
):
    """Registra un contacto con un prospecto."""
    with _sesion() as sesion:
        try:
            p = servicio.registrar_contacto(sesion, prospecto_id, canal, resultado, nota, estado)
        except ValueError as e:
            _salir_con_error(str(e))
    consola.print(f"Contacto registrado. Estado actual: {p.estado}")


@app.command()
def estado(prospecto_id: int, nuevo: str):
    """Cambia el estado de un prospecto.

    Opciones: nuevo, contactado, interesado, demo_agendada, cerrado, descartado, no_contactar.
    """
    with _sesion() as sesion:
        try:
            p = servicio.cambiar_estado(sesion, prospecto_id, nuevo)
        except ValueError as e:
            _salir_con_error(str(e))
    consola.print(f"#{p.id} ahora está en '{p.estado}'.")


@app.command("baja")
def baja(prospecto_id: int, motivo: str = "pidió no ser contactado"):
    """Agrega el negocio a la lista de no contactar (permanente)."""
    with _sesion() as sesion:
        try:
            servicio.marcar_no_contactar(sesion, prospecto_id, motivo)
        except ValueError as e:
            _salir_con_error(str(e))
    consola.print("Agregado a la lista de no contactar. No volverá a aparecer.")


@app.command()
def refrescar(limite: int = 50):
    """Renueva por id los datos vencidos (Google y TomTom) de los prospectos activos."""
    s = get_settings()
    with _sesion() as sesion:
        clientes = {}
        if s.google_maps_api_key:
            clientes["google"] = _cliente(sesion)
        if s.tomtom_api_key:
            clientes["tomtom"] = _cliente_tomtom(sesion)
        if not clientes:
            _salir_con_error("No hay claves configuradas (TOMTOM_API_KEY o GOOGLE_MAPS_API_KEY).")
        try:
            renovados, perdidos = servicio.refrescar(
                sesion, clientes, s.dias_vencimiento_google, limite
            )
        except ERRORES_FUENTE as e:
            _salir_con_error(str(e))
    consola.print(f"Renovados: {renovados} | ya no figuran en la fuente: {perdidos}")


@app.command()
def purgar():
    """Borra los datos vencidos de Google y TomTom (quedan el id y tus notas)."""
    with _sesion() as sesion:
        cantidad = servicio.purgar_vencidos(sesion)
    consola.print(f"Datos vencidos borrados en {cantidad} prospectos.")


@app.command()
def verificar(
    ids: Annotated[list[int], typer.Argument(help="IDs de los prospectos verificados")],
    nota: Annotated[str, typer.Option(help="Qué comprobaste, ej.: 'web y teléfono ok'")] = "",
):
    """Marca prospectos como verificados a mano en su sitio web (fecha de hoy)."""
    with _sesion() as sesion:
        try:
            lista = servicio.verificar(sesion, ids, nota)
        except ValueError as e:
            _salir_con_error(str(e))
    consola.print(f"Verificados: {', '.join(f'#{p.id}' for p in lista)}")


@app.command()
def exportar(
    archivo: Annotated[Path, typer.Option(help="Ruta .xlsx o .csv")] = Path("prospectos.xlsx"),
    estado: Annotated[str | None, typer.Option()] = None,
    min_puntaje: int = 0,
    rubro: Annotated[str | None, typer.Option(help="Solo este rubro (como se buscó)")] = None,
    ciudad: Annotated[str | None, typer.Option(help="Solo esta ciudad (como se buscó)")] = None,
    entrega: Annotated[
        bool, typer.Option(help="Archivo para un cliente: solo fuentes entregables y licencias")
    ] = False,
    solo_verificados: Annotated[
        bool, typer.Option(help="Con --entrega: solo los verificados a mano")
    ] = False,
    ingles: Annotated[
        bool, typer.Option(help="Con --entrega: encabezados y licencias en inglés")
    ] = False,
):
    """Exporta la lista de llamadas (o una entrega para un cliente) a Excel o CSV."""
    with _sesion() as sesion:
        servicio.purgar_vencidos(sesion)
        filas = servicio.listar(sesion, estado, min_puntaje, limite=10_000)
    if rubro:
        filas = [p for p in filas if p.rubro == rubro]
    if ciudad:
        filas = [p for p in filas if p.ciudad == ciudad]
    _, exportados, excluidos = exportar_archivo(filas, archivo, entrega, solo_verificados, ingles)
    consola.print(f"Exportados {exportados} prospectos a {archivo}")
    if entrega and excluidos:
        consola.print(
            f"[yellow]Quedaron afuera {excluidos}: datos de TomTom o Google (no se pueden "
            "entregar), descartados, bajas o sin verificar.[/yellow]"
        )


@app.command()
def uso():
    """Muestra cuántas consultas se usaron (TomTom hoy, Google este mes)."""
    s = get_settings()
    with _sesion() as sesion:
        consola.print(f"TomTom hoy: {consultas_de_hoy(sesion)} de {s.limite_tomtom_dia}")
        for tipo in ("text_search", "place_details"):
            usadas = consultas_del_mes(sesion, tipo)
            consola.print(f"Google {tipo} este mes: {usadas} de {s.limite_consultas_mes}")
