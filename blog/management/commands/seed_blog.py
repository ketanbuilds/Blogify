"""Populate the blog with realistic initial authors, posts, comments, and likes."""

from datetime import timedelta
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.utils import timezone

from blog.models import Comment, Post, PostLike, PostView, Profile

User = get_user_model()

SEED_AUTHORS = [
    {
        'username': 'aarav_dev',
        'bio': 'Backend learner writing notes on Python, Django, and SQL queries.',
    },
    {
        'username': 'meera_writes',
        'bio': 'Final-year CS student sharing study habits and project lessons.',
    },
    {
        'username': 'rohan_notes',
        'bio': 'Building small web tools and documenting what breaks along the way.',
    },
    {
        'username': 'priya_ui',
        'bio': 'Keeping web pages readable with plain HTML, CSS, and simple layouts.',
    },
    {
        'username': 'kabir_tech',
        'bio': 'Exploring Linux servers, deployment checklists, and debugging tips.',
    },
]

SEED_POSTS = [
    {
        'author': 'aarav_dev',
        'days_ago': 13,
        'title': 'How I Fixed an N+1 Query in My First Django App',
        'content': (
            'When I built my first feed endpoint, loading ten posts ran over thirty database queries. '
            'Each post card fetched the author profile and counted likes one row at a time.\n\n'
            'Switching to select_related for the author profile and annotate with Count and Exists '
            'dropped the entire feed page down to a single SQL query.\n\n'
            'The lesson was simple: always watch your query count early, even on small projects, '
            'because bad loops show up fast once data grows.'
        ),
        'comments': [
            ('rohan_notes', 'select_related saved me on a dashboard page last week too.'),
            ('meera_writes', 'Short and super clear explanation.'),
        ],
        'likes': ['meera_writes', 'rohan_notes', 'kabir_tech'],
    },
    {
        'author': 'meera_writes',
        'days_ago': 11,
        'title': 'Why Reading Error Tracebacks Slowly Saves an Hour',
        'content': (
            'Whenever something crashes, my first instinct used to be copying the red line into a search bar '
            'without reading the stack trace above it.\n\n'
            'Most of the time, the exact file and line number in my own code sits two lines above the final error. '
            'Reading from the bottom up and checking variable values first has cut my debugging time in half.\n\n'
            'Slowing down for thirty seconds almost always beats guessing random fixes.'
        ),
        'comments': [
            ('aarav_dev', 'Reading from the bottom up is the best beginner habit.'),
        ],
        'likes': ['aarav_dev', 'priya_ui'],
    },
    {
        'author': 'priya_ui',
        'days_ago': 10,
        'title': 'You Do Not Always Need a Heavy Frontend Framework',
        'content': (
            'For smaller content sites, server-rendered HTML templates and clean CSS go a long way. '
            'You skip build tools, bundle errors, and state sync bugs while still shipping fast pages.\n\n'
            'Clear spacing, readable line height, and consistent borders do far more for usability '
            'than adding extra animations. Start simple and add complexity only when the page truly needs it.'
        ),
        'comments': [
            ('kabir_tech', 'Zero build step makes deployment on free servers way smoother.'),
            ('rohan_notes', 'Agreed, plain forms plus CSS covers most CRUD workflows nicely.'),
        ],
        'likes': ['aarav_dev', 'meera_writes', 'rohan_notes', 'kabir_tech'],
    },
    {
        'author': 'kabir_tech',
        'days_ago': 9,
        'title': 'Five Things I Check Before Pushing Code to a Live Server',
        'content': (
            'Moving a project from localhost to a public URL always exposes little things you forgot.\n\n'
            'Before every push, I double-check five items: keep SECRET_KEY out of Git, turn DEBUG off, '
            'add the live domain to ALLOWED_HOSTS and CSRF_TRUSTED_ORIGINS, run collectstatic, '
            'and make sure database migrations are committed.\n\n'
            'Keeping a short checklist stops silly 500 errors right after deploying.'
        ),
        'comments': [
            ('aarav_dev', 'CSRF_TRUSTED_ORIGINS is the one I used to forget every single time.'),
        ],
        'likes': ['aarav_dev', 'meera_writes'],
    },
    {
        'author': 'rohan_notes',
        'days_ago': 8,
        'title': 'Validating Uploaded Images Properly on the Backend',
        'content': (
            'Checking only the file extension on an upload form is never enough. Someone can rename a plain '
            'text file or script to photo.png and submit it directly.\n\n'
            'Opening the uploaded stream with Pillow and calling verify confirms the file is actually a valid image, '
            'while checking file size stops huge uploads from filling up disk space. '
            'Cleaning up old files when a user updates or deletes a post keeps storage tidy too.'
        ),
        'comments': [
            ('priya_ui', 'Deleting the old file on replace is such an easy thing to overlook.'),
        ],
        'likes': ['priya_ui', 'kabir_tech'],
    },
    {
        'author': 'aarav_dev',
        'days_ago': 6,
        'title': 'Blocking Open Redirects on Login Pages',
        'content': (
            'Many login forms read a ?next= parameter so users return to the page they came from. '
            'If you redirect blindly to whatever string is in ?next=, an attacker can craft a link '
            'that sends users to an external phishing site right after signing in.\n\n'
            'Validating the target with Django url_has_allowed_host_and_scheme ensures redirects '
            'only stay on your own host and fall back safely to home if anything looks off.'
        ),
        'comments': [
            ('kabir_tech', 'Clean security tip and easy to cover with a two-line unit test.'),
        ],
        'likes': ['meera_writes', 'kabir_tech'],
    },
    {
        'author': 'meera_writes',
        'days_ago': 5,
        'title': 'Keeping Daily Study Notes Short Enough to Re-Read',
        'content': (
            'Long multi-page notes look productive when you write them, yet nobody wants to read a wall of text '
            'a week before an interview.\n\n'
            'Writing short 200-word summaries with one concrete example per topic makes revision fast. '
            'If a concept takes more than two minutes to scan, I split it into two focused notes instead.'
        ),
        'comments': [
            ('priya_ui', 'Short paragraphs make a huge difference when reviewing fast.'),
        ],
        'likes': ['aarav_dev', 'priya_ui', 'rohan_notes'],
    },
    {
        'author': 'rohan_notes',
        'days_ago': 4,
        'title': 'Why State-Changing Actions Should Never Use GET URLs',
        'content': (
            'Using a plain link for logout or delete looks convenient, but GET routes should only read data. '
            'Browsers prefetch links, and external pages can trigger GET URLs unexpectedly.\n\n'
            'Putting logout, like, and delete actions inside POST forms with CSRF tokens keeps state changes '
            'explicit and protects users from accidental actions.'
        ),
        'comments': [],
        'likes': ['aarav_dev', 'kabir_tech'],
    },
    {
        'author': 'priya_ui',
        'days_ago': 3,
        'title': 'Designing Forms That Tell Users Limits Up Front',
        'content': (
            'Nothing feels more frustrating than filling out a form and hitting a surprise validation error '
            'after clicking submit.\n\n'
            'Showing word limits, max image sizes, and remaining daily posts right next to the input fields '
            'makes expectations obvious before the user even starts typing, while backend checks still guard the API.'
        ),
        'comments': [
            ('meera_writes', 'Clear labels save so much trial and error.'),
        ],
        'likes': ['meera_writes', 'rohan_notes'],
    },
    {
        'author': 'kabir_tech',
        'days_ago': 2,
        'title': 'Testing Permissions Early With Small Negative Tests',
        'content': (
            'Happy-path tests confirm a feature works for the owner, yet most real security bugs live in '
            'what a second user should not be allowed to do.\n\n'
            'Writing a quick test where User B tries to edit or delete User A post via URL and API '
            'takes five minutes and catches missing permission checks before anyone else does.'
        ),
        'comments': [
            ('aarav_dev', 'Testing 403 Forbidden responses gave me way more confidence in my endpoints.'),
        ],
        'likes': ['aarav_dev', 'rohan_notes', 'priya_ui'],
    },
    {
        'author': 'meera_writes',
        'days_ago': 1,
        'title': 'Session Auth vs Token Auth in Small Full-Stack Apps',
        'content': (
            'When your backend serves HTML pages on the same domain, cookie-based session authentication '
            'with CSRF protection keeps tokens out of browser storage.\n\n'
            'Adding token authentication on top for API clients gives mobile apps or scripts a clean header flow '
            'without complicating the web login experience.'
        ),
        'comments': [],
        'likes': ['kabir_tech'],
    },
    {
        'author': 'aarav_dev',
        'days_ago': 1,
        'title': 'Small Daily Rate Limits Keep Free Hosting Healthy',
        'content': (
            'Free servers have tight memory and storage budgets, so letting anyone post unlimited large uploads '
            'is asking for trouble.\n\n'
            'Adding simple daily limits on posts and comments plus API rate throttling keeps the database small '
            'and predictable without needing Redis or heavy background queues.'
        ),
        'comments': [
            ('priya_ui', 'Simple DB checks are underrated for small apps.'),
        ],
        'likes': ['priya_ui', 'meera_writes'],
    },
]


