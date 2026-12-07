"""HTML views for Blogify, reusing the same DRF serializers and validation rules."""

from django.contrib import messages
from django.contrib.auth import authenticate, get_user_model, login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import PasswordChangeView
from django.contrib.messages.views import SuccessMessageMixin
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.utils import timezone
from django.views.decorators.http import require_POST

from .constants import (
    DAILY_COMMENT_LIMIT,
    DAILY_POLISH_LIMIT,
    DAILY_POST_LIMIT,
    MAX_BIO_LENGTH,
    MAX_COMMENT_LENGTH,
    MAX_IMAGE_SIZE_MB,
    MAX_POST_WORDS,
    MAX_TITLE_LENGTH,
    MIN_POST_WORDS,
    MIN_TITLE_LENGTH,
    POSTS_PER_PAGE,
)
from .models import Comment, PolishUsage, Post, PostLike, PostView, Profile
from .serializers import (
    CommentSerializer,
    DraftTextSerializer,
    PostSerializer,
    ProfileSerializer,
    RegisterSerializer,
)
from .services import PolishServiceError, analyze_blog_draft, polish_blog_draft
from .validators import (
    annotate_posts_queryset,
    flatten_serializer_errors,
    get_safe_redirect_url,
    get_user_daily_counts,
)

User = get_user_model()


def _build_form_payload(request, file_field):
    """Drop empty browser file strings from POST before merging uploaded files."""
    payload = request.POST.dict()
    payload.pop(file_field, None)
    payload.update(request.FILES.dict())
    return payload


def _handle_draft_action(request, action, title, content, has_cover):
    """Run quality check or LLM polish on a draft without saving to the database."""
    if action == 'analyze':
        if not (content or '').strip():
            return None, title, content, ['Content: Write some text before checking quality.']
        return analyze_blog_draft(title, content, has_cover=has_cover), title, content, []

    if action == 'polish':
        quota = get_user_daily_counts(request.user)
        if quota['polishes_today'] >= DAILY_POLISH_LIMIT:
            return (
                None,
                title,
                content,
                [f'Daily polish limit reached ({DAILY_POLISH_LIMIT} polishes/day).'],
            )
        serializer = DraftTextSerializer(data={'title': title, 'content': content})
        if not serializer.is_valid():
            return None, title, content, flatten_serializer_errors(serializer.errors)
        try:
            polished = polish_blog_draft(
                serializer.validated_data['title'],
                serializer.validated_data['content'],
            )
            PolishUsage.objects.create(user=request.user)
            new_title = polished['title']
            new_content = polished['content']
            report = analyze_blog_draft(new_title, new_content, has_cover=has_cover)
            messages.success(request, 'Draft polished. Review the text and publish when ready.')
            return report, new_title, new_content, []
        except PolishServiceError as exc:
            return None, title, content, [str(exc)]

    return None, title, content, []


def _post_form_limits():
    return {
        'min_title': MIN_TITLE_LENGTH,
        'max_title': MAX_TITLE_LENGTH,
        'min_words': MIN_POST_WORDS,
        'max_words': MAX_POST_WORDS,
        'max_image_mb': MAX_IMAGE_SIZE_MB,
        'daily_polish_limit': DAILY_POLISH_LIMIT,
    }


def _base_context(request):
    """Share navbar quota and birthday banner state across templates."""
    if not request.user.is_authenticated:
        return {'quota': None, 'show_birthday': False}

    profile, _ = Profile.objects.get_or_create(user=request.user)
    today_str = timezone.localdate().isoformat()
    show_birthday = (
        profile.is_birthday_today()
        and request.session.get('bday_dismissed_date') != today_str
    )
    return {
        'user_profile': profile,
        'quota': get_user_daily_counts(request.user),
        'daily_post_limit': DAILY_POST_LIMIT,
        'show_birthday': show_birthday,
    }


def home_view(request):
    """Show newest posts to guests, and unread posts first to logged-in users."""
    qs = annotate_posts_queryset(Post.objects.all(), request.user)
    query = (request.GET.get('q') or '').strip()
    if query:
        qs = qs.filter(
            Q(title__icontains=query)
            | Q(content__icontains=query)
            | Q(author__username__icontains=query)
        )

    if request.user.is_authenticated:
        qs = qs.order_by('is_viewed', '-created_at')
    else:
        qs = qs.order_by('-created_at')

    page_obj = Paginator(qs, POSTS_PER_PAGE).get_page(request.GET.get('page'))
    return render(
        request,
        'home.html',
        {**_base_context(request), 'page_obj': page_obj, 'query': query},
    )


