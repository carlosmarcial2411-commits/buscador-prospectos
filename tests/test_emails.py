import httpx

from prospectos.emails import BuscadorEmails, elegir_email, limpiar_emails

UA = "BuscadorProspectos/1.0 (+yo@test.com)"


def buscador(paginas: dict[str, httpx.Response], visitadas: list[str] | None = None):
    visitadas = visitadas if visitadas is not None else []

    def manejar(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        visitadas.append(url)
        return paginas.get(url, httpx.Response(404))

    http = httpx.Client(transport=httpx.MockTransport(manejar))
    pausas: list[float] = []
    b = BuscadorEmails(UA, pausa=2.0, http=http, dormir=pausas.append)
    b.pausas = pausas
    return b


def html(cuerpo: str) -> httpx.Response:
    return httpx.Response(200, text=cuerpo, headers={"content-type": "text/html"})


def test_respeta_robots_que_prohibe():
    b = buscador(
        {"https://negocio.com/robots.txt": httpx.Response(200, text="User-agent: *\nDisallow: /")}
    )
    r = b.buscar("https://negocio.com/")
    assert r.email is None and "robots.txt" in r.motivo


def test_no_entra_si_robots_da_error_del_servidor():
    visitadas = []
    b = buscador({"https://negocio.com/robots.txt": httpx.Response(503)}, visitadas)
    assert b.buscar("https://negocio.com/").email is None
    assert visitadas == ["https://negocio.com/robots.txt"]


def test_encuentra_mailto_en_inicio_y_hace_pausas():
    b = buscador(
        {
            "https://www.negocio.com/": html(
                '<a href="mailto:info@negocio.com?subject=Hola">Escríbenos</a>'
            ),
        }
    )
    r = b.buscar("https://www.negocio.com/")
    assert r.email == "info@negocio.com"
    assert b.pausas == [2.0]  # una pausa entre robots.txt y la página


def test_sigue_link_de_contacto_del_mismo_sitio():
    b = buscador(
        {
            "https://negocio.com/": html(
                '<a href="/contacto">Contacto</a><a href="https://otro.com/contact">x</a>'
            ),
            "https://negocio.com/contacto": html("<p>Escribinos a jardines.lopez@gmail.com</p>"),
        }
    )
    r = b.buscar("https://negocio.com/")
    assert r.email == "jardines.lopez@gmail.com"
    assert r.fuente == "https://negocio.com/contacto"


def test_sin_mail_publicado():
    b = buscador({"https://negocio.com/": html("<p>Llámenos</p>")})
    assert b.buscar("https://negocio.com/").email is None


def test_sin_sitio_web():
    assert buscador({}).buscar("").motivo == "sin sitio web"


def test_limpiar_descarta_imagenes_y_plantillas():
    emails = limpiar_emails(["logo@2x.png info@example.com Ventas@Negocio.com."])
    assert emails == ["ventas@negocio.com"]


def test_elegir_prefiere_mismo_dominio():
    assert (
        elegir_email(["a@gmail.com", "b@negocio.com"], "https://www.negocio.com") == "b@negocio.com"
    )
