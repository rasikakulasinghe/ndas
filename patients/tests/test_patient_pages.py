"""
Patient form, page, search, list and dashboard behaviour (code review story CR-03).
"""
import datetime
from datetime import timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import connection
from django.test import SimpleTestCase, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import NoReverseMatch, reverse
from django.utils import timezone

from institution.models import Institution
from ndas.custom_codes.custom_methods import (
    date_range_start,
    get_all_diagnosis_data,
    get_gma_diagnosis_data,
    get_registrations_data_barchart,
    getPatientList,
)
from ndas.custom_codes.ndas_enums import PtStatus
from ndas.custom_codes.validators import is_valid_person_name
from patients.forms import GeneralPaediatricAssessmentForm, PatientForm
from patients.models import (
    Bookmark,
    CDICRecord,
    DevelopmentalAssessment,
    DiagnosisList,
    GMAssessment,
    GeneralPaediatricAssessment,
    Help,
    HINEAssessment,
    IndicationsForGMA,
    Patient,
)
from patients.timeline_utils import get_event_age_at_time, get_patient_timeline_events
from referral.utils import build_patient_snapshot
from video.models import Video

User = get_user_model()

PAGE_SETTINGS = override_settings(
    MULTI_INSTITUTION_ENABLED=True,
    STORAGES={
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    },
)

SINHALA_NAME = 'ශ්‍රී කුමාරි'  # vowel signs and a zero-width joiner
TAMIL_NAME = 'கிருஷ்ணா'


def days_ago(days):
    return timezone.now() - timedelta(days=days)


class PatientPagesBase(TestCase):
    def setUp(self):
        cache.clear()  # rate limits
        self.hospital = Institution.objects.create(name='City Hospital', slug='city')
        self.other = Institution.objects.create(name='Lake Clinic', slug='lake')
        self.user = self.make_user('doctor', self.hospital)
        self.client.force_login(self.user)
        self.patient = self.make_patient()

    def make_user(self, username, institution, **extra):
        return User.objects.create_user(
            username=username, password='testpass123', email=f'{username}@test.com',
            is_staff=True, institution=institution, **extra,
        )

    def make_patient(self, bht='BHT-1', born=None, **extra):
        values = dict(
            bht=bht, baby_name='Page Baby', mother_name='Page Mother', gender='Male',
            dob_tob=born or days_ago(400), mo_delivery='Normal vaginal delivery (NVD)',
            pog_wks=38, pog_days=0, birth_weight=3000, ofc=34, tp_mobile='0771234567',
            added_by=self.user, institution=self.hospital,
        )
        values.update(extra)
        return Patient.objects.create(**values)

    def gma(self, days, conclusion='NORMAL', patient=None):
        patient = patient or self.patient
        video = Video.objects.create(
            patient=patient, title='Clip', recorded_on=days_ago(days), added_by=self.user,
        )
        return GMAssessment.objects.create(
            patient=patient, video_file=video, date_of_assessment=days_ago(days),
            diagnosis_conclusion=conclusion, added_by=self.user,
        )

    def hine(self, days, score, patient=None):
        return HINEAssessment.objects.create(
            patient=patient or self.patient, date_of_assessment=days_ago(days), score=score,
            assessment_done_by='Dr H', added_by=self.user,
        )

    def da(self, days, low=None, high=None, patient=None):
        return DevelopmentalAssessment.objects.create(
            patient=patient or self.patient, date_of_assessment=days_ago(days),
            gm_age_from=low, gm_age_to=high, assessment_done_by='Dr D', added_by=self.user,
        )

    def cdic(self, days, discharged=False, patient=None):
        day = timezone.localdate() - timedelta(days=days)
        return CDICRecord.objects.create(
            patient=patient or self.patient, assessment_date=day, is_discharged=discharged,
            discharge_date=day if discharged else None,
            discharged_by='Dr C' if discharged else None, added_by=self.user,
        )

    def form_data(self, patient=None, **changes):
        patient = patient or self.patient
        data = {
            'bht': patient.bht, 'baby_name': patient.baby_name, 'mother_name': patient.mother_name,
            'gender': 'Male',
            'dob_tob': timezone.localtime(patient.dob_tob).strftime('%Y-%m-%dT%H:%M:%S'),
            'mo_delivery': patient.mo_delivery, 'pog_wks': '38', 'pog_days': '0',
            'apgar_1': '9', 'apgar_5': '9', 'apgar_10': '9', 'birth_weight': '3000', 'ofc': '34',
            'tp_mobile': '0771234567',
        }
        data.update(changes)
        return data

    def page(self, name, *args, **query):
        response = self.client.get(reverse(name, args=args), query)
        self.assertEqual(response.status_code, 200)
        return response


