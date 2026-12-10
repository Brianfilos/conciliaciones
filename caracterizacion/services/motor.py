"""
Motor de la caracterización empresarial: indicadores, distribuciones, calidad y detalle a partir
de un corte guardado. Una sola fuente de cálculo para el tablero, el explorador y el Excel
(así los números coinciden en las tres partes).

Unidades de análisis (nunca se mezclan):
- registro        = Id Establecimiento de GOBS (registro tributario).
- establecimiento = registro que declara tener establecimiento de comercio en el municipio.
- contribuyente   = documento normalizado (varios registros del mismo documento cuentan una vez).
Los conteos son siempre de unidades DISTINTAS. Una actividad secundaria no crea otra unidad.

Un dato desconocido se devuelve como None («Información no disponible»), nunca como 0.
"""
import re
from collections import Counter, defaultdict
from decimal import Decimal

from django.core.cache import cache
from django.db import models

from caracterizacion import ciiu as ciiu_mod
from caracterizacion import parametros
from caracterizacion.models import (ActividadRegistro, ClasificacionActividad, ClasificacionComercial,
                                    RegistroEmpresarial, ReglaTamano, ValorUVT)

UNIDADES = {"establecimientos": "Establecimientos", "registros": "Registros tributarios",
            "contribuyentes": "Contribuyentes"}
ESTADOS = dict(RegistroEmpresarial.ESTADOS)
TAMANOS = {"MICRO": "Microempresa", "PEQUENA": "Pequeña", "MEDIANA": "Mediana", "GRANDE": "Grande",
           "SIN_INFO": "Sin información suficiente"}
SECTORES = {"MANUFACTURA": "Manufacturero", "COMERCIO": "Comercio", "SERVICIOS": "Servicios"}
COMERCIAL = dict(ClasificacionComercial.CATEGORIAS)
FILTROS = ("estado", "ciiu", "seccion", "naturaleza", "establecimiento", "tamano", "sector", "gastro",
           "comercial", "alcance", "notifica", "ano_inicio", "q", "q_documento")
NO_DISPONIBLE = None
UMBRAL_DISPONIBLE = 1.0     # % mínimo de cobertura para mostrar una variable
TTL_CACHE = 300


# ── parámetros ─────────────────────────────────────────────────────────────

def catalogo_gastro(municipio):
    """{ciiu: fila} con la fila propia del municipio por encima de la general."""
    out = {}
    for c in ClasificacionActividad.objects.filter(grupo="GASTRONOMIA", municipio__isnull=True):
        out[c.ciiu] = c
    for c in ClasificacionActividad.objects.filter(grupo="GASTRONOMIA", municipio=municipio):
        out[c.ciiu] = c
    return out


def reglas_tamano():
    reglas = defaultdict(list)
    for r in ReglaTamano.objects.filter(vigente_hasta__isnull=True).order_by("sector", "limite_inferior"):
        reglas[r.sector].append(r)
    return reglas


def clasificar_tamano(ingresos, ano, sector, reglas, uvt):
    """(tamaño, motivo). Nunca adivina: sin ingresos, sector o UVT -> SIN_INFO con el motivo."""
    if ingresos is None:
        return "SIN_INFO", "sin ingresos declarados (ICA anual)"
    if ingresos <= 0:
        return "SIN_INFO", "ingresos declarados en cero o negativos"
    if not sector:
        return "SIN_INFO", "sin actividad económica para definir el sector"
    valor_uvt = uvt.get(ano)
    if not valor_uvt:
        return "SIN_INFO", f"sin valor UVT para {ano}"
    en_uvt = Decimal(str(ingresos)) / valor_uvt
    for r in reglas.get(sector, []):
        if en_uvt > r.limite_inferior and (r.limite_superior is None or en_uvt <= r.limite_superior):
            return r.tamano, ""
    if en_uvt <= 0:
        return "SIN_INFO", "ingresos no válidos"
    return "SIN_INFO", "sin regla de tamaño vigente para el sector"


# ── carga y enriquecimiento ────────────────────────────────────────────────

CAMPOS = ["id", "id_registro", "documento", "tipo_documento", "nombre", "nombre_comercial", "naturaleza",
          "clase_contribuyente", "posee_establecimiento", "notifica_en_municipio", "estado", "estado_evidencia",
          "ultimo_tramite", "fecha_ultimo_tramite", "fecha_inicio", "fecha_cancelacion", "barrio", "sedes",
          "establecimientos_declarados", "ciiu_principal", "ciiu_principal_desc", "ciiu_origen", "ano_ingresos",
          "ingresos_totales", "ingresos_municipio", "declaro_reciente"]


