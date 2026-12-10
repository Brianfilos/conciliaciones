"""
Construcción del corte de caracterización a partir de los DataFrames de extraccion.py.

Funciones puras (sin base de datos, sin GOBS): se prueban con datos sintéticos.

Reglas (detalle en METODOLOGIA_CARACTERIZACION.md):
- Registro tributario = una fila de uvw_establishments_db (`Id Establecimiento`). Nunca se cuenta
  dos veces: la vista ya trae una fila por Id; si llega repetido se conserva la última edición.
- Contribuyente = documento normalizado (solo dígitos, sin dígito de verificación). Se toma
  "Numero de documento" y, si falta, "CedulaNIT del productor".
- Estado = último trámite del RIT por fecha: Inscripción/Actualización → ACTIVO (estimado),
  Cancelación o fecha de cancelación ≤ corte → CANCELADO, Anulación → ANULADO, sin trámite → SIN_ESTADO.
  Presentar declaraciones NO convierte un registro en activo: solo queda como evidencia (declaro_reciente).
- Ingresos = renglones 8 y 10 de la declaración ICA anual del último año gravable COMPLETO (< año del
  corte). Si hay varias declaraciones del mismo año (correcciones), vale la última presentada.
  Nunca se suman declaraciones, retenciones, autorretenciones ni pagos.
- Actividad principal = la de mayores ingresos gravados en esa declaración; si no hay declaración,
  la primera del RIT más reciente. Las demás quedan como secundarias.
"""
import re
import unicodedata
from datetime import date

import pandas as pd

from caracterizacion import ciiu as ciiu_mod

TRAMITES = {"inscripcion": "INSCRIPCION", "actualizacion": "ACTUALIZACION", "cancelacion": "CANCELACION",
            "anulacion": "ANULACION"}
MAX_ESTABLECIMIENTOS_CREIBLE = 500   # "Numero de establecimientos" trae errores de digitación (p. ej. 55268779)


def _txt(v):
    if v is None:
        return ""
    if isinstance(v, float) and v != v:
        return ""
    s = str(v).strip()
    return "" if s.lower() in ("nan", "none", "nat") else s


def _sin_tildes(s):
    return unicodedata.normalize("NFD", s).encode("ascii", "ignore").decode().lower().strip()


def normalizar_documento(v):
    """'900.123.456-7' -> '900123456'; 1234567.0 -> '1234567'; basura -> ''."""
    s = _txt(v)
    if not s:
        return ""
    if re.fullmatch(r"\d+\.0+", s):
        s = s.split(".")[0]
    s = s.split("-")[0]
    d = re.sub(r"\D", "", s)
    return d if 5 <= len(d) <= 15 else ""


def _fecha(v):
    if v is None or (isinstance(v, float) and v != v):
        return None
    t = pd.to_datetime(v, errors="coerce", dayfirst=False)
    if pd.isna(t):
        return None
    d = t.date()
    return d if 1900 < d.year < 2100 else None


def _decimal(v):
    n = pd.to_numeric(v, errors="coerce")
    return None if pd.isna(n) else float(n)


def _int_creible(v):
    n = pd.to_numeric(v, errors="coerce")
    if pd.isna(n) or n != int(n) or not (1 <= n <= MAX_ESTABLECIMIENTOS_CREIBLE):
        return None
    return int(n)


def _id(v):
    s = _txt(v)
    return s[:-2] if s.endswith(".0") else s


def _tramite(v):
    t = _sin_tildes(_txt(v))
    return TRAMITES.get(t, "")


