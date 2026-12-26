"""
Referral behaviour as the two sides see it: sending, reading, replying, closing,
and the notifications around it.
"""
import datetime
import uuid

from django.contrib.messages import get_messages
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from institution.models import Institution
from ndas.custom_codes.choice import NotificationType, ReferralStatus, SubscriptionStatus, UserType
from patients.models import (
    CDICRecord, DevelopmentalAssessment, GeneralPaediatricAssessment,
    HINEAssessment, Patient,
)
from problemlist.models import Problem, ProblemAction
from referral.models import Notification, ReferralMessage, ReferralReceived, ReferralSent
from referral.tests.test_initiation import VALID_PATIENT_FIELDS
from referral.utils import build_patient_snapshot, snapshot_sections
from users.models import CustomUser

HTMX = {'HTTP_HX_REQUEST': 'true'}

SETTINGS = override_settings(
    MULTI_INSTITUTION_ENABLED=True,
    RATELIMIT_ENABLE=False,
    STORAGES={"staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"}},
)


class ReferralBase(TestCase):
    def setUp(self):
        self.superadmin = self.make_user(
            'root', None, UserType.SUPERADMIN, is_superuser=True, is_staff=True)
        self.alpha = self.make_institution('Alpha')
        self.beta = self.make_institution('Beta')
        self.sender = self.make_user('sender', self.alpha)
        self.receiver = self.make_user('receiver', self.beta)
        self.alpha_admin = self.make_user('alphaadmin', self.alpha, UserType.ADMIN)
        self.beta_admin = self.make_user('betaadmin', self.beta, UserType.ADMIN)
        self.patient = Patient.objects.create(
            institution=self.alpha, added_by=self.sender, last_edit_by=self.sender,
            **VALID_PATIENT_FIELDS,
        )

    def make_user(self, name, institution, user_type=UserType.USER, **extra):
        return CustomUser.objects.create_user(
            username=name, password='Testpass1!', first_name=name.title(), last_name='Person',
            position='Medical Officer', mobile_primary='0771234567',
            user_type=user_type, institution=institution, **extra,
        )

    def make_institution(self, name):
        return Institution.objects.create(
            name=name, slug=name.lower(), is_active=True,
            subscription_status=SubscriptionStatus.ACTIVE, created_by=self.superadmin,
        )

    def refer(self, message='Is this movement pattern abnormal?', snapshot=None, **sent_extra):
        """A referral from alpha to beta; returns its UUID."""
        ref = uuid.uuid4()
        snapshot = {'demographics': {'baby_name': 'Baby Refer'}} if snapshot is None else snapshot
        common = dict(
            referral_uuid=ref, initial_message=message, snapshot_data=snapshot,
            from_institution=self.alpha, to_institution=self.beta, to_clinician=self.receiver,
            added_by=self.sender, last_edit_by=self.sender,
        )
        ReferralSent.objects.create(**{
            **common, 'institution': self.alpha, 'from_clinician': self.sender,
            'patient': self.patient, **sent_extra,
        })
        ReferralReceived.objects.create(
            institution=self.beta, patient_name='Baby Refer',
            from_clinician_name='Sender Person', **common,
        )
        return ref

    def thread_url(self, ref):
        return reverse('referral:referral-thread-panel', args=[ref])


