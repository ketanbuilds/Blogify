"""REST API views under /api/."""

from django.contrib.auth import authenticate, get_user_model, login, logout
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import ensure_csrf_cookie
from rest_framework import status
from rest_framework.authtoken.views import ObtainAuthToken
from rest_framework.pagination import PageNumberPagination
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import AllowAny, IsAuthenticated, IsAuthenticatedOrReadOnly
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from .constants import DAILY_COMMENT_LIMIT, DAILY_POLISH_LIMIT, DAILY_POST_LIMIT
from .models import Comment, PolishUsage, Post, PostLike, PostView, Profile
from .permissions import IsAuthorOrReadOnly
from .serializers import (
    CommentSerializer,
    DraftTextSerializer,
    LoginSerializer,
    PostSerializer,
    ProfileSerializer,
    RegisterSerializer,
)
from .services import PolishServiceError, analyze_blog_draft, polish_blog_draft
from .validators import annotate_posts_queryset, get_user_daily_counts

User = get_user_model()


class RegisterAPIView(APIView):
    """Create a new account and log the user in."""

    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'auth'

    def post(self, request):
        serializer = RegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        login(request, user)
        profile = user.profile
        return Response(
            {
                'username': user.username,
                'is_birthday': profile.is_birthday_today(),
                'quota': get_user_daily_counts(user),
            },
            status=status.HTTP_201_CREATED,
        )


