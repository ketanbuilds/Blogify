"""Database models for Blogify."""

import calendar
from django.conf import settings
from django.db import models
from django.utils import timezone

from .constants import MAX_BIO_LENGTH, MAX_COMMENT_LENGTH, MAX_TITLE_LENGTH


class Profile(models.Model):
    """Extended user profile storing avatar, bio, and birthday."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='profile',
    )
    avatar = models.ImageField(upload_to='avatars/', blank=True, null=True)
    bio = models.CharField(max_length=MAX_BIO_LENGTH, blank=True, default='')
    date_of_birth = models.DateField(blank=True, null=True)
    updated_at = models.DateTimeField(auto_now=True)

    def is_birthday_today(self, today=None):
        """Return True when today matches the user's birthday (Feb 29 -> Feb 28 in non-leap years)."""
        if not self.date_of_birth:
            return False
        current = today or timezone.localdate()
        dob = self.date_of_birth
        if dob.month == 2 and dob.day == 29 and not calendar.isleap(current.year):
            return current.month == 2 and current.day == 28
        return current.month == dob.month and current.day == dob.day

    def __str__(self):
        return f'Profile({self.user.username})'


class Post(models.Model):
    """Blog post published by an authenticated user."""

    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='posts',
    )
    title = models.CharField(max_length=MAX_TITLE_LENGTH)
    content = models.TextField()
    cover_image = models.ImageField(upload_to='post_covers/', blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    @property
    def word_count(self):
        return len((self.content or '').split())

    @property
    def excerpt(self):
        words = (self.content or '').split()
        if len(words) <= 28:
            return ' '.join(words)
        return ' '.join(words[:28]) + '...'

    def __str__(self):
        return f'{self.title} by {self.author.username}'


class Comment(models.Model):
    """Comment on a blog post."""

    post = models.ForeignKey(Post, on_delete=models.CASCADE, related_name='comments')
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='comments',
    )
    text = models.CharField(max_length=MAX_COMMENT_LENGTH)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at']

    def __str__(self):
        return f'Comment({self.author.username} on Post {self.post_id})'


class PostLike(models.Model):
    """Unique like per user per post."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='post_likes',
    )
    post = models.ForeignKey(Post, on_delete=models.CASCADE, related_name='likes')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['user', 'post'],
                name='unique_user_post_like',
            ),
        ]

    def __str__(self):
        return f'Like({self.user.username} -> Post {self.post_id})'


class PostView(models.Model):
    """Tracks whether a logged-in user has opened/read a post."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='post_views',
    )
    post = models.ForeignKey(Post, on_delete=models.CASCADE, related_name='views')
    viewed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['user', 'post'],
                name='unique_user_post_view',
            ),
        ]

    def __str__(self):
        return f'View({self.user.username} -> Post {self.post_id})'
