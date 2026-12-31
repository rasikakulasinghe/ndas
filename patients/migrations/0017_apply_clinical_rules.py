"""
Bring the stored rows in line with the clinical rules decided on 2026-12-31 (CR-15).

The rules are copied here on purpose: a migration must not change when the models do.
"""
from datetime import timedelta

from dateutil.relativedelta import relativedelta
from django.db import migrations
from django.utils import timezone

DOMAINS = ("gm", "fmv", "hsl", "seb")


def mark_default_apgar_scores(apps, schema_editor):
    """10/10/10 may be the old form default; nothing in the row tells the two apart."""
    apps.get_model("patients", "Patient").objects.filter(
        apgar_1=10, apgar_5=10, apgar_10=10
    ).update(apgar_unconfirmed=True)


def age_in_months(patient, day):
    """Completed calendar months, corrected below 37 weeks until 24 months of age."""
    start = timezone.localdate(patient.dob_tob)
    if patient.pog_wks < 37 and day < start + relativedelta(months=24):
        start += timedelta(days=280 - patient.pog_wks * 7 - patient.pog_days)
    if day < start:
        return 0
    age = relativedelta(day, start)
    return age.years * 12 + age.months


def recalculate_developmental_results(apps, schema_editor):
    """An area is now abnormal only when its upper age is below the child's age."""
    model = apps.get_model("patients", "DevelopmentalAssessment")
    changed = {True: [], False: [], None: []}
    for record in model.objects.select_related("patient").iterator():
        ranges = [(getattr(record, f"{d}_age_from"), getattr(record, f"{d}_age_to")) for d in DOMAINS]
        ranges = [r for r in ranges if r != (None, None)]
        if not ranges or any(None in r for r in ranges):
            result = None
        else:
            age = age_in_months(record.patient, timezone.localdate(record.date_of_assessment))
            result = all(age_to >= age for _age_from, age_to in ranges)
        if result != record.is_dx_normal:
            changed[result].append(record.pk)
    for result, pks in changed.items():
        for start in range(0, len(pks), 500):
            model.objects.filter(pk__in=pks[start:start + 500]).update(is_dx_normal=result)


class Migration(migrations.Migration):
    dependencies = [
        ("patients", "0016_clinical_rules"),
    ]

    operations = [
        migrations.RunPython(mark_default_apgar_scores, migrations.RunPython.noop),
        migrations.RunPython(recalculate_developmental_results, migrations.RunPython.noop),
    ]