def _cargar(corte):
    """Filas del corte enriquecidas. En caché por corte: el municipio va implícito en el corte
    (un corte es de un solo municipio), así que dos municipios nunca comparten entrada."""
    from caracterizacion.services.corte import version_reglas
    clave = f"car:filas:{corte.municipio_id}:{corte.id}:{version_reglas()}:{_huella_comercial(corte)}"
    filas = cache.get(clave)
    if filas is not None:
        return filas
    filas = list(RegistroEmpresarial.objects.filter(corte=corte).values(*CAMPOS))
    acts = defaultdict(list)
    for rid, cod, desc, princ in ActividadRegistro.objects.filter(registro__corte=corte).values_list(
            "registro_id", "ciiu", "descripcion", "principal"):
        acts[rid].append((cod, desc, princ))
    gastro = catalogo_gastro(corte.municipio)
    reglas = reglas_tamano()
    uvt = {a: v for a, v in ValorUVT.objects.values_list("ano", "valor")}

    # Tamaño: por CONTRIBUYENTE (documento). Se toma la declaración del último año con ingresos; si un
    # mismo documento tiene varios registros con declaración ese año, la de mayores ingresos (no se suman:
    # serían la misma empresa declarando dos veces).
    mejor = {}
    for f in filas:
        f["actividades"] = acts.get(f["id"], [])
        f["seccion"] = ciiu_mod.seccion(f["ciiu_principal"])
        f["sector"], f["sector_asimilado"] = ciiu_mod.sector_decreto(f["ciiu_principal"])
        f["ingresos_totales"] = float(f["ingresos_totales"]) if f["ingresos_totales"] is not None else None
        f["ingresos_municipio"] = float(f["ingresos_municipio"]) if f["ingresos_municipio"] is not None else None
        g = gastro.get(f["ciiu_principal"])
        f["gastro_principal"] = g.categoria if g and g.incluida and g.estado_validacion != "RECHAZADA" else ""
        f["gastro_cualquiera"] = f["gastro_principal"]
        if not f["gastro_cualquiera"]:
            for cod, _, _ in f["actividades"]:
                g = gastro.get(cod)
                if g and g.incluida and g.estado_validacion != "RECHAZADA":
                    f["gastro_cualquiera"] = g.categoria
                    break
        llave = f["documento"] or f"reg:{f['id_registro']}"
        f["contribuyente"] = llave
        if f["ingresos_totales"] is not None and f["estado"] != "ANULADO":
            actual = mejor.get(llave)
            if actual is None or (f["ano_ingresos"] or 0, f["ingresos_totales"]) > (
                    actual["ano_ingresos"] or 0, actual["ingresos_totales"]):
                mejor[llave] = f
    tam = {}
    for llave, f in mejor.items():
        tam[llave] = clasificar_tamano(f["ingresos_totales"], f["ano_ingresos"], f["sector"], reglas, uvt) + (
            f["sector"], f["ano_ingresos"])
    for f in filas:
        t = tam.get(f["contribuyente"])
        if t:
            f["tamano"], f["tamano_motivo"], f["tamano_sector"], f["tamano_ano"] = t
        else:
            f["tamano"], f["tamano_motivo"], f["tamano_sector"], f["tamano_ano"] = (
                "SIN_INFO", "sin ingresos declarados (ICA anual)", f["sector"], None)

    _marcar_comercial(corte, filas)
    cache.set(clave, filas, TTL_CACHE)
    return filas


def _huella_comercial(corte):
    """Cambia con cualquier propuesta o decisión: la caché nunca muestra estados viejos."""
    qs = ClasificacionComercial.objects.filter(municipio_id=corte.municipio_id)
    u = qs.order_by("-id").values_list("id", flat=True).first()
    por_estado = dict(qs.values_list("estado").annotate(n=models.Count("id")).values_list("estado", "n"))
    return f"{u}-{sorted(por_estado.items())}"


