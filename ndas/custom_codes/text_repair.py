"""
One-time repair of text that older forms stored HTML-escaped.

Used by the migrations patients.0015, users.0012 and video.0008.
"""
import re

from django.db.models import Q

# The links that bleach.linkify() put around bare web and mail addresses.
_LINKIFIED_RE = re.compile(r'<a href="[^"]*"(?: rel="[^"]*")?>([^<]*)</a>')


def unescape_stored_text(text):
    """Undo one level of escaping: `&lt;5 &amp;amp; &gt;2` becomes `<5 &amp; >2`."""
    text = _LINKIFIED_RE.sub(r'\1', text)
    # "&amp;" last, or "&amp;lt;" would lose two levels.
    return text.replace('&lt;', '<').replace('&gt;', '>').replace('&amp;', '&')


def repair_escaped_text(model, fields):
    """Repair the fields of every row, without touching `updated_at` or files."""
    rows = model._base_manager.all()
    for field in fields:
        escaped = Q()
        for mark in ('&lt;', '&gt;', '&amp;', '<a href='):
            escaped |= Q(**{f'{field}__contains': mark})
        for pk, text in list(rows.filter(escaped).values_list('pk', field)):
            repaired = unescape_stored_text(text)
            if repaired != text:
                rows.filter(pk=pk).update(**{field: repaired})
