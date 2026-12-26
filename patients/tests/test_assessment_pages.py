"""
Assessment forms, pages, lists and results (code review story CR-04).
"""
import importlib
from datetime import timedelta

from django.apps import apps
from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils import timezone

from ndas.custom_codes.custom_methods import get_all_diagnosis_data, getPatientList
from ndas.custom_codes.ndas_enums import PtStatus
from patients.forms import (
    CDICRecordForm, DevelopmentalAssessmentForm, GeneralPaediatricAssessmentForm,
    GMAssessmentForm, HINEAssessmentForm,
)
from patients.models import (
    Bookmark, CDICRecord, DevelopmentalAssessment, DiagnosisList,
    GeneralPaediatricAssessment, GMAssessment, Patient,
)
from patients.tests.test_patient_pages import PAGE_SETTINGS, PatientPagesBase, days_ago
from patients.timeline_utils import get_patient_timeline_events
from video.models import Video


def stamp(days):
    return timezone.localtime(days_ago(days)).strftime('%Y-%m-%dT%H:%M')


def day(days):
    return (timezone.localdate() - timedelta(days=days)).isoformat()


class AssessmentBase(PatientPagesBase):
    def setUp(self):
        super().setUp()
        self.normal, self.fidgety, self.cramped = (
            DiagnosisList.objects.create(abr=abr, title=title, description='x')
            for abr, title in (
                ('Normal', 'Normal'), ('FMs', 'Fidgety movements'), ('CS', 'Cramped movements'),
            )
        )

    def video(self, days=10, title='Clip'):
        return Video.objects.create(
            patient=self.patient, title=title, recorded_on=days_ago(days), added_by=self.user)

    def gpa(self, days, **extra):
        values = dict(
            patient=self.patient, assessment_date=days_ago(days), healthcare_provider='Dr G',
            current_problems='x', physical_examination='x', investigation_summary='x',
            prescribed_medications='x', next_plan='x', added_by=self.user)
        values.update(extra)
        return GeneralPaediatricAssessment.objects.create(**values)

    def da_data(self, **changes):
        return {'date_of_assessment': stamp(10), 'assessment_done_by': 'Dr D',
                'gm_age_from': '12', 'gm_age_to': '14', **changes}

    def gma_data(self, **changes):
        return {'date_of_assessment': stamp(5), 'diagnosis': [self.normal.pk],
                'diagnosis_conclusion': 'NORMAL', 'management_plan': 'Review', **changes}

    def bookmark(self, record, kind):
        return Bookmark.objects.create(
            title='Mine', bookmark_type=kind, object_id=record.pk, owner=self.user,
            added_by=self.user)