@PAGE_SETTINGS
class PatientSearchTest(PatientPagesBase):
    def search(self, kind, text):
        return self.client.post(reverse('search-results'), {
            'combo_record_type': 'rtype_pt', 'combo_pt_param_type': kind, 'search_text': text,
        })

    def test_name_search_with_two_matches_lists_both(self):
        self.make_patient('BHT-2', nnc_no='NNC/9/2025', baby_name='Page Baby Two')
        for kind in ('pts_name_baby', 'pts_name_mother'):
            with self.subTest(kind=kind):
                response = self.search(kind, 'Page')
                self.assertContains(response, 'Page Baby Two')
                self.assertContains(response, 'BHT-1')
                self.assertContains(response, 'NNC/9/2025')

    def test_single_match_opens_the_real_patient_page(self):
        Patient.objects.filter(pk=self.patient.pk).update(nnc_no='NNC/123/2023', pin='PHN 75-A')
        for kind, text in (
            ('pts_bht', 'BHT-1'), ('pts_phn', 'PHN 75-A'), ('pts_nnc_no', 'NNC/123/2023'),
            ('pts_name_baby', 'Page Baby'), ('pts_name_mother', 'Page Mother'),
        ):
            with self.subTest(kind=kind):
                self.assertRedirects(
                    self.search(kind, text), reverse('view-patient', args=[self.patient.pk])
                )