class LoginAPIView(APIView):
    """Log in using session cookies."""

    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'auth'

    def post(self, request):
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = authenticate(
            request,
            username=serializer.validated_data['username'].strip(),
            password=serializer.validated_data['password'],
        )
        if user is None:
            return Response(
                {'detail': 'Invalid username or password.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not user.is_active:
            return Response(
                {'detail': 'This account is inactive.'},
                status=status.HTTP_403_FORBIDDEN,
            )
        login(request, user)
        profile, _ = Profile.objects.get_or_create(user=user)
        return Response(
            {
                'username': user.username,
                'is_birthday': profile.is_birthday_today(),
                'quota': get_user_daily_counts(user),
            }
        )


class LogoutAPIView(APIView):
    """Clear the current session."""

    permission_classes = [AllowAny]

    def post(self, request):
        logout(request)
        return Response({'detail': 'Logged out successfully.'})


class TokenAPIView(ObtainAuthToken):
    """Issue a DRF token for API clients."""

    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'auth'


@method_decorator(ensure_csrf_cookie, name='dispatch')
class MeAPIView(APIView):
    """Return current user info, birthday flag, and today's remaining limits."""

    permission_classes = [AllowAny]

    def get(self, request):
        if not request.user.is_authenticated:
            return Response({'authenticated': False, 'user': None, 'is_birthday': False})
        profile, _ = Profile.objects.get_or_create(user=request.user)
        return Response(
            {
                'authenticated': True,
                'user': ProfileSerializer(profile, context={'request': request}).data,
                'is_birthday': profile.is_birthday_today(),
                'quota': get_user_daily_counts(request.user),
            }
        )


class MyProfileAPIView(APIView):
    """View or update only the logged-in user's own profile."""

    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def get(self, request):
        profile, _ = Profile.objects.get_or_create(user=request.user)
        return Response(ProfileSerializer(profile, context={'request': request}).data)

    def patch(self, request):
        profile, _ = Profile.objects.get_or_create(user=request.user)
        serializer = ProfileSerializer(
            profile, data=request.data, partial=True, context={'request': request}
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)


class PostListCreateAPIView(APIView):
    """List posts (unread first when logged in) or create a new post."""

    permission_classes = [IsAuthenticatedOrReadOnly]
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def get(self, request):
        qs = annotate_posts_queryset(Post.objects.all(), request.user)
        query = (request.query_params.get('q') or '').strip()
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

        paginator = PageNumberPagination()
        page = paginator.paginate_queryset(qs, request, view=self)
        serializer = PostSerializer(page, many=True, context={'request': request})
        return paginator.get_paginated_response(serializer.data)

    def post(self, request):
        quota = get_user_daily_counts(request.user)
        if quota['posts_today'] >= DAILY_POST_LIMIT:
            return Response(
                {'detail': f'Daily post limit reached ({DAILY_POST_LIMIT} posts/day).'},
                status=status.HTTP_429_TOO_MANY_REQUESTS,
            )

        serializer = PostSerializer(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)
        with transaction.atomic():
            post = serializer.save(author=request.user)
            # Mark own post as viewed so it doesn't sit at the top as unread.
            PostView.objects.get_or_create(user=request.user, post=post)

        fresh = annotate_posts_queryset(Post.objects.filter(pk=post.pk), request.user).first()
        return Response(
            PostSerializer(fresh, context={'request': request}).data,
            status=status.HTTP_201_CREATED,
        )


class PostDetailAPIView(APIView):
    """Read (marks viewed), edit, or delete one post (author only for writes)."""

    permission_classes = [IsAuthorOrReadOnly]
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def get(self, request, pk):
        post = get_object_or_404(
            annotate_posts_queryset(Post.objects.all(), request.user), pk=pk
        )
        if request.user.is_authenticated:
            PostView.objects.get_or_create(user=request.user, post=post)
            post.is_viewed = True

        data = PostSerializer(post, context={'request': request}).data
        comments = post.comments.select_related('author').all()
        data['comments'] = CommentSerializer(
            comments, many=True, context={'request': request}
        ).data
        return Response(data)

    def patch(self, request, pk):
        post = get_object_or_404(Post, pk=pk)
        self.check_object_permissions(request, post)
        serializer = PostSerializer(
            post, data=request.data, partial=True, context={'request': request}
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()
        fresh = annotate_posts_queryset(Post.objects.filter(pk=post.pk), request.user).first()
        return Response(PostSerializer(fresh, context={'request': request}).data)

    def delete(self, request, pk):
        post = get_object_or_404(Post, pk=pk)
        self.check_object_permissions(request, post)
        post.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class PostAnalyzeAPIView(APIView):
    """Score a draft and return reading time + readability suggestions."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = DraftTextSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        report = analyze_blog_draft(
            serializer.validated_data['title'],
            serializer.validated_data['content'],
            has_cover=serializer.validated_data['has_cover'],
        )
        return Response(report, status=status.HTTP_200_OK)


class PostPolishAPIView(APIView):
    """Polish a draft with the configured Chat Completion API (daily user limit)."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        quota = get_user_daily_counts(request.user)
        if quota['polishes_today'] >= DAILY_POLISH_LIMIT:
            return Response(
                {'detail': f'Daily polish limit reached ({DAILY_POLISH_LIMIT} polishes/day).'},
                status=status.HTTP_429_TOO_MANY_REQUESTS,
            )

        serializer = DraftTextSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            polished = polish_blog_draft(
                serializer.validated_data['title'],
                serializer.validated_data['content'],
            )
        except PolishServiceError as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)

        PolishUsage.objects.create(user=request.user)
        return Response(
            {
                **polished,
                'polishes_remaining': max(0, quota['polishes_remaining'] - 1),
            },
            status=status.HTTP_200_OK,
        )


class PostLikeToggleAPIView(APIView):
    """Toggle a like for the logged-in user on a post."""

    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        post = get_object_or_404(Post, pk=pk)
        with transaction.atomic():
            existing = PostLike.objects.filter(user=request.user, post=post)
            if existing.exists():
                existing.delete()
                liked = False
            else:
                try:
                    PostLike.objects.create(user=request.user, post=post)
                    liked = True
                except IntegrityError:
                    liked = True

        return Response({'liked': liked, 'likes_count': post.likes.count()})


class PostCommentListCreateAPIView(APIView):
    """List or add comments on a post."""

    permission_classes = [IsAuthenticatedOrReadOnly]

    def get(self, request, pk):
        post = get_object_or_404(Post, pk=pk)
        comments = post.comments.select_related('author').all()
        return Response(
            CommentSerializer(comments, many=True, context={'request': request}).data
        )

    def post(self, request, pk):
        post = get_object_or_404(Post, pk=pk)
        quota = get_user_daily_counts(request.user)
        if quota['comments_today'] >= DAILY_COMMENT_LIMIT:
            return Response(
                {'detail': f'Daily comment limit reached ({DAILY_COMMENT_LIMIT} comments/day).'},
                status=status.HTTP_429_TOO_MANY_REQUESTS,
            )

        serializer = CommentSerializer(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)
        comment = serializer.save(author=request.user, post=post)
        return Response(
            CommentSerializer(comment, context={'request': request}).data,
            status=status.HTTP_201_CREATED,
        )


class CommentDeleteAPIView(APIView):
    """Delete a comment (comment author only)."""

    permission_classes = [IsAuthorOrReadOnly]

    def delete(self, request, pk):
        comment = get_object_or_404(Comment, pk=pk)
        self.check_object_permissions(request, comment)
        comment.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