@PAGE_SETTINGS
class DevelopmentalResultTest(AssessmentBase):
    """F-043: no result without at least one full range and no half range."""

    def errors(self, **changes):
        return DevelopmentalAssessmentForm(self.da_data(**changes), patient=self.patient).errors

    def test_form_needs_a_full_range(self):
        self.assertEqual(self.errors(), {})
        self.assertEqual(self.errors(gm_age_from='0'), {})
        self.assertIn('__all__', self.errors(gm_age_from='', gm_age_to=''))
        self.assertEqual(list(self.errors(gm_age_to='')), ['gm_age_to'])
        self.assertEqual(list(self.errors(seb_age_to='9')), ['seb_age_from'])
        # A value that is itself wrong gets one message, not also "enter both ages".
        self.assertEqual(len(self.errors(gm_age_to='99')['gm_age_to']), 1)

    def test_pages_show_the_errors(self):
        record = self.da(10, 12, 14)
        for name, pk in (('da-assessment-add', self.patient.pk), ('da-assessment-edit', record.pk)):
            with self.subTest(page=name):
                url = reverse(name, args=[pk])
                self.assertContains(
                    self.client.post(url, self.da_data(gm_age_from='', gm_age_to='')),
                    'at least one developmental area')
                self.assertContains(
                    self.client.post(url, self.da_data(gm_age_to='')), 'Enter both ages')
        self.assertEqual(DevelopmentalAssessment.objects.count(), 1)

    def test_result_has_three_states(self):
        self.assertIs(self.da(10, 13, 13).is_dx_normal, True)
        self.assertIs(self.da(10, 1, 2).is_dx_normal, False)
        self.assertIsNone(self.da(10).is_dx_normal)
        self.assertIsNone(self.da(10, 13, None).is_dx_normal)

    def test_incomplete_is_neither_normal_nor_abnormal(self):
        record = self.da(10)
        for name, args in (
            ('da-assessment-view', [record.pk]), ('da-assessment-manager', []),
            ('view-patient', [self.patient.pk]),
        ):
            with self.subTest(page=name):
                self.assertContains(self.page(name, *args), 'Incomplete' if args else 'INCOMPLETE')
        event = next(e for e in get_patient_timeline_events(self.patient)
                     if e['type'] == 'developmental')
        self.assertIn('Incomplete', event['description'])
        self.assertEqual(event['color'], 'secondary')
        self.assertEqual(Patient.objects.get(pk=self.patient.pk).getDiagnosisList[2], 'Incomplete')
        self.assertEqual(get_all_diagnosis_data(self.hospital)['DA'], 0)
        for status in (PtStatus.DX_NORMAL, PtStatus.DIAGNOSED, PtStatus.DX_DA_NORMAL,
                       PtStatus.DX_DA_ABNORMAL):
            with self.subTest(status=status):
                self.assertFalse(getPatientList(status, self.hospital).exists())
        self.assertContains(self.page('manage-patients'), 'NOT ASSESSED')

    def test_incomplete_record_does_not_replace_the_last_result(self):
        self.da(50, 1, 2)
        self.da(10)
        fresh = Patient.objects.get(pk=self.patient.pk)
        self.assertFalse(fresh.isLastDANormal)
        self.assertFalse(getPatientList(PtStatus.ALL, self.hospital).get().isLastDANormal)

    def test_migration_clears_results_of_incomplete_records(self):
        kept = [self.da(10, 13, 13), self.da(10, 1, 2)]
        cleared = [self.da(10), self.da(10, None, 13)]
        half = self.da(10, 13, 13)
        DevelopmentalAssessment.objects.filter(pk=half.pk).update(seb_age_from=3)
        cleared.append(half)
        for record in cleared:
            DevelopmentalAssessment.objects.filter(pk=record.pk).update(is_dx_normal=True)
        migration = importlib.import_module('patients.migrations.0014_assessment_results')
        migration.clear_incomplete_results(apps, None)
        stored = dict(DevelopmentalAssessment.objects.values_list('pk', 'is_dx_normal'))
        self.assertEqual([stored[r.pk] for r in kept], [True, False])
        self.assertEqual([stored[r.pk] for r in cleared], [None] * 3)


@PAGE_SETTINGS
class GMAConclusionTest(AssessmentBase):
    """F-044, F-106, F-108."""

    def form(self, **changes):
        return GMAssessmentForm(self.gma_data(**changes), patient=self.patient)

    def test_nothing_is_preselected(self):
        page = self.page('assessment-add', self.patient.pk, self.video().pk)
        self.assertInHTML('<option value="" selected>Select the conclusion</option>',
                          page.content.decode())
        self.assertIn('diagnosis_conclusion', self.form(diagnosis_conclusion='').errors)
        with self.assertRaises(ValidationError):
            GMAssessment.objects.create(
                patient=self.patient, video_file=self.video(title='B'), date_of_assessment=days_ago(1))

    def test_normal_conclusion_rejects_abnormal_diagnoses(self):
        for ticked, conclusion, valid in (
            ([self.normal], 'NORMAL', True), ([self.fidgety], 'NORMAL', True),
            ([self.cramped], 'ABNORMAL', True), ([self.cramped], 'NORMAL', False),
            ([self.normal, self.cramped], 'NORMAL', False),
        ):
            with self.subTest(ticked=ticked, conclusion=conclusion):
                form = self.form(diagnosis=[d.pk for d in ticked], diagnosis_conclusion=conclusion)
                self.assertEqual(form.is_valid(), valid, form.errors)
                if not valid:
                    self.assertIn('Cramped movements', str(form.errors['diagnosis_conclusion']))

    def test_edit_rejects_the_conflict(self):
        record = self.gma(5, 'ABNORMAL')
        for name, pk in (('assessment-edit', record.pk),
                         ('assessment-edit-by-file-id', record.video_file_id)):
            with self.subTest(page=name):
                response = self.client.post(
                    reverse(name, args=[pk]), self.gma_data(diagnosis=[self.cramped.pk]))
                self.assertContains(response, 'Cramped movements')
                record.refresh_from_db()
                self.assertEqual(record.diagnosis_conclusion, 'ABNORMAL')

    def test_old_conflicting_record_shows_its_diagnoses(self):
        record = self.gma(5)
        record.diagnosis.add(self.normal, self.cramped)
        html = self.page('assessment-view', record.pk)
        self.assertContains(html, 'Cramped movements')
        self.assertContains(html, 'does not agree')
        self.assertIn('Cramped movements', record.diagnosis_display)
        record.diagnosis.remove(self.cramped)
        self.assertNotContains(self.page('assessment-view', record.pk), 'does not agree')

    def test_page_shows_the_date_and_the_age(self):
        record = self.gma(5)
        html = self.page('assessment-view', record.pk)
        when = timezone.localtime(record.date_of_assessment).strftime('%b %d, %Y %H:%M')
        self.assertContains(html, when)
        self.assertContains(html, 'Age at Assessment')
        self.assertNotContains(html, 'None')

    def test_duplicate_is_reported_with_a_link(self):
        existing = self.gma(5)
        url = reverse('assessment-add', args=[self.patient.pk, existing.video_file_id])
        target = reverse('assessment-view', args=[existing.pk])
        data = self.client.post(
            url, self.gma_data(), headers={'X-Requested-With': 'XMLHttpRequest'}).json()
        self.assertFalse(data['success'])
        self.assertEqual(data['redirect_url'], target)
        self.assertRedirects(self.client.post(url, self.gma_data()), target)
        self.assertNotContains(
            self.page('assessment-add', self.patient.pk, self.video(title='New').pk), 'PLACEHOLDER')

    def test_new_assessment_is_saved(self):
        url = reverse('assessment-add', args=[self.patient.pk, self.video().pk])
        data = self.client.post(
            url, self.gma_data(), headers={'X-Requested-With': 'XMLHttpRequest'}).json()
        self.assertTrue(data['success'], data)
        self.assertEqual(list(GMAssessment.objects.get().diagnosis.all()), [self.normal])