def _marcar_comercial(corte, filas):
    conf = defaultdict(set)      # (doc, id_registro|"") -> categorías confirmadas
    rech = defaultdict(set)      # rechazadas
    pend = defaultdict(set)      # propuestas por un usuario, pendientes de validación
    for doc, rid, cat, est in ClasificacionComercial.objects.filter(municipio_id=corte.municipio_id).values_list(
            "documento", "id_registro", "categoria", "estado"):
        if est == ClasificacionComercial.CONFIRMADA:
            conf[(doc, rid or "")].add(cat)
        elif est == ClasificacionComercial.RECHAZADA:
            rech[(doc, rid or "")].add(cat)
        else:
            pend[(doc, rid or "")].add(cat)
    por_doc = defaultdict(list)
    for f in filas:
        if f["documento"]:
            por_doc[f["documento"]].append(f)
    for f in filas:
        d = f["documento"]
        f["comercial"] = sorted(conf.get((d, ""), set()) | conf.get((d, f["id_registro"]), set())) if d else []
        rechazadas = (rech.get((d, ""), set()) | rech.get((d, f["id_registro"]), set())) if d else set()
        pendientes = (pend.get((d, ""), set()) | pend.get((d, f["id_registro"]), set())) if d else set()
        f["rechazada"] = sorted(rechazadas - set(f["comercial"]))
        f["pendiente"] = sorted(pendientes - set(f["comercial"]) - rechazadas)
        cand = set()
        if d and f["estado"] == "ACTIVO":
            hermanos = [x for x in por_doc[d] if x["estado"] == "ACTIVO" and x["posee_establecimiento"] == "SI"]
            # Las sedes vigentes (vista de establecimientos) priman sobre el número declarado en el RIT,
            # que puede incluir sedes ya canceladas; el declarado solo se usa si la fuente no trae sedes.
            if f["sedes"] is not None:
                n_est = max(len(hermanos), f["sedes"])
            else:
                n_est = max(len(hermanos), f["establecimientos_declarados"] or 0)
            if f["seccion"] in parametros.SECCIONES_CADENA and n_est >= parametros.MIN_ESTABLECIMIENTOS_CADENA:
                cand.add(ClasificacionComercial.CADENA)
            if f["ciiu_principal"] in parametros.CIIU_GRAN_SUPERFICIE and f["tamano"] in parametros.TAMANOS_GRAN_SUPERFICIE:
                cand.add(ClasificacionComercial.GRAN_SUPERFICIE)
            if f["seccion"] == "G" and f["tamano"] == "GRANDE":
                cand.add(ClasificacionComercial.GRAN_FORMATO)
        # Candidata = sugerida por el sistema y aún sin propuesta ni decisión de un usuario
        f["candidato"] = sorted(cand - set(f["comercial"]) - rechazadas - pendientes)


# ── filtros ────────────────────────────────────────────────────────────────

def _ok(f, flt, excluir=()):
    def activo(k):
        return k not in excluir and flt.get(k)
    if activo("estado") and f["estado"] != flt["estado"]:
        return False
    if activo("ciiu"):
        if flt.get("alcance") == "cualquiera":
            if flt["ciiu"] not in {c for c, _, _ in f["actividades"]} | {f["ciiu_principal"]}:
                return False
        elif f["ciiu_principal"] != flt["ciiu"]:
            return False
    if activo("seccion") and (f["seccion"] or "SIN") != flt["seccion"]:
        return False
    if activo("naturaleza") and (f["naturaleza"] or "Sin dato") != flt["naturaleza"]:
        return False
    if activo("establecimiento") and (f["posee_establecimiento"] or "SIN") != flt["establecimiento"]:
        return False
    if activo("tamano") and f["tamano"] != flt["tamano"]:
        return False
    if activo("sector") and (f["tamano_sector"] or "SIN") != flt["sector"]:
        return False
    if activo("gastro"):
        cat = f["gastro_cualquiera"] if flt.get("alcance") == "cualquiera" else f["gastro_principal"]
        if flt["gastro"] == "*" and not cat:
            return False
        if flt["gastro"] != "*" and cat != flt["gastro"]:
            return False
    if activo("comercial"):
        v = flt["comercial"]
        if v == "CANDIDATO":
            if not f["candidato"]:
                return False
        elif v == "PENDIENTE":
            if not f["pendiente"]:
                return False
        elif v == "RECHAZADA":
            if not f["rechazada"]:
                return False
        elif v == "*":
            if not f["comercial"]:
                return False
        elif v not in f["comercial"]:
            return False
    if activo("notifica") and {"SI": True, "NO": False}.get(flt["notifica"]) != f["notifica_en_municipio"]:
        return False
    if activo("ano_inicio") and (str(f["fecha_inicio"].year) if f["fecha_inicio"] else "") != flt["ano_inicio"]:
        return False
    if activo("q"):
        if flt.get("q_documento"):
            texto = f"{f['nombre']} {f['nombre_comercial']} {f['documento']}".lower()
        else:   # sin «sensibles»: solo sobre el nombre enmascarado (no confirma documentos)
            texto = f"{enmascarar_texto(f['nombre'])} {enmascarar_texto(f['nombre_comercial'])}".lower()
        if not all(p in texto for p in flt["q"].lower().split()):
            return False
    return True