def post_detail_view(request, pk):
    """Show one post and mark it viewed for the logged-in reader."""
    post = get_object_or_404(
        annotate_posts_queryset(Post.objects.all(), request.user), pk=pk
    )
    if request.user.is_authenticated:
        PostView.objects.get_or_create(user=request.user, post=post)
        post.is_viewed = True

    comments = post.comments.select_related('author', 'author__profile').all()
    context = {
        **_base_context(request),
        'post': post,
        'comments': comments,
        'max_comment_length': MAX_COMMENT_LENGTH,
        'daily_comment_limit': DAILY_COMMENT_LIMIT,
    }
    return render(request, 'post_detail.html', context)


@login_required
def create_post_view(request):
    """Create a post, or run quality check / polish on the draft first."""
    quota = get_user_daily_counts(request.user)
    if quota['posts_today'] >= DAILY_POST_LIMIT:
        messages.error(
            request,
            f'Daily post limit reached ({DAILY_POST_LIMIT} posts/day). Come back tomorrow.',
        )
        return redirect('home')

    errors = []
    quality_report = None
    form_data = {'title': '', 'content': ''}

    if request.method == 'POST':
        title = request.POST.get('title', '')
        content = request.POST.get('content', '')
        action = request.POST.get('action', 'publish')

        if action in ('analyze', 'polish'):
            has_cover = bool(request.FILES.get('cover_image'))
            quality_report, new_title, new_content, errors = _handle_draft_action(
                request, action, title, content, has_cover
            )
            form_data = {'title': new_title, 'content': new_content}
        else:
            form_data = {'title': title, 'content': content}
            payload = _build_form_payload(request, 'cover_image')
            serializer = PostSerializer(data=payload, context={'request': request})
            if serializer.is_valid():
                with transaction.atomic():
                    post = serializer.save(author=request.user)
                    PostView.objects.get_or_create(user=request.user, post=post)
                messages.success(request, 'Post published.')
                return redirect('post-detail', pk=post.pk)
            errors = flatten_serializer_errors(serializer.errors)

    context = {
        **_base_context(request),
        'is_edit': False,
        'form_data': form_data,
        'errors': errors,
        'quality_report': quality_report,
        'limits': _post_form_limits(),
    }
    return render(request, 'post_form.html', context)


@login_required
def edit_post_view(request, pk):
    """Edit your own post, or check/polish its draft (403 for anyone else)."""
    post = get_object_or_404(Post, pk=pk)
    if post.author_id != request.user.id:
        raise PermissionDenied('You can only edit your own posts.')

    errors = []
    quality_report = None
    form_data = {'title': post.title, 'content': post.content}

    if request.method == 'POST':
        title = request.POST.get('title', '')
        content = request.POST.get('content', '')
        action = request.POST.get('action', 'publish')

        if action in ('analyze', 'polish'):
            has_cover = bool(request.FILES.get('cover_image')) or (
                bool(post.cover_image) and 'remove_cover_image' not in request.POST
            )
            quality_report, new_title, new_content, errors = _handle_draft_action(
                request, action, title, content, has_cover
            )
            form_data = {'title': new_title, 'content': new_content}
        else:
            form_data = {'title': title, 'content': content}
            payload = _build_form_payload(request, 'cover_image')
            payload['remove_cover_image'] = 'remove_cover_image' in request.POST
            serializer = PostSerializer(
                post, data=payload, partial=True, context={'request': request}
            )
            if serializer.is_valid():
                serializer.save()
                messages.success(request, 'Post updated successfully.')
                return redirect('post-detail', pk=post.pk)
            errors = flatten_serializer_errors(serializer.errors)

    context = {
        **_base_context(request),
        'is_edit': True,
        'post': post,
        'form_data': form_data,
        'errors': errors,
        'quality_report': quality_report,
        'limits': _post_form_limits(),
    }
    return render(request, 'post_form.html', context)


@login_required
def delete_post_view(request, pk):
    """Show delete confirmation on GET and delete on POST (author only)."""
    post = get_object_or_404(Post, pk=pk)
    if post.author_id != request.user.id:
        raise PermissionDenied('You can only delete your own posts.')

    if request.method == 'POST':
        post.delete()
        messages.success(request, 'Post deleted.')
        return redirect('home')

    return render(request, 'confirm_delete.html', {**_base_context(request), 'post': post})


@login_required
@require_POST
def like_post_view(request, pk):
    """Toggle like via POST and redirect safely back."""
    post = get_object_or_404(Post, pk=pk)
    with transaction.atomic():
        existing = PostLike.objects.filter(user=request.user, post=post)
        if existing.exists():
            existing.delete()
        else:
            try:
                PostLike.objects.create(user=request.user, post=post)
            except IntegrityError:
                pass
    return redirect(get_safe_redirect_url(request, fallback='home'))