@PAGE_SETTINGS
class AssessmentDateTest(AssessmentBase):
    def test_dates_before_birth_are_refused_by_every_form(self):
        """F-103."""
        forms = {
            GMAssessmentForm: ('date_of_assessment', stamp, self.gma_data()),
            CDICRecordForm: ('assessment_date', day, {}),
            GeneralPaediatricAssessmentForm: ('assessment_date', stamp, {
                'healthcare_provider': 'x', 'current_problems': 'x', 'physical_examination': 'x',
                'investigation_summary': 'x', 'prescribed_medications': 'x', 'next_plan': 'x'}),
            HINEAssessmentForm: ('date_of_assessment', stamp, {
                'score': '70', 'assessment_done_by': 'x'}),
            DevelopmentalAssessmentForm: ('date_of_assessment', stamp, self.da_data()),
        }
        for form, (field, text, data) in forms.items():
            with self.subTest(form=form.__name__):
                before = form({**data, field: text(401)}, patient=self.patient)
                self.assertEqual(list(before.errors), [field])
                self.assertEqual(len(before.errors[field]), 1)
                self.assertEqual(form({**data, field: text(399)}, patient=self.patient).errors, {})

    def test_cdic_on_the_day_of_birth_is_allowed(self):
        self.assertEqual(CDICRecordForm({'assessment_date': day(400)}, patient=self.patient).errors, {})

    def test_add_and_edit_pages_refuse_dates_before_birth(self):
        self.gma(5), self.cdic(5), self.gpa(5)
        gpa = {'assessment_date': stamp(500), 'healthcare_provider': 'x', 'current_problems': 'x',
               'physical_examination': 'x', 'investigation_summary': 'x',
               'prescribed_medications': 'x', 'next_plan': 'x'}
        gma = self.gma_data(date_of_assessment=stamp(500))
        for name, args, data in (
            ('assessment-add', [self.patient.pk, self.video(title='B').pk], gma),
            ('assessment-edit', [GMAssessment.objects.get().pk], gma),
            ('cdic-assessment-add', [self.patient.pk], {'assessment_date': day(500)}),
            ('cdic-assessment-edit', [CDICRecord.objects.get().pk], {'assessment_date': day(500)}),
            ('gpa-add', [self.patient.pk], gpa),
            ('gpa-edit', [GeneralPaediatricAssessment.objects.get().pk], gpa),
        ):
            with self.subTest(page=name):
                self.assertContains(
                    self.client.post(reverse(name, args=args), data), 'before patient birth date')

    def test_invalid_cdic_edit_keeps_the_text(self):
        """F-046."""
        response = self.client.post(
            reverse('cdic-assessment-edit', args=[self.cdic(5).pk]),
            {'assessment_date': day(-3), 'assessment': 'A long typed note'})
        self.assertContains(response, 'A long typed note')
        self.assertContains(response, 'cannot be in the future')

    def test_cdic_discharge_without_assessment_date(self):
        """F-102."""
        data = {'is_discharged': 'on', 'discharge_date': day(1), 'discharged_by': 'Dr C'}
        for bad in ('', 'not a date'):
            with self.subTest(date=bad):
                response = self.client.post(
                    reverse('cdic-assessment-add', args=[self.patient.pk]),
                    {**data, 'assessment_date': bad})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(
                    list(response.context['cdic_assemnt_form'].errors), ['assessment_date'])


