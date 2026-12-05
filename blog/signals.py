"""Signals to ensure every User has a Profile and delete removed media files."""

from django.conf import settings
from django.core.files.storage import default_storage
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from .models import Post, Profile


def delete_stored_file(file_field):
    """Safely delete an uploaded file from storage if present."""
    if file_field and file_field.name:
        default_storage.delete(file_field.name)


@receiver(post_save, sender=settings.AUTH_USER_MODEL)
def create_user_profile(sender, instance, created, **kwargs):
    """Automatically create a Profile whenever a User is created."""
    if created:
        Profile.objects.get_or_create(user=instance)


@receiver(post_delete, sender=Profile)
def delete_profile_avatar(sender, instance, **kwargs):
    delete_stored_file(instance.avatar)


@receiver(post_delete, sender=Post)
def delete_post_cover(sender, instance, **kwargs):
    delete_stored_file(instance.cover_image)
