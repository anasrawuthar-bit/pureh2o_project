import sys

import django


def apply_runtime_compat_patches():
    """Apply targeted runtime patches for known Django/DRF incompatibilities."""
    _patch_django_template_context_copy()
    _patch_drf_format_suffix_converter_registration()


def _patch_django_template_context_copy():
    if sys.version_info < (3, 14) or django.VERSION >= (5, 0):
        return

    from django.template.context import BaseContext

    if getattr(BaseContext.__copy__, '__module__', '') != 'django.template.context':
        return

    def _base_context_copy(self):
        duplicate = self.__class__.__new__(self.__class__)
        duplicate.__dict__.update(self.__dict__)
        duplicate.dicts = self.dicts[:]
        return duplicate

    BaseContext.__copy__ = _base_context_copy


def _patch_drf_format_suffix_converter_registration():
    if django.VERSION < (6, 0):
        return

    try:
        import django.urls.converters as django_converters
        import rest_framework.urlpatterns as drf_urlpatterns
    except ImportError:
        return

    if getattr(drf_urlpatterns.register_converter, '_pureh2o_drf_compat', False):
        return

    original_register_converter = django_converters.register_converter

    def _register_converter_with_drf_compat(converter, type_name):
        # DRF <= 3.14 may register the same suffix converter more than once.
        if type_name.startswith('drf_format_suffix') and (
            type_name in django_converters.REGISTERED_CONVERTERS
            or type_name in django_converters.DEFAULT_CONVERTERS
        ):
            return
        return original_register_converter(converter, type_name)

    _register_converter_with_drf_compat._pureh2o_drf_compat = True
    django_converters.register_converter = _register_converter_with_drf_compat
    drf_urlpatterns.register_converter = _register_converter_with_drf_compat
