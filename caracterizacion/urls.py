from django.urls import path

from . import views

urlpatterns = [
    path("", views.TableroView.as_view(), name="caracterizacion"),
    path("datos/", views.DatosView.as_view(), name="caracterizacion_datos"),
    path("detalle/", views.DetalleView.as_view(), name="caracterizacion_detalle"),
    path("exportar/", views.ExportarView.as_view(), name="caracterizacion_exportar"),
    path("actualizar/", views.actualizar, name="caracterizacion_actualizar"),
    path("clasificaciones/", views.ClasificacionesView.as_view(), name="caracterizacion_clasificaciones"),
    path("clasificaciones/<int:pk>/decidir/", views.decidir_clasificacion, name="caracterizacion_clasificacion_decidir"),
    path("metodologia/", views.MetodologiaView.as_view(), name="caracterizacion_metodologia"),
]
