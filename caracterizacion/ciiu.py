"""Secciones de la CIIU Rev. 4 A.C. por división (dos primeros dígitos) y sector del Decreto 957."""
import re

# (división desde, división hasta, sección, nombre)
_SECCIONES = [
    (1, 3, "A", "Agricultura, ganadería, caza, silvicultura y pesca"),
    (5, 9, "B", "Explotación de minas y canteras"),
    (10, 33, "C", "Industrias manufactureras"),
    (35, 35, "D", "Suministro de electricidad, gas, vapor y aire acondicionado"),
    (36, 39, "E", "Distribución de agua; evacuación de aguas residuales y gestión de desechos"),
    (41, 43, "F", "Construcción"),
    (45, 47, "G", "Comercio al por mayor y al por menor; reparación de vehículos"),
    (49, 53, "H", "Transporte y almacenamiento"),
    (55, 56, "I", "Alojamiento y servicios de comida"),
    (58, 63, "J", "Información y comunicaciones"),
    (64, 66, "K", "Actividades financieras y de seguros"),
    (68, 68, "L", "Actividades inmobiliarias"),
    (69, 75, "M", "Actividades profesionales, científicas y técnicas"),
    (77, 82, "N", "Actividades de servicios administrativos y de apoyo"),
    (84, 84, "O", "Administración pública y defensa"),
    (85, 85, "P", "Educación"),
    (86, 88, "Q", "Salud humana y asistencia social"),
    (90, 93, "R", "Actividades artísticas, de entretenimiento y recreación"),
    (94, 96, "S", "Otras actividades de servicios"),
    (97, 98, "T", "Actividades de los hogares"),
    (99, 99, "U", "Organizaciones extraterritoriales"),
]
NOMBRES_SECCION = {s: n for _, _, s, n in _SECCIONES}
SERVICIOS = {"H", "I", "J", "K", "L", "M", "N", "O", "P", "Q", "R", "S", "T", "U"}

_CODIGO = re.compile(r"^\s*(\d{4})(?!\d)\s*[-–.]?\s*(.*)$", re.S)


def seccion(ciiu):
    """'5611' -> 'I'. None si el código no es una clase CIIU de 4 dígitos."""
    if not ciiu or len(ciiu) != 4 or not ciiu.isdigit():
        return None
    div = int(ciiu[:2])
    for desde, hasta, s, _ in _SECCIONES:
        if desde <= div <= hasta:
            return s
    return None


def sector_decreto(ciiu):
    """Sector para el Decreto 957: COMERCIO (G), MANUFACTURA (C), SERVICIOS (H-U).
    Otras secciones (A, B, D, E, F): rangos de manufactura (par. 2 del art. 2.2.1.13.2.2).
    Devuelve (sector, asimilado) — asimilado=True cuando se aplica el parágrafo 2."""
    s = seccion(ciiu)
    if s is None:
        return None, False
    if s == "G":
        return "COMERCIO", False
    if s == "C":
        return "MANUFACTURA", False
    if s in SERVICIOS:
        return "SERVICIOS", False
    return "MANUFACTURA", True


def separar(texto):
    """'4923 - Transporte de carga por carretera.' -> ('4923', 'Transporte de carga por carretera').
    Textos como '4923 -Transporte de carga -HDA674 -servicios' conservan solo la primera parte."""
    if texto is None:
        return None, ""
    s = str(texto).strip()
    if s in ("", "nan", "None"):
        return None, ""
    if re.fullmatch(r"\d{4}\.0", s):
        s = s[:4]
    m = _CODIGO.match(s)
    if not m:
        return None, ""
    desc = re.split(r"\s+-\s*", m.group(2).strip(), maxsplit=1)[0].strip().rstrip(".").strip()
    return m.group(1), desc[:250]