@PAGE_SETTINGS
class PatientListTest(PatientPagesBase):
    """The badge texts below are the desktop ones, shown once per patient."""

    def list_html(self, filter_type='all'):
        return self.page('manage-patients-filtered', filter_type).content.decode()

    def badges(self, html):
        return tuple(
            html.count(f'mr-1"></i>{text}') for text in ('ABNORMAL', 'NORMAL', 'NOT ASSESSED')
        )

    def test_diagnosis_badge(self):
        self.assertEqual(self.badges(self.list_html()), (0, 0, 1))
        self.da(10, 13, 13)
        self.assertEqual(self.badges(self.list_html()), (0, 1, 0))
        self.da(5, 1, 2)
        self.assertEqual(self.badges(self.list_html()), (1, 0, 0))

    def test_normal_filter_lists_exactly_the_patients_with_a_normal_badge(self):
        def listed():
            page = self.page('manage-patients-filtered', 'dx_normal').context['patients_page_obj']
            return {p.bht for p in page}

        # BHT-1 has no record at all; this one has a video that nobody assessed.
        video_only = self.make_patient('VIDEO')
        Video.objects.create(
            patient=video_only, title='V', recorded_on=days_ago(10), added_by=self.user)
        self.assertEqual(listed(), set())

        # One normal assessment of any type is enough, with or without a video.
        self.gma(10, patient=self.make_patient('GMA'))
        self.hine(10, 74, patient=self.make_patient('HINE'))
        self.da(10, 13, 13, patient=self.make_patient('DA'))
        # Any abnormal assessment keeps a patient out.
        mixed = self.make_patient('MIXED')
        self.hine(10, 78, patient=mixed)
        self.da(10, 1, 2, patient=mixed)
        self.assertEqual(listed(), {'GMA', 'HINE', 'DA'})
        self.assertEqual(self.badges(self.list_html('dx_normal')), (0, 3, 0))

    def test_active_filter_is_shown_and_can_be_cleared(self):
        self.gma(10, 'ABNORMAL')
        html = self.list_html('gma_abnormal')
        self.assertIn('title="Clear filter"', html)
        self.assertInHTML(
            '<a class="dropdown-item active" href="/manager/patient/diagnosed/gma/abnormal/">'
            '<i class="fas fa-circle text-warning mr-2"></i>GMA Abnormal</a>', html)
        self.assertNotIn('title="Clear filter"', self.list_html('all'))
        self.assertNotIn('title="Clear filter"', self.list_html('no_such_filter'))

    def test_discharged_follows_the_latest_record_everywhere(self):
        self.cdic(5)
        self.cdic(50, discharged=True)  # an old discharge typed in later
        returned = self.patient
        left = self.make_patient('BHT-2')
        self.cdic(50, patient=left)
        self.cdic(5, discharged=True, patient=left)

        self.assertFalse(Patient.objects.get(pk=returned.pk).isDischarged)
        self.assertTrue(Patient.objects.get(pk=left.pk).isDischarged)
        self.assertEqual(
            list(getPatientList(PtStatus.DISCHARGED, self.hospital).values_list('pk', flat=True)),
            [left.pk],
        )
        flags = {p.pk: p.isDischarged for p in getPatientList(PtStatus.ALL, self.hospital)}
        self.assertEqual(flags, {returned.pk: False, left.pk: True})
        self.assertEqual(self.page('home').context['patients_discharged_count'], 1)

    def test_query_count_does_not_grow_with_abnormal_patients(self):
        def count():
            with CaptureQueriesContext(connection) as ctx:
                self.page('manage-patients')
            return len(ctx)

        self.gma(10, 'ABNORMAL')
        count()  # warm caches
        one = count()
        for n in range(2, 6):
            patient = self.make_patient(f'BHT-{n}')
            self.gma(10, 'ABNORMAL', patient=patient)
            self.hine(10, 40, patient=patient)
        self.assertEqual(count(), one)

    def test_tooltip_matches_the_patient_page_texts(self):
        gma = self.gma(10, 'ABNORMAL')
        gma.diagnosis.add(DiagnosisList.objects.create(abr='CS', title='Cramped', description='x'))
        self.gma(100)
        self.hine(10, 55)
        self.da(10, 1, 2)
        expected = ('Cramped', 'Score - 55', 'Abnormal')
        self.assertEqual(Patient.objects.get(pk=self.patient.pk).getDiagnosisList, expected)
        listed = Patient.objects.get(pk=self.patient.pk)
        Patient.attach_diagnosis_lists([listed])
        with self.assertNumQueries(0):
            self.assertEqual(listed.getDiagnosisList, expected)


@PAGE_SETTINGS
class LatestAssessmentTest(PatientPagesBase):
    def test_an_old_paper_record_entered_later_changes_nothing(self):
        self.gma(10)
        self.hine(10, 78)
        self.da(10, 13, 13)
        # Older and abnormal, but with higher ids.
        self.gma(200, 'ABNORMAL')
        self.hine(200, 30)
        self.da(200, 1, 2)

        fresh = Patient.objects.get(pk=self.patient.pk)
        annotated = Patient.objects.with_status_annotations().get(pk=self.patient.pk)
        for name, patient in (('page', fresh), ('list', annotated)):
            with self.subTest(source=name):
                self.assertTrue(patient.isLastGMANormal)
                self.assertTrue(patient.isLastHINENormal)
                self.assertTrue(patient.isLastDANormal)
        self.assertFalse(fresh.isScreeningPositive)
        self.assertEqual(fresh.getDiagnosisList[1:], ('Score - 78', 'Normal'))

        context = self.page('view-patient', self.patient.pk).context
        self.assertEqual(context['gm_last_assessment'].diagnosis_conclusion, 'NORMAL')
        self.assertEqual([h.score for h in context['hine_assessments']], [78, 30])


