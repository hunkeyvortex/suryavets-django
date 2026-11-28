"""Deterministic mixed-media URL resolution without provider API calls.

Legacy FileField names continue through their configured Django storage. Only
an exact, explicitly allow-listed ``media/svm/...`` public ID is rendered as a
Cloudinary URL. The allowlist is configuration, not a filename heuristic.
"""

from __future__ import annotations

import ipaddress
import json
import os
import re
from functools import lru_cache
from pathlib import Path
from pathlib import PurePosixPath
from urllib.parse import quote, urlsplit, urlunsplit

from django.conf import settings


VERIFIED_PREFIX = "media/svm/"
_PUBLIC_ID = re.compile(
    r"\Amedia/svm/(?:categories|products(?:/thumbnails)?|brands|pet-categories|banners)/[0-9a-f]{64}\Z"
)
_CLOUD_NAME = re.compile(r"\A[a-z0-9_-]+\Z")


def _configured_value(setting_name: str, environment_name: str, default=""):
    value = getattr(settings, setting_name, None)
    return value if value not in (None, "") else os.environ.get(environment_name, default)


def _valid_public_ids(values) -> frozenset[str]:
    if not isinstance(values, (list, tuple, set, frozenset)):
        return frozenset()
    return frozenset(
        value for value in values
        if isinstance(value, str) and _PUBLIC_ID.fullmatch(value)
    )


@lru_cache(maxsize=8)
def _verified_public_ids_file(path_value: str, modified_ns: int, size: int) -> frozenset[str]:
    """Load one bounded deployment manifest; any read or parse error fails closed."""
    del modified_ns  # Included in the cache key so replacements are re-read.
    if size <= 0 or size > 2 * 1024 * 1024:
        return frozenset()
    try:
        values = json.loads(Path(path_value).read_text(encoding="utf-8"))
    except (OSError, TypeError, ValueError):
        return frozenset()
    return _valid_public_ids(values)


def verified_public_ids() -> frozenset[str]:
    """Return IDs from the pinned manifest plus development-only fixtures.

    Inline IDs are intentionally ignored outside ``DEBUG``.  Production media
    trust must come from the checksum-pinned deployment manifest rather than an
    environment value that can silently widen the reviewed allowlist.
    """
    verified = frozenset()
    if getattr(settings, "CLOUDINARY_INLINE_ALLOWLIST_ENABLED", settings.DEBUG):
        configured = _configured_value(
            "CLOUDINARY_VERIFIED_PUBLIC_IDS",
            "CLOUDINARY_VERIFIED_PUBLIC_IDS_JSON",
            "[]",
        )
        if isinstance(configured, str):
            try:
                configured = json.loads(configured)
            except (TypeError, ValueError):
                configured = []
        verified = _valid_public_ids(configured)
    file_value = str(_configured_value(
        "CLOUDINARY_VERIFIED_PUBLIC_IDS_FILE",
        "CLOUDINARY_VERIFIED_PUBLIC_IDS_FILE",
    ) or "").strip()
    if not file_value:
        return verified
    path = Path(file_value)
    if not path.is_absolute():
        path = Path(settings.BASE_DIR) / path
    try:
        resolved = path.resolve(strict=True)
        stat = resolved.stat()
    except OSError:
        return verified
    file_ids = _verified_public_ids_file(str(resolved), stat.st_mtime_ns, stat.st_size)
    return file_ids if not verified else verified | file_ids


def is_cloudinary_reference(name: str) -> bool:
    """Identify only the reserved namespace; approval is checked separately."""
    return isinstance(name, str) and name.startswith(VERIFIED_PREFIX)


def cloudinary_url(name: str) -> str:
    """Resolve one approved public ID without contacting Cloudinary."""
    if not isinstance(name, str) or not _PUBLIC_ID.fullmatch(name):
        return ""
    if name not in verified_public_ids():
        return ""
    cloud_name = str(_configured_value(
        "CLOUDINARY_DELIVERY_CLOUD_NAME",
        "CLOUDINARY_DELIVERY_CLOUD_NAME",
    )).strip().lower()
    if not _CLOUD_NAME.fullmatch(cloud_name):
        return ""
    return (
        f"https://res.cloudinary.com/{quote(cloud_name, safe='')}/"
        f"image/upload/v1/{quote(name, safe='/')}"
    )


def file_url(field_file) -> str:
    """Resolve an ImageField/FileField value through the correct provider."""
    if not field_file:
        return ""
    name = getattr(field_file, "name", "") or ""
    if is_cloudinary_reference(name):
        return cloudinary_url(name)
    path = PurePosixPath(name)
    if (not name or "\\" in name or "\x00" in name or path.is_absolute()
            or ".." in path.parts or ":" in name):
        return ""
    try:
        return field_file.url
    except (AttributeError, TypeError, ValueError):
        return ""


def stored_reference_available(field_file) -> bool:
    """Verify a stored reference without an unbounded provider lookup."""
    if not field_file:
        return False
    name = getattr(field_file, "name", "") or ""
    if is_cloudinary_reference(name):
        # Membership means this exact content was verified before deployment.
        return bool(cloudinary_url(name))
    try:
        return bool(field_file.storage.exists(name))
    except (AttributeError, OSError, ConnectionError, TypeError, ValueError):
        return False


def source_url(value: str) -> str:
    """Preserve safe existing HTTPS sources without accepting active schemes."""
    if not isinstance(value, str) or not value:
        return ""
    try:
        parts = urlsplit(value.strip())
        if parts.scheme.lower() != "https" or not parts.hostname or parts.username or parts.password:
            return ""
        if parts.port not in (None, 443):
            return ""
        hostname = parts.hostname.rstrip(".").lower()
        if hostname == "localhost" or hostname.endswith(".localhost"):
            return ""
        try:
            address = ipaddress.ip_address(hostname)
        except ValueError:
            pass
        else:
            if not address.is_global:
                return ""
        return urlunsplit(parts._replace(scheme="https", fragment=""))
    except (TypeError, ValueError):
        return ""
