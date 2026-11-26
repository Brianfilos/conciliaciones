from django.urls import path
from . import views, views_envio, views_reporteria

urlpatterns = [
    path("procesos/", views.ProcesoListView.as_view(), name="proceso_list"),
    path("ejecutar/<int:proceso_id>/", views.EjecutarProcesoView.as_view(), name="ejecutar_proceso"),
    path("historial/", views.HistorialView.as_view(), name="historial"),
    path("reporteria/", views_reporteria.ReporteriaView.as_view(), name="reporteria"),
    path("reporteria/datos/", views_reporteria.ReporteriaDatosView.as_view(), name="reporteria_datos"),
    path("reporteria/buscar/", views_reporteria.ReporteriaBuscarView.as_view(), name="reporteria_buscar"),
    path("reporteria/unicos/<int:proceso_id>/", views_reporteria.ReporteUnicosView.as_view(), name="reporteria_unicos"),
    path("reporteria/exportar-completo/", views_reporteria.ExportarCompletoView.as_view(), name="reporteria_exportar_completo"),
    path("dashboard/<int:proceso_id>/", views.DashboardView.as_view(), name="dashboard"),
    path("exportar/<int:proceso_id>/", views.ExportarView.as_view(), name="exportar"),
    path("buscar-cuenta/", views.BuscarCuentaView.as_view(), name="buscar_cuenta"),
    path("exportar-seleccion/", views.ExportarSeleccionView.as_view(), name="exportar_seleccion"),
    path("exportar/<int:proceso_id>/correo/", views_envio.EnviarExportacionView.as_view(), name="exportar_correo"),
    path("envio/agregar/<int:proceso_id>/", views_envio.AgregarAlEnvioView.as_view(), name="envio_agregar"),
    path("envio/quitar/", views_envio.QuitarDelEnvioView.as_view(), name="envio_quitar"),
    path("configuracion/correo/", views_envio.ConfigCorreoView.as_view(), name="config_correo"),
    path("configuracion/correo/vista-previa/", views_envio.ConfigCorreoVistaView.as_view(), name="config_correo_vista"),
    path("progreso/<int:ejecucion_id>/", views.ejecutar_progreso, name="ejecutar_progreso"),
    path("status/<int:ejecucion_id>/", views.ejecucion_status, name="ejecucion_status"),
    path("limpiar/<int:proceso_id>/", views.LimpiarProcesoView.as_view(), name="limpiar_proceso"),
]