@SETTINGS
class SendingTest(ReferralBase):
    def setUp(self):
        super().setUp()
        self.url = reverse('referral:referral-initiate', args=[self.patient.pk])
        self.options_url = reverse('referral:get-institution-clinicians')
        self.client.force_login(self.sender)

    def send(self, **data):
        return self.client.post(self.url, {
            'to_institution': self.beta.pk, 'to_clinician': self.receiver.pk,
            'initial_message': 'Please assess.', **data,
        })

    def test_the_options_replace_those_of_the_select_and_not_the_select(self):
        html = self.client.get(self.url).content.decode()
        self.assertEqual(html.count('hx-target="#clinician-select"'), 2)
        self.assertRegex(html, r'<select name="to_clinician" id="clinician-select"')

    def test_grace_period_refuses_a_new_referral(self):
        Institution.objects.filter(pk=self.alpha.pk).update(subscription_status=SubscriptionStatus.GRACE)
        for response in (self.client.get(self.url), self.send()):
            self.assertRedirects(
                response, reverse('view-patient', args=[self.patient.pk]), fetch_redirect_response=False)
        self.assertIn('grace period', ' '.join(str(m) for m in get_messages(response.wsgi_request)))
        self.assertEqual(ReferralSent.objects.count(), 0)
        tab = self.client.get(reverse('referral:patient-referrals-tab', args=[self.patient.pk]))
        self.assertNotContains(tab, self.url)

    def test_grace_period_still_allows_a_reply(self):
        ref = self.refer()
        Institution.objects.filter(pk=self.alpha.pk).update(subscription_status=SubscriptionStatus.GRACE)
        self.client.post(reverse('referral:referral-reply', args=[ref]), {'body': 'More details follow.'})
        self.assertEqual(ReferralMessage.objects.filter(referral_uuid=ref).count(), 1)

    def test_a_grace_receiver_can_still_be_sent_a_referral(self):
        Institution.objects.filter(pk=self.beta.pk).update(subscription_status=SubscriptionStatus.GRACE)
        self.send()
        self.assertEqual(ReferralSent.objects.count(), 1)

    def test_error_page_lists_no_clinicians_of_a_forbidden_institution(self):
        closed = self.make_institution('Closed')
        Institution.objects.filter(pk=closed.pk).update(is_active=False)
        self.make_user('hidden', closed)
        for institution in (closed, self.alpha):
            with self.subTest(institution=institution.name):
                response = self.send(to_institution=institution.pk)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(list(response.context['form'].clinician_options()), [])
                self.assertNotContains(response, 'Hidden Person')

    def test_error_page_keeps_the_chosen_clinician(self):
        response = self.send(initial_message='')
        self.assertContains(response, f'<option value="{self.receiver.pk}" selected>Receiver Person</option>', html=True)

    def test_search_reaches_a_clinician_beyond_the_first_hundred(self):
        for i in range(101):
            self.make_user(f'bulk{i:03}', self.beta)
        last = self.make_user('zoe', self.beta)
        CustomUser.objects.filter(pk=last.pk).update(last_name='Zimmer')
        params = {'to_institution': self.beta.pk}
        self.assertNotContains(self.client.get(self.options_url, params), 'Zoe Zimmer')
        found = self.client.get(self.options_url, {**params, 'clinician_search': 'zimmer zoe'})
        self.assertContains(found, 'Zoe Zimmer')
        self.assertNotContains(found, 'Bulk')
        # ... and the form accepts and shows a clinician who is not in the first hundred.
        response = self.send(to_clinician=last.pk, initial_message='')
        self.assertContains(response, 'Zoe Zimmer')
        self.assertEqual(self.send(to_clinician=last.pk).status_code, 302)

    def test_search_without_a_match_says_so_and_stays_in_the_institution(self):
        response = self.client.get(
            self.options_url, {'to_institution': self.beta.pk, 'clinician_search': 'sender'})
        self.assertContains(response, 'No clinician matches')
        self.assertNotContains(response, 'Sender Person')


