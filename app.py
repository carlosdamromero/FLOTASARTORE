# app.py
import base64
from datetime import date, datetime
import re
import urllib.error
import urllib.request
import pandas as pd
import psycopg2
from psycopg2.extras import RealDictCursor
import streamlit as st
from auth_drive import autenticar_usuario

st.set_page_config(page_title="FRIOSAR — Gestión de Flota", page_icon="🚚", layout="wide")

FECHA_MIN = date(1960, 1, 1)
FECHA_MAX = date(2100, 12, 31)

TABLAS = {
    "Conductores": "conductores",
    "Unidades": "unidades",
}

BUCKET_STORAGE = "documentos_flota"
PDF_POR_DEFECTO = f"{BUCKET_STORAGE}/vacio.pdf"
ARCHIVO_LOGO = "logo.png"
ARCHIVO_FONDO = "fondoapp.jpeg"

CARPETA_STORAGE_POR_TABLA = {
    "conductores": "CONDUCTORES",
    "unidades": "UNIDADES",
}

COLUMNAS_SISTEMA_OCULTAS = {
    "id",
    "creado_en",
    "actualizado_en",
    "created_at",
    "updated_at",
}

COLUMNAS_ALERTA_POR_TABLA = {
    "conductores": {
        "licencia_vencimiento",
        "carnet_manipulacion_vencimiento",
        "psico_vigencia",
        "libreta_sanitaria_vencimiento",
        "alerta_prog_fecha",
    },
    "unidades": {
        "vencimiento_seguro",
        "vencimiento_rto",
        "vencimiento_senasa",
        "alerta_prog_fecha",
    },
}

CAMPOS_RESUMEN_POR_TABLA = {
    "conductores": ["apellido", "nombre", "dni"],
    "unidades": ["dominio", "patente", "marca", "modelo", "anio", "año"],
}

CAMPOS_OBLIGATORIOS_POR_TABLA = {
    "conductores": {"nombre", "apellido", "dni", "psico_vigencia"},
    "unidades": {"dominio", "patente", "marca", "modelo", "anio", "año"},
}

OPCIONES_BINARIAS_POR_COLUMNA = {
    "apto": ["Apto", "No apto"],
    "psico_apto": ["Apto", "No apto"],
    "habilitado": ["Habilitado", "No habilitado"],
}


# ---------------- CONEXIÓN Y CONSULTAS A SUPABASE ----------------

def _get_conn():
    db_url = st.secrets.get("DATABASE_URL", "").strip()
    if not db_url:
        raise ValueError("Falta DATABASE_URL en los Secrets de Streamlit.")
    conn = psycopg2.connect(db_url, sslmode="require")
    with conn.cursor() as cur:
        cur.execute("SET datestyle = 'ISO, DMY';")
    conn.commit()
    return conn


def _get_storage_config() -> tuple[str, str]:
    supa_url = st.secrets.get("SUPABASE_URL", "").strip().rstrip("/")
    if not supa_url:
        db_url = st.secrets.get("DATABASE_URL", "").strip()
        m = re.search(r"@db\.([a-z0-9]+)\.supabase\.co", db_url)
        if m:
            supa_url = f"https://{m.group(1)}.supabase.co"
    if not supa_url:
        raise ValueError("Falta SUPABASE_URL en los Secrets de Streamlit.")

    supa_key = (
        st.secrets.get("SUPABASE_KEY", "")
        or st.secrets.get("SUPABASE_SERVICE_KEY", "")
        or st.secrets.get("SUPABASE_SERVICE_ROLE_KEY", "")
        or st.secrets.get("SUPABASE_ANON_KEY", "")
    ).strip()
    if not supa_key:
        raise ValueError("Falta SUPABASE_KEY en los Secrets de Streamlit.")

    return supa_url, supa_key


