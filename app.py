# app.py
from datetime import date
from pathlib import Path
import base64
import pandas as pd
import streamlit as st

import auth_drive
import db

st.set_page_config(
    page_title="Gestión de Flota de Transporte",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# --- Datos del membrete y archivos base ---
APP_NOMBRE = "Sistema de Gestión de Flota"
APP_VERSION = "v1.0.0"
NOMBRE_ADMIN = "Administrador del Sistema"
NOMBRE_EMPRESA = "Nombre de la Empresa de Transporte"

RUTA_LOGO = Path("assets/logo_empresa.png")
RUTA_VACIO_PDF = Path("assets/vacio.pdf")


def _imagen_a_base64(ruta: Path) -> str | None:
    if not ruta.exists():
        return None
    return base64.b64encode(ruta.read_bytes()).decode("utf-8")


def aplicar_fondo_login():
    b64 = _imagen_a_base64(RUTA_LOGO)
    if b64:
        st.markdown(
            f"""
            <style>
            .stApp {{
                background-image: linear-gradient(rgba(15, 23, 42, 0.78), rgba(15, 23, 42, 0.88)),
                                  url("data:image/png;base64,{b64}");
                background-size: cover;
                background-position: center;
                background-repeat: no-repeat;
                background-attachment: fixed;
            }}
            </style>
            """,
            unsafe_allow_html=True,
        )


def render_membrete():
    st.markdown("---")
    st.markdown(
        f"""
        <div style="text-align:center; font-size:0.85rem; color:#94a3b8; padding:6px 0;">
            <strong>{APP_NOMBRE}</strong> · Versión <strong>{APP_VERSION}</strong> ·
            Administrador: <strong>{NOMBRE_ADMIN}</strong> · Empresa: <strong>{NOMBRE_EMPRESA}</strong>
        </div>
        """,
        unsafe_allow_html=True,
    )


def calcular_alertas_vigentes(hoy: date) -> list[dict]:
    """Calcula alertas vigentes según reglas: Amarillo (16-20d), Naranja (15d o 10d), Rojo (<=7d)."""
    alertas = []

    def evaluar_fecha(entidad: str, identificador: str, concepto: str, fecha_venc):
        if fecha_venc is None or pd.isna(fecha_venc):
            return
        f_venc = fecha_venc.date() if hasattr(fecha_venc, "date") else fecha_venc
        dias = (f_venc - hoy).days

        if dias > 20:
            return
        if 16 <= dias <= 20:
            nivel = "AMARILLO"
        elif dias in (15, 14, 13, 12, 11) or dias in (10, 9, 8):
            nivel = "NARANJA"
        else:
            nivel = "ROJO"

        alertas.append(
            {
                "nivel": nivel,
                "dias": dias,
                "entidad": entidad,
                "identificador": identificador,
                "concepto": concepto,
                "vence": f_venc.strftime("%d/%m/%Y"),
            }
        )

    try:
        df_cond = db.listar_conductores(solo_activos=True)
        for _, row in df_cond.iterrows():
            nombre = f"{row.get('apellido', '')}, {row.get('nombres', '')}".strip(", ")
            ident = f"{nombre} (DNI {row.get('dni', '')})"
            evaluar_fecha("Conductor", ident, "Licencia de Conducir", row.get("licencia_vencimiento"))
            evaluar_fecha("Conductor", ident, "Carnét Manipulación Alimentos", row.get("carnet_manipulacion_vencimiento"))
            evaluar_fecha("Conductor", ident, "Psicofísico", row.get("psico_vigencia"))
            evaluar_fecha("Conductor", ident, "Libreta Sanitaria", row.get("libreta_sanitaria_vencimiento"))
    except Exception as exc:
        st.error(f"Error leyendo conductores para alertas: {exc}")

    try:
        df_unid = db.listar_unidades(solo_activas=True)
        for _, row in df_unid.iterrows():
            ident = f"Unidad {row.get('dominio', '')} ({row.get('marca', '')} {row.get('modelo', '')})"
            evaluar_fecha("Unidad", ident, "Seguro", row.get("vencimiento_seguro"))
            evaluar_fecha("Unidad", ident, "RTO", row.get("vencimiento_rto"))
            evaluar_fecha("Unidad", ident, "SENASA", row.get("vencimiento_senasa"))

            f_prog = row.get("alerta_prog_fecha")
            detalle_prog = row.get("alerta_prog_detalle")
            if f_prog is not None and not pd.isna(f_prog) and detalle_prog:
                fp = f_prog.date() if hasattr(f_prog, "date") else f_prog
                if fp <= hoy:
                    alertas.append(
                        {
                            "nivel": "PROGRAMADA",
                            "dias": (fp - hoy).days,
                            "entidad": "Unidad",
                            "identificador": ident,
                            "concepto": f"Alerta Programada: {detalle_prog}",
                            "vence": fp.strftime("%d/%m/%Y"),
                        }
                    )
    except Exception as exc:
        st.error(f"Error leyendo unidades para alertas: {exc}")

    orden = {"ROJO": 0, "PROGRAMADA": 1, "NARANJA": 2, "AMARILLO": 3}
    alertas.sort(key=lambda x: (orden.get(x["nivel"], 9), x["dias"]))
    return alertas


def render_login():
    aplicar_fondo_login()
    _, col_centro, _ = st.columns([1, 1.3, 1])
    with col_centro:
        if RUTA_LOGO.exists():
            st.image(str(RUTA_LOGO), width=160)
        st.markdown("## Iniciar Sesión")
        with st.form("form_login"):
            usuario = st.text_input("Usuario")
            password = st.text_input("Contraseña", type="password")
            ingresar = st.form_submit_button("Entrar", use_container_width=True)

        if ingresar:
            try:
                sesion = auth_drive.autenticar_usuario(usuario, password)
                if sesion:
                    st.session_state["sesion"] = sesion
                    st.session_state.setdefault("alertas_apagadas", False)
                    st.rerun()
                else:
                    st.error("Usuario o contraseña inválidos.")
            except Exception as exc:
                st.error(f"No se pudo validar el acceso desde login.xlsx: {exc}")


def render_panel_alertas(hoy: date):
    st.subheader("Alertas Vigentes")
    if st.session_state.get("alertas_apagadas", False):
        st.warning("Las alertas están actualmente APAGADAS.")
        return

    alertas = calcular_alertas_vigentes(hoy)
    if not alertas:
        st.success("Sin alertas vigentes para la fecha de hoy.")
        return

    for item in alertas:
        dias = item["dias"]
        estado_txt = f"Vencido hace {abs(dias)}d" if dias < 0 else ("Vence hoy" if dias == 0 else f"En {dias} día(s)")
        texto = f"**[{item['nivel']}]** {item['identificador']} — {item['concepto']} ({estado_txt}, vto. {item['vence']})"

        if item["nivel"] == "ROJO":
            st.error(texto)
        elif item["nivel"] == "NARANJA":
            st.warning(texto)
        elif item["nivel"] == "AMARILLO":
            st.info(texto)
        else:
            st.warning(texto)


def render_menu_izquierdo(rol: str, hoy: date):
    st.subheader("Menú de Base de Datos y Gestión")

    st.session_state["alertas_apagadas"] = st.toggle(
        "Apagar alertas",
        value=st.session_state.get("alertas_apagadas", False),
    )

    opciones = ["Conductores", "Unidades", "Alerta Programada"]
    if rol == "administrador":
        opciones.extend(["Usuarios (login.xlsx)", "Registro de Alertas"])

    modulo = st.selectbox("Sección", opciones)

    if modulo == "Conductores":
        st.markdown("#### Conductores")
        try:
            df_c = db.listar_conductores(solo_activos=True)
            st.dataframe(df_c, use_container_width=True, hide_index=True)
        except Exception as exc:
            st.error(f"Error al cargar conductores: {exc}")

        with st.form("form_nuevo_conductor"):
            st.markdown("**Nuevo Conductor**")
            c1, c2 = st.columns(2)
            dni = c1.text_input("DNI*")
            apellido = c2.text_input("Apellido*")
            nombres = c1.text_input("Nombres*")
            fecha_nac = c2.date_input("Fecha de Nacimiento*", value=date(1990, 1, 1))
            localidad = c1.text_input("Localidad")
            grupo_sang = c2.selectbox("Grupo y Factor Sanguíneo", ["", "0+", "0-", "A+", "A-", "B+", "B-", "AB+", "AB-"])

            st.markdown("**Licencia de Conducir**")
            lic_num = c1.text_input("Número Licencia*")
            lic_clase = c2.text_input("Tipo / Clase*")
            lic_otorg = c1.date_input("Fecha Otorgamiento*", value=hoy)
            lic_venc = c2.date_input("Fecha Vencimiento*", value=hoy)

            st.markdown("**Carnét Manipulación Alimentos**")
            carnet_num = c1.text_input("Número Carnét")
            carnet_venc = c2.date_input("Vencimiento Carnét", value=None)

            st.markdown("**Psicofísico**")
            psico_f_ex = c1.date_input("Fecha Examen", value=None)
            psico_f_dic = c2.date_input("Fecha Dictamen", value=None)
            psico_lentes = c1.selectbox("Visión (Lentes)", [False, True], format_func=lambda x: "SI" if x else "NO")
            psico_audio = c2.selectbox("Audio (Audífonos)", [False, True], format_func=lambda x: "SI" if x else "NO")
            psico_dict = c1.selectbox("Dictamen", ["", "APTO", "NO APTO"])
            psico_vig = c2.date_input("Vigencia Psicofísico", value=None)

            st.markdown("**Libreta Sanitaria**")
            libreta_venc = st.date_input("Vencimiento Libreta Sanitaria", value=None)

            guardar_c = st.form_submit_button("Guardar Conductor")

        if guardar_c:
            if not dni.strip() or not apellido.strip() or not nombres.strip() or not lic_num.strip() or not lic_clase.strip():
                st.error("Completá los campos obligatorios marcados con *.")
            elif lic_venc < lic_otorg:
                st.error("La fecha de vencimiento de la licencia no puede ser anterior al otorgamiento.")
            else:
                datos = {
                    "dni": dni.strip().upper(),
                    "apellido": apellido.strip(),
                    "nombres": nombres.strip(),
                    "fecha_nacimiento": fecha_nac,
                    "localidad": localidad.strip() or None,
                    "grupo_factor_sanguineo": grupo_sang or None,
                    "dni_pdf_ref": str(RUTA_VACIO_PDF),
                    "licencia_numero": lic_num.strip(),
                    "licencia_clase": lic_clase.strip().upper(),
                    "licencia_otorgamiento": lic_otorg,
                    "licencia_vencimiento": lic_venc,
                    "licencia_pdf_ref": str(RUTA_VACIO_PDF),
                    "carnet_manipulacion_numero": carnet_num.strip() or None,
                    "carnet_manipulacion_vencimiento": carnet_venc,
                    "carnet_manipulacion_pdf_ref": str(RUTA_VACIO_PDF),
                    "psico_fecha_examen": psico_f_ex,
                    "psico_fecha_dictamen": psico_f_dic,
                    "psico_vision_lentes": psico_lentes,
                    "psico_audio_audifonos": psico_audio,
                    "psico_dictamen": psico_dict or None,
                    "psico_vigencia": psico_vig,
                    "psico_pdf_ref": str(RUTA_VACIO_PDF),
                    "libreta_sanitaria_vencimiento": libreta_venc,
                    "libreta_sanitaria_pdf_ref": str(RUTA_VACIO_PDF),
                }
                ok, msg = db.crear_conductor(datos)
                if ok:
                    st.success(msg)
                    st.rerun()
                else:
                    st.error(msg)

    elif modulo == "Unidades":
        st.markdown("#### Unidades")
        try:
            df_u = db.listar_unidades(solo_activas=True)
            st.dataframe(df_u, use_container_width=True, hide_index=True)
        except Exception as exc:
            st.error(f"Error al cargar unidades: {exc}")

        with st.form("form_nueva_unidad"):
            st.markdown("**Nueva Unidad**")
            u1, u2 = st.columns(2)
            dominio = u1.text_input("Dominio*")
            marca = u2.text_input("Marca*")
            modelo = u1.text_input("Modelo*")
            anio = u2.number_input("Año*", min_value=1970, max_value=2100, value=2020, step=1)
            vto_seguro = u1.date_input("Vencimiento Seguro*", value=hoy)
            vto_rto = u2.date_input("Vencimiento RTO*", value=hoy)
            vto_senasa = u1.date_input("Vencimiento SENASA", value=None)
            guardar_u = st.form_submit_button("Guardar Unidad")

        if guardar_u:
            if not dominio.strip() or not marca.strip() or not modelo.strip():
                st.error("Completá Dominio, Marca y Modelo.")
            else:
                datos_u = {
                    "dominio": dominio.strip().replace(" ", "").upper(),
                    "marca": marca.strip(),
                    "modelo": modelo.strip(),
                    "anio": int(anio),
                    "vencimiento_seguro": vto_seguro,
                    "seguro_pdf_ref": str(RUTA_VACIO_PDF),
                    "vencimiento_rto": vto_rto,
                    "rto_pdf_ref": str(RUTA_VACIO_PDF),
                    "vencimiento_senasa": vto_senasa,
                    "senasa_pdf_ref": str(RUTA_VACIO_PDF),
                    "alerta_prog_fecha": None,
                    "alerta_prog_detalle": None,
                }
                ok, msg = db.crear_unidad(datos_u)
                if ok:
                    st.success(msg)
                    st.rerun()
                else:
                    st.error(msg)

    elif modulo == "Alerta Programada":
        st.markdown("#### Alerta Programada por Unidad")
        try:
            df_u = db.listar_unidades(solo_activas=True)
            if df_u.empty:
                st.info("No hay unidades cargadas todavía.")
            else:
                opciones_u = {f"{r['dominio']} - {r['marca']} {r['modelo']}": int(r["id"]) for _, r in df_u.iterrows()}
                sel_label = st.selectbox("Seleccionar unidad", list(opciones_u.keys()))
                unidad_id = opciones_u[sel_label]

                with st.form("form_alerta_prog"):
                    fecha_prog = st.date_input("Día del evento", value=hoy)
                    detalle_prog = st.text_input("Detalle del evento")
                    c_btn1, c_btn2 = st.columns(2)
                    guardar_ap = c_btn1.form_submit_button("Guardar Alerta Programada")
                    limpiar_ap = c_btn2.form_submit_button("Limpiar / Borrar")

                if guardar_ap:
                    if not detalle_prog.strip():
                        st.error("Ingresá un detalle para la alerta programada.")
                    else:
                        ok, msg = db.cargar_alerta_programada(unidad_id, fecha_prog, detalle_prog.strip())
                        st.success(msg) if ok else st.error(msg)
                        if ok:
                            st.rerun()

                if limpiar_ap:
                    ok, msg = db.cargar_alerta_programada(unidad_id, None, None)
                    st.success("Alerta programada eliminada.") if ok else st.error(msg)
                    if ok:
                        st.rerun()
        except Exception as exc:
            st.error(f"Error gestionando alerta programada: {exc}")

    elif modulo == "Usuarios (login.xlsx)" and rol == "administrador":
        st.markdown("#### Usuarios (`login.xlsx`)")
        try:
            df_usr = auth_drive.cargar_credenciales()
            st.dataframe(df_usr[["usuario"]], use_container_width=True, hide_index=True)
        except Exception as exc:
            st.error(f"Error leyendo login.xlsx: {exc}")

    elif modulo == "Registro de Alertas" and rol == "administrador":
        st.markdown("#### Registro de Alertas Enviadas")
        try:
            df_hist = db.listar_historial_alertas()
            st.dataframe(df_hist, use_container_width=True, hide_index=True)
        except Exception as exc:
            st.error(f"Error leyendo historial_alertas: {exc}")


def render_principal():
    sesion = st.session_state["sesion"]
    hoy = date.today()

    top_izq, top_der = st.columns([4, 1])
    with top_izq:
        st.caption(f"Usuario: **{sesion['usuario']}** · Perfil: **{sesion['rol'].upper()}**")
    with top_der:
        if st.button("Cerrar sesión", use_container_width=True):
            st.session_state.pop("sesion", None)
            st.rerun()

    col_izq, col_der = st.columns([1.3, 1], gap="large")
    with col_izq:
        render_menu_izquierdo(sesion["rol"], hoy)
    with col_der:
        render_panel_alertas(hoy)

    render_membrete()


if "sesion" not in st.session_state:
    render_login()
    render_membrete()
else:
    render_principal()