@PAGE_SETTINGS
class PatientPageTest(PatientPagesBase):
    def test_blank_history_is_not_a_normal_finding(self):
        html = self.page('view-patient', self.patient.pk).content.decode()
        for claim in ('No antenatal complications noted', 'Normal delivery process',
                      'Normal postnatal period'):
            self.assertNotIn(claim, html)
        self.assertGreaterEqual(html.count('Not recorded'), 3)

    def test_recommendations_box_only_when_something_is_due(self):
        self.assertContains(self.page('view-patient', self.patient.pk), 'Recommendations</h6>')
        self.hine(200, 78)
        self.assertFalse(Patient.objects.get(pk=self.patient.pk).getRC)
        self.assertNotContains(self.page('view-patient', self.patient.pk), 'Recommendations</h6>')

    def test_developmental_result_is_worded_and_coloured(self):
        self.da(10, 1, 2)
        response = self.page('view-patient', self.patient.pk)
        self.assertContains(response, '<span class="badge badge-danger p-2">DA: Abnormal</span>', html=True)
        self.assertNotContains(response, '>False</span>')
        self.da(5, 13, 13)
        self.assertContains(
            self.page('view-patient', self.patient.pk),
            '<span class="badge badge-success p-2">DA: Normal</span>', html=True)

    def test_other_indication_details_are_shown(self):
        self.patient.indecation_for_gma_other = 'Family history of CP'
        self.patient.save()
        self.assertContains(self.page('view-patient', self.patient.pk), 'Family history of CP')

    def test_patient_lists_show_birth_date_and_bht(self):
        self.gma(10)  # gives the patient a video
        born = timezone.localtime(self.patient.dob_tob).strftime('%b %d, %Y')
        response = self.page('video:manager-by-patient', self.patient.pk)
        self.assertContains(response, f'DOB: {born}')
        self.assertContains(response, 'BHT: BHT-1')

    def test_names_do_not_reach_the_log(self):
        gma = self.gma(10)
        with self.assertLogs('patients.views', 'INFO') as logs:
            self.page('assessment-view', gma.pk)
            self.client.get(reverse('assessment-view-by-file-id', args=[gma.video_file_id]))
            with self.captureOnCommitCallbacks(execute=True):
                for name, pk in (('assessment-delete', gma.pk), ('delete-patient', self.patient.pk)):
                    response = self.client.delete(
                        reverse(name, args=[pk]), {'password': 'testpass123'},
                        content_type='application/json')
                    self.assertEqual(response.status_code, 200, response.content)
        text = '\n'.join(logs.output)
        self.assertEqual(text.count('Deletion successful'), 2)
        for private in ('Page Baby', 'Page Mother', 'BHT-1'):
            self.assertNotIn(private, text)

    def test_unpublished_help_article_is_not_found(self):
        article = Help.objects.create(title='Old advice', is_active=False)
        url = reverse('help-article', args=[article.pk])
        self.assertEqual(self.client.get(url).status_code, 404)
        Help.objects.update(is_active=True)
        self.assertEqual(self.client.get(url).status_code, 200)


