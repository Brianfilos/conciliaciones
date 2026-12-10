"""
Caracterización empresarial y comercial del municipio (reportería).

Todo lo de este módulo es DERIVADO y de solo lectura frente a GOBS:
- `CorteCaracterizacion` + `RegistroEmpresarial` + `ActividadRegistro`: foto (corte) del registro
  tributario de GOBS, con solo las columnas necesarias. Se reemplaza con cada corte nuevo; nunca
  se escribe en GOBS ni en las tablas de conciliación (EncabezadoCXC / DetalleCXC).
- `ClasificacionActividad`, `ReglaTamano`, `ValorUVT`: parámetros versionados de reportería.
  Están SEPARADOS de las reglas de liquidación ICA (muni.CIIUMunicipio, conceptos, homologaciones):
  cambiar un parámetro de aquí no cambia ningún valor tributario.
- `ClasificacionComercial`: clasificación manual (gran superficie, cadena, gran formato) con
  evidencia, responsable y aprobación. Nada se confirma automáticamente.

Ver CUADRAICA_Claude_Markdown/METODOLOGIA_CARACTERIZACION.md.
"""
from django.conf import settings
from django.db import models


class CorteCaracterizacion(models.Model):
    EJECUTANDO, COMPLETADO, ERROR = "EJECUTANDO", "COMPLETADO", "ERROR"
    ESTADOS = [(EJECUTANDO, "En construcción"), (COMPLETADO, "Completado"), (ERROR, "Error")]

    municipio = models.ForeignKey("muni.Municipio", on_delete=models.PROTECT, related_name="cortes_caracterizacion")
    creado = models.DateTimeField(auto_now_add=True)
    fecha_corte = models.DateField()
    datos_al = models.DateTimeField(null=True, blank=True)       # última carga de los datos en GOBS
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                related_name="+")
    estado = models.CharField(max_length=12, choices=ESTADOS, default=EJECUTANDO)
    fuente = models.CharField(max_length=20, default="GOBS")      # GOBS | SINTETICO (pruebas)
    version_reglas = models.CharField(max_length=40, blank=True)
    # Disponibilidad de variables y conteos de calidad (sin datos personales)
    resumen = models.JSONField(default=dict, blank=True)
    error = models.TextField(blank=True)
    duracion_ms = models.IntegerField(null=True, blank=True)

    class Meta:
        ordering = ["-creado"]
        verbose_name = "corte de caracterización"
        verbose_name_plural = "cortes de caracterización"

    def __str__(self):
        return f"{self.municipio} · corte {self.fecha_corte:%d/%m/%Y} ({self.get_estado_display()})"


class RegistroEmpresarial(models.Model):
    """Un registro tributario de GOBS (`Id Establecimiento`) en un corte. Ver unidades de análisis
    en la metodología: contribuyente = documento normalizado; establecimiento comercial = registro
    que declara tener establecimiento de comercio en el municipio."""
    ACTIVO, CANCELADO, ANULADO, SIN_ESTADO = "ACTIVO", "CANCELADO", "ANULADO", "SIN_ESTADO"
    ESTADOS = [(ACTIVO, "Registrado sin cancelación (activo estimado)"), (CANCELADO, "Cancelado"),
               (ANULADO, "Registro anulado"), (SIN_ESTADO, "Sin estado informado")]

    corte = models.ForeignKey(CorteCaracterizacion, on_delete=models.CASCADE, related_name="registros")
    id_registro = models.CharField(max_length=30)
    documento = models.CharField(max_length=20, blank=True)          # solo dígitos, sin DV
    tipo_documento = models.CharField(max_length=30, blank=True)
    nombre = models.CharField(max_length=200, blank=True)
    nombre_comercial = models.CharField(max_length=200, blank=True)
    naturaleza = models.CharField(max_length=40, blank=True)
    clase_contribuyente = models.CharField(max_length=60, blank=True)
    posee_establecimiento = models.CharField(max_length=2, blank=True)   # SI | NO | ""
    notifica_en_municipio = models.BooleanField(null=True)
    estado = models.CharField(max_length=12, choices=ESTADOS, default=SIN_ESTADO)
    estado_evidencia = models.CharField(max_length=120, blank=True)
    ultimo_tramite = models.CharField(max_length=20, blank=True)
    fecha_ultimo_tramite = models.DateField(null=True, blank=True)
    fecha_inicio = models.DateField(null=True, blank=True)
    fecha_cancelacion = models.DateField(null=True, blank=True)
    barrio = models.CharField(max_length=120, blank=True)
    sedes = models.IntegerField(null=True, blank=True)
    establecimientos_declarados = models.IntegerField(null=True, blank=True)
    ciiu_principal = models.CharField(max_length=4, blank=True)
    ciiu_principal_desc = models.CharField(max_length=250, blank=True)
    ciiu_origen = models.CharField(max_length=10, blank=True)           # ICA | RIT | ""
    ano_ingresos = models.IntegerField(null=True, blank=True)
    ingresos_totales = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)    # renglón 8
    ingresos_municipio = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)  # renglón 10
    declaro_reciente = models.BooleanField(default=False)

    class Meta:
        unique_together = [["corte", "id_registro"]]
        indexes = [models.Index(fields=["corte", "estado"]), models.Index(fields=["corte", "ciiu_principal"]),
                   models.Index(fields=["corte", "documento"])]


class ActividadRegistro(models.Model):
    ICA, RIT = "ICA", "RIT"
    registro = models.ForeignKey(RegistroEmpresarial, on_delete=models.CASCADE, related_name="actividades")
    ciiu = models.CharField(max_length=4)
    descripcion = models.CharField(max_length=250, blank=True)
    origen = models.CharField(max_length=10)
    principal = models.BooleanField(default=False)
    ingresos = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    ano = models.IntegerField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=["ciiu"])]


