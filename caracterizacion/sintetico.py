"""
Datos SINTÉTICOS para pruebas y archivos de demostración. Ningún nombre, documento ni valor
corresponde a contribuyentes reales. Misma forma que devuelve services/extraccion.leer().

Escenarios (id → caso):
  1, 2  mismo documento (con DV y puntos), dos establecimientos, comercio 4711, ingresos grandes
        → contribuyente único, candidato a cadena, gran superficie y gran formato
  3     restaurante 5611 principal + 5630 y 4711 secundarias (varias actividades, un establecimiento)
  4     comercio 4711 principal con cafetería 5613 secundaria (gastronomía solo por «cualquier actividad»)
  5     declaraciones 2024 corregida (dos presentaciones) y 2025; además una 2026 (año incompleto)
  6     cancelado por trámite RIT
  7     inscripción → cancelación → inscripción (reactivado = activo)
  8     anulado (excluido)
  9     sin trámite en el RIT (sin estado)
  10    activo sin declaración (sin ingresos → sin información de tamaño)
  11    ingresos en cero
  12    CIIU con cero inicial 0111 (agricultura → rangos de manufactura)
  13    documento solo en "CedulaNIT del productor"; no tiene establecimiento de comercio
  14    notifica fuera del municipio; servicios 6920 pequeña
  15    catering 5621, dos sedes y una cancelada
  16    texto con apariencia de fórmula en el nombre (=HYPERLINK) para probar la exportación
"""
from datetime import date

import pandas as pd

FECHA_CORTE = date(2026, 12, 10)


