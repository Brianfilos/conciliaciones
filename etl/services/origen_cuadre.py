"""
Origen de las inconsistencias del control de cuadre (Caldas DYP): quién o qué la produce y
cómo resolverla. Solo lee lo guardado en datos_extra y el catálogo CIIU: no cambia valores.

Regla de evidencia: solo se asigna un origen cuando los datos disponibles lo demuestran.
Si para decidir hace falta la declaración original o la vista GOBS (que CuadraICA no tiene en
local), el origen es «Pendiente de confirmación» y se dicen las hipótesis. Un campo nulo NO se
trata como cero, y nada se atribuye al contribuyente sin ver su declaración.
"""
from etl.services import cuadre_caldas as cc

DECLARACION = "DECLARACION"
FUENTE = "FUENTE"
PARAM_CIIU = "PARAM_CIIU"
HOMOLOGACION = "HOMOLOGACION"
PROCESAMIENTO = "PROCESAMIENTO"
REGLA = "REGLA"
PENDIENTE = "PENDIENTE"

ORIGENES = {
    DECLARACION: "Declaración de origen",
    FUENTE: "Fuente GOBS",
    PARAM_CIIU: "Parametrización CIIU",
    HOMOLOGACION: "Homologación SAIMYR",
    PROCESAMIENTO: "Procesamiento CuadraICA",
    REGLA: "Regla tributaria pendiente",
    PENDIENTE: "Pendiente de confirmación",
}
# Para el origen principal de un radicado con varias causas
# La regla de ajuste a r40 es consecuencia, no causa: si el dato de la declaración no cumple
# su propia fórmula, el origen principal es ese dato (pendiente de confirmar en GOBS).
PRIORIDAD = [PROCESAMIENTO, PARAM_CIIU, HOMOLOGACION, PENDIENTE, FUENTE, DECLARACION, REGLA]

ESTADOS_DATO = {
    "valor": "Diligenciado",
    "cero": "Cero",
    "vacio": "Vacío (texto en blanco)",
    "nulo": "Sin dato (nulo / celda vacía)",
    "texto": "No numérico",
}

DESCRIPCION_RENGLON = {
    "20": "Total impuesto de industria y comercio", "21": "Impuesto de avisos y tableros",
    "22": "Unidades comerciales adicionales sector financiero", "23": "Sobretasa bomberil",
    "26": "Menos exención o exoneración", "27": "Menos retenciones", "28": "Menos autorretenciones",
    "29": "Menos anticipo del año anterior", "30": "Anticipo del año siguiente",
    "31v": "Valor de sanciones", "32": "Menos saldo a favor del periodo anterior",
    "33": "Total saldo a cargo", "34": "Total saldo a favor", "35": "Valor a pagar",
    "36": "Descuento por pronto pago", "37": "Intereses de mora", "38": "Total a pagar",
    "39": "Pago voluntario", "40": "Total a pagar con pago voluntario",
}
# Concepto SAIMYR que recibe cada renglón hoy (caldas.py, ProcesadorCaldas._declare)
HOMOLOGACION_VIGENTE = {
    "20": "ICA por actividad: OCC-0048 (I), OCC-0047 (C), OCC-046 (S)",
    "21": "69", "23": "OCC-051", "27": "OCC-993 (negativo)", "28": "OCC-209 (negativo)",
    "31v": "OCC-04 … OCC-10 según el tipo de sanción", "37": "OCC-23",
    "39": "ICA por actividad, en proporción",
    **{k: "Sin código SAIMYR confirmado" for k in cc.RENGLONES_SIN_CODIGO},
    "33": "Total (no genera concepto)", "34": "Total (no genera concepto)", "35": "Total (no genera concepto)",
    "38": "Total (no genera concepto)", "40": "Total (valor esperado del cuadre)",
}


def pesos(v):
    if v is None:
        return "—"
    return "$ " + f"{float(v):,.0f}".replace(",", ".")