@PAGE_SETTINGS
class AssessmentListTest(AssessmentBase):
    LISTS = ('cdic-assessment-manager', 'da-assessment-manager', 'hine-assessment-manager',
             'gpa-manager')

    def make(self, name, days=5):
        return {
            'cdic-assessment-manager': self.cdic, 'gpa-manager': self.gpa,
            'da-assessment-manager': lambda d: self.da(d, 1, 2),
            'hine-assessment-manager': lambda d: self.hine(d, 30),
        }[name](days)

    def rows(self, response):
        for key in ('cdic_record_list', 'da_record_list', 'hine_record_list', 'gpa_page_obj'):
            if key in response.context:
                return {r.pk for r in response.context[key]}

    def test_every_page_of_records_can_be_opened(self):
        """F-109."""
        for name in self.LISTS:
            with self.subTest(list=name):
                records = [self.make(name) for _ in range(26)]
                for url_name, args in ((name, []), (f'{name}-patient', [self.patient.pk])
                                       if name != 'gpa-manager'
                                       else ('gpa-manager-patient', [self.patient.pk])):
                    first = self.page(url_name, *args)
                    self.assertContains(first, 'of <strong>26</strong>')
                    self.assertContains(first, 'href="?page=2"')
                    second = self.page(url_name, *args, page=2)
                    self.assertEqual(
                        self.rows(first) | self.rows(second), {r.pk for r in records})

    def test_search_and_filters_are_real_controls(self):
        """F-110."""
        for name, search in zip(self.LISTS, ('search_patient',) * 3 + ('search',)):
            with self.subTest(list=name):
                self.make(name)
                html = self.page(name, **{search: 'Page & Baby', 'date_range': 'week'})
                self.assertContains(html, f'name="{search}"')
                self.assertContains(html, 'value="Page &amp; Baby"')
                # The other filters survive a new search, and the search a new filter.
                self.assertContains(html, '<input type="hidden" name="date_range" value="week">')
                self.assertContains(html, f'href="?{search}=Page+%26+Baby&amp;')
                self.assertNotContains(html, 'Export Records')
                self.assertNotContains(html, 'class="dropdown-item" href="#"')
                self.assertContains(html, 'match')  # the empty list says a filter is on
        self.assertNotContains(self.page('assessment-manager'), 'Export Records')

    def test_search_on_a_patients_own_list(self):
        for name, search, maker in (
            ('cdic-assessment-manager-patient', 'created_by', self.cdic),
            ('da-assessment-manager-patient', 'assessor', lambda d: self.da(d, 1, 2)),
            ('hine-assessment-manager-patient', 'search_assessor', lambda d: self.hine(d, 30)),
            ('gpa-manager-patient', 'search', self.gpa),
        ):
            with self.subTest(list=name):
                record = maker(5)
                html = self.page(name, self.patient.pk, **{search: 'd'})
                self.assertContains(html, f'name="{search}"')
                self.assertEqual(self.rows(html), {record.pk})
                self.assertEqual(
                    self.rows(self.page(name, self.patient.pk, **{search: 'nobody'})), set())

    def cdic_next(self, days, **extra):
        record = self.cdic(50, **extra)
        when = timezone.localtime().replace(hour=0, minute=1) + timedelta(days=days)
        CDICRecord.objects.filter(pk=record.pk).update(next_appointment_date=when)
        return record

    def test_cdic_badges_and_filters_agree(self):
        """F-107."""
        records = {
            'discharged': [self.cdic_next(-5, discharged=True)],
            'overdue': [self.cdic_next(-5)],
            'scheduled': [self.cdic_next(0), self.cdic_next(5)],
            'not_scheduled': [self.cdic(50)],
        }
        badges = {'discharged': ['DISCHARGED'], 'overdue': ['OVERDUE'],
                  'scheduled': ['DUE TODAY', 'SCHEDULED'], 'not_scheduled': ['NOT SCHEDULED']}
        for status, expected in records.items():
            for name, args in (('cdic-assessment-manager', []),
                               ('cdic-assessment-manager-patient', [self.patient.pk])):
                with self.subTest(status=status, list=name):
                    html = self.page(name, *args, follow_up_status=status)
                    self.assertEqual(self.rows(html), {r.pk for r in expected})
                    text = html.content.decode()
                    for badge in ('DISCHARGED', 'OVERDUE', 'DUE TODAY', 'SCHEDULED', 'NOT SCHEDULED'):
                        self.assertEqual(
                            text.count(f'mr-1"></i>{badge}\n'), int(badge in badges[status]), badge)

    def test_da_filters(self):
        normal, delayed, incomplete = self.da(5, 13, 13), self.da(5, 1, 2), self.da(5)
        for status, record in (('normal', normal), ('delayed', delayed), ('incomplete', incomplete)):
            for name, args in (('da-assessment-manager', []),
                               ('da-assessment-manager-patient', [self.patient.pk])):
                with self.subTest(status=status, list=name):
                    self.assertEqual(
                        self.rows(self.page(name, *args, development_status=status)), {record.pk})

    def test_gpa_filter_works_on_a_patients_own_list(self):
        active = self.gpa(5)
        left = self.gpa(5, is_discharged=True, discharged_authorized_by=self.user)
        for value, record in (('active', active), ('discharged', left)):
            with self.subTest(filter=value):
                self.assertEqual(
                    self.rows(self.page('gpa-manager-patient', self.patient.pk, filter=value)),
                    {record.pk})

    def test_bookmark_does_not_hide_the_status(self):
        """F-107."""
        for name, kind, record, badge in (
            ('cdic-assessment-manager', 'CDICR', self.cdic_next(-5), 'OVERDUE'),
            ('da-assessment-manager', 'DA', self.da(5, 1, 2), 'DELAY'),
            ('hine-assessment-manager', 'HINE', self.hine(5, 30), 'SEVERE ABNORMALITY'),
        ):
            with self.subTest(list=name):
                self.bookmark(record, kind)
                html = self.page(name)
                self.assertContains(html, 'BOOKMARKED')
                self.assertContains(html, f'mr-1"></i>{badge}')


