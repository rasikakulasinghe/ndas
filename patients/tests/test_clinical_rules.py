"""
Clinical rules decided for code review story CR-15: referral, reminders, corrected
age, developmental results, the HINE cut-off, and unrecorded APGAR and gestation.
"""
import importlib
from datetime import date, datetime, timedelta

from django.apps import apps
from django.urls import reverse
from django.utils import timezone

from ndas.custom_codes.custom_methods import get_all_diagnosis_data, getPatientList
from ndas.custom_codes.ndas_enums import PtStatus
from patients.forms import PatientForm
from patients.models import DevelopmentalAssessment, HINEAssessment, Patient
from patients.tests.test_patient_pages import PAGE_SETTINGS, PatientPagesBase, days_ago

WRITHING, FIRST_FIDGETY, NEXT_FIDGETY, HINE, REFERRAL = range(1, 6)
BEFORE_TERM_28 = 84  # days from a birth at 28 + 0 weeks to term


def noon(year, month, day):
    return timezone.make_aware(datetime(year, month, day, 12))


class ClinicalBase(PatientPagesBase):
    def baby(self, age_days, weeks=40, days=0, **extra):
        self.count = getattr(self, 'count', 1) + 1
        return self.make_patient(
            f'BHT-C{self.count}', born=days_ago(age_days), pog_wks=weeks, pog_days=days, **extra)

    def due(self, patient):
        """Indexes of the messages shown for this patient."""
        items = Patient.objects.get(pk=patient.pk).getRC
        return [i for i, item in enumerate(items or []) if i and item['display']]


@PAGE_SETTINGS
class ReferralTest(ClinicalBase):
    """F-007: referral needs an abnormal GMA and a HINE that is not normal."""

    def test_both_must_be_abnormal(self):
        for gma, score, expected in (
            ('ABNORMAL', 45, True), ('ABNORMAL', 73, True), ('ABNORMAL', None, True),
            ('ABNORMAL', 74, False), ('NORMAL', 45, False), (None, 45, False), (None, None, False),
        ):
            with self.subTest(gma=gma, score=score):
                patient = self.baby(1000)
                if gma:
                    self.gma(500, gma, patient)
                if score is not None:
                    self.hine(500, score, patient)
                self.assertIs(patient.isScreeningPositive, expected)
                self.assertEqual(self.due(patient), [REFERRAL] if expected else [])


@PAGE_SETTINGS
class ReminderTest(ClinicalBase):
    """F-022: corrected-age windows, and each reminder ends when the work is done."""

    def test_windows_of_a_term_baby(self):
        for age, expected in (
            (0, [WRITHING]), (62, [WRITHING]), (63, [FIRST_FIDGETY]),
            (146, [FIRST_FIDGETY, HINE]), (147, [HINE]), (700, [HINE]), (740, []), (1900, []),
        ):
            with self.subTest(age=age):
                self.assertEqual(self.due(self.baby(age)), expected)

    def test_windows_of_a_preterm_baby_use_corrected_age(self):
        for corrected, expected in (
            (-30, [WRITHING]), (62, [WRITHING]), (63, [FIRST_FIDGETY]), (147, [HINE]),
        ):
            with self.subTest(corrected=corrected):
                self.assertEqual(self.due(self.baby(BEFORE_TERM_28 + corrected, 28)), expected)

    def test_a_gma_ends_only_the_reminder_of_its_window(self):
        young = self.baby(30)
        self.gma(20, patient=young)
        self.assertEqual(self.due(young), [])
        older = self.baby(80)
        self.gma(60, patient=older)
        self.assertEqual(self.due(older), [NEXT_FIDGETY])
        self.gma(5, patient=older)
        self.assertEqual(self.due(older), [])

    def test_the_recording_date_decides_the_window(self):
        patient = self.baby(80)
        record = self.gma(60, patient=patient)
        record.date_of_assessment = days_ago(1)
        record.save()
        self.assertEqual(self.due(patient), [NEXT_FIDGETY])

    def test_hine_reminder_ends_with_the_hine(self):
        patient = self.baby(200)
        self.assertEqual(self.due(patient), [HINE])
        self.hine(1, 78, patient)
        self.assertEqual(self.due(patient), [])

    def test_no_reminders_after_discharge(self):
        patient = self.baby(200)
        self.cdic(1, True, patient)
        self.assertEqual(self.due(patient), [])


