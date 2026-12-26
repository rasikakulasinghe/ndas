"""
referral/tests/test_integrity.py
Referral integrity: reply/close races, reply sides and recipients, close
authorization, and patient-tab matching (T17 — ADV-39, ADV-40, EDGE-16..18, GAP-13).
"""
import uuid
from contextlib import contextmanager
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db.models.signals import post_init
from django.urls import reverse

from ndas.custom_codes.choice import NotificationType, ReferralStatus, UserType
from referral.models import Notification, ReferralMessage, ReferralReceived, ReferralSent
from referral.tests.test_lifecycle import STATIC_OVERRIDE, LifecycleTestBase
from referral.tests.test_patient_tab import VALID_PATIENT_FIELDS, PatientTabTestBase
from referral.utils import build_patient_snapshot

User = get_user_model()


@contextmanager
def close_after_first_read():
    """
    Simulate another request closing the referral just after the view reads it:
    the first record loaded keeps its old status while both rows become CLOSED.
    """
    fired = []

    def close(sender, instance, **kwargs):
        if fired:
            return
        fired.append(True)
        for model in (ReferralSent, ReferralReceived):
            model.objects.filter(referral_uuid=instance.referral_uuid).update(
                status=ReferralStatus.CLOSED)

    for model in (ReferralSent, ReferralReceived):
        post_init.connect(close, sender=model)
    try:
        yield fired
    finally:
        for model in (ReferralSent, ReferralReceived):
            post_init.disconnect(close, sender=model)


class IntegrityTestBase(LifecycleTestBase):
    def setUp(self):
        super().setUp()
        self.admin_a = self._user('admin_a_int', UserType.ADMIN, self.inst_a)
        self.admin_b = self._user('admin_b_int', UserType.ADMIN, self.inst_b)
        self.colleague_a = self._user('colleague_a_int', UserType.USER, self.inst_a)
        # Drop the "new referral" notification made by the fixtures
        Notification.objects.all().delete()

    def _user(self, username, user_type, institution):
        return User.objects.create_user(
            username=username, password='Testpass1!',
            first_name=username, last_name='Integrity',
            position='Medical Officer', mobile_primary='0771000099',
            user_type=user_type, institution=institution,
        )

    def _post(self, user, name, data=None):
        self.client.force_login(user)
        url = reverse(f'referral:{name}', args=[self.shared_uuid])
        return self.client.post(url, data or {})

    def _reply(self, user):
        return self._post(user, 'referral-reply', {'body': 'A clinical reply.'})

    def assertStatus(self, status):
        self.sent.refresh_from_db()
        self.received.refresh_from_db()
        self.assertEqual(self.sent.status, status)
        self.assertEqual(self.received.status, status)


@STATIC_OVERRIDE
class ReplyIntegrityTest(IntegrityTestBase):
    def test_close_landing_during_reply_wins(self):
        """R1: both records stay CLOSED and no message is saved, from either side."""
        for user in (self.clin_b, self.clin_a):
            with self.subTest(user=user.username):
                for model in (ReferralSent, ReferralReceived):
                    model.objects.update(status=ReferralStatus.PENDING)

                with close_after_first_read() as fired:
                    response = self._reply(user)

                self.assertTrue(fired)
                self.assertContains(response, 'referral is closed', status_code=403)
                self.assertStatus(ReferralStatus.CLOSED)
                self.assertFalse(ReferralMessage.objects.exists())
                self.assertFalse(Notification.objects.exists())

    def test_sender_side_reply_leaves_status_unchanged(self):
        """R2: from_clinician or the sending ADMIN saves a message only."""
        for user in (self.clin_a, self.admin_a):
            with self.subTest(user=user.username):
                self.assertEqual(self._reply(user).status_code, 200)
                self.assertTrue(ReferralMessage.objects.filter(sender=user).exists())
                self.assertStatus(ReferralStatus.PENDING)

    def test_receiver_side_reply_marks_both_replied(self):
        """R3: to_clinician or the receiving ADMIN sets REPLIED on both records."""
        for user in (self.clin_b, self.admin_b):
            with self.subTest(user=user.username):
                for model in (ReferralSent, ReferralReceived):
                    model.objects.update(status=ReferralStatus.PENDING)

                self.assertEqual(self._reply(user).status_code, 200)
                self.assertTrue(ReferralMessage.objects.filter(sender=user).exists())
                self.assertStatus(ReferralStatus.REPLIED)

    def test_sending_admin_reply_notifies_receiving_clinician(self):
        """R4: the sending ADMIN is sender side even though not from_clinician."""
        self._reply(self.admin_a)

        notification = Notification.objects.get(
            notification_type=NotificationType.REFERRAL_REPLIED)
        self.assertEqual(notification.recipient, self.clin_b)
        self.assertEqual(notification.institution, self.inst_b)

    def test_receiving_admin_reply_notifies_sending_clinician(self):
        self._reply(self.admin_b)

        notification = Notification.objects.get(
            notification_type=NotificationType.REFERRAL_REPLIED)
        self.assertEqual(notification.recipient, self.clin_a)
        self.assertEqual(notification.institution, self.inst_a)

    def test_failed_notification_keeps_the_reply(self):
        """A notification insert error must not roll back the reply transaction."""
        # Without a link the insert breaks the NOT NULL rule of the database.
        with patch('referral.signals.reverse', return_value=None), \
                self.assertLogs('referral.signals', level='ERROR'):
            response = self._reply(self.clin_b)

        self.assertEqual(response.status_code, 200)
        self.assertTrue(ReferralMessage.objects.exists())
        self.assertStatus(ReferralStatus.REPLIED)


