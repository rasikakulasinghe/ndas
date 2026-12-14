"""
Move a patient's media files into another institution's partition.

Media access is authorized by the institution slug in the file's path, so a
patient move has to re-home the files as well as the records. Local
FileSystemStorage only.

Usage, around the database transaction of the move:

    media_move = PatientMediaMove(patient, destination)
    try:
        with transaction.atomic():
            transaction.on_commit(media_move.remove_originals)
            media_move.apply()
            ...
    except BaseException:
        media_move.undo()
        raise

A writer calls rehome_if_moved(record) after saving a new file.
"""
import logging
import os
import posixpath
import shutil
import stat

from django.db import transaction
from django.db.models import F
from django.utils.crypto import get_random_string

from patients.models import Attachment, Patient
from video.models import Video

logger = logging.getLogger(__name__)

# (model, file field, folder inside the institution partition)
PATIENT_FILE_FIELDS = (
    (Video, 'video_file', 'videos'),
    (Attachment, 'attachment', 'attachments'),
)


def _is_referenced(name):
    """Return True if any Video or Attachment record holds exactly this name."""
    return any(
        model.objects.filter(**{field: name}).exists()
        for model, field, _folder in PATIENT_FILE_FIELDS
    )


def _is_file(path):
    """
    Return False only if there is no file at `path`.

    Unlike os.path.isfile(), any other error is raised, so that a file that
    cannot be examined fails the move instead of being left behind.
    """
    try:
        return stat.S_ISREG(os.stat(path).st_mode)
    except (FileNotFoundError, NotADirectoryError):
        return False


def _unique_name(storage, directory, basename, max_length):
    """
    Return a name in `directory` that no file or record holds.

    Not storage.get_available_name(): that ignores records whose file is
    missing, and fails on long names containing several dots.
    """
    root, ext = posixpath.splitext(basename)
    suffix = ''
    while True:
        keep = max_length - len(f"{directory}/{suffix}{ext}")
        if keep < 1:
            raise ValueError(f"No file name of {max_length} characters fits in '{directory}'")
        name = f"{directory}/{root[:keep]}{suffix}{ext}"
        if not os.path.lexists(storage.path(name)) and not _is_referenced(name):
            return name
        suffix = f"_{get_random_string(7)}"


class PatientMediaMove:
    """
    One patient's file moves: apply(), then remove_originals() or undo().

    With `record`, only that Video or Attachment is moved.
    """

    def __init__(self, patient, destination, record=None):
        self.patient = patient
        self.destination = destination
        self.record = record
        self.missing = []       # names recorded in the database but not on disk
        self.not_removed = []   # originals that could not be deleted after commit
        self._originals = []    # (storage, old name)
        self._copies = []       # absolute paths created by this move
        self._committed = False

    def apply(self):
        """
        Place each file under the destination slug and rename its records.

        Call inside the move's transaction. Originals are left where they are.
        """
        for model, field, folder in PATIENT_FILE_FIELDS:
            if self.record is not None and not isinstance(self.record, model):
                continue
            model_field = model._meta.get_field(field)
            storage = model_field.storage
            directory = f"{self.destination.slug}/{folder}"
            records = model.objects.filter(patient=self.patient)
            if self.record is not None:
                records = records.filter(pk=self.record.pk)
            names = sorted(set(records.values_list(field, flat=True)))

            for name in names:
                if not name or name.startswith(f"{directory}/"):
                    continue
                if not _is_file(storage.path(name)):
                    logger.warning(
                        "Patient %s move: file '%s' is missing on disk; name left unchanged",
                        self.patient.pk, name,
                    )
                    self.missing.append(name)
                    continue

                new_name = _unique_name(
                    storage, directory, posixpath.basename(name), model_field.max_length
                )
                self._place(storage.path(name), storage.path(new_name))
                # update(), not save(): save() re-validates and re-reads metadata
                records.filter(**{field: name}).update(**{field: new_name})
                self._originals.append((storage, name))

    def _place(self, source, target):
        """Create `target` with the content of `source`, never overwriting."""
        os.makedirs(os.path.dirname(target), exist_ok=True)
        try:
            os.link(source, target)
        except FileExistsError:
            raise
        except OSError:
            # Different volume, or a filesystem without hard links
            with open(source, 'rb') as reader, open(target, 'xb') as writer:
                # Recorded before copying so that undo() removes a partial copy
                self._copies.append(target)
                shutil.copyfileobj(reader, writer)
            shutil.copymode(source, target)
        else:
            self._copies.append(target)

    def undo(self):
        """Remove the new copies. Does nothing once the move has committed."""
        if self._committed:
            return
        for path in self._copies:
            try:
                os.remove(path)
            except OSError:
                logger.exception(
                    "Patient %s move failed: could not remove new copy '%s'",
                    self.patient.pk, path,
                )
        self._copies = []

    def remove_originals(self):
        """
        Delete the old files that no record names. Run only after commit.

        Never raises: the move is already committed.
        """
        self._committed = True
        for storage, name in self._originals:
            try:
                if not _is_referenced(name):
                    storage.delete(name)
            except Exception:
                logger.exception(
                    "Patient %s moved, but the original file '%s' could not be removed",
                    self.patient.pk, name,
                )
                self.not_removed.append(name)


def rehome_if_moved(record):
    """
    Move the file of a just-saved Video or Attachment if its patient has moved.

    A move lists the patient's files once, so a file saved afterwards under the
    old slug would be left behind. Call after saving. Never raises.

    `record` keeps the old name in memory, so do not save it again.
    """
    media_move = None
    try:
        # save() can leave the file open, and Windows cannot remove an open file
        for model, field, _folder in PATIENT_FILE_FIELDS:
            if isinstance(record, model):
                getattr(record, field).close()
        with transaction.atomic():
            patients = Patient.objects.filter(pk=record.patient_id)
            # A write that changes nothing: it waits for a running move to
            # finish, so that the institution read next is the current one
            patients.update(institution=F('institution'))
            patient = patients.select_related('institution').get()
            if patient.institution is None:
                return
            media_move = PatientMediaMove(patient, patient.institution, record=record)
            transaction.on_commit(media_move.remove_originals)
            media_move.apply()
    except BaseException as error:
        if media_move is not None:
            media_move.undo()
        if not isinstance(error, Exception):
            raise
        logger.exception(
            "Patient %s: could not re-home the file of %s %s",
            record.patient_id, type(record).__name__, record.pk,
        )
