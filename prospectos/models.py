"""Tablas de la base.

Fuentes: "google" (Places API), "tomtom" (Search API), "osm" (OpenStreetMap, licencia
ODbL) y "overture" / "overture_fsq" (Overture Maps, licencias CDLA Permissive 2.0 y
Apache 2.0). Los datos abiertos se pueden guardar citando la fuente, por eso no vencen.
Los de Google y TomTom vencen y se renuevan por id.

Separación clave para cumplir los términos de Google Maps Platform:
- Datos de Google (nombre, dirección, teléfono, web, rating): tienen fecha de
  vencimiento (`datos_google_hasta`) y se borran o renuevan al vencer.
- place_id: Google permite guardarlo sin vencimiento.
- Datos propios (estado, notas, historial, bajas): son tuyos y se conservan.
"""

from datetime import UTC, datetime

from sqlalchemy import DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from prospectos.db import Base

ESTADOS = (
    "nuevo",
    "contactado",
    "interesado",
    "demo_agendada",
    "cerrado",
    "descartado",
    "no_contactar",
)


def ahora() -> datetime:
    return datetime.now(UTC)


class Prospecto(Base):
    __tablename__ = "prospectos"

    id: Mapped[int] = mapped_column(primary_key=True)
    place_id: Mapped[str] = mapped_column(String(300), unique=True, index=True)
    # google | tomtom | osm | overture | overture_fsq (Overture con datos de Foursquare)
    fuente: Mapped[str] = mapped_column(String(20), default="google")

    # Contexto de la búsqueda (dato propio)
    rubro: Mapped[str] = mapped_column(String(100))
    ciudad: Mapped[str] = mapped_column(String(100))

    # Datos de Google: temporales
    nombre: Mapped[str | None] = mapped_column(String(300))
    direccion: Mapped[str | None] = mapped_column(String(500))
    telefono: Mapped[str | None] = mapped_column(String(50))
    sitio_web: Mapped[str | None] = mapped_column(String(500))
    rating: Mapped[float | None] = mapped_column(Float)
    cant_resenas: Mapped[int | None] = mapped_column(Integer)
    estado_negocio: Mapped[str | None] = mapped_column(String(50))
    tipo: Mapped[str | None] = mapped_column(String(100))
    datos_google_hasta: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # Mail público encontrado en el sitio web del propio negocio
    email: Mapped[str | None] = mapped_column(String(300))
    email_fuente: Mapped[str | None] = mapped_column(String(500))
    email_revisado: Mapped[bool] = mapped_column(default=False)

    # Datos propios
    verificado_el: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    puntaje: Mapped[int] = mapped_column(Integer, default=0)
    motivos_puntaje: Mapped[str] = mapped_column(Text, default="")
    estado: Mapped[str] = mapped_column(String(30), default="nuevo", index=True)
    notas: Mapped[str] = mapped_column(Text, default="")
    creado: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)
    actualizado: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=ahora, onupdate=ahora
    )

    contactos: Mapped[list["Contacto"]] = relationship(
        back_populates="prospecto", cascade="all, delete-orphan", order_by="Contacto.fecha"
    )


class Contacto(Base):
    """Historial de cada llamada, WhatsApp o mail con un prospecto."""

    __tablename__ = "contactos"

    id: Mapped[int] = mapped_column(primary_key=True)
    prospecto_id: Mapped[int] = mapped_column(ForeignKey("prospectos.id"))
    fecha: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)
    canal: Mapped[str] = mapped_column(String(30))
    resultado: Mapped[str] = mapped_column(String(200))
    nota: Mapped[str] = mapped_column(Text, default="")

    prospecto: Mapped[Prospecto] = relationship(back_populates="contactos")


class NoContactar(Base):
    """Lista de bajas: negocios que pidieron no ser contactados.

    Se respeta para siempre (CAN-SPAM exige honrar las bajas), incluso si el
    negocio vuelve a aparecer en otra búsqueda.
    """

    __tablename__ = "no_contactar"

    id: Mapped[int] = mapped_column(primary_key=True)
    place_id: Mapped[str | None] = mapped_column(String(300), index=True)
    telefono: Mapped[str | None] = mapped_column(String(50), index=True)
    email: Mapped[str | None] = mapped_column(String(300), index=True)
    motivo: Mapped[str] = mapped_column(String(300), default="")
    fecha: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)


class ConsultaApi(Base):
    """Registro de cada pedido a Google, para controlar el tope mensual."""

    __tablename__ = "consultas_api"

    id: Mapped[int] = mapped_column(primary_key=True)
    fecha: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora, index=True)
    tipo: Mapped[str] = mapped_column(String(30))
    consulta: Mapped[str] = mapped_column(String(300))
    resultados: Mapped[int] = mapped_column(Integer, default=0)