@SETTINGS
class ThreadTest(ReferralBase):
    def test_receiver_reads_the_referral_message(self):
        ref = self.refer()
        self.client.force_login(self.receiver)
        response = self.client.get(self.thread_url(ref), **HTMX)
        self.assertContains(response, 'Is this movement pattern abnormal?')
        self.assertContains(response, 'Sender Person')

    def test_a_link_opens_a_full_page_and_htmx_gets_the_panel(self):
        ref = self.refer()
        self.client.force_login(self.receiver)
        page = self.client.get(self.thread_url(ref))
        self.assertContains(page, '<html')
        self.assertContains(page, 'id="thread-panel-container"')
        reply_url = reverse('referral:referral-reply', args=[ref])
        self.assertRegex(page.content.decode(), rf'<form method="post"\s+action="{reply_url}"')
        panel = self.client.get(self.thread_url(ref), **HTMX)
        self.assertNotContains(panel, '<html')
        self.assertIn('HX-Request', panel['Vary'])

    def test_full_page_does_not_show_replies_as_page_alerts(self):
        ref = self.refer()
        self.client.force_login(self.receiver)
        page = self.client.post(
            reverse('referral:referral-reply', args=[ref]), {'body': 'Repeat the video in two weeks.'})
        self.assertContains(page, 'Repeat the video in two weeks.', count=1)

    def test_unknown_thread_is_a_full_404_page(self):
        self.client.force_login(self.receiver)
        response = self.client.get(self.thread_url(uuid.uuid4()))
        self.assertContains(response, 'Thread not found.', status_code=404)
        self.assertContains(response, '<html', status_code=404)

    def test_rejected_reply_keeps_its_text_and_explains(self):
        ref = self.refer()
        self.client.force_login(self.receiver)
        url = reverse('referral:referral-reply', args=[ref])
        short = self.client.post(url, {'body': 'too short'}, **HTMX)
        self.assertContains(short, 'too short</textarea>')
        self.assertContains(short, 'at least 10 characters')
        tags = self.client.post(url, {'body': '<b></b><i></i><u></u>'}, **HTMX)
        self.assertContains(tags, 'at least 10 characters')
        self.assertEqual(ReferralMessage.objects.count(), 0)
        self.assertEqual(ReferralSent.objects.get(referral_uuid=ref).status, ReferralStatus.PENDING)

    def test_thread_opens_after_its_people_are_deleted(self):
        ref = self.refer()
        ReferralMessage.objects.create(
            referral_uuid=ref, sender=self.receiver, sender_institution=self.beta, body='My opinion.')
        self.receiver.delete()
        self.sender.delete()
        for user in (self.alpha_admin, self.beta_admin):
            with self.subTest(user=user.username):
                self.client.force_login(user)
                response = self.client.get(self.thread_url(ref), **HTMX)
                self.assertContains(response, 'My opinion.')
                self.assertContains(response, 'Unknown user')

    def test_opening_a_thread_reads_only_its_own_notifications(self):
        ref, other = self.refer(), self.refer()
        self.client.force_login(self.receiver)
        self.client.get(self.thread_url(ref), **HTMX)
        unread = Notification.objects.filter(recipient=self.receiver, is_read=False)
        self.assertEqual([n.link for n in unread], [self.thread_url(other)])


@SETTINGS
class AdminHandlingTest(ReferralBase):
    def test_admin_finds_the_referral_of_a_clinician_who_left(self):
        ref = self.refer()
        self.receiver.is_active = False
        self.receiver.save()
        self.client.force_login(self.beta_admin)
        inbox = self.client.get(reverse('referral:referral-inbox'))
        self.assertContains(inbox, f'href="{self.thread_url(ref)}"')
        self.assertContains(inbox, 'Receiver Person (inactive)')
        self.assertEqual(self.client.get(self.thread_url(ref)).status_code, 200)

    def test_colleague_and_other_institution_do_not_see_it(self):
        self.refer()
        gamma_admin = self.make_user('gammaadmin', self.make_institution('Gamma'), UserType.ADMIN)
        for user in (self.make_user('colleague', self.beta), gamma_admin):
            with self.subTest(user=user.username):
                self.client.force_login(user)
                self.assertEqual(
                    self.client.get(reverse('referral:referral-inbox')).context['thread_count'], 0)

    def test_patient_tab_links_the_thread_only_for_those_who_may_open_it(self):
        ref = self.refer()
        tab = reverse('referral:patient-referrals-tab', args=[self.patient.pk])
        for user, linked in (
            (self.sender, True), (self.alpha_admin, True), (self.make_user('colleague', self.alpha), False),
        ):
            with self.subTest(user=user.username):
                self.client.force_login(user)
                self.assertEqual(self.thread_url(ref) in self.client.get(tab).content.decode(), linked)


