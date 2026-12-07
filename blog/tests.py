"""Comprehensive tests for Blogify web views, DRF REST API, edge cases, and security."""

import datetime
import io
import json
import shutil
import tempfile
import urllib.error
from unittest.mock import patch
from PIL import Image
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import override_settings
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient, APITestCase

from .models import PolishUsage, Post, PostView

User = get_user_model()
TEMP_MEDIA = tempfile.mkdtemp(prefix='blogify_test_media_')


def make_words(count, prefix='word'):
    return ' '.join(f'{prefix}{i}' for i in range(count))


def make_test_image(name='test.png', fmt='PNG', size=(20, 20)):
    buf = io.BytesIO()
    img = Image.new('RGB', size, color=(20, 60, 120))
    img.save(buf, format=fmt)
    buf.seek(0)
    return SimpleUploadedFile(name, buf.read(), content_type=f'image/{fmt.lower()}')


@override_settings(
    MEDIA_ROOT=TEMP_MEDIA,
    SESSION_COOKIE_SECURE=False,
    CSRF_COOKIE_SECURE=False,
)
class BlogifyTests(APITestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TEMP_MEDIA, ignore_errors=True)

    def setUp(self):
        cache.clear()
        self.alice = User.objects.create_user(username='alice', password='StrongPassword123!')
        self.bob = User.objects.create_user(username='bob', password='StrongPassword123!')
        self.valid_content = make_words(30, 'story')

    # --- Security & Redirect Tests ---

    def test_open_redirect_blocked_on_login(self):
        res = self.client.post(
            '/login/?next=https://evil-phishing.example.com/steal',
            {'username': 'alice', 'password': 'StrongPassword123!'},
        )
        self.assertRedirects(res, '/')

    def test_state_changing_web_routes_require_post(self):
        self.client.force_login(self.alice)
        post = Post.objects.create(
            author=self.alice, title='Alice Story', content=self.valid_content
        )
        # GET logout and GET like must not execute (405 Method Not Allowed)
        self.assertEqual(self.client.get('/logout/').status_code, 405)
        self.assertEqual(self.client.get(f'/posts/{post.id}/like/').status_code, 405)
        self.assertEqual(self.client.get(f'/posts/{post.id}/comment/').status_code, 405)

    def test_logged_in_user_cannot_open_login_as_another_user_page(self):
        self.client.force_login(self.alice)
        res = self.client.get('/login/')
        self.assertRedirects(res, '/')

    def test_web_idor_edit_and_delete_blocked(self):
        post = Post.objects.create(
            author=self.alice, title='Alice Only Post', content=self.valid_content
        )
        self.client.force_login(self.bob)
        self.assertEqual(self.client.get(f'/posts/{post.id}/edit/').status_code, 403)
        self.assertEqual(
            self.client.post(
                f'/posts/{post.id}/edit/',
                {'title': 'Hacked', 'content': self.valid_content},
            ).status_code,
            403,
        )
        self.assertEqual(self.client.post(f'/posts/{post.id}/delete/').status_code, 403)

    def test_xss_payload_is_escaped_in_html(self):
        xss_title = '<script>alert("xss")</script> Safe Title'
        post = Post.objects.create(
            author=self.alice, title=xss_title, content=self.valid_content
        )
        res = self.client.get(f'/posts/{post.id}/')
        self.assertEqual(res.status_code, 200)
        self.assertNotContains(res, '<script>alert("xss")</script>')
        self.assertContains(res, '&lt;script&gt;alert(&quot;xss&quot;)&lt;/script&gt;')

    def test_invalid_pagination_query_does_not_crash(self):
        Post.objects.create(author=self.alice, title='Sample Post', content=self.valid_content)
        self.assertEqual(self.client.get('/?page=abc').status_code, 200)
        self.assertEqual(self.client.get('/?page=9999').status_code, 200)

    # --- Registration, Profile & Birthday Tests ---

    def test_register_case_insensitive_and_future_dob_rejected(self):
        res_dup = self.client.post(
            '/api/auth/register/',
            {'username': 'Alice', 'password': 'StrongPassword123!'},
            format='json',
        )
        self.assertEqual(res_dup.status_code, status.HTTP_400_BAD_REQUEST)

        future_dob = (timezone.localdate() + datetime.timedelta(days=2)).isoformat()
        res_future = self.client.post(
            '/api/auth/register/',
            {
                'username': 'charlie_01',
                'password': 'StrongPassword123!',
                'date_of_birth': future_dob,
            },
            format='json',
        )
        self.assertEqual(res_future.status_code, status.HTTP_400_BAD_REQUEST)

        today_dob = timezone.localdate().replace(year=2001).isoformat()
        res_ok = self.client.post(
            '/api/auth/register/',
            {
                'username': 'charlie_01',
                'password': 'StrongPassword123!',
                'date_of_birth': today_dob,
            },
            format='json',
        )
        self.assertEqual(res_ok.status_code, status.HTTP_201_CREATED)
        self.assertTrue(res_ok.data['is_birthday'])

    def test_birthday_banner_and_feb_29_handling(self):
        profile = self.alice.profile
        profile.date_of_birth = datetime.date(2000, 2, 29)
        profile.save()
        self.assertTrue(profile.is_birthday_today(today=datetime.date(2026, 2, 28)))
        self.assertFalse(profile.is_birthday_today(today=datetime.date(2026, 3, 1)))
        self.assertTrue(profile.is_birthday_today(today=datetime.date(2024, 2, 29)))

        # Birthday banner appears on home and can be dismissed in session
        profile.date_of_birth = timezone.localdate().replace(year=1999)
        profile.save()
        self.client.force_login(self.alice)
        res_bday = self.client.get('/')
        self.assertContains(res_bday, 'Happy Birthday, alice!')

        self.client.post('/birthday/dismiss/')
        res_after = self.client.get('/')
        self.assertNotContains(res_after, 'Happy Birthday, alice!')

    # --- Post Limits, Images, Unread-First, Likes & Comments (API + Web) ---

    def test_word_limits_and_fake_image_rejected(self):
        self.client.force_authenticate(user=self.alice)

        self.assertEqual(
            self.client.post(
                '/api/posts/', {'title': 'Too Short', 'content': make_words(5)}
            ).status_code,
            status.HTTP_400_BAD_REQUEST,
        )
        self.assertEqual(
            self.client.post(
                '/api/posts/', {'title': 'Too Long Post', 'content': make_words(1005)}
            ).status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        fake_img = SimpleUploadedFile('fake.png', b'not-an-image', content_type='image/png')
        self.assertEqual(
            self.client.post(
                '/api/posts/',
                {'title': 'Valid Title Here', 'content': self.valid_content, 'cover_image': fake_img},
                format='multipart',
            ).status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        good_img = make_test_image('cover.png')
        ok_res = self.client.post(
            '/api/posts/',
            {'title': 'Valid Cover Post', 'content': self.valid_content, 'cover_image': good_img},
            format='multipart',
        )
        self.assertEqual(ok_res.status_code, status.HTTP_201_CREATED)

    def test_daily_post_and_comment_limits(self):
        self.client.force_authenticate(user=self.alice)
        for i in range(3):
            res = self.client.post(
                '/api/posts/',
                {'title': f'Post number {i + 1}', 'content': self.valid_content},
                format='json',
            )
            self.assertEqual(res.status_code, status.HTTP_201_CREATED)

        res_4 = self.client.post(
            '/api/posts/',
            {'title': 'Fourth Post Blocked', 'content': self.valid_content},
            format='json',
        )
        self.assertEqual(res_4.status_code, status.HTTP_429_TOO_MANY_REQUESTS)

        post = Post.objects.first()
        for i in range(10):
            c_res = self.client.post(
                f'/api/posts/{post.id}/comments/',
                {'text': f'Comment {i + 1}'},
                format='json',
            )
            self.assertEqual(c_res.status_code, status.HTTP_201_CREATED)

        c_11 = self.client.post(
            f'/api/posts/{post.id}/comments/',
            {'text': 'Eleventh comment blocked'},
            format='json',
        )
        self.assertEqual(c_11.status_code, status.HTTP_429_TOO_MANY_REQUESTS)

    def test_unread_posts_appear_first_for_logged_in_users(self):
        self.client.force_authenticate(user=self.alice)
        p1 = self.client.post(
            '/api/posts/', {'title': 'First Post Story', 'content': self.valid_content}
        ).data
        p2 = self.client.post(
            '/api/posts/', {'title': 'Second Post Story', 'content': self.valid_content}
        ).data

        # Own post auto-marked viewed
        self.assertTrue(PostView.objects.filter(user=self.alice, post_id=p1['id']).exists())

        # Bob has read neither -> newest (p2) comes first
        self.client.force_authenticate(user=self.bob)
        before = self.client.get('/api/posts/').data['results']
        self.assertEqual([p['id'] for p in before], [p2['id'], p1['id']])

        # Bob opens p2 -> marks p2 viewed
        self.assertEqual(self.client.get(f"/api/posts/{p2['id']}/").status_code, 200)

        # Unread p1 now appears BEFORE viewed p2
        after = self.client.get('/api/posts/').data['results']
        self.assertEqual([p['id'] for p in after], [p1['id'], p2['id']])
        self.assertFalse(after[0]['is_viewed'])
        self.assertTrue(after[1]['is_viewed'])

    def test_api_idor_and_like_toggle(self):
        post = Post.objects.create(
            author=self.alice, title='Likeable Story', content=self.valid_content
        )

        # Guest blocked from writes
        self.assertEqual(
            self.client.post(f'/api/posts/{post.id}/like/').status_code,
            status.HTTP_403_FORBIDDEN,
        )

        # Bob can like/unlike, cannot edit/delete Alice's post
        self.client.force_authenticate(user=self.bob)
        like1 = self.client.post(f'/api/posts/{post.id}/like/')
        self.assertTrue(like1.data['liked'])
        self.assertEqual(like1.data['likes_count'], 1)

        like2 = self.client.post(f'/api/posts/{post.id}/like/')
        self.assertFalse(like2.data['liked'])
        self.assertEqual(like2.data['likes_count'], 0)

        self.assertEqual(
            self.client.patch(f'/api/posts/{post.id}/', {'title': 'Hijack'}).status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(
            self.client.delete(f'/api/posts/{post.id}/').status_code,
            status.HTTP_403_FORBIDDEN,
        )

    def test_login_api_rate_limit_429(self):
        for i in range(20):
            res = self.client.post(
                '/api/auth/login/',
                {'username': 'alice', 'password': 'WrongPassword'},
                format='json',
            )
            self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)

        res_21 = self.client.post(
            '/api/auth/login/',
            {'username': 'alice', 'password': 'WrongPassword'},
            format='json',
        )
        self.assertEqual(res_21.status_code, status.HTTP_429_TOO_MANY_REQUESTS)

    def test_token_authentication_flow(self):
        bad_res = self.client.post(
            '/api/auth/token/',
            {'username': 'alice', 'password': 'WrongPassword'},
            format='json',
        )
        self.assertEqual(bad_res.status_code, status.HTTP_400_BAD_REQUEST)

        ok_res = self.client.post(
            '/api/auth/token/',
            {'username': 'alice', 'password': 'StrongPassword123!'},
            format='json',
        )
        self.assertEqual(ok_res.status_code, status.HTTP_200_OK)
        token = ok_res.data['token']
        self.assertTrue(token)

        token_client = APIClient(enforce_csrf_checks=True)
        token_client.credentials(HTTP_AUTHORIZATION=f'Token {token}')

        me_res = token_client.get('/api/auth/me/')
        self.assertEqual(me_res.status_code, status.HTTP_200_OK)
        self.assertTrue(me_res.data['authenticated'])
        self.assertEqual(me_res.data['user']['username'], 'alice')

        post_res = token_client.post(
            '/api/posts/',
            {'title': 'Created With Token', 'content': self.valid_content},
            format='json',
        )
        self.assertEqual(post_res.status_code, status.HTTP_201_CREATED)

    def test_password_change_flow(self):
        # Anonymous user is redirected to login
        anon_res = self.client.get('/password/change/')
        self.assertRedirects(anon_res, '/login/?next=/password/change/')

        self.client.force_login(self.alice)

        # Wrong old password shows error and keeps old password
        bad_res = self.client.post(
            '/password/change/',
            {
                'old_password': 'WrongOldPassword!',
                'new_password1': 'NewStrongPass456!',
                'new_password2': 'NewStrongPass456!',
            },
        )
        self.assertEqual(bad_res.status_code, 200)
        self.alice.refresh_from_db()
        self.assertTrue(self.alice.check_password('StrongPassword123!'))

        # Correct change works, shows message, and keeps user logged in
        ok_res = self.client.post(
            '/password/change/',
            {
                'old_password': 'StrongPassword123!',
                'new_password1': 'NewStrongPass456!',
                'new_password2': 'NewStrongPass456!',
            },
            follow=True,
        )
        self.assertRedirects(ok_res, '/profile/')
        self.assertContains(ok_res, 'Password changed.')

        # Still logged in after password change
        profile_res = self.client.get('/profile/')
        self.assertEqual(profile_res.status_code, 200)
        self.alice.refresh_from_db()
        self.assertTrue(self.alice.check_password('NewStrongPass456!'))

    def test_empty_file_field_in_html_forms(self):
        self.client.force_login(self.alice)

        # (a) Create post with cover_image=''
        create_res = self.client.post(
            '/posts/new/',
            {
                'title': 'Post Without File',
                'content': self.valid_content,
                'cover_image': '',
            },
        )
        created_post = Post.objects.get(title='Post Without File')
        self.assertRedirects(create_res, f'/posts/{created_post.pk}/')
        self.assertFalse(bool(created_post.cover_image))

        # (b) Update profile with bio and avatar=''
        profile_res = self.client.post(
            '/profile/',
            {
                'bio': 'Updated bio via HTML form',
                'avatar': '',
            },
        )
        self.assertRedirects(profile_res, '/profile/')
        self.alice.profile.refresh_from_db()
        self.assertEqual(self.alice.profile.bio, 'Updated bio via HTML form')

        # (c) Edit post that has a cover image while sending cover_image=''
        post_with_cover = Post.objects.create(
            author=self.alice,
            title='Post With Cover',
            content=self.valid_content,
            cover_image=make_test_image('existing.png'),
        )
        original_cover_name = post_with_cover.cover_image.name
        self.assertTrue(original_cover_name)

        edit_res = self.client.post(
            f'/posts/{post_with_cover.pk}/edit/',
            {
                'title': 'Post With Cover Edited',
                'content': self.valid_content,
                'cover_image': '',
            },
        )
        self.assertRedirects(edit_res, f'/posts/{post_with_cover.pk}/')
        post_with_cover.refresh_from_db()
        self.assertEqual(post_with_cover.title, 'Post With Cover Edited')
        self.assertEqual(post_with_cover.cover_image.name, original_cover_name)

    def test_seed_blog_command_is_idempotent(self):
        out = io.StringIO()
        call_command('seed_blog', stdout=out)
        first_count = Post.objects.count()
        self.assertEqual(first_count, 12)

        call_command('seed_blog', stdout=out)
        self.assertEqual(Post.objects.count(), 12)

        home_res = self.client.get('/')
        self.assertEqual(home_res.status_code, 200)
        self.assertContains(home_res, 'min read')

    def test_quality_analyzer_and_web_draft_check(self):
        self.client.force_authenticate(user=self.alice)

        short_res = self.client.post(
            '/api/posts/analyze/',
            {'title': 'Hi', 'content': make_words(25, 'alpha')},
            format='json',
        )
        self.assertEqual(short_res.status_code, status.HTTP_200_OK)
        self.assertEqual(short_res.data['word_count'], 25)
        self.assertEqual(short_res.data['reading_minutes'], 1)
        self.assertLess(short_res.data['score'], 80)

        good_text = (make_words(60, 'sentence') + '. ') + '\n\n' + (make_words(60, 'detail') + '.')
        good_res = self.client.post(
            '/api/posts/analyze/',
            {'title': 'How Clean Queries Speed Up Django', 'content': good_text, 'has_cover': True},
            format='json',
        )
        self.assertEqual(good_res.status_code, status.HTTP_200_OK)
        self.assertGreaterEqual(good_res.data['score'], 80)

        # Web Check Quality button should not save a post to DB
        self.client.force_login(self.alice)
        before_posts = Post.objects.count()
        web_res = self.client.post(
            '/posts/new/',
            {
                'title': 'Short Draft Title',
                'content': make_words(30, 'draft'),
                'action': 'analyze',
            },
        )
        self.assertEqual(web_res.status_code, 200)
        self.assertContains(web_res, 'Quality Score:')
        self.assertEqual(Post.objects.count(), before_posts)

    def test_polish_draft_api_web_quota_and_fallback(self):
        self.client.force_authenticate(user=self.alice)

        # Missing API key returns 503 and does not count against quota
        with override_settings(LLM_API_KEY=''):
            unconfigured = self.client.post(
                '/api/posts/polish/',
                {'title': 'rough title', 'content': make_words(25, 'rough')},
                format='json',
            )
            self.assertEqual(unconfigured.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
            self.assertEqual(PolishUsage.objects.count(), 0)

        class FakeHTTPResponse:
            def __init__(self, body_dict):
                self._raw = json.dumps(body_dict).encode('utf-8')

            def read(self):
                return self._raw

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

        polished_payload = {
            'choices': [
                {
                    'message': {
                        'content': json.dumps(
                            {
                                'title': 'Polished Blog Title',
                                'content': make_words(28, 'clean'),
                            }
                        )
                    }
                }
            ]
        }

        with override_settings(LLM_API_KEY='test-key', LLM_API_URL='https://example.test/chat'):
            with patch(
                'blog.services.urllib.request.urlopen',
                side_effect=urllib.error.URLError('network down'),
            ):
                err_res = self.client.post(
                    '/api/posts/polish/',
                    {'title': 'rough title', 'content': make_words(25, 'rough')},
                    format='json',
                )
                self.assertEqual(err_res.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
                self.assertEqual(PolishUsage.objects.count(), 0)

            with patch(
                'blog.services.urllib.request.urlopen',
                return_value=FakeHTTPResponse(polished_payload),
            ):
                # Web Polish Draft updates the form without publishing
                self.client.force_login(self.alice)
                before_posts = Post.objects.count()
                web_polish = self.client.post(
                    '/posts/new/',
                    {
                        'title': 'rough title',
                        'content': make_words(25, 'rough'),
                        'action': 'polish',
                    },
                )
                self.assertEqual(web_polish.status_code, 200)
                self.assertContains(web_polish, 'Polished Blog Title')
                self.assertEqual(Post.objects.count(), before_posts)
                self.assertEqual(PolishUsage.objects.filter(user=self.alice).count(), 1)

                # Remaining 4 polishes succeed via API, 6th hits 429
                for _ in range(4):
                    ok_res = self.client.post(
                        '/api/posts/polish/',
                        {'title': 'rough title', 'content': make_words(25, 'rough')},
                        format='json',
                    )
                    self.assertEqual(ok_res.status_code, status.HTTP_200_OK)

                limit_res = self.client.post(
                    '/api/posts/polish/',
                    {'title': 'rough title', 'content': make_words(25, 'rough')},
                    format='json',
                )
                self.assertEqual(limit_res.status_code, status.HTTP_429_TOO_MANY_REQUESTS)
