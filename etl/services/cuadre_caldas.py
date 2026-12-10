"""
Control de cuadre de Declare y Pague (ICA anual) de Caldas.

Para cada radicado compara la suma de los conceptos generados (lo que iría a SAIMYR) contra
lo que la declaración dice que se paga, y explica la diferencia:

- esperado: renglón 40 (total a pagar con pago voluntario); si la declaración da saldo a
  favor (renglón 34 > 0) el esperado es -r34.
- renglones_sin_concepto: renglones con valor que hoy NO generan concepto porque su código
  SAIMYR no está confirmado (22, 26, 29, 30, 32, 36). No se inventan códigos: el radicado queda
  "pendiente de homologación".
- ciiu_pendientes: actividades con impuesto cuyo CIIU no está clasificado (I/C/S) en la tabla
  CIIU del municipio; su valor se conserva aquí para diagnóstico y no se reparte en otro concepto.
- fuente_inconsistente: la propia declaración no cumple
  20+21+22+23-26-27-28-29+30+31-32 = r33-r34 (p. ej. un renglón vacío en la fuente que el
  total sí descuenta).

Nada de esto modifica valores: solo describe. La exportación SAIMYR y los envíos excluyen los
radicados evaluados que no estén cuadrados (ver `bloqueados`).
"""
TOLERANCIA = 1.0  # pesos

CUADRADO = "CUADRADO"
DESCUADRADO = "DESCUADRADO"
PEND_HOMOLOGACION = "PENDIENTE_HOMOLOGACION"
PEND_VALIDACION = "PENDIENTE_VALIDACION"
ERROR = "ERROR"
POR_RESOLVER = (DESCUADRADO, PEND_HOMOLOGACION, PEND_VALIDACION, ERROR)
SIN_EVALUAR = "SIN_EVALUAR"

ESTADOS = {
    CUADRADO: "Cuadrado",
    DESCUADRADO: "Descuadrado",
    PEND_HOMOLOGACION: "Pendiente de homologación",
    PEND_VALIDACION: "Pendiente de validación",
    ERROR: "Error de procesamiento",
    SIN_EVALUAR: "Sin evaluar (reprocesar)",
}

# Renglones del formulario que tienen valor en la declaración pero todavía no generan concepto.
# signo: cómo afectan el total a pagar (+ suma, - resta).
RENGLONES_SIN_CODIGO = {
    "22": ("Pago por unidades comerciales adicionales del sector financiero", +1),
    "26": ("Menos exención o exoneración sobre el impuesto", -1),
    "29": ("Menos anticipo liquidado en el año anterior", -1),
    "30": ("Anticipo del año siguiente", +1),
    "32": ("Menos saldo a favor del periodo anterior", -1),
    "36": ("Descuento por pronto pago", -1),
}

# Renglones que se guardan en datos_extra["renglones"] para diagnóstico.
RENGLONES_GUARDADOS = ("20", "21", "22", "23", "26", "27", "28", "29", "30", "31v",
                       "32", "33", "34", "35", "36", "37", "38", "39", "40")


def col_renglon(columnas, numero):
    """Columna cuyo nombre EMPIEZA por "<numero>." (no una subcadena: "27." no debe casar con
    "127." ni con un texto que lo contenga)."""
    pref = f"{numero}."
    return next((c for c in columnas if str(c).strip().startswith(pref)), None)


def estado_dato(v):
    """Cómo llegó un dato de la fuente, sin asumir que vacío sea cero:
    nulo (None/NaN: NULL en GOBS o celda vacía en Excel), vacio (texto en blanco), cero,
    valor (número distinto de cero) o texto (no numérico)."""
    if v is None:
        return "nulo"
    try:
        if v != v:  # NaN
            return "nulo"
    except Exception:  # noqa: BLE001
        pass
    if isinstance(v, str):
        t = v.strip()
        if not t:
            return "vacio"
        try:
            v = float(t.replace(",", ""))
        except ValueError:
            return "texto"
    try:
        return "cero" if float(v) == 0 else "valor"
    except (TypeError, ValueError):
        return "texto"


def _p(v):
    return f"{v:,.0f}".replace(",", ".")


