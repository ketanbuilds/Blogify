"""DRF serializers shared by both the REST API and HTML views."""

import re
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.files.storage import default_storage
from django.db import transaction
from rest_framework import serializers

from .constants import (
    MAX_BIO_LENGTH,
    MAX_COMMENT_LENGTH,
    MAX_POST_WORDS,
    MAX_TITLE_LENGTH,
    MIN_POST_WORDS,
    MIN_TITLE_LENGTH,
)
from .models import Comment, Post, Profile
from .validators import count_words, validate_birth_date, validate_uploaded_image

User = get_user_model()
USERNAME_PATTERN = re.compile(r'^[A-Za-z0-9_]{3,30}$')


class RegisterSerializer(serializers.Serializer):
    """Validates signup fields and creates User + Profile together."""

    username = serializers.CharField(max_length=30)
    email = serializers.EmailField(required=False, allow_blank=True, default='')
    password = serializers.CharField(write_only=True, min_length=8)
    bio = serializers.CharField(
        max_length=MAX_BIO_LENGTH, required=False, allow_blank=True, default=''
    )
    date_of_birth = serializers.DateField(required=False, allow_null=True, default=None)

    def to_internal_value(self, data):
        # HTML date inputs submit "" when left empty; turn that into None.
        mutable = data.copy() if hasattr(data, 'copy') else dict(data)
        if mutable.get('date_of_birth') == '':
            mutable['date_of_birth'] = None
        return super().to_internal_value(mutable)

    def validate_username(self, value):
        cleaned = value.strip()
        if not USERNAME_PATTERN.match(cleaned):
            raise serializers.ValidationError(
                'Username must be 3-30 characters using only letters, numbers, or underscores.'
            )
        if User.objects.filter(username__iexact=cleaned).exists():
            raise serializers.ValidationError('That username is already taken.')
        return cleaned

    def validate_password(self, value):
        validate_password(value)
        return value

    def validate_bio(self, value):
        return (value or '').strip()

    def validate_date_of_birth(self, value):
        return validate_birth_date(value)

    @transaction.atomic
    def create(self, validated_data):
        bio = validated_data.pop('bio', '')
        dob = validated_data.pop('date_of_birth', None)
        user = User.objects.create_user(
            username=validated_data['username'],
            email=validated_data.get('email', '').strip(),
            password=validated_data['password'],
        )
        profile, _ = Profile.objects.get_or_create(user=user)
        profile.bio = bio
        profile.date_of_birth = dob
        profile.save()
        user.profile = profile
        return user


class LoginSerializer(serializers.Serializer):
    """Validates non-empty login credentials."""

    username = serializers.CharField()
    password = serializers.CharField(write_only=True)


class ProfileSerializer(serializers.ModelSerializer):
    """Reads and updates the logged-in user's own profile."""

    username = serializers.CharField(source='user.username', read_only=True)
    email = serializers.EmailField(source='user.email', required=False, allow_blank=True)
    remove_avatar = serializers.BooleanField(write_only=True, required=False, default=False)
    is_birthday = serializers.SerializerMethodField()

    class Meta:
        model = Profile
        fields = [
            'username',
            'email',
            'avatar',
            'bio',
            'date_of_birth',
            'remove_avatar',
            'is_birthday',
            'updated_at',
        ]
        read_only_fields = ['updated_at']

    def to_internal_value(self, data):
        mutable = data.copy() if hasattr(data, 'copy') else dict(data)
        if mutable.get('date_of_birth') == '':
            mutable['date_of_birth'] = None
        return super().to_internal_value(mutable)

    def get_is_birthday(self, obj):
        return obj.is_birthday_today()

    def validate_bio(self, value):
        return (value or '').strip()

    def validate_date_of_birth(self, value):
        return validate_birth_date(value)

    def validate_avatar(self, value):
        return validate_uploaded_image(value)

    @transaction.atomic
    def update(self, instance, validated_data):
        user_data = validated_data.pop('user', None)
        remove_avatar = validated_data.pop('remove_avatar', False)
        new_avatar = validated_data.get('avatar')
        old_avatar_name = instance.avatar.name if instance.avatar else None

        if user_data and 'email' in user_data:
            instance.user.email = (user_data['email'] or '').strip()
            instance.user.save(update_fields=['email'])

        if remove_avatar and not new_avatar:
            instance.avatar = None

        for attr, val in validated_data.items():
            setattr(instance, attr, val)

        instance.save()

        if old_avatar_name and (remove_avatar or new_avatar):
            if not instance.avatar or instance.avatar.name != old_avatar_name:
                default_storage.delete(old_avatar_name)

        return instance


