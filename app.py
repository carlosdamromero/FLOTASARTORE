# app.py
from datetime import date, datetime
import pandas as pd
import psycopg2
from psycopg2.extras import RealDictCursor
import streamlit as st
from auth_drive import autenticar_usuario

st.set_page_config(page_title="Gestión de Flota", page_icon="🚚", layout="wide")

TABLAS = {
    "Conductores": "conductores",
    "Unidades": "unidades",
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


# ---------------- CONEXIÓN Y CONSULTAS A SUPABASE ----------------

def _get_conn():
    db_url = st.secrets.get("DATABASE_URL", "").strip()
    if not db_url:
        raise ValueError("Falta DATABASE_URL en los Secrets de Streamlit.")
    return psycopg2.connect(db_url, sslmode="require")


@st.cache_data(ttl=30, show_spinner=False)
def leer_tabla(tabla: str) -> pd.DataFrame:
    with _get_conn() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(f'SELECT * FROM "{tabla}" ORDER BY 1 ASC;')
            rows = cur.fetchall()
    return pd.DataFrame(rows)


def _limpiar_cache_datos():
    leer_tabla.clear()


def poner_fecha_en_null(tabla: str, row_id, columna_fecha: str) -> None:
    with _get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f'UPDATE "{tabla}" SET "{columna_fecha}" = NULL WHERE id = %s;',
                (row_id,),
            )
        conn.commit()
    _limpiar_cache_datos()


def insertar_registro(tabla: str, datos: dict) -> None:
    if not datos:
        return
    cols = list(datos.keys())
    placeholders = ", ".join(["%s"] * len(cols))
    cols_sql = ", ".join([f'"{c}"' for c in cols])
    vals = [datos[c] for c in cols]

    with _get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f'INSERT INTO "{tabla}" ({cols_sql}) VALUES ({placeholders});',
                vals,
            )
        conn.commit()
    _limpiar_cache_datos()


def actualizar_registro(tabla: str, row_id, datos: dict) -> None:
    if not datos:
        return
    sets = ", ".join([f'"{c}" = %s' for c in datos.keys()])
    vals = list(datos.values()) + [row_id]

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


def guardar_cambios_grilla(tabla: str, original_df: pd.DataFrame, edited_df: pd.DataFrame) -> int:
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
            if col == "id":
                continue
            v_new = None if pd.isna(row[col]) else row[col]
            v_old = None if pd.isna(orig_row[col]) else orig_row[col]
            if str(v_new) != str(v_old):
                diffs[col] = v_new
        if diffs:
            actualizar_registro(tabla, rid, diffs)
            cambios += 1

    return cambios


# ---------------- ALERTAS ----------------

def _parse_fecha(val):
    if val is None or pd.isna(val) or val == "":
        return None
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    try:
        return pd.to_datetime(val).date()
    except Exception:
        return None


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
        etiqueta_col = next(
            (c for c in ["nombre", "conductor", "patente", "unidad", "dominio"] if c in df.columns),
            None,
        )

        for _, r in df.iterrows():
            rid = r.get("id")
            etiqueta = str(r[etiqueta_col]) if etiqueta_col and pd.notna(r[etiqueta_col]) else f"ID {rid}"

            for col in df.columns:
                if col not in cols_validas:
                    continue

                f = _parse_fecha(r[col])
                if f is None:
                    continue

                dias_restantes = (f - hoy).days
                if dias_restantes <= dias_aviso:
                    estado = "VENCIDA" if dias_restantes < 0 else "POR VENCER"
                    alertas.append(
                        {
                            "uid": f"{tabla_sql}:{rid}:{col}",
                            "seccion": seccion_label,
                            "tabla": tabla_sql,
                            "id": rid,
                            "registro": etiqueta,
                            "campo": col,
                            "fecha": f,
                            "dias": dias_restantes,
                            "estado": estado,
                        }
                    )

    alertas.sort(key=lambda x: x["dias"])
    return alertas


# ---------------- LOGIN ----------------

def pantalla_login():
    st.title("🚚 Sistema de Gestión de Flota")
    st.caption("Iniciá sesión para continuar.")

    with st.form("form_login", clear_on_submit=False):
        usuario = st.text_input("Usuario")
        password = st.text_input("Contraseña", type="password")
        enviar = st.form_submit_button("Ingresar", type="primary")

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