@PAGE_SETTINGS
class PatientFormTest(PatientPagesBase):
    def edit(self, **changes):
        return self.client.post(
            reverse('edit-patient', args=[self.patient.pk]), self.form_data(**changes))

    def errors(self, **changes):
        form = PatientForm(self.form_data(**changes), instance=Patient.objects.get(pk=self.patient.pk))
        form.is_valid()
        return form.errors

    def test_correcting_the_birth_date_recalculates_stored_results(self):
        record = self.da(10, 13, 13)
        self.assertTrue(record.is_dx_normal)
        born = timezone.localtime(self.patient.dob_tob) - timedelta(days=200)
        self.assertRedirects(self.edit(dob_tob=born.strftime('%Y-%m-%dT%H:%M')), reverse('manage-patients'))
        record.refresh_from_db()
        self.assertFalse(record.is_dx_normal)
        self.assertEqual(record.is_dx_normal, record.isNormal)

    def test_birth_date_cannot_pass_the_earliest_record(self):
        def move_birth():
            patient = Patient.objects.get(pk=self.patient.pk)
            patient.dob_tob = days_ago(50)
            patient.full_clean()

        move_birth()  # no records: allowed
        makers = {
            'video': lambda: Video.objects.create(
                patient=self.patient, title='V', recorded_on=days_ago(100), added_by=self.user),
            'gma': lambda: self.gma(100),
            'hine': lambda: self.hine(100, 70),
            'da': lambda: self.da(100),
            'cdic': lambda: self.cdic(100),
            'gpa': lambda: GeneralPaediatricAssessment.objects.create(
                patient=self.patient, assessment_date=days_ago(100), healthcare_provider='Dr G',
                current_problems='x', physical_examination='x', investigation_summary='x',
                prescribed_medications='x', next_plan='x', added_by=self.user),
        }
        for name, make in makers.items():
            with self.subTest(record=name):
                record = make()
                with self.assertRaises(ValidationError) as caught:
                    move_birth()
                self.assertEqual(list(caught.exception.message_dict), ['dob_tob'])
                if name == 'gma':
                    record.video_file.delete()
                else:
                    record.delete()
        self.hine(100, 70)
        self.assertIn('dob_tob', self.errors(
            dob_tob=timezone.localtime(days_ago(50)).strftime('%Y-%m-%dT%H:%M')))

    def test_child_over_ten_stays_editable(self):
        Patient.objects.filter(pk=self.patient.pk).update(dob_tob=days_ago(4100))
        self.patient.refresh_from_db()
        self.assertEqual(self.errors(address='New road'), {})
        older = timezone.localtime(days_ago(4200)).strftime('%Y-%m-%dT%H:%M')
        self.assertIn('dob_tob', self.errors(dob_tob=older))
        new = PatientForm(self.form_data(bht='BHT-NEW'), institution=self.hospital)
        self.assertIn('dob_tob', new.errors)

    def test_sinhala_and_tamil_names(self):
        for name in (SINHALA_NAME, TAMIL_NAME, 'Zoë'):
            with self.subTest(name=name):
                self.assertEqual(self.errors(baby_name=name, mother_name=name), {})
                self.edit(baby_name=name, mother_name=name)
                self.patient.refresh_from_db()
                self.assertEqual((self.patient.baby_name, self.patient.mother_name), (name, name))
        self.assertIn('mother_name', self.errors(mother_name='Mother 2'))
        self.assertIn('baby_name', self.errors(baby_name='Baby; DROP'))

    def test_phone_separators_are_removed_but_letters_refused(self):
        self.edit(tp_mobile='+94 71-234 5678', tp_lan='(011) 234 5678')
        self.patient.refresh_from_db()
        self.assertEqual((self.patient.tp_mobile, self.patient.tp_lan), ('+94712345678', '0112345678'))
        self.assertIn('tp_mobile', self.errors(tp_mobile='0771234567x'))
        self.edit(tp_lan='')
        self.patient.refresh_from_db()
        self.assertIsNone(self.patient.tp_lan)

    def test_gestation_of_44_weeks_and_default_delivery_mode(self):
        self.assertEqual(self.errors(pog_wks='44'), {})
        self.assertIn('pog_wks', self.errors(pog_wks='45'))
        Patient(**{f: getattr(self.patient, f) for f in (
            'baby_name', 'mother_name', 'gender', 'dob_tob', 'birth_weight', 'ofc', 'tp_mobile',
            'pog_wks', 'pog_days',
        )}).full_clean()

    def test_other_indication_is_found_by_title(self):
        IndicationsForGMA.objects.create(title='Preterm', level='High')
        other = IndicationsForGMA.objects.create(title='Other (specify)', level='Low')
        for url in (reverse('add-patient'), reverse('edit-patient', args=[self.patient.pk])):
            self.assertContains(self.client.get(url), f'data-other-ids="{other.pk}"')
        self.assertIn('indecation_for_gma_other', self.errors(indecation_for_gma=[other.pk]))

    def test_admission_discharge_and_problems(self):
        self.edit(do_admission='2099-01-01T10:00')
        self.patient.refresh_from_db()
        self.assertIsNone(self.patient.do_admission)

        # 00:30 local time is the previous day in UTC.
        admitted = timezone.localtime(days_ago(390)).replace(hour=0, minute=30, second=0, microsecond=0)
        left = admitted + timedelta(days=9)
        self.assertRedirects(self.edit(
            do_admission=admitted.strftime('%Y-%m-%dT%H:%M'),
            do_discharge=left.strftime('%Y-%m-%dT%H:%M'), problems='Jaundice',
        ), reverse('manage-patients'))
        self.patient.refresh_from_db()
        self.assertEqual((self.patient.do_admission, self.patient.do_discharge), (admitted, left))
        self.assertContains(self.page('view-patient', self.patient.pk), 'Jaundice')
        sent = build_patient_snapshot(self.patient)['perinatal']
        self.assertEqual(sent['problems'], 'Jaundice')
        self.assertEqual(sent['do_admission'][:10], admitted.date().isoformat())

        before_birth = timezone.localtime(days_ago(402)).strftime('%Y-%m-%dT%H:%M')
        self.assertIn('do_admission', self.errors(do_admission=before_birth))
        self.assertIn('do_discharge', self.errors(
            do_admission=left.strftime('%Y-%m-%dT%H:%M'),
            do_discharge=admitted.strftime('%Y-%m-%dT%H:%M')))

    def test_discharge_authorizer_is_limited_to_own_active_staff(self):
        self.make_user('left', self.hospital, is_active=False)
        foreign = self.make_user('foreign', self.other)
        response = self.page('gpa-add', self.patient.pk)
        field = response.context['form'].fields['discharged_authorized_by']
        self.assertEqual(list(field.queryset), [self.user])
        self.assertNotContains(response, 'foreign')
        form = GeneralPaediatricAssessmentForm(
            {'discharged_authorized_by': foreign.pk}, patient=self.patient)
        self.assertIn('discharged_authorized_by', form.errors)
        # A saved name survives an edit, even after the person left.
        record = GeneralPaediatricAssessment(patient=self.patient, discharged_authorized_by=foreign)
        saved = GeneralPaediatricAssessmentForm(instance=record)
        self.assertEqual(
            set(saved.fields['discharged_authorized_by'].queryset), {self.user, foreign})


