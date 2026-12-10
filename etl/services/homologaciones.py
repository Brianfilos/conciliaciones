"""
Ciclo de una homologación tributaria: solicitar → aprobar / rechazar → aplicar.

Reglas (no negociables):
- Nada se aplica sin decisión de un usuario con homologaciones__aprobar / homologaciones__ejecutar.
- Los parámetros (tipo CIIU, tarifa, códigos SAIMYR) los digita quien aprueba, con evidencia.
  No se copian tarifas de otro municipio ni se inventan códigos: un código SAIMYR debe existir
  en los Conceptos del municipio destino.
- No se tocan las declaraciones originales ni se ajusta para cuadrar: tras aplicar se
  reprocesan los radicados afectados con el motor y se registra el antes / después.
- Todo queda en Auditoría.
"""
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone

from accounts import permisos
from etl.models import EncabezadoCXC, Homologacion
from etl.services import cuadre_caldas as cc
from etl.services import simulacion_caldas as sc


class Rechazo(Exception):
    """Operación no permitida o datos inválidos (mensaje para el usuario)."""


def _aud(request, accion, h, resultado="OK", cambios=None, detalle=None, motivo=""):
    from auditoria.registro import registrar
    registrar(request, "homologaciones", accion, objeto=h, objeto_repr=f"{h.propuesta} · {h.municipio}",
              municipio=h.municipio, resultado=resultado, cambios=cambios, motivo=motivo,
              detalle={"propuesta": h.propuesta, "tipo": h.tipo, "objeto": h.objeto, "estado": h.estado,
                       **(detalle or {})})


def solicitar(proceso, propuesta_id, usuario, request=None, observaciones=""):
    """Crea la solicitud (o reutiliza la abierta). Devuelve (h, creada)."""
    p = sc.POR_ID.get(propuesta_id)
    if not p or p["tipo"] not in ("ciiu", "renglon"):
        raise Rechazo("Esta propuesta no admite homologación.")
    if not permisos.puede(usuario, "homologaciones", "crear", proceso.municipio):
        raise Rechazo("No tiene permiso para solicitar validaciones en este municipio.")
    abierta = Homologacion.objects.filter(municipio=proceso.municipio, propuesta=p["id"],
                                          estado__in=Homologacion.ABIERTAS).first()
    if abierta:
        if observaciones:
            abierta.observaciones = (abierta.observaciones + f"\n[{timezone.now():%d/%m/%Y} {usuario.username}] "
                                     + observaciones).strip()
            abierta.save(update_fields=["observaciones"])
        _aud(request, "solicitar_validacion", abierta, detalle={"repetida": True})
        return abierta, False
    h = Homologacion.objects.create(
        municipio=proceso.municipio, proceso=proceso, propuesta=p["id"],
        tipo=Homologacion.CIIU if p["tipo"] == "ciiu" else Homologacion.RENGLON,
        objeto=p.get("codigo") or p.get("renglon"), titulo=p["titulo"], confianza=p["confianza"],
        evidencia="\n".join(p.get("evidencia") or []), observaciones=observaciones, solicitado_por=usuario)
    _aud(request, "solicitar_validacion", h)
    return h, True