class Command(BaseCommand):
    help = 'Seed realistic initial authors, posts, comments, and likes without creating duplicates.'

    def handle(self, *args, **options):
        users_by_name = {}
        created_users = 0
        created_posts = 0

        for author_data in SEED_AUTHORS:
            user, created = User.objects.get_or_create(username=author_data['username'])
            if created:
                user.set_unusable_password()
                user.save(update_fields=['password'])
                created_users += 1
            profile, _ = Profile.objects.get_or_create(user=user)
            if not profile.bio:
                profile.bio = author_data['bio']
                profile.save(update_fields=['bio'])
            users_by_name[user.username] = user

        now = timezone.now()
        for item in SEED_POSTS:
            author = users_by_name[item['author']]
            post, created = Post.objects.get_or_create(
                author=author,
                title=item['title'],
                defaults={'content': item['content']},
            )
            target_dt = now - timedelta(days=item['days_ago'])
            if created:
                created_posts += 1
                Post.objects.filter(pk=post.pk).update(
                    created_at=target_dt, updated_at=target_dt
                )

            PostView.objects.get_or_create(user=author, post=post)

            for idx, (commenter_name, text) in enumerate(item['comments'], start=1):
                commenter = users_by_name[commenter_name]
                comment, c_created = Comment.objects.get_or_create(
                    post=post,
                    author=commenter,
                    text=text,
                )
                if c_created:
                    Comment.objects.filter(pk=comment.pk).update(
                        created_at=target_dt + timedelta(hours=idx * 2)
                    )

            for liker_name in item['likes']:
                liker = users_by_name[liker_name]
                PostLike.objects.get_or_create(user=liker, post=post)

        self.stdout.write(
            self.style.SUCCESS(
                f'Seed complete: {created_users} new users, {created_posts} new posts.'
            )
        )