def aplicar(filas, flt, excluir=()):
    return [f for f in filas if _ok(f, flt, excluir)]


def llave_unidad(f, unidad):
    """Clave de la unidad de análisis, o None si la fila no es de esa unidad."""
    if f["estado"] == "ANULADO":
        return None
    if unidad == "establecimientos":
        return f["id_registro"] if f["posee_establecimiento"] == "SI" else None
    if unidad == "contribuyentes":
        return f["documento"] or None
    return f["id_registro"]


def contar(filas, unidad, cond=lambda f: True):
    return len({k for f in filas if cond(f) for k in [llave_unidad(f, unidad)] if k})


def distribucion(filas, unidad, clave, etiqueta=None, top=None, total=None):
    """[{clave, etiqueta, n, pct}] con unidades DISTINTAS por categoría. `clave(f)` puede devolver
    una lista (actividades: una unidad aparece en cada actividad suya, sin duplicarse dentro de ella)."""
    grupos = defaultdict(set)
    for f in filas:
        k = llave_unidad(f, unidad)
        if not k:
            continue
        c = clave(f)
        for c1 in (c if isinstance(c, (list, tuple, set)) else [c]):
            grupos[c1].add(k)
    base = total if total is not None else len({llave_unidad(f, unidad) for f in filas} - {None})
    items = sorted(((c, len(s)) for c, s in grupos.items()), key=lambda kv: (-kv[1], str(kv[0])))
    resto = []
    if top and len(items) > top:
        items, resto = items[:top], items[top:]
    out = [{"clave": c, "etiqueta": (etiqueta(c) if etiqueta else str(c)), "n": n,
            "pct": round(100 * n / base, 1) if base else 0} for c, n in items]
    if resto:
        n = len(set().union(*(grupos[c] for c, _ in resto)))
        out.append({"clave": "_OTRAS", "etiqueta": f"Otras {len(resto)} actividades", "n": n,
                    "pct": round(100 * n / base, 1) if base else 0})
    return out


# ── cálculo principal ──────────────────────────────────────────────────────

