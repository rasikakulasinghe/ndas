from django.db import migrations, models
from django.db.models import Q

DOMAINS = ("gm", "fmv", "hsl", "seb")


def clear_incomplete_results(apps, schema_editor):
    """Incomplete developmental assessments were stored as normal; they have no result."""
    no_range = Q()
    half_range = Q()
    for domain in DOMAINS:
        low, high = f"{domain}_age_from__isnull", f"{domain}_age_to__isnull"
        no_range &= Q(**{low: True, high: True})
        half_range |= Q(**{low: True, high: False}) | Q(**{low: False, high: True})
    model = apps.get_model("patients", "DevelopmentalAssessment")
    model.objects.filter(no_range | half_range).update(is_dx_normal=None)


def restore_old_results(apps, schema_editor):
    """The old column cannot be empty; the old rule called these records normal."""
    model = apps.get_model("patients", "DevelopmentalAssessment")
    model.objects.filter(is_dx_normal=None).update(is_dx_normal=True)


class Migration(migrations.Migration):
    dependencies = [
        ("patients", "0013_patient_choices_and_delivery_default"),
    ]

    operations = [
        migrations.AlterField(
            model_name="developmentalassessment",
            name="is_dx_normal",
            field=models.BooleanField(
                blank=True,
                db_column="isDxNormal",
                db_index=True,
                help_text=(
                    "Whether the overall developmental assessment is considered normal; "
                    "empty when the age ranges are incomplete"
                ),
                null=True,
                verbose_name="Is Diagnosis Normal",
            ),
        ),
        migrations.AlterField(
            model_name="gmassessment",
            name="diagnosis_conclusion",
            field=models.CharField(
                choices=[("NORMAL", "NORMAL"), ("ABNORMAL", "ABNORMAL")],
                db_index=True,
                help_text="Overall assessment conclusion",
                max_length=8,
                verbose_name="Diagnosis Conclusion",
            ),
        ),
        migrations.RunPython(clear_incomplete_results, restore_old_results),
    ]