@PAGE_SETTINGS
class AssessmentFilterTest(PatientPagesBase):
    def test_every_hine_score_is_in_exactly_one_band(self):
        found = {score: [] for score in range(79)}
        for key, (_label, low, high) in HINEAssessment.SCORE_BANDS.items():
            for score in range(low, high + 1):
                found[score].append(key)
        self.assertEqual({len(keys) for keys in found.values()}, {1})
        expected = {40: 'significant', 41: 'moderate', 60: 'moderate', 61: 'mild', 73: 'mild', 74: 'normal'}
        for score, band in expected.items():
            self.assertEqual(HINEAssessment(score=score).score_band, band)

    def test_hine_filter_and_labels(self):
        for days, score in ((40, 40), (30, 60), (20, 73), (10, 74)):
            self.hine(days, score)
        for band, scores in (('significant', [40]), ('moderate', [60]), ('mild', [73]), ('normal', [74])):
            for name, args in (('hine-assessment-manager', ()),
                               ('hine-assessment-manager-patient', (self.patient.pk,))):
                with self.subTest(band=band, page=name):
                    response = self.page(name, *args, score_range=band)
                    self.assertEqual([h.score for h in response.context['hine_record_list']], scores)
        mild = HINEAssessment.objects.get(score=73)
        self.assertContains(self.page('hine-assessment-view', mild.pk), '(Mild Abnormality)')

    def test_hine_age_is_shown(self):
        born = datetime.datetime(2024, 1, 1, 12, tzinfo=datetime.timezone.utc)
        Patient.objects.filter(pk=self.patient.pk).update(dob_tob=born)
        record = self.hine(20, 70)
        HINEAssessment.objects.filter(pk=record.pk).update(date_of_assessment=born.replace(year=2025, day=21))
        for name, args in (('hine-assessment-manager', ()),
                           ('hine-assessment-manager-patient', (self.patient.pk,)),
                           ('hine-assessment-view', (record.pk,))):
            with self.subTest(page=name):
                self.assertContains(
                    self.page(name, *args),
                    '<span class="badge badge-info">12 months and 20 days</span>')

    def test_hine_paging_keeps_the_filter(self):
        for days in range(1, 18):
            self.hine(days, 50)
        self.assertContains(
            self.page('hine-assessment-manager', score_range='moderate'), '?score_range=moderate&amp;page=2')

    def test_age_filter_uses_real_months(self):
        born = datetime.datetime(2019, 1, 15, 12, tzinfo=datetime.timezone.utc)
        Patient.objects.filter(pk=self.patient.pk).update(dob_tob=born)
        ages = {180: '0-6', 181: '6-12', 364: '6-12', 365: '12-24', 2160: '48-72'}
        records = {}
        for days in ages:
            records[days] = DevelopmentalAssessment.objects.create(
                patient=self.patient, date_of_assessment=born + timedelta(days=days),
                assessment_done_by='Dr D', added_by=self.user)
        for age_range in DevelopmentalAssessment.AGE_RANGES:
            for name, args in (('da-assessment-manager', ()),
                               ('da-assessment-manager-patient', (self.patient.pk,))):
                with self.subTest(age_range=age_range, page=name):
                    response = self.page(name, *args, age_range=age_range)
                    self.assertEqual(
                        {r.pk for r in response.context['da_record_list']},
                        {records[d].pk for d, r in ages.items() if r == age_range})

    def test_today_starts_at_local_midnight(self):
        # 10:00 in Colombo; the record was made at 02:00, before 05:30.
        now = datetime.datetime(2026, 3, 10, 4, 30, tzinfo=datetime.timezone.utc)
        with mock.patch('django.utils.timezone.now', return_value=now):
            start = date_range_start('today')
        self.assertEqual(start, datetime.datetime(2026, 3, 9, 18, 30, tzinfo=datetime.timezone.utc))
        self.assertIsNone(date_range_start('nonsense'))
        self.assertIsNone(date_range_start(''))

    def test_date_filter_on_each_list(self):
        self.hine(20, 70)
        self.da(20)
        self.cdic(20)
        for name, key in (('hine-assessment-manager', 'hine_record_list'),
                          ('da-assessment-manager', 'da_record_list'),
                          ('cdic-assessment-manager', 'cdic_record_list')):
            for scoped in (False, True):
                page = (name + '-patient', self.patient.pk) if scoped else (name,)
                with self.subTest(page=page):
                    self.assertEqual(len(self.page(*page, date_range='month').context[key]), 1)
                    self.assertEqual(len(self.page(*page, date_range='week').context[key]), 0)


