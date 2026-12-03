import base64
import json
import logging
import re
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from django.conf import settings


logger = logging.getLogger(__name__)


def gemini_json(prompt, image_bytes=None, mime_type=None):
    api_key = getattr(settings, 'GEMINI_API_KEY', '')
    if not api_key:
        return None

    parts = [{'text': prompt}]
    if image_bytes is not None:
        parts.append({
            'inlineData': {
                'mimeType': mime_type,
                'data': base64.b64encode(image_bytes).decode('ascii'),
            },
        })
    payload = {
        'contents': [{'parts': parts}],
        'generationConfig': {'responseMimeType': 'application/json'},
    }
    request = Request(
        (
            'https://generativelanguage.googleapis.com/v1beta/models/'
            f'{settings.GEMINI_MODEL}:generateContent'
        ),
        data=json.dumps(payload).encode('utf-8'),
        headers={
            'Content-Type': 'application/json',
            'X-goog-api-key': api_key,
        },
        method='POST',
    )
    try:
        with urlopen(request, timeout=20) as response:
            response_payload = json.loads(response.read().decode('utf-8'))
    except HTTPError as error:
        logger.warning('Gemini request failed with HTTP status %s.', error.code)
        return None
    except (URLError, TimeoutError) as error:
        logger.warning('Gemini request could not reach the provider: %s.', type(error).__name__)
        return None
    except OSError as error:
        logger.warning('Gemini request failed during network I/O (%s).', type(error).__name__)
        return None
    except (json.JSONDecodeError, UnicodeDecodeError):
        logger.warning('Gemini returned an invalid response envelope.')
        return None

    if not isinstance(response_payload, dict):
        logger.warning('Gemini returned an invalid response envelope.')
        return None
    candidates = response_payload.get('candidates')
    if not isinstance(candidates, list) or not candidates or not isinstance(candidates[0], dict):
        logger.warning('Gemini returned no candidate response.')
        return None
    content = candidates[0].get('content', {})
    response_parts = content.get('parts', []) if isinstance(content, dict) else []
    text = next(
        (
            part.get('text')
            for part in response_parts
            if isinstance(part, dict) and isinstance(part.get('text'), str)
        ),
        None,
    )
    if not text:
        logger.warning('Gemini returned no structured text response.')
        return None

    fenced = re.search(r'\{.*\}', text, flags=re.DOTALL)
    try:
        result = json.loads(fenced.group(0) if fenced else text)
    except json.JSONDecodeError:
        logger.warning('Gemini returned malformed structured content.')
        return None
    return result if isinstance(result, dict) else None