@STATIC_OVERRIDE
class CloseIntegrityTest(IntegrityTestBase):
    def _closed_notifications(self):
        return Notification.objects.filter(
            notification_type=NotificationType.REFERRAL_CLOSED).count()

    def test_second_close_adds_no_notifications(self):
        """R5: closing an already closed referral returns the panel and nothing else."""
        self._post(self.clin_a, 'referral-close')
        self.assertEqual(self._closed_notifications(), 2)

        response = self._post(self.clin_a, 'referral-close')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(self._closed_notifications(), 2)

    def test_concurrent_close_adds_no_notifications(self):
        """R5: the losing request read PENDING but changes no row."""
        with close_after_first_read() as fired:
            response = self._post(self.clin_a, 'referral-close')

        self.assertTrue(fired)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['is_closed'])
        self.assertEqual(self._closed_notifications(), 0)

    def test_sending_colleague_cannot_close(self):
        """GAP-13: a USER at the sending institution who did not refer gets 403."""
        response = self._post(self.colleague_a, 'referral-close')

        self.assertEqual(response.status_code, 403)
        self.assertStatus(ReferralStatus.PENDING)

    def test_sending_admin_can_close(self):
        """GAP-13: the sending institution's ADMIN closes both records."""
        response = self._post(self.admin_a, 'referral-close')

        self.assertEqual(response.status_code, 200)
        self.assertStatus(ReferralStatus.CLOSED)


@STATIC_OVERRIDE
class PatientTabMatchingTest(PatientTabTestBase):
    def _incoming(self, snapshot, patient_name):
        """A referral received by inst_a from inst_b."""
        shared_uuid = uuid.uuid4()
        ReferralReceived.objects.create(
            to_institution=self.inst_a, from_institution=self.inst_b,
            institution=self.inst_a, patient_name=patient_name,
            from_clinician_name='Tab Beta', to_clinician=self.clin_a,
            referral_uuid=shared_uuid, initial_message='Incoming.',
            snapshot_data=snapshot,
            added_by=self.clin_b, last_edit_by=self.clin_b,
        )
        return shared_uuid

    def test_same_baby_name_is_not_matched(self):
        """R6: another child with the same name stays off the tab but in the inbox."""
        from patients.models import Patient
        namesake = Patient.objects.create(
            institution=self.inst_b,
            baby_name=self.patient.baby_name,
            mother_name='Other Mother',
            added_by=self.clin_b,
            last_edit_by=self.clin_b,
            **VALID_PATIENT_FIELDS,
        )
        uuids = [
            self._incoming(build_patient_snapshot(namesake), namesake.baby_name),
            # A snapshot without patient_id must not match on name either
            self._incoming({'schema_version': 1}, self.patient.baby_name),
        ]
        self.client.force_login(self.clin_a)

        tab = self.client.get(self.tab_url)
        inbox = self.client.get(reverse('referral:referral-inbox'))

        self.assertEqual(tab.context['referral_count'], 0)
        self.assertCountEqual(
            [t['referral_uuid'] for t in inbox.context['threads']], uuids)

    def test_moved_patient_shows_incoming_referral(self):
        """R7: matched by patient_id once the record is here, even if renamed."""
        from patients.models import Patient
        moved = Patient.objects.create(
            institution=self.inst_b,
            baby_name='Baby Before Move',
            mother_name='Moving Mother',
            added_by=self.clin_b,
            last_edit_by=self.clin_b,
            **VALID_PATIENT_FIELDS,
        )
        shared_uuid = self._incoming(build_patient_snapshot(moved), moved.baby_name)
        Patient.objects.filter(pk=moved.pk).update(
            institution=self.inst_a, baby_name='Renamed Child')
        self.client.force_login(self.clin_a)

        response = self.client.get(
            reverse('referral:patient-referrals-tab', args=[moved.pk]))

        self.assertEqual(
            [(e['referral_uuid'], e['direction']) for e in response.context['timeline']],
            [(shared_uuid, 'received')],
        )