def datos(nombre_municipio="Municipio Demo"):
    M = nombre_municipio
    est = pd.DataFrame([
        # Id, nombre est, doc productor, doc, tipo, razón, nombre, apellido, naturaleza, clase, n est, municipio, edición, load, posee
        [1.0, "Almacén Norte", "800123456", "800.123.456-1", "NIT", "Comercial Demo S.A.S.", None, None, "Jurídica", "Normal", 2, M, "2025-01-01", "2026-12-09 05:00:00", "Si"],
        [2.0, "Almacén Sur", "800123456", "800123456", "NIT", "Comercial Demo S.A.S.", None, None, "Jurídica", "Normal", 2, M, "2025-02-01", "2026-12-09 05:00:00", "Si"],
        [3.0, "Restaurante Uno", "900000003", "900000003", "NIT", "Sabores Demo S.A.S.", None, None, "Jurídica", "Normal", 1, M, "2024-01-01", "2026-12-09 05:00:00", "Si"],
        [4.0, "Tienda Café", "10000004", "10000004", "CC", None, "Ana", "Prueba", "Persona Natural", "Normal", 1, M, None, "2026-12-09 05:00:00", "Si"],
        [5.0, "Taller Cinco", "900000005", "900000005", "NIT", "Manufacturas Demo Ltda", None, None, "Jurídica", "Normal", 1, M, None, None, "Si"],
        [6.0, "Cerrado Seis", "900000006", "900000006", "NIT", "Cerrado Demo", None, None, "Jurídica", "Normal", 1, M, None, None, "Si"],
        [7.0, "Vuelve Siete", "900000007", "900000007", "NIT", "Reactivada Demo", None, None, "Jurídica", "Normal", 1, M, None, None, "Si"],
        [8.0, "Anulado Ocho", "900000008", "900000008", "NIT", "Anulada Demo", None, None, "Jurídica", "Normal", 1, M, None, None, "Si"],
        [9.0, "Sin Estado Nueve", "900000009", "900000009", "NIT", "Sin Estado Demo", None, None, None, None, 55268779, None, None, None, None],
        [10.0, "Panadería Diez", "10000010", "10000010", "CC", None, "Luis", "Ensayo", "Persona Natural", "Normal", 1, M, None, None, "Si"],
        [11.0, "Cero Once", "900000011", "900000011", "NIT", "Ceros Demo", None, None, "Jurídica", "Normal", 1, M, None, None, "Si"],
        [12.0, "Finca Doce", "900000012", "900000012", "NIT", "Agro Demo", None, None, "Jurídica", "Normal", 1, M, None, None, "Si"],
        [13.0, "Consultor Trece", "10000013", None, None, None, "Eva", "Muestra", "Persona Natural", "Ocasional", None, M, None, None, "No"],
        [14.0, "Contables Catorce", "900000014", "900000014", "NIT", "Contables Demo", None, None, "Jurídica", "Normal", 1, "Otra Ciudad", None, None, "Si"],
        [15.0, "Banquetes Quince", "900000015", "900000015", "NIT", "Banquetes Demo", None, None, "Jurídica", "Normal", 2, M, None, None, "Si"],
        [16.0, "Fórmula", "900000016", "900000016", "NIT", '=HYPERLINK("http://ejemplo.invalid","x")', None, None, "Jurídica", "Normal", 1, M, None, None, "Si"],
    ], columns=["Id Establecimiento", "Nombre del establecimiento", "CedulaNIT del productor", "Numero de documento",
                "Tipo de documento", "Razon Social", "Primer nombre", "Primer apellido", "Naturaleza juridica",
                "Clase de contribuyente", "Numero de establecimientos", "Municipio", "Fecha de edicion",
                "Load Timestamp", "Posee"])
    rit = pd.DataFrame([
        [1, "2023-01-10", "Inscripción", "4711 - Comercio al por menor en establecimientos no especializados", None, "2023-01-01", None, "Centro"],
        [2, "2023-02-10", "Inscripción", "4711 - Comercio al por menor en establecimientos no especializados", None, "2023-02-01", None, "Norte"],
        [3, "2022-05-10", "Inscripción", "5611-Expendio a la mesa de comidas preparadas", "5630-Expendio de bebidas alcohólicas para el consumo dentro del establecimiento", "2022-05-01", None, "Centro"],
        [4, "2021-03-10", "Inscripción", "4711 - Comercio al por menor en establecimientos no especializados", "5613 - Expendio de comidas preparadas en cafeterías.", "2021-03-01", None, ""],
        [5, "2020-03-10", "Actualización", "2511 - Fabricación de productos metálicos para uso estructural", None, "2015-01-01", None, None],
        [6, "2019-01-10", "Inscripción", "4719 - Comercio al por menor no especializado", None, "2019-01-01", None, None],
        [6, "2025-06-30", "Cancelación", None, None, None, "2025-06-30", None],
        [7, "2018-01-10", "Inscripción", "9602 - Peluquería y otros tratamientos de belleza", None, "2018-01-01", None, None],
        [7, "2020-01-10", "Cancelación", None, None, None, "2020-01-10", None],
        [7, "2024-01-10", "Inscripción", "9602 - Peluquería y otros tratamientos de belleza", None, "2024-01-01", None, None],
        [8, "2024-02-10", "Inscripción", "5611-Expendio a la mesa", None, None, None, None],
        [8, "2024-03-10", "Anulación", None, None, None, None, None],
        [10, "2022-08-10", "Inscripción", "1081 - Elaboración de productos de panadería", None, "2022-08-01", None, None],
        [11, "2022-08-10", "Inscripción", "4923 - Transporte de carga por carretera", None, "2022-08-01", None, None],
        [12, "2021-08-10", "Inscripción", "0111 - Cultivo de cereales (excepto arroz), legumbres y semillas oleaginosas", None, "2021-08-01", None, None],
        [13, "2023-08-10", "Inscripción", "7020 - Actividades de consultoría de gestión", None, "2023-08-01", None, None],
        [14, "2023-09-10", "Inscripción", "6920 - Actividades de contabilidad", None, "2023-09-01", None, None],
        [15, "2024-09-10", "Inscripción", "5621 - Catering para eventos", None, "2024-09-01", None, None],
        [16, "2024-09-10", "Inscripción", "4771 - Comercio al por menor de prendas de vestir", None, "2024-09-01", None, None],
    ], columns=["id", "fecha", "tramite", "ciiu_0", "ciiu_1", "fecha_inicio", "fecha_cancelacion", "barrio"])
    sedes = pd.DataFrame([
        [15, "Banquetes sede A", "Calle 1 # 2-3", "Centro", "2024-09-01", None],
        [15, "Banquetes sede B", "Carrera 9 # 8-7", "Sur", "2024-10-01", "2025-12-31"],
        [3, "Restaurante Uno", "Calle 5 # 5-5", "Centro", "2022-05-01", None],
    ], columns=["id", "nombre", "direccion", "barrio", "fecha_inicio", "fecha_cancelacion"])
    # ingresos en pesos; UVT 2025 = 49.799 → comercio grande > 2.160.692 UVT ≈ $107.600 millones
    dyp = pd.DataFrame([
        [1, 101, 1001, "2026-03-01", "2025", 150_000_000_000, 90_000_000_000],
        [2, 102, 1002, "2026-03-01", "2025", 150_000_000_000, 60_000_000_000],
        [3, 103, 1003, "2026-03-01", "2025", 900_000_000, 900_000_000],
        [4, 104, 1004, "2026-03-01", "2025", 400_000_000, 400_000_000],
        [5, 105, 1005, "2025-03-01", "2024", 5_000_000_000, 5_000_000_000],
        [5, 106, 1006, "2025-05-01", "2024", 6_000_000_000, 6_000_000_000],      # corrección: reemplaza la anterior
        [5, 107, 1007, "2026-03-01", "2025", 7_000_000_000, 7_000_000_000],
        [5, 108, 1008, "2026-11-01", "2026", 99_000_000_000, 99_000_000_000],    # año incompleto: no se usa
        [11, 111, 1011, "2026-03-01", "2025", 0, 0],
        [12, 112, 1012, "2026-03-01", "2025", 2_000_000_000, 2_000_000_000],
        [14, 114, 1014, "2026-03-01", "2025", 3_000_000_000, 3_000_000_000],
        [15, 115, 1015, "2026-03-01", "2025", 800_000_000, 800_000_000],
        [16, 116, 1016, "2026-03-01", "2025", 100_000_000, 100_000_000],
    ], columns=["id", "union", "consecutivo", "fecha", "ano", "r8", "r10"])
    act = pd.DataFrame([
        [101, "4711 - Comercio al por menor en establecimientos no especializados", 90_000_000_000],
        [102, "4711 - Comercio al por menor en establecimientos no especializados", 60_000_000_000],
        [103, "5611 - Expendio a la mesa de comidas preparadas.", 700_000_000],
        [103, "4711 - Comercio al por menor en establecimientos no especializados", 200_000_000],
        [104, "4711 - Comercio al por menor en establecimientos no especializados", 300_000_000],
        [104, "5613 - Expendio de comidas preparadas en cafeterías", 100_000_000],
        [107, "2511 - Fabricación de productos metálicos para uso estructural", 7_000_000_000],
        [112, "0111 - Cultivo de cereales (excepto arroz), legumbres y semillas oleaginosas", 2_000_000_000],
        [114, "6920 - Actividades de contabilidad", 3_000_000_000],
        [115, "5621 - Catering para eventos", 800_000_000],
        [116, "4771 - Comercio al por menor de prendas de vestir", 100_000_000],
    ], columns=["union", "ciiu", "ingresos"])
    return {"est": est, "rit": rit, "sedes": sedes, "dyp": dyp, "act": act}