# ---------------- VISTA PRINCIPAL ----------------

def app_principal():
    sesion = st.session_state["sesion"]
    rol = sesion.get("rol", "usuario")
    usuario = sesion.get("usuario", "")

    st.session_state.setdefault("alertas_ocultas_sesion", set())
    st.session_state.setdefault("confirmar_apagar_individual", False)

    # Barra superior compacta
    c_top1, c_top2 = st.columns([4, 1])
    with c_top1:
        st.markdown(f"### 🚚 Gestión de Flota — `{usuario}` (`{rol}`)")
    with c_top2:
        if st.button("Cerrar sesión", use_container_width=True):
            st.session_state.clear()
            st.rerun()

    # Cargar tablas de Supabase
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
        # 1. Apagar alertas (todas visualmente / una por una permanente a NULL)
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
                f"[{a['seccion']}] {a['registro']} — {a['campo']} ({a['fecha']} | {a['estado']})": a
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
                    f"(actualmente `{alerta_elegida['fecha']}`) en **`{alerta_elegida['tabla']}`** "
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

        # 2. SECCION destacada
        st.markdown("### 📂 SECCIÓN")
        seccion_activa = st.radio(
            "Elegí la sección de trabajo:",
            options=list(TABLAS.keys()),
            horizontal=True,
            label_visibility="collapsed",
        )
        tabla_activa = TABLAS[seccion_activa]
        df_actual = df_conductores if tabla_activa == "conductores" else df_unidades

        # 3. Tabla de la sección con edición directa
        st.markdown(f"#### 📋 Base de datos — {seccion_activa}")
        st.caption("Podés editar campos directamente en la tabla y guardar los cambios.")

        disabled_cols = ["id"] if "id" in df_actual.columns else []
        df_editado = st.data_editor(
            df_actual,
            use_container_width=True,
            hide_index=True,
            disabled=disabled_cols,
            key=f"editor_{tabla_activa}",
        )

        if st.button("💾 Guardar cambios de la grilla", use_container_width=True):
            try:
                n = guardar_cambios_grilla(tabla_activa, df_actual, df_editado)
                if n > 0:
                    st.success(f"Se guardaron cambios en {n} registro(s) de `{tabla_activa}`.")
                    st.rerun()
                else:
                    st.info("No detecté modificaciones en la grilla.")
            except Exception as e:
                st.error(f"Error al guardar cambios en la grilla: {e}")

        st.divider()

        # 4. Menú de Alta, Baja y Modificación
        st.markdown("#### 🛠️ Menú de Registros: Alta, Baja y Modificación")
        accion = st.segmented_control(
            "Acción sobre registros",
            options=["Alta", "Baja", "Modificación"],
            default="Alta",
            label_visibility="collapsed",
        )

        campos_editables = [c for c in df_actual.columns if c != "id"]

        if accion == "Alta":
            with st.form(f"form_alta_{tabla_activa}", clear_on_submit=True):
                valores_nuevos = {}
                for col in campos_editables:
                    es_fecha = (
                        "venc" in col.lower()
                        or "vto" in col.lower()
                        or "fecha" in col.lower()
                        or pd.api.types.is_datetime64_any_dtype(df_actual[col])
                    )
                    if es_fecha:
                        usar_fecha = st.checkbox(f"Cargar fecha en `{col}`", value=False, key=f"chk_{tabla_activa}_{col}")
                        f_val = st.date_input(f"Valor `{col}`", value=date.today(), key=f"dt_{tabla_activa}_{col}")
                        valores_nuevos[col] = f_val.isoformat() if usar_fecha else None
                    elif pd.api.types.is_integer_dtype(df_actual[col]):
                        valores_nuevos[col] = st.number_input(col, step=1, value=0, key=f"num_{tabla_activa}_{col}")
                    else:
                        txt = st.text_input(col, value="", key=f"txt_{tabla_activa}_{col}").strip()
                        valores_nuevos[col] = txt if txt != "" else None

                if st.form_submit_button("➕ Dar de alta", type="primary"):
                    try:
                        insertar_registro(tabla_activa, valores_nuevos)
                        st.success(f"Registro agregado en `{tabla_activa}`.")
                        st.rerun()
                    except Exception as e:
                        st.error(f"Error al dar de alta: {e}")

        elif accion == "Modificación":
            if df_actual.empty or "id" not in df_actual.columns:
                st.info("No hay registros disponibles para modificar.")
            else:
                ids_disp = df_actual["id"].tolist()
                id_sel = st.selectbox("Seleccioná el ID a modificar", options=ids_disp, key=f"mod_id_{tabla_activa}")
                fila_orig = df_actual[df_actual["id"] == id_sel].iloc[0]

                with st.form(f"form_mod_{tabla_activa}"):
                    valores_mod = {}
                    for col in campos_editables:
                        actual_val = fila_orig[col]
                        es_fecha = (
                            "venc" in col.lower()
                            or "vto" in col.lower()
                            or "fecha" in col.lower()
                            or pd.api.types.is_datetime64_any_dtype(df_actual[col])
                        )
                        if es_fecha:
                            parsed = _parse_fecha(actual_val)
                            mantener_null = st.checkbox(
                                f"Dejar `{col}` en NULL",
                                value=(parsed is None),
                                key=f"mod_null_{tabla_activa}_{col}",
                            )
                            f_mod = st.date_input(
                                f"Fecha `{col}`",
                                value=parsed or date.today(),
                                key=f"mod_dt_{tabla_activa}_{col}",
                            )
                            valores_mod[col] = None if mantener_null else f_mod.isoformat()
                        elif pd.api.types.is_integer_dtype(df_actual[col]):
                            base_int = 0 if pd.isna(actual_val) else int(actual_val)
                            valores_mod[col] = st.number_input(col, step=1, value=base_int, key=f"mod_num_{tabla_activa}_{col}")
                        else:
                            base_str = "" if pd.isna(actual_val) else str(actual_val)
                            nuevo_str = st.text_input(col, value=base_str, key=f"mod_txt_{tabla_activa}_{col}").strip()
                            valores_mod[col] = nuevo_str if nuevo_str != "" else None

                    if st.form_submit_button("✏️ Guardar modificación", type="primary"):
                        try:
                            actualizar_registro(tabla_activa, id_sel, valores_mod)
                            st.success(f"Registro `id={id_sel}` actualizado en `{tabla_activa}`.")
                            st.rerun()
                        except Exception as e:
                            st.error(f"Error al modificar: {e}")

        elif accion == "Baja":
            if df_actual.empty or "id" not in df_actual.columns:
                st.info("No hay registros disponibles para dar de baja.")
            else:
                ids_baja = df_actual["id"].tolist()
                id_baja = st.selectbox("Seleccioná el ID a dar de baja", options=ids_baja, key=f"baja_id_{tabla_activa}")
                st.warning(f"Vas a eliminar permanentemente el registro `id = {id_baja}` de `{tabla_activa}`.")
                if st.button("🗑️ Confirmar baja", type="primary", key=f"btn_conf_baja_{tabla_activa}"):
                    try:
                        eliminar_registro(tabla_activa, id_baja)
                        st.success(f"Registro `id={id_baja}` eliminado de `{tabla_activa}`.")
                        st.rerun()
                    except Exception as e:
                        st.error(f"Error al dar de baja: {e}")

    # ==================== COLUMNA DERECHA (ALERTAS) ====================
    with col_der:
        st.markdown("### 🚨 Alertas")
        if not alertas_visibles:
            st.success("Sin alertas visibles por el momento.")
        else:
            for a in alertas_visibles:
                if a["dias"] < 0:
                    st.error(
                        f"**{a['estado']}** ({abs(a['dias'])} días) — **{a['seccion']}**: "
                        f"{a['registro']} | `{a['campo']}` → `{a['fecha']}`"
                    )
                else:
                    st.warning(
                        f"**{a['estado']}** (en {a['dias']} días) — **{a['seccion']}**: "
                        f"{a['registro']} | `{a['campo']}` → `{a['fecha']}`"
                    )


if "sesion" not in st.session_state:
    pantalla_login()
else:
    app_principal()