@st.cache_data(ttl=600, show_spinner=False)
def descargar_recurso_storage(archivo_nombre: str) -> bytes | None:
    """Descarga un archivo de Supabase Storage usando la API key configurada."""
    try:
        supa_url, supa_key = _get_storage_config()
        endpoint = f"{supa_url}/storage/v1/object/{BUCKET_STORAGE}/{archivo_nombre}"
        req = urllib.request.Request(
            endpoint,
            method="GET",
            headers={
                "Authorization": f"Bearer {supa_key}",
                "apikey": supa_key,
            },
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.read()
    except Exception:
        return None


LOGO_BYTES = descargar_recurso_storage(ARCHIVO_LOGO)
FONDO_BYTES = descargar_recurso_storage(ARCHIVO_FONDO)


# ---------------- ESTILOS VISUALES ----------------

def aplicar_estilos_marca(con_fondo: bool = False):
    st.markdown(
        """
        <style>
        div[data-testid="stTextInput"]:has(input[aria-invalid="true"]) input,
        div[data-testid="stNumberInput"]:has(input[aria-invalid="true"]) input,
        div[data-testid="stDateInput"]:has(input[aria-invalid="true"]) input {
            border: 2px solid #dc2626 !important;
            background-color: #fef2f2 !important;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )

    if con_fondo and FONDO_BYTES:
        b64_fondo = base64.b64encode(FONDO_BYTES).decode()
        st.markdown(
            f"""
            <style>
            .stApp {{
                background-image: linear-gradient(rgba(244, 247, 252, 0.92), rgba(244, 247, 252, 0.92)), url("data:image/jpeg;base64,{b64_fondo}");
                background-size: cover;
                background-position: center;
                background-attachment: fixed;
            }}
            </style>
            """,
            unsafe_allow_html=True,
        )


def _marcar_error(campos_error: set[str], errores_por_campo: dict[str, list[str]], col: str, msg: str) -> None:
    campos_error.add(col)
    errores_por_campo.setdefault(col, []).append(msg)


def _sanitizar_nombre_archivo(nombre: str) -> str:
    limpio = re.sub(r"[^A-Za-z0-9._-]", "_", nombre.strip())
    return limpio or "documento.pdf"


def subir_pdf_storage(tabla: str, archivo_pdf, identificador: str = "", sufijo_campo: str = "") -> str:
    supa_url, supa_key = _get_storage_config()
    carpeta = CARPETA_STORAGE_POR_TABLA.get(tabla, tabla.upper())

    nombre_limpio = _sanitizar_nombre_archivo(archivo_pdf.name)
    if not nombre_limpio.lower().endswith(".pdf"):
        nombre_limpio += ".pdf"

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    id_limpio = _sanitizar_nombre_archivo(str(identificador)) if identificador else "sin_id"
    campo_limpio = _sanitizar_nombre_archivo(sufijo_campo) if sufijo_campo else "pdf"
    ruta_objeto = f"{carpeta}/{id_limpio}_{campo_limpio}_{stamp}_{nombre_limpio}"

    endpoint = f"{supa_url}/storage/v1/object/{BUCKET_STORAGE}/{ruta_objeto}"
    contenido = archivo_pdf.getvalue()

    req = urllib.request.Request(
        endpoint,
        data=contenido,
        method="POST",
        headers={
            "Authorization": f"Bearer {supa_key}",
            "apikey": supa_key,
            "Content-Type": "application/pdf",
            "x-upsert": "true",
        },
    )

    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            resp.read()
    except urllib.error.HTTPError as e:
        detalle = e.read().decode("utf-8", errors="ignore")
        raise RuntimeError(f"Error HTTP {e.code} al subir PDF a Storage: {detalle}") from e

    return f"{BUCKET_STORAGE}/{ruta_objeto}"


@st.cache_data(ttl=30, show_spinner=False)
def leer_tabla(tabla: str) -> pd.DataFrame:
    with _get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(f'SELECT * FROM "{tabla}" ORDER BY 1 ASC;')
            rows = cur.fetchall()
    return pd.DataFrame(rows)


@st.cache_data(ttl=300, show_spinner=False)
def obtener_esquema_columnas(tabla: str) -> dict[str, dict]:
    with _get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                SELECT column_name, data_type, character_maximum_length, is_nullable, column_default
                FROM information_schema.columns
                WHERE table_schema = 'public'
                  AND table_name = %s;
                """,
                (tabla,),
            )
            rows = cur.fetchall()

    esquema = {}
    for r in rows:
        col = r["column_name"]
        dtype = str(r.get("data_type", "")).lower()
        tiene_default = bool(r.get("column_default"))
        tiene_default_serial = tiene_default and "nextval(" in str(r.get("column_default"))
        es_not_null = (str(r.get("is_nullable", "YES")).upper() == "NO") and not tiene_default_serial
        esquema[col] = {
            "max_len": int(r["character_maximum_length"]) if r.get("character_maximum_length") is not None else None,
            "not_null": es_not_null,
            "is_bool": dtype == "boolean",
            "is_date": dtype in ("date", "timestamp without time zone", "timestamp with time zone"),
            "has_default": tiene_default,
        }
    return esquema


def _validar_longitudes(
    datos: dict,
    esquema: dict[str, dict],
    campos_error: set[str],
    errores_por_campo: dict[str, list[str]],
) -> None:
    for col, val in datos.items():
        if val is None or isinstance(val, (bool, date, datetime)) or col not in esquema:
            continue
        max_len = esquema[col].get("max_len")
        if max_len is None:
            continue
        texto = str(val)
        if len(texto) > max_len:
            _marcar_error(
                campos_error,
                errores_por_campo,
                col,
                f"Admite máximo **{max_len}** caracteres y tiene **{len(texto)}**.",
            )


def _limpiar_cache_datos():
    leer_tabla.clear()


def _preparar_valor_sql(val, col: str, esquema: dict[str, dict]):
    if val is None:
        return None
    if isinstance(val, (date, datetime)):
        return val
    info = esquema.get(col, {})
    if info.get("is_date"):
        parsed = _parse_fecha(val)
        return parsed if parsed is not None else val
    return val


def _completar_marcas_tiempo(datos: dict, esquema: dict[str, dict], es_alta: bool) -> dict:
    ahora = datetime.now()
    salida = dict(datos)
    if es_alta and "creado_en" in esquema and not esquema["creado_en"].get("has_default"):
        salida.setdefault("creado_en", ahora)
    if "actualizado_en" in esquema:
        salida["actualizado_en"] = ahora
    return salida


def poner_fecha_en_null(tabla: str, row_id, columna_fecha: str) -> None:
    with _get_conn() as conn:
        with conn.cursor() as cur:
            cols_a_limpiar = [columna_fecha]
            if columna_fecha.startswith("alerta_prog_"):
                cur.execute(
                    """
                    SELECT column_name
                    FROM information_schema.columns
                    WHERE table_schema = 'public'
                      AND table_name = %s
                      AND column_name LIKE 'alerta_prog_%%';
                    """,
                    (tabla,),
                )
                for (c_prog,) in cur.fetchall():
                    if c_prog not in cols_a_limpiar:
                        cols_a_limpiar.append(c_prog)

            sets_sql = ", ".join([f'"{c}" = NULL' for c in cols_a_limpiar])
            cur.execute(
                f'UPDATE "{tabla}" SET {sets_sql} WHERE id = %s;',
                (row_id,),
            )
        conn.commit()
    _limpiar_cache_datos()


def insertar_registro(tabla: str, datos: dict, esquema: dict[str, dict] | None = None) -> None:
    if not datos:
        return
    esq = esquema or {}
    payload = _completar_marcas_tiempo(datos, esq, es_alta=True)
    cols = list(payload.keys())
    placeholders = ", ".join(["%s"] * len(cols))
    cols_sql = ", ".join([f'"{c}"' for c in cols])
    vals = [_preparar_valor_sql(payload[c], c, esq) for c in cols]

    with _get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f'INSERT INTO "{tabla}" ({cols_sql}) VALUES ({placeholders});',
                vals,
            )
        conn.commit()
    _limpiar_cache_datos()


def actualizar_registro(tabla: str, row_id, datos: dict, esquema: dict[str, dict] | None = None) -> None:
    if not datos:
        return
    esq = esquema or {}
    payload = _completar_marcas_tiempo(datos, esq, es_alta=False)
    sets = ", ".join([f'"{c}" = %s' for c in payload.keys()])
    vals = [_preparar_valor_sql(payload[c], c, esq) for c in payload.keys()] + [row_id]

    with _get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f'UPDATE "{tabla}" SET {sets} WHERE id = %s;',
                vals,
            )
        conn.commit()
    _limpiar_cache_datos()


def eliminar_registro(tabla: str, row_id) -> None:
    with _get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(f'DELETE FROM "{tabla}" WHERE id = %s;', (row_id,))
        conn.commit()
    _limpiar_cache_datos()


