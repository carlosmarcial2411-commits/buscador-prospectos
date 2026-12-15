"""Fuente abierta: lugares de Overture Maps (Meta, Microsoft, Amazon, TomTom y otros).

No necesita clave ni cuenta. Los archivos son públicos en S3 y se consultan con DuckDB,
que solo baja las partes de los archivos que caen dentro del recuadro de la ciudad.

Licencias (se agregan solas en las exportaciones):
- La mayoría de los lugares: CDLA Permissive 2.0. Se pueden guardar y entregar a
  clientes, acompañados del texto de la licencia.
- Los lugares que vienen de Foursquare: Apache 2.0. Hay que entregar la licencia e
  indicar que los datos se modificaron y cuándo. Se guardan con fuente "overture_fsq".
"""

from __future__ import annotations

import re
from collections.abc import Callable

import httpx

from prospectos.osm import RUBROS, SINONIMOS, ClienteOSM, filtros_de_rubro, normalizar
from prospectos.places import Lugar

URL_STAC = "https://stac.overturemaps.org/catalog.json"
RUTA_S3 = "s3://overturemaps-us-west-2/release/{release}/theme=places/type=place/*"
LICENCIA_CDLA = "https://cdla.dev/permissive-2-0/"
LICENCIA_APACHE = "https://www.apache.org/licenses/LICENSE-2.0"
ATRIBUCION_OVERTURE = (
    "Datos de negocios: © Overture Maps Foundation, licencia CDLA Permissive 2.0 "
    f"({LICENCIA_CDLA})."
)
ATRIBUCION_FOURSQUARE = (
    "Incluye datos de Foursquare Open Source Places distribuidos por Overture Maps, "
    f"licencia Apache 2.0 ({LICENCIA_APACHE}). Los datos fueron filtrados y normalizados "
    "para esta lista en la fecha de generación."
)

# Palabras que se buscan en la categoría de Overture (en inglés, snake_case).
CATEGORIAS = {
    "limpieza": ["clean", "maid", "janitor"],
    "jardineria": ["landscap", "lawn", "gardener", "tree_service"],
    "techos": ["roof"],
    "pintura": ["painting", "painter"],
    "construccion": ["contractor", "construction", "remodel", "builder"],
    "plomeria": ["plumb"],
    "electricidad": ["electrician", "electrical"],
    "aire acondicionado": ["hvac", "air_condition", "heating"],
}
# Categorías que contienen las palabras de arriba pero son de otro negocio.
EXCLUIR = {
    "limpieza": ["dry_clean", "laundr", "car_wash", "dentist", "teeth", "pool", "donut"],
    "pintura": ["paintball", "art_", "nail"],
    "electricidad": ["electronics", "store"],
}
# Para los rubros de servicios, solo se aceptan lugares con estas categorías básicas
# (o sin categoría): así no entran tiendas, fábricas ni restaurantes.
CATEGORIAS_DE_SERVICIO = {
    "",
    "home_service",
    "professional_service",
    "b2b_service",
    "technical_service",
    "corporate_or_business_office",
    "b2b_office_and_professional_service",
}
# Palabras del nombre, completas. "maid" no debe traer "Bridesmaids" ni "Maida's".
NOMBRES = {"limpieza": ["cleaning", "cleaners", "limpieza", "janitorial", "maid", "maids"]}
CONFIANZA_MINIMA = 0.6
_RELEASE = re.compile(r"^\d{4}-\d{2}-\d{2}\.\d+$")


class ErrorOverture(Exception):
    pass


def clave_de_rubro(rubro: str) -> str | None:
    """Traduce el rubro escrito por el usuario a una de las claves conocidas."""
    clave = normalizar(rubro)
    for nombre in RUBROS:
        if nombre in clave:
            return nombre
    for sinonimo, nombre in SINONIMOS.items():
        if sinonimo in clave:
            return nombre
    return None


def patrones(rubro: str) -> tuple[str, str, list[str]]:
    """Devuelve (regex de categoría, regex de nombre, exclusiones) para un rubro."""
    clave = clave_de_rubro(rubro)
    _, palabras_nombre = filtros_de_rubro(rubro)
    palabras_nombre = NOMBRES.get(clave, palabras_nombre) if clave else palabras_nombre
    palabras_categoria = CATEGORIAS.get(clave, palabras_nombre) if clave else palabras_nombre
    # Solo letras, números, "_" y espacios: así la expresión regular no se puede romper.
    limpiar = lambda lista: [re.sub(r"[^a-z0-9_ ]", "", p) for p in lista]  # noqa: E731
    palabras_categoria, palabras_nombre = limpiar(palabras_categoria), limpiar(palabras_nombre)
    if not all(palabras_categoria + palabras_nombre):
        raise ErrorOverture("Rubro vacío o inválido.")
    regex_cat = "|".join(palabras_categoria)
    regex_nom = r"\b(" + "|".join(palabras_nombre) + r")\b"
    return regex_cat, regex_nom, EXCLUIR.get(clave, []) if clave else []


