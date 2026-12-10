from django.apps import AppConfig


class AccountsConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'accounts'
    verbose_name = 'Cuentas de Usuario'

    def ready(self):
        from django.db.models.signals import post_save
        from . import roles
        post_save.connect(roles.sincronizar_grupo, sender='accounts.CustomUser',
                          dispatch_uid='accounts.sincronizar_grupo')
