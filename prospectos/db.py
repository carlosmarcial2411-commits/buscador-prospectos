from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


class Base(DeclarativeBase):
    pass


def crear_sesion(database_url: str) -> sessionmaker[Session]:
    if database_url.startswith("postgres://"):
        database_url = database_url.replace("postgres://", "postgresql+psycopg://", 1)
    engine = create_engine(database_url, pool_pre_ping=True)
    from prospectos import models  # noqa: F401  (registra las tablas)

    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)
