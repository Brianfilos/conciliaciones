"""
Homologación comparativa y simulación de correcciones para Declare y Pague de Caldas.

- PROPUESTAS: soluciones candidatas con su evidencia (catálogos y procesadores de los otros
  municipios) y su nivel de confianza. Ninguna se aplica sola: son sugerencias.
- simular(): corre el procesador real de Caldas (ProcesadorCaldas) en memoria, con la
  clasificación CIIU o el concepto hipotético de la propuesta, y compara el control de cuadre
  antes y después. No escribe en la base, no cambia la parametrización y no genera archivos
  SAIMYR. Los conceptos simulados de renglones usan códigos "SIM-R<renglón>": no existen en SAIMYR.

Una simulación que cuadra no confirma una regla tributaria: solo dice qué pasaría si el
municipio la confirmara.
"""
import logging

import pandas as pd

from etl.services import cuadre_caldas as cc

logger = logging.getLogger("auditoria")

CONFIRMADA = "CONFIRMADA"
CANDIDATA = "CANDIDATA_ALTA"
PENDIENTE = "PENDIENTE_VALIDACION"
SIN_EQUIVALENCIA = "SIN_EQUIVALENCIA"
CONFIANZA = {
    CONFIRMADA: "Confirmada",
    CANDIDATA: "Candidata con alta confianza",
    PENDIENTE: "Pendiente de validación",
    SIN_EQUIVALENCIA: "Sin equivalencia",
}

