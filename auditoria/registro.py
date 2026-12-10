"""
Punto único para escribir eventos de auditoría: `registrar(...)`.

Nunca debe tumbar la operación que audita: si la escritura falla, se deja en el log técnico
(logger "auditoria") y se sigue. Los eventos de operaciones que fallan dentro de una transacción
se escriben fuera de ella (después del rollback), con resultado FALLIDO o REVERTIDO.
"""
import contextvars
import hashlib
import logging
import re
import uuid


logger = logging.getLogger("auditoria")

# Request en curso (lo fija el middleware): permite auditar desde servicios sin pasar el request.
request_actual = contextvars.ContextVar("cuadraica_request", default=None)

# Campos que nunca se guardan, aunque lleguen en un diff
CAMPOS_PROHIBIDOS = {"password", "password_temporal", "password_temporal_expira", "csrfmiddlewaretoken",
                     "token", "sessionid", "session_key", "last_login"}
_EMAIL = re.compile(r"^([^@]{1})[^@]*(@.+)$")


def enmascarar(campo, valor):
    """Correos: b***@dominio. Documentos: ***1234. Contraseñas: nunca."""
    if campo in CAMPOS_PROHIBIDOS:
        return "(oculto)"
    if valor is None:
        return None
    s = str(valor)
    if "email" in campo or "correo" in campo or _EMAIL.match(s):
        return _EMAIL.sub(r"\1***\2", s)
    if campo in ("numero_documento", "documento", "nit"):
        return ("***" + s[-4:]) if len(s) > 4 else "***"
    return s[:300]


def diff(antes: dict, despues: dict, campos=None):
    """[{campo, antes, despues}] solo de lo que cambió, enmascarado."""
    campos = campos or sorted(set(antes) | set(despues))
    out = []
    for c in campos:
        a, d = antes.get(c), despues.get(c)
        if str(a) != str(d):
            out.append({"campo": c, "antes": enmascarar(c, a), "despues": enmascarar(c, d)})
    return out


def dispositivo(user_agent: str) -> str:
    ua = (user_agent or "").lower()
    if not ua:
        return ""
    if "ipad" in ua or "tablet" in ua:
        return "Tablet"
    if "mobi" in ua or "android" in ua or "iphone" in ua:
        return "Móvil"
    return "Escritorio"


def navegador(user_agent: str) -> str:
    """Nombre y versión mayor, sin el resto de la cadena (menos huella del equipo)."""
    ua = user_agent or ""
    for nombre, patron in (("Edge", r"Edg/(\d+)"), ("Opera", r"OPR/(\d+)"), ("Chrome", r"Chrome/(\d+)"),
                           ("Firefox", r"Firefox/(\d+)"), ("Safari", r"Version/(\d+).*Safari")):
        m = re.search(patron, ua)
        if m:
            return f"{nombre} {m.group(1)}"
    return ua[:60]


def sha256_archivo(ruta, bloque=1 << 20):
    h = hashlib.sha256()
    n = 0
    with open(ruta, "rb") as fh:
        while True:
            b = fh.read(bloque)
            if not b:
                break
            h.update(b)
            n += len(b)
    return h.hexdigest(), n


def huella_dataframe(df):
    """Huella del contenido de un DataFrame (datos de GOBS): permite saber si dos cargues
    trajeron exactamente lo mismo sin guardar los datos."""
    import pandas as pd
    try:
        valores = pd.util.hash_pandas_object(df.astype(str), index=False).values
        return hashlib.sha256(valores.tobytes()).hexdigest()
    except Exception:  # noqa: BLE001
        return ""


def _contexto_request(request):
    if request is None or not hasattr(request, "META"):
        # Sin request, o un request armado a mano (exportar selección): se usa el real en curso
        request = request_actual.get() or request
    if request is None:
        return None, None, None, None
    from accounts.seguridad import ip_cliente
    sesion_id = ip = None
    try:
        sesion_id = request.session.get("audit_sid")
    except Exception:  # noqa: BLE001 - requests internos (exportación por correo, reportería)
        pass
    try:
        ip = ip_cliente(request) or None
    except Exception:  # noqa: BLE001
        pass
    return request, ip, sesion_id, getattr(request, "traza_id", None)


def registrar(request=None, modulo="", accion="", *, tipo=None, usuario=None, municipio=None,
              objeto=None, objeto_repr="", resultado="OK", detalle=None, cambios=None, motivo="",
              origen="APP", ejecucion=None, usuario_texto=""):
    """Escribe un evento. Devuelve el evento o None si no se pudo (nunca lanza)."""
    from .models import EventoAuditoria
    try:
        request, ip, sesion_id, traza = _contexto_request(request)
        if usuario is None and request is not None and getattr(request, "user", None) is not None \
                and request.user.is_authenticated:
            usuario = request.user
        if municipio is None:
            if objeto is not None and objeto.__class__.__name__ == "Municipio":
                municipio = objeto
            else:
                municipio = (getattr(objeto, "municipio", None)
                             or getattr(getattr(objeto, "proceso", None), "municipio", None)
                             or getattr(usuario, "municipio", None))
        evento = EventoAuditoria(
            usuario=usuario if getattr(usuario, "pk", None) else None,
            usuario_texto=(usuario_texto or "")[:150],
            municipio=municipio,
            sesion_id=sesion_id,
            tipo=tipo or EventoAuditoria.OPERACION,
            modulo=modulo[:30], accion=accion[:40],
            objeto_tipo=objeto.__class__.__name__ if objeto is not None else "",
            objeto_id=str(getattr(objeto, "pk", "") or "")[:64],
            objeto_repr=(objeto_repr or (str(objeto) if objeto is not None else ""))[:200],
            resultado=resultado, detalle=detalle or {}, cambios=cambios or [], motivo=(motivo or "")[:300],
            origen=origen, ejecucion=ejecucion, ejecucion_uuid=getattr(ejecucion, "uuid", None),
            ip=ip, traza_request=traza,
        )
        # Se escribe en el momento. Quien audita una operación transaccional lo hace después de
        # cerrar su transacción (ver MotorETL), para que un rollback no se lleve el evento.
        _guardar(evento)
        return evento
    except Exception:  # noqa: BLE001 - la auditoría nunca tumba la operación
        logger.exception("No se pudo registrar el evento de auditoría %s.%s", modulo, accion)
        return None


def _guardar(evento):
    try:
        evento.save()
    except Exception:  # noqa: BLE001
        logger.exception("No se pudo guardar el evento de auditoría %s.%s", evento.modulo, evento.accion)


def nueva_traza():
    return uuid.uuid4()