@PAGE_SETTINGS
class AssessmentPageTest(AssessmentBase):
    def test_social_domain_shows_both_ages(self):
        """F-104."""
        record = self.da(5, 0, 14)
        DevelopmentalAssessment.objects.filter(pk=record.pk).update(seb_age_from=6, seb_age_to=9)
        html = self.page('da-assessment-view', record.pk)
        self.assertContains(html, '6 to 9 months')
        self.assertContains(html, '0 to 14 months')

    def test_blank_fields_are_not_printed_as_none(self):
        """F-196."""
        cdic, da = self.cdic(5), self.da(5)
        Patient.objects.filter(pk=self.patient.pk).update(bht=None)
        for name, record in (('cdic-assessment-view', cdic), ('da-assessment-view', da),
                             ('hine-assessment-view', self.hine(5, 70)),
                             ('assessment-view', self.gma(5))):
            with self.subTest(page=name):
                html = self.page(name, record.pk)
                self.assertNotContains(html, 'None')
                self.assertContains(html, 'Not recorded')

    def test_scripts_select_their_own_form(self):
        """F-195: the page of a super admin starts with the institution form."""
        for name, pk, form_id in (
            ('hine-assessment-add', self.patient.pk, 'hine-form'),
            ('hine-assessment-edit', self.hine(5, 70).pk, 'hine-form'),
            ('cdic-assessment-add', self.patient.pk, 'cdic-form'),
            ('da-assessment-add', self.patient.pk, 'da-form'),
        ):
            with self.subTest(page=name):
                html = self.page(name, pk)
                self.assertContains(html, f'id="{form_id}"', count=1)
                self.assertContains(html, f"getElementById('{form_id}')")
                self.assertNotContains(html, "querySelector('form')")
