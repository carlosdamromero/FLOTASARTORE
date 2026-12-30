# db.py
from datetime import date
import pandas as pd
import psycopg2
from psycopg2.extras import RealDictCursor
import streamlit as st


def get_connection():
    """Abre conexión a PostgreSQL en Supabase usando st.secrets['DATABASE_URL']."""
    db_url = st.secrets.get("DATABASE_URL", "").strip()
    if not db_url:
        raise ValueError("Falta DATABASE_URL en .streamlit/secrets.toml o en los Secrets de Streamlit.")
    return psycopg2.connect(db_url, sslmode="require")


# ---------------------------------------------------------------------------
# CONDUCTORES
# ---------------------------------------------------------------------------
def listar_conductores(solo_activos: bool = True) -> pd.DataFrame:
    sql = "SELECT * FROM conductores"
    if solo_activos:
        sql += " WHERE activo = TRUE"
    sql += " ORDER BY apellido ASC, nombres ASC"
    with get_connection() as conn:
        return pd.read_sql(sql, conn)


def crear_conductor(datos: dict) -> tuple[bool, str]:
    sql = """
        INSERT INTO conductores (
            dni, apellido, nombres, fecha_nacimiento, localidad, grupo_factor_sanguineo,
            dni_pdf_ref,
            licencia_numero, licencia_clase, licencia_otorgamiento, licencia_vencimiento, licencia_pdf_ref,
            carnet_manipulacion_numero, carnet_manipulacion_vencimiento, carnet_manipulacion_pdf_ref,
            psico_fecha_examen, psico_fecha_dictamen, psico_vision_lentes, psico_audio_audifonos,
            psico_dictamen, psico_vigencia, psico_pdf_ref,
            libreta_sanitaria_vencimiento, libreta_sanitaria_pdf_ref
        ) VALUES (
            %(dni)s, %(apellido)s, %(nombres)s, %(fecha_nacimiento)s, %(localidad)s, %(grupo_factor_sanguineo)s,
            %(dni_pdf_ref)s,
            %(licencia_numero)s, %(licencia_clase)s, %(licencia_otorgamiento)s, %(licencia_vencimiento)s, %(licencia_pdf_ref)s,
            %(carnet_manipulacion_numero)s, %(carnet_manipulacion_vencimiento)s, %(carnet_manipulacion_pdf_ref)s,
            %(psico_fecha_examen)s, %(psico_fecha_dictamen)s, %(psico_vision_lentes)s, %(psico_audio_audifonos)s,
            %(psico_dictamen)s, %(psico_vigencia)s, %(psico_pdf_ref)s,
            %(libreta_sanitaria_vencimiento)s, %(libreta_sanitaria_pdf_ref)s
        )
    """
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, datos)
            conn.commit()
        return True, f"Conductor DNI {datos['dni']} registrado correctamente."
    except psycopg2.errors.UniqueViolation:
        return False, f"Error: Ya existe un conductor con el DNI {datos['dni']}."
    except Exception as exc:
        return False, f"Error al guardar conductor: {exc}"


def actualizar_conductor(conductor_id: int, datos: dict) -> tuple[bool, str]:
    datos = {**datos, "id": conductor_id}
    sql = """
        UPDATE conductores SET
            dni = %(dni)s,
            apellido = %(apellido)s,
            nombres = %(nombres)s,
            fecha_nacimiento = %(fecha_nacimiento)s,
            localidad = %(localidad)s,
            grupo_factor_sanguineo = %(grupo_factor_sanguineo)s,
            dni_pdf_ref = %(dni_pdf_ref)s,
            licencia_numero = %(licencia_numero)s,
            licencia_clase = %(licencia_clase)s,
            licencia_otorgamiento = %(licencia_otorgamiento)s,
            licencia_vencimiento = %(licencia_vencimiento)s,
            licencia_pdf_ref = %(licencia_pdf_ref)s,
            carnet_manipulacion_numero = %(carnet_manipulacion_numero)s,
            carnet_manipulacion_vencimiento = %(carnet_manipulacion_vencimiento)s,
            carnet_manipulacion_pdf_ref = %(carnet_manipulacion_pdf_ref)s,
            psico_fecha_examen = %(psico_fecha_examen)s,
            psico_fecha_dictamen = %(psico_fecha_dictamen)s,
            psico_vision_lentes = %(psico_vision_lentes)s,
            psico_audio_audifonos = %(psico_audio_audifonos)s,
            psico_dictamen = %(psico_dictamen)s,
            psico_vigencia = %(psico_vigencia)s,
            psico_pdf_ref = %(psico_pdf_ref)s,
            libreta_sanitaria_vencimiento = %(libreta_sanitaria_vencimiento)s,
            libreta_sanitaria_pdf_ref = %(libreta_sanitaria_pdf_ref)s,
            actualizado_en = NOW()
        WHERE id = %(id)s
    """
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, datos)
            conn.commit()
        return True, "Conductor actualizado correctamente."
    except Exception as exc:
        return False, f"Error al actualizar conductor: {exc}"