# ── propuestas ────────────────────────────────────────────────────────────────
# tipo "ciiu": sim = {"ciiu": {codigo: tipo}}; tipo "renglon": sim = {"renglones": {k: cfg}}
PROPUESTAS = [
    {
        "id": "CIIU-7110", "tipo": "ciiu", "codigo": "7110", "confianza": CANDIDATA,
        "titulo": "CIIU 7110 como Servicios",
        "sugerencia": "Clasificar 7110 como SERVICIOS en la Codificación CIIU de Caldas (concepto OCC-046).",
        "sim": {"ciiu": {"7110": "SERVICIOS"}},
        "evidencia": [
            "Caldas tiene las subclases 7111 y 7112 (arquitectura e ingeniería), ambas SERVICIOS con tarifa 10 ‰.",
            "Todas las actividades 7110 declaradas en Caldas usan tarifa 10 ‰, la misma de 7111 y 7112.",
            "Copacabana tiene 7110 como SERVICIOS con la misma descripción.",
            "La descripción declarada es la de la clase CIIU 7110 (actividades de arquitectura e ingeniería).",
        ],
        "validaciones": [
            "Confirmar con Hacienda de Caldas que 7110 se admite en su codificación o que debe declararse como 7111/7112.",
            "Confirmar la tarifa en el acuerdo municipal (no se copia de otro municipio).",
        ],
        "riesgos": "Si Caldas exige declarar 7111 o 7112, la corrección es del formulario de GOBS, no de la codificación.",
    },
    {
        "id": "CIIU-0003", "tipo": "ciiu", "codigo": "0003", "confianza": PENDIENTE,
        "titulo": "CIIU 0003 como Servicios",
        "sugerencia": "Evaluar 0003 («otras actividades de servicios no especificadas») como SERVICIOS.",
        "sim": {"ciiu": {"0003": "SERVICIOS"}},
        "evidencia": ["Envigado tiene 0003 «Otras Actividades de Servicios no especificadas» como SERVICIOS.",
                      "No existe en Caldas, La Estrella ni Copacabana."],
        "validaciones": ["Confirmar con Caldas si admite códigos 000x propios y su tarifa."],
        "riesgos": "Código genérico: puede ocultar una actividad que sí tiene código CIIU específico.",
    },
    {
        "id": "CIIU-0002", "tipo": "ciiu", "codigo": "0002", "confianza": PENDIENTE,
        "titulo": "CIIU 0002 como Comercial",
        "sugerencia": "Evaluar 0002 («otras actividades comerciales no especificadas») como COMERCIAL.",
        "sim": {"ciiu": {"0002": "COMERCIAL"}},
        "evidencia": ["Solo la descripción del propio formulario dice «comerciales».",
                      "No existe en ninguna codificación cargada.",
                      "El único radicado con 0002 tiene marcas de registro de prueba en GOBS."],
        "validaciones": ["Confirmar en GOBS si es un registro de prueba antes de parametrizar nada."],
        "riesgos": "Parametrizar un código creado para pruebas.",
    },
    {
        "id": "CIIU-0001", "tipo": "ciiu", "codigo": "0001", "confianza": SIN_EQUIVALENCIA,
        "titulo": "CIIU 0001", "sugerencia": "Sin propuesta: no hay descripción ni equivalencia en ningún municipio.",
        "sim": None, "evidencia": ["No está en ninguna codificación cargada."],
        "validaciones": ["Consultar la declaración en GOBS."], "riesgos": "",
    },
    {
        "id": "R29", "tipo": "renglon", "renglon": "29", "confianza": CANDIDATA,
        "titulo": "Renglón 29 · anticipo del año anterior (−)",
        "sugerencia": "Crear en Caldas tres conceptos de anticipo del año anterior (I/C/S), negativos, repartidos en "
                      "proporción al ICA de cada tipo, como en Copacabana y La Estrella.",
        "sim": {"renglones": {"29": {"signo": -1, "reparto": True}}},
        "evidencia": [
            "Copacabana: 10137 (I), 10136ANT (C), 10138 (S) «ANTICIPO AÑO ANTERIOR ICA», signo −, reparto por tipo (copacabana.py).",
            "La Estrella: HDA835 (I), HDA836 (C), HDA837 (S) «ANTICIPO», signo −, reparto por tipo (estrella.py).",
            "Caldas: la hoja «Homologacion Cptos» de CONCEPTOS.xlsx no tiene concepto para el renglón 29.",
        ],
        "validaciones": ["Caldas / SAIMYR deben crear o informar los códigos: no se reutilizan códigos de otros municipios."],
        "riesgos": "Ninguno conocido en el tratamiento. Falta solo el código.",
    },
    {
        "id": "R26", "tipo": "renglon", "renglon": "26", "confianza": PENDIENTE,
        "titulo": "Renglón 26 · exención o exoneración (−)",
        "sugerencia": "Conceptos de exoneración I/C/S negativos, repartidos por tipo, como en Copacabana.",
        "sim": {"renglones": {"26": {"signo": -1, "reparto": True}}},
        "evidencia": ["Copacabana: 10166/10167/10168 «EXONERACION ICA», signo −, reparto por tipo.",
                      "La Estrella no tiene concepto de exoneración.", "Caldas no tiene concepto."],
        "validaciones": ["Confirmar el tratamiento con Caldas: la exoneración depende de su acuerdo municipal."],
        "riesgos": "Un solo municipio de referencia.",
    },
    {
        "id": "R32", "tipo": "renglon", "renglon": "32", "confianza": SIN_EQUIVALENCIA,
        "titulo": "Renglón 32 · saldo a favor del periodo anterior (−)",
        "sugerencia": "Sin código equivalente en ningún municipio. Se simula un concepto negativo único solo para medir el efecto.",
        "sim": {"renglones": {"32": {"signo": -1, "reparto": False}}},
        "evidencia": [
            "Copacabana y La Estrella no tienen concepto: su ajuste de cierre mueve este valor al ICA (cuadre artificial).",
            "Caldas tiene OCC-209 «practicada en exceso o saldo a favor» solo en Autorretención: es otro formulario y otra naturaleza.",
        ],
        "validaciones": ["Caldas / SAIMYR deben definir el concepto del saldo a favor de la declaración anual."],
        "riesgos": "Usar OCC-209 o cargarlo al ICA mezclaría naturalezas tributarias.",
    },
    {
        "id": "R30", "tipo": "renglon", "renglon": "30", "confianza": SIN_EQUIVALENCIA,
        "titulo": "Renglón 30 · anticipo del año siguiente (+)",
        "sugerencia": "Sin código equivalente. Se simula un concepto positivo repartido por tipo solo para medir el efecto.",
        "sim": {"renglones": {"30": {"signo": 1, "reparto": True}}},
        "evidencia": ["Ningún municipio tiene concepto de anticipo del año siguiente; Copacabana y La Estrella lo absorben en el cierre."],
        "validaciones": ["Caldas / SAIMYR deben definir el concepto."],
        "riesgos": "Cargarlo al ICA del año declarado mezcla vigencias.",
    },
    {
        "id": "R36", "tipo": "renglon", "renglon": "36", "confianza": SIN_EQUIVALENCIA,
        "titulo": "Renglón 36 · descuento por pronto pago (−)",
        "sugerencia": "Sin código equivalente. Se simula un concepto negativo repartido por tipo.",
        "sim": {"renglones": {"36": {"signo": -1, "reparto": True}}},
        "evidencia": ["Ningún municipio tiene concepto de descuento por pronto pago."],
        "validaciones": ["Caldas / SAIMYR deben definir el concepto."], "riesgos": "",
    },
    {
        "id": "R22", "tipo": "renglon", "renglon": "22", "confianza": SIN_EQUIVALENCIA,
        "titulo": "Renglón 22 · unidades comerciales adicionales del sector financiero (+)",
        "sugerencia": "Sin código equivalente. Se simula un concepto positivo único.",
        "sim": {"renglones": {"22": {"signo": 1, "reparto": False}}},
        "evidencia": ["Ningún municipio tiene concepto para este renglón."],
        "validaciones": ["Caldas / SAIMYR deben definir el concepto."], "riesgos": "",
    },
    {
        "id": "HC8", "tipo": "dato", "confianza": SIN_EQUIVALENCIA,
        "titulo": "r38 que no cumple 35 − 36 + 37 (H-C8)",
        "sugerencia": "Sin solución en las fuentes disponibles: comparar con la declaración original en GOBS.",
        "sim": None,
        "evidencia": [
            "En la carga local de 997 declaraciones, 90 tienen r38 mayor que r35 − r36 + r37.",
            "No lo explican los intereses: solo 14 pagaron después del vencimiento y la tasa implícita es errática.",
            "No lo explica la sanción: 89 de 90 no declaran sanción.",
            "Copacabana y La Estrella tienen la misma situación cubierta por su ajuste de cierre (cuadre artificial).",
        ],
        "validaciones": ["Consultar en GOBS r37, r31 y el pago de una muestra de radicados."],
        "riesgos": "La regla vigente carga la diferencia al ICA: cuadra, pero no es un concepto confirmado.",
    },
]
POR_ID = {p["id"]: p for p in PROPUESTAS}


