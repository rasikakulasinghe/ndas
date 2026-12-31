"""CR-16: the mail about a login from a device that the account has not used before."""
from unittest.mock import patch

from django.core import mail
from django.test import Client
from django.urls import reverse

from users.models import UserActivityLog
from users.tests.test_accounts import AccountsBase

WINDOWS_CHROME = (
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
    '(KHTML, like Gecko) Chrome/{}.0.0.0 Safari/537.36'
)
IPHONE_SAFARI = (
    'Mozilla/5.0 (iPhone; CPU iPhone OS 17_4 like Mac OS X) AppleWebKit/605.1.15 '
    '(KHTML, like Gecko) Version/17.4 Mobile/15E148 Safari/604.1'
)


class LoginAlertTest(AccountsBase):
    def login_from(self, agent, username='doctor', **extra):
        """Log in with a browser of its own, so no session is reused."""
        client = Client(HTTP_USER_AGENT=agent, **extra)
        response = self.login(username, client=client)
        self.assertEqual(response.status_code, 302)
        self.assertIn('_auth_user_id', client.session)

    def test_first_login_sends_nothing(self):
        self.login_from(WINDOWS_CHROME.format(120))
        self.assertEqual(mail.outbox, [])

    def test_known_device_sends_nothing_after_an_update_or_from_another_address(self):
        self.login_from(WINDOWS_CHROME.format(120), REMOTE_ADDR='10.0.0.1')
        self.login_from(WINDOWS_CHROME.format(131), REMOTE_ADDR='10.0.0.2')
        self.assertEqual(mail.outbox, [])

    def test_new_device_is_reported_once_to_the_owner(self):
        self.login_from(WINDOWS_CHROME.format(120))
        self.login_from(IPHONE_SAFARI, REMOTE_ADDR='10.0.0.7')
        self.assertEqual([m.to for m in mail.outbox], [['doctor@test.com']])
        # Both devices are known now, in any order.
        self.login_from(WINDOWS_CHROME.format(120))
        self.login_from(IPHONE_SAFARI)
        self.assertEqual(len(mail.outbox), 1)

    def test_mail_names_the_device_and_its_links_work(self):
        self.login_from(WINDOWS_CHROME.format(120))
        self.login_from(IPHONE_SAFARI, REMOTE_ADDR='10.0.0.7')
        message = mail.outbox[0]
        html = message.alternatives[0][0]
        for body in (message.body, html):
            self.assertIn('iOS', body)
            self.assertIn('10.0.0.7', body)
            for name in ('user-change-password', 'developer-contact'):
                self.assertIn('http://testserver' + reverse(name), body)
        self.assertNotIn('href="#"', html)
        self.assertNotIn('<', message.body)
        # Who gets the mail may be signed out, so the contact page must open.
        self.assertEqual(Client().get(reverse('developer-contact')).status_code, 200)

    def test_devices_of_other_users_do_not_count(self):
        self.login_from(IPHONE_SAFARI, username='ward_admin')
        self.login_from(WINDOWS_CHROME.format(120))
        self.login_from(IPHONE_SAFARI)
        self.assertEqual([m.to for m in mail.outbox], [['doctor@test.com']])

    def test_refused_login_does_not_make_a_device_known(self):
        self.login_from(WINDOWS_CHROME.format(120))
        self.login(password='wrong', client=Client(HTTP_USER_AGENT=IPHONE_SAFARI))
        self.assertEqual(mail.outbox, [])
        self.login_from(IPHONE_SAFARI)
        self.assertEqual(len(mail.outbox), 1)

    def test_last_device_is_remembered_after_the_log_was_purged(self):
        self.login_from(WINDOWS_CHROME.format(120))
        UserActivityLog.objects.all().delete()
        self.login_from(WINDOWS_CHROME.format(120))
        self.assertEqual(mail.outbox, [])
        UserActivityLog.objects.all().delete()
        self.login_from(IPHONE_SAFARI)
        self.assertEqual(len(mail.outbox), 1)

    def test_account_without_an_address_logs_in(self):
        self.make_user('no_mail', email='')
        self.login_from(WINDOWS_CHROME.format(120), username='no_mail')
        self.login_from(IPHONE_SAFARI, username='no_mail')
        self.assertEqual(mail.outbox, [])

    def test_mail_failure_does_not_stop_the_login_or_its_audit(self):
        self.login_from(WINDOWS_CHROME.format(120))
        with patch('users.utils.send_mail', side_effect=OSError('refused')), \
                self.assertLogs('users.utils', 'ERROR') as logs:
            self.login_from(IPHONE_SAFARI)
        self.assertEqual(self.logs(UserActivityLog.LOGIN_SUCCESS, user=self.doctor).count(), 2)
        self.assertNotIn('doctor@test.com', ''.join(logs.output))
