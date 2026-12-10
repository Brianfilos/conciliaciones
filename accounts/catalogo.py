"""
Catálogo controlado de permisos de CuadraICA (módulo × acción).

Los permisos son `Permission` de Django (app `accounts`, modelo sin tabla `Acceso`) con
codename "<modulo>__<accion>". Cada rol es un `Group` de Django (accounts.Rol.grupo).
Un rol personalizado solo puede usar permisos de este catálogo.

Cambiar este catálogo exige una migración que cree los permisos nuevos
(ver accounts/migrations/0004_roles_permisos.py).
"""

ACCIONES = {
    "consultar": "Consultar", "crear": "Crear", "editar": "Editar", "ejecutar": "Ejecutar",
    "exportar": "Exportar", "simular": "Simular", "aprobar": "Aprobar", "reprocesar": "Reprocesar",
    "desactivar": "Desactivar", "administrar": "Administrar",
    "detalle": "Ver registros individuales", "sensibles": "Ver documento completo, ingresos y ubicación",
    "exportar_detalle": "Exportar registros individuales",
}

# módulo: (nombre, acciones que aplican)
MODULOS = {
    "inicio": ("Inicio", ["consultar"]),
    "administracion": ("Administración", ["consultar", "administrar"]),
    "municipios": ("Municipios", ["consultar", "crear", "editar", "desactivar"]),
    "usuarios": ("Usuarios", ["consultar", "crear", "editar", "desactivar", "administrar"]),
    "roles": ("Roles", ["consultar", "crear", "editar", "administrar"]),
    "ciiu": ("Codificación CIIU", ["consultar", "crear", "editar", "exportar"]),
    "conceptos": ("Conceptos tributarios", ["consultar", "crear", "editar", "exportar"]),
    "homologaciones": ("Homologaciones", ["consultar", "crear", "simular", "aprobar", "ejecutar", "exportar"]),
    "reporteria": ("Reportería", ["consultar", "exportar"]),
    # Caracterización empresarial: consultar = solo cifras agregadas; exportar = estadísticas consolidadas.
    # detalle, exportar_detalle y sensibles se conceden aparte.
    "caracterizacion": ("Caracterización empresarial", ["consultar", "detalle", "sensibles", "exportar",
                                                       "exportar_detalle", "crear", "aprobar", "ejecutar"]),
    "analitica": ("Analítica", ["consultar", "exportar"]),
    "cuadre": ("Control de cuadre", ["consultar", "exportar", "simular", "reprocesar"]),
    "conciliaciones": ("Conciliaciones", ["consultar", "ejecutar", "exportar"]),
    "etl": ("Procesos ETL", ["consultar", "ejecutar", "reprocesar", "desactivar"]),
    "exportaciones": ("Exportaciones", ["consultar", "ejecutar", "exportar"]),
    "auditoria": ("Auditoría", ["consultar", "exportar"]),
    "errores": ("Reportes de errores", ["consultar", "exportar"]),
    "configuracion": ("Configuración", ["consultar", "editar", "administrar"]),
}

# Permisos que solo puede tener un rol de alcance global (todos los municipios)
SOLO_GLOBAL = {
    "administracion__administrar", "municipios__crear", "municipios__editar", "municipios__desactivar",
    "usuarios__administrar", "roles__crear", "roles__editar", "roles__administrar",
    "homologaciones__aprobar", "homologaciones__ejecutar", "configuracion__administrar",
}


def codename(modulo, accion):
    return f"{modulo}__{accion}"


def todos():
    """[(codename, nombre legible)] en el orden del catálogo."""
    return [(codename(m, a), f"{n}: {ACCIONES[a]}") for m, (n, acc) in MODULOS.items() for a in acc]


CODENAMES = {c for c, _ in todos()}


def _de(*pares):
    out = set()
    for m, acciones in pares:
        for a in acciones.split():
            c = codename(m, a)
            assert c in CODENAMES, c
            out.add(c)
    return out


_LECTURA_TRIB = ("ciiu", "consultar"), ("conceptos", "consultar")

