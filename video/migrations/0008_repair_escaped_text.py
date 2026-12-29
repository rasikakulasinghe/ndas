from django.db import migrations

from ndas.custom_codes.text_repair import repair_escaped_text


def repair(apps, schema_editor):
    """Older forms stored "<" as "&lt;", so the pages showed "&lt;" (F-159)."""
    repair_escaped_text(
        apps.get_model('video', 'Video'),
        ('title', 'description'),
    )


class Migration(migrations.Migration):

    dependencies = [
        ('video', '0007_alter_video_video_file'),
    ]

    operations = [
        migrations.RunPython(repair, migrations.RunPython.noop),
    ]
