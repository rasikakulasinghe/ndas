from django.db import migrations, models

# No code reads these settings. The retention time of report files is
# REPORT_FILE_RETENTION_HOURS in ndas/settings.py.
UNUSED = {
    'temp_file_retention_hours': ('24', 'Number of hours to retain temporary report files before cleanup'),
    'max_async_wait_minutes': ('5', 'Maximum minutes to wait for async report generation before timeout'),
    'async_threshold_records': ('100', 'Number of records above which report generation becomes asynchronous'),
}


def remove_unused(apps, schema_editor):
    apps.get_model('reports', 'ReportConfig').objects.filter(key__in=UNUSED).delete()


def restore_unused(apps, schema_editor):
    ReportConfig = apps.get_model('reports', 'ReportConfig')
    for key, (value, description) in UNUSED.items():
        ReportConfig.objects.get_or_create(key=key, defaults={
            'value': value, 'value_type': 'INTEGER', 'description': description,
        })


class Migration(migrations.Migration):

    dependencies = [
        ('reports', '0002_populate_defaults'),
    ]

    operations = [
        migrations.RunPython(remove_unused, restore_unused),
        migrations.AlterField(
            model_name='reportconfig',
            name='key',
            field=models.CharField(
                db_index=True,
                help_text="Configuration key (only 'pdf_page_size' is used)",
                max_length=100,
                unique=True,
            ),
        ),
    ]