def _f(v):
    try:
        if v is None:
            return 0.0
        x = float(v)
        return 0.0 if x != x else x  # NaN -> 0
    except (TypeError, ValueError):
        return 0.0


def evaluar(renglones, suma_conceptos, ciiu_pendientes=None, ajuste_r40=0.0, homologados=()):
    """renglones: dict "20".."40" (+ "31v" = valor de la sanción) -> float.
    homologados: renglones que en una simulación sí generan concepto (nunca en producción).
    Devuelve el dict que se guarda en datos_extra["cuadre"]."""
    ciiu_pendientes = ciiu_pendientes or []
    r = {k: _f(renglones.get(k)) for k in RENGLONES_GUARDADOS}

    if renglones.get("40") is None and renglones.get("34") is None:
        esperado = None
    elif r["34"] > 0:
        esperado = -r["34"]
    else:
        esperado = r["40"]

    sin_concepto = {k: r[k] for k in RENGLONES_SIN_CODIGO if r[k] and k not in homologados}

    formula = (r["20"] + r["21"] + r["22"] + r["23"] - r["26"] - r["27"] - r["28"] - r["29"]
               + r["30"] + r["31v"] - r["32"])
    resultado = r["33"] - r["34"]
    inconsistencias = []
    if abs(formula - resultado) > TOLERANCIA:
        inconsistencias.append(f"renglones 20…32 = {_p(formula)}, r33−r34 = {_p(resultado)}")
    # Solo se comparan los totales que la fuente sí trae.
    if all(renglones.get(k) is not None for k in ("35", "38")) and \
            abs(r["35"] - r["36"] + r["37"] - r["38"]) > TOLERANCIA:
        inconsistencias.append(f"r35−r36+r37 = {_p(r['35'] - r['36'] + r['37'])}, r38 = {_p(r['38'])}")
    if all(renglones.get(k) is not None for k in ("38", "40")) and \
            abs(r["38"] + r["39"] - r["40"]) > TOLERANCIA:
        inconsistencias.append(f"r38+r39 = {_p(r['38'] + r['39'])}, r40 = {_p(r['40'])}")
    if r["34"] > 0 and r["40"] > TOLERANCIA:
        inconsistencias.append(f"saldo a favor r34 = {_p(r['34'])} y a la vez r40 = {_p(r['40'])}")
    fuente_inconsistente = bool(inconsistencias)

    procesado = round(float(suma_conceptos), 2)
    diferencia = None if esperado is None else round(procesado - esperado, 2)

    if sin_concepto or ciiu_pendientes:
        estado = PEND_HOMOLOGACION
    elif esperado is None or fuente_inconsistente:
        estado = PEND_VALIDACION
    elif abs(diferencia) > TOLERANCIA:
        estado = DESCUADRADO
    else:
        estado = CUADRADO

    motivos = []
    for k, v in sin_concepto.items():
        motivos.append(f"Renglón {k} ({RENGLONES_SIN_CODIGO[k][0]}) = {_p(v)} sin código SAIMYR confirmado")
    for c in ciiu_pendientes:
        motivos.append(f"CIIU {c['codigo']} sin clasificar: impuesto {_p(c['valor'])} no enviado")
    for i in inconsistencias:
        motivos.append(f"La declaración no cuadra internamente: {i}")
    if esperado is None:
        motivos.append("La fuente no trae renglón 40 ni 34")
    if ajuste_r40:
        motivos.append(f"Se agregó {_p(ajuste_r40)} al ICA para llegar al renglón 40 (regla vigente)")

    return {
        "estado": estado,
        "esperado": esperado,
        "procesado": procesado,
        "diferencia": diferencia,
        "renglones_sin_concepto": sin_concepto,
        "ciiu_pendientes": ciiu_pendientes,
        "fuente_inconsistente": fuente_inconsistente,
        "ajuste_r40": ajuste_r40,
        "motivos": motivos,
    }


def error(mensaje):
    return {"estado": ERROR, "esperado": None, "procesado": None, "diferencia": None,
            "renglones_sin_concepto": {}, "ciiu_pendientes": [], "fuente_inconsistente": False,
            "ajuste_r40": 0.0, "motivos": [str(mensaje)[:300]]}