class ClasificacionActividad(models.Model):
    """Catálogo de reportería por CIIU (hoy: gastronomía). municipio=None → aplica a todos,
    salvo que el municipio tenga su propia fila para ese código."""
    PROPUESTA, VALIDADA, RECHAZADA = "PROPUESTA", "VALIDADA", "RECHAZADA"
    ESTADOS = [(PROPUESTA, "Propuesta, pendiente de validación"), (VALIDADA, "Validada"), (RECHAZADA, "Rechazada")]

    municipio = models.ForeignKey("muni.Municipio", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    grupo = models.CharField(max_length=20, default="GASTRONOMIA")
    ciiu = models.CharField(max_length=4)
    descripcion_oficial = models.CharField(max_length=250)
    categoria = models.CharField(max_length=80)
    incluida = models.BooleanField(default=True)
    justificacion = models.TextField(blank=True)
    version_ciiu = models.CharField(max_length=40, default="CIIU Rev. 4 A.C. (2022)")
    vigente_desde = models.DateField()
    fuente = models.CharField(max_length=300, blank=True)
    estado_validacion = models.CharField(max_length=10, choices=ESTADOS, default=PROPUESTA)
    actualizado = models.DateTimeField(auto_now=True)
    actualizado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                        related_name="+")

    class Meta:
        unique_together = [["municipio", "grupo", "ciiu"]]
        ordering = ["grupo", "ciiu"]
        verbose_name = "clasificación de actividad (reportería)"
        verbose_name_plural = "clasificaciones de actividad (reportería)"

    def __str__(self):
        return f"{self.grupo} {self.ciiu} · {self.categoria} ({'incluida' if self.incluida else 'excluida'})"


class ReglaTamano(models.Model):
    """Rango de ingresos por actividades ordinarias anuales (UVT) por sector y tamaño."""
    SECTORES = [("MANUFACTURA", "Manufacturero"), ("SERVICIOS", "Servicios"), ("COMERCIO", "Comercio")]
    TAMANOS = [("MICRO", "Microempresa"), ("PEQUENA", "Pequeña empresa"), ("MEDIANA", "Mediana empresa"),
               ("GRANDE", "Gran empresa")]

    sector = models.CharField(max_length=12, choices=SECTORES)
    tamano = models.CharField(max_length=10, choices=TAMANOS)
    limite_inferior = models.DecimalField(max_digits=14, decimal_places=2, default=0)   # exclusivo (> )
    limite_superior = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)  # inclusivo (<=)
    unidad = models.CharField(max_length=10, default="UVT")
    vigente_desde = models.DateField()
    vigente_hasta = models.DateField(null=True, blank=True)
    fuente_normativa = models.CharField(max_length=300)
    actualizado = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["sector", "limite_inferior"]
        verbose_name = "regla de tamaño empresarial"
        verbose_name_plural = "reglas de tamaño empresarial"

    def __str__(self):
        return f"{self.get_sector_display()} · {self.get_tamano_display()}"


class ValorUVT(models.Model):
    ano = models.IntegerField(unique=True)
    valor = models.DecimalField(max_digits=10, decimal_places=2)
    fuente = models.CharField(max_length=200)

    class Meta:
        ordering = ["-ano"]
        verbose_name = "valor UVT"
        verbose_name_plural = "valores UVT"

    def __str__(self):
        return f"UVT {self.ano}: {self.valor}"


class ClasificacionComercial(models.Model):
    """Gran superficie / cadena / gran formato. Solo cuenta como confirmada si un usuario
    autorizado la aprueba con evidencia. Sin vista de borrado: el historial se conserva."""
    GRAN_SUPERFICIE, CADENA, GRAN_FORMATO = "GRAN_SUPERFICIE", "CADENA", "GRAN_FORMATO"
    CATEGORIAS = [(GRAN_SUPERFICIE, "Gran superficie"), (CADENA, "Cadena comercial"),
                  (GRAN_FORMATO, "Comercio de gran formato")]
    SUGERIDA, CONFIRMADA, RECHAZADA = "SUGERIDA", "CONFIRMADA", "RECHAZADA"
    ESTADOS = [(SUGERIDA, "Pendiente de validación"), (CONFIRMADA, "Confirmada"), (RECHAZADA, "Rechazada")]

    municipio = models.ForeignKey("muni.Municipio", on_delete=models.PROTECT, related_name="+")
    documento = models.CharField(max_length=20)
    id_registro = models.CharField(max_length=30, blank=True)   # vacío = aplica a la empresa
    nombre_referencia = models.CharField(max_length=200, blank=True)
    categoria = models.CharField(max_length=16, choices=CATEGORIAS)
    estado = models.CharField(max_length=10, choices=ESTADOS, default=SUGERIDA, db_index=True)
    motivo = models.TextField()
    evidencia = models.TextField()
    fuente = models.CharField(max_length=200)
    solicitado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    solicitado_en = models.DateTimeField(auto_now_add=True)
    decidido_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                     related_name="+")
    decidido_en = models.DateTimeField(null=True, blank=True)
    observacion_decision = models.TextField(blank=True)

    class Meta:
        ordering = ["-solicitado_en"]
        indexes = [models.Index(fields=["municipio", "categoria", "estado"])]
        verbose_name = "clasificación comercial"
        verbose_name_plural = "clasificaciones comerciales"

    def __str__(self):
        return f"{self.get_categoria_display()} · {self.get_estado_display()}"
