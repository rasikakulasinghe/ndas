"""Date helpers shared by the PDF and Excel reports"""

from django.utils import timezone


def age_in_days(born, when):
    """Whole days between two datetimes by the local calendar, or None if one is missing."""
    if not born or not when:
        return None
    return (timezone.localdate(when) - timezone.localdate(born)).days
