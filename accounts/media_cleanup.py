"""Automatic storage cleanup for uploaded media files on delete or replace."""

from functools import partial

from django.db.models.signals import post_delete, pre_save


def _delete_storage_file(model_cls, field_name, storage, file_name, exclude_pk=None):
    """Delete ``file_name`` from ``storage`` if no other row still references it."""
    if not file_name:
        return
    qs = model_cls.objects.filter(**{field_name: file_name})
    if exclude_pk is not None:
        qs = qs.exclude(pk=exclude_pk)
    if qs.exists():
        return
    try:
        if storage.exists(file_name):
            storage.delete(file_name)
    except Exception:
        pass


def _handle_post_delete(sender, instance, field_name, **kwargs):
    file_field = getattr(instance, field_name, None)
    if file_field and getattr(file_field, 'name', ''):
        _delete_storage_file(sender, field_name, file_field.storage, file_field.name)


def _handle_pre_save(sender, instance, field_name, **kwargs):
    if not instance.pk:
        return
    old_name = (
        sender.objects.filter(pk=instance.pk)
        .values_list(field_name, flat=True)
        .first()
    )
    if not old_name:
        return
    new_field = getattr(instance, field_name, None)
    new_name = getattr(new_field, 'name', '') if new_field else ''
    if old_name != new_name:
        storage = new_field.storage if new_field else sender._meta.get_field(field_name).storage
        _delete_storage_file(sender, field_name, storage, old_name, exclude_pk=instance.pk)


def register_media_cleanup():
    """Connect post_delete and pre_save file cleanup signals for all media models."""
    from accounts.models import AppRelease, GalleryPhoto, SupportSettings, User, WebsiteProduct
    from products.models import Product, ProductVariant

    targets = [
        (User, 'logo'),
        (SupportSettings, 'company_logo_file'),
        (WebsiteProduct, 'image'),
        (GalleryPhoto, 'image'),
        (AppRelease, 'apk_file'),
        (Product, 'image'),
        (ProductVariant, 'image'),
    ]

    for model_cls, field_name in targets:
        uid_base = f'media_cleanup_{model_cls._meta.label_lower}_{field_name}'
        post_delete.connect(
            partial(_handle_post_delete, field_name=field_name),
            sender=model_cls,
            weak=False,
            dispatch_uid=f'{uid_base}_delete',
        )
        pre_save.connect(
            partial(_handle_pre_save, field_name=field_name),
            sender=model_cls,
            weak=False,
            dispatch_uid=f'{uid_base}_replace',
        )