def validar_parametros(h, datos):
    """Normaliza y valida lo que digita quien aprueba. Devuelve el dict de parámetros."""
    from muni.models import CIIUMunicipio, ConceptoMunicipio
    if h.tipo == Homologacion.CIIU:
        tipo = (datos.get("tipo") or "").upper()
        if tipo not in dict(CIIUMunicipio.TIPO_CHOICES):
            raise Rechazo("Seleccione la clasificación (Industrial, Comercial o Servicios).")
        tarifa = (datos.get("tarifa") or "").strip().replace(",", ".")
        if tarifa:
            try:
                tarifa = str(Decimal(tarifa))
            except InvalidOperation:
                raise Rechazo("La tarifa debe ser un número (por mil).")
        if CIIUMunicipio.objects.filter(municipio=h.municipio, codigo=h.objeto).exists():
            raise Rechazo(f"El código {h.objeto} ya está en la Codificación CIIU de {h.municipio}.")
        return {"tipo": tipo, "tarifa": tarifa or None, "descripcion": (datos.get("descripcion") or "").strip()[:300]}
    signo = -1 if str(datos.get("signo", "-1")) == "-1" else 1
    reparto = bool(datos.get("reparto"))
    existentes = set(ConceptoMunicipio.objects.filter(municipio=h.municipio).values_list("codigo", flat=True))
    if reparto:
        codigos = {t: (datos.get(f"codigo_{t}") or "").strip() for t in ("I", "C", "S")}
        if not all(codigos.values()):
            raise Rechazo("Con reparto por tipo se requieren los tres códigos SAIMYR (I, C y S).")
        faltan = [c for c in codigos.values() if c not in existentes]
        if faltan:
            raise Rechazo(f"Estos códigos no existen en los Conceptos de {h.municipio}: {', '.join(faltan)}. "
                          "Cárguelos primero en Conceptos tributarios.")
        return {"signo": signo, "reparto": True, "codigos": codigos}
    codigo = (datos.get("codigo") or "").strip()
    if codigo not in existentes:
        raise Rechazo(f"El código «{codigo}» no existe en los Conceptos de {h.municipio}.")
    return {"signo": signo, "reparto": False, "codigo": codigo}


def aprobar(h, usuario, datos, request=None):
    if not permisos.puede(usuario, "homologaciones", "aprobar", h.municipio):
        _aud(request, "aprobar", h, resultado="DENEGADO")
        raise Rechazo("Solo un usuario autorizado puede aprobar homologaciones.")
    if h.estado != Homologacion.SOLICITADA:
        raise Rechazo("Solo se aprueba una solicitud abierta.")
    evidencia = (datos.get("evidencia") or "").strip()
    if len(evidencia) < 20:
        raise Rechazo("Registre la evidencia que sustenta la clasificación (acto, concepto de Hacienda, norma).")
    parametros = validar_parametros(h, datos)
    from muni.models import Municipio
    ref = datos.get("municipio_referencia")
    h.municipio_referencia = Municipio.objects.filter(pk=ref).first() if str(ref or "").isdigit() else None
    h.parametros, h.estado = parametros, Homologacion.APROBADA
    h.evidencia = (h.evidencia + "\n\nEvidencia de aprobación: " + evidencia).strip()
    if datos.get("observaciones"):
        h.observaciones = (h.observaciones + "\n" + datos["observaciones"].strip()).strip()
    h.decidido_por, h.decidido_en = usuario, timezone.now()
    h.save()
    _aud(request, "aprobar", h, detalle={"parametros": parametros}, motivo=evidencia[:300])
    return h


def rechazar(h, usuario, observaciones, request=None):
    if not permisos.puede(usuario, "homologaciones", "aprobar", h.municipio):
        _aud(request, "rechazar", h, resultado="DENEGADO")
        raise Rechazo("Solo un usuario autorizado puede rechazar homologaciones.")
    if h.estado not in Homologacion.ABIERTAS:
        raise Rechazo("La homologación ya está cerrada.")
    if len((observaciones or "").strip()) < 10:
        raise Rechazo("Explique el motivo del rechazo.")
    h.estado, h.decidido_por, h.decidido_en = Homologacion.RECHAZADA, usuario, timezone.now()
    h.observaciones = (h.observaciones + "\nRechazo: " + observaciones.strip()).strip()
    h.save()
    _aud(request, "rechazar", h, motivo=observaciones.strip()[:300])
    return h


def afectados(h):
    """Radicados del proceso que hoy no cuadran por esta causa."""
    if not h.proceso_id:
        return []
    out = []
    qs = EncabezadoCXC.objects.filter(proceso_id=h.proceso_id).exclude(
        datos_extra__cuadre__estado=cc.CUADRADO).only("consecutivo_cxc", "datos_extra")
    for e in qs.iterator():
        c = (e.datos_extra or {}).get("cuadre") or {}
        if h.tipo == Homologacion.CIIU:
            if any(x.get("codigo") == h.objeto for x in c.get("ciiu_pendientes") or []):
                out.append(e.consecutivo_cxc)
        elif h.objeto in (c.get("renglones_sin_concepto") or {}):
            out.append(e.consecutivo_cxc)
    return out


