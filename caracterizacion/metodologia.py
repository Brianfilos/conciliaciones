"""Texto de metodología para usuarios finales (tablero y hoja 10_Metodologia del Excel).
Sin SQL, credenciales ni nombres técnicos sensibles."""

PREGUNTAS = [
    ("establecimientos", "¿Cuántos establecimientos comerciales registrados y activos hay, por actividad económica?"),
    ("gastronomia", "¿Cuántos establecimientos gastronómicos registrados y activos hay?"),
    ("comercial", "¿Cuántas grandes superficies, cadenas comerciales y comercios de gran formato hay?"),
    ("tamano", "¿Cuántas micro, pequeñas, medianas y grandes empresas conforman el tejido empresarial identificado?"),
]

SECCIONES = [
    ("Fuente", "Registro tributario municipal en GOBS (registro de contribuyentes, formularios RIT, datos del "
               "establecimiento) y declaraciones anuales de industria y comercio. Lectura de solo lectura; "
               "GOBS no se modifica."),
    ("Periodo y corte", "Cada corte es una foto del registro en la fecha indicada. Los ingresos son los del último "
                        "año gravable completo declarado (el año en curso no se usa porque está incompleto)."),
    ("Unidades de análisis", "Registro tributario: cada registro de GOBS. Establecimiento comercial: registro que "
                             "declara tener establecimiento de comercio en el municipio. Contribuyente: número de "
                             "documento (sin dígito de verificación); varios registros del mismo documento cuentan "
                             "una sola vez. Una actividad secundaria no crea otro establecimiento; una declaración "
                             "no es una empresa."),
    ("Qué se considera registrado", "Todo registro del municipio en GOBS que no esté anulado. Es formalidad "
                                    "tributaria ante el municipio: no acredita registro mercantil ni otras "
                                    "formalidades."),
    ("Qué se considera activo", "«Activo estimado»: el último trámite del RIT es inscripción o actualización y no "
                                "hay cancelación posterior. «Cancelado»: trámite de cancelación o fecha de "
                                "terminación anterior al corte. «Sin estado»: el registro no tiene trámites en el "
                                "RIT. Presentar una declaración no convierte un registro en activo (se informa "
                                "aparte como evidencia). GOBS no contiene una verificación de funcionamiento, por "
                                "eso «activo confirmado» figura como información no disponible."),
    ("Actividad económica", "Actividad principal: la de mayores ingresos gravados en la última declaración anual; si "
                            "no hay declaración, la registrada en el RIT más reciente. Clasificación CIIU Rev. 4 A.C. "
                            "(DANE, 2022)."),
    ("Gastronomía", "Catálogo parametrizable por código CIIU (clases 5611, 5612, 5613, 5619, 5621 y 5629 "
                    "incluidas; bares 5630, panadería industrial 1081 y comercio de alimentos excluidos). El "
                    "catálogo está pendiente de validación municipal y es independiente de las reglas de "
                    "liquidación del ICA. Puede contarse por actividad principal o por cualquier actividad "
                    "registrada; un establecimiento con varias actividades gastronómicas cuenta una vez."),
    ("Grandes superficies, cadenas y gran formato", "No existe en GOBS una clasificación oficial. Solo se cuentan como "
                                                    "confirmadas las clasificaciones aprobadas por un usuario "
                                                    "autorizado con evidencia y fuente. El sistema sugiere candidatos "
                                                    "(cadena: dos o más establecimientos del mismo documento en "
                                                    "comercio o servicios de comida, contando las sedes vigentes cuando la "
                                                    "fuente las trae y, si no, el número declarado en el RIT; "
                                                    "gran superficie: CIIU 4711/4719 "
                                                    "con tamaño estimado mediano o grande; gran formato: comercio con "
                                                    "tamaño estimado grande). Los candidatos se presentan como "
                                                    "«Posibles grandes superficies o cadenas comerciales pendientes "
                                                    "de validación», nunca como resultado definitivo."),
    ("Segmentación empresarial estimada según ingresos declarados en ICA", "Decreto 957 de 2019 (Decreto 1074 de 2015, art. 2.2.1.13.2.2): ingresos por actividades "
                           "ordinarias anuales en UVT, con rangos distintos para manufactura, comercio y servicios. "
                           "Actividades que no son de esos tres sectores usan los rangos de manufactura (parágrafo 2). "
                           "Se usa la UVT del año gravable de los ingresos. Se revisaron las columnas de los reportes únicos de ICA y ninguna separa los ingresos ordinarios. LIMITACIÓN: la declaración de ICA informa "
                           "ingresos ordinarios Y extraordinarios del periodo en todo el país (renglón 8); por eso el "
                           "resultado es una «Segmentación empresarial estimada según ingresos declarados en ICA» y no una certificación legal. No se usan "
                           "empleados, activos, impuesto pagado, retenciones ni pagos."),
    ("Duplicados", "Varias declaraciones del mismo año gravable (correcciones): vale la última presentada. Varios "
                   "registros del mismo documento: un contribuyente. Ingresos de un documento con varias "
                   "declaraciones el mismo año: se toma una (la mayor), nunca la suma."),
    ("Registros excluidos", "Registros anulados. Declaraciones del año en curso para el cálculo de tamaño. Ningún "
                            "registro de origen se elimina ni se modifica."),
    ("Información que requiere validación", "Catálogo gastronómico; candidatos a gran superficie, cadena y gran "
                                            "formato; criterio de actividad para empresas fuera de los tres "
                                            "sectores; tamaño estimado frente a certificaciones de las empresas."),
]

FUENTES_NORMATIVAS = [
    ("Decreto 957 de 2019", "https://www.funcionpublica.gov.co/eva/gestornormativo/norma.php?i=94550"),
    ("UVT 2026 — Resolución DIAN 000238 de 2025",
     "https://normograma.dian.gov.co/dian/compilacion/docs/resolucion_dian_0238_2025.htm"),
    ("CIIU Rev. 4 A.C. (2022) — DANE", "https://www.dane.gov.co/files/sen/nomenclatura/ciiu/CIIU_Rev_4_AC2022.pdf"),
]