CONSULTA = """
SELECT
    id,
    names.primary AS nombre,
    coalesce(basic_category, '') AS categoria_basica,
    lower(
        coalesce(CAST(taxonomy AS VARCHAR), '') || ' ' || coalesce(basic_category, '')
    ) AS categorias,
    confidence,
    websites,
    phones,
    emails,
    addresses,
    coalesce(operating_status, 'open') AS operativo,
    lower(coalesce(CAST(sources AS VARCHAR), '')) LIKE '%foursquare%' AS de_foursquare
FROM read_parquet('{ruta}', hive_partitioning = true)
WHERE bbox.xmin BETWEEN $oeste AND $este
  AND bbox.ymin BETWEEN $sur AND $norte
  AND coalesce(confidence, 0) >= $confianza
  AND coalesce(operating_status, 'open') <> 'permanently_closed'
  AND (
      regexp_matches(
          lower(coalesce(CAST(taxonomy AS VARCHAR), '') || ' ' || coalesce(basic_category, '')),
          $regex_cat
      )
      OR regexp_matches(lower(coalesce(names.primary, '')), $regex_nom)
  )
ORDER BY confidence DESC
LIMIT $limite
"""


def _primero(lista) -> str | None:
    """Primer valor no vacío de la lista (Overture a veces trae textos vacíos)."""
    return next((v.strip() for v in lista or [] if v and v.strip()), None)


def _direccion(direcciones) -> str | None:
    if not direcciones:
        return None
    d = direcciones[0] or {}
    partes = [d.get("freeform"), d.get("locality"), d.get("region"), d.get("postcode")]
    texto = ", ".join(p for p in partes if p)
    return texto or None


def lugar_desde_fila(fila: dict) -> Lugar:
    return Lugar(
        place_id=f"ovr:{fila['id']}",
        nombre=fila["nombre"],
        direccion=_direccion(fila.get("addresses")),
        telefono=_primero(fila.get("phones")),
        sitio_web=_primero(fila.get("websites")),
        rating=None,
        cant_resenas=None,
        estado_negocio="OPERATIONAL" if fila.get("operativo") == "open" else "CLOSED_TEMPORARILY",
        tipo=(fila.get("categoria_basica") or None),
        email=_primero(fila.get("emails")),
    )


class ClienteOverture:
    def __init__(
        self,
        geocodificador: ClienteOSM,
        release: str | None = None,
        ruta: str | None = None,
        conectar: Callable | None = None,
        http: httpx.Client | None = None,
    ) -> None:
        """`ruta` permite apuntar a archivos locales (se usa en los tests)."""
        self.geocodificador = geocodificador
        self.release = release
        self.ruta = ruta
        self.conectar = conectar
        self.http = http or httpx.Client(timeout=20)

    def release_actual(self) -> str:
        if self.release:
            return self.release
        try:
            datos = self.http.get(URL_STAC).json()
        except (httpx.HTTPError, ValueError) as e:
            raise ErrorOverture(f"No se pudo consultar la última versión de Overture: {e}") from e
        release = str(datos.get("latest", ""))
        if not _RELEASE.match(release):
            raise ErrorOverture("El catálogo de Overture no indicó una versión válida.")
        self.release = release
        return release

    def _ruta(self) -> str:
        if self.ruta:
            return self.ruta
        return RUTA_S3.format(release=self.release_actual())

    def _conexion(self):
        if self.conectar:
            return self.conectar()
        import duckdb

        con = duckdb.connect()
        con.execute("INSTALL httpfs; LOAD httpfs; SET s3_region = 'us-west-2';")
        return con

    def buscar(self, rubro: str, ciudad: str, limite: int = 500) -> tuple[list[Lugar], set[str]]:
        """Devuelve los lugares y los ids de los que vienen de Foursquare (otra licencia)."""
        regex_cat, regex_nom, excluir = patrones(rubro)
        solo_servicios = clave_de_rubro(rubro) is not None
        sur, oeste, norte, este = self.geocodificador.caja_de_ciudad(ciudad)
        ruta = self._ruta()
        if "'" in ruta:
            raise ErrorOverture("Ruta de datos inválida.")
        con = self._conexion()
        try:
            cursor = con.execute(
                CONSULTA.format(ruta=ruta),
                {
                    "oeste": oeste,
                    "este": este,
                    "sur": sur,
                    "norte": norte,
                    "confianza": CONFIANZA_MINIMA,
                    "regex_cat": regex_cat,
                    "regex_nom": regex_nom,
                    "limite": limite,
                },
            )
            columnas = [c[0] for c in cursor.description]
            filas = [dict(zip(columnas, f, strict=True)) for f in cursor.fetchall()]
        except Exception as e:  # DuckDB lanza distintos tipos según el fallo (red, esquema)
            raise ErrorOverture(f"Falló la consulta a Overture: {e}") from e
        finally:
            con.close()

        lugares: list[Lugar] = []
        de_foursquare: set[str] = set()
        for fila in filas:
            if not fila.get("nombre"):
                continue
            if any(x in fila["categorias"] for x in excluir):
                continue
            if (
                solo_servicios
                and (fila.get("categoria_basica") or "") not in CATEGORIAS_DE_SERVICIO
            ):
                continue
            lugar = lugar_desde_fila(fila)
            if fila.get("de_foursquare"):
                de_foursquare.add(lugar.place_id)
            lugares.append(lugar)
        return lugares, de_foursquare