def aplicar(h, usuario, request=None):
    """Actualiza la parametrización con lo aprobado y reprocesa los radicados afectados."""
    from muni.models import CIIUMunicipio
    from etl.services import detalle_radicado as dr
    if not permisos.puede(usuario, "homologaciones", "ejecutar", h.municipio):
        _aud(request, "aplicar", h, resultado="DENEGADO")
        raise Rechazo("Solo un usuario autorizado puede aplicar homologaciones.")
    if h.estado != Homologacion.APROBADA:
        raise Rechazo("Solo se aplica una homologación aprobada.")
    radicados = afectados(h)
    with transaction.atomic():
        if h.tipo == Homologacion.CIIU:
            prm = h.parametros
            if CIIUMunicipio.objects.filter(municipio=h.municipio, codigo=h.objeto).exists():
                raise Rechazo(f"El código {h.objeto} ya está en la Codificación CIIU de {h.municipio}.")
            o = CIIUMunicipio.objects.create(municipio=h.municipio, codigo=h.objeto, tipo=prm["tipo"],
                                             tarifa=Decimal(prm["tarifa"]) if prm.get("tarifa") else None,
                                             descripcion=prm.get("descripcion") or "")
            from auditoria.registro import registrar
            registrar(request, "ciiu", "crear", objeto=o, objeto_repr=o.codigo, municipio=h.municipio,
                      cambios=[{"campo": "tipo", "antes": "", "despues": o.tipo},
                               {"campo": "tarifa", "antes": "", "despues": str(o.tarifa or "")}],
                      motivo=f"Homologación {h.propuesta} aprobada", detalle={"homologacion": h.pk})
        h.estado, h.aplicado_por, h.aplicado_en = Homologacion.APLICADA, usuario, timezone.now()
        h.save(update_fields=["estado", "aplicado_por", "aplicado_en"])
    resultado = {"radicados": len(radicados)}
    if radicados and h.proceso_id:
        e, filas, motivo = dr.reprocesar_lote(h.proceso, radicados, usuario, request,
                                              motivo=f"Homologación {h.propuesta}")
        if e is None:
            resultado["reproceso"] = motivo
        else:
            resultado.update({
                "ejecucion": e.pk, "estado_ejecucion": e.estado,
                "cuadrados_antes": sum(f["antes"]["estado"] == cc.CUADRADO for f in filas),
                "cuadrados_despues": sum(f["despues"]["estado"] == cc.CUADRADO for f in filas),
                "filas": [{"radicado": f["radicado"], "antes": f["antes"]["estado"],
                           "despues": f["despues"]["estado"], "dif_antes": f["antes"]["diferencia"],
                           "dif_despues": f["despues"]["diferencia"]} for f in filas],
            })
    h.resultado = resultado
    h.save(update_fields=["resultado"])
    _aud(request, "aplicar", h, detalle={k: v for k, v in resultado.items() if k != "filas"})
    return h


def revertir(h, usuario, observaciones, request=None):
    """Deja de aplicar una regla de renglón (el CIIU creado se corrige en Codificación CIIU)."""
    if not permisos.puede(usuario, "homologaciones", "ejecutar", h.municipio):
        raise Rechazo("Solo un usuario autorizado puede revertir homologaciones.")
    if h.estado != Homologacion.APLICADA or h.tipo != Homologacion.RENGLON:
        raise Rechazo("Solo se revierte una regla de renglón aplicada.")
    if len((observaciones or "").strip()) < 10:
        raise Rechazo("Explique el motivo de la reversión.")
    h.estado = Homologacion.REVERTIDA
    h.observaciones = (h.observaciones + "\nReversión: " + observaciones.strip()).strip()
    h.save(update_fields=["estado", "observaciones"])
    _aud(request, "revertir", h, motivo=observaciones.strip()[:300])
    return h
