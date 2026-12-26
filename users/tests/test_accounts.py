"""
CR-05: accounts, login and audit. Each class names the finding it covers
(see CODE_REVIEW_REPORT.md).
"""
import io
import json
import re
from datetime import timedelta
from unittest.mock import patch

from django.conf import settings
from django.contrib.messages import get_messages
from django.contrib.sessions.models import Session
from django.core import mail
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from institution.models import Institution
from ndas.custom_codes.choice import UserType
from users.forms import PASSWORD_HELP_TEXT
from users.models import CustomUser, Subscription, UserActivityLog, UserSession

PASSWORD = 'Quiet-River-8812'
NEW_PASSWORD = 'Blue-Kite-4417'

SETTINGS = override_settings(
    STORAGES={
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    },
    MULTI_INSTITUTION_ENABLED=True,
    RATELIMIT_ENABLE=False,
    EMAIL_VERIFICATION_REQUIRED=True,
)


@SETTINGS
class AccountsBase(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.inst = Institution.objects.create(name='Kandy', slug='kandy')
        self.other_inst = Institution.objects.create(name='Galle', slug='galle')
        self.superuser = CustomUser.objects.create_superuser(
            username='root', password=PASSWORD, email='root@test.com', mobile_primary='0700000001',
        )
        self.admin = self.make_user('ward_admin', user_type=UserType.ADMIN)
        self.doctor = self.make_user('doctor')

    def make_user(self, username, **kwargs):
        kwargs.setdefault('institution', self.inst)
        kwargs.setdefault('is_email_verified', True)
        kwargs.setdefault('email', f'{username}@test.com')
        return CustomUser.objects.create_user(
            username=username, password=PASSWORD, first_name='Test',
            position='Medical Officer', mobile_primary='0771234567', **kwargs,
        )

    def login(self, username='doctor', password=PASSWORD, client=None, **data):
        return (client or self.client).post(
            reverse('user-login'), {'username': username, 'password': password, **data},
        )

    def login_superuser(self):
        self.client.force_login(self.superuser)
        session = self.client.session
        session['active_institution_id'] = self.inst.pk
        session.save()

    def logs(self, status, **filters):
        return UserActivityLog.objects.filter(login_status=status, **filters)

    def messages(self, response):
        return [str(m) for m in get_messages(response.wsgi_request)]

    def edit_data(self, user, **overrides):
        data = {
            'username': user.username, 'first_name': user.first_name, 'last_name': user.last_name,
            'email': user.email, 'position': user.position, 'mobile_primary': user.mobile_primary,
        }
        if user.is_active:
            data['is_active'] = 'on'
        if user.is_staff:
            data['is_staff'] = 'on'
        if user.is_email_verified:
            data['is_email_verified'] = 'on'
        data.update(overrides)
        return data


class PasswordResetLimitTest(AccountsBase):
    """F-047"""

    @override_settings(RATELIMIT_ENABLE=True)
    def test_request_works_and_is_limited_per_address(self):
        url = reverse('reset-password')
        with patch('django_ratelimit.core._get_window', return_value=0):
            for i in range(5):
                email = ('doctor@test.com', ' DOCTOR@test.com ')[i % 2]
                response = self.client.post(url, {'email': email}, REMOTE_ADDR=f'10.0.0.{i}')
                self.assertEqual(response.status_code, 302)
            self.assertEqual(len(mail.outbox), 5)
            # Over the limit: the answer stays neutral, but no mail goes out.
            self.client.post(url, {'email': 'doctor@test.com'}, REMOTE_ADDR='10.0.0.9')
            self.assertEqual(len(mail.outbox), 5)
            self.client.post(url, {'email': 'ward_admin@test.com'}, REMOTE_ADDR='10.0.0.9')
            self.assertEqual(mail.outbox[5].to, ['ward_admin@test.com'])


class EditOthersProfileTest(AccountsBase):
    """F-048"""

    def test_staff_flag_does_not_open_a_colleagues_profile(self):
        staff = self.make_user('ward_staff', is_staff=True)
        self.client.force_login(staff)
        response = self.client.post(
            reverse('user-edit', args=[self.admin.pk]),
            self.edit_data(self.admin, email='taken@test.com'),
        )
        self.assertRedirects(response, reverse('user-view', args=[staff.pk]))
        self.admin.refresh_from_db()
        self.assertEqual(self.admin.email, 'ward_admin@test.com')

    def test_admin_may_edit_a_colleague(self):
        self.client.force_login(self.admin)
        self.client.post(
            reverse('user-edit', args=[self.doctor.pk]), self.edit_data(self.doctor, last_name='Perera'),
        )
        self.doctor.refresh_from_db()
        self.assertEqual(self.doctor.last_name, 'Perera')

    def test_admin_links_follow_the_role(self):
        url = reverse('user-view', args=[self.doctor.pk])
        edit = reverse('admin-user-edit', args=[self.doctor.pk])
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(url), edit)
        self.client.force_login(self.make_user('ward_staff', is_staff=True))
        response = self.client.get(url)
        self.assertNotContains(response, edit)
        self.assertNotContains(response, reverse('user-edit', args=[self.doctor.pk]))