def calcular(corte, filtros, unidad="establecimientos"):
    unidad = unidad if unidad in UNIDADES else "establecimientos"
    filas = _cargar(corte)
    disp = (corte.resumen or {}).get("disponibilidad", {})

    def hay(var):
        return disp.get(var, 0) >= UMBRAL_DISPONIBLE

    flt = {k: filtros.get(k) for k in FILTROS}
    act = aplicar(filas, flt)
    vivos = [f for f in act if f["estado"] != "ANULADO"]
    activos = [f for f in vivos if f["estado"] == "ACTIVO"]
    alcance_cualquiera = flt.get("alcance") == "cualquiera"
    gcat = (lambda f: f["gastro_cualquiera"]) if alcance_cualquiera else (lambda f: f["gastro_principal"])

    def n_doc(lista):
        return len({f["documento"] for f in lista if f["documento"]})

    kpi = {
        "contribuyentes_registrados": n_doc(vivos),
        "contribuyentes_activos": n_doc(activos) if hay("estado") else NO_DISPONIBLE,
        "registros": len(vivos),
        "registros_activos": len(activos) if hay("estado") else NO_DISPONIBLE,
        "establecimientos": contar(vivos, "establecimientos") if hay("posee_establecimiento") else NO_DISPONIBLE,
        "establecimientos_activos": (contar(activos, "establecimientos")
                                     if hay("posee_establecimiento") and hay("estado") else NO_DISPONIBLE),
        "activos_confirmados": NO_DISPONIBLE,   # GOBS no trae una verificación de funcionamiento
        "con_declaracion_reciente": sum(1 for f in activos if f["declaro_reciente"]) if hay("estado") else NO_DISPONIBLE,
        "gastro_establecimientos": (contar(activos, "establecimientos", lambda f: bool(gcat(f)))
                                    if hay("ciiu") and hay("posee_establecimiento") else NO_DISPONIBLE),
        "gastro_contribuyentes": n_doc([f for f in activos if gcat(f)]) if hay("ciiu") else NO_DISPONIBLE,
        "sin_actividad": sum(1 for f in vivos if not f["ciiu_principal"]),
        "sin_estado": sum(1 for f in vivos if f["estado"] == "SIN_ESTADO"),
        "sin_documento": sum(1 for f in vivos if not f["documento"]),
    }
    for cat in COMERCIAL:
        kpi[f"comercial_{cat.lower()}"] = n_doc([f for f in vivos if cat in f["comercial"]])
    kpi["comercial_total"] = n_doc([f for f in vivos if f["comercial"]])
    # Las candidatas necesitan estado y actividad: sin esas variables el sistema no puede sugerir nada
    kpi["comercial_candidatos"] = (n_doc([f for f in vivos if f["candidato"]])
                                   if hay("estado") and hay("ciiu") else NO_DISPONIBLE)
    kpi["comercial_pendientes"] = n_doc([f for f in vivos if f["pendiente"]])
    kpi["comercial_rechazadas"] = n_doc([f for f in vivos if f["rechazada"]])
    # Sin información suficiente: comercio o servicios de comida activos cuyo tamaño no se puede estimar
    # (sin ingresos o sin actividad); no se pueden evaluar como gran superficie ni gran formato.
    kpi["comercial_sin_info"] = n_doc([f for f in activos if f["seccion"] in parametros.SECCIONES_CADENA
                                       and f["tamano"] == "SIN_INFO"]) if hay("ciiu") and hay("ingresos") else NO_DISPONIBLE
    contrib_activos = _por_contribuyente(activos)
    for t in TAMANOS:
        kpi[f"tamano_{t.lower()}"] = (sum(1 for f in contrib_activos if f["tamano"] == t)
                                      if hay("ingresos") else NO_DISPONIBLE)

    base_u = lambda excl: [f for f in aplicar(filas, flt, excl) if f["estado"] != "ANULADO"]  # noqa: E731

    descs = descripciones_ciiu(filas)

    def etq_ciiu(c):
        return ciiu_etiqueta(descs, c)

    actividad_clave = ((lambda f: sorted({c for c, _, _ in f["actividades"]} | ({f["ciiu_principal"]} if f["ciiu_principal"] else set())) or ["SIN"])
                       if alcance_cualquiera else (lambda f: f["ciiu_principal"] or "SIN"))
    b_act = base_u(("ciiu",))
    dist = {
        "actividad": distribucion(b_act, unidad, actividad_clave, etq_ciiu, top=10) if hay("ciiu") else [],
        "actividad_completa": distribucion(b_act, unidad, actividad_clave, etq_ciiu) if hay("ciiu") else [],
        "seccion": distribucion(base_u(("seccion",)), unidad, lambda f: f["seccion"] or "SIN",
                                lambda c: ciiu_mod.NOMBRES_SECCION.get(c, "Sin actividad")) if hay("ciiu") else [],
        "estado": distribucion(base_u(("estado",)), unidad, lambda f: f["estado"], lambda c: ESTADOS.get(c, c)),
        "naturaleza": distribucion(base_u(("naturaleza",)), unidad, lambda f: f["naturaleza"] or "Sin dato"),
        "gastro": (distribucion([f for f in base_u(("gastro",)) if gcat(f)], unidad, gcat)
                   if hay("ciiu") else []),
        "tamano": (distribucion(_por_contribuyente([f for f in base_u(("tamano",)) if f["estado"] == "ACTIVO"]),
                                "contribuyentes", lambda f: f["tamano"], lambda c: TAMANOS.get(c, c))
                   if hay("ingresos") else []),
        "inicio": _serie_inicio(base_u(("ano_inicio",)), unidad) if hay("fecha_inicio") else [],
    }
    for d in dist["tamano"]:
        d["orden"] = list(TAMANOS).index(d["clave"])
    dist["tamano"].sort(key=lambda d: d["orden"])
    dist["tamano_sector"] = _cruce_tamano_sector(activos) if hay("ingresos") else None
    dist["comercial"] = _comercial(vivos)
    return {
        "corte": {"id": corte.id, "fecha_corte": corte.fecha_corte.isoformat(),
                  "datos_al": corte.datos_al.isoformat() if corte.datos_al else None,
                  "creado": corte.creado.isoformat(), "fuente": corte.fuente, "version": corte.version_reglas},
        "unidad": unidad, "unidades": UNIDADES, "filtros": flt, "kpi": kpi, "dist": dist,
        "disponibilidad": disp, "opciones": _opciones(filas, disp),
        "calidad": calidad(corte, filas),
        # Gastronomía preliminar mientras alguna fila incluida del catálogo no esté VALIDADA
        "gastro_preliminar": any(c.incluida and c.estado_validacion != ClasificacionActividad.VALIDADA
                                 for c in catalogo_gastro(corte.municipio).values()),
    }


