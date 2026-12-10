"""
Parámetros iniciales de la reportería de caracterización (los carga la migración 0002).

Fuentes verificadas el 2026-12-10:
- Decreto 957 de 2019 (adiciona el Decreto 1074 de 2015, arts. 2.2.1.13.2.1 a 2.2.1.13.2.4):
  rangos en UVT por sector; par. 2: si la actividad principal no es solo manufactura, servicios o
  comercio se aplican los rangos de manufactura; par. 3: con ingresos de varios sectores, el de
  mayores ingresos; art. 2.2.1.13.2.3: ingresos del año inmediatamente anterior.
- UVT: resoluciones anuales de la DIAN (2026: Resolución 000238 de 2025, $52.374).
- CIIU Rev. 4 A.C. (2022), DANE: títulos de las clases 5611-5629, 1081, 4711, 4719, 4724, 4729.

Los valores quedan en tablas editables (Admin) y versionados; el código no los vuelve a imponer.
"""
from datetime import date

DECRETO_957 = ("Decreto 957 de 2019 (Decreto 1074 de 2015, art. 2.2.1.13.2.2) — "
               "https://www.funcionpublica.gov.co/eva/gestornormativo/norma.php?i=94550")
VIGENCIA_957 = date(2019, 6, 5)

# sector: [(tamaño, límite inferior exclusivo, límite superior inclusivo o None)]
RANGOS_957 = {
    "MANUFACTURA": [("MICRO", 0, 23563), ("PEQUENA", 23563, 204995), ("MEDIANA", 204995, 1736565),
                    ("GRANDE", 1736565, None)],
    "SERVICIOS": [("MICRO", 0, 32988), ("PEQUENA", 32988, 131951), ("MEDIANA", 131951, 483034),
                  ("GRANDE", 483034, None)],
    "COMERCIO": [("MICRO", 0, 44769), ("PEQUENA", 44769, 431196), ("MEDIANA", 431196, 2160692),
                 ("GRANDE", 2160692, None)],
}

UVT = {
    2019: (34270, "Resolución DIAN 000056 de 2018"),
    2020: (35607, "Resolución DIAN 000084 de 2019"),
    2021: (36308, "Resolución DIAN 000111 de 2020"),
    2022: (38004, "Resolución DIAN 000140 de 2021"),
    2023: (42412, "Resolución DIAN 001264 de 2022"),
    2024: (47065, "Resolución DIAN 000187 de 2023"),
    2025: (49799, "Resolución DIAN 000193 de 2024"),
    2026: (52374, "Resolución DIAN 000238 de 2025"),
}

FUENTE_CIIU = ("DANE, CIIU Rev. 4 A.C. (2022) — "
               "https://www.dane.gov.co/files/sen/nomenclatura/ciiu/CIIU_Rev_4_AC2022.pdf")
VIGENCIA_CIIU = date(2022, 1, 1)

# (ciiu, título oficial, categoría, incluida, justificación)
GASTRONOMIA = [
    ("5611", "Expendio a la mesa de comidas preparadas", "Restaurantes", True,
     "Servicio de comidas preparadas a la mesa: restaurante."),
    ("5612", "Expendio por autoservicio de comidas preparadas", "Autoservicio", True,
     "Comidas preparadas en autoservicio."),
    ("5613", "Expendio de comidas preparadas en cafeterías", "Cafeterías", True,
     "Cafeterías y comidas rápidas."),
    ("5619", "Otros tipos de expendio de comidas preparadas n.c.p.", "Comidas para llevar y otros expendios", True,
     "Expendio de comidas preparadas sin servicio a la mesa (para llevar, puestos)."),
    ("5621", "Catering para eventos", "Catering y otros servicios de alimentación", True,
     "Servicio de alimentación para eventos. Puede no tener establecimiento abierto al público: validar."),
    ("5629", "Actividades de otros servicios de comidas", "Catering y otros servicios de alimentación", True,
     "Servicios de comidas por contrato (casinos, comedores). Validar si el municipio los considera gastronómicos."),
    # Decisión del municipio 2026-12-10 (C3): bares NO, panaderías SÍ. Migración caracterizacion.0003.
    ("5630", "Expendio de bebidas alcohólicas para el consumo dentro del establecimiento", "Bares (excluidos)", False,
     "Bares y cantinas: no se cuentan como gastronómicos. Decisión del municipio 2026-12-10 (C3)."),
    ("1081", "Elaboración de productos de panadería", "Panaderías", True,
     "Panaderías: se cuentan como establecimientos gastronómicos. Decisión del municipio 2026-12-10 (C3)."),
    ("4711", "Comercio al por menor en establecimientos no especializados con surtido compuesto principalmente "
             "por alimentos, bebidas o tabaco", "Comercio de alimentos (excluido)", False,
     "Comercio minorista de alimentos, no servicio de comidas."),
    ("4719", "Comercio al por menor en establecimientos no especializados, con surtido compuesto principalmente "
             "por productos diferentes de alimentos (víveres en general), bebidas y tabaco",
     "Comercio no especializado (excluido)", False, "Comercio minorista."),
    ("4724", "Comercio al por menor de bebidas y productos del tabaco, en establecimientos especializados",
     "Comercio de alimentos (excluido)", False, "Comercio minorista de bebidas."),
    ("4729", "Comercio al por menor de otros productos alimenticios n.c.p., en establecimientos especializados",
     "Comercio de alimentos (excluido)", False, "Comercio minorista de alimentos."),
]

# Criterios para SUGERIR candidatos (nunca confirman nada). Ver metodología.
CIIU_GRAN_SUPERFICIE = {"4711", "4719"}
SECCIONES_CADENA = {"G", "I"}
MIN_ESTABLECIMIENTOS_CADENA = 2
TAMANOS_GRAN_SUPERFICIE = {"MEDIANA", "GRANDE"}