def guardar_cambios_grilla(
    tabla: str,
    original_df: pd.DataFrame,
    edited_df: pd.DataFrame,
    esquema: dict[str, dict] | None = None,
) -> int:
    if original_df.empty or edited_df.empty or "id" not in edited_df.columns:
        return 0

    cambios = 0
    orig_by_id = original_df.set_index("id")

    for _, row in edited_df.iterrows():
        rid = row["id"]
        if rid not in orig_by_id.index:
            continue
        orig_row = orig_by_id.loc[rid]
        diffs = {}
        for col in edited_df.columns:
            if col in COLUMNAS_SISTEMA_OCULTAS:
                continue
            v_new = None if pd.isna(row[col]) else row[col]
            v_old = None if pd.isna(orig_row[col]) else orig_row[col]
            if str(v_new) != str(v_old):
                diffs[col] = v_new
        if diffs:
            actualizar_registro(tabla, rid, diffs, esquema=esquema)
            cambios += 1

    return cambios


# ---------------- HELPERS DE FORMATO, CAMPOS Y ALERTAS ----------------

def _parse_fecha(val):
    if val is None or pd.isna(val) or val == "":
        return None
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    s = str(val).strip()
    for fmt in ("%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(s[:10], fmt).date()
        except ValueError:
            continue
    try:
        return pd.to_datetime(s, dayfirst=True).date()
    except Exception:
        return None


def _formatear_fecha_ar(val) -> str:
    f = _parse_fecha(val)
    return f.strftime("%d/%m/%Y") if f else "Sin fecha"


def _fecha_por_defecto(col: str, valor_actual=None) -> date:
    parsed = _parse_fecha(valor_actual)
    if parsed is not None:
        return min(max(parsed, FECHA_MIN), FECHA_MAX)
    if "nac" in col.lower():
        return date(1985, 1, 1)
    hoy = date.today()
    return min(max(hoy, FECHA_MIN), FECHA_MAX)


def _es_columna_fecha(df: pd.DataFrame, col: str, esquema: dict[str, dict] | None = None) -> bool:
    if esquema and col in esquema and esquema[col].get("is_date"):
        return True
    c = col.lower()
    if any(k in c for k in ("venc", "vto", "fecha", "nac", "vigencia", "otorg")):
        return True
    if col in df.columns and pd.api.types.is_datetime64_any_dtype(df[col]):
        return True
    return False


def _es_columna_obligatoria(tabla: str, col: str, esquema: dict[str, dict] | None = None) -> bool:
    if _es_columna_pdf(col):
        return False
    obligs = {c.lower() for c in CAMPOS_OBLIGATORIOS_POR_TABLA.get(tabla, set())}
    if col.lower() in obligs:
        return True
    if esquema and col in esquema and esquema[col].get("not_null"):
        return True
    return False


def _es_columna_pdf(col: str) -> bool:
    return "pdf" in col.lower()


def _es_columna_booleana(df: pd.DataFrame, col: str, esquema: dict[str, dict] | None = None) -> bool:
    if esquema and col in esquema and esquema[col].get("is_bool"):
        return True
    if col not in df.columns:
        return False
    if pd.api.types.is_bool_dtype(df[col]):
        return True
    no_nulos = [v for v in df[col].dropna().tolist()]
    if no_nulos and all(isinstance(v, bool) for v in no_nulos):
        return True
    return False


def _opciones_binarias_para_columna(
    df: pd.DataFrame,
    col: str,
    obligatorio: bool,
    esquema: dict[str, dict] | None = None,
) -> list | None:
    if _es_columna_booleana(df, col, esquema):
        opts = [True, False]
        if not obligatorio:
            return ["— Sin definir —", True, False]
        return opts

    c_low = col.lower()
    if c_low in OPCIONES_BINARIAS_POR_COLUMNA:
        opts = list(OPCIONES_BINARIAS_POR_COLUMNA[c_low])
        if not obligatorio:
            opts.insert(0, "— Sin definir —")
        return opts

    if "apto" in c_low:
        opts = ["Apto", "No apto"]
        if not obligatorio:
            opts.insert(0, "— Sin definir —")
        return opts

    return None


def _etiqueta_registro(tabla: str, row: pd.Series) -> str:
    rid = row.get("id", "?")
    candidatos = CAMPOS_RESUMEN_POR_TABLA.get(tabla, [])
    partes = [f"ID {rid}"]

    cols_map = {c.lower(): c for c in row.index}
    vistos_valores = set()

    for cand in candidatos:
        col_real = cols_map.get(cand.lower())
        if col_real and pd.notna(row[col_real]) and str(row[col_real]).strip() != "":
            val_str = str(row[col_real]).strip()
            clave_dedup = f"{cand.lower().replace('patente', 'dominio')}:{val_str.lower()}"
            if clave_dedup not in vistos_valores:
                vistos_valores.add(clave_dedup)
                partes.append(f"{col_real}: {val_str}")

    return " | ".join(partes)


def _etiqueta_alerta_fila(tabla_sql: str, row: pd.Series) -> str:
    rid = row.get("id")
    cols_map = {c.lower(): c for c in row.index}

    if tabla_sql == "conductores":
        ape_col = cols_map.get("apellido")
        nom_col = cols_map.get("nombre")
        ape = str(row[ape_col]).strip() if ape_col and pd.notna(row[ape_col]) else ""
        nom = str(row[nom_col]).strip() if nom_col and pd.notna(row[nom_col]) else ""
        if ape and nom:
            return f"{ape}, {nom}"
        if ape or nom:
            return ape or nom
        return f"ID {rid}"

    for cand in ["dominio", "patente", "unidad", "conductor", "nombre"]:
        col_real = cols_map.get(cand)
        if col_real and pd.notna(row[col_real]) and str(row[col_real]).strip() != "":
            return str(row[col_real]).strip()
    return f"ID {rid}"


def _clasificar_alerta(dias_restantes: int) -> tuple[str, str]:
    """Devuelve (nivel_color, estado_texto):
    - menos de 10 días (incluye vencidas): 'rojo'
    - entre 10 y 20 días: 'amarillo'
    - entre 20 y 30 días: 'verde'
    """
    if dias_restantes < 0:
        return "rojo", "VENCIDA"
    if dias_restantes < 10:
        return "rojo", "CRÍTICA (<10d)"
    if dias_restantes <= 20:
        return "amarillo", "ATENCIÓN (10-20d)"
    return "verde", "EN RANGO (20-30d)"


def construir_alertas(df_cond: pd.DataFrame, df_unid: pd.DataFrame, dias_aviso: int = 30) -> list[dict]:
    hoy = date.today()
    alertas = []

    fuentes = [
        ("Conductores", "conductores", df_cond),
        ("Unidades", "unidades", df_unid),
    ]

    for seccion_label, tabla_sql, df in fuentes:
        if df.empty:
            continue

        cols_validas = COLUMNAS_ALERTA_POR_TABLA.get(tabla_sql, set())

        for _, r in df.iterrows():
            rid = r.get("id")
            etiqueta = _etiqueta_alerta_fila(tabla_sql, r)

            for col in df.columns:
                if col not in cols_validas:
                    continue

                f = _parse_fecha(r[col])
                if f is None:
                    continue

                dias_restantes = (f - hoy).days
                if dias_restantes <= dias_aviso:
                    nivel, estado = _clasificar_alerta(dias_restantes)
                    alertas.append(
                        {
                            "uid": f"{tabla_sql}:{rid}:{col}",
                            "seccion": seccion_label,
                            "tabla": tabla_sql,
                            "id": rid,
                            "registro": etiqueta,
                            "campo": col,
                            "fecha": f,
                            "fecha_ar": _formatear_fecha_ar(f),
                            "dias": dias_restantes,
                            "nivel": nivel,
                            "estado": estado,
                        }
                    )

    alertas.sort(key=lambda x: x["dias"])
    return alertas


# ---------------- LOGIN CON LOGO Y FONDO ----------------

def pantalla_login():
    aplicar_estilos_marca(con_fondo=True)

    c_log_izq, c_log_cen, c_log_der = st.columns([1.2, 1.5, 1.2])

    with c_log_cen:
        st.markdown("<br><br>", unsafe_allow_html=True)
        if LOGO_BYTES:
            st.image(LOGO_BYTES, use_container_width=True)

        st.markdown(
            """
            <div style="text-align: center; margin-top: -15px; margin-bottom: 25px;">
                <h4 style="color: #0D233A; margin: 0; font-weight: 700;">SISTEMA DE GESTIÓN DE FLOTA</h4>
                <span style="color: #00A8E8; font-size: 0.9rem; font-weight: 500; letter-spacing: 1px;">FRIOSAR TRANSPORTE REFRIGERADO</span>
            </div>
            """,
            unsafe_allow_html=True,
        )

        with st.form("form_login", clear_on_submit=False):
            usuario = st.text_input("Usuario", placeholder="Ingresá tu usuario")
            password = st.text_input("Contraseña", type="password", placeholder="••••••••")
            enviar = st.form_submit_button("INGRESAR AL SISTEMA", type="primary", use_container_width=True)

        if enviar:
            try:
                sesion = autenticar_usuario(usuario, password)
            except Exception as e:
                st.error(f"Error al consultar credenciales en Google Drive: {e}")
                return

            if sesion:
                st.session_state["sesion"] = sesion
                st.session_state.setdefault("alertas_ocultas_sesion", set())
                st.rerun()
            else:
                st.error("Usuario o contraseña incorrectos.")


# ---------------- VISTA PRINCIPAL CON LOGO Y FONDO SUAVE ----------------

def app_principal():
    aplicar_estilos_marca(con_fondo=True)

    sesion = st.session_state["sesion"]
    rol = sesion.get("rol", "usuario")
    usuario = sesion.get("usuario", "")

    st.session_state.setdefault("alertas_ocultas_sesion", set())
    st.session_state.setdefault("confirmar_apagar_individual", False)
    st.session_state.setdefault("alta_habilitada", False)
    st.session_state.setdefault("baja_paso_2", None)
    st.session_state.setdefault("alta_gen", 0)
    st.session_state.setdefault("errores_alta_campos", {})
    st.session_state.setdefault("errores_mod_campos", {})

    c_top_logo, c_top_tit, c_top_btn = st.columns([0.6, 3.4, 1])
    with c_top_logo:
        if LOGO_BYTES:
            st.image(LOGO_BYTES, width=65)
    with c_top_tit:
        st.markdown(
            f"""
            <div style="margin-top: 5px;">
                <h3 style="margin: 0; color: #0D233A; font-weight: 700;">FRIOSAR <span style="font-size: 1.1rem; color: #00A8E8; font-weight: 500;">— Gestión de Flota</span></h3>
                <span style="font-size: 0.85rem; color: #555;">Operador: <b>{usuario}</b> | Rol: <span style="color: #00A8E8; font-weight: 600; text-transform: uppercase;">{rol}</span></span>
            </div>
            """,
            unsafe_allow_html=True,
        )
    with c_top_btn:
        if st.button("Cerrar sesión", use_container_width=True):
            st.session_state.clear()
            st.rerun()

    st.markdown("<hr style='margin-top: 8px; margin-bottom: 20px; border-color: #0D233A; opacity: 0.15;'>", unsafe_allow_html=True)

    try:
        df_conductores = leer_tabla("conductores")
        df_unidades = leer_tabla("unidades")
    except Exception as e:
        st.error(f"Error al leer tablas desde Supabase: {e}")
        return

    todas_alertas = construir_alertas(df_conductores, df_unidades, dias_aviso=30)
    alertas_visibles = [
        a for a in todas_alertas if a["uid"] not in st.session_state["alertas_ocultas_sesion"]
    ]

    col_izq, col_der = st.columns([1.45, 1], gap="large")

    # ==================== COLUMNA IZQUIERDA ====================
    with col_izq:
        st.markdown("#### 🔕 Apagar Alertas")
        b_all1, b_all2 = st.columns([1, 1])
        with b_all1:
            if st.button("Apagar todas (solo vista)", use_container_width=True):
                for a in todas_alertas:
                    st.session_state["alertas_ocultas_sesion"].add(a["uid"])
                st.session_state["confirmar_apagar_individual"] = False
                st.rerun()
        with b_all2:
            if st.button("Restaurar alertas ocultas", use_container_width=True):
                st.session_state["alertas_ocultas_sesion"].clear()
                st.session_state["confirmar_apagar_individual"] = False
                st.rerun()

        if todas_alertas:
            opciones_alerta = {
                f"[{a['seccion']}] {a['registro']} — {a['campo']} ({a['fecha_ar']} | {a['estado']})": a
                for a in todas_alertas
            }
            sel_alerta_label = st.selectbox(
                "Apagar una alerta específica (deja la fecha en NULL de forma permanente)",
                options=list(opciones_alerta.keys()),
                key="sel_alerta_individual",
            )
            alerta_elegida = opciones_alerta[sel_alerta_label]

            if st.button("⚠️ Apagar esta alerta (poner fecha en NULL)", use_container_width=True):
                st.session_state["confirmar_apagar_individual"] = True

            if st.session_state["confirmar_apagar_individual"]:
                st.warning(
                    f"**Acción permanente:** se borrará la fecha de **`{alerta_elegida['campo']}`** "
                    f"(actualmente `{alerta_elegida['fecha_ar']}`) en **`{alerta_elegida['tabla']}`** "
                    f"para **`{alerta_elegida['registro']}`** (`id = {alerta_elegida['id']}`), dejándola en `NULL`."
                )
                c_conf1, c_conf2 = st.columns(2)
                with c_conf1:
                    if st.button("✅ Confirmar apagado permanente", type="primary", use_container_width=True):
                        try:
                            poner_fecha_en_null(
                                alerta_elegida["tabla"],
                                alerta_elegida["id"],
                                alerta_elegida["campo"],
                            )
                            st.session_state["alertas_ocultas_sesion"].discard(alerta_elegida["uid"])
                            st.session_state["confirmar_apagar_individual"] = False
                            st.success("Fecha actualizada a NULL en Supabase.")
                            st.rerun()
                        except Exception as e:
                            st.error(f"No se pudo poner la fecha en NULL: {e}")
                with c_conf2:
                    if st.button("Cancelar", use_container_width=True):
                        st.session_state["confirmar_apagar_individual"] = False
                        st.rerun()
        else:
            st.caption("No hay alertas activas para apagar.")

        st.divider()

        st.markdown("### 📂 SECCIÓN")
        seccion_activa = st.radio(
            "Elegí la sección de trabajo:",
            options=list(TABLAS.keys()),
            horizontal=True,
            label_visibility="collapsed",
        )
        tabla_activa = TABLAS[seccion_activa]
        df_actual = df_conductores if tabla_activa == "conductores" else df_unidades
        carpeta_activa = CARPETA_STORAGE_POR_TABLA[tabla_activa]

        try:
            esquema_col = obtener_esquema_columnas(tabla_activa)
        except Exception:
            esquema_col = {}

        st.markdown(f"#### 📋 Base de datos — {seccion_activa}")
        st.caption("Podés editar campos directamente en la tabla y guardar los cambios. Fechas en formato `DD/MM/YYYY`.")

        cols_visibles_grilla = [c for c in df_actual.columns if c.lower() not in COLUMNAS_SISTEMA_OCULTAS]
        df_grilla_vista = df_actual[cols_visibles_grilla] if cols_visibles_grilla else df_actual
        df_editado = st.data_editor(
            df_grilla_vista,
            use_container_width=True,
            hide_index=True,
            key=f"editor_{tabla_activa}",
        )
        if "id" in df_actual.columns and not df_editado.empty and len(df_editado) == len(df_actual):
            df_editado_con_id = df_editado.copy()
            df_editado_con_id.insert(0, "id", df_actual["id"].values)
        else:
            df_editado_con_id = df_editado

        if st.button("💾 Guardar cambios de la grilla", use_container_width=True):
            try:
                n = guardar_cambios_grilla(tabla_activa, df_actual, df_editado_con_id, esquema=esquema_col)
                if n > 0:
                    st.success(f"Se guardaron cambios en {n} registro(s) de `{tabla_activa}`.")
                    st.rerun()
                else:
                    st.info("No detecté modificaciones en la grilla.")
            except Exception as e:
                st.error(f"Error al guardar cambios en la grilla: {e}")

        st.divider()

        st.markdown("#### 🛠️ Menú de Registros: Alta, Baja y Modificación")
        accion = st.segmented_control(
            "Acción sobre registros",
            options=["Alta", "Baja", "Modificación"],
            default="Alta",
            label_visibility="collapsed",
        )

        if accion != "Alta":
            st.session_state["alta_habilitada"] = False
            st.session_state["errores_alta_campos"] = {}
        if accion != "Baja":
            st.session_state["baja_paso_2"] = None
        if accion != "Modificación":
            st.session_state["errores_mod_campos"] = {}

        campos_editables = list(
            dict.fromkeys(c for c in df_actual.columns if c.lower() not in COLUMNAS_SISTEMA_OCULTAS)
        )

        # --- ALTA ---
        if accion == "Alta":
            if not st.session_state["alta_habilitada"]:
                if st.button("➕ Alta", type="primary", key=f"btn_abrir_alta_{tabla_activa}"):
                    st.session_state["alta_habilitada"] = True
                    st.session_state["errores_alta_campos"] = {}
                    st.rerun()
            else:
                c_al_top1, c_al_top2, c_al_top3 = st.columns([2.5, 1, 1])
                with c_al_top1:
                    st.caption(
                        f"Nuevo registro en **{seccion_activa}** (`{tabla_activa}`) — "
                        f"**`*` = Obligatorio** | PDFs sin subir usan `{PDF_POR_DEFECTO}` | Fechas en `DD/MM/YYYY`"
                    )
                with c_al_top2:
                    if st.button("Limpiar", key=f"btn_limpiar_alta_{tabla_activa}", use_container_width=True):
                        st.session_state["alta_gen"] += 1
                        st.session_state["errores_alta_campos"] = {}
                        st.rerun()
                with c_al_top3:
                    if st.button("Cerrar", key=f"btn_cerrar_alta_{tabla_activa}", use_container_width=True):
                        st.session_state["alta_habilitada"] = False
                        st.session_state["errores_alta_campos"] = {}
                        st.rerun()

                g = st.session_state["alta_gen"]
                errores_previos: dict[str, list[str]] = st.session_state.get("errores_alta_campos", {})
                aplicar_estilos_marca(con_fondo=True)

                valores_nuevos = {}
                archivos_pdf_alta = {}
                campos_error_actual: set[str] = set()
                errores_por_campo_actual: dict[str, list[str]] = {}

                for col in campos_editables:
                    oblig = _es_columna_obligatoria(tabla_activa, col, esquema_col)
                    max_l = esquema_col.get(col, {}).get("max_len")
                    tope_txt = f" [máx. {max_l}]" if max_l else ""
                    tiene_err = col in errores_previos

                    icono_estado = "🚨 ERROR" if tiene_err else ("🔴 *" if oblig else "⚪")
                    tipo_txt = "Obligatorio" if oblig else "Opcional"
                    label_col = f"{col}{tope_txt} — {icono_estado} ({tipo_txt})"

                    es_fecha = _es_columna_fecha(df_actual, col, esquema_col)
                    opts_bin = _opciones_binarias_para_columna(df_actual, col, oblig, esquema_col)

                    if _es_columna_pdf(col):
                        subido = st.file_uploader(
                            f"{col}{tope_txt} — Por defecto `{PDF_POR_DEFECTO}` (opcional subir PDF → `{BUCKET_STORAGE}/{carpeta_activa}`)",
                            type=["pdf"],
                            key=f"alta_pdf_{tabla_activa}_{g}_{col}",
                        )
                        archivos_pdf_alta[col] = subido
                        valores_nuevos[col] = PDF_POR_DEFECTO

                    elif opts_bin is not None:
                        elegido = st.selectbox(
                            label_col,
                            options=opts_bin,
                            index=0,
                            key=f"alta_bin_{tabla_activa}_{g}_{col}",
                        )
                        if elegido == "— Sin definir —":
                            valores_nuevos[col] = None
                            if oblig:
                                _marcar_error(
                                    campos_error_actual,
                                    errores_por_campo_actual,
                                    col,
                                    "Campo obligatorio sin seleccionar.",
                                )
                        else:
                            valores_nuevos[col] = elegido

                    elif es_fecha:
                        if oblig:
                            f_val = st.date_input(
                                f"{col} — {icono_estado} (Obligatorio · DD/MM/YYYY)",
                                value=_fecha_por_defecto(col),
                                min_value=FECHA_MIN,
                                max_value=FECHA_MAX,
                                format="DD/MM/YYYY",
                                key=f"alta_dt_oblig_{tabla_activa}_{g}_{col}",
                            )
                            valores_nuevos[col] = f_val
                        else:
                            cargar_fecha = st.checkbox(
                                f"Cargar fecha en `{col}` ({icono_estado} Opcional — sin marcar queda en NULL)",
                                value=False,
                                key=f"alta_chk_opt_{tabla_activa}_{g}_{col}",
                            )
                            if cargar_fecha:
                                f_val = st.date_input(
                                    f"Fecha `{col}` (DD/MM/YYYY)",
                                    value=_fecha_por_defecto(col),
                                    min_value=FECHA_MIN,
                                    max_value=FECHA_MAX,
                                    format="DD/MM/YYYY",
                                    key=f"alta_dt_opt_{tabla_activa}_{g}_{col}",
                                )
                                valores_nuevos[col] = f_val
                            else:
                                valores_nuevos[col] = None

                    elif pd.api.types.is_integer_dtype(df_actual[col]):
                        num_val = st.number_input(
                            label_col,
                            step=1,
                            value=0,
                            key=f"alta_num_{tabla_activa}_{g}_{col}",
                        )
                        if oblig and num_val == 0:
                            _marcar_error(
                                campos_error_actual,
                                errores_por_campo_actual,
                                col,
                                "Campo numérico obligatorio: ingresá un valor mayor a 0.",
                            )
                        valores_nuevos[col] = int(num_val)

                    else:
                        kwargs_txt = {}
                        if max_l and max_l > 0:
                            kwargs_txt["max_chars"] = max_l
                        txt = st.text_input(
                            label_col,
                            value="",
                            key=f"alta_txt_{tabla_activa}_{g}_{col}",
                            **kwargs_txt,
                        ).strip()
                        if txt == "":
                            valores_nuevos[col] = None
                            if oblig:
                                _marcar_error(
                                    campos_error_actual,
                                    errores_por_campo_actual,
                                    col,
                                    "Campo obligatorio vacío.",
                                )
                        else:
                            if "dni" in col.lower():
                                solo_digitos = "".join(ch for ch in txt if ch.isdigit())
                                if len(solo_digitos) < 7 or len(solo_digitos) > 9:
                                    _marcar_error(
                                        campos_error_actual,
                                        errores_por_campo_actual,
                                        col,
                                        "Debe tener entre 7 y 9 dígitos numéricos.",
                                    )
                            valores_nuevos[col] = txt

                    if tiene_err:
                        for msj_prev in errores_previos[col]:
                            st.markdown(
                                f"<div style='color:#dc2626;font-size:0.85rem;margin-top:-8px;margin-bottom:8px;'>"
                                f"🔴 <b>{col}</b>: {msj_prev}</div>",
                                unsafe_allow_html=True,
                            )

                if st.button("💾 Guardar alta", type="primary", key=f"btn_guardar_alta_{tabla_activa}_{g}"):
                    if campos_error_actual:
                        st.session_state["errores_alta_campos"] = errores_por_campo_actual
                        st.error(
                            "Revisá los campos marcados en 🔴 rojo antes de guardar: "
                            + ", ".join(f"`{c}`" for c in errores_por_campo_actual.keys())
                        )
                        st.info("No se guardó el registro y se conservaron todos los datos que cargaste.")
                        st.rerun()
                    else:
                        try:
                            ident_pdf = (
                                valores_nuevos.get("dni")
                                or valores_nuevos.get("dominio")
                                or valores_nuevos.get("patente")
                                or valores_nuevos.get("nombre")
                                or "registro"
                            )
                            subidos_ok = []
                            for col_pdf, pdf_file in archivos_pdf_alta.items():
                                if pdf_file is not None:
                                    ruta_pdf = subir_pdf_storage(
                                        tabla_activa, pdf_file, ident_pdf, col_pdf
                                    )
                                    valores_nuevos[col_pdf] = ruta_pdf
                                    subidos_ok.append(f"`{col_pdf}` → `{ruta_pdf}`")
                                else:
                                    valores_nuevos[col_pdf] = PDF_POR_DEFECTO

                            _validar_longitudes(
                                valores_nuevos, esquema_col, campos_error_actual, errores_por_campo_actual
                            )
                            if campos_error_actual:
                                st.session_state["errores_alta_campos"] = errores_por_campo_actual
                                st.error(
                                    "Hay campos que superan el límite de caracteres (marcados en 🔴 rojo)."
                                )
                                st.rerun()
                            else:
                                insertar_registro(tabla_activa, valores_nuevos, esquema=esquema_col)
                                st.session_state["alta_habilitada"] = False
                                st.session_state["alta_gen"] += 1
                                st.session_state["errores_alta_campos"] = {}
                                msg = f"Registro agregado en `{tabla_activa}`."
                                if subidos_ok:
                                    msg += " PDFs subidos: " + ", ".join(subidos_ok) + "."
                                st.success(msg)
                                st.rerun()
                        except Exception as e:
                            st.session_state["errores_alta_campos"] = {"_general": [str(e)]}
                            st.error(f"Error al guardar en Supabase: {e}")
                            st.info("Se conservaron los datos ingresados para que puedas corregirlos.")

        # --- MODIFICACIÓN ---
        elif accion == "Modificación":
            if df_actual.empty or "id" not in df_actual.columns:
                st.info("No hay registros disponibles para modificar.")
            else:
                opciones_mod = {
                    _etiqueta_registro(tabla_activa, r): r["id"]
                    for _, r in df_actual.iterrows()
                }
                etiqueta_mod_sel = st.selectbox(
                    "Seleccioná el registro a modificar",
                    options=list(opciones_mod.keys()),
                    key=f"mod_sel_{tabla_activa}",
                )
                id_sel = opciones_mod[etiqueta_mod_sel]
                fila_orig = df_actual[df_actual["id"] == id_sel].iloc[0]

                errores_previos_mod: dict[str, list[str]] = st.session_state.get("errores_mod_campos", {})
                aplicar_estilos_marca(con_fondo=True)

                valores_mod = {}
                archivos_pdf_mod = {}
                campos_error_mod: set[str] = set()
                errores_por_campo_mod: dict[str, list[str]] = {}

                for col in campos_editables:
                    oblig = _es_columna_obligatoria(tabla_activa, col, esquema_col)
                    max_l = esquema_col.get(col, {}).get("max_len")
                    tope_txt = f" [máx. {max_l}]" if max_l else ""
                    tiene_err = col in errores_previos_mod

                    icono_estado = "🚨 ERROR" if tiene_err else ("*" if oblig else "")
                    tipo_txt = "Obligatorio" if oblig else "Opcional"
                    label_col = f"{col}{tope_txt} — {icono_estado} ({tipo_txt})".replace("—  (", "— (")
                    actual_val = fila_orig[col]

                    es_fecha = _es_columna_fecha(df_actual, col, esquema_col)
                    opts_bin = _opciones_binarias_para_columna(df_actual, col, oblig, esquema_col)

                    if _es_columna_pdf(col):
                        actual_str = "" if pd.isna(actual_val) else str(actual_val).strip()
                        valor_base_pdf = actual_str or PDF_POR_DEFECTO
                        st.caption(f"Actual en `{col}`: `{valor_base_pdf}`")
                        subido_mod = st.file_uploader(
                            f"{col}{tope_txt} — Subir nuevo PDF o dejar `{valor_base_pdf}`",
                            type=["pdf"],
                            key=f"mod_pdf_{tabla_activa}_{id_sel}_{col}",
                        )
                        restaurar_vacio = st.checkbox(
                            f"Restablecer `{col}` a `{PDF_POR_DEFECTO}`",
                            value=False,
                            key=f"mod_pdf_def_{tabla_activa}_{id_sel}_{col}",
                        )
                        archivos_pdf_mod[col] = (subido_mod, restaurar_vacio)
                        valores_mod[col] = PDF_POR_DEFECTO if restaurar_vacio else valor_base_pdf

                    elif opts_bin is not None:
                        idx_def = 0
                        if pd.notna(actual_val) and actual_val in opts_bin:
                            idx_def = opts_bin.index(actual_val)
                        elif pd.notna(actual_val) and str(actual_val) in [str(o) for o in opts_bin]:
                            for i_o, o_v in enumerate(opts_bin):
                                if str(o_v) == str(actual_val):
                                    idx_def = i_o
                                    break
                        elegido_mod = st.selectbox(
                            label_col,
                            options=opts_bin,
                            index=idx_def,
                            key=f"mod_bin_{tabla_activa}_{id_sel}_{col}",
                        )
                        valores_mod[col] = None if elegido_mod == "— Sin definir —" else elegido_mod

                    elif es_fecha:
                        parsed = _parse_fecha(actual_val)
                        if oblig:
                            f_mod = st.date_input(
                                f"{col} — * (Obligatorio · DD/MM/YYYY)",
                                value=_fecha_por_defecto(col, actual_val),
                                min_value=FECHA_MIN,
                                max_value=FECHA_MAX,
                                format="DD/MM/YYYY",
                                key=f"mod_dt_oblig_{tabla_activa}_{id_sel}_{col}",
                            )
                            valores_mod[col] = f_mod
                        else:
                            cargar_fecha_mod = st.checkbox(
                                f"Cargar fecha en `{col}` (Opcional — sin marcar queda en NULL)",
                                value=(parsed is not None),
                                key=f"mod_chk_opt_{tabla_activa}_{id_sel}_{col}",
                            )
                            if cargar_fecha_mod:
                                f_mod = st.date_input(
                                    f"Fecha `{col}` (DD/MM/YYYY)",
                                    value=_fecha_por_defecto(col, actual_val),
                                    min_value=FECHA_MIN,
                                    max_value=FECHA_MAX,
                                    format="DD/MM/YYYY",
                                    key=f"mod_dt_opt_{tabla_activa}_{id_sel}_{col}",
                                )
                                valores_mod[col] = f_mod
                            else:
                                valores_mod[col] = None

                    elif pd.api.types.is_integer_dtype(df_actual[col]):
                        base_int = 0 if pd.isna(actual_val) else int(actual_val)
                        valores_mod[col] = st.number_input(
                            label_col,
                            step=1,
                            value=base_int,
                            key=f"mod_num_{tabla_activa}_{id_sel}_{col}",
                        )

                    else:
                        base_str = "" if pd.isna(actual_val) else str(actual_val)
                        kwargs_txt_mod = {}
                        if max_l and max_l > 0:
                            kwargs_txt_mod["max_chars"] = max_l
                            if len(base_str) > max_l:
                                base_str = base_str[:max_l]
                        nuevo_str = st.text_input(
                            label_col,
                            value=base_str,
                            key=f"mod_txt_{tabla_activa}_{id_sel}_{col}",
                            **kwargs_txt_mod,
                        ).strip()
                        if nuevo_str == "":
                            valores_mod[col] = None
                            if oblig:
                                _marcar_error(
                                    campos_error_mod,
                                    errores_por_campo_mod,
                                    col,
                                    "Campo obligatorio vacío.",
                                )
                        else:
                            valores_mod[col] = nuevo_str

                    if tiene_err:
                        for msj_prev in errores_previos_mod[col]:
                            st.markdown(
                                f"<div style='color:#dc2626;font-size:0.85rem;margin-top:-8px;margin-bottom:8px;'>"
                                f"🔴 <b>{col}</b>: {msj_prev}</div>",
                                unsafe_allow_html=True,
                            )

                if st.button("✏️ Guardar modificación", type="primary", key=f"btn_guardar_mod_{tabla_activa}_{id_sel}"):
                    if campos_error_mod:
                        st.session_state["errores_mod_campos"] = errores_por_campo_mod
                        st.error(
                            "Revisá los campos marcados en 🔴 rojo: "
                            + ", ".join(f"`{c}`" for c in errores_por_campo_mod.keys())
                        )
                        st.rerun()
                    else:
                        try:
                            ident_pdf = (
                                valores_mod.get("dni")
                                or valores_mod.get("dominio")
                                or valores_mod.get("patente")
                                or f"id_{id_sel}"
                            )
                            subidos_ok = []
                            for col_pdf, (pdf_file, restaurar_vacio) in archivos_pdf_mod.items():
                                if pdf_file is not None:
                                    ruta_pdf = subir_pdf_storage(
                                        tabla_activa, pdf_file, ident_pdf, col_pdf
                                    )
                                    valores_mod[col_pdf] = ruta_pdf
                                    subidos_ok.append(f"`{col_pdf}` → `{ruta_pdf}`")
                                elif restaurar_vacio:
                                    valores_mod[col_pdf] = PDF_POR_DEFECTO

                            _validar_longitudes(
                                valores_mod, esquema_col, campos_error_mod, errores_por_campo_mod
                            )
                            if campos_error_mod:
                                st.session_state["errores_mod_campos"] = errores_por_campo_mod
                                st.error("Hay campos que superan el límite de caracteres (marcados en 🔴 rojo).")
                                st.rerun()
                            else:
                                actualizar_registro(tabla_activa, id_sel, valores_mod, esquema=esquema_col)
                                st.session_state["errores_mod_campos"] = {}
                                msg = f"Registro actualizado en `{tabla_activa}` ({etiqueta_mod_sel})."
                                if subidos_ok:
                                    msg += " PDFs subidos: " + ", ".join(subidos_ok) + "."
                                st.success(msg)
                                st.rerun()
                        except Exception as e:
                            st.error(f"Error al modificar: {e}")

        # --- BAJA ---
        elif accion == "Baja":
            if df_actual.empty or "id" not in df_actual.columns:
                st.info("No hay registros disponibles para dar de baja.")
            else:
                opciones_baja = {
                    _etiqueta_registro(tabla_activa, r): r["id"]
                    for _, r in df_actual.iterrows()
                }
                etiqueta_baja_sel = st.selectbox(
                    "Seleccioná el registro a dar de baja",
                    options=list(opciones_baja.keys()),
                    key=f"baja_sel_{tabla_activa}",
                )
                id_baja = opciones_baja[etiqueta_baja_sel]

                if st.session_state["baja_paso_2"] != (tabla_activa, id_baja):
                    st.session_state["baja_paso_2"] = None

                st.warning(
                    f"**Atención:** vas a dar de baja el registro de **`{tabla_activa}`**:\n\n"
                    f"**{etiqueta_baja_sel}**"
                )

                if st.session_state["baja_paso_2"] is None:
                    if st.button("🗑️ Solicitar baja", type="primary", key=f"btn_baja_1_{tabla_activa}_{id_baja}"):
                        st.session_state["baja_paso_2"] = (tabla_activa, id_baja)
                        st.rerun()
                else:
                    st.error(
                        f"¿Estás seguro que deseás **eliminar definitivamente** este registro?\n\n"
                        f"**{etiqueta_baja_sel}**"
                    )
                    cb1, cb2 = st.columns(2)
                    with cb1:
                        if st.button(
                            "✅ Sí, estoy seguro: eliminar",
                            type="primary",
                            key=f"btn_baja_2_ok_{tabla_activa}_{id_baja}",
                        ):
                            try:
                                eliminar_registro(tabla_activa, id_baja)
                                st.session_state["baja_paso_2"] = None
                                st.success(f"Registro eliminado de `{tabla_activa}` ({etiqueta_baja_sel}).")
                                st.rerun()
                            except Exception as e:
                                st.error(f"Error al dar de baja: {e}")
                    with cb2:
                        if st.button(
                            "Cancelar",
                            key=f"btn_baja_2_cancel_{tabla_activa}_{id_baja}",
                        ):
                            st.session_state["baja_paso_2"] = None
                            st.rerun()

    # ==================== COLUMNA DERECHA (ALERTAS) ====================
    with col_der:
        st.markdown("### 🚨 Alertas")
        st.caption("🟢 21 a 30 días | 🟡 10 a 20 días | 🔴 Menos de 10 días o vencidas")
        if not alertas_visibles:
            st.success("Sin alertas visibles por el momento.")
        else:
            for a in alertas_visibles:
                dias = a["dias"]
                if dias < 0:
                    detalle_tiempo = f"vencida hace {abs(dias)} días"
                elif dias == 0:
                    detalle_tiempo = "vence hoy"
                else:
                    detalle_tiempo = f"en {dias} días"

                texto = (
                    f"**{a['estado']}** ({detalle_tiempo}) — **{a['seccion']}**: "
                    f"{a['registro']} | `{a['campo']}` → `{a['fecha_ar']}`"
                )

                if a["nivel"] == "rojo":
                    st.error(texto)
                elif a["nivel"] == "amarillo":
                    st.warning(texto)
                else:
                    st.success(texto)


if "sesion" not in st.session_state:
    pantalla_login()
else:
    app_principal()
