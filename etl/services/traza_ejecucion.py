"""Trazabilidad de una ejecución del ETL: huellas de los insumos, conteos, versión de reglas,
duración y resumen (sin datos personales). Nunca tumba la ejecución: si algo falla aquí, se
deja en el log técnico y la ejecución sigue su curso."""
import hashlib
import inspect
import logging
import os
import time

import pandas as pd

logger = logging.getLogger("auditoria")


def version_reglas(procesador):
    """Huella corta del código fuente del procesador (y su base): cambia si cambian las reglas."""
    try:
        h = hashlib.sha256()
        for cls in type(procesador).__mro__:
            if cls.__module__.startswith("etl.services"):
                h.update(inspect.getsource(inspect.getmodule(cls)).encode("utf-8"))
        return h.hexdigest()[:12]
    except Exception:  # noqa: BLE001
        return ""


def huellas(archivos):
    """[{campo, nombre, sha256, bytes}] para archivos; [{campo, filas, huella}] para datos de GOBS."""
    from auditoria.registro import huella_dataframe, sha256_archivo
    out, filas = [], 0
    for campo, v in (archivos or {}).items():
        try:
            if isinstance(v, pd.DataFrame):
                out.append({"campo": campo, "origen": "GOBS", "filas": int(len(v)), "huella": huella_dataframe(v)})
                filas += len(v)
            elif isinstance(v, (str, os.PathLike)) and os.path.isfile(v):
                sha, n = sha256_archivo(v)
                out.append({"campo": campo, "origen": "ARCHIVO", "nombre": os.path.basename(str(v)),
                            "sha256": sha, "bytes": n})
        except Exception:  # noqa: BLE001
            logger.exception("No se pudo calcular la huella de %s", campo)
    return out, filas


def resumen(df_enc, df_det, proceso):
    r = {"encabezados": int(len(df_enc)), "detalles": int(len(df_det))}
    try:
        r["total_conceptos"] = round(float(pd.to_numeric(df_det.get("valor_total"), errors="coerce").fillna(0).sum()), 2)
        r["total_encabezados"] = round(float(pd.to_numeric(df_enc.get("total_a_pagar"), errors="coerce").fillna(0).sum()), 2)
        r["conceptos"] = {str(k): int(v) for k, v in df_det["codigo_concepto"].astype(str).value_counts().items()}
    except Exception:  # noqa: BLE001
        pass
    from etl.services import cuadre_caldas
    if cuadre_caldas.aplica(proceso) and "datos_extra" in df_enc:
        estados, ciiu = {}, {}
        for extra in df_enc["datos_extra"]:
            c = (extra or {}).get("cuadre") or {}
            if c.get("estado"):
                estados[c["estado"]] = estados.get(c["estado"], 0) + 1
            for p in c.get("ciiu_pendientes") or []:
                d = ciiu.setdefault(p["codigo"], {"radicados": 0, "valor": 0.0})
                d["radicados"] += 1
                d["valor"] += float(p["valor"])
        r["cuadre"] = estados
        if ciiu:
            r["ciiu_sin_homologar"] = ciiu
    return r


class Cronometro:
    def __init__(self):
        self.t0 = time.monotonic()

    def ms(self):
        return int((time.monotonic() - self.t0) * 1000)
