"""Content-versioned static URLs so new markup cannot reuse stale CSS/JS."""
import hashlib
from functools import lru_cache
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from django import template
from django.contrib.staticfiles import finders
from django.contrib.staticfiles.storage import staticfiles_storage
from django.templatetags.static import static
from shop.services.media_urls import file_url

register = template.Library()


@register.filter
def media_url(value):
    """Resolve a legacy local file or an explicitly approved Cloudinary ID."""
    return file_url(value)


@lru_cache(maxsize=128)
def _digest(filename, modified_ns, size):
    # mtime/size invalidate the cache; content hash gives identical deploys the
    # same URL. Files are template-authored static assets, never user input.
    return hashlib.sha256(Path(filename).read_bytes()).hexdigest()[:16]


@register.simple_tag
def versioned_static(name):
    url = static(name)
    source = finders.find(name)
    if not source:
        try:
            source = staticfiles_storage.path(name)
        except NotImplementedError:
            # Remote/manifest storage manages its own versioned URLs.
            return url
    try:
        stat = Path(source).stat()
        version = _digest(str(source), stat.st_mtime_ns, stat.st_size)
    except (OSError, TypeError):
        return url
    parts = urlsplit(url)
    query = [(key, value) for key, value in parse_qsl(parts.query) if key != 'v']
    query.append(('v', version))
    return urlunsplit(parts._replace(query=urlencode(query)))