def _por_contribuyente(filas):
    """Una fila por documento (la primera); sin documento no hay contribuyente identificable."""
    vistos, out = set(), []
    for f in filas:
        d = f["documento"]
        if d and d not in vistos:
            vistos.add(d)
            out.append(f)
    return out


def _serie_inicio(filas, unidad, anos=15):
    por = defaultdict(set)
    for f in filas:
        k = llave_unidad(f, unidad)
        if k and f["fecha_inicio"]:
            por[f["fecha_inicio"].year].add(k)
    if not por:
        return []
    ultimo = max(por)
    return [{"clave": str(a), "etiqueta": str(a), "n": len(por.get(a, ()))} for a in range(ultimo - anos + 1, ultimo + 1)]


def _cruce_tamano_sector(activos):
    celdas = Counter()
    for f in _por_contribuyente(activos):
        celdas[(f["tamano"], f["tamano_sector"] or "SIN")] += 1
    sectores = [s for s in list(SECTORES) + ["SIN"] if any(k[1] == s for k in celdas)]
    return {"filas": list(TAMANOS), "etiquetas_filas": [TAMANOS[t] for t in TAMANOS], "cols": sectores,
            "etiquetas_cols": [SECTORES.get(s, "Sin actividad") for s in sectores],
            "celdas": [[celdas[(t, s)] for s in sectores] for t in TAMANOS]}


def _comercial(vivos):
    out = []
    for cat, nombre in COMERCIAL.items():
        out.append({"clave": cat, "etiqueta": nombre,
                    "confirmadas_empresas": len({f["documento"] for f in vivos if cat in f["comercial"] and f["documento"]}),
                    "confirmados_establecimientos": len({f["id_registro"] for f in vivos if cat in f["comercial"]
                                                         and f["posee_establecimiento"] == "SI"}),
                    "candidatos_empresas": len({f["documento"] for f in vivos if cat in f["candidato"] and f["documento"]}),
                    "pendientes_empresas": len({f["documento"] for f in vivos if cat in f["pendiente"] and f["documento"]}),
                    "rechazadas_empresas": len({f["documento"] for f in vivos if cat in f["rechazada"] and f["documento"]})})
    return out


def descripciones_ciiu(filas):
    out = {}
    for f in filas:
        if f["ciiu_principal"] and f["ciiu_principal_desc"]:
            out.setdefault(f["ciiu_principal"], f["ciiu_principal_desc"])
        for c, d, _ in f["actividades"]:
            if d:
                out.setdefault(c, d)
    return out


def ciiu_etiqueta(descs, codigo):
    if codigo in ("SIN", None, ""):
        return "Sin actividad registrada"
    if codigo == "_OTRAS":
        return "Otras actividades"
    d = descs.get(codigo)
    return f"{codigo} · {d}" if d else codigo


def _opciones(filas, disp):
    """Valores reales para los filtros (no se muestran filtros sin datos detrás)."""
    def presentes(f):
        return sorted({x for x in map(f, filas) if x})
    return {
        "estado": [(k, ESTADOS[k]) for k in ESTADOS if any(x["estado"] == k for x in filas)],
        "seccion": [(s, ciiu_mod.NOMBRES_SECCION[s]) for s in presentes(lambda x: x["seccion"])],
        "naturaleza": presentes(lambda x: x["naturaleza"]),
        "establecimiento": [("SI", "Con establecimiento"), ("NO", "Sin establecimiento"), ("SIN", "Sin dato")]
        if disp.get("posee_establecimiento", 0) >= UMBRAL_DISPONIBLE else [],
        "gastro": presentes(lambda x: x["gastro_cualquiera"]),
        "tamano": [(k, v) for k, v in TAMANOS.items()] if disp.get("ingresos", 0) >= UMBRAL_DISPONIBLE else [],
        "sector": [(k, v) for k, v in SECTORES.items()] if disp.get("ingresos", 0) >= UMBRAL_DISPONIBLE else [],
        "comercial": [(k, v) for k, v in COMERCIAL.items()],
        "notifica": [("SI", "En el municipio"), ("NO", "Fuera del municipio")],
    }