@login_required
@require_POST
def add_comment_view(request, pk):
    """Add a comment via POST with daily limit check."""
    post = get_object_or_404(Post, pk=pk)
    quota = get_user_daily_counts(request.user)
    if quota['comments_today'] >= DAILY_COMMENT_LIMIT:
        messages.error(
            request,
            f'Daily comment limit reached ({DAILY_COMMENT_LIMIT} comments/day).',
        )
        return redirect('post-detail', pk=post.pk)

    serializer = CommentSerializer(
        data={'text': request.POST.get('text', '')}, context={'request': request}
    )
    if serializer.is_valid():
        serializer.save(author=request.user, post=post)
        messages.success(request, 'Comment posted.')
    else:
        for err in flatten_serializer_errors(serializer.errors):
            messages.error(request, err)
    return redirect('post-detail', pk=post.pk)


@login_required
@require_POST
def delete_comment_view(request, pk):
    """Delete your own comment via POST (403 for anyone else)."""
    comment = get_object_or_404(Comment, pk=pk)
    if comment.author_id != request.user.id:
        raise PermissionDenied('You can only delete your own comments.')
    post_id = comment.post_id
    comment.delete()
    messages.success(request, 'Comment deleted.')
    return redirect('post-detail', pk=post_id)


def login_view(request):
    """Log in and validate ?next= so external URLs cannot hijack the redirect."""
    if request.user.is_authenticated:
        return redirect('home')

    errors = []
    next_url = (request.POST.get('next') or request.GET.get('next') or '').strip()
    username_val = ''

    if request.method == 'POST':
        username_val = (request.POST.get('username') or '').strip()
        password = request.POST.get('password') or ''
        user = authenticate(request, username=username_val, password=password)
        if user is not None and user.is_active:
            login(request, user)
            messages.success(request, f'Welcome back, {user.username}.')
            return redirect(get_safe_redirect_url(request, fallback='home'))
        errors.append('Invalid username or password.')

    return render(
        request,
        'auth_page.html',
        {'mode': 'login', 'errors': errors, 'next_url': next_url, 'username_val': username_val},
    )


def register_view(request):
    """Create a new account and log the user in."""
    if request.user.is_authenticated:
        return redirect('home')

    errors = []
    next_url = (request.POST.get('next') or request.GET.get('next') or '').strip()
    form_data = {'username': '', 'email': '', 'bio': '', 'date_of_birth': ''}

    if request.method == 'POST':
        form_data = {
            'username': request.POST.get('username', ''),
            'email': request.POST.get('email', ''),
            'bio': request.POST.get('bio', ''),
            'date_of_birth': request.POST.get('date_of_birth', ''),
        }
        serializer = RegisterSerializer(data=request.POST.dict())
        if serializer.is_valid():
            user = serializer.save()
            login(request, user)
            messages.success(request, f'Welcome to Blogify, {user.username}.')
            return redirect(get_safe_redirect_url(request, fallback='home'))
        errors = flatten_serializer_errors(serializer.errors)

    return render(
        request,
        'auth_page.html',
        {'mode': 'register', 'errors': errors, 'next_url': next_url, 'form_data': form_data},
    )


@require_POST
def logout_view(request):
    """Log out via POST only."""
    logout(request)
    messages.info(request, 'You have been logged out.')
    return redirect('home')


@login_required
def my_profile_view(request):
    """View and update only the logged-in user's own profile."""
    profile, _ = Profile.objects.get_or_create(user=request.user)
    errors = []

    if request.method == 'POST':
        payload = _build_form_payload(request, 'avatar')
        payload['remove_avatar'] = 'remove_avatar' in request.POST
        serializer = ProfileSerializer(
            profile, data=payload, partial=True, context={'request': request}
        )
        if serializer.is_valid():
            serializer.save()
            messages.success(request, 'Profile updated.')
            return redirect('my-profile')
        errors = flatten_serializer_errors(serializer.errors)

    context = {
        **_base_context(request),
        'profile': profile,
        'errors': errors,
        'max_bio_length': MAX_BIO_LENGTH,
        'max_image_mb': MAX_IMAGE_SIZE_MB,
    }
    return render(request, 'profile.html', context)


def author_profile_view(request, username):
    """Public author page showing bio, avatar, and posts (birthday stays private)."""
    author = get_object_or_404(User, username=username)
    profile, _ = Profile.objects.get_or_create(user=author)
    posts = annotate_posts_queryset(Post.objects.filter(author=author), request.user).order_by(
        '-created_at'
    )
    context = {
        **_base_context(request),
        'author': author,
        'author_profile': profile,
        'posts': posts[:30],
    }
    return render(request, 'author_profile.html', context)


@login_required
@require_POST
def dismiss_birthday_view(request):
    """Hide today's birthday banner in session without needing an extra DB table."""
    request.session['bday_dismissed_date'] = timezone.localdate().isoformat()
    return redirect(get_safe_redirect_url(request, fallback='home'))


class BlogifyPasswordChangeView(SuccessMessageMixin, PasswordChangeView):
    """Let logged-in users change their password and keep them signed in."""

    template_name = 'password_change.html'
    success_url = reverse_lazy('my-profile')
    success_message = 'Password changed.'
