"""
Re-home the files of patients that were moved before files moved with them.

Earlier patient moves changed only `patient.institution`, so the videos and
attachments stayed under the old institution's slug: the new institution gets
403 on them and the old one can still fetch them. This command moves every
such file under the patient's current institution.

    manage.py repair_moved_patient_media            # dry run: lists patients
    manage.py repair_moved_patient_media --apply    # moves the files
"""
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from institution.media_move import PATIENT_FILE_FIELDS, PatientMediaMove
from patients.models import Patient


def _misplaced(patient):
    """Count this patient's files that are not under the current institution's slug."""
    slug = patient.institution.slug
    total = 0
    for model, field, folder in PATIENT_FILE_FIELDS:
        prefix = f"{slug}/{folder}/"
        names = model.objects.filter(patient=patient).values_list(field, flat=True)
        total += sum(1 for name in names if name and not name.startswith(prefix))
    return total


class Command(BaseCommand):
    help = "Move the files of already-moved patients under their current institution's slug."

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true', help="Move the files (default: dry run).")

    def handle(self, *args, **options):
        apply_changes = options['apply']
        patients = (
            Patient.objects.filter(institution__isnull=False)
            .filter(move_logs__isnull=False).distinct().select_related('institution')
        )
        found = fixed = left_behind = 0
        for patient in patients:
            count = _misplaced(patient)
            if not count:
                continue
            found += 1
            self.stdout.write(f"Patient {patient.pk}: {count} file(s) outside '{patient.institution.slug}'")
            if not apply_changes:
                continue
            media_move = PatientMediaMove(patient, patient.institution)
            try:
                with transaction.atomic():
                    transaction.on_commit(media_move.remove_originals)
                    media_move.apply()
            except BaseException:
                media_move.undo()
                raise
            for name in media_move.missing:
                self.stderr.write(f"  missing on disk, name left unchanged: {name}")
            for name in media_move.not_removed:
                self.stderr.write(f"  moved, but the old copy could not be removed: {name}")
            left_behind += len(media_move.not_removed)
            if not media_move.missing and not media_move.not_removed:
                fixed += 1
        verb = "repaired" if apply_changes else "need repair (dry run; use --apply)"
        self.stdout.write(self.style.SUCCESS(f"{fixed if apply_changes else found} patient(s) {verb}."))
        if left_behind:
            # A rerun cannot find them: the records already name the new files
            raise CommandError(
                f"{left_behind} old file(s) listed above may still be reachable by the "
                "previous institution. Delete them from the media folder by hand."
            )