@PAGE_SETTINGS
class BookmarkPagesTest(PatientPagesBase):
    def setUp(self):
        super().setUp()
        self.first = self.bookmark('Alpha', 'Patient', self.patient.pk)
        gpa = GeneralPaediatricAssessment.objects.create(
            patient=self.patient, assessment_date=days_ago(1), healthcare_provider='Dr G',
            current_problems='x', physical_examination='x', investigation_summary='x',
            prescribed_medications='x', next_plan='x', added_by=self.user)
        self.second = self.bookmark('Beta', 'GPA', gpa.pk)
        self.gpa = gpa

    def bookmark(self, title, kind, object_id):
        return Bookmark.objects.create(
            title=title, bookmark_type=kind, object_id=object_id, owner=self.user, added_by=self.user)

    def test_filters_work_on_both_lists(self):
        Bookmark.objects.filter(pk=self.first.pk).update(created_at=days_ago(20))
        for name, args in (('bookmark-manager', ()), ('bookmark-manager-user', ('doctor',))):
            for query, expected in (
                ({'bookmark_type': 'GPA'}, [self.second]), ({'search': 'alph'}, [self.first]),
                ({'date_range': 'week'}, [self.second]), ({}, [self.second, self.first]),
            ):
                with self.subTest(page=name, query=query):
                    response = self.page(name, *args, **query)
                    self.assertEqual(list(response.context['bookmark_page_obj']), expected)

    def test_gpa_can_be_filtered_and_opened(self):
        response = self.page('bookmark-manager-user', 'doctor')
        self.assertContains(response, 'href="?bookmark_type=GPA"')
        self.assertContains(response, reverse('gpa-view', args=[self.gpa.pk]))

    def test_creation_date_is_shown(self):
        day = timezone.localtime(self.first.created_at).strftime('%B %d, %Y')
        self.assertContains(self.page('bookmark-view', self.first.pk), day)

    def test_attachment_filter_offers_every_type(self):
        response = self.page('attachment-manager')
        for value in ('image', 'pdf', 'video', 'document', 'other'):
            self.assertContains(response, f'<option value="{value}"')