# Actividades usadas por el generador de volumen: códigos y títulos de la CIIU Rev. 4 A.C. (DANE, 2022).
_CIIU_VOLUMEN = [
    ("4711", "Comercio al por menor en establecimientos no especializados con surtido compuesto principalmente por alimentos, bebidas o tabaco", 14),
    ("4719", "Comercio al por menor en establecimientos no especializados, con surtido compuesto principalmente por productos diferentes de alimentos (víveres en general), bebidas y tabaco", 3),
    ("4771", "Comercio al por menor de prendas de vestir y sus accesorios (incluye artículos de piel) en establecimientos especializados", 8),
    ("4752", "Comercio al por menor de artículos de ferretería, pinturas y productos de vidrio en establecimientos especializados", 5),
    ("5611", "Expendio a la mesa de comidas preparadas", 9),
    ("5613", "Expendio de comidas preparadas en cafeterías", 5),
    ("5619", "Otros tipos de expendio de comidas preparadas n.c.p.", 3),
    ("5621", "Catering para eventos", 1),
    ("5630", "Expendio de bebidas alcohólicas para el consumo dentro del establecimiento", 4),
    ("1081", "Elaboración de productos de panadería", 3),
    ("9602", "Peluquería y otros tratamientos de belleza", 6),
    ("6920", "Actividades de contabilidad, teneduría de libros, auditoría financiera y asesoría tributaria", 4),
    ("7020", "Actividades de consultoría de gestión", 4),
    ("4923", "Transporte de carga por carretera", 4),
    ("2511", "Fabricación de productos metálicos para uso estructural", 2),
    ("0111", "Cultivo de cereales (excepto arroz), legumbres y semillas oleaginosas", 1),
]