class CommentSerializer(serializers.ModelSerializer):
    """Validates and formats post comments."""

    author_username = serializers.CharField(source='author.username', read_only=True)
    is_author = serializers.SerializerMethodField()

    class Meta:
        model = Comment
        fields = ['id', 'author_username', 'text', 'created_at', 'is_author']
        read_only_fields = ['id', 'created_at']

    def get_is_author(self, obj):
        request = self.context.get('request')
        return bool(request and request.user.is_authenticated and obj.author_id == request.user.id)

    def validate_text(self, value):
        cleaned = (value or '').strip()
        if not cleaned:
            raise serializers.ValidationError('Comment cannot be empty.')
        if len(cleaned) > MAX_COMMENT_LENGTH:
            raise serializers.ValidationError(
                f'Comment cannot exceed {MAX_COMMENT_LENGTH} characters.'
            )
        return cleaned


class DraftTextSerializer(serializers.Serializer):
    """Validates rough drafts before running polish or quality analysis."""

    title = serializers.CharField(max_length=MAX_TITLE_LENGTH, allow_blank=True, default='')
    content = serializers.CharField()
    has_cover = serializers.BooleanField(required=False, default=False)

    def validate_title(self, value):
        return (value or '').strip()

    def validate_content(self, value):
        cleaned = (value or '').strip()
        words = count_words(cleaned)
        if words < 5:
            raise serializers.ValidationError(
                'Write at least 5 words before checking or polishing your draft.'
            )
        if words > MAX_POST_WORDS:
            raise serializers.ValidationError(
                f'Draft cannot exceed {MAX_POST_WORDS} words (currently {words}).'
            )
        return cleaned


class PostSerializer(serializers.ModelSerializer):
    """Validates and serializes blog posts."""

    author_username = serializers.CharField(source='author.username', read_only=True)
    word_count = serializers.IntegerField(read_only=True)
    reading_minutes = serializers.IntegerField(read_only=True)
    likes_count = serializers.SerializerMethodField()
    comments_count = serializers.SerializerMethodField()
    is_liked = serializers.SerializerMethodField()
    is_viewed = serializers.SerializerMethodField()
    is_author = serializers.SerializerMethodField()
    remove_cover_image = serializers.BooleanField(write_only=True, required=False, default=False)

    class Meta:
        model = Post
        fields = [
            'id',
            'title',
            'content',
            'word_count',
            'reading_minutes',
            'cover_image',
            'remove_cover_image',
            'author_username',
            'likes_count',
            'comments_count',
            'is_liked',
            'is_viewed',
            'is_author',
            'created_at',
            'updated_at',
        ]
        read_only_fields = ['id', 'created_at', 'updated_at']

    def get_likes_count(self, obj):
        return getattr(obj, 'likes_count', obj.likes.count())

    def get_comments_count(self, obj):
        return getattr(obj, 'comments_count', obj.comments.count())

    def get_is_liked(self, obj):
        if hasattr(obj, 'is_liked'):
            return bool(obj.is_liked)
        request = self.context.get('request')
        return bool(
            request and request.user.is_authenticated and obj.likes.filter(user=request.user).exists()
        )

    def get_is_viewed(self, obj):
        if hasattr(obj, 'is_viewed'):
            return bool(obj.is_viewed)
        request = self.context.get('request')
        return bool(
            request and request.user.is_authenticated and obj.views.filter(user=request.user).exists()
        )

    def get_is_author(self, obj):
        request = self.context.get('request')
        return bool(request and request.user.is_authenticated and obj.author_id == request.user.id)

    def validate_title(self, value):
        cleaned = (value or '').strip()
        if len(cleaned) < MIN_TITLE_LENGTH:
            raise serializers.ValidationError(
                f'Title must be at least {MIN_TITLE_LENGTH} characters.'
            )
        if len(cleaned) > MAX_TITLE_LENGTH:
            raise serializers.ValidationError(
                f'Title cannot exceed {MAX_TITLE_LENGTH} characters.'
            )
        return cleaned

    def validate_content(self, value):
        cleaned = (value or '').strip()
        words = count_words(cleaned)
        if words < MIN_POST_WORDS:
            raise serializers.ValidationError(
                f'Post content must be at least {MIN_POST_WORDS} words (currently {words}).'
            )
        if words > MAX_POST_WORDS:
            raise serializers.ValidationError(
                f'Post content cannot exceed {MAX_POST_WORDS} words (currently {words}).'
            )
        return cleaned

    def validate_cover_image(self, value):
        return validate_uploaded_image(value)

    @transaction.atomic
    def create(self, validated_data):
        validated_data.pop('remove_cover_image', None)
        return super().create(validated_data)

    @transaction.atomic
    def update(self, instance, validated_data):
        remove_cover = validated_data.pop('remove_cover_image', False)
        new_cover = validated_data.get('cover_image')
        old_cover_name = instance.cover_image.name if instance.cover_image else None

        if remove_cover and not new_cover:
            instance.cover_image = None

        for attr, val in validated_data.items():
            setattr(instance, attr, val)

        instance.save()

        if old_cover_name and (remove_cover or new_cover):
            if not instance.cover_image or instance.cover_image.name != old_cover_name:
                default_storage.delete(old_cover_name)

        return instance
