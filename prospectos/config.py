"""Configuración leída de variables de entorno o del archivo .env."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # Clave de la API oficial de Google Places (Google Cloud Console).
    google_maps_api_key: str = ""

    # Clave gratuita de TomTom (my.tomtom.com, sin tarjeta) y tope diario propio.
    tomtom_api_key: str = ""
    limite_tomtom_dia: int = 2000

    # Versión de Overture Maps a usar (vacío = la última publicada).
    overture_release: str = ""

    # Base de datos local. SQLite alcanza para uso personal; acepta PostgreSQL.
    database_url: str = "sqlite:///prospectos.db"

    # Tope propio de consultas por mes y por tipo, por debajo del cupo gratuito
    # de Google (1.000 para los productos Enterprise) para no generar costos.
    limite_consultas_mes: int = 900

    # Días que se conservan los datos que vienen de Google antes de borrarlos
    # o renovarlos por place_id. Solo el place_id se guarda sin vencimiento.
    dias_vencimiento_google: int = 30

    # Identificación honesta del programa al visitar sitios web de negocios.
    email_contacto: str = "sin-configurar@example.com"
    pausa_entre_pedidos: float = 2.0
    paginas_por_sitio: int = 3

    @property
    def user_agent(self) -> str:
        return f"BuscadorProspectos/1.0 (+{self.email_contacto})"


@lru_cache
def get_settings() -> Settings:
    return Settings()
