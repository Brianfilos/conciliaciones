from django.db import models
from django.conf import settings


class Proceso(models.Model):
    # PROTECT: borrar un municipio o un proceso con datos no debe arrastrar CXC ni ejecuciones.
    municipio = models.ForeignKey("muni.Municipio", on_delete=models.PROTECT, related_name="procesos")
    codigo = models.CharField(max_length=30)
    nombre = models.CharField(max_length=100)
    descripcion = models.TextField(blank=True)
    activo = models.BooleanField(default=True)
    orden = models.IntegerField(default=0)

    class Meta:
        unique_together = [["municipio", "codigo"]]
        ordering = ["orden", "nombre"]

    def __str__(self):
        return f"{self.municipio.nombre} - {self.nombre}"

    def total_registros(self):
        return self.encabezados.count()


class InsumoDefinicion(models.Model):
    TIPO_CHOICES = [("CARGUE", "Cargue por ejecucion"), ("FIJO", "Insumo fijo")]
    proceso = models.ForeignKey(Proceso, on_delete=models.CASCADE, related_name="insumos")
    nombre = models.CharField(max_length=100)
    nombre_campo = models.CharField(max_length=50)
    extensiones = models.CharField(max_length=50, default=".xlsx")
    tipo = models.CharField(max_length=10, choices=TIPO_CHOICES, default="CARGUE")
    requerido = models.BooleanField(default=True)
    orden = models.IntegerField(default=0)

    class Meta:
        ordering = ["orden"]

    def __str__(self):
        return self.nombre


class Ejecucion(models.Model):
    ESTADO_CHOICES = [
        ("PENDIENTE", "Pendiente"), ("EJECUTANDO", "Ejecutando"),
        ("COMPLETADO", "Completado"), ("ERROR", "Error"),
    ]
    proceso = models.ForeignKey(Proceso, on_delete=models.PROTECT, related_name="ejecuciones")
    # PROTECT: borrar un usuario no debe borrar sus ejecuciones (ni, en cascada, las CXC que
    # crearon). A un usuario que ya no trabaja se le desactiva.
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    fecha_inicio = models.DateTimeField(auto_now_add=True)
    fecha_fin = models.DateTimeField(null=True, blank=True)
    estado = models.CharField(max_length=15, choices=ESTADO_CHOICES, default="PENDIENTE")
    registros_nuevos = models.IntegerField(default=0)
    registros_duplicados = models.IntegerField(default=0)
    error_log = models.TextField(blank=True)
    # True cuando la disparó el bot nocturno de SOFINET, no una persona desde "Ejecutar proceso"
    automatico = models.BooleanField(default=False)

    # ── Trazabilidad (ver CUADRAICA_Claude_Markdown/TRAZABILIDAD.md) ─────────
    # Identificador estable para relacionar la ejecución con eventos, exportaciones e informes.
    uuid = models.UUIDField(null=True, blank=True, unique=True, editable=False)
    origen = models.CharField(max_length=10, blank=True)          # GOBS | ARCHIVO | MIXTO
    filtros = models.JSONField(default=dict, blank=True)           # rango de fechas pedido
    datos_al = models.DateTimeField(null=True, blank=True)         # corte de los datos en GOBS
    # [{campo, nombre, sha256, bytes}] o, para GOBS, {campo, filas, huella} (huella de contenido)
    archivos = models.JSONField(default=list, blank=True)
    filas_recibidas = models.IntegerField(null=True, blank=True)
    filas_procesadas = models.IntegerField(null=True, blank=True)
    filas_rechazadas = models.IntegerField(null=True, blank=True)
    duracion_ms = models.IntegerField(null=True, blank=True)
    version_reglas = models.CharField(max_length=20, blank=True)  # huella del código del procesador
    # Totales, conceptos generados, control de cuadre, CIIU sin clasificar… (sin datos personales)
    resumen = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-fecha_inicio"]

    def save(self, *args, **kwargs):
        if self.uuid is None:
            import uuid as _uuid
            self.uuid = _uuid.uuid4()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.proceso} - {self.fecha_inicio:%d/%m/%Y %H:%M} - {self.estado}"


