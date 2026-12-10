"""
Lectura de GOBS para la caracterización: SOLO LECTURA.

- Reutiliza la conexión de etl.services.gobs_pg (sesión readonly, statement_timeout 180 s, SSL).
- Solo SELECT de columnas listadas en fuentes.py, con identificadores escapados (psycopg2.sql)
  y parámetros enlazados. Nunca INSERT/UPDATE/DELETE/DDL.
- Las declaraciones ICA se limitan a los últimos años gravables (ANOS_ICA).
- Devuelve DataFrames con nombres funcionales; construir.py no sabe de GOBS.
"""
import pandas as pd

from etl.services import gobs_pg

from .fuentes import EST_COLUMNAS, fuente as fuente_de

ANOS_ICA = 4


def _columnas(cur, schema, vista):
    cur.execute("SELECT column_name FROM information_schema.columns WHERE table_schema=%s AND table_name=%s",
                (schema, vista))
    return {r[0] for r in cur.fetchall()}


def _leer(cur, schema, vista, mapa, donde=None, params=()):
    """mapa: {columna GOBS: nombre funcional}. Columnas inexistentes quedan como None."""
    from psycopg2 import sql
    existentes = _columnas(cur, schema, vista)
    if not existentes:
        return pd.DataFrame(columns=list(mapa.values()))
    pedir = [(c, n) for c, n in mapa.items() if c and c in existentes]
    q = sql.SQL("SELECT {} FROM {}.{}").format(
        sql.SQL(", ").join(sql.SQL("{} AS {}").format(sql.Identifier(c), sql.Identifier(n)) for c, n in pedir),
        sql.Identifier(schema), sql.Identifier(vista))
    if donde is not None:
        q = q + sql.SQL(" WHERE ") + donde
    cur.execute(q, params)
    df = pd.DataFrame(cur.fetchall(), columns=[n for _, n in pedir])
    for n in mapa.values():
        if n not in df.columns:
            df[n] = None
    return df


def leer(codigo_municipio, ano_corte):
    """{"est", "rit", "sedes", "dyp", "act"} + datos_al. Lanza ValueError si el municipio no tiene fuente."""
    from psycopg2 import sql
    f = fuente_de(codigo_municipio)
    if f is None:
        raise ValueError(f"Sin fuente de caracterización para {codigo_municipio}")
    if not gobs_pg.habilitado():
        raise RuntimeError("GOBS no está habilitado (GOBS_PG_ENABLED / GOBS_PG_HOST)")

    est_map = {c: c for c in EST_COLUMNAS}
    est_map[f"Posee establecimiento de comercio en {f.nombre_municipio}"] = "Posee"
    for c in f.est_extra:
        est_map[c] = "Fecha inicio registro"

    conn = gobs_pg._conectar()
    try:
        with conn.cursor() as cur:
            out = {"est": _leer(cur, f.schema, "uvw_establishments_db", est_map)}
            out["rit"] = _leer(cur, f.schema, f.rit, {
                "Id Establecimiento": "id", f.rit_fecha: "fecha", f.rit_tramite: "tramite",
                **{c: f"ciiu_{i}" for i, c in enumerate(f.rit_ciiu)},
                f.rit_fecha_inicio: "fecha_inicio", f.rit_fecha_cancelacion: "fecha_cancelacion",
                f.rit_barrio: "barrio"}) if f.rit else pd.DataFrame()
            out["sedes"] = _leer(cur, f.schema, f.sedes, {
                "Id Establecimiento": "id", f.sedes_nombre: "nombre", f.sedes_direccion: "direccion",
                f.sedes_barrio: "barrio", f.sedes_fecha_inicio: "fecha_inicio",
                f.sedes_fecha_cancelacion: "fecha_cancelacion"}) if f.sedes else pd.DataFrame()
            if f.dyp:
                cols_dec = _columnas(cur, f.schema, f.dyp)
                cols_act = _columnas(cur, f.schema, f.dyp_actividades)
                union = "Id Visita" if "Id Visita" in cols_dec and "Id Visita" in cols_act else "Consecutivo 2"
                desde = str(ano_corte - ANOS_ICA)
                out["dyp"] = _leer(cur, f.schema, f.dyp, {
                    "Id Establecimiento": "id", union: "union", f.dyp_consecutivo: "consecutivo",
                    "Fecha de la visita": "fecha", "Ano Gravable": "ano", f.dyp_r8: "r8", f.dyp_r10: "r10"},
                    sql.SQL('{} IS NOT NULL AND {} >= %s').format(sql.Identifier("Ano Gravable"),
                                                                  sql.Identifier("Ano Gravable")), (desde,))
                claves = [float(v) for v in out["dyp"]["union"].dropna().unique()]
                out["act"] = _leer(cur, f.schema, f.dyp_actividades, {
                    union: "union", "Codigo segun codificacion municipal o distrital": "ciiu",
                    "Ingresos gravados": "ingresos"},
                    sql.SQL("{} = ANY(%s)").format(sql.Identifier(union)), (claves,)) if claves else pd.DataFrame(
                    columns=["union", "ciiu", "ingresos"])
            else:
                out["dyp"] = pd.DataFrame()
                out["act"] = pd.DataFrame()
    finally:
        conn.close()

    ts = pd.to_datetime(out["est"]["Load Timestamp"], errors="coerce").max() if len(out["est"]) else None
    out["datos_al"] = None if ts is None or pd.isna(ts) else ts.to_pydatetime()
    if out["datos_al"] is not None and out["datos_al"].tzinfo is None:
        from django.utils import timezone
        out["datos_al"] = timezone.make_aware(out["datos_al"])   # misma convención que etl/services/motor.py
    return out