def construir(datos, nombre_municipio, fecha_corte: date):
    """datos: {"est", "rit", "sedes", "dyp", "act"} (DataFrames). Devuelve
    (registros: [dict], actividades: {id_registro: [dict]}, calidad: dict)."""
    est = datos.get("est")
    rit = datos.get("rit")
    sedes = datos.get("sedes")
    dyp = datos.get("dyp")
    act = datos.get("act")
    muni_norm = _sin_tildes(nombre_municipio)
    calidad = {"registros_fuente": 0, "registros_repetidos": 0, "sin_documento": 0, "rit_filas": 0,
               "rit_sin_tramite": 0, "declaraciones_leidas": 0, "declaraciones_reemplazadas": 0,
               "declaraciones_ano_incompleto": 0, "actividades_sin_codigo": 0}

    # ── registro ────────────────────────────────────────────────────────────
    registros = {}
    if est is not None and len(est):
        calidad["registros_fuente"] = len(est)
        e = est.copy()
        e["_id"] = e["Id Establecimiento"].map(_id)
        e = e[e["_id"] != ""]
        if "Fecha de edicion" in e:
            e = e.sort_values("Fecha de edicion", na_position="first", kind="stable")
        antes = len(e)
        e = e.drop_duplicates("_id", keep="last")
        calidad["registros_repetidos"] = antes - len(e)
        for r in e.to_dict("records"):
            doc = normalizar_documento(r.get("Numero de documento")) or normalizar_documento(
                r.get("CedulaNIT del productor"))
            razon = _txt(r.get("Razon Social"))
            persona = f"{_txt(r.get('Primer nombre'))} {_txt(r.get('Primer apellido'))}".strip()
            nombre_est = _txt(r.get("Nombre del establecimiento"))
            posee = _sin_tildes(_txt(r.get("Posee")))
            muni = _txt(r.get("Municipio"))
            registros[r["_id"]] = {
                "id_registro": r["_id"], "documento": doc, "tipo_documento": _txt(r.get("Tipo de documento"))[:30],
                "nombre": (razon or persona or nombre_est)[:200], "nombre_comercial": nombre_est[:200],
                "naturaleza": _txt(r.get("Naturaleza juridica"))[:40],
                "clase_contribuyente": _txt(r.get("Clase de contribuyente"))[:60],
                "posee_establecimiento": "SI" if posee == "si" else ("NO" if posee == "no" else ""),
                "notifica_en_municipio": (_sin_tildes(muni) == muni_norm) if muni else None,
                "establecimientos_declarados": _int_creible(r.get("Numero de establecimientos")),
                "fecha_inicio": _fecha(r.get("Fecha inicio registro")),
                "estado": "SIN_ESTADO", "estado_evidencia": "", "ultimo_tramite": "", "fecha_ultimo_tramite": None,
                "fecha_cancelacion": None, "barrio": "", "sedes": None,
                "ciiu_principal": "", "ciiu_principal_desc": "", "ciiu_origen": "",
                "ano_ingresos": None, "ingresos_totales": None, "ingresos_municipio": None, "declaro_reciente": False,
            }
            if not doc:
                calidad["sin_documento"] += 1

    actividades = {k: {} for k in registros}     # id -> {ciiu: dict}

    # ── RIT: estado, fechas, CIIU ───────────────────────────────────────────
    if rit is not None and len(rit):
        calidad["rit_filas"] = len(rit)
        r = rit.copy()
        r["_id"] = r["id"].map(_id)
        r["_fecha"] = r["fecha"].map(_fecha)
        r["_tramite"] = r["tramite"].map(_tramite) if "tramite" in r else ""
        calidad["rit_sin_tramite"] = int((r["_tramite"] == "").sum())
        cols_ciiu = sorted(c for c in r.columns if c.startswith("ciiu_"))
        r = r.sort_values("_fecha", na_position="first", kind="stable")
        for rid, g in r.groupby("_id", sort=False):
            reg = registros.get(rid)
            if reg is None:
                continue
            con_tramite = g[g["_tramite"] != ""]
            if len(con_tramite):
                ult = con_tramite.iloc[-1]
                reg["ultimo_tramite"] = ult["_tramite"]
                reg["fecha_ultimo_tramite"] = ult["_fecha"]
                fecha_txt = ult["_fecha"].isoformat() if ult["_fecha"] else "sin fecha"
                if ult["_tramite"] == "ANULACION":
                    reg["estado"], reg["estado_evidencia"] = "ANULADO", f"RIT: anulación ({fecha_txt})"
                elif ult["_tramite"] == "CANCELACION":
                    reg["estado"], reg["estado_evidencia"] = "CANCELADO", f"RIT: cancelación ({fecha_txt})"
                    reg["fecha_cancelacion"] = ult["_fecha"]
                else:
                    reg["estado"] = "ACTIVO"
                    reg["estado_evidencia"] = f"RIT: {ult['_tramite'].lower()} ({fecha_txt}) sin cancelación posterior"
            if "fecha_cancelacion" in g:
                fc = [d for d in g["fecha_cancelacion"].map(_fecha) if d]
                if fc and reg["estado"] in ("ACTIVO", "SIN_ESTADO") and max(fc) <= fecha_corte and (
                        reg["fecha_ultimo_tramite"] is None or max(fc) >= reg["fecha_ultimo_tramite"]):
                    reg["estado"], reg["fecha_cancelacion"] = "CANCELADO", max(fc)
                    reg["estado_evidencia"] = f"RIT: fecha de terminación {max(fc).isoformat()}"
            if "fecha_inicio" in g and not reg["fecha_inicio"]:
                fi = [d for d in g["fecha_inicio"].map(_fecha) if d]
                reg["fecha_inicio"] = min(fi) if fi else None
            if "barrio" in g:
                b = [_txt(x) for x in g["barrio"] if _txt(x)]
                reg["barrio"] = b[-1][:120] if b else reg["barrio"]
            # CIIU: del RIT más reciente que tenga alguno
            for _, fila in g.iloc[::-1].iterrows():
                codigos = []
                for c in cols_ciiu:
                    cod, desc = ciiu_mod.separar(fila.get(c))
                    if cod:
                        codigos.append((cod, desc))
                    elif _txt(fila.get(c)):
                        calidad["actividades_sin_codigo"] += 1
                if codigos:
                    for cod, desc in codigos:
                        actividades[rid].setdefault(cod, {"ciiu": cod, "descripcion": desc, "origen": "RIT",
                                                          "principal": False, "ingresos": None, "ano": None})
                    break

    # ── sedes (datos del establecimiento) ───────────────────────────────────
    if sedes is not None and len(sedes):
        s = sedes.copy()
        s["_id"] = s["id"].map(_id)
        s["_dir"] = s["direccion"].map(lambda v: _sin_tildes(_txt(v)))
        s["_canc"] = s["fecha_cancelacion"].map(_fecha) if "fecha_cancelacion" in s else None
        for rid, g in s.groupby("_id", sort=False):
            reg = registros.get(rid)
            if reg is None:
                continue
            vigentes = g[[not (c and c <= fecha_corte) for c in g["_canc"]]] if "_canc" in g else g
            dirs = {d for d in vigentes["_dir"] if d}
            reg["sedes"] = len(dirs) if dirs else (1 if len(vigentes) else 0)
            if not reg["nombre_comercial"]:
                n = [_txt(x) for x in g["nombre"] if _txt(x)]
                reg["nombre_comercial"] = n[-1][:200] if n else ""
            if not reg["barrio"]:
                b = [_txt(x) for x in g["barrio"] if _txt(x)]
                reg["barrio"] = b[-1][:120] if b else ""
            if not reg["fecha_inicio"]:
                fi = [d for d in g["fecha_inicio"].map(_fecha) if d]
                reg["fecha_inicio"] = min(fi) if fi else None

    # ── ICA anual: ingresos y actividades con ingresos ──────────────────────
    if dyp is not None and len(dyp):
        d = dyp.copy()
        d["_id"] = d["id"].map(_id)
        d["_ano"] = pd.to_numeric(d["ano"].astype(str).str.extract(r"(\d{4})")[0], errors="coerce")
        d = d[d["_ano"].notna() & (d["_id"] != "")]
        calidad["declaraciones_leidas"] = len(d)
        d["_fecha"] = d["fecha"].map(_fecha)
        d["_cons"] = pd.to_numeric(d["consecutivo"], errors="coerce")
        recientes = set(d.loc[d["_ano"] >= fecha_corte.year - 2, "_id"])
        incompletas = d["_ano"] >= fecha_corte.year
        calidad["declaraciones_ano_incompleto"] = int(incompletas.sum())
        d = d[~incompletas]
        d = d.sort_values(["_id", "_ano", "_fecha", "_cons"], na_position="first", kind="stable")
        ultima = d.drop_duplicates(["_id", "_ano"], keep="last")
        calidad["declaraciones_reemplazadas"] = len(d) - len(ultima)
        ultima = ultima.drop_duplicates("_id", keep="last")      # último año gravable completo
        act_por_union = {}
        if act is not None and len(act):
            a = act.copy()
            a["_u"] = a["union"].map(_id)
            for u, g in a.groupby("_u", sort=False):
                act_por_union[u] = g
        for rid in recientes:
            if rid in registros:
                registros[rid]["declaro_reciente"] = True
        for fila in ultima.to_dict("records"):
            reg = registros.get(fila["_id"])
            if reg is None:
                continue
            ano = int(fila["_ano"])
            reg["ano_ingresos"] = ano
            reg["ingresos_totales"] = _decimal(fila.get("r8"))
            reg["ingresos_municipio"] = _decimal(fila.get("r10"))
            g = act_por_union.get(_id(fila.get("union")))
            if g is None:
                continue
            for af in g.to_dict("records"):
                cod, desc = ciiu_mod.separar(af.get("ciiu"))
                if not cod:
                    if _txt(af.get("ciiu")):
                        calidad["actividades_sin_codigo"] += 1
                    continue
                ing = _decimal(af.get("ingresos"))
                previa = actividades[fila["_id"]].get(cod)
                if previa and previa["origen"] == "ICA":
                    previa["ingresos"] = (previa["ingresos"] or 0) + (ing or 0)
                    continue
                actividades[fila["_id"]][cod] = {"ciiu": cod, "descripcion": desc or (previa or {}).get(
                    "descripcion", ""), "origen": "ICA", "principal": False, "ingresos": ing, "ano": ano}

    # ── actividad principal ─────────────────────────────────────────────────
    descripciones = {}
    for acts in actividades.values():
        for a in acts.values():
            if a["descripcion"]:
                descripciones.setdefault(a["ciiu"], {}).setdefault(a["descripcion"], 0)
                descripciones[a["ciiu"]][a["descripcion"]] += 1
    desc_oficial = {c: max(v.items(), key=lambda kv: kv[1])[0] for c, v in descripciones.items()}
    salida_act = {}
    for rid, acts in actividades.items():
        lista = list(acts.values())
        for a in lista:
            a["descripcion"] = desc_oficial.get(a["ciiu"], a["descripcion"])
        ica = [a for a in lista if a["origen"] == "ICA"]
        principal = (max(ica, key=lambda a: a["ingresos"] or 0) if ica else (lista[0] if lista else None))
        if principal:
            principal["principal"] = True
            reg = registros[rid]
            reg["ciiu_principal"], reg["ciiu_principal_desc"] = principal["ciiu"], principal["descripcion"]
            reg["ciiu_origen"] = principal["origen"]
        salida_act[rid] = lista
    return list(registros.values()), salida_act, calidad


def disponibilidad(registros):
    """Cobertura de cada variable (para no mostrar indicadores sin datos y para la matriz de calidad)."""
    n = len(registros) or 1

    def pct(f):
        return round(100 * sum(1 for r in registros if f(r)) / n, 1)

    return {
        "registros": len(registros),
        "documento": pct(lambda r: r["documento"]),
        "estado": pct(lambda r: r["estado"] != "SIN_ESTADO"),
        "posee_establecimiento": pct(lambda r: r["posee_establecimiento"]),
        "ciiu": pct(lambda r: r["ciiu_principal"]),
        "ingresos": pct(lambda r: r["ingresos_totales"] is not None),
        "fecha_inicio": pct(lambda r: r["fecha_inicio"]),
        "naturaleza": pct(lambda r: r["naturaleza"]),
        "barrio": pct(lambda r: r["barrio"]),
        "sedes": pct(lambda r: r["sedes"] is not None),
    }
