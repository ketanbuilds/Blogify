"""URL routes for web pages and REST API endpoints."""

from django.contrib.auth.decorators import login_required
from django.urls import path

from . import api_views, views

urlpatterns = [
    # Web pages
    path('', views.home_view, name='home'),
    path('posts/new/', views.create_post_view, name='post-create'),
    path('posts/<int:pk>/', views.post_detail_view, name='post-detail'),
    path('posts/<int:pk>/edit/', views.edit_post_view, name='post-edit'),
    path('posts/<int:pk>/delete/', views.delete_post_view, name='post-delete'),
    path('posts/<int:pk>/like/', views.like_post_view, name='post-like'),
    path('posts/<int:pk>/comment/', views.add_comment_view, name='post-comment'),
    path('comments/<int:pk>/delete/', views.delete_comment_view, name='comment-delete'),
    path('login/', views.login_view, name='login'),
    path('register/', views.register_view, name='register'),
    path('logout/', views.logout_view, name='logout'),
    path('profile/', views.my_profile_view, name='my-profile'),
    path(
        'password/change/',
        login_required(views.BlogifyPasswordChangeView.as_view()),
        name='password-change',
    ),
    path('users/<str:username>/', views.author_profile_view, name='author-profile'),
    path('birthday/dismiss/', views.dismiss_birthday_view, name='dismiss-birthday'),
    # REST API endpoints
    path('api/auth/register/', api_views.RegisterAPIView.as_view(), name='api-register'),
    path('api/auth/login/', api_views.LoginAPIView.as_view(), name='api-login'),
    path('api/auth/logout/', api_views.LogoutAPIView.as_view(), name='api-logout'),
    path('api/auth/token/', api_views.TokenAPIView.as_view(), name='api-token'),
    path('api/auth/me/', api_views.MeAPIView.as_view(), name='api-me'),
    path('api/profile/', api_views.MyProfileAPIView.as_view(), name='api-profile'),
    path('api/posts/', api_views.PostListCreateAPIView.as_view(), name='api-post-list'),
    path('api/posts/analyze/', api_views.PostAnalyzeAPIView.as_view(), name='api-post-analyze'),
    path('api/posts/polish/', api_views.PostPolishAPIView.as_view(), name='api-post-polish'),
    path('api/posts/<int:pk>/', api_views.PostDetailAPIView.as_view(), name='api-post-detail'),
    path('api/posts/<int:pk>/like/', api_views.PostLikeToggleAPIView.as_view(), name='api-post-like'),
    path(
        'api/posts/<int:pk>/comments/',
        api_views.PostCommentListCreateAPIView.as_view(),
        name='api-post-comments',
    ),
    path(
        'api/comments/<int:pk>/',
        api_views.CommentDeleteAPIView.as_view(),
        name='api-comment-delete',
    ),
]