class InsumoEjecucion(models.Model):
    ejecucion = models.ForeignKey(Ejecucion, on_delete=models.CASCADE, related_name="insumos")
    insumo_def = models.ForeignKey(InsumoDefinicion, on_delete=models.CASCADE)
    archivo = models.FileField(upload_to="insumos_ejecucion/")
    nombre_original = models.CharField(max_length=200)


class EncabezadoCXC(models.Model):
    proceso = models.ForeignKey(Proceso, on_delete=models.PROTECT, related_name="encabezados")
    ejecucion = models.ForeignKey(Ejecucion, on_delete=models.PROTECT, related_name="encabezados")
    consecutivo_cxc = models.CharField(max_length=20, db_index=True)
    consecutivo_original = models.CharField(max_length=20, blank=True)
    tipo_documento = models.CharField(max_length=10, blank=True)
    numero_documento = models.CharField(max_length=20, blank=True)
    primer_nombre = models.CharField(max_length=100, blank=True)
    segundo_nombre = models.CharField(max_length=100, blank=True)
    primer_apellido = models.CharField(max_length=100, blank=True)
    segundo_apellido = models.CharField(max_length=100, blank=True)
    razon_social = models.CharField(max_length=200, blank=True)
    fecha_cobro = models.DateField(null=True, blank=True)
    fecha_vencimiento = models.DateField(null=True, blank=True)
    descripcion = models.TextField(blank=True)
    total_a_pagar = models.DecimalField(max_digits=15, decimal_places=2, null=True, blank=True)
    estado_pago = models.CharField(max_length=50, blank=True)
    estado_cxc = models.CharField(max_length=50, blank=True)
    datos_extra = models.JSONField(default=dict, blank=True)

    class Meta:
        unique_together = [["proceso", "consecutivo_cxc"]]
        ordering = ["consecutivo_cxc"]

    def nombre_completo(self):
        if self.razon_social:
            return self.razon_social
        partes = [self.primer_nombre, self.segundo_nombre, self.primer_apellido, self.segundo_apellido]
        return " ".join(p for p in partes if p).strip()


class DetalleCXC(models.Model):
    encabezado = models.ForeignKey(EncabezadoCXC, on_delete=models.CASCADE, related_name="detalles")
    codigo_concepto = models.CharField(max_length=20)
    centro_costo = models.CharField(max_length=120, blank=True)
    cantidad = models.IntegerField(default=1)
    valor_unitario = models.DecimalField(max_digits=15, decimal_places=2, null=True, blank=True)
    valor_total = models.DecimalField(max_digits=15, decimal_places=2, null=True, blank=True)

    class Meta:
        ordering = ["codigo_concepto"]


class EnvioExportacion(models.Model):
    """Registro de cada exportación enviada por correo (los adjuntos contienen datos de contribuyentes)."""
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="envios_exportacion")
    proceso = models.ForeignKey(Proceso, on_delete=models.SET_NULL, null=True, related_name="envios")
    fecha = models.DateTimeField(auto_now_add=True)
    procesos = models.CharField(max_length=300, blank=True)
    destinatarios = models.TextField()
    asunto = models.CharField(max_length=250, blank=True)
    formato = models.CharField(max_length=10)
    filtros = models.TextField(blank=True)
    adjuntos = models.TextField(blank=True)
    ok = models.BooleanField(default=True)
    error = models.CharField(max_length=500, blank=True)

    class Meta:
        ordering = ["-fecha"]

    def __str__(self):
        return f"{self.fecha:%d/%m/%Y %H:%M} · {self.usuario} → {self.destinatarios}"


