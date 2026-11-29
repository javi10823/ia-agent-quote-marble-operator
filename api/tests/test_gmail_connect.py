"""Conectar Gmail (solo lectura): state firmado, token cifrado, callback público."""
import time
from unittest.mock import AsyncMock, patch
from urllib.parse import parse_qs, urlparse

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.models.gmail_connection import GmailConnection
from app.modules.gmail import oauth

KEY = "una-clave-de-prueba-larga"


def test_token_se_guarda_cifrado_y_vuelve_igual():
    blob = oauth.encrypt_token("1//refresh-secreto", KEY)
    assert "refresh-secreto" not in blob
    assert oauth.decrypt_token(blob, KEY) == "1//refresh-secreto"
    assert oauth.decrypt_token(blob, "otra-clave-distinta-xx") is None


def test_state_firmado_vence_y_no_se_puede_falsificar():
    state = oauth.sign_state("marina@x.com", KEY)
    assert oauth.verify_state(state, KEY) == "marina@x.com"
    assert oauth.verify_state(state, "otra-clave-distinta-xx") is None
    assert oauth.verify_state("basura", KEY) is None
    vencido = oauth.sign_state("marina@x.com", KEY, now=time.time() - 3600)
    assert oauth.verify_state(vencido, KEY) is None


def test_el_state_de_otro_uso_no_sirve():
    from jose import jwt
    otro = jwt.encode({"sub": "x", "purpose": "login", "exp": int(time.time()) + 60}, KEY, algorithm="HS256")
    assert oauth.verify_state(otro, KEY) is None


def test_url_pide_solo_lectura_y_permiso_offline():
    q = parse_qs(urlparse(oauth.build_auth_url("cid", "https://api/cb", "st")).query)
    assert q["scope"] == ["https://www.googleapis.com/auth/gmail.readonly"]
    assert q["access_type"] == ["offline"] and q["prompt"] == ["consent"] and q["state"] == ["st"]


def test_permisos_insuficientes():
    assert oauth.has_required_scopes("https://www.googleapis.com/auth/gmail.readonly")
    assert not oauth.has_required_scopes("")
    assert not oauth.has_required_scopes("openid email")


@pytest.fixture
def configurado(monkeypatch):
    monkeypatch.setattr(settings, "GOOGLE_OAUTH_CLIENT_ID", "cid")
    monkeypatch.setattr(settings, "GOOGLE_OAUTH_CLIENT_SECRET", "csecret")
    monkeypatch.setattr(settings, "GOOGLE_OAUTH_REDIRECT_URI", "https://api.test/api/gmail/callback")
    monkeypatch.setattr(settings, "FRONTEND_URL", "https://app.test")


@pytest.mark.asyncio
async def test_status_sin_configurar(client):
    r = await client.get("/api/gmail/status")
    assert r.json() == {"configured": False, "connected": False, "email": None}


@pytest.mark.asyncio
async def test_connect_sin_configurar_avisa(client):
    assert (await client.get("/api/gmail/connect")).status_code == 503


@pytest.mark.asyncio
async def test_connect_requiere_sesion(client_no_auth):
    assert (await client_no_auth.get("/api/gmail/connect")).status_code == 401
    assert (await client_no_auth.get("/api/gmail/status")).status_code == 401


@pytest.mark.asyncio
async def test_flujo_completo_conecta_guarda_cifrado_y_desconecta(client, db_session, configurado):
    url = (await client.get("/api/gmail/connect")).json()["url"]
    state = parse_qs(urlparse(url).query)["state"][0]
    tokens = {"refresh_token": "1//refresh-secreto", "access_token": "ya29.x",
              "scope": "https://www.googleapis.com/auth/gmail.readonly"}
    with patch.object(oauth, "exchange_code", AsyncMock(return_value=tokens)), \
         patch.object(oauth, "fetch_profile_email", AsyncMock(return_value="pedidos@marmoleria.com")):
        r = await client.get(f"/api/gmail/callback?code=abc&state={state}", follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"] == "https://app.test/?gmail=conectado"

    conn = (await db_session.execute(select(GmailConnection))).scalar_one()
    assert conn.email == "pedidos@marmoleria.com" and "refresh-secreto" not in conn.refresh_token_enc
    assert oauth.decrypt_token(conn.refresh_token_enc, settings.SECRET_KEY) == "1//refresh-secreto"

    st = (await client.get("/api/gmail/status")).json()
    assert st == {"configured": True, "connected": True, "email": "pedidos@marmoleria.com"}
    assert "refresh" not in str(st)

    with patch.object(oauth, "revoke_token", AsyncMock()) as revoke:
        assert (await client.post("/api/gmail/disconnect")).json() == {"connected": False}
    revoke.assert_awaited_once_with("1//refresh-secreto")
    assert (await client.get("/api/gmail/status")).json()["connected"] is False


@pytest.mark.asyncio
async def test_callback_es_publico_pero_rechaza_state_falso(client_no_auth, db_session, configurado):
    r = await client_no_auth.get("/api/gmail/callback?code=abc&state=falso", follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"].endswith("?gmail=error")
    assert (await db_session.execute(select(GmailConnection))).first() is None


@pytest.mark.asyncio
async def test_callback_sin_refresh_token_o_permiso_no_conecta(client_no_auth, db_session, configurado):
    state = oauth.sign_state("m@x.com", settings.SECRET_KEY)
    sin_permiso = {"refresh_token": "r", "access_token": "a", "scope": "openid"}
    with patch.object(oauth, "exchange_code", AsyncMock(return_value=sin_permiso)):
        r = await client_no_auth.get(f"/api/gmail/callback?code=abc&state={state}", follow_redirects=False)
    assert r.headers["location"].endswith("?gmail=permisos")
    assert (await db_session.execute(select(GmailConnection))).first() is None


@pytest.mark.asyncio
async def test_callback_cancelado_por_el_usuario(client_no_auth, configurado):
    r = await client_no_auth.get("/api/gmail/callback?error=access_denied", follow_redirects=False)
    assert r.headers["location"].endswith("?gmail=cancelado")


@pytest.mark.asyncio
async def test_falla_de_google_no_filtra_ni_conecta(client_no_auth, db_session, configurado):
    state = oauth.sign_state("m@x.com", settings.SECRET_KEY)
    with patch.object(oauth, "exchange_code", AsyncMock(side_effect=RuntimeError("boom"))):
        r = await client_no_auth.get(f"/api/gmail/callback?code=abc&state={state}", follow_redirects=False)
    assert r.headers["location"].endswith("?gmail=error")
    assert (await db_session.execute(select(GmailConnection))).first() is None