# ── consultas ────────────────────────────────────────────────────────────────

# Procesos con control de cuadre habilitado: (código de municipio, código de proceso).
# Para habilitarlo en otro municipio se agrega aquí, una vez su procesador guarde
# datos_extra["cuadre"] (ver ProcesadorCaldas._cuadre_declare). El menú y los permisos lo toman de aquí.
HABILITADOS = {("CALDAS", "DECLAREYPAGUE")}


def aplica(proceso):
    return (proceso.municipio.codigo, proceso.codigo) in HABILITADOS


def procesos_habilitados(usuario):
    """Procesos activos con control de cuadre que el usuario puede consultar (aislamiento municipal)."""
    from django.db.models import Q
    from etl.models import Proceso
    from accounts import permisos
    if not usuario.is_authenticated or not (permisos.es_superadmin(usuario) or usuario.municipio_id):
        return Proceso.objects.none()
    filtro = Q()
    for mun, proc in HABILITADOS:
        filtro |= Q(municipio__codigo=mun, codigo=proc)
    qs = Proceso.objects.filter(filtro, activo=True).select_related("municipio").order_by("municipio__orden", "orden")
    if permisos.es_superadmin(usuario):
        return qs if usuario.municipio_id is None else qs.filter(municipio_id=usuario.municipio_id)
    return qs.filter(municipio_id__in=permisos.municipios_ids(usuario))


def estado_de(enc):
    c = (enc.datos_extra or {}).get("cuadre") or {}
    return c.get("estado") or SIN_EVALUAR


def bloqueados(proceso, consecutivos=None):
    """Consecutivos que NO pueden salir en un envío definitivo: evaluados y no cuadrados.
    Los "sin evaluar" (cargados antes de este control) no se bloquean: se señalan en pantalla
    hasta que el próximo reproceso los evalúe."""
    if not aplica(proceso):
        return set()
    from etl.models import EncabezadoCXC
    qs = EncabezadoCXC.objects.filter(proceso=proceso, datos_extra__cuadre__estado__isnull=False)
    if consecutivos is not None:
        qs = qs.filter(consecutivo_cxc__in=list(consecutivos))
    return {c for c, d in qs.values_list("consecutivo_cxc", "datos_extra")
            if ((d or {}).get("cuadre") or {}).get("estado") not in (None, CUADRADO)}


def resumen(proceso):
    """{estado: n} para todo el proceso (incluye SIN_EVALUAR)."""
    from etl.models import EncabezadoCXC
    out = {k: 0 for k in ESTADOS}
    for d in EncabezadoCXC.objects.filter(proceso=proceso).values_list("datos_extra", flat=True):
        out[((d or {}).get("cuadre") or {}).get("estado") or SIN_EVALUAR] += 1
    return out


INFORME_HEADERS = ["radicado", "estado_pago", "estado_cuadre", "esperado", "procesado", "diferencia",
                   "r22", "r26", "r29", "r30", "r32", "r36", "ciiu_pendientes", "valor_ciiu_pendiente",
                   "fuente_inconsistente", "r35", "r40", "motivos"]


def filas_informe(qs):
    """Filas del informe de inconsistencias. Sin nombres ni documentos del contribuyente."""
    filas = []
    for enc in qs:
        extra = enc.datos_extra or {}
        c = extra.get("cuadre") or {}
        rg = extra.get("renglones") or {}
        sc = c.get("renglones_sin_concepto") or {}
        cp = c.get("ciiu_pendientes") or []
        filas.append([
            enc.consecutivo_cxc, enc.estado_pago, ESTADOS.get(c.get("estado") or SIN_EVALUAR),
            c.get("esperado"), c.get("procesado"), c.get("diferencia"),
            *(sc.get(k, 0) for k in ("22", "26", "29", "30", "32", "36")),
            ", ".join(x["codigo"] for x in cp), sum(x["valor"] for x in cp),
            "Sí" if c.get("fuente_inconsistente") else "No",
            rg.get("35"), rg.get("40"), " | ".join(c.get("motivos") or []),
        ])
    return filas

