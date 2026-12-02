from django.apps import AppConfig


class AccountsConfig(AppConfig):
    name = 'accounts'

    def ready(self):
        from accounts.media_cleanup import register_media_cleanup

        register_media_cleanup()