class EnvioMunicipio(models.Model):
    """Un consecutivo pagado que ya se le entregó al municipio (hoy solo Caldas: los archivos
    SAIMYR). Se guarda por (proceso, consecutivo) y no contra el EncabezadoCXC para que
    sobreviva a «Limpiar proceso» y a las recargas de GOBS. Solo cuenta el primer envío."""
    ORIGEN_CHOICES = [("ARCHIVO", "Carpeta ENVIADOS (carga inicial)"), ("EXPORT", "Exportación desde la app")]
    proceso = models.ForeignKey(Proceso, on_delete=models.PROTECT, related_name="envios_municipio")
    consecutivo_cxc = models.CharField(max_length=20)
    fecha = models.DateTimeField()
    origen = models.CharField(max_length=10, choices=ORIGEN_CHOICES, default="EXPORT")
    archivo = models.CharField(max_length=200, blank=True)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                related_name="+")

    class Meta:
        unique_together = [["proceso", "consecutivo_cxc"]]
        ordering = ["-fecha"]

    def __str__(self):
        return f"{self.proceso} · {self.consecutivo_cxc} · {self.fecha:%d/%m/%Y}"


MENSAJE_CORREO_DEFECTO = ("Se envía {adjuntos} en el sistema de información InOva del municipio de {municipio}, "
                          "con corte al {fecha} a las {hora}.")
DESPEDIDA_CORREO_DEFECTO = "Quedamos atentos a cualquier inquietud. Puedes responder este mensaje."


class ConfiguracionEnvio(models.Model):
    """Textos y firma de los correos con exportaciones. Una sola fila (pk=1), editable por el superusuario."""
    saludo = models.CharField(max_length=120, default="Cordial saludo,")
    mensaje = models.TextField(default=MENSAJE_CORREO_DEFECTO)
    despedida = models.TextField(default=DESPEDIDA_CORREO_DEFECTO, blank=True)
    firma_imagen = models.ImageField(upload_to="firma/", blank=True)
    firma_texto = models.TextField(blank=True)
    actualizado = models.DateTimeField(auto_now=True)
    actualizado_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                        on_delete=models.SET_NULL, related_name="+")

    class Meta:
        verbose_name = "configuración del correo de reportes"

    @classmethod
    def obtener(cls):
        return cls.objects.get_or_create(pk=1)[0]

    def __str__(self):
        return "Configuración del correo de reportes"


class IncidenciaEjecucion(models.Model):
    """Error, rechazo o inconsistencia detectada en una ejecución. Historial: no se edita ni se
    borra al reprocesar (cada ejecución guarda las suyas). Sin datos personales del contribuyente:
    radicado, valores y códigos. El detalle técnico (traceback) solo lo ven superusuarios."""
    CATEGORIAS = [
        ("CONEXION_GOBS", "Error de conexión con GOBS"),
        ("CONEXION_SOFINET", "Error de conexión con SOFINET"),
        ("ARCHIVO_INCORRECTO", "Archivo incorrecto"),
        ("ESTRUCTURA_INVALIDA", "Estructura de archivo inválida"),
        ("COLUMNAS_FALTANTES", "Columnas faltantes"),
        ("CAMPOS_VACIOS", "Campos obligatorios vacíos"),
        ("DATOS_INVALIDOS", "Datos inválidos"),
        ("CIIU_NO_HOMOLOGADO", "CIIU no homologados"),
        ("SAIMYR_FALTANTE", "Conceptos SAIMYR faltantes"),
        ("INCONSISTENCIA_DECLARACION", "Inconsistencias en declaraciones"),
        ("PROCESAMIENTO_ETL", "Errores de procesamiento ETL"),
        ("BASE_DATOS", "Errores de base de datos"),
        ("CONCILIACION", "Errores de conciliación"),
        ("EXPORTACION", "Errores de exportación"),
        ("ENVIO_CORREO", "Errores de envío por correo"),
        ("INTERNO", "Errores internos del aplicativo"),
    ]
    SEVERIDADES = [("CRITICO", "Crítico"), ("ADVERTENCIA", "Advertencia")]

    ejecucion = models.ForeignKey(Ejecucion, on_delete=models.PROTECT, related_name="incidencias")
    categoria = models.CharField(max_length=30, choices=CATEGORIAS, db_index=True)
    severidad = models.CharField(max_length=12, choices=SEVERIDADES, default="ADVERTENCIA")
    fila_origen = models.IntegerField(null=True, blank=True)
    radicado = models.CharField(max_length=30, blank=True, db_index=True)
    vigencia = models.CharField(max_length=10, blank=True)
    periodo = models.CharField(max_length=20, blank=True)
    concepto = models.CharField(max_length=30, blank=True)
    ciiu = models.CharField(max_length=10, blank=True)
    campo = models.CharField(max_length=80, blank=True)
    valor_recibido = models.DecimalField(max_digits=17, decimal_places=2, null=True, blank=True)
    valor_esperado = models.DecimalField(max_digits=17, decimal_places=2, null=True, blank=True)
    diferencia = models.DecimalField(max_digits=17, decimal_places=2, null=True, blank=True)
    descripcion = models.TextField()
    origen = models.CharField(max_length=40, blank=True)   # origen_cuadre.ORIGENES (texto)
    accion = models.TextField(blank=True)
    detalle_tecnico = models.TextField(blank=True)          # solo superusuarios
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["ejecucion_id", "id"]
        indexes = [models.Index(fields=["categoria", "ejecucion"])]

    def __str__(self):
        return f"#{self.ejecucion_id} {self.get_categoria_display()} {self.radicado}"


