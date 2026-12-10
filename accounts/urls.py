from django.urls import path
from . import views, views_admin

urlpatterns = [
    path('login/', views.LoginView.as_view(), name='login'),
    path('logout/', views.LogoutView.as_view(), name='logout'),
    path('home/', views.HomeView.as_view(), name='home'),
    path('perfil/', views.PerfilView.as_view(), name='perfil'),
    # Recuperación y cambio de contraseña
    path('recuperar/', views.RecuperarPasswordView.as_view(), name='password_reset'),
    path('cambiar-password/', views.CambiarPasswordView.as_view(), name='cambiar_password'),
    # Administración de usuarios (superusuario)
    path('usuarios/', views.UsuariosListaView.as_view(), name='usuarios'),
    path('usuarios/nuevo/', views.UsuarioCrearView.as_view(), name='usuario_nuevo'),
    path('usuarios/<int:pk>/', views.UsuarioEditarView.as_view(), name='usuario_editar'),
    path('usuarios/<int:pk>/accion/', views.UsuarioAccionView.as_view(), name='usuario_accion'),

    # Centro de administración (Superadministrador GOBS y roles autorizados)
    path('municipio-activo/', views_admin.CambiarMunicipioView.as_view(), name='cambiar_municipio'),
    path('administracion/', views_admin.CentroView.as_view(), name='admin_centro'),
    path('administracion/municipios/', views_admin.MunicipiosView.as_view(), name='admin_municipios'),
    path('administracion/municipios/nuevo/', views_admin.MunicipioFormView.as_view(), name='admin_municipio_nuevo'),
    path('administracion/municipios/<int:pk>/', views_admin.MunicipioFormView.as_view(), name='admin_municipio_form'),
    path('administracion/roles/', views_admin.RolesView.as_view(), name='admin_roles'),
    path('administracion/roles/nuevo/', views_admin.RolView.as_view(), name='admin_rol_nuevo'),
    path('administracion/roles/<int:pk>/', views_admin.RolView.as_view(), name='admin_rol'),
    path('administracion/homologaciones/', views_admin.HomologacionesView.as_view(), name='admin_homologaciones'),
    path('administracion/homologaciones/<int:pk>/', views_admin.HomologacionView.as_view(), name='admin_homologacion'),
    path('administracion/comparar/', views_admin.CompararView.as_view(), name='admin_comparar'),
]
