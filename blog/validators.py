"""Shared helpers for validation, safe redirects, quotas, and feed queries."""

from pathlib import Path
from PIL import Image, UnidentifiedImageError
from django.db.models import BooleanField, Count, Exists, OuterRef, Value
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from rest_framework import serializers

from .constants import (
    ALLOWED_IMAGE_EXTENSIONS,
    ALLOWED_IMAGE_FORMATS,
    DAILY_COMMENT_LIMIT,
    DAILY_POST_LIMIT,
    MAX_IMAGE_SIZE_BYTES,
    MAX_IMAGE_SIZE_MB,
)
from .models import Comment, Post, PostLike, PostView


def count_words(text):
    """Count words cleanly via whitespace splitting."""
    return len((text or '').split())


def get_local_day_start():
    """Return timezone-aware midnight for the current local day."""
    return timezone.localtime().replace(hour=0, minute=0, second=0, microsecond=0)


def get_user_daily_counts(user):
    """Return today's post/comment usage and remaining quotas for a user."""
    day_start = get_local_day_start()
    posts_today = Post.objects.filter(author=user, created_at__gte=day_start).count()
    comments_today = Comment.objects.filter(author=user, created_at__gte=day_start).count()
    return {
        'posts_today': posts_today,
        'posts_remaining': max(0, DAILY_POST_LIMIT - posts_today),
        'comments_today': comments_today,
        'comments_remaining': max(0, DAILY_COMMENT_LIMIT - comments_today),
    }


def annotate_posts_queryset(queryset, user):
    """Annotate posts with counts, like status, and viewed status in one query."""
    qs = queryset.select_related('author', 'author__profile').annotate(
        likes_count=Count('likes', distinct=True),
        comments_count=Count('comments', distinct=True),
    )
    if user.is_authenticated:
        return qs.annotate(
            is_liked=Exists(PostLike.objects.filter(user=user, post=OuterRef('pk'))),
            is_viewed=Exists(PostView.objects.filter(user=user, post=OuterRef('pk'))),
        )
    return qs.annotate(
        is_liked=Value(False, output_field=BooleanField()),
        is_viewed=Value(False, output_field=BooleanField()),
    )


def get_safe_redirect_url(request, fallback='home'):
    """Prevent open-redirect attacks by allowing only same-host ?next= URLs."""
    next_url = (request.POST.get('next') or request.GET.get('next') or '').strip()
    if next_url and url_has_allowed_host_and_scheme(
        url=next_url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return next_url
    return reverse(fallback)


def validate_uploaded_image(image_file):
    """Verify uploaded file is a genuine JPG/PNG/WEBP image under the size cap."""
    if not image_file:
        return image_file

    if image_file.size > MAX_IMAGE_SIZE_BYTES:
        raise serializers.ValidationError(
            f'Image size must be {MAX_IMAGE_SIZE_MB} MB or smaller.'
        )

    ext = Path(image_file.name).suffix.lower()
    if ext not in ALLOWED_IMAGE_EXTENSIONS:
        raise serializers.ValidationError(
            'Unsupported image extension. Allowed: .jpg, .jpeg, .png, .webp.'
        )

    try:
        image_file.seek(0)
        with Image.open(image_file) as img:
            img_format = (img.format or '').upper()
            img.verify()
    except (UnidentifiedImageError, OSError, ValueError):
        raise serializers.ValidationError('Uploaded file is not a valid image.')
    finally:
        image_file.seek(0)

    if img_format not in ALLOWED_IMAGE_FORMATS:
        raise serializers.ValidationError(
            'Unsupported image format. Please upload a valid JPG, PNG, or WEBP image.'
        )

    return image_file


def validate_birth_date(value):
    """Reject future or unrealistic birth dates."""
    if value is None:
        return None
    today = timezone.localdate()
    if value > today:
        raise serializers.ValidationError('Date of birth cannot be in the future.')
    if today.year - value.year > 120:
        raise serializers.ValidationError('Please enter a valid date of birth.')
    return value


def flatten_serializer_errors(errors):
    """Convert DRF serializer errors dict into simple user-friendly strings."""
    messages = []
    for field, errs in errors.items():
        text = ' '.join(str(e) for e in (errs if isinstance(errs, list) else [errs]))
        if field == 'non_field_errors' or field == 'detail':
            messages.append(text)
        else:
            label = field.replace('_', ' ').capitalize()
            messages.append(f'{label}: {text}')
    return messages