@SETTINGS
class ClosingTest(ReferralBase):
    def close(self, user, ref, **data):
        self.client.force_login(user)
        return self.client.post(reverse('referral:referral-close', args=[ref]), data, **HTMX)

    def test_outcome_reaches_both_sides(self):
        ref = self.refer()
        self.assertContains(self.close(self.sender, ref, outcome='<b>Start</b> therapy.'), 'Start therapy.')
        for model in (ReferralSent, ReferralReceived):
            record = model.objects.get(referral_uuid=ref)
            self.assertEqual((record.status, record.outcome), (ReferralStatus.CLOSED, 'Start therapy.'))
        self.client.force_login(self.receiver)
        self.assertContains(self.client.get(self.thread_url(ref), **HTMX), 'Start therapy.')

    def test_closing_again_keeps_the_first_outcome(self):
        ref = self.refer()
        self.close(self.sender, ref, outcome='First.')
        self.close(self.sender, ref, outcome='Second.')
        self.assertEqual(ReferralSent.objects.get(referral_uuid=ref).outcome, 'First.')

    def closed_titles(self, user):
        return list(Notification.objects.filter(
            recipient=user, notification_type=NotificationType.REFERRAL_CLOSED).values_list('title', flat=True))

    def test_notice_names_who_closed_it(self):
        self.close(self.sender, self.refer())
        self.assertEqual(self.closed_titles(self.sender), ['You closed a referral to Beta'])
        Notification.objects.all().delete()
        self.close(self.alpha_admin, self.refer())
        self.assertEqual(
            self.closed_titles(self.sender), ['Alphaadmin Person closed your referral to Beta'])

    def test_sender_is_told_although_the_receiver_is_gone(self):
        ref = self.refer()
        self.receiver.delete()
        self.close(self.alpha_admin, ref)
        self.assertEqual(len(self.closed_titles(self.sender)), 1)


@SETTINGS
class BellTest(ReferralBase):
    def test_sidebar_counts_referrals_and_the_bell_counts_everything(self):
        self.refer()
        Notification.objects.create(
            recipient=self.receiver, institution=self.beta, title='Backup done',
            notification_type=NotificationType.BACKUP_COMPLETED)
        self.client.force_login(self.receiver)
        response = self.client.get(reverse('referral:notification-count'), **HTMX)
        self.assertEqual((response.context['count'], response.context['referral_count']), (2, 1))
        bell, sidebar = response.content.decode().split('id="sidebar-referral-badge"')
        self.assertIn('>2<', bell)
        self.assertRegex(sidebar, r'display:inline">\s*1\s*<')

    def test_panel_loads_on_a_native_event(self):
        self.client.force_login(self.receiver)
        html = self.client.get(reverse('referral:referral-inbox')).content.decode()
        self.assertIn('hx-trigger="click from:#notification-bell"', html)
        self.assertIn('id="notification-bell"', html)


@SETTINGS
class ReferralAdminSiteTest(ReferralBase):
    def test_django_admin_cannot_change_a_referral(self):
        ref = self.refer()
        ReferralMessage.objects.create(referral_uuid=ref, sender=self.receiver, body='Opinion.')
        self.client.force_login(self.superadmin)
        for model in (ReferralSent, ReferralReceived, ReferralMessage):
            with self.subTest(model=model.__name__):
                name = model._meta.model_name
                record = model.objects.get(referral_uuid=ref)
                url = reverse(f'admin:referral_{name}_change', args=[record.pk])
                self.assertEqual(self.client.get(url).status_code, 200)
                self.assertEqual(self.client.post(url, {'status': 'CLOSED', 'body': 'x'}).status_code, 403)
                self.assertEqual(self.client.get(reverse(f'admin:referral_{name}_add')).status_code, 403)


