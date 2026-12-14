import pytest

from prospectos.db import crear_sesion


@pytest.fixture
def sesion():
    with crear_sesion("sqlite:///:memory:")() as s:
        yield s


def lugar_api(place_id: str, nombre: str, **extra) -> dict:
    """Arma un lugar con el formato que devuelve Places API (New)."""
    data = {
        "id": place_id,
        "displayName": {"text": nombre, "languageCode": "es"},
        "formattedAddress": "123 Main St, Houston, TX 77001, USA",
        "nationalPhoneNumber": "(713) 555-0100",
        "rating": 4.6,
        "userRatingCount": 12,
        "businessStatus": "OPERATIONAL",
        "primaryType": "landscaper",
    }
    data.update(extra)
    return {k: v for k, v in data.items() if v is not None}