def calidad(corte, filas):
    r = (corte.resumen or {}).get("calidad", {})
    por_doc = Counter(f["documento"] for f in filas if f["documento"])
    vivos = [f for f in filas if f["estado"] != "ANULADO"]
    n = len(filas) or 1
    items = [
        ("Registros leídos de GOBS", r.get("registros_fuente")),
        ("Registros procesados (únicos por Id)", len(filas)),
        ("Registros repetidos en la fuente (se conservó la última edición)", r.get("registros_repetidos")),
        ("Registros anulados (excluidos de todos los conteos)", sum(1 for f in filas if f["estado"] == "ANULADO")),
        ("Documentos con más de un registro (no se cuentan dos veces como contribuyente)",
         sum(1 for v in por_doc.values() if v > 1)),
        ("Registros sin documento identificable", sum(1 for f in vivos if not f["documento"])),
        ("Registros sin actividad económica", sum(1 for f in vivos if not f["ciiu_principal"])),
        ("Registros sin estado informado (sin trámite en el RIT)", sum(1 for f in vivos if f["estado"] == "SIN_ESTADO")),
        ("Registros sin dato de establecimiento de comercio", sum(1 for f in vivos if not f["posee_establecimiento"])),
        ("Contribuyentes activos sin ingresos suficientes para tamaño",
         sum(1 for f in _por_contribuyente([x for x in vivos if x["estado"] == "ACTIVO"]) if f["tamano"] == "SIN_INFO")),
        ("Declaraciones ICA leídas", r.get("declaraciones_leidas")),
        ("Declaraciones reemplazadas por una corrección o presentación posterior", r.get("declaraciones_reemplazadas")),
        ("Declaraciones del año en curso (año incompleto, no usadas para tamaño)", r.get("declaraciones_ano_incompleto")),
        ("Actividades con texto pero sin código CIIU válido", r.get("actividades_sin_codigo")),
        ("Posibles grandes superficies o cadenas pendientes de validación",
         len({f["documento"] for f in vivos if f["candidato"] and f["documento"]})),
    ]
    return {"items": [{"nombre": a, "valor": b} for a, b in items],
            "cobertura": {k: v for k, v in ((corte.resumen or {}).get("disponibilidad") or {}).items()},
            "total": n}


# ── detalle (explorador) ───────────────────────────────────────────────────

COLUMNAS = [
    ("id_registro", "Id registro GOBS", False), ("documento", "Documento", True), ("nombre", "Nombre o razón social", False),
    ("nombre_comercial", "Nombre comercial", False), ("naturaleza", "Naturaleza jurídica", False),
    ("clase_contribuyente", "Clase de contribuyente", False), ("posee_establecimiento", "Establecimiento de comercio", False),
    ("estado", "Estado", False), ("estado_evidencia", "Evidencia del estado", False),
    ("fecha_inicio", "Inicio de actividad", False), ("fecha_cancelacion", "Cancelación", False),
    ("ciiu_principal", "CIIU principal", False), ("ciiu_principal_desc", "Actividad principal", False),
    ("ciiu_origen", "Origen de la actividad", False), ("secundarias", "Actividades secundarias", False),
    ("seccion_nombre", "Sector económico (CIIU)", False), ("gastro", "Categoría gastronómica", False),
    ("comercial_txt", "Clasificación comercial confirmada", False), ("candidato_txt", "Candidata (sugerida por el sistema)", False),
    ("pendiente_txt", "Propuesta pendiente de validación", False),
    ("tamano_txt", "Segmento estimado según ICA (no oficial)", False), ("tamano_motivo", "Motivo sin tamaño", False),
    ("ano_ingresos", "Año gravable de ingresos", False), ("ingresos_totales", "Ingresos totales (renglón 8)", True),
    ("ingresos_municipio", "Ingresos en el municipio (renglón 10)", True), ("barrio", "Barrio o sector", True),
    ("sedes", "Sedes vigentes", False),
]
COLUMNAS_SENSIBLES = {c for c, _, s in COLUMNAS if s}