def propuesta_para(causa):
    """Propuesta que aplica a una causa de origen_cuadre (por CIIU o por renglón)."""
    if causa.get("ciiu"):
        return POR_ID.get(f"CIIU-{causa['ciiu']}")
    campo = causa.get("campo") or ""
    if campo.startswith("Renglón "):
        k = campo.split(" ", 1)[1]
        if k in ("38", "40"):
            return POR_ID["HC8"]
        return POR_ID.get(f"R{k}")
    return None


# ── fuente ────────────────────────────────────────────────────────────────────
def fuente(proceso):
    """Insumos de la carga más reciente que todavía están en disco: {campo: ruta}. GOBS no se
    consulta aquí (la simulación no abre conexiones)."""
    from etl.models import InsumoEjecucion
    ie = (InsumoEjecucion.objects.filter(ejecucion__proceso=proceso, ejecucion__estado="COMPLETADO")
          .select_related("insumo_def", "ejecucion").order_by("-ejecucion_id"))
    archivos, ej = {}, None
    for x in ie:
        if ej is None:
            ej = x.ejecucion
        if x.ejecucion_id != ej.id:
            break
        try:
            if x.archivo and x.archivo.storage.exists(x.archivo.name):
                archivos[x.insumo_def.nombre_campo] = x.archivo.path
        except Exception:  # noqa: BLE001
            pass
    if {"declaraciones", "actividades"} <= set(archivos):
        return {"ejecucion": ej, "archivos": archivos}
    return None


def _leer(archivos):
    return {k: (v.copy() if isinstance(v, pd.DataFrame) else pd.read_excel(v)) for k, v in archivos.items()}


def _filtrar(datos, consecutivos):
    out = {}
    for k, df in datos.items():
        col = next((c for c in df.columns if "Consecutivo" in str(c)), None)
        out[k] = df[df[col].apply(lambda v: _cons(v) in consecutivos)] if col else df
    return out


def _cons(v):
    try:
        return str(int(float(v)))
    except (TypeError, ValueError):
        return ""


def correr(proceso, datos, sim=None):
    """{consecutivo: {"cuadre": …, "conceptos": {código: valor}}} con el procesador real, en memoria."""
    from etl.services.caldas import ProcesadorCaldas
    enc, det = ProcesadorCaldas("DECLAREYPAGUE", {k: v.copy() for k, v in datos.items()}, proceso.municipio,
                                simulacion=sim).procesar()
    conceptos = {}
    if not det.empty:
        for (c, cod), v in det.groupby(["consecutivo_cxc", "codigo_concepto"])["valor_total"].sum().items():
            conceptos.setdefault(str(c), {})[cod] = round(float(v), 2)
    return {str(r["consecutivo_cxc"]): {"cuadre": (r["datos_extra"] or {}).get("cuadre") or {},
                                        "conceptos": conceptos.get(str(r["consecutivo_cxc"]), {})}
            for _, r in enc.iterrows()}


def _aplica(p, cuadre):
    if p["tipo"] == "ciiu":
        return any(x["codigo"] == p["codigo"] for x in cuadre.get("ciiu_pendientes") or [])
    if p["tipo"] == "renglon":
        return p["renglon"] in (cuadre.get("renglones_sin_concepto") or {})
    return False