def _causa(origen, etapa, causa, accion, evidencia=(), ciiu=None, campo="", valor=None, clave=""):
    """campo y valor: el dato afectado (para el reporte de errores). clave: tipo de causa estable,
    para agrupar radicados con la misma causa raíz (CLAVES)."""
    return {"origen": origen, "origen_txt": ORIGENES[origen], "etapa": etapa, "causa": causa,
            "accion": accion, "evidencia": list(evidencia), "ciiu": ciiu, "campo": campo, "valor": valor,
            "clave": clave}


# Títulos de las causas raíz que no tienen propuesta (agrupación en Soluciones sugeridas)
CLAVES = {
    "SIN_EVALUAR": "Radicado sin evaluar (cargado antes del control de cuadre)",
    "ERROR": "Error al evaluar el radicado",
    "R33_FALTANTE": "r33 no coincide con los renglones 20 … 32 entregados",
    "R34_Y_R40": "Saldo a favor (r34) y total a pagar (r40) a la vez",
    "R40_R38_R39": "r40 no coincide con r38 + r39",
    "SIN_ESPERADO": "La fuente no trae r40 ni r34",
    "SIN_CAUSA": "Descuadre sin causa conocida",
}


class Catalogo:
    """CIIU del municipio (código → tipo) y, solo como referencia, en qué otros municipios existe."""

    def __init__(self, municipio):
        from muni.models import CIIUMunicipio
        self.municipio = municipio
        self.tipos = dict(CIIUMunicipio.objects.filter(municipio=municipio).values_list("codigo", "tipo"))
        self._otros = {}

    def otros(self, codigo):
        if codigo not in self._otros:
            from muni.models import CIIUMunicipio
            self._otros[codigo] = list(CIIUMunicipio.objects.filter(codigo=codigo)
                                       .exclude(municipio=self.municipio)
                                       .values_list("municipio__nombre", "tipo"))
        return self._otros[codigo]

    def similares(self, codigo):
        return sorted(c for c in self.tipos if c[:3] == codigo[:3] and c != codigo)[:6]


