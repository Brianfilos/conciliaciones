from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static

urlpatterns = [
    path(settings.ADMIN_URL, admin.site.urls),
    path('', include('accounts.urls')),
    path('', include('muni.urls')),
    path('etl/', include('etl.urls')),
    path('auditoria/', include('auditoria.urls')),
    path('caracterizacion/', include('caracterizacion.urls')),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
