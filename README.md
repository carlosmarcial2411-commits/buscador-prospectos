# Buscador de Prospectos (EE. UU.)

![CI](https://github.com/carlosmarcial2411-commits/buscador-prospectos/actions/workflows/ci.yml/badge.svg)

Herramienta de línea de comandos en Python para **encontrar, puntuar y gestionar clientes
potenciales** (pequeños negocios de servicios en Estados Unidos) usando la **API oficial de
Google Places**, con reglas incorporadas para cumplir los términos de uso de Google y las
normas de contacto comercial de EE. UU.

Pensada para vendedores B2B remotos: busca negocios por rubro y ciudad, encuentra el mail de
contacto público en el sitio web del propio negocio, ordena la lista según qué tan buen
prospecto es cada uno, y funciona como un CRM simple (estados, historial de contactos y lista
de bajas) con exportación a Excel.

## Qué hace

| Comando | Para qué |
|---|---|
| `buscar` | Consulta Google Places por rubro + ciudad y guarda los negocios (sin duplicados). |
| `emails` | Busca el mail público en el sitio web de cada negocio, respetando `robots.txt`. |
| `listar` / `ver` | Muestra los prospectos ordenados por puntaje, con el motivo de cada puntaje. |
| `contacto` / `estado` | Registra llamadas, WhatsApp o mails y avanza el estado de cada prospecto. |
| `baja` | Agrega un negocio a la lista de no contactar, que se respeta para siempre. |
| `refrescar` / `purgar` | Renueva o borra los datos de Google vencidos. |
| `exportar` | Genera la lista de llamadas en `.xlsx` o `.csv`. |
| `uso` | Muestra cuántas consultas a Google se usaron este mes. |

## Cumplimiento legal y de términos de uso

Esto no es asesoramiento legal; son las reglas que el programa aplica por diseño.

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

Completá `.env` con tu `GOOGLE_MAPS_API_KEY` y tu `EMAIL_CONTACTO`.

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
python -m prospectos buscar --rubro "jardinería" --ciudad "Houston, TX" --paginas 3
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

Python · httpx · SQLAlchemy 2 (SQLite o PostgreSQL) · pydantic-settings · BeautifulSoup ·
Typer + Rich · openpyxl · pytest · Ruff · GitHub Actions

## Estructura

```
prospectos/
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
