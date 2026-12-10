"""
Contraseña de desarrollo para revisar CuadraICA en local.

    venv\\Scripts\\python.exe manage.py clave_local
    venv\\Scripts\\python.exe manage.py clave_local --usuarios adminCaldas filosdev

La contraseña se teclea en la consola (getpass: no se ve ni queda en el historial ni en
logs) y se guarda con el hash de Django. Solo corre contra una base en localhost; en
cualquier otro servidor se niega. No crea ni borra usuarios, no cambia roles, municipio ni
historial: solo la contraseña, quita la temporal y limpia los intentos fallidos de esos
usuarios. Queda un evento de auditoría por usuario (sin la contraseña).
"""
import getpass

from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from accounts.models import CustomUser, IntentoLogin

POR_DEFECTO = ["adminCaldas", "adminEnvigado", "adminSabaneta", "adminCopa", "adminEstrella"]
HOSTS_LOCALES = {"localhost", "127.0.0.1", "::1", ""}


class Command(BaseCommand):
    help = "Fija una contraseña de desarrollo (solo base local) para los administradores municipales y el superusuario."

    def add_arguments(self, parser):
        parser.add_argument("--usuarios", nargs="+", help="Por defecto: los 5 administradores municipales y los superusuarios activos.")

    def handle(self, *args, **o):
        db = settings.DATABASES["default"]
        if str(db.get("HOST", "")).strip().lower() not in HOSTS_LOCALES:
            raise CommandError(f"La base no es local (HOST={db.get('HOST')}). No se cambia nada.")

        nombres = o["usuarios"] or POR_DEFECTO + list(
            CustomUser.objects.filter(is_superuser=True, is_active=True).values_list("username", flat=True))
        usuarios = list(CustomUser.objects.filter(username__in=nombres).select_related("municipio"))
        faltan = set(nombres) - {u.username for u in usuarios}
        if faltan:
            self.stdout.write(self.style.WARNING(f"No existen en la base local (no se crean): {', '.join(sorted(faltan))}"))
        if not usuarios:
            raise CommandError("Ningún usuario para actualizar.")

        self.stdout.write(f"Base: {db.get('NAME')} en {db.get('HOST') or 'localhost'}")
        for u in usuarios:
            self.stdout.write(f"  {u.username:15} {getattr(u.municipio, 'nombre', '—'):22} "
                              f"{'superusuario' if u.is_superuser else u.rol}{'' if u.is_active else '  (INACTIVO)'}")

        clave = getpass.getpass("Contraseña de desarrollo: ")
        if clave != getpass.getpass("Repítela: "):
            raise CommandError("No coinciden. No se cambió nada.")
        try:
            validate_password(clave, usuarios[0])
        except ValidationError as e:
            raise CommandError("La contraseña no es válida: " + " ".join(e.messages))

        from auditoria.registro import registrar
        for u in usuarios:
            u.set_password(clave)
            u.password_temporal = ""
            u.password_temporal_expira = None
            u.debe_cambiar_password = False
            u.save(update_fields=["password", "password_temporal", "password_temporal_expira", "debe_cambiar_password"])
            registrar(None, "usuarios", "clave_desarrollo_local", tipo="SEGURIDAD", origen="COMANDO",
                      objeto=u, objeto_repr=u.username, municipio=u.municipio)
        IntentoLogin.objects.filter(usuario__in=[u.username.lower() for u in usuarios]).delete()
        self.stdout.write(self.style.SUCCESS(f"Listo: {len(usuarios)} usuarios. Ya puedes ingresar en http://127.0.0.1:8000/"))
