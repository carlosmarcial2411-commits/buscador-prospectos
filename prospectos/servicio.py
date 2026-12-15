"""Lógica principal: buscar, completar mails, puntuar, vencer datos y registrar contactos."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from prospectos.emails import BuscadorEmails
from prospectos.models import ESTADOS, Contacto, NoContactar, Prospecto
from prospectos.osm import ClienteOSM
from prospectos.overture import ClienteOverture
from prospectos.places import ClientePlaces, Lugar
from prospectos.puntaje import calcular_puntaje
from prospectos.tomtom import ClienteTomTom

CAMPOS_GOOGLE = (
    "nombre",
    "direccion",
    "telefono",
    "sitio_web",
    "rating",
    "cant_resenas",
    "estado_negocio",
    "tipo",
)
ESTADOS_CERRADOS = ("descartado", "no_contactar", "cerrado")
# Fuentes cuyos datos no se pueden guardar para siempre: vencen y se renuevan por id.
FUENTES_CON_VENCIMIENTO = ("google", "tomtom")
# Fuentes abiertas cuyos datos se pueden entregar a un cliente, con su atribución.
FUENTES_ENTREGABLES = ("osm", "overture", "overture_fsq")
NOMBRE_FUENTE = {
    "osm": "OpenStreetMap",
    "overture": "Overture Maps",
    "overture_fsq": "Foursquare vía Overture Maps",
    "tomtom": "TomTom",
    "google": "Google Maps",
}


def a_utc(fecha: datetime | None) -> datetime | None:
    """SQLite devuelve fechas sin zona horaria: se asumen UTC."""
    if fecha is not None and fecha.tzinfo is None:
        return fecha.replace(tzinfo=UTC)
    return fecha


@dataclass
class ResumenBusqueda:
    paginas: int = 0
    nuevos: int = 0
    actualizados: int = 0
    salteados_baja: int = 0


def esta_en_baja(sesion: Session, place_id: str, telefono: str | None, email: str | None) -> bool:
    condiciones = [NoContactar.place_id == place_id]
    if telefono:
        condiciones.append(NoContactar.telefono == telefono)
    if email:
        condiciones.append(NoContactar.email == email)
    return sesion.scalar(select(NoContactar.id).where(or_(*condiciones)).limit(1)) is not None


def recalcular_puntaje(p: Prospecto) -> None:
    puntaje, motivos = calcular_puntaje(
        telefono=p.telefono,
        sitio_web=p.sitio_web,
        cant_resenas=p.cant_resenas,
        estado_negocio=p.estado_negocio,
        nombre=p.nombre,
        email=p.email,
    )
    p.puntaje = puntaje
    p.motivos_puntaje = "; ".join(motivos)


def _aplicar_lugar(p: Prospecto, lugar: Lugar, dias_vencimiento: int) -> None:
    for campo in CAMPOS_GOOGLE:
        setattr(p, campo, getattr(lugar, campo))
    if p.fuente in FUENTES_CON_VENCIMIENTO:
        p.datos_google_hasta = datetime.now(UTC) + timedelta(days=dias_vencimiento)
    if lugar.email and not p.email:
        p.email, p.email_revisado = lugar.email, True
        p.email_fuente = NOMBRE_FUENTE.get(p.fuente, p.fuente)
    recalcular_puntaje(p)


def _guardar_lugares(
    sesion: Session,
    lugares: list[Lugar],
    rubro: str,
    ciudad: str,
    fuente: str,
    dias_vencimiento: int,
    resumen: "ResumenBusqueda",
) -> None:
    for lugar in lugares:
        if esta_en_baja(sesion, lugar.place_id, lugar.telefono, lugar.email):
            resumen.salteados_baja += 1
            continue
        p = sesion.scalar(select(Prospecto).where(Prospecto.place_id == lugar.place_id))
        if p is None:
            p = Prospecto(place_id=lugar.place_id, rubro=rubro, ciudad=ciudad, fuente=fuente)
            sesion.add(p)
            resumen.nuevos += 1
        else:
            resumen.actualizados += 1
        _aplicar_lugar(p, lugar, dias_vencimiento)
    sesion.commit()


def buscar(
    sesion: Session,
    cliente: ClientePlaces,
    rubro: str,
    ciudad: str,
    paginas: int = 1,
    dias_vencimiento: int = 30,
) -> ResumenBusqueda:
    """Busca con Google Places (hasta 3 páginas de 20 resultados)."""
    resumen = ResumenBusqueda()
    texto = f"{rubro} en {ciudad}"
    token: str | None = None
    for _ in range(max(1, min(paginas, 3))):
        lugares, token = cliente.buscar_texto(texto, token)
        resumen.paginas += 1
        _guardar_lugares(sesion, lugares, rubro, ciudad, "google", dias_vencimiento, resumen)
        if not token:
            break
    return resumen


def buscar_tomtom(
    sesion: Session,
    cliente: ClienteTomTom,
    rubro: str,
    ciudad: str,
    paginas: int = 1,
    dias_vencimiento: int = 30,
) -> ResumenBusqueda:
    """Busca con TomTom (gratis, sin tarjeta). Los datos vencen como los de Google."""
    resumen = ResumenBusqueda(paginas=paginas)
    lugares = cliente.buscar(rubro, ciudad, paginas)
    _guardar_lugares(sesion, lugares, rubro, ciudad, "tomtom", dias_vencimiento, resumen)
    return resumen


def buscar_osm(sesion: Session, cliente: ClienteOSM, rubro: str, ciudad: str) -> ResumenBusqueda:
    """Busca con OpenStreetMap (gratis, sin clave). Los datos no vencen (licencia ODbL)."""
    resumen = ResumenBusqueda(paginas=1)
    lugares = cliente.buscar(rubro, ciudad)
    _guardar_lugares(sesion, lugares, rubro, ciudad, "osm", 0, resumen)
    return resumen


def buscar_overture(
    sesion: Session, cliente: ClienteOverture, rubro: str, ciudad: str, limite: int = 500
) -> ResumenBusqueda:
    """Busca con Overture Maps (gratis, sin clave). Los datos no vencen (licencias abiertas)."""
    resumen = ResumenBusqueda(paginas=1)
    lugares, de_foursquare = cliente.buscar(rubro, ciudad, limite)
    comunes = [lu for lu in lugares if lu.place_id not in de_foursquare]
    foursquare = [lu for lu in lugares if lu.place_id in de_foursquare]
    _guardar_lugares(sesion, comunes, rubro, ciudad, "overture", 0, resumen)
    _guardar_lugares(sesion, foursquare, rubro, ciudad, "overture_fsq", 0, resumen)
    return resumen


def verificar(sesion: Session, ids: list[int], nota: str = "") -> list[Prospecto]:
    """Marca prospectos como verificados a mano en su sitio web, con fecha y nota opcional."""
    prospectos = [obtener(sesion, i) for i in ids]
    ahora_ = datetime.now(UTC)
    for p in prospectos:
        p.verificado_el = ahora_
        if nota:
            linea = f"Verificado {ahora_:%Y-%m-%d}: {nota}"
            p.notas = f"{p.notas}\n{linea}" if p.notas else linea
    sesion.commit()
    return prospectos


def completar_emails(
    sesion: Session, buscador: BuscadorEmails, limite: int = 20
) -> list[tuple[Prospecto, str]]:
    """Busca el mail en el sitio web de los prospectos que todavía no se revisaron."""
    pendientes = sesion.scalars(
        select(Prospecto)
        .where(
            Prospecto.email_revisado.is_(False),
            Prospecto.sitio_web.is_not(None),
            Prospecto.estado.not_in(ESTADOS_CERRADOS),
        )
        .order_by(Prospecto.puntaje.desc())
        .limit(limite)
    ).all()
    resultados = []
    for p in pendientes:
        r = buscador.buscar(p.sitio_web)
        p.email_revisado = True
        if r.email and esta_en_baja(sesion, p.place_id, None, r.email):
            r.email, r.motivo = None, "el mail está en la lista de bajas"
        p.email, p.email_fuente = r.email, r.fuente
        recalcular_puntaje(p)
        sesion.commit()
        resultados.append((p, r.motivo))
    return resultados


def vencidos(sesion: Session, cuando: datetime | None = None) -> list[Prospecto]:
    cuando = cuando or datetime.now(UTC)
    return [
        p
        for p in sesion.scalars(
            select(Prospecto).where(
                Prospecto.fuente.in_(FUENTES_CON_VENCIMIENTO),
                Prospecto.datos_google_hasta.is_not(None),
            )
        ).all()
        if a_utc(p.datos_google_hasta) <= cuando
    ]


def purgar_vencidos(sesion: Session, cuando: datetime | None = None) -> int:
    """Borra los datos de Google vencidos. Quedan el place_id y tus datos propios."""
    lista = vencidos(sesion, cuando)
    for p in lista:
        for campo in CAMPOS_GOOGLE:
            setattr(p, campo, None)
        p.datos_google_hasta = None
    sesion.commit()
    return len(lista)


def refrescar(
    sesion: Session,
    clientes: dict,
    dias_vencimiento: int = 30,
    limite: int = 50,
) -> tuple[int, int]:
    """Renueva por id los prospectos activos con datos vencidos o borrados.

    `clientes` relaciona cada fuente con su cliente, p. ej. {"google": ..., "tomtom": ...};
    las fuentes sin cliente se saltean. Devuelve (renovados, ya_no_existen).
    """
    ahora_ = datetime.now(UTC)
    activos = sesion.scalars(
        select(Prospecto).where(
            Prospecto.estado.not_in(ESTADOS_CERRADOS), Prospecto.fuente.in_(list(clientes))
        )
    ).all()
    a_renovar = [
        p for p in activos if p.datos_google_hasta is None or a_utc(p.datos_google_hasta) <= ahora_
    ][:limite]
    renovados = perdidos = 0
    for p in a_renovar:
        lugar = clientes[p.fuente].detalles(p.place_id)
        if lugar is None:
            p.estado = "descartado"
            p.notas = (p.notas + "\n" if p.notas else "") + "Ya no figura en la fuente."
            perdidos += 1
        else:
            _aplicar_lugar(p, lugar, dias_vencimiento)
            renovados += 1
        sesion.commit()
    return renovados, perdidos


def registrar_contacto(
    sesion: Session,
    prospecto_id: int,
    canal: str,
    resultado: str,
    nota: str = "",
    nuevo_estado: str | None = None,
) -> Prospecto:
    p = obtener(sesion, prospecto_id)
    if p.estado == "no_contactar":
        raise ValueError("Este negocio pidió no ser contactado.")
    p.contactos.append(Contacto(canal=canal, resultado=resultado, nota=nota))
    if nuevo_estado:
        cambiar_estado(sesion, prospecto_id, nuevo_estado)
    elif p.estado == "nuevo":
        p.estado = "contactado"
    sesion.commit()
    return p


def cambiar_estado(sesion: Session, prospecto_id: int, estado: str) -> Prospecto:
    if estado not in ESTADOS:
        raise ValueError(f"Estado inválido. Opciones: {', '.join(ESTADOS)}")
    if estado == "no_contactar":
        return marcar_no_contactar(sesion, prospecto_id)
    p = obtener(sesion, prospecto_id)
    p.estado = estado
    sesion.commit()
    return p


def marcar_no_contactar(sesion: Session, prospecto_id: int, motivo: str = "") -> Prospecto:
    p = obtener(sesion, prospecto_id)
    sesion.add(NoContactar(place_id=p.place_id, telefono=p.telefono, email=p.email, motivo=motivo))
    p.estado = "no_contactar"
    sesion.commit()
    return p


def obtener(sesion: Session, prospecto_id: int) -> Prospecto:
    p = sesion.get(Prospecto, prospecto_id)
    if p is None:
        raise ValueError(f"No existe el prospecto {prospecto_id}.")
    return p


def listar(
    sesion: Session, estado: str | None = None, min_puntaje: int = 0, limite: int = 50
) -> list[Prospecto]:
    consulta = select(Prospecto).where(Prospecto.puntaje >= min_puntaje)
    if estado:
        consulta = consulta.where(Prospecto.estado == estado)
    else:
        consulta = consulta.where(Prospecto.estado.not_in(("no_contactar", "descartado")))
    return list(
        sesion.scalars(consulta.order_by(Prospecto.puntaje.desc(), Prospecto.id).limit(limite))
    )
