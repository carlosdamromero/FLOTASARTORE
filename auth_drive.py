# auth_drive.py
from io import BytesIO
import urllib.request
import pandas as pd
import streamlit as st


def _build_export_url(file_id: str) -> str:
    clean_id = file_id.strip()
    if clean_id.startswith("http"):
        if "/spreadsheets/d/" in clean_id:
            sheet_id = clean_id.split("/spreadsheets/d/")[1].split("/")[0]
            return f"https://docs.google.com/spreadsheets/d/{sheet_id}/export?format=xlsx"
        return clean_id
    return f"https://docs.google.com/spreadsheets/d/{clean_id}/export?format=xlsx"


@st.cache_data(ttl=60, show_spinner=False)
def cargar_credenciales() -> pd.DataFrame:
    file_id = st.secrets.get("DRIVE_LOGIN_FILE_ID", "").strip()
    if not file_id:
        raise ValueError("Falta DRIVE_LOGIN_FILE_ID en los Secrets de Streamlit.")

    url = _build_export_url(file_id)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})

    with urllib.request.urlopen(req, timeout=15) as resp:
        raw_bytes = resp.read()

    if raw_bytes.lstrip().startswith(b"<!DOCTYPE html") or raw_bytes.lstrip().startswith(b"<html"):
        raise PermissionError(
            "Google devolvió HTML en vez del Excel. Revisá que la hoja esté compartida como 'Cualquier persona con el enlace -> Lector'."
        )

    df = pd.read_excel(BytesIO(raw_bytes), engine="openpyxl")
    if df.shape[1] < 2:
        raise ValueError("La planilla debe tener al menos dos columnas: usuario y contraseña.")

    df_clean = pd.DataFrame(
        {
            "usuario": df.iloc[:, 0].fillna("").astype(str).str.strip(),
            "password": df.iloc[:, 1].fillna("").astype(str).str.strip(),
        }
    )
    df_clean = df_clean[df_clean["usuario"] != ""].reset_index(drop=True)
    return df_clean


def autenticar_usuario(usuario: str, password: str) -> dict | None:
    usr = (usuario or "").strip()
    pwd = (password or "").strip()
    if not usr or not pwd:
        return None

    df = cargar_credenciales()
    match = df[(df["usuario"] == usr) & (df["password"] == pwd)]
    if match.empty:
        return None

    rol = "administrador" if usr.lower() == "administrador" else "usuario"
    return {"usuario": usr, "rol": rol}
