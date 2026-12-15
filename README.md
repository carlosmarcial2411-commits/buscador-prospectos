# Buscador de Prospectos (EE. UU.)

![CI](https://github.com/carlosmarcial2411-commits/buscador-prospectos/actions/workflows/ci.yml/badge.svg)

Herramienta de línea de comandos en Python para **encontrar, puntuar y gestionar clientes
potenciales** (pequeños negocios de servicios en Estados Unidos) a partir de tres fuentes
legales: **TomTom Search API** (gratis, sin tarjeta), **OpenStreetMap** (gratis, sin clave) y
la **API oficial de Google Places**, con reglas incorporadas para cumplir sus términos de uso
y las normas de contacto comercial de EE. UU.

## Fuentes de datos

| | Overture Maps (`--fuente overture`) | TomTom (`--fuente tomtom`, por defecto) | OpenStreetMap (`--fuente osm`) | Google Places (`--fuente google`) |
|---|---|---|---|---|
| Costo | Gratis, sin clave ni cuenta | Cupo gratis diario, **sin tarjeta**; al agotarse responde 429 y no cobra | Gratis, sin clave | Cupo gratis mensual; requiere tarjeta |
| Cobertura | Alta (Meta, Microsoft, Foursquare y otros) | Alta (datos comerciales) | Menor: depende de la comunidad | Muy alta |
| Guardado | Permitido (CDLA Permissive 2.0 / Apache 2.0) | Solo el id; el resto vence a los 30 días | Permitido citando la fuente (ODbL) | Solo el `place_id`; el resto vence |
| Entregar a un cliente | **Sí**, con la licencia | No | Sí, con la atribución | No |
| Mails | A veces en el propio dato | No; se buscan en el sitio web del negocio | A veces en el propio mapa | No; se buscan en el sitio web |

Overture Maps publica sus lugares como archivos Parquet públicos. El programa los consulta
con DuckDB, que solo baja las partes de los archivos que caen dentro del recuadro de la
ciudad (lo obtiene de Nominatim). Usa la última versión publicada en el catálogo de Overture,
descarta los lugares cerrados o con poca confianza, y guarda aparte los que vienen de
Foursquare porque llevan otra licencia (Apache 2.0).

TomTom guarda los negocios en inglés, así que el programa traduce los rubros más comunes
("limpieza" → "house cleaning", "jardinería" → "landscaping", etc.) y busca en un radio de
40 km alrededor del centro de la ciudad, en páginas de 100 resultados. Tiene un tope diario
propio (2.000 por defecto) por debajo del cupo gratuito.

OpenStreetMap usa servidores públicos y voluntarios (Nominatim y Overpass). El programa
respeta sus políticas (User-Agent identificado, 1 pedido por segundo a Nominatim) y, si un
servidor de Overpass está caído o saturado, prueba el siguiente; si fallan todos, lo informa
en vez de devolver una lista vacía.

Pensada para vendedores B2B remotos: busca negocios por rubro y ciudad, encuentra el mail de
contacto público en el sitio web del propio negocio, ordena la lista según qué tan buen
prospecto es cada uno, y funciona como un CRM simple (estados, historial de contactos y lista
de bajas) con exportación a Excel.

## Qué hace

| Comando | Para qué |
|---|---|
| `buscar` | Busca negocios por rubro + ciudad en OpenStreetMap o Google y los guarda (sin duplicados). |
| `emails` | Busca el mail público en el sitio web de cada negocio, respetando `robots.txt`. |
| `listar` / `ver` | Muestra los prospectos ordenados por puntaje, con el motivo de cada puntaje. |
| `contacto` / `estado` | Registra llamadas, WhatsApp o mails y avanza el estado de cada prospecto. |
| `baja` | Agrega un negocio a la lista de no contactar, que se respeta para siempre. |
| `refrescar` / `purgar` | Renueva o borra los datos de Google vencidos. |
| `exportar` | Genera la lista de llamadas en `.xlsx` o `.csv`. |
| `uso` | Muestra cuántas consultas a Google se usaron este mes. |

## Cumplimiento legal y de términos de uso

Esto no es asesoramiento legal; son las reglas que el programa aplica por diseño.

**TomTom**
- Clave gratuita de my.tomtom.com, sin tarjeta: si se agota el cupo, la API corta (429).
- Los datos de TomTom se tratan como los de Google: vencen y se renuevan por id, y las
  exportaciones incluyen "© TomTom".

**OpenStreetMap**
- Datos bajo licencia ODbL: las exportaciones incluyen "© colaboradores de OpenStreetMap".
- Uso moderado de los servidores públicos, con identificación y pausas.

**Google Maps Platform**
- Usa solo la **API oficial** con clave propia. No hace scraping de Google Maps.
- Guarda sin vencimiento **solo el `place_id`**, que los términos permiten almacenar. El resto
  de los datos de Google (nombre, teléfono, dirección, web, rating) vence a los 30 días
  (configurable): `purgar` los borra y `refrescar` los vuelve a pedir por `place_id`.
  Antes de exportar se purgan los vencidos automáticamente.
- Pide solo los campos necesarios (field mask), y las exportaciones incluyen la atribución
  a Google Maps.
- Tope propio de consultas por mes (900 por defecto) por debajo del cupo gratuito, para no
  generar costos.

**Sitios web de los negocios**
- Lee y respeta `robots.txt`; si no puede leerlo por un error del servidor, no entra.
- Se identifica con un User-Agent que incluye tu mail de contacto.
- Visita como máximo 3 páginas por sitio (inicio y contacto) con pausa entre pedidos.
- Solo toma mails de contacto **publicados por el propio negocio**. No inicia sesión, no
  completa formularios, no compra listas.

**Contacto comercial en EE. UU.**
- **CAN-SPAM** (mails comerciales): identificate con tu nombre real, usá un asunto honesto,
  incluí una dirección postal y una forma de darse de baja, y honrá las bajas. El comando
  `baja` las guarda para siempre y el programa no vuelve a mostrar ese negocio aunque
  aparezca en otra búsqueda.
- **TCPA** (llamadas y SMS): la herramienta está pensada para **llamadas y mensajes
  manuales, de a uno**. No la uses con marcadores automáticos, mensajes pregrabados ni SMS
  masivos, que requieren consentimiento previo.
- Respetá los horarios del cliente (zona horaria de EE. UU.) y cualquier pedido de no
  volver a contactar.

## Entregas para clientes

Para vender listas de prospectos, solo se pueden entregar datos de fuentes cuya licencia
lo permite. El modo de entrega se encarga de eso:

```bash
python -m prospectos buscar --rubro "limpieza" --ciudad "Houston, TX" --fuente overture
python -m prospectos emails --limite 50          # mail público desde el sitio de cada negocio
python -m prospectos verificar 12 15 18 --nota "web y teléfono ok"
python -m prospectos exportar --entrega --solo-verificados --rubro limpieza --archivo entrega.xlsx
```

El archivo de entrega:

- Incluye solo datos de Overture y OpenStreetMap. Los de TomTom y Google quedan afuera,
  porque sus términos no permiten entregarlos a terceros.
- No incluye notas internas, estados ni historial de contactos.
- Muestra la fuente de cada negocio, dónde se publicó el mail y la fecha de verificación.
- Trae una hoja "Fuentes y licencias" con la atribución y la licencia de cada fuente.
- Respeta la lista de bajas y saca los descartados.

## Puntaje (0–100)

Cada prospecto recibe puntos con un motivo visible:

| Criterio | Puntos |
|---|---|
| Tiene teléfono (sin teléfono el puntaje es 0) | +35 |
| Nombre en español | +25 |
| Sin sitio web (poca atención digital) | +15 |
| Menos de 30 reseñas (negocio chico) | +15 |
| Mail de contacto disponible | +10 |

Los negocios que no figuran como operativos quedan en 0.

## Instalación

Requiere Python 3.11 o superior.

```bash
git clone https://github.com/carlosmarcial2411-commits/buscador-prospectos.git
cd buscador-prospectos
python -m venv .venv
# Windows: .venv\Scripts\activate    Linux/Mac: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env    # en Windows: copy .env.example .env
```

Completá `.env` con tu `TOMTOM_API_KEY` (gratis en [my.tomtom.com](https://my.tomtom.com),
sin tarjeta) y tu `EMAIL_CONTACTO` (obligatorio para OpenStreetMap y para buscar mails). La
clave de Google es opcional.

### Cómo obtener la clave de Google sin gastar

1. Entrá a [Google Cloud Console](https://console.cloud.google.com/), creá un proyecto y
   activá la facturación (Google pide una tarjeta aunque el uso sea gratuito).
2. Activá **Places API (New)** en "APIs y servicios".
3. En "Credenciales", creá una **clave de API** y restringila a Places API (New).
4. En "Facturación → Presupuestos y alertas", creá un presupuesto de USD 1 con alertas.
5. En "Cuotas", podés limitar las solicitudes diarias de Places API para tener un tope duro.

Las búsquedas con teléfono y sitio web son de categoría Enterprise: tienen un cupo gratuito
mensual de 1.000 consultas, y cada consulta devuelve hasta 20 negocios. El programa se frena
solo al llegar a `LIMITE_CONSULTAS_MES`.

## Uso

```bash
python -m prospectos buscar --rubro "limpieza" --ciudad "Houston, TX" --fuente overture
python -m prospectos buscar --rubro "limpieza" --ciudad "Houston, TX" --paginas 2   # TomTom
python -m prospectos buscar --rubro "limpieza" --ciudad "Houston, TX" --fuente osm
python -m prospectos buscar --rubro "jardinería" --ciudad "Houston, TX" --fuente google --paginas 3
python -m prospectos emails --limite 20
python -m prospectos listar --min-puntaje 60
python -m prospectos ver 12
python -m prospectos contacto 12 --canal llamada --resultado "pidió demo" --estado interesado
python -m prospectos baja 15 --motivo "pidió no ser contactado"
python -m prospectos exportar --archivo lista_llamadas.xlsx --min-puntaje 50
python -m prospectos uso
```

Estados posibles: `nuevo`, `contactado`, `interesado`, `demo_agendada`, `cerrado`,
`descartado`, `no_contactar`.

## Tecnologías

Python · httpx · TomTom Search API · OpenStreetMap (Nominatim, Overpass QL) ·
Google Places API (New) ·
SQLAlchemy 2 (SQLite o PostgreSQL) · pydantic-settings · BeautifulSoup ·
Typer + Rich · openpyxl · pytest · Ruff · GitHub Actions

## Estructura

```
prospectos/
  tomtom.py    cliente de TomTom Search API con tope diario
  osm.py       cliente de OpenStreetMap con varios servidores de respaldo
  places.py    cliente de Google Places (New) con tope mensual
  emails.py    búsqueda responsable de mails (robots.txt, pausas, User-Agent)
  puntaje.py   reglas de puntaje explicables
  servicio.py  búsqueda, vencimiento de datos, CRM y lista de bajas
  exportar.py  Excel/CSV con atribución
  cli.py       comandos de consola
tests/         pruebas con HTTP simulado (no consumen la API)
```

## Tests

```bash
pip install -r requirements-dev.txt
pytest -q
ruff check .
```

## Autor

Carlos Valentin Reta Marcial · Estudiante de Ingeniería en Sistemas de Información (UTN FRSR)