class GlobalSubscriptionTest(AccountsBase):
    """F-049, F-198"""

    def setUp(self):
        super().setUp()
        subscription = Subscription.get_global_subscription()
        Subscription.objects.filter(pk=subscription.pk).update(
            start_date=timezone.localdate() - timedelta(days=900), duration_days=30, grace_period_days=1,
        )
        cache.clear()

    def test_ignored_with_several_institutions(self):
        self.assertRedirects(self.login(), reverse('home'), fetch_redirect_response=False)
        self.assertEqual(self.client.get(reverse('manage-patients')).status_code, 200)

    @override_settings(MULTI_INSTITUTION_ENABLED=False)
    def test_still_blocks_in_single_institution_mode(self):
        self.assertEqual(self.login().status_code, 200)
        self.assertNotIn('_auth_user_id', self.client.session)
        self.assertEqual(self.logs(UserActivityLog.LOGIN_FAILED, user=self.doctor).count(), 1)

        self.client.force_login(self.doctor)
        self.assertRedirects(
            self.client.get(reverse('manage-patients')), reverse('subscription-info'),
            fetch_redirect_response=False,
        )


class VerificationMailTest(AccountsBase):
    """F-050, F-112, F-197"""

    LINK = re.compile(r'/users/verify-email/[^/\s"]+/')

    def _add_clinician(self, **extra):
        self.client.force_login(self.admin)
        return self.client.post(reverse('institution:institution-clinician-add'), {
            'first_name': 'Nimal', 'last_name': 'Silva', 'username': 'nimal', 'email': 'nimal@test.com',
            'position': 'Medical Officer', 'mobile_primary': '0771234599',
            'password1': PASSWORD, 'password2': PASSWORD, **extra,
        })

    def test_new_clinician_gets_a_link_and_can_then_log_in(self):
        response = self._add_clinician()
        self.assertEqual(response.status_code, 302)
        self.assertTrue(any('verification link was sent' in m for m in self.messages(response)))
        self.assertEqual(mail.outbox[0].to, ['nimal@test.com'])

        visitor = Client()
        blocked = self.login('nimal', client=visitor)
        self.assertContains(blocked, reverse('resend-verification'))
        self.assertContains(blocked, 'value="nimal@test.com"')

        visitor.get(self.LINK.search(mail.outbox[0].body)[0])
        self.assertRedirects(
            self.login('nimal', client=visitor), reverse('home'), fetch_redirect_response=False,
        )

    def test_failed_mail_is_reported(self):
        with patch('users.utils.send_mail', side_effect=OSError('smtp down')):
            response = self._add_clinician()
        self.assertTrue(any('could not be sent' in m for m in self.messages(response)))
        self.assertIsNone(CustomUser.objects.get(username='nimal').email_verification_sent_at)

    def test_institution_onboarding_mails_its_admin(self):
        self.login_superuser()
        response = self.client.post(reverse('institution:institution-add'), {
            'institution_name': 'Matara', 'institution_slug': 'matara', 'institution_short_name': 'MATARA',
            'admin_first_name': 'Sunil', 'admin_last_name': 'Dias', 'admin_username': 'sunil',
            'admin_email': 'sunil@test.com', 'admin_mobile': '0771234588',
            'admin_position': 'Medical Officer', 'admin_password': PASSWORD, 'admin_password_confirm': PASSWORD,
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(mail.outbox[0].to, ['sunil@test.com'])

    def test_old_link_does_not_verify_a_new_address(self):
        self.doctor.is_email_verified = False
        self.doctor.save()
        self.client.post(reverse('resend-verification'), {'email': 'doctor@test.com'})
        old_link = self.LINK.search(mail.outbox[0].body)[0]

        self.client.force_login(self.doctor)
        self.client.post(
            reverse('user-edit', args=[self.doctor.pk]), self.edit_data(self.doctor, email='new@test.com'),
        )
        self.assertEqual(mail.outbox[1].to, ['new@test.com'])
        self.client.get(old_link)
        self.doctor.refresh_from_db()
        self.assertFalse(self.doctor.is_email_verified)

        self.client.get(self.LINK.search(mail.outbox[1].body)[0])
        self.doctor.refresh_from_db()
        self.assertTrue(self.doctor.is_email_verified)

    def test_admin_change_of_address_resets_verification(self):
        self.client.force_login(self.admin)
        url = reverse('admin-user-edit', args=[self.doctor.pk])
        self.client.post(url, self.edit_data(self.doctor, email='new@test.com'))
        self.doctor.refresh_from_db()
        self.assertEqual(self.doctor.email, 'new@test.com')
        self.assertFalse(self.doctor.is_email_verified)
        self.assertEqual(mail.outbox[0].to, ['new@test.com'])

    def test_resend_never_shows_which_addresses_exist(self):
        self.make_user('unverified', is_email_verified=False)
        url = reverse('resend-verification')
        answers = {
            tuple(self.messages(Client().post(url, {'email': email})))
            for email in ('unverified@test.com', 'UNVERIFIED@test.com', 'doctor@test.com', 'nobody@test.com')
        }
        self.assertEqual(len(answers), 1)
        # The second request came within five minutes of the first.
        self.assertEqual(len(mail.outbox), 1)

    def test_verification_is_not_logged_as_a_login(self):
        self.doctor.is_email_verified = False
        self.doctor.save()
        self.client.post(reverse('resend-verification'), {'email': ' doctor@test.com '})
        self.client.get(self.LINK.search(mail.outbox[0].body)[0])
        self.assertFalse(self.logs(UserActivityLog.LOGIN_SUCCESS).exists())
        self.assertEqual(self.logs(UserActivityLog.ADMIN_ACTION, user=self.doctor).count(), 1)

    @override_settings(EMAIL_VERIFICATION_REQUIRED=False)
    def test_setting_turns_verification_off(self):
        CustomUser.objects.filter(pk=self.doctor.pk).update(is_email_verified=False)
        self.assertRedirects(self.login(), reverse('home'), fetch_redirect_response=False)
        self._add_clinician()
        self.assertEqual(mail.outbox, [])


class DemotionTest(AccountsBase):
    """F-051"""

    def test_removing_superuser_ends_superadmin(self):
        user = CustomUser.objects.get(pk=self.superuser.pk)
        self.assertEqual(user.user_type, UserType.SUPERADMIN)
        user.is_superuser = False
        user.save()
        user.refresh_from_db()
        self.assertEqual(user.user_type, UserType.USER)

    def test_update_fields_saves_both(self):
        user = CustomUser.objects.get(pk=self.superuser.pk)
        user.is_superuser = False
        user.save(update_fields=['is_superuser'])
        user.refresh_from_db()
        self.assertEqual((user.is_superuser, user.user_type), (False, UserType.USER))

    def test_superadmin_without_superuser_stays(self):
        user = self.make_user('network', user_type=UserType.SUPERADMIN)
        user.first_name = 'Changed'
        user.save()
        user.refresh_from_db()
        self.assertEqual(user.user_type, UserType.SUPERADMIN)

    def test_django_admin_shows_the_role_but_only_superusers_change_it(self):
        from django.contrib.auth.models import Permission
        url = reverse('admin:users_customuser_change', args=[self.doctor.pk])
        self.login_superuser()
        self.assertContains(self.client.get(url), 'name="user_type"')

        helper = self.make_user('helper', is_staff=True)
        helper.user_permissions.set(Permission.objects.filter(codename__in=['change_customuser', 'view_customuser']))
        self.client.force_login(helper)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        for name in ('user_type', 'institution', 'is_superuser'):
            self.assertNotContains(response, f'name="{name}"')


class DjangoAdminSessionTest(AccountsBase):
    """F-052, F-116"""

    def setUp(self):
        super().setUp()
        self.victim = Client()
        self.login(client=self.victim)
        self.row = UserSession.objects.get(user=self.doctor)
        self.login('root')
        self.own_row = UserSession.objects.get(user=self.superuser)
        session = self.client.session
        session['active_institution_id'] = self.inst.pk
        session.save()

    def test_no_page_shows_a_session_key(self):
        log = self.logs(UserActivityLog.LOGIN_SUCCESS, user=self.doctor).get()
        key = self.row.session_key
        self.assertEqual(log.session_key, key)
        for url in (
            reverse('admin:users_usersession_change', args=[self.row.pk]),
            reverse('admin:users_usersession_changelist'),
            reverse('admin:users_useractivitylog_change', args=[log.pk]),
            reverse('admin:users_useractivitylog_changelist'),
        ):
            with self.subTest(url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)
                self.assertNotContains(response, key)
        response = self.client.get(reverse('admin:users_usersession_changelist'), {'q': key[:8]})
        self.assertNotContains(response, reverse('admin:users_usersession_change', args=[self.row.pk]))

    def test_action_ends_the_real_sessions_but_not_the_own_one(self):
        response = self.client.post(reverse('admin:users_usersession_changelist'), {
            'action': 'deactivate_sessions', '_selected_action': [self.row.pk, self.own_row.pk],
        })
        self.assertEqual(response.status_code, 302)
        self.assertFalse(Session.objects.filter(session_key=self.row.session_key).exists())
        self.assertRedirects(
            self.victim.get(reverse('user-activity')), f"{reverse('user-login')}?next={reverse('user-activity')}",
        )
        self.row.refresh_from_db()
        self.own_row.refresh_from_db()
        self.assertFalse(self.row.is_active)
        self.assertTrue(self.own_row.is_active)
        self.assertEqual(self.client.get(reverse('admin:index')).status_code, 200)

    def test_unticking_active_ends_the_real_session(self):
        self.client.post(reverse('admin:users_usersession_change', args=[self.row.pk]), {})
        self.assertFalse(Session.objects.filter(session_key=self.row.session_key).exists())
        self.client.post(reverse('admin:users_usersession_change', args=[self.own_row.pk]), {})
        self.assertTrue(Session.objects.filter(session_key=self.own_row.session_key).exists())
        self.own_row.refresh_from_db()
        self.assertTrue(self.own_row.is_active)


class AdminLoginTest(AccountsBase):
    """F-111"""

    def test_uses_the_app_login_and_returns_to_admin(self):
        self.superuser.is_staff = True
        self.superuser.save()
        response = self.client.get('/admin/', follow=True)
        self.assertEqual(response.redirect_chain[-1][0], f"{reverse('user-login')}?next=%2Fadmin%2F")
        self.assertContains(response, 'name="next" value="/admin/"')
        self.assertRedirects(self.login('root', next='/admin/'), '/admin/', fetch_redirect_response=False)
        self.assertEqual(self.logs(UserActivityLog.LOGIN_SUCCESS, user=self.superuser).count(), 1)
        self.assertTrue(UserSession.objects.filter(user=self.superuser).exists())

    def test_posting_to_the_old_address_logs_nobody_in(self):
        self.client.post('/admin/login/', {'username': 'root', 'password': PASSWORD})
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_user_without_admin_access_does_not_loop(self):
        self.client.force_login(self.doctor)
        response = self.client.get('/admin/', follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertLess(len(response.redirect_chain), 5)
        self.assertContains(response, 'does not have access to the admin site')


class NextPageTest(AccountsBase):
    def test_returns_to_the_requested_page(self):
        target = reverse('user-activity')
        page = self.client.get(reverse('user-login'), {'next': target})
        self.assertContains(page, f'name="next" value="{target}"')
        self.assertContains(self.login(password='wrong', next=target), f'value="{target}"')
        self.assertRedirects(self.login(next=target), target, fetch_redirect_response=False)
        self.assertRedirects(
            self.client.get(reverse('user-login'), {'next': target}), target, fetch_redirect_response=False)

    def test_other_sites_are_refused(self):
        for url in ('https://evil.example/', '//evil.example/', 'javascript:alert(1)', '/\\evil.example'):
            with self.subTest(url):
                self.assertRedirects(
                    self.login(client=Client(), next=url), reverse('home'), fetch_redirect_response=False)


class AuditTest(AccountsBase):
    """F-113, F-114, F-119, F-125"""

    def _edit(self, user, **changes):
        data = self.edit_data(user, **changes)
        data = {k: v for k, v in data.items() if v is not None}
        response = self.client.post(reverse('admin-user-edit', args=[user.pk]), data)
        self.assertEqual(response.status_code, 302)
        user.refresh_from_db()

    def test_status_changes_are_recorded(self):
        self.client.force_login(self.admin)
        self._edit(self.doctor, is_active=None, is_staff='on')
        self.assertFalse(self.doctor.is_active)
        reason = self.logs(UserActivityLog.ADMIN_ACTION, user=self.admin).get().failed_login_reason
        self.assertIn('deactivated', reason)
        self.assertIn('staff', reason.lower())
        self.assertFalse(self.logs(UserActivityLog.LOGIN_SUCCESS).exists())

    def test_admin_cannot_deactivate_own_account(self):
        self.client.force_login(self.admin)
        page = self.client.get(reverse('admin-user-edit', args=[self.admin.pk]))
        self.assertTrue(page.context['form'].fields['is_active'].disabled)
        self._edit(self.admin, is_active=None, last_name='Kept')
        self.assertTrue(self.admin.is_active)
        self.assertEqual(self.admin.last_name, 'Kept')

    def test_failed_login_is_shown_to_the_account_owner(self):
        self.login(password='wrong')
        self.login(username='nobody', password='wrong')
        self.assertEqual(self.logs(UserActivityLog.LOGIN_FAILED, user=self.doctor).count(), 1)
        self.assertEqual(self.logs(UserActivityLog.LOGIN_FAILED, user=None).count(), 1)
        self.login()
        self.assertContains(self.client.get(reverse('user-activity')), 'Login Failed')

    def test_admin_action_has_its_own_label(self):
        self.client.force_login(self.admin)
        self._edit(self.doctor, last_name='Perera')
        self.assertContains(self.client.get(reverse('user-activity')), 'Admin Action')

    def test_login_writes_one_row_and_the_device(self):
        self.login()
        self.assertEqual(self.logs(UserActivityLog.LOGIN_SUCCESS, user=self.doctor).count(), 1)
        self.doctor.refresh_from_db()
        self.assertIsInstance(self.doctor.last_login_device, str)
        self.assertIn(' on ', self.doctor.last_login_device)

    def test_subscription_change_names_who_made_it(self):
        self.login_superuser()
        subscription = Subscription.get_global_subscription()
        response = self.client.post(reverse('subscription-update'), {
            'subscription_type': subscription.subscription_type, 'status': subscription.status,
            'start_date': timezone.localdate().isoformat(), 'duration_days': 100,
            'billing_amount': '10.00', 'grace_period_days': 7, 'notes': '',
        })
        self.assertEqual(response.status_code, 302)
        subscription.refresh_from_db()
        self.assertEqual(subscription.duration_days, 100)
        self.assertEqual(subscription.last_edit_by, self.superuser)
        self.assertEqual(self.logs(UserActivityLog.ADMIN_ACTION, user=self.superuser).count(), 1)

    def test_subscription_change_in_django_admin_names_who_made_it(self):
        self.login_superuser()
        subscription = Subscription.get_global_subscription()
        response = self.client.post(reverse('admin:users_subscription_change', args=[subscription.pk]), {
            'subscription_type': subscription.subscription_type, 'status': subscription.status,
            'start_date': timezone.localdate().isoformat(), 'duration_days': 101,
            'billing_amount': '10.00', 'grace_period_days': 7, 'notes': '',
        })
        self.assertEqual(response.status_code, 302)
        subscription.refresh_from_db()
        self.assertEqual((subscription.duration_days, subscription.last_edit_by), (101, self.superuser))
        self.assertEqual(self.logs(UserActivityLog.ADMIN_ACTION, user=self.superuser).count(), 1)


class LoginLimitTest(AccountsBase):
    """F-115"""

    @override_settings(RATELIMIT_ENABLE=True)
    def test_spaces_do_not_open_a_new_counter(self):
        with patch('django_ratelimit.core._get_window', return_value=0):
            for i in range(5):
                response = self.client.post(
                    reverse('user-login'), {'username': ' ' * i + 'doctor', 'password': 'wrong'},
                    REMOTE_ADDR=f'10.0.0.{i}',
                )
                self.assertEqual(response.status_code, 200)
            response = self.client.post(
                reverse('user-login'), {'username': 'doctor ', 'password': PASSWORD}, REMOTE_ADDR='10.0.0.9')
        self.assertEqual(response.status_code, 429)


@override_settings(MULTI_INSTITUTION_ENABLED=False)
class SingleInstitutionModeTest(AccountsBase):
    """F-117"""

    def test_admin_finds_and_creates_users(self):
        outsider = self.make_user('outsider', institution=self.other_inst)
        self.client.force_login(self.admin)
        response = self.client.get(reverse('admin-user-list'))
        self.assertContains(response, 'doctor@test.com')
        self.assertNotContains(response, 'outsider@test.com')
        self.assertEqual(self.client.get(reverse('user-view', args=[self.doctor.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse('user-view', args=[outsider.pk])).status_code, 404)

        self.client.post(reverse('admin-user-add'), {
            'username': 'newcomer', 'first_name': 'New', 'email': 'newcomer@test.com', 'is_active': 'on',
            'position': 'Medical Officer', 'mobile_primary': '0771234511',
            'password1': PASSWORD, 'password2': PASSWORD,
        })
        self.assertEqual(CustomUser.objects.get(username='newcomer').institution, self.inst)


class AdminFormChecksTest(AccountsBase):
    """F-118, F-122"""

    def _add(self, **changes):
        self.client.force_login(self.admin)
        response = self.client.post(reverse('admin-user-add'), {
            'username': 'newcomer', 'first_name': 'New', 'email': 'newcomer@test.com', 'is_active': 'on',
            'position': 'Medical Officer', 'mobile_primary': '0771234511',
            'password1': PASSWORD, 'password2': PASSWORD, **changes,
        })
        return {} if response.status_code == 302 else response.context['form'].errors

    def test_email_must_be_present_and_unique_in_any_case(self):
        self.assertIn('email', self._add(email=''))
        self.assertIn('email', self._add(email='Doctor@Test.com'))
        self.assertEqual(self._add(), {})

    def test_password_rules_apply(self):
        self.assertIn('password1', self._add(password1='short1!', password2='short1!'))
        self.assertIn('password1', self._add(password1='newcomer-newcomer', password2='newcomer-newcomer'))

    def test_picture_is_checked(self):
        buffer = io.BytesIO()
        Image.new('1', (4001, 1)).save(buffer, 'PNG')
        picture = SimpleUploadedFile('a.png', buffer.getvalue(), content_type='image/png')
        self.assertIn('profile_picture', self._add(profile_picture=picture))

    def test_names_are_cleaned(self):
        self._add(first_name='<b>New</b>')
        self.assertEqual(CustomUser.objects.get(username='newcomer').first_name, 'New')

    def test_accounts_that_share_an_address_stay_editable(self):
        self.make_user('twin', email='doctor@test.com')
        self.client.force_login(self.admin)
        self.client.post(
            reverse('admin-user-edit', args=[self.doctor.pk]), self.edit_data(self.doctor, last_name='Perera'))
        self.doctor.refresh_from_db()
        self.assertEqual(self.doctor.last_name, 'Perera')

    def test_username_cannot_be_changed(self):
        self.client.force_login(self.admin)
        self.client.post(
            reverse('admin-user-edit', args=[self.doctor.pk]), self.edit_data(self.doctor, username='root2'))
        self.doctor.refresh_from_db()
        self.assertEqual(self.doctor.username, 'doctor')

    def test_hints_match_the_rule(self):
        rule = next(
            v['OPTIONS']['min_length'] for v in settings.AUTH_PASSWORD_VALIDATORS
            if v['NAME'].endswith('MinimumLengthValidator')
        )
        self.assertIn(f'At least {rule} characters', PASSWORD_HELP_TEXT)
        self.client.force_login(self.admin)
        for name in ('admin-user-add', 'institution:institution-clinician-add'):
            self.assertContains(self.client.get(reverse(name)), f'At least {rule} characters')
        page = self.client.get(reverse('user-change-password'))
        self.assertContains(page, f'at least {rule} characters')
        self.assertNotContains(page, 'at least 8')


class PasswordPagesTest(AccountsBase):
    """F-120, F-121"""

    def test_rejected_change_explains_why(self):
        self.client.force_login(self.doctor)
        response = self.client.post(reverse('user-change-password'), {
            'old_password': 'wrong', 'new_password1': 'abc', 'new_password2': 'abc'})
        self.assertNotContains(response, 'password_mismatch')
        self.assertNotContains(response, '{&#x27;')
        self.assertContains(response, 'Your old password was entered incorrectly')
        self.assertContains(response, 'too short')

    def _reset_link(self):
        self.client.post(reverse('reset-password'), {'email': 'doctor@test.com'})
        path = re.search(r'/users/reset/\S+?/\S+?/', mail.outbox[0].body)[0]
        return self.client.get(path)['Location']

    def test_reset_page_shows_errors_then_works_once(self):
        form_url = self._reset_link()
        self.assertContains(self.client.get(form_url), 'name="new_password1"')
        response = self.client.post(form_url, {'new_password1': 'abc', 'new_password2': 'abc'})
        self.assertContains(response, 'too short')
        response = self.client.post(form_url, {'new_password1': NEW_PASSWORD, 'new_password2': NEW_PASSWORD})
        self.assertEqual(response.status_code, 302)
        self.doctor.refresh_from_db()
        self.assertTrue(self.doctor.check_password(NEW_PASSWORD))

    def test_dead_link_offers_a_new_one(self):
        response = self.client.get(reverse('password_reset_confirm', args=['MQ', 'abc-def']))
        self.assertContains(response, 'expired or was already used')
        self.assertContains(response, reverse('reset-password'))
        self.assertNotContains(response, 'name="new_password1"')


class PurgeTest(AccountsBase):
    """F-124"""

    def test_command_deletes_old_logs_and_ends_dead_sessions(self):
        now = timezone.now()

        def log(age):
            row = UserActivityLog.objects.create(
                user=self.doctor, login_status=UserActivityLog.LOGIN_SUCCESS, ip_address='10.0.0.1')
            UserActivityLog.objects.filter(pk=row.pk).update(login_timestamp=now - timedelta(days=age))
            return row

        def session(key, age):
            row = UserSession.objects.create(user=self.doctor, session_key=key, ip_address='10.0.0.1')
            UserSession.objects.filter(pk=row.pk).update(last_activity=now - age)
            return row

        old_log, new_log = log(91), log(89)
        live = session('live', timedelta(minutes=5))
        dead = session('dead', timedelta(seconds=settings.SESSION_COOKIE_AGE + 600))
        ancient = session('ancient', timedelta(days=31))

        self.client.force_login(self.doctor)
        listed = self.client.get(reverse('user-activity')).context['active_sessions']
        self.assertEqual([s.pk for s in listed], [live.pk])

        out = io.StringIO()
        call_command('purge_user_activity', stdout=out)
        self.assertFalse(UserActivityLog.objects.filter(pk=old_log.pk).exists())
        self.assertTrue(UserActivityLog.objects.filter(pk=new_log.pk).exists())
        self.assertFalse(UserSession.objects.filter(pk=ancient.pk).exists())
        live.refresh_from_db()
        dead.refresh_from_db()
        self.assertEqual((live.is_active, dead.is_active), (True, False))
        self.assertIn('Deleted 1 activity log(s)', out.getvalue())


class LogoutTest(AccountsBase):
    """F-197"""

    def test_only_a_post_logs_out(self):
        self.client.force_login(self.doctor)
        url = reverse('user-logout')
        self.assertRedirects(self.client.get(url), reverse('home'), fetch_redirect_response=False)
        self.assertIn('_auth_user_id', self.client.session)

        strict = Client(enforce_csrf_checks=True)
        strict.force_login(self.doctor)
        self.assertEqual(strict.post(url).status_code, 403)
        page = strict.get(reverse('user-activity')).content.decode()
        form = page[page.index('class="logout-form"'):]
        token = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', form)[1]
        self.assertRedirects(
            strict.post(url, {'csrfmiddlewaretoken': token}), reverse('user-login'),
            fetch_redirect_response=False,
        )
        self.assertNotIn('_auth_user_id', strict.session)

    def test_a_user_page_with_a_bad_id_is_404(self):
        self.client.force_login(self.doctor)
        self.assertEqual(self.client.get('/users/view/abc/').status_code, 404)
        self.assertEqual(self.client.get('/users/edit/abc/').status_code, 404)


class DeleteOwnRecordTest(AccountsBase):
    """F-004: an account made under /institution/ deletes its own patient."""

    def test_owner_sees_the_button_and_may_delete(self):
        from patients.models import Patient
        patient = Patient.objects.create(
            bht='BHT-CR05', baby_name='Own Baby', mother_name='Mother', gender='Male',
            dob_tob=timezone.now(), mo_delivery='Normal vaginal delivery (NVD)', pog_wks=38, pog_days=0,
            birth_weight=3000, ofc=34, tp_mobile='0771234567', institution=self.inst, added_by=self.doctor,
        )
        colleague = self.make_user('colleague')
        page, delete = reverse('edit-patient', args=[patient.pk]), reverse('delete-patient', args=[patient.pk])
        button = 'ml-2 delete-trigger-btn'
        body = {'data': json.dumps({'password': PASSWORD}), 'content_type': 'application/json'}

        self.client.force_login(colleague)
        self.assertNotContains(self.client.get(page), button)
        response = self.client.delete(delete, **body)
        self.assertEqual(response.status_code, 403)

        self.client.force_login(self.doctor)
        self.assertContains(self.client.get(page), button)
        self.client.delete(delete, **body)
        self.assertFalse(Patient.objects.filter(pk=patient.pk).exists())


class PhoneFormattingTest(SimpleTestCase):
    """F-123: the script turned a valid +94… number into an invalid one."""

    def test_no_page_reformats_phone_numbers(self):
        for path in ('templates/users/user_edit.html', 'static/js/app-utils.js'):
            self.assertNotIn('formatPhoneNumber', (settings.BASE_DIR / path).read_text(encoding='utf-8'))
