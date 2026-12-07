"""Simple helper functions for draft quality checks and LLM grammar polishing."""

import json
import re
import urllib.error
import urllib.request
from django.conf import settings

from .constants import MAX_POST_WORDS, MAX_TITLE_LENGTH, MIN_POST_WORDS, READING_SPEED_WPM


class PolishServiceError(Exception):
    """Raised when the external LLM polish call cannot complete."""


def analyze_blog_draft(title, content, has_cover=False):
    """Score a draft using simple readability rules and return reading-time tips."""
    clean_title = (title or '').strip()
    clean_content = (content or '').strip()
    words = clean_content.split()
    word_count = len(words)
    reading_minutes = max(1, round(word_count / READING_SPEED_WPM))

    score = 100
    suggestions = []

    if word_count < 80:
        score -= 20
        suggestions.append(
            'Add a bit more detail or a short example (150-500 words gives a solid 1-3 min read).'
        )
    elif word_count > 750:
        score -= 10
        suggestions.append(
            'Your draft is fairly long. Tightening repetitive lines can make it quicker to read.'
        )

    paragraphs = [p for p in re.split(r'\n+', clean_content) if p.strip()]
    if word_count > 120 and len(paragraphs) < 2:
        score -= 20
        suggestions.append(
            'Break long blocks of text into shorter 3-4 line paragraphs for easier scanning.'
        )

    sentences = [s for s in re.split(r'[.!?]+', clean_content) if s.strip()]
    avg_sentence_words = word_count / max(1, len(sentences))
    if word_count >= 20 and avg_sentence_words > 24:
        score -= 15
        suggestions.append(
            f'Average sentence length is {round(avg_sentence_words)} words. Shorter sentences read faster.'
        )

    title_words = len(clean_title.split())
    if title_words < 3 or len(clean_title) > 90:
        score -= 15
        suggestions.append('Aim for a clear 4-10 word title so readers know what to expect.')

    if not has_cover:
        score -= 5
        suggestions.append('Adding a cover image helps your post stand out in the feed.')

    score = max(0, min(100, score))
    if score >= 80:
        label = 'Strong'
    elif score >= 60:
        label = 'Good'
    else:
        label = 'Needs Work'

    if not suggestions:
        suggestions.append('Clean length, clear paragraphs, and easy-to-scan sentences.')

    return {
        'word_count': word_count,
        'reading_minutes': reading_minutes,
        'score': score,
        'label': label,
        'suggestions': suggestions,
    }


def _strip_code_fences(raw_text):
    text = (raw_text or '').strip()
    if text.startswith('```'):
        text = re.sub(r'^```(?:json)?\s*', '', text)
        text = re.sub(r'\s*```$', '', text)
    return text.strip()


def polish_blog_draft(title, content):
    """Call an OpenAI-compatible Chat Completion API to fix grammar and flow."""
    api_key = getattr(settings, 'LLM_API_KEY', '').strip()
    api_url = getattr(settings, 'LLM_API_URL', '').strip()
    model = getattr(settings, 'LLM_MODEL', '').strip()

    if not api_key or not api_url or not model:
        raise PolishServiceError(
            'Draft polish is not configured yet. Add LLM_API_KEY in .env to enable it.'
        )

    system_prompt = (
        'You are a careful copy editor for short blog posts. '
        'Fix spelling, grammar, and punctuation while keeping the author voice and meaning. '
        f'Keep the content between {MIN_POST_WORDS} and {MAX_POST_WORDS} words. '
        'Return only valid JSON with two string keys: "title" and "content".'
    )
    request_body = json.dumps(
        {
            'model': model,
            'temperature': 0.3,
            'messages': [
                {'role': 'system', 'content': system_prompt},
                {
                    'role': 'user',
                    'content': json.dumps(
                        {
                            'title': (title or '').strip(),
                            'content': (content or '').strip(),
                        }
                    ),
                },
            ],
        }
    ).encode('utf-8')

    req = urllib.request.Request(
        api_url,
        data=request_body,
        headers={
            'Content-Type': 'application/json',
            'Authorization': f'Bearer {api_key}',
        },
        method='POST',
    )

    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            response_json = json.loads(resp.read().decode('utf-8'))
        raw_reply = response_json['choices'][0]['message']['content']
        parsed = json.loads(_strip_code_fences(raw_reply))
        polished_title = str(parsed['title']).strip()[:MAX_TITLE_LENGTH]
        polished_content = str(parsed['content']).strip()
        if not polished_title or not polished_content:
            raise ValueError('Empty polished output.')
    except (
        urllib.error.HTTPError,
        urllib.error.URLError,
        TimeoutError,
        json.JSONDecodeError,
        KeyError,
        IndexError,
        TypeError,
        ValueError,
    ) as exc:
        raise PolishServiceError(
            'Polish service is unavailable right now. Your original draft was kept.'
        ) from exc

    return {
        'title': polished_title,
        'content': polished_content,
    }