@PAGE_SETTINGS
class CorrectedAgeTest(ClinicalBase):
    """F-009, F-021: corrected below 37 weeks, until 24 months after birth."""

    def test_months(self):
        # 28 + 0 weeks on 1 Jan 2024: term is 25 Mar 2024.
        preterm = Patient(dob_tob=noon(2024, 1, 1), pog_wks=28, pog_days=0)
        almost = Patient(dob_tob=noon(2024, 1, 1), pog_wks=36, pog_days=6)
        term = Patient(dob_tob=noon(2024, 1, 1), pog_wks=37, pog_days=0)
        for patient, day, months in (
            (preterm, date(2024, 3, 24), 0), (preterm, date(2024, 4, 24), 0),
            (preterm, date(2024, 4, 25), 1), (preterm, date(2025, 12, 31), 21),
            (preterm, date(2026, 1, 1), 24), (term, date(2024, 1, 31), 0),
            (term, date(2024, 2, 1), 1), (almost, date(2024, 2, 22), 0),
            (almost, date(2024, 2, 23), 1),
        ):
            with self.subTest(weeks=patient.pog_wks, day=day):
                self.assertEqual(patient.corrected_months_on(day), months)

    def test_pages_show_postmenstrual_age_before_term(self):
        patient = self.baby(28, 28)
        self.assertEqual(patient.getCorrectedAge, 'Before term: 32 + 0 weeks postmenstrual age')
        self.assertEqual(patient.getCorrectedGestationalAge, '32 + 0')
        self.assertContains(self.page('view-patient', patient.pk), 'Before term: 32 + 0 weeks')
        self.assertEqual(self.baby(BEFORE_TERM_28, 28).getCorrectedAge, '0 Years 0 Months 0 Days')

    def test_correction_stops(self):
        old = self.baby(800, 28)
        self.assertEqual(old.getCorrectedAge, old.getCurrentAge)
        young = self.baby(600, 28)
        self.assertNotEqual(young.getCorrectedAge, young.getCurrentAge)


@PAGE_SETTINGS
class DevelopmentalResultTest(ClinicalBase):
    """F-008, F-009: only delay is abnormal, for the corrected age."""

    def result(self, patient, seen, low, high):
        return DevelopmentalAssessment.objects.create(
            patient=patient, date_of_assessment=seen, gm_age_from=low, gm_age_to=high,
            assessment_done_by='Dr D', added_by=self.user).is_dx_normal

    def test_only_delay_is_abnormal(self):
        patient = self.make_patient('BHT-T', born=noon(2024, 1, 1), pog_wks=40)
        seen = noon(2024, 11, 20)  # 10 completed months
        for low, high, normal in ((12, 14, True), (10, 10, True), (8, 10, True), (8, 9, False)):
            with self.subTest(low=low, high=high):
                self.assertIs(self.result(patient, seen, low, high), normal)

    def test_calendar_months(self):
        patient = self.make_patient('BHT-T', born=noon(2020, 1, 1), pog_wks=40)
        # 1,800 days: 60 months of 30 days, but 59 by the calendar.
        self.assertIs(self.result(patient, noon(2024, 12, 5), 58, 59), True)

    def test_prematurity(self):
        patient = self.make_patient('BHT-P', born=noon(2024, 1, 1), pog_wks=28)
        self.assertIs(self.result(patient, noon(2024, 7, 1), 3, 3), True)
        self.assertIs(self.result(patient, noon(2024, 7, 1), 1, 2), False)
        self.assertIs(self.result(patient, noon(2026, 1, 1), 21, 22), False)

    def test_correcting_the_gestation_recalculates(self):
        patient = self.make_patient('BHT-P', born=noon(2024, 1, 1), pog_wks=40)
        self.assertIs(self.result(patient, noon(2024, 7, 1), 3, 3), False)
        self.client.post(reverse('edit-patient', args=[patient.pk]),
                         self.form_data(patient, pog_wks='28'))
        record = patient.developmental_assessments.get()
        self.assertIs(record.is_dx_normal, True)
        self.assertContains(self.page('da-assessment-view', record.pk),
                            '3 completed months (corrected for prematurity)')


@PAGE_SETTINGS
class HineCutOffTest(ClinicalBase):
    """F-023: one cut-off at every age, kept in one place."""

    def test_status_lists_counts_and_bands_agree(self):
        for score, normal in ((73, False), (74, True)):
            with self.subTest(score=score):
                patient = self.baby(150)
                record = self.hine(1, score, patient)
                self.assertIs(record.is_normal, normal)
                self.assertIs(record.score_band == 'normal', normal)
                listed = Patient.objects.with_status_annotations().get(pk=patient.pk)
                self.assertIs(listed.isLastHINENormal, normal)
                self.assertIs(
                    getPatientList(PtStatus.DX_HINE, self.hospital).filter(pk=patient.pk).exists(),
                    not normal)
        self.assertEqual(get_all_diagnosis_data(self.hospital)['HINE'], 1)
        self.assertEqual(HINEAssessment.NORMAL_ABOVE, 73)