def comparar(p, base, sim):
    """Métricas de una propuesta sobre los radicados a los que aplica."""
    filas = []
    for consec, b in base.items():
        if not _aplica(p, b["cuadre"]):
            continue
        s = sim.get(consec) or {}
        sc = s.get("cuadre") or {}
        bc = b["cuadre"]
        nuevos = {k: v for k, v in (s.get("conceptos") or {}).items() if k not in (b.get("conceptos") or {})
                  or abs(v - b["conceptos"].get(k, 0)) > cc.TOLERANCIA}
        filas.append({
            "radicado": consec, "estado_antes": bc.get("estado"), "estado_despues": sc.get("estado"),
            "dif_antes": bc.get("diferencia"), "dif_despues": sc.get("diferencia"),
            "conceptos_antes": b.get("conceptos") or {}, "conceptos_despues": s.get("conceptos") or {},
            "cambios": nuevos, "motivos_despues": sc.get("motivos") or [],
        })
    cuadran = [f for f in filas if f["estado_despues"] == cc.CUADRADO]
    return {
        "afectados": len(filas),
        "cuadrados_antes": sum(1 for f in filas if f["estado_antes"] == cc.CUADRADO),
        "cuadrados_despues": len(cuadran),
        "siguen_pendientes": len(filas) - len(cuadran),
        "dif_antes": round(sum(abs(f["dif_antes"] or 0) for f in filas), 2),
        "dif_despues": round(sum(abs(f["dif_despues"] or 0) for f in filas), 2),
        "valor_resuelto": round(sum(abs(f["dif_antes"] or 0) for f in cuadran), 2),
        "filas": filas,
    }


def simular(proceso, ids=None, consecutivos=None):
    """Simulación masiva (o de algunos radicados). Devuelve {"fuente", "propuestas": [...],
    "combinada": {...}} o {"error": "..."} si no hay insumos disponibles."""
    f = fuente(proceso)
    if not f:
        return {"error": "No hay insumos de una carga reciente en el servidor para simular. "
                         "Reprocese Declare y Pague (o consulte GOBS) y vuelva a intentarlo."}
    datos = _leer(f["archivos"])
    if consecutivos:
        datos = _filtrar(datos, set(map(str, consecutivos)))
    base = correr(proceso, datos)
    salida = []
    combinado = {"ciiu": {}, "renglones": {}}
    for p in PROPUESTAS:
        if ids and p["id"] not in ids:
            continue
        if not p["sim"]:
            salida.append({"p": p, "r": None})
            continue
        r = comparar(p, base, correr(proceso, datos, p["sim"]))
        salida.append({"p": p, "r": r})
        if p["confianza"] in (CONFIRMADA, CANDIDATA):
            for k, v in p["sim"].items():
                combinado[k].update(v)
    comb = None
    if any(combinado.values()) and not consecutivos:
        s = correr(proceso, datos, combinado)
        antes = sum(1 for b in base.values() if b["cuadre"].get("estado") == cc.CUADRADO)
        despues = sum(1 for x in s.values() if x["cuadre"].get("estado") == cc.CUADRADO)
        comb = {"propuestas": [p["id"] for p in PROPUESTAS if p["confianza"] in (CONFIRMADA, CANDIDATA) and p["sim"]],
                "radicados": len(base), "cuadrados_antes": antes, "cuadrados_despues": despues}
    return {"fuente": f["ejecucion"], "radicados": len(base), "base": base, "propuestas": salida, "combinada": comb}


def simular_radicado(proceso, consecutivo, propuesta_id):
    """Simulación de una propuesta sobre un solo radicado (pantalla de detalle)."""
    p = POR_ID.get(propuesta_id)
    if not p or not p["sim"]:
        return {"error": "Esta inconsistencia no tiene una corrección que se pueda simular."}
    f = fuente(proceso)
    if not f:
        return {"error": "No hay insumos de una carga reciente en el servidor para simular."}
    datos = _filtrar(_leer(f["archivos"]), {str(consecutivo)})
    if all(df.empty for df in datos.values()):
        return {"error": f"El radicado no está en la última carga (#{f['ejecucion'].pk}). Reprocese para simularlo."}
    base = correr(proceso, datos)
    sim = correr(proceso, datos, p["sim"])
    b, s = base.get(str(consecutivo)) or {}, sim.get(str(consecutivo)) or {}
    return {"p": p, "fuente": f["ejecucion"], "antes": b, "despues": s,
            "cambios": {k: v for k, v in (s.get("conceptos") or {}).items()
                        if abs(v - (b.get("conceptos") or {}).get(k, 0)) > cc.TOLERANCIA}}
