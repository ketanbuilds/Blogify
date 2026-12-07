# Blogify

A backend-focused blog built with **Django**, **Django REST Framework**, and **zero-JS Bootstrap 5 HTML templates**.

## Features
- **Guest vs. Member Mode:** Guests read all posts and comments; creating posts, liking, and commenting require login.
- **Unread-First Reading Feed:** Logged-in users see unread posts first (`PostView` + ORM `Exists`/`OuterRef`). Opening a post marks it read.
- **Limits & Resource Protection:** 20–1,000 words per post, max 1 cover image (2 MB), max 3 posts/day, max 10 comments/day, and max 5 draft polishes/day.
- **Draft Quality Check & Reading Time:** Estimates `~X min read` (200 WPM) and scores drafts (`0–100`) with readability suggestions in pure Python.
- **LLM Draft Polish:** Optional OpenAI-compatible Chat Completion integration (Gemini/Groq via `.env`) to fix grammar and clarity with timeout fallback.
- **Profiles & Birthday Banner:** Optional avatar (2 MB max), bio, and a birthday banner on the user's birthday (with Feb 29 leap-year handling).
- **Security Checks:** Object-level ownership (`403` on others' posts/comments), safe `?next=` redirect validation, `POST`-only mutations with CSRF, Pillow image validation, and Django template XSS escaping.

## Quick Start
```powershell
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py seed_blog
.\.venv\Scripts\python.exe manage.py runserver
```

## Run Automated Tests
```powershell
.\.venv\Scripts\python.exe manage.py test -v 2
```