@PAGE_SETTINGS
class DashboardTest(PatientPagesBase):
    def test_links_work_and_view_all_appears(self):
        response = self.page('home')
        self.assertContains(response, f'href="{reverse("manage-patients")}" class="small-box-footer"')
        with self.assertRaises(NoReverseMatch):
            reverse('print')
        link = f'<a href="{reverse("manage-patients-new")}" target="_blank" class="float-right">'
        for n in range(2, 6):
            self.make_patient(f'BHT-{n}')
        self.assertNotContains(self.page('home'), link)
        self.make_patient('BHT-6')
        self.assertContains(self.page('home'), link)

    def test_charts_count_patients_not_records(self):
        diagnosis = DiagnosisList.objects.create(abr='CS', title='Cramped', description='x')
        for days in (100, 10):
            self.gma(days, 'ABNORMAL').diagnosis.add(diagnosis)
            self.hine(days, 40)
            self.da(days, 1, 2)
        self.assertEqual(get_all_diagnosis_data(self.hospital), {'GMA': 1, 'HINE': 1, 'DA': 1})
        self.assertEqual(get_gma_diagnosis_data(self.hospital), {'CS': 1})
        html = self.page('home').content.decode()
        card = html.split('small-box bg-danger')[1].split('Diagnosed Patients')[0]
        self.assertEqual(card.count('<div class="col">1</div>'), 3)

    def test_monthly_chart_uses_the_registration_date(self):
        chart = get_registrations_data_barchart(self.hospital)
        self.assertEqual(chart, {'labels': [timezone.localdate().strftime('%b %Y')], 'data': [1]})


class NameAndAgeTest(SimpleTestCase):
    def test_person_names(self):
        for name in (SINHALA_NAME, TAMIL_NAME, "O'Neil-de Silva Jr."):
            self.assertTrue(is_valid_person_name(name), name)
        for name in ('A1', 'A_B', 'A<b>', 'A;', 'A\u202eB', 'A😀'):
            self.assertFalse(is_valid_person_name(name), name)
        self.assertTrue(is_valid_person_name('Twin 2', allow_digits=True))

    def age(self, *event):
        born = timezone.make_aware(datetime.datetime(2024, 1, 31, 14, 0))
        return get_event_age_at_time(born, timezone.make_aware(datetime.datetime(*event)))

    def test_timeline_age_follows_the_calendar(self):
        for event, expected in (
            ((2024, 1, 31), 'At birth'), ((2024, 2, 1), '1 day'), ((2024, 1, 30, 23, 0), 'Before birth'),
            ((2025, 1, 27), '11 months, 27 days'), ((2025, 1, 31), '1 year'),
            ((2025, 5, 1), '1 year, 3 months'), ((2026, 2, 28), '2 years'),
        ):
            with self.subTest(event=event):
                self.assertEqual(self.age(*event), expected)


class TimelineCdicTest(PatientPagesBase):
    def test_date_only_event_shows_no_time(self):
        self.cdic(5)
        times = {e['type']: e['formatted_datetime']['time'] for e in get_patient_timeline_events(self.patient)}
        self.assertEqual(times['cdic'], '')
        self.assertNotEqual(times['birth'], '')
