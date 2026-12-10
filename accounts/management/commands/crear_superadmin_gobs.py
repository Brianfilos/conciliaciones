"""
Crea el Superadministrador GOBS (rol funcional SUPERADMIN) en la base LOCAL.

    venv\\Scripts\\python.exe manage.py crear_superadmin_gobs
    venv\\Scripts\\python.exe manage.py crear_superadmin_gobs --usuario superadminGOBS --email superadmin@gobs.local

- No es superusuario técnico de Django (is_superuser = False, is_staff = False): administra
  CuadraICA desde Administración, no desde el Django Admin.
- Queda SIN contraseña utilizable. La contraseña se fija después, de forma interactiva y sin
  que quede en el historial ni en logs:
      venv\\Scripts\\python.exe manage.py clave_local --usuarios superadminGOBS
- Solo corre contra una base en localhost. Si el usuario ya existe no cambia nada.
"""
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from accounts.models import CustomUser

HOSTS_LOCALES = {"localhost", "127.0.0.1", "::1", ""}


class Command(BaseCommand):
    help = "Crea el Superadministrador GOBS en la base local (sin contraseña; se fija con clave_local)."

    def add_arguments(self, parser):
        parser.add_argument("--usuario", default="superadminGOBS")
        parser.add_argument("--email", default="superadmin@gobs.local")

    def handle(self, *args, **o):
        db = settings.DATABASES["default"]
        if str(db.get("HOST", "")).strip().lower() not in HOSTS_LOCALES:
            raise CommandError(f"La base no es local (HOST={db.get('HOST')}). No se crea nada.")
        if CustomUser.objects.filter(username=o["usuario"]).exists():
            self.stdout.write(f"{o['usuario']} ya existe: no se cambia nada.")
            return
        if CustomUser.objects.filter(email__iexact=o["email"]).exists():
            raise CommandError(f"Ya hay un usuario con el correo {o['email']}. Use --email.")
        u = CustomUser(username=o["usuario"], email=o["email"], first_name="Superadministrador", last_name="GOBS",
                       rol="SUPERADMIN", municipio=None, is_active=True, is_staff=False, is_superuser=False)
        u.set_unusable_password()
        u.save()
        from auditoria.registro import registrar
        registrar(None, "usuarios", "crear", objeto=u, objeto_repr=u.username, origen="COMANDO",
                  motivo="crear_superadmin_gobs (base local)",
                  cambios=[{"campo": "rol", "antes": "", "despues": "SUPERADMIN"}])
        self.stdout.write(self.style.SUCCESS(
            f"Creado {u.username} (Superadministrador GOBS, sin contraseña).\n"
            f"Fije su contraseña con:  venv\\Scripts\\python.exe manage.py clave_local --usuarios {u.username}"))