def eliminar_conductor(conductor_id: int) -> tuple[bool, str]:
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM conductores WHERE id = %s", (conductor_id,))
            conn.commit()
        return True, "Conductor eliminado correctamente."
    except Exception as exc:
        return False, f"Error al eliminar conductor: {exc}"


# ---------------------------------------------------------------------------
# UNIDADES
# ---------------------------------------------------------------------------
def listar_unidades(solo_activas: bool = True) -> pd.DataFrame:
    sql = "SELECT * FROM unidades"
    if solo_activas:
        sql += " WHERE activa = TRUE"
    sql += " ORDER BY dominio ASC"
    with get_connection() as conn:
        return pd.read_sql(sql, conn)


def crear_unidad(datos: dict) -> tuple[bool, str]:
    sql = """
        INSERT INTO unidades (
            dominio, marca, modelo, anio,
            vencimiento_seguro, seguro_pdf_ref,
            vencimiento_rto, rto_pdf_ref,
            vencimiento_senasa, senasa_pdf_ref,
            alerta_prog_fecha, alerta_prog_detalle
        ) VALUES (
            %(dominio)s, %(marca)s, %(modelo)s, %(anio)s,
            %(vencimiento_seguro)s, %(seguro_pdf_ref)s,
            %(vencimiento_rto)s, %(rto_pdf_ref)s,
            %(vencimiento_senasa)s, %(senasa_pdf_ref)s,
            %(alerta_prog_fecha)s, %(alerta_prog_detalle)s
        )
    """
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, datos)
            conn.commit()
        return True, f"Unidad {datos['dominio']} registrada correctamente."
    except psycopg2.errors.UniqueViolation:
        return False, f"Error: Ya existe una unidad con el dominio {datos['dominio']}."
    except Exception as exc:
        return False, f"Error al guardar unidad: {exc}"


def actualizar_unidad(unidad_id: int, datos: dict) -> tuple[bool, str]:
    datos = {**datos, "id": unidad_id}
    sql = """
        UPDATE unidades SET
            dominio = %(dominio)s,
            marca = %(marca)s,
            modelo = %(modelo)s,
            anio = %(anio)s,
            vencimiento_seguro = %(vencimiento_seguro)s,
            seguro_pdf_ref = %(seguro_pdf_ref)s,
            vencimiento_rto = %(vencimiento_rto)s,
            rto_pdf_ref = %(rto_pdf_ref)s,
            vencimiento_senasa = %(vencimiento_senasa)s,
            senasa_pdf_ref = %(senasa_pdf_ref)s,
            alerta_prog_fecha = %(alerta_prog_fecha)s,
            alerta_prog_detalle = %(alerta_prog_detalle)s,
            actualizado_en = NOW()
        WHERE id = %(id)s
    """
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, datos)
            conn.commit()
        return True, "Unidad actualizada correctamente."
    except Exception as exc:
        return False, f"Error al actualizar unidad: {exc}"


def eliminar_unidad(unidad_id: int) -> tuple[bool, str]:
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM unidades WHERE id = %s", (unidad_id,))
            conn.commit()
        return True, "Unidad eliminada correctamente."
    except Exception as exc:
        return False, f"Error al eliminar unidad: {exc}"


def cargar_alerta_programada(unidad_id: int, fecha_prog: date | None, detalle_prog: str | None) -> tuple[bool, str]:
    """Carga o limpia la alerta programada única de una unidad."""
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE unidades
                    SET alerta_prog_fecha = %s,
                        alerta_prog_detalle = %s,
                        actualizado_en = NOW()
                    WHERE id = %s
                    """,
                    (fecha_prog, detalle_prog, unidad_id),
                )
            conn.commit()
        return True, "Alerta programada actualizada."
    except Exception as exc:
        return False, f"Error al actualizar alerta programada: {exc}"


# ---------------------------------------------------------------------------
# HISTORIAL DE ALERTAS Y DESTINATARIOS
# ---------------------------------------------------------------------------
def listar_destinatarios_activos() -> list[str]:
    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT email FROM destinatarios_email WHERE activo = TRUE ORDER BY id ASC")
            return [row["email"].strip() for row in cur.fetchall() if row["email"]]


def listar_historial_alertas(limite: int = 200) -> pd.DataFrame:
    sql = f"""
        SELECT fecha_envio, fecha_alerta_dia, entidad_tipo, entidad_identificador,
               concepto, nivel, fecha_vencimiento, dias_restantes,
               email_enviado, whatsapp_enviado, mensaje, error_detalle
        FROM historial_alertas
        ORDER BY fecha_envio DESC
        LIMIT {int(limite)}
    """
    with get_connection() as conn:
        return pd.read_sql(sql, conn)