class Homologacion(models.Model):
    """
    Propuesta de homologación tributaria y su ciclo: solicitada → aprobada / rechazada → aplicada.

    Nada se aplica sin la decisión de un usuario autorizado (homologaciones__aprobar /
    homologaciones__ejecutar). Los datos de la regla (tipo CIIU, códigos SAIMYR) los digita
    quien aprueba con su evidencia: no se copian de otro municipio ni se inventan.
    Historial protegido: no se elimina (PROTECT y sin vista de borrado).
    """
    CIIU, RENGLON = "CIIU", "RENGLON"
    TIPOS = [(CIIU, "Clasificación CIIU"), (RENGLON, "Concepto SAIMYR para un renglón")]
    SOLICITADA, APROBADA, RECHAZADA, APLICADA, REVERTIDA = "SOLICITADA", "APROBADA", "RECHAZADA", "APLICADA", "REVERTIDA"
    ESTADOS = [(SOLICITADA, "Solicitada"), (APROBADA, "Aprobada, sin aplicar"), (RECHAZADA, "Rechazada"),
               (APLICADA, "Aplicada"), (REVERTIDA, "Revertida")]
    ABIERTAS = (SOLICITADA, APROBADA)

    municipio = models.ForeignKey("muni.Municipio", on_delete=models.PROTECT, related_name="homologaciones")
    proceso = models.ForeignKey(Proceso, on_delete=models.PROTECT, null=True, blank=True, related_name="homologaciones")
    propuesta = models.CharField(max_length=30, db_index=True)     # id en simulacion_caldas.PROPUESTAS
    tipo = models.CharField(max_length=10, choices=TIPOS)
    objeto = models.CharField(max_length=20)                       # código CIIU o número de renglón
    titulo = models.CharField(max_length=200)
    confianza = models.CharField(max_length=30, blank=True)
    estado = models.CharField(max_length=12, choices=ESTADOS, default=SOLICITADA, db_index=True)
    municipio_referencia = models.ForeignKey("muni.Municipio", on_delete=models.PROTECT, null=True, blank=True,
                                             related_name="+")
    evidencia = models.TextField(blank=True)
    observaciones = models.TextField(blank=True)
    # CIIU: {"tipo", "tarifa", "descripcion"} · RENGLON: {"signo", "reparto", "codigos": {"I","C","S"}} o {"codigo"}
    parametros = models.JSONField(default=dict, blank=True)
    resultado = models.JSONField(default=dict, blank=True)         # reproceso: antes / después
    solicitado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    solicitado_en = models.DateTimeField(auto_now_add=True)
    decidido_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                     related_name="+")
    decidido_en = models.DateTimeField(null=True, blank=True)
    aplicado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                     related_name="+")
    aplicado_en = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-solicitado_en"]
        verbose_name = "homologación"
        verbose_name_plural = "homologaciones"
        indexes = [models.Index(fields=["municipio", "estado"])]

    def __str__(self):
        return f"{self.municipio} · {self.titulo} ({self.get_estado_display()})"
