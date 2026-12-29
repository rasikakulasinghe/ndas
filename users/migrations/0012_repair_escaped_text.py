from django.db import migrations

from ndas.custom_codes.text_repair import repair_escaped_text


def repair(apps, schema_editor):
    """Older forms stored "<" as "&lt;", so the pages showed "&lt;" (F-159)."""
    repair_escaped_text(
        apps.get_model('users', 'CustomUser'),
        ('first_name', 'last_name', 'home_address', 'station_address', 'additional_notes'),
    )


class Migration(migrations.Migration):

    dependencies = [
        ('users', '0011_sync_superuser_user_type'),
    ]

    operations = [
        migrations.RunPython(repair, migrations.RunPython.noop),
    ]
