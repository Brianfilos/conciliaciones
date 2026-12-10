"""
Comparación de parametrización entre dos municipios (solo lectura).

- CIIU: mismo código con distinto tipo o tarifa, códigos que solo tiene uno de los dos.
- Conceptos SAIMYR: los códigos son propios de cada municipio, así que se comparan por
  descripción normalizada (mismo tratamiento), nunca para copiar códigos.
"""
import re
import unicodedata

from muni.models import CIIUMunicipio, ConceptoMunicipio


def _norm(t):
    t = unicodedata.normalize("NFKD", str(t or "")).encode("ascii", "ignore").decode().upper()
    return re.sub(r"[^A-Z0-9]+", " ", t).strip()


def _tarifa(v):
    return None if v is None else float(v)


def comparar(a, b):
    ca = {c.codigo: c for c in CIIUMunicipio.objects.filter(municipio=a)}
    cb = {c.codigo: c for c in CIIUMunicipio.objects.filter(municipio=b)}
    distintos, iguales = [], 0
    for cod in sorted(set(ca) & set(cb)):
        x, y = ca[cod], cb[cod]
        dif_tipo = (x.tipo or "") != (y.tipo or "")
        dif_tar = _tarifa(x.tarifa) != _tarifa(y.tarifa)
        if dif_tipo or dif_tar:
            distintos.append({"codigo": cod, "descripcion": x.descripcion or y.descripcion,
                              "tipo_a": x.tipo, "tipo_b": y.tipo, "tarifa_a": x.tarifa, "tarifa_b": y.tarifa,
                              "dif_tipo": dif_tipo, "dif_tarifa": dif_tar})
        else:
            iguales += 1
    solo_a = [ca[c] for c in sorted(set(ca) - set(cb))]
    solo_b = [cb[c] for c in sorted(set(cb) - set(ca))]

    ka = {}
    for c in ConceptoMunicipio.objects.filter(municipio=a).order_by("codigo"):
        ka.setdefault(_norm(c.descripcion), []).append(c)
    kb = {}
    for c in ConceptoMunicipio.objects.filter(municipio=b).order_by("codigo"):
        kb.setdefault(_norm(c.descripcion), []).append(c)
    pares = [{"descripcion": (ka[k][0].descripcion or k), "a": ka[k], "b": kb[k]} for k in sorted(set(ka) & set(kb)) if k]
    conc_solo_a = [c for k in sorted(set(ka) - set(kb)) for c in ka[k]]
    conc_solo_b = [c for k in sorted(set(kb) - set(ka)) for c in kb[k]]
    return {
        "ciiu": {"total_a": len(ca), "total_b": len(cb), "iguales": iguales, "distintos": distintos,
                 "solo_a": solo_a, "solo_b": solo_b,
                 "identicos": bool(ca) and not distintos and not solo_a and not solo_b},
        "conceptos": {"total_a": sum(map(len, ka.values())), "total_b": sum(map(len, kb.values())),
                      "pares": pares, "solo_a": conc_solo_a, "solo_b": conc_solo_b},
    }
