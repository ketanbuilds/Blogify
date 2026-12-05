# Blogify

A blog built with Django and Django REST Framework. Anyone can read. Registered users can write posts, like and comment. It has server-rendered Bootstrap pages and a small JSON API.

## What it does

- Guests can read all posts and comments. Writing, liking and commenting need a login.
- Logged-in users see unread posts first. Opening a post marks it as read.
- Posts can be searched, and the list is paginated (9 per page).
- Profiles have an optional avatar and a short bio, and show a birthday banner on the user's birthday (Feb 29 is handled).
- Authors can edit and delete only their own posts and comments.
- Users can change their password.

## Limits

| What | Limit |
|---|---|
| Post length | 20 to 1000 words |
| Title | 5 to 120 characters |
| Cover image | 1 per post, 2 MB, jpg / png / webp |
| Avatar | 2 MB |
| Posts per user per day | 3 |
| Comments per user per day | 10 |
| Comment length | 500 characters |
| Bio | 300 characters |

The limits live in `blog/constants.py`. Images are checked with Pillow, not just by file extension.

## Design decisions

- **Object-level checks.** Editing or deleting someone else's post or comment returns 403, on the website and in the API.
- **State changes are POST only.** Logout, like, delete and comment do nothing on a GET, and all of them need a CSRF token.
- **Safe `?next=` redirect.** After login, the redirect is followed only if it points to this site.
- **Limits in one file,** so they are easy to change and to test.

## Run it locally

You need Python 3.10 or newer.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
```

Open `.env` and set `SECRET_KEY` to a long random value (the app will not start without it). You can make one with:

```bash
python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
```

Then:

```bash
python manage.py migrate
python manage.py runserver
```

Open http://127.0.0.1:8000/. On macOS or Linux, activate with `source .venv/bin/activate` and use `cp` instead of `copy`.

## Tests

```bash
python manage.py test -v 2
```

The tests are in `blog/tests.py`. They cover the open redirect, POST-only routes, ownership checks, HTML escaping, the word and image limits, the daily limits, unread-first ordering, the birthday banner, the API like toggle, token login, the API rate limit and password change.

## API

The API accepts either the website's login session (send the CSRF token with write requests) or a token. To use a token, `POST` your username and password to `/api/auth/token/`, then send `Authorization: Token YOUR_TOKEN` with each request.

| Method | Endpoint | Who | What |
|---|---|---|---|
| POST | `/api/auth/register/` | Anyone | Create an account |
| POST | `/api/auth/login/` | Anyone | Log in |
| POST | `/api/auth/token/` | Anyone | Get an API token |
| POST | `/api/auth/logout/` | Anyone | Log out |
| GET | `/api/auth/me/` | Anyone | Who am I |
| GET, PATCH | `/api/profile/` | Logged in | Read or update my profile |
| GET, POST | `/api/posts/` | Read: anyone. Write: logged in | List or create posts |
| GET, PATCH, DELETE | `/api/posts/<id>/` | Author for changes | Read, edit or delete a post |
| POST | `/api/posts/<id>/like/` | Logged in | Like or unlike |
| GET, POST | `/api/posts/<id>/comments/` | Read: anyone. Write: logged in | List or add comments |
| DELETE | `/api/comments/<id>/` | Author | Delete a comment |

Rate limits: 120 requests a minute for anonymous clients, 240 for logged-in users, and 20 a minute for register, login and token requests.

## Settings

Read from `.env`:

| Name | Meaning |
|---|---|
| `SECRET_KEY` | Required. No default. |
| `DEBUG` | `True` for local use. Defaults to `False`. |
| `ALLOWED_HOSTS` | Comma-separated host names. |
| `CSRF_TRUSTED_ORIGINS` | Comma-separated full origins, such as `https://example.com`. Needed on an HTTPS host. |
| `TIME_ZONE` | Defaults to `Asia/Kolkata`. Daily limits reset at midnight in this zone. |

## Known gaps

- SQLite only. Not load tested.
- Rate limits cover the API only. The website's login and register pages are not rate limited.
- The daily post and comment limits are checked before saving, so two requests sent at the same instant could both pass the check.
- Uploaded images are stored on local disk and are served by Django only when `DEBUG=True`. A real deployment needs a way to serve `media/`.
- API tokens do not expire.
- A public author page lists at most 30 posts and is not paginated.
- No email, so no email password reset.