@SETTINGS
class SnapshotTest(ReferralBase):
    def setUp(self):
        super().setUp()
        self.day = timezone.localtime(self.patient.dob_tob) + datetime.timedelta(days=1)
        who = dict(patient=self.patient, added_by=self.sender, last_edit_by=self.sender)
        problem = Problem.objects.create(name='Seizure disorder', severity='severe', **who)
        ProblemAction.objects.create(problem=problem, action='Phenobarbital started', performed_by=self.sender)
        HINEAssessment.objects.create(
            date_of_assessment=self.day, score=0, assessment_done_by='Dr Hine', comment='Floppy', **who)
        DevelopmentalAssessment.objects.create(
            date_of_assessment=self.day, assessment_done_by='Dr Da', gm_age_from=0, gm_age_to=3,
            gm_details='Head lag', **who)
        CDICRecord.objects.create(
            assessment_date=self.day.date(), assessment='Tight hamstrings', today_interventions='Stretching', **who)
        GeneralPaediatricAssessment.objects.create(
            assessment_date=self.day, healthcare_provider='Dr Gpa', current_problems='Poor feeding',
            physical_examination='Pale', investigation_summary='Hb 9', prescribed_medications='Iron drops',
            next_plan='Repeat Hb', **who)

    EXPECTED = (
        'Seizure disorder', 'Severe', 'Phenobarbital started', 'Floppy', 'Head lag', '0 to 3 months',
        'Tight hamstrings', 'Stretching', 'Poor feeding', 'Pale', 'Hb 9', 'Iron drops', 'Repeat Hb',
    )

    def test_receiver_sees_what_the_record_held(self):
        self.client.force_login(self.sender)
        self.client.post(reverse('referral:referral-initiate', args=[self.patient.pk]), {
            'to_institution': self.beta.pk, 'to_clinician': self.receiver.pk, 'initial_message': 'See record.',
        })
        received = ReferralReceived.objects.get()
        self.assertEqual(received.snapshot_data['schema_version'], 2)
        self.patient.delete()  # the snapshot is the only source left
        self.client.force_login(self.receiver)
        response = self.client.get(self.thread_url(received.referral_uuid), **HTMX)
        for text in self.EXPECTED:
            with self.subTest(text=text):
                self.assertContains(response, text)

    def test_zero_is_a_result(self):
        sections = {s['title']: s['records'] for s in snapshot_sections(build_patient_snapshot(self.patient))}
        self.assertIn(('Score', 0), sections['HINE'][0]['rows'])

    def test_a_failure_stops_the_referral_instead_of_sending_half_a_record(self):
        from unittest.mock import patch
        self.client.force_login(self.sender)
        with patch.object(Problem.objects, 'filter', side_effect=RuntimeError('broken')), \
                self.assertLogs('ndas.custom_codes.error_handlers', 'ERROR'):
            response = self.client.post(reverse('referral:referral-initiate', args=[self.patient.pk]), {
                'to_institution': self.beta.pk, 'to_clinician': self.receiver.pk, 'initial_message': 'See record.',
            })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(ReferralSent.objects.count(), 0)

    def test_older_snapshot_still_opens_and_says_what_is_missing(self):
        ref = self.refer(snapshot={
            'schema_version': 1, 'captured_at': '2026-02-24T10:00:00+00:00',
            'demographics': {'baby_name': 'Old Baby'}, 'perinatal': {'apgar_1': 0},
            'assessments': {'gma': [], 'da': [{'id': 1, 'created_at': '2026-01-03T08:00:00+00:00', 'added_by': 'Dr A'}]},
            'problem_list': [{'id': 1, 'description': '', 'status': 'active', 'created_at': None}],
        })
        self.client.force_login(self.receiver)
        response = self.client.get(self.thread_url(ref), **HTMX)
        self.assertContains(response, 'This older referral did not capture problem names')
        self.assertContains(response, 'Problem (name not captured)')
        self.assertContains(response, 'APGAR 1 min')
