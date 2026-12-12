"""
Private storage for generated reports and exports
"""

import os

from django.conf import settings


def get_reports_dir(*parts):
    """
    Return a folder under PRIVATE_REPORTS_ROOT as a string, creating it if needed.

    Generated files hold patient data: never write them to the media folder,
    where they would share a tree with files served at /media/.
    """
    path = os.path.join(settings.PRIVATE_REPORTS_ROOT, *parts)
    os.makedirs(path, exist_ok=True)
    return path