@PAGE_SETTINGS
class UnrecordedBirthDataTest(ClinicalBase):
    """F-010: nothing is filled in for the user."""

    NO_APGAR = {'apgar_1': '', 'apgar_5': '', 'apgar_10': ''}

    def edit(self, patient, **changes):
        response = self.client.post(
            reverse('edit-patient', args=[patient.pk]), self.form_data(patient, **changes))
        self.assertRedirects(response, reverse('manage-patients'))
        patient.refresh_from_db()

    def flagged(self):
        patient = self.make_patient('BHT-F', apgar_1=10, apgar_5=10, apgar_10=10)
        other = self.make_patient('BHT-G', apgar_1=9, apgar_5=10, apgar_10=10)
        migration = importlib.import_module('patients.migrations.0017_apply_clinical_rules')
        migration.mark_default_apgar_scores(apps, None)
        patient.refresh_from_db()
        other.refresh_from_db()
        self.assertTrue(patient.apgar_unconfirmed)
        self.assertFalse(other.apgar_unconfirmed)
        return patient

    def test_new_form_selects_nothing(self):
        form = self.page('add-patient').context['form']
        for name in ('pog_wks', 'pog_days', 'apgar_1', 'apgar_5', 'apgar_10'):
            with self.subTest(field=name):
                self.assertIn('<option value="" selected>', str(form[name]))
        self.assertNotIn('apgar_checked', form.fields)

    def test_new_patient_without_scores(self):
        data = self.form_data(bht='777', **self.NO_APGAR)
        self.client.post(reverse('add-patient'), data)
        patient = Patient.objects.get(bht='777')
        self.assertEqual((patient.apgar_1, patient.apgar_5, patient.apgar_10), (None,) * 3)
        self.assertEqual(patient.getAPGAR, 'Not recorded')

    def test_gestation_is_required(self):
        for name in ('pog_wks', 'pog_days'):
            with self.subTest(field=name):
                form = PatientForm(self.form_data(bht='778', **{name: ''}))
                self.assertFalse(form.is_valid())
                self.assertEqual(list(form.errors), [name])

    def test_scores_are_kept_partly_and_zero_is_a_score(self):
        self.edit(self.patient, apgar_1='0', apgar_5='', apgar_10='8')
        self.assertEqual(self.patient.getAPGAR, '0 - Not recorded - 8')

    def test_old_default_scores_are_marked_until_checked(self):
        patient = self.flagged()
        ten = {'apgar_1': '10', 'apgar_5': '10', 'apgar_10': '10'}
        self.assertContains(self.page('view-patient', patient.pk), 'may not have been recorded')
        self.assertContains(self.page('edit-patient', patient.pk), 'name="apgar_checked"')
        self.edit(patient, **ten)
        self.assertTrue(patient.apgar_unconfirmed)
        self.edit(patient, apgar_checked='on', **ten)
        self.assertFalse(patient.apgar_unconfirmed)
        self.assertEqual(patient.apgar_1, 10)
        self.assertNotContains(self.page('view-patient', patient.pk), 'may not have been recorded')
        self.assertNotContains(self.page('edit-patient', patient.pk), 'name="apgar_checked"')

    def test_correcting_the_scores_clears_the_mark(self):
        patient = self.flagged()
        self.edit(patient, **self.NO_APGAR)
        self.assertFalse(patient.apgar_unconfirmed)
        self.assertIsNone(patient.apgar_1)


class StoredResultsMigrationTest(ClinicalBase):
    def test_migration_gives_the_same_results_as_the_model(self):
        preterm = self.make_patient('BHT-P', born=noon(2024, 1, 1), pog_wks=28)
        term = self.make_patient('BHT-T', born=noon(2024, 1, 1), pog_wks=40)
        expected = {}
        for patient in (preterm, term):
            for low, high in ((3, 3), (1, 2), (8, 9), (None, None)):
                for seen in (noon(2024, 2, 1), noon(2024, 7, 1), noon(2026, 1, 1)):
                    record = DevelopmentalAssessment.objects.create(
                        patient=patient, date_of_assessment=seen, gm_age_from=low, gm_age_to=high,
                        assessment_done_by='Dr D', added_by=self.user)
                    expected[record.pk] = record.is_dx_normal
        self.assertEqual(set(expected.values()), {True, False, None})
        migration = importlib.import_module('patients.migrations.0017_apply_clinical_rules')
        for wrong in (True, False, None):
            DevelopmentalAssessment.objects.update(is_dx_normal=wrong)
            migration.recalculate_developmental_results(apps, None)
            self.assertEqual(
                dict(DevelopmentalAssessment.objects.values_list('pk', 'is_dx_normal')), expected)
