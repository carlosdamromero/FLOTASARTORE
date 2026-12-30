# auth_drive.py
from io import BytesIO
import urllib.request
import pandas as pd
import streamlit as st

ADMIN_USERNAME = "administrador"


def _descargar_login_xlsx() -> BytesIO:
    file_id = st.secrets.get("DRIVE_LOGIN_FILE_ID", "").strip()
    if not file_id:
        raise ValueError("Falta DRIVE_LOGIN_FILE_ID en st.secrets.")

    url = f"https://drive.google.com/uc?export=download&id={file_id}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        contenido = resp.read()
    return BytesIO(contenido)


def cargar_credenciales() -> pd.DataFrame:
    buffer = _descargar_login_xlsx()
    # Lee por posición de columna: col 0 = nombre, col 1 = contraseña
    df = pd.read_excel(buffer, engine="openpyxl", dtype=str)

    if df.shape[1] < 2:
        raise ValueError("login.xlsx debe tener al menos 2 columnas: nombre y contraseña.")

    credenciales = pd.DataFrame(
        {
            "usuario": df.iloc[:, 0].fillna("").astype(str).str.strip(),
            "password": df.iloc[:, 1].fillna("").astype(str).str.strip(),
        }
    )
    credenciales = credenciales[
        (credenciales["usuario"] != "") & (credenciales["password"] != "")
    ].reset_index(drop=True)
    return credenciales


def autenticar_usuario(usuario: str, password: str) -> dict | None:
    u = (usuario or "").strip()
    p = (password or "").strip()
    if not u or not p:
        return None

    df = cargar_credenciales()
    coincidencia = df[(df["usuario"] == u) & (df["password"] == p)]
    if coincidencia.empty:
        return None

    rol = "administrador" if u == ADMIN_USERNAME else "usuario"
    return {
        "usuario": u,
        "rol": rol,
    }