def enmascarar_documento(doc):
    return ("***" + doc[-4:]) if doc and len(doc) > 4 else ("***" if doc else "")


_NUMERO_LARGO = re.compile(r"\d(?:[\d.\- ]*\d){5,}")


def enmascarar_texto(texto):
    """En GOBS hay nombres con el NIT o la cédula escritos dentro: sin «sensibles», toda secuencia de
    6 o más dígitos (con puntos, guiones o espacios) se reemplaza por ***1234."""
    if not texto:
        return texto
    return _NUMERO_LARGO.sub(lambda m: enmascarar_documento(re.sub(r"\D", "", m.group())), str(texto))


def fila_detalle(f, sensibles):
    out = {
        "id_registro": f["id_registro"], "documento": f["documento"] if sensibles else enmascarar_documento(f["documento"]),
        "nombre": f["nombre"] if sensibles else enmascarar_texto(f["nombre"]),
        "nombre_comercial": f["nombre_comercial"] if sensibles else enmascarar_texto(f["nombre_comercial"]),
        "naturaleza": f["naturaleza"],
        "clase_contribuyente": f["clase_contribuyente"],
        "posee_establecimiento": {"SI": "Sí", "NO": "No"}.get(f["posee_establecimiento"], "Sin dato"),
        "estado": ESTADOS.get(f["estado"], f["estado"]), "estado_evidencia": f["estado_evidencia"],
        "fecha_inicio": f["fecha_inicio"], "fecha_cancelacion": f["fecha_cancelacion"],
        "ciiu_principal": f["ciiu_principal"], "ciiu_principal_desc": f["ciiu_principal_desc"],
        "ciiu_origen": {"ICA": "Declaración ICA", "RIT": "RIT"}.get(f["ciiu_origen"], ""),
        "secundarias": ", ".join(sorted({c for c, _, p in f["actividades"] if not p and c != f["ciiu_principal"]})),
        "seccion_nombre": ciiu_mod.NOMBRES_SECCION.get(f["seccion"], "") if f["seccion"] else "",
        "gastro": f["gastro_cualquiera"],
        "comercial_txt": ", ".join(COMERCIAL[c] for c in f["comercial"]),
        "candidato_txt": ", ".join(COMERCIAL[c] for c in f["candidato"]),
        "pendiente_txt": ", ".join(COMERCIAL[c] for c in f["pendiente"]),
        "tamano_txt": TAMANOS.get(f["tamano"], ""), "tamano_motivo": f["tamano_motivo"],
        "ano_ingresos": f["ano_ingresos"],
        "ingresos_totales": f["ingresos_totales"] if sensibles else None,
        "ingresos_municipio": f["ingresos_municipio"] if sensibles else None,
        "barrio": f["barrio"] if sensibles else "", "sedes": f["sedes"],
    }
    return out


def detalle(corte, filtros, sensibles, orden="nombre", pagina=1, por_pagina=50):
    filas = aplicar(_cargar(corte), {k: filtros.get(k) for k in FILTROS})
    filas = [f for f in filas if f["estado"] != "ANULADO"]
    desc = orden.startswith("-")
    campo = orden.lstrip("-")
    if campo not in {c for c, _, _ in COLUMNAS} or (campo in COLUMNAS_SENSIBLES and not sensibles):
        campo = "nombre"
    filas.sort(key=lambda f: (f.get(campo) is None, f.get(campo) if f.get(campo) is not None else ""), reverse=desc)
    total = len(filas)
    pagina = max(1, pagina)
    trozo = filas[(pagina - 1) * por_pagina: pagina * por_pagina]
    cols = [(c, n) for c, n, s in COLUMNAS if sensibles or not s or c == "documento"]
    return {"total": total, "pagina": pagina, "paginas": max(1, -(-total // por_pagina)),
            "columnas": cols, "filas": [fila_detalle(f, sensibles) for f in trozo]}


def filas_filtradas(corte, filtros):
    return [f for f in aplicar(_cargar(corte), {k: filtros.get(k) for k in FILTROS}) if f["estado"] != "ANULADO"]
