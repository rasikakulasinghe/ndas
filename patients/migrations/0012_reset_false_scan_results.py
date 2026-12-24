from django.db import migrations, models


def reset_false_clean(apps, schema_editor):
    """No scanner has ever existed: every stored 'clean' was written by a stub."""
    Attachment = apps.get_model('patients', 'Attachment')
    Attachment._base_manager.filter(scan_result='clean').update(scan_result='pending', is_scanned=False)


class Migration(migrations.Migration):

    dependencies = [
        ('patients', '0011_per_institution_identifier_uniqueness'),
    ]

    operations = [
        migrations.AlterField(
            model_name='attachment',
            name='scan_result',
            field=models.CharField(choices=[('pending', 'Not Scanned'), ('clean', 'Clean'), ('infected', 'Infected'), ('error', 'Scan Error')], default='pending', help_text='Result of virus scan', max_length=20, verbose_name='Scan Result'),
        ),
        # Not reversible to the old values, which were false; undoing keeps the reset.
        migrations.RunPython(reset_false_clean, migrations.RunPython.noop),
    ]
