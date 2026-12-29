"""Show rich text that users wrote in the editor."""
from django import template
from django.utils.safestring import mark_safe

from ndas.custom_codes.sanitization import sanitize_html

register = template.Library()


@register.filter
def rich_text(value):
    """Stored HTML as safe HTML: a tag that is not allowed is removed, its text stays."""
    return mark_safe(sanitize_html(value, strip=True))
