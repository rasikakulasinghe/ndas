from django.db import migrations

from ndas.custom_codes.text_repair import repair_escaped_text


def repair(apps, schema_editor):
    """Older forms stored "<" as "&lt;", so the pages showed "&lt;" (F-159)."""
    repair_escaped_text(apps.get_model('patients', 'Patient'), ('resustn_note',))
    repair_escaped_text(apps.get_model('patients', 'Attachment'), ('title', 'description'))


class Migration(migrations.Migration):

    dependencies = [
        ('patients', '0014_assessment_results'),
    ]

    operations = [
        migrations.RunPython(repair, migrations.RunPython.noop),
    ]
