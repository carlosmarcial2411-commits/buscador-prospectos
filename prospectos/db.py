from sqlalchemy import Engine, create_engine, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


class Base(DeclarativeBase):
    pass


def crear_sesion(database_url: str) -> sessionmaker[Session]:
    if database_url.startswith("postgres://"):
        database_url = database_url.replace("postgres://", "postgresql+psycopg://", 1)
    engine = create_engine(database_url, pool_pre_ping=True)
    from prospectos import models  # noqa: F401  (registra las tablas)

    Base.metadata.create_all(engine)
    _migrar(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)


# Columnas agregadas después de la primera versión: (tabla, columna, tipo SQLite, tipo PostgreSQL)
_COLUMNAS_NUEVAS = (("prospectos", "verificado_el", "DATETIME", "TIMESTAMP WITH TIME ZONE"),)


def _migrar(engine: Engine) -> None:
    """Agrega a una base existente las columnas nuevas, sin tocar los datos."""
    inspector = inspect(engine)
    for tabla, columna, tipo_sqlite, tipo_pg in _COLUMNAS_NUEVAS:
        existentes = {c["name"] for c in inspector.get_columns(tabla)}
        if columna in existentes:
            continue
        tipo = tipo_pg if engine.dialect.name == "postgresql" else tipo_sqlite
        with engine.begin() as con:
            con.execute(text(f"ALTER TABLE {tabla} ADD COLUMN {columna} {tipo}"))
