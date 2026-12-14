"""Búsqueda del mail de contacto público en el sitio web del propio negocio.

Reglas que sigue para hacerlo de forma responsable:
- Lee y respeta robots.txt; si no puede leerlo por un error del servidor, no entra.
- Se identifica con un User-Agent con tu mail de contacto.
- Visita pocas páginas por sitio (inicio y páginas de contacto) y espera entre pedidos.
- Solo lee páginas HTML públicas: no inicia sesión, no completa formularios.
- Solo busca mails de contacto del negocio publicados por el propio negocio.
"""

import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import httpx
from bs4 import BeautifulSoup

PATRON_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PALABRAS_CONTACTO = ("contact", "contacto", "contactanos", "contáctanos", "about", "nosotros")
EXTENSIONES_FALSAS = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".css", ".js")
DOMINIOS_IGNORADOS = (
    "example.com",
    "sentry.io",
    "sentry-next.wixpress.com",
    "wixpress.com",
    "domain.com",
    "email.com",
    "godaddy.com",
    "squarespace.com",
)
TAMANO_MAXIMO = 2_000_000


@dataclass
class ResultadoEmail:
    email: str | None
    fuente: str | None
    motivo: str


def _dominio(url: str) -> str:
    host = urlparse(url).netloc.lower()
    return host[4:] if host.startswith("www.") else host


def limpiar_emails(textos: list[str]) -> list[str]:
    encontrados: list[str] = []
    for texto in textos:
        for email in PATRON_EMAIL.findall(texto):
            email = email.strip(".").lower()
            if email.endswith(EXTENSIONES_FALSAS):
                continue
            if email.split("@")[1] in DOMINIOS_IGNORADOS:
                continue
            if email not in encontrados:
                encontrados.append(email)
    return encontrados


def elegir_email(emails: list[str], sitio_web: str) -> str | None:
    """Prefiere un mail del mismo dominio del sitio; si no, el primero encontrado."""
    if not emails:
        return None
    dominio = _dominio(sitio_web)
    for email in emails:
        if email.split("@")[1] == dominio:
            return email
    return emails[0]


class BuscadorEmails:
    def __init__(
        self,
        user_agent: str,
        pausa: float = 2.0,
        max_paginas: int = 3,
        http: httpx.Client | None = None,
        dormir: Callable[[float], None] = time.sleep,
    ) -> None:
        self.user_agent = user_agent
        self.pausa = pausa
        self.max_paginas = max_paginas
        self.http = http or httpx.Client(
            timeout=10, follow_redirects=True, headers={"User-Agent": user_agent}
        )
        self.dormir = dormir
        self._primer_pedido = True

    def _get(self, url: str) -> httpx.Response:
        if not self._primer_pedido:
            self.dormir(self.pausa)
        self._primer_pedido = False
        return self.http.get(url, headers={"User-Agent": self.user_agent})

    def _robots(self, sitio_web: str) -> RobotFileParser | None:
        """Devuelve el parser de robots.txt, o None si no se debe entrar al sitio."""
        partes = urlparse(sitio_web)
        url_robots = f"{partes.scheme}://{partes.netloc}/robots.txt"
        parser = RobotFileParser()
        try:
            resp = self._get(url_robots)
        except httpx.HTTPError:
            return None
        if resp.status_code >= 500:
            return None  # ante la duda, no entrar
        if resp.status_code >= 400:
            parser.parse([])  # sin robots.txt: se permite
        else:
            parser.parse(resp.text.splitlines())
        return parser

    def _html(self, url: str) -> str | None:
        try:
            resp = self._get(url)
        except httpx.HTTPError:
            return None
        tipo = resp.headers.get("content-type", "")
        if resp.status_code != 200 or "html" not in tipo or len(resp.content) > TAMANO_MAXIMO:
            return None
        return resp.text

    def buscar(self, sitio_web: str) -> ResultadoEmail:
        if not sitio_web or urlparse(sitio_web).scheme not in ("http", "https"):
            return ResultadoEmail(None, None, "sin sitio web")
        self._primer_pedido = True

        robots = self._robots(sitio_web)
        if robots is None:
            return ResultadoEmail(None, None, "no se pudo leer robots.txt: no se entra")
        if not robots.can_fetch(self.user_agent, sitio_web):
            return ResultadoEmail(None, None, "robots.txt no permite el acceso")

        html_inicio = self._html(sitio_web)
        if html_inicio is None:
            return ResultadoEmail(None, None, "no se pudo leer el sitio")

        visitadas = [sitio_web]
        hallazgos = self._emails_de(html_inicio)
        if (email := elegir_email(hallazgos, sitio_web)) and email.endswith(_dominio(sitio_web)):
            return ResultadoEmail(email, sitio_web, "encontrado en la página de inicio")

        for url in self._links_contacto(html_inicio, sitio_web):
            if len(visitadas) >= self.max_paginas:
                break
            if url in visitadas or not robots.can_fetch(self.user_agent, url):
                continue
            visitadas.append(url)
            html = self._html(url)
            if html is None:
                continue
            nuevos = self._emails_de(html)
            hallazgos += [e for e in nuevos if e not in hallazgos]
            if email := elegir_email(nuevos, sitio_web):
                return ResultadoEmail(email, url, "encontrado en página de contacto")

        if email := elegir_email(hallazgos, sitio_web):
            return ResultadoEmail(email, sitio_web, "encontrado en la página de inicio")
        return ResultadoEmail(None, None, "el sitio no publica un mail")

    @staticmethod
    def _emails_de(html: str) -> list[str]:
        sopa = BeautifulSoup(html, "html.parser")
        textos = [
            a["href"].removeprefix("mailto:").split("?")[0]
            for a in sopa.find_all("a", href=True)
            if a["href"].lower().startswith("mailto:")
        ]
        textos.append(sopa.get_text(" "))
        return limpiar_emails(textos)

    @staticmethod
    def _links_contacto(html: str, base: str) -> list[str]:
        sopa = BeautifulSoup(html, "html.parser")
        dominio = _dominio(base)
        links: list[str] = []
        for a in sopa.find_all("a", href=True):
            texto = (a.get_text() + " " + a["href"]).lower()
            if not any(p in texto for p in PALABRAS_CONTACTO):
                continue
            url = urljoin(base, a["href"]).split("#")[0]
            if _dominio(url) == dominio and url not in links:
                links.append(url)
        return links