# Roles del sistema. SUPERADMIN tiene todo el catálogo. Los demás reproducen lo que cada rol
# ya podía hacer antes de la matriz (no se quita acceso a nadie).
# Caracterización empresarial: matriz autorizada por el usuario el 2026-12-10 (mínimo privilegio).
# «sensibles» (documento completo, ingresos, barrio) NO se concede a ningún rol municipal.
CARACTERIZACION_POR_ROL = {
    "ADMIN": "consultar detalle exportar exportar_detalle crear ejecutar aprobar",
    "OPERADOR": "consultar detalle exportar exportar_detalle crear",
    "ANALITICO": "consultar detalle exportar exportar_detalle crear",
    "AUDITOR": "consultar detalle exportar",
    "CONSULTA": "consultar",
}

ROLES_SISTEMA = {
    "SUPERADMIN": {"nombre": "Superadministrador GOBS", "alcance": "GLOBAL", "protegido": True,
                   "descripcion": "Administra CuadraICA en todos los municipios, actuales y futuros.",
                   "permisos": CODENAMES},
    "ADMIN": {"nombre": "Administrador municipal", "alcance": "MUNICIPAL", "protegido": False,
              "descripcion": "Administra la parametrización, los procesos y la auditoría de su municipio.",
              "permisos": _de(("inicio", "consultar"), ("municipios", "consultar"),
                              ("ciiu", "consultar crear editar exportar"), ("conceptos", "consultar crear editar exportar"),
                              ("homologaciones", "consultar crear simular exportar"),
                              ("reporteria", "consultar exportar"), ("analitica", "consultar exportar"),
                              ("cuadre", "consultar exportar simular reprocesar"),
                              ("conciliaciones", "consultar ejecutar exportar"),
                              ("etl", "consultar ejecutar reprocesar desactivar"),
                              ("exportaciones", "consultar ejecutar exportar"),
                              ("auditoria", "consultar exportar"), ("errores", "consultar exportar"),
                              ("configuracion", "consultar editar"))},
    "OPERADOR": {"nombre": "Operador", "alcance": "MUNICIPAL", "protegido": False,
                 "descripcion": "Carga insumos, ejecuta procesos y exporta resultados de su municipio.",
                 "permisos": _de(("inicio", "consultar"), *_LECTURA_TRIB,
                                 ("homologaciones", "consultar crear simular"),
                                 ("reporteria", "consultar exportar"), ("analitica", "consultar exportar"),
                                 ("cuadre", "consultar exportar simular"),
                                 ("conciliaciones", "consultar ejecutar exportar"), ("etl", "consultar ejecutar"),
                                 ("exportaciones", "consultar ejecutar exportar"), ("errores", "consultar exportar"))},
    "ANALITICO": {"nombre": "Analítico", "alcance": "MUNICIPAL", "protegido": False,
                  "descripcion": "Analista tributario: consulta, analiza, simula y exporta; no carga ni ejecuta.",
                  "permisos": _de(("inicio", "consultar"), *_LECTURA_TRIB,
                                  ("homologaciones", "consultar crear simular"),
                                  ("reporteria", "consultar exportar"), ("analitica", "consultar exportar"),
                                  ("cuadre", "consultar exportar simular"), ("conciliaciones", "consultar exportar"),
                                  ("etl", "consultar"), ("exportaciones", "consultar exportar"),
                                  ("errores", "consultar exportar"))},
    "AUDITOR": {"nombre": "Auditor", "alcance": "MUNICIPAL", "protegido": False,
                "descripcion": "Consulta la auditoría, los errores y el control de cuadre; no modifica nada.",
                "permisos": _de(("inicio", "consultar"), *_LECTURA_TRIB, ("homologaciones", "consultar"),
                                ("reporteria", "consultar"), ("analitica", "consultar"), ("cuadre", "consultar exportar"),
                                ("etl", "consultar"), ("auditoria", "consultar exportar"), ("errores", "consultar exportar"))},
    "CONSULTA": {"nombre": "Usuario de consulta", "alcance": "MUNICIPAL", "protegido": False,
                 "descripcion": "Solo consulta tableros, reportería y el control de cuadre.",
                 "permisos": _de(("inicio", "consultar"), ("reporteria", "consultar"), ("analitica", "consultar"),
                                 ("cuadre", "consultar"))},
}

for _codigo, _acciones in CARACTERIZACION_POR_ROL.items():
    ROLES_SISTEMA[_codigo]["permisos"] = ROLES_SISTEMA[_codigo]["permisos"] | _de(("caracterizacion", _acciones))