def volumen(n=2000, nombre_municipio="Municipio Demo", semilla=2026):
    """
    n registros SINTÉTICOS reproducibles para revisar la interfaz y medir rendimiento.
    Nombres y documentos son inventados («Empresa sintética 00001», documentos 7xxxxxxxx);
    no se parecen ni se derivan de contribuyentes reales.
    """
    import random
    rnd = random.Random(semilla)
    M = nombre_municipio
    codigos = [c for c, _, p in _CIIU_VOLUMEN for _ in range(p)]
    desc = {c: d for c, d, _ in _CIIU_VOLUMEN}
    est, rit, dyp, act = [], [], [], []
    docs = []
    for i in range(1, n + 1):
        rid = 100000 + i
        if docs and rnd.random() < 0.06:          # misma empresa con varios establecimientos
            doc = rnd.choice(docs[-200:])
        else:
            doc = str(700000000 + i * 7)
            docs.append(doc)
        natural = rnd.random() < 0.45
        posee = rnd.choices(["Si", "No", None], [70, 15, 15])[0]
        est.append([float(rid), f"Establecimiento sintético {i:05d}", doc, doc if rnd.random() < 0.8 else None,
                    "CC" if natural else "NIT", None if natural else f"Empresa sintética {i:05d} S.A.S.",
                    "Nombre" if natural else None, f"Sintético {i:05d}" if natural else None,
                    "Persona Natural" if natural else "Jurídica", "Normal", 1, M, None, "2026-12-09 05:00:00", posee])
        ciiu = rnd.choice(codigos)
        if rnd.random() < 0.88:
            ano = rnd.choices(range(2005, 2027), [1] * 15 + [2, 2, 3, 3, 4, 4, 3])[0]
            ini = f"{ano}-{rnd.randint(1, 12):02d}-{rnd.randint(1, 28):02d}"
            con_ciiu = rnd.random() < 0.75
            rit.append([rid, ini, "Inscripción", f"{ciiu} - {desc[ciiu]}" if con_ciiu else None, None, ini, None, None])
            if rnd.random() < 0.1:
                fin = f"{min(2026, ano + rnd.randint(1, 6))}-{rnd.randint(1, 11):02d}-15"
                rit.append([rid, fin, "Cancelación", None, None, None, fin, None])
        if rnd.random() < 0.55:
            base = rnd.lognormvariate(19.2, 1.6)            # mediana ≈ $220 millones
            if ciiu in ("4711", "4719") and rnd.random() < 0.05:
                base *= 200
            r8 = round(base, -3)
            dyp.append([rid, rid, rid, "2026-03-15", "2025", r8, r8])
            act.append([rid, f"{ciiu} - {desc[ciiu]}", r8])
    cols_est = ["Id Establecimiento", "Nombre del establecimiento", "CedulaNIT del productor", "Numero de documento",
                "Tipo de documento", "Razon Social", "Primer nombre", "Primer apellido", "Naturaleza juridica",
                "Clase de contribuyente", "Numero de establecimientos", "Municipio", "Fecha de edicion",
                "Load Timestamp", "Posee"]
    return {"est": pd.DataFrame(est, columns=cols_est),
            "rit": pd.DataFrame(rit, columns=["id", "fecha", "tramite", "ciiu_0", "ciiu_1", "fecha_inicio",
                                              "fecha_cancelacion", "barrio"]),
            "sedes": pd.DataFrame(columns=["id", "nombre", "direccion", "barrio", "fecha_inicio", "fecha_cancelacion"]),
            "dyp": pd.DataFrame(dyp, columns=["id", "union", "consecutivo", "fecha", "ano", "r8", "r10"]),
            "act": pd.DataFrame(act, columns=["union", "ciiu", "ingresos"])}