def diagnosticar(extra, catalogo):
    """Lista de causas del radicado (vacía si está cuadrado)."""
    extra = extra or {}
    c = extra.get("cuadre")
    if not c:
        return [_causa(PENDIENTE, "Conciliación", "Radicado cargado antes de que existiera el control de cuadre.",
                       "Reprocesar Declare y Pague para evaluarlo.", clave="SIN_EVALUAR")]
    estado = c.get("estado")
    if estado == cc.CUADRADO:
        return []
    if estado == cc.ERROR:
        return [_causa(PROCESAMIENTO, "Transformación", "CuadraICA no pudo evaluar el radicado.",
                       "Revisión técnica: el detalle del error está en el motivo.", c.get("motivos") or [], clave="ERROR")]

    rg = extra.get("renglones") or {}
    fr = extra.get("fuente_renglones") or {}
    acts = extra.get("actividades") or []
    mun = getattr(catalogo.municipio, "nombre", "el municipio")
    causas = []

    # 1. CIIU sin clasificar
    for p in c.get("ciiu_pendientes") or []:
        cod = p["codigo"]
        lineas = [a for a in acts if a.get("codigo") == cod]
        ev = []
        for a in lineas:
            ev.append(f"La fuente trae «{a.get('fuente') or 'sin texto'}»; impuesto: "
                      f"{ESTADOS_DATO.get(a.get('estado_impuesto'), a.get('estado_impuesto'))} ({pesos(a.get('impuesto'))}).")
            if a.get("ingresos") is not None and a.get("tarifa") is not None:
                ev.append(f"Ingresos gravados {pesos(a['ingresos'])} × tarifa {a['tarifa']:g} por mil = "
                          f"{pesos(a['ingresos'] * a['tarifa'] / 1000)} (referencia).")
        if cod in catalogo.tipos:
            causas.append(_causa(PARAM_CIIU, "Parametrización CIIU",
                                 f"El CIIU {cod} ya está en la codificación de {mun} (tipo {catalogo.tipos[cod] or 'sin tipo'}), "
                                 "pero este radicado se procesó antes de cargarlo.",
                                 "Reprocesar Declare y Pague.", ev, cod, f"CIIU {cod}", p["valor"]))
            continue
        texto = next((a.get("fuente") for a in lineas if a.get("fuente")), "") or ""
        otros = catalogo.otros(cod) if cod.strip("0") else []
        if "-" in texto and texto.split("-", 1)[1].strip() and otros:
            ev.append(f"La codificación CIIU de {mun} en CuadraICA tiene {len(catalogo.tipos)} códigos y no incluye {cod}.")
            sim = catalogo.similares(cod)
            if sim:
                ev.append(f"Códigos parecidos en {mun}: {', '.join(sim)} (solo referencia: no se asume que sean equivalentes).")
            for nombre, tipo in otros:
                ev.append(f"{cod} existe en la codificación de {nombre} como {tipo} (referencia, no se aplica a {mun}).")
            causas.append(_causa(
                PARAM_CIIU, "Parametrización CIIU",
                f"La declaración recibida trae la actividad {cod} con impuesto {pesos(p['valor'])}. El código es válido "
                f"en otras codificaciones municipales, pero no está en la Codificación CIIU de {mun} en CuadraICA: "
                "sin tipo (Industrial, Comercial o Servicios) no se genera el concepto ICA.",
                f"El municipio confirma el tipo del código {cod} y lo carga en Codificación CIIU; después se reprocesa. "
                "CuadraICA no lo clasifica por su cuenta.", ev, cod, f"CIIU {cod}", p["valor"]))
        else:
            ev.append(f"{cod} no está en la codificación de {mun} ni en la de ningún otro municipio cargado en CuadraICA.")
            causas.append(_causa(
                PENDIENTE, "Declaración / Fuente / Parametrización",
                f"La actividad con impuesto {pesos(p['valor'])} llega con el código {cod or 'vacío'}, que no aparece en "
                "ninguna codificación cargada: no hay evidencia de que sea un CIIU válido.",
                f"Confirmar con el municipio si {cod} es un código propio de su codificación (entonces se carga en "
                "Codificación CIIU) y revisar en GOBS la declaración original (puede ser un registro de prueba o un "
                "código mal parametrizado en el formulario).", ev, cod if cod.strip("0") else None,
                f"CIIU {cod}", p["valor"]))

    # 2. Renglones con valor y sin código SAIMYR
    for k, v in (c.get("renglones_sin_concepto") or {}).items():
        causas.append(_causa(
            HOMOLOGACION, "Homologación",
            f"El renglón {k} ({DESCRIPCION_RENGLON.get(k, '')}) viene diligenciado con {pesos(v)}, pero no hay código "
            "SAIMYR validado para él, así que no genera concepto.",
            f"Obtener del municipio / SAIMYR el código del renglón {k} (decisión pendiente 1). Mientras tanto no se envía.",
            [f"Estado en la fuente: {ESTADOS_DATO.get(fr.get(k), fr.get(k) or 'no registrado')}."],
            campo=f"Renglón {k}", valor=v))

    # 3. La declaración no cuadra consigo misma
    if c.get("fuente_inconsistente"):
        r = {k: float(rg.get(k) or 0) for k in cc.RENGLONES_GUARDADOS}
        formula = (r["20"] + r["21"] + r["22"] + r["23"] - r["26"] - r["27"] - r["28"] - r["29"]
                   + r["30"] + r["31v"] - r["32"])
        res = r["33"] - r["34"]
        if abs(formula - res) > cc.TOLERANCIA:
            nulos = [k for k in ("21", "22", "23", "26", "27", "28", "29", "30", "31v", "32")
                     if fr.get(k) in ("nulo", "vacio")]
            falta = formula - res
            ev = [f"Renglones 20…32 suman {pesos(formula)}; r33 − r34 = {pesos(res)}; diferencia {pesos(falta)}.",
                  f"Renglones sin dato en la fuente: {', '.join(nulos) or 'ninguno'} (sin dato no es cero)."]
            causas.append(_causa(
                PENDIENTE, "Declaración / Fuente",
                f"El total r33 descuenta {pesos(falta)} que no aparece en ningún renglón entregado." if falta > 0 else
                f"El total r33 suma {pesos(-falta)} que no aparece en ningún renglón entregado.",
                "Consultar la declaración original en GOBS. Si el formulario tiene el valor (p. ej. en r32), "
                "el dato se perdió en la vista/exportación de GOBS (Fuente GOBS). Si no lo tiene, es de la "
                "declaración (Declaración de origen).", ev, campo="Renglón 33", valor=r["33"], clave="R33_FALTANTE"))
        if rg.get("35") is not None and rg.get("38") is not None and abs(r["35"] - r["36"] + r["37"] - r["38"]) > cc.TOLERANCIA:
            ev = [f"r35 {pesos(r['35'])}, r36 {pesos(r['36'])}, r37 {pesos(r['37'])} "
                  f"({ESTADOS_DATO.get(fr.get('37'), '')}), r38 {pesos(r['38'])}."]
            dif38 = r["38"] - (r["35"] - r["36"] + r["37"])
            causas.append(_causa(
                PENDIENTE, "Declaración / Fuente",
                f"El total a pagar r38 no cumple la fórmula de su propio renglón (35 − 36 + 37): difiere en {pesos(dif38)}.",
                "Consultar la declaración en GOBS: si r37 (intereses) o r31 (sanción) tienen valor allí, el dato se "
                "perdió en la vista de GOBS; si no, el total viene así de la declaración.",
                ev, campo="Renglón 38", valor=r["38"]))
            if c.get("ajuste_r40"):
                causas.append(_causa(
                    REGLA, "Conciliación",
                    f"La regla vigente de ajuste a r40 cargó {pesos(c['ajuste_r40'])} al ICA para cuadrar: es un cuadre "
                    "matemático sin concepto tributario confirmado (H-C8).",
                    "Decidir la regla de ajuste a r40 (decisión pendiente 5). Mientras tanto el radicado no se envía.",
                    [f"Ajuste aplicado: {pesos(c['ajuste_r40'])}."], campo="Renglón 40", valor=c["ajuste_r40"]))
        if rg.get("38") is not None and rg.get("40") is not None and abs(r["38"] + r["39"] - r["40"]) > cc.TOLERANCIA:
            causas.append(_causa(PENDIENTE, "Declaración / Fuente", "r40 no coincide con r38 + r39.",
                                 "Consultar la declaración original en GOBS.",
                                 [f"r38 {pesos(r['38'])}, r39 {pesos(r['39'])}, r40 {pesos(r['40'])}."], clave="R40_R38_R39"))
        if r["34"] > 0 and r["40"] > cc.TOLERANCIA:
            causas.append(_causa(PENDIENTE, "Declaración / Fuente",
                                 "La declaración tiene saldo a favor (r34) y total a pagar (r40) a la vez.",
                                 "Consultar la declaración original en GOBS.",
                                 [f"r34 {pesos(r['34'])}, r40 {pesos(r['40'])}."], clave="R34_Y_R40"))

    if c.get("esperado") is None:
        causas.append(_causa(PENDIENTE, "Fuente",
                             "La fuente no trae ni el renglón 40 ni el 34: no hay contra qué cuadrar.",
                             "Consultar la declaración original en GOBS.",
                             [f"r40: {ESTADOS_DATO.get(fr.get('40'), 'no registrado')}; "
                              f"r34: {ESTADOS_DATO.get(fr.get('34'), 'no registrado')}."], clave="SIN_ESPERADO"))

    if not causas:  # descuadre que ninguna causa conocida explica
        causas.append(_causa(PROCESAMIENTO, "Transformación",
                             f"Los conceptos suman {pesos(c.get('procesado'))} y la declaración {pesos(c.get('esperado'))}; "
                             "ningún renglón ni CIIU pendiente explica la diferencia.",
                             "Revisión técnica del procesamiento: comparar los conceptos generados con los renglones.",
                             c.get("motivos") or [], clave="SIN_CAUSA"))
    return causas


def principal(causas):
    if not causas:
        return None
    return min(causas, key=lambda x: PRIORIDAD.index(x["origen"]))
