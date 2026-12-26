"""
Security tests for users app.

Covers: AC 3-7 (Fix #3 cross-institution user views, Fix #4 activity log scoping).
"""
import json
from unittest import skipIf
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.sessions.models import Session
from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from institution.models import Institution
from users.models import UserActivityLog, UserSession

User = get_user_model()

STATIC_OVERRIDE = override_settings(
    STORAGES={
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    },
    MULTI_INSTITUTION_ENABLED=True,
    RATELIMIT_ENABLE=False,
)


class UserSecurityBase(TestCase):
    """Shared setup for user security tests."""

    def setUp(self):
        self.client = Client()
        self.inst_a = Institution.objects.create(name='Inst Alpha', slug='inst-alpha')
        self.inst_b = Institution.objects.create(name='Inst Beta', slug='inst-beta')

        self.superuser = User.objects.create_superuser(
            username='super', password='SuperPass123!', email='super@test.com',
            mobile_primary='0700000001',
        )
        self.staff_a = User.objects.create_user(
            username='staff_a', password='StaffPass123!', email='staff_a@test.com',
            is_staff=True, institution=self.inst_a, mobile_primary='0700000002', user_type='ADMIN',
        )
        self.staff_b = User.objects.create_user(
            username='staff_b', password='StaffPass123!', email='staff_b@test.com',
            is_staff=True, institution=self.inst_b, mobile_primary='0700000003', user_type='ADMIN',
        )
        self.staff_a2 = User.objects.create_user(
            username='staff_a2', password='StaffPass123!', email='staff_a2@test.com',
            is_staff=True, institution=self.inst_a, mobile_primary='0700000004', user_type='ADMIN',
        )

        # CustomUser.save() now syncs user_type=SUPERADMIN for every
        # is_superuser=True row (QA fix H1), so InstitutionContextMiddleware's
        # SUPERADMIN branch funnels self.superuser's requests through the
        # session['active_institution_id'] gate (institution/middleware.py).
        # Auto-establish that context on login so the many existing
        # force_login(self.superuser) call sites below don't each need it.
        real_force_login = self.client.force_login

        def _force_login(user, *args, **kwargs):
            real_force_login(user, *args, **kwargs)
            if user == self.superuser:
                session = self.client.session
                session['active_institution_id'] = self.inst_a.pk
                session.save()

        self.client.force_login = _force_login


@STATIC_OVERRIDE
class UserViewByUsernameSecurityTest(UserSecurityBase):
    """AC 3-5: Institution scoping on userViewByUsername."""

    def test_cross_institution_user_returns_404(self):
        """AC 3: Staff from inst_a cannot view a user from inst_b."""
        self.client.force_login(self.staff_a)
        url = reverse('user-view-by-username', kwargs={'username': self.staff_b.username})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 404)

    def test_same_institution_user_returns_200(self):
        """AC 4: Staff from inst_a can view another user from inst_a."""
        self.client.force_login(self.staff_a)
        url = reverse('user-view-by-username', kwargs={'username': self.staff_a2.username})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)

    def test_superuser_can_view_any_user(self):
        """AC 5: Superuser bypasses institution scoping."""
        self.client.force_login(self.superuser)
        url = reverse('user-view-by-username', kwargs={'username': self.staff_b.username})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)


@STATIC_OVERRIDE
class UserViewByPKSecurityTest(UserSecurityBase):
    """Institution scoping on userView (PK version)."""

    def test_cross_institution_user_by_pk_returns_404(self):
        """Staff from inst_a cannot view a user from inst_b by PK."""
        self.client.force_login(self.staff_a)
        url = reverse('user-view', kwargs={'pk': self.staff_b.pk})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 404)

    def test_same_institution_user_by_pk_returns_200(self):
        """Staff from inst_a can view a user from inst_a by PK."""
        self.client.force_login(self.staff_a)
        url = reverse('user-view', kwargs={'pk': self.staff_a2.pk})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)


@STATIC_OVERRIDE
class AdminActivityLogScopingTest(UserSecurityBase):
    """AC 6-7: Institution scoping on admin_activity_logs."""

    def setUp(self):
        super().setUp()
        # Create activity logs for both institutions
        UserActivityLog.objects.create(
            user=self.staff_a,
            login_timestamp=timezone.now(),
            login_status='success',
            ip_address='127.0.0.1',
        )
        UserActivityLog.objects.create(
            user=self.staff_b,
            login_timestamp=timezone.now(),
            login_status='success',
            ip_address='127.0.0.2',
        )

    def test_staff_sees_only_own_institution_logs(self):
        """AC 6: Staff from inst_a sees only inst_a activity logs."""
        self.client.force_login(self.staff_a)
        url = reverse('admin-activity-logs')
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)

        # Check that inst_b user does not appear in activity logs
        page_obj = response.context['page_obj']
        user_ids_in_logs = {log.user_id for log in page_obj.object_list}
        self.assertIn(self.staff_a.pk, user_ids_in_logs)
        self.assertNotIn(self.staff_b.pk, user_ids_in_logs)

    def test_superuser_sees_all_institution_logs(self):
        """AC 7: Superuser sees activity logs from all institutions."""
        self.client.force_login(self.superuser)
        url = reverse('admin-activity-logs')
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)

        page_obj = response.context['page_obj']
        user_ids_in_logs = {log.user_id for log in page_obj.object_list}
        self.assertIn(self.staff_a.pk, user_ids_in_logs)
        self.assertIn(self.staff_b.pk, user_ids_in_logs)


@override_settings(MULTI_INSTITUTION_ENABLED=False)
@STATIC_OVERRIDE
class AdminActivityLogPhase1Test(UserSecurityBase):
    """T14: request.institution is never set in Phase 1; the view must not 500
    or list superusers for an admin without an institution."""

    def setUp(self):
        super().setUp()
        UserActivityLog.objects.create(
            user=self.staff_a, login_timestamp=timezone.now(),
            login_status='success', ip_address='127.0.0.1',
        )
        UserActivityLog.objects.create(
            user=self.staff_b, login_timestamp=timezone.now(),
            login_status='success', ip_address='127.0.0.2',
        )
        UserActivityLog.objects.create(
            user=self.superuser, login_timestamp=timezone.now(),
            login_status='success', ip_address='127.0.0.3',
        )

    def _logged_user_ids(self, user):
        self.client.force_login(user)
        response = self.client.get(reverse('admin-activity-logs'))
        self.assertEqual(response.status_code, 200, response.get('Location'))
        return {log.user_id for log in response.context['page_obj'].object_list}

    def test_admin_with_institution_sees_only_own_logs(self):
        ids = self._logged_user_ids(self.staff_a)
        self.assertEqual(ids, {self.staff_a.pk})

    def test_admin_without_institution_sees_no_logs(self):
        orphan = User.objects.create_user(
            username='orphan', password='StaffPass123!', email='orphan@test.com',
            is_staff=True, institution=None, mobile_primary='0700000009', user_type='ADMIN',
        )
        self.assertEqual(self._logged_user_ids(orphan), set())


@STATIC_OVERRIDE
class AdminUserCrudInstitutionScopingTest(UserSecurityBase):
    """
    admin_user_edit/delete/toggle_status/activity previously used
    get_object_or_404(CustomUser, pk=pk) with no institution filter, unlike
    their sibling userView/userViewByUsername/admin_user_list/admin_activity_logs
    — staff from one institution could manage users at another institution.
    """

    # --- admin_user_edit ---

    def test_cross_institution_edit_returns_404(self):
        self.client.force_login(self.staff_a)
        url = reverse('admin-user-edit', kwargs={'pk': self.staff_b.pk})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 404)

    def test_cross_institution_edit_post_returns_404(self):
        """The scoped lookup runs before the POST/form branch, so POST 404s too."""
        self.client.force_login(self.staff_a)
        url = reverse('admin-user-edit', kwargs={'pk': self.staff_b.pk})
        response = self.client.post(url, {'first_name': 'Hijacked'})
        self.assertEqual(response.status_code, 404)
        self.staff_b.refresh_from_db()
        self.assertNotEqual(self.staff_b.first_name, 'Hijacked')

    def test_same_institution_edit_returns_200(self):
        self.client.force_login(self.staff_a)
        url = reverse('admin-user-edit', kwargs={'pk': self.staff_a2.pk})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)

    def test_superuser_can_edit_any_institution_user(self):
        self.client.force_login(self.superuser)
        url = reverse('admin-user-edit', kwargs={'pk': self.staff_b.pk})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)

    # --- admin_user_delete ---

    def test_cross_institution_delete_returns_404(self):
        self.client.force_login(self.staff_a)
        url = reverse('admin-user-delete', kwargs={'pk': self.staff_b.pk})
        response = self.client.generic(
            'DELETE', url,
            data=json.dumps({'password': 'StaffPass123!'}),
            content_type='application/json',
        )
        self.assertEqual(response.status_code, 404)
        self.staff_b.refresh_from_db()
        self.assertTrue(self.staff_b.is_active, "Cross-institution delete must not deactivate the target")

    def test_same_institution_delete_succeeds(self):
        self.client.force_login(self.staff_a)
        url = reverse('admin-user-delete', kwargs={'pk': self.staff_a2.pk})
        response = self.client.generic(
            'DELETE', url,
            data=json.dumps({'password': 'StaffPass123!'}),
            content_type='application/json',
        )
        self.assertEqual(response.status_code, 200)
        self.staff_a2.refresh_from_db()
        self.assertFalse(self.staff_a2.is_active)

    def test_superuser_can_delete_any_institution_user(self):
        self.client.force_login(self.superuser)
        url = reverse('admin-user-delete', kwargs={'pk': self.staff_b.pk})
        response = self.client.generic(
            'DELETE', url,
            data=json.dumps({'password': 'SuperPass123!'}),
            content_type='application/json',
        )
        self.assertEqual(response.status_code, 200)
        self.staff_b.refresh_from_db()
        self.assertFalse(self.staff_b.is_active)

    # --- admin_user_toggle_status ---

    def test_cross_institution_toggle_status_returns_404(self):
        self.client.force_login(self.staff_a)
        url = reverse('admin-user-toggle-status', kwargs={'pk': self.staff_b.pk})
        response = self.client.post(url)
        self.assertEqual(response.status_code, 404)
        self.staff_b.refresh_from_db()
        self.assertTrue(self.staff_b.is_active, "Cross-institution toggle must not change the target's status")

    def test_same_institution_toggle_status_succeeds(self):
        self.client.force_login(self.staff_a)
        url = reverse('admin-user-toggle-status', kwargs={'pk': self.staff_a2.pk})
        response = self.client.post(url)
        self.assertEqual(response.status_code, 302)
        self.staff_a2.refresh_from_db()
        self.assertFalse(self.staff_a2.is_active)

    def test_superuser_can_toggle_any_institution_user_status(self):
        self.client.force_login(self.superuser)
        url = reverse('admin-user-toggle-status', kwargs={'pk': self.staff_b.pk})
        response = self.client.post(url)
        self.assertEqual(response.status_code, 302)
        self.staff_b.refresh_from_db()
        self.assertFalse(self.staff_b.is_active)

    # --- admin_user_activity ---

    def test_cross_institution_activity_returns_404(self):
        self.client.force_login(self.staff_a)
        url = reverse('admin-user-activity', kwargs={'pk': self.staff_b.pk})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 404)

    def test_same_institution_activity_returns_200(self):
        self.client.force_login(self.staff_a)
        url = reverse('admin-user-activity', kwargs={'pk': self.staff_a2.pk})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)

    def test_superuser_can_view_any_institution_user_activity(self):
        self.client.force_login(self.superuser)
        url = reverse('admin-user-activity', kwargs={'pk': self.staff_b.pk})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)


@STATIC_OVERRIDE
class ChangePasswordSessionTest(UserSecurityBase):
    """
    userChangePassword previously never called update_session_auth_hash after
    form.save(). Django invalidates the session auth hash whenever the
    password changes, so without it, the user was silently logged out on
    the request immediately following their own password change.
    """

    def test_session_survives_own_password_change(self):
        self.client.force_login(self.staff_a)
        url = reverse('user-change-password')
        response = self.client.post(url, {
            'old_password': 'StaffPass123!',
            'new_password1': 'NewSecurePass456!',
            'new_password2': 'NewSecurePass456!',
        })
        self.assertRedirects(response, reverse('user-view', args=[self.staff_a.pk]))

        # The password really changed (GAP-12): without form.save() the
        # session check below would pass for the wrong reason.
        self.staff_a.refresh_from_db()
        self.assertTrue(self.staff_a.check_password('NewSecurePass456!'))

        # If the session auth hash wasn't refreshed, this next request would
        # be treated as unauthenticated and redirect to login instead of 200.
        follow_up = self.client.get(reverse('user-view', kwargs={'pk': self.staff_a.pk}))
        self.assertEqual(follow_up.status_code, 200)

    def test_failed_password_change_does_not_break_session(self):
        """A rejected form (wrong old password) must not touch the session at all."""
        self.client.force_login(self.staff_a)
        url = reverse('user-change-password')
        response = self.client.post(url, {
            'old_password': 'WrongOldPassword!',
            'new_password1': 'NewSecurePass456!',
            'new_password2': 'NewSecurePass456!',
        })
        self.assertEqual(response.status_code, 200)

        follow_up = self.client.get(reverse('user-view', kwargs={'pk': self.staff_a.pk}))
        self.assertEqual(follow_up.status_code, 200)
        self.staff_a.refresh_from_db()
        self.assertTrue(self.staff_a.check_password('StaffPass123!'), "Password must be unchanged")


@STATIC_OVERRIDE
class UserPrivilegeHierarchyTest(UserSecurityBase):
    """
    T1/T2 (CODE_REVIEW_FINDINGS.md: ADV-04, ADV-05, EDGE-02, EDGE-09, GAP-14):
    userEdit must be institution-scoped, and no non-superuser may edit,
    deactivate or delete a superuser / SUPERADMIN account, even one at their
    own institution.
    """

    def setUp(self):
        super().setUp()
        # Protected accounts at staff_a's institution, so the scoped lookup
        # finds them and the hierarchy guard is what gets exercised.
        self.super_a = User.objects.create_superuser(
            username='super_a', password='SuperPass123!', email='super_a@test.com',
            institution=self.inst_a, mobile_primary='0700000005',
        )
        self.superadmin_a = User.objects.create_user(
            username='superadmin_a', password='StaffPass123!', email='superadmin_a@test.com',
            is_staff=True, institution=self.inst_a, mobile_primary='0700000006',
            user_type='SUPERADMIN',
        )

    def _delete(self, pk, password):
        return self.client.generic(
            'DELETE', reverse('admin-user-delete', kwargs={'pk': pk}),
            data=json.dumps({'password': password}),
            content_type='application/json',
        )

    # --- userEdit (T1) ---

    def test_user_edit_cross_institution_returns_404(self):
        self.client.force_login(self.staff_a)
        url = reverse('user-edit', kwargs={'pk': self.staff_b.pk})
        self.assertEqual(self.client.get(url).status_code, 404)
        response = self.client.post(url, {'email': 'attacker@test.com', 'first_name': 'X'})
        self.assertEqual(response.status_code, 404)
        self.staff_b.refresh_from_db()
        self.assertEqual(self.staff_b.email, 'staff_b@test.com')

    def test_user_edit_staff_cannot_edit_superuser(self):
        self.client.force_login(self.staff_a)
        url = reverse('user-edit', kwargs={'pk': self.super_a.pk})
        own_view = reverse('user-view', kwargs={'pk': self.staff_a.pk})
        self.assertRedirects(self.client.get(url), own_view, fetch_redirect_response=False)
        response = self.client.post(url, {'email': 'attacker@test.com', 'first_name': 'X'})
        self.assertRedirects(response, own_view, fetch_redirect_response=False)
        self.super_a.refresh_from_db()
        self.assertEqual(self.super_a.email, 'super_a@test.com')

    def test_user_edit_staff_cannot_edit_superadmin_type(self):
        self.client.force_login(self.staff_a)
        url = reverse('user-edit', kwargs={'pk': self.superadmin_a.pk})
        own_view = reverse('user-view', kwargs={'pk': self.staff_a.pk})
        self.assertRedirects(self.client.get(url), own_view, fetch_redirect_response=False)
        response = self.client.post(url, {'email': 'attacker@test.com', 'first_name': 'X'})
        self.assertRedirects(response, own_view, fetch_redirect_response=False)
        self.superadmin_a.refresh_from_db()
        self.assertEqual(self.superadmin_a.email, 'superadmin_a@test.com')

    def test_user_edit_staff_can_edit_same_institution_staff(self):
        self.client.force_login(self.staff_a)
        url = reverse('user-edit', kwargs={'pk': self.staff_a2.pk})
        self.assertEqual(self.client.get(url).status_code, 200)

    def test_user_edit_superuser_can_edit_superuser(self):
        self.client.force_login(self.superuser)
        url = reverse('user-edit', kwargs={'pk': self.super_a.pk})
        self.assertEqual(self.client.get(url).status_code, 200)

    # --- admin views (T2) ---

    def test_admin_edit_staff_cannot_edit_superuser(self):
        self.client.force_login(self.staff_a)
        url = reverse('admin-user-edit', kwargs={'pk': self.super_a.pk})
        self.assertRedirects(self.client.get(url), reverse('admin-user-list'),
                             fetch_redirect_response=False)
        response = self.client.post(url, {'email': 'attacker@test.com', 'is_active': ''})
        self.assertEqual(response.status_code, 302)
        self.super_a.refresh_from_db()
        self.assertEqual(self.super_a.email, 'super_a@test.com')
        self.assertTrue(self.super_a.is_active)

    def test_admin_edit_superuser_can_edit_superuser(self):
        self.client.force_login(self.superuser)
        url = reverse('admin-user-edit', kwargs={'pk': self.super_a.pk})
        self.assertEqual(self.client.get(url).status_code, 200)

    def test_admin_toggle_staff_cannot_deactivate_superuser(self):
        self.client.force_login(self.staff_a)
        url = reverse('admin-user-toggle-status', kwargs={'pk': self.super_a.pk})
        response = self.client.post(url, follow=True)
        self.assertRedirects(response, reverse('admin-user-list'))
        self.assertIn('permission', ' '.join(str(m) for m in response.context['messages']))
        self.super_a.refresh_from_db()
        self.assertTrue(self.super_a.is_active)

    def test_admin_toggle_staff_cannot_deactivate_superadmin_type(self):
        self.client.force_login(self.staff_a)
        url = reverse('admin-user-toggle-status', kwargs={'pk': self.superadmin_a.pk})
        response = self.client.post(url, follow=True)
        self.assertRedirects(response, reverse('admin-user-list'))
        self.assertIn('permission', ' '.join(str(m) for m in response.context['messages']))
        self.superadmin_a.refresh_from_db()
        self.assertTrue(self.superadmin_a.is_active)

    def test_admin_toggle_superuser_can_deactivate_superuser(self):
        self.client.force_login(self.superuser)
        url = reverse('admin-user-toggle-status', kwargs={'pk': self.super_a.pk})
        self.client.post(url)
        self.super_a.refresh_from_db()
        self.assertFalse(self.super_a.is_active)

    def test_admin_delete_staff_cannot_delete_superuser(self):
        self.client.force_login(self.staff_a)
        response = self._delete(self.super_a.pk, 'StaffPass123!')
        self.assertEqual(response.status_code, 403)
        self.super_a.refresh_from_db()
        self.assertTrue(self.super_a.is_active)

    def test_admin_delete_superuser_can_delete_superuser(self):
        self.client.force_login(self.superuser)
        response = self._delete(self.super_a.pk, 'SuperPass123!')
        self.assertEqual(response.status_code, 200)
        self.super_a.refresh_from_db()
        self.assertFalse(self.super_a.is_active)

    def test_admin_edit_staff_cannot_edit_superadmin_type(self):
        self.client.force_login(self.staff_a)
        url = reverse('admin-user-edit', kwargs={'pk': self.superadmin_a.pk})
        self.assertRedirects(self.client.get(url), reverse('admin-user-list'),
                             fetch_redirect_response=False)
        response = self.client.post(url, {'email': 'attacker@test.com', 'is_active': ''})
        self.assertRedirects(response, reverse('admin-user-list'), fetch_redirect_response=False)
        self.superadmin_a.refresh_from_db()
        self.assertEqual(self.superadmin_a.email, 'superadmin_a@test.com')
        self.assertTrue(self.superadmin_a.is_active)

    def test_admin_delete_staff_cannot_delete_superadmin_type(self):
        self.client.force_login(self.staff_a)
        response = self._delete(self.superadmin_a.pk, 'StaffPass123!')
        self.assertEqual(response.status_code, 403)
        self.superadmin_a.refresh_from_db()
        self.assertTrue(self.superadmin_a.is_active)

    @override_settings(MULTI_INSTITUTION_ENABLED=False)
    def test_user_edit_self_edit_allowed_without_institution_context(self):
        """Phase 1 never sets request.institution; self-edit must not 404."""
        self.client.force_login(self.staff_a)
        url = reverse('user-edit', kwargs={'pk': self.staff_a.pk})
        self.assertEqual(self.client.get(url).status_code, 200)


@STATIC_OVERRIDE
class TerminateSessionTest(UserSecurityBase):
    """
    T3 (ADV-06, EDGE-04): "Terminate session" used to flip
    UserSession.is_active only, leaving the Django session authenticated.
    It must now delete the real session so its cookie stops working.
    """

    def setUp(self):
        super().setUp()
        self.client.force_login(self.staff_a)
        self.other_client = Client()
        self.other_client.force_login(self.staff_a)
        self.other_session = self._track(self.other_client, self.staff_a)

    def _track(self, client, user):
        return UserSession.objects.create(
            user=user,
            session_key=client.session.session_key,
            ip_address='127.0.0.1',
            user_agent='test-agent',
            device_summary='Test device',
            added_by=user,
            last_edit_by=user,
        )

    def _is_logged_in(self, client):
        response = client.get(reverse('user-activity'))
        if response.status_code == 200:
            return True
        self.assertRedirects(
            response,
            f"{reverse('user-login')}?next={reverse('user-activity')}",
            fetch_redirect_response=False,
        )
        return False

    def test_terminate_session_logs_out_the_other_session(self):
        self.assertTrue(self._is_logged_in(self.other_client))
        response = self.client.post(
            reverse('terminate-session', kwargs={'session_id': self.other_session.pk})
        )
        self.assertEqual(response.status_code, 302)
        self.other_session.refresh_from_db()
        self.assertFalse(self.other_session.is_active)
        self.assertFalse(self._is_logged_in(self.other_client))
        self.assertTrue(self._is_logged_in(self.client))

    def test_terminate_all_sessions_logs_out_others_but_keeps_current(self):
        current = self._track(self.client, self.staff_a)
        response = self.client.post(reverse('terminate-all-sessions'))
        self.assertEqual(response.status_code, 302)
        self.other_session.refresh_from_db()
        current.refresh_from_db()
        self.assertFalse(self.other_session.is_active)
        self.assertTrue(current.is_active)
        self.assertFalse(self._is_logged_in(self.other_client))
        self.assertTrue(self._is_logged_in(self.client))

    def test_terminate_current_session_is_refused(self):
        current = self._track(self.client, self.staff_a)
        response = self.client.post(
            reverse('terminate-session', kwargs={'session_id': current.pk})
        )
        self.assertEqual(response.status_code, 302)
        current.refresh_from_db()
        self.assertTrue(current.is_active)
        self.assertTrue(self._is_logged_in(self.client))

    def test_cannot_terminate_another_users_session(self):
        intruder = Client()
        intruder.force_login(self.staff_b)
        response = intruder.post(
            reverse('terminate-session', kwargs={'session_id': self.other_session.pk})
        )
        self.assertEqual(response.status_code, 404)
        self.other_session.refresh_from_db()
        self.assertTrue(self.other_session.is_active)
        self.assertTrue(self._is_logged_in(self.other_client))

    def test_session_can_be_terminated_after_it_changed_the_password(self):
        """A password change rotates the session key; the row must follow it."""
        response = self.other_client.post(reverse('user-change-password'), {
            'old_password': 'StaffPass123!',
            'new_password1': 'NewSecurePass456!',
            'new_password2': 'NewSecurePass456!',
        })
        self.assertEqual(response.status_code, 302)
        self.assertTrue(self._is_logged_in(self.other_client))

        # The password change logged this client out, so sign in again.
        self.staff_a.refresh_from_db()
        self.client.force_login(self.staff_a)
        self.client.post(
            reverse('terminate-session', kwargs={'session_id': self.other_session.pk})
        )
        self.assertFalse(self._is_logged_in(self.other_client))

    def test_session_without_key_is_deactivated(self):
        self.other_session.session_key = ''
        self.other_session.save(update_fields=['session_key'])
        response = self.client.post(
            reverse('terminate-session', kwargs={'session_id': self.other_session.pk})
        )
        self.assertEqual(response.status_code, 302)
        self.other_session.refresh_from_db()
        self.assertFalse(self.other_session.is_active)


@override_settings(SESSION_ENGINE='django.contrib.sessions.backends.cache')
class TerminateSessionCacheEngineTest(TerminateSessionTest):
    """Same behaviour on the production engine with Redis (REDIS_URL set)."""


@STATIC_OVERRIDE
@skipIf(settings.REDIS_URL, 'With Redis the workers share one session cache')
class SessionEndedByAnotherWorkerTest(UserSecurityBase):
    """
    Without Redis each worker has its own LocMemCache. A session deleted by
    one worker must not live on in another worker's cache.
    """

    def test_deleted_session_is_refused_by_a_worker_that_already_used_it(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.client.force_login(self.staff_a)
        url = reverse('user-activity')
        self.assertEqual(self.client.get(url).status_code, 200)

        # Another worker can delete the shared row, but not this process's cache.
        deleted, _ = Session.objects.filter(
            session_key=self.client.session.session_key
        ).delete()
        self.assertEqual(deleted, 1)

        self.assertRedirects(
            self.client.get(url),
            f"{reverse('user-login')}?next={url}",
            fetch_redirect_response=False,
        )


@STATIC_OVERRIDE
class ClientIpAuditTest(UserSecurityBase):
    """T4 (ADV-10, ADV-11, EDGE-06, EDGE-07): audit rows and rate limits use
    an IP the client cannot choose, and logging makes no outbound request."""

    def setUp(self):
        super().setUp()
        # Counters live in the process-wide cache, so clear them both ways.
        cache.clear()
        self.addCleanup(cache.clear)
        # Pin the rate-limit window so it cannot roll over in mid-test.
        window = patch('django_ratelimit.core._get_window', return_value=0)
        window.start()
        self.addCleanup(window.stop)

    def _login(self, password='StaffPass123!', **extra):
        return self.client.post(
            reverse('user-login'),
            {'username': 'staff_a', 'password': password}, **extra,
        )

    def _logged_ips(self, status):
        return list(UserActivityLog.objects.filter(login_status=status)
                    .values_list('ip_address', flat=True))

    def test_forged_forwarded_for_is_not_recorded(self):
        meta = {'REMOTE_ADDR': '203.0.113.9', 'HTTP_X_FORWARDED_FOR': '6.6.6.6'}
        self.assertEqual(self._login(password='wrong', **meta).status_code, 200)
        self.assertRedirects(self._login(**meta), reverse('home'),
                             fetch_redirect_response=False)

        self.assertEqual(self._logged_ips(UserActivityLog.LOGIN_FAILED), ['203.0.113.9'])
        self.assertEqual(self._logged_ips(UserActivityLog.LOGIN_SUCCESS), ['203.0.113.9'])
        self.assertEqual(UserSession.objects.get(user=self.staff_a).ip_address, '203.0.113.9')

    def test_logout_writes_exactly_one_audit_row(self):
        self._login()
        self.client.post(reverse('user-logout'))
        self.assertEqual(
            UserActivityLog.objects.filter(user=self.staff_a, login_status=UserActivityLog.LOGOUT).count(), 1)

    @override_settings(RATELIMIT_ENABLE=True)
    def test_login_and_logout_work_without_any_client_address(self):
        """Unix socket with no trusted header: REMOTE_ADDR is empty."""
        self.assertRedirects(self._login(REMOTE_ADDR=''), reverse('home'),
                             fetch_redirect_response=False)
        response = self.client.post(reverse('user-logout'), REMOTE_ADDR='')
        self.assertRedirects(response, reverse('user-login'), fetch_redirect_response=False)

        self.assertEqual(self._logged_ips(UserActivityLog.LOGIN_SUCCESS), ['0.0.0.0'])
        logout_ips = self._logged_ips(UserActivityLog.LOGOUT)
        self.assertTrue(logout_ips)
        self.assertEqual(set(logout_ips), {'0.0.0.0'})

    def test_login_and_logout_make_no_outbound_request(self):
        # A public address: the old lookup skipped private ones.
        meta = {'REMOTE_ADDR': '8.8.8.8'}
        with patch('socket.getaddrinfo', side_effect=OSError('blocked')) as resolve, \
                patch('socket.socket.connect', side_effect=OSError('blocked')) as connect:
            self._login(password='wrong', **meta)
            self._login(**meta)
            self.client.post(reverse('user-logout'), **meta)
        resolve.assert_not_called()
        connect.assert_not_called()
        for status in (UserActivityLog.LOGIN_FAILED, UserActivityLog.LOGIN_SUCCESS,
                       UserActivityLog.LOGOUT):
            self.assertTrue(self._logged_ips(status), status)

    @override_settings(RATELIMIT_ENABLE=True, CLIENT_IP_META_KEY='HTTP_X_REAL_IP')
    def test_login_limit_is_per_client_behind_a_proxy(self):
        """All requests share the proxy's REMOTE_ADDR; only X-Real-IP differs."""
        def attempt(username, ip):
            return self.client.post(
                reverse('user-login'), {'username': username, 'password': 'StaffPass123!'},
                REMOTE_ADDR='10.0.0.1', HTTP_X_REAL_IP=ip,
            )

        # Distinct usernames keep the per-username limit out of the way.
        statuses = [attempt(f'nobody{n}', '198.51.100.7').status_code for n in range(4)]
        self.assertEqual(statuses, [200, 200, 200, 429])
        self.assertRedirects(attempt('staff_a', '198.51.100.8'), reverse('home'),
                             fetch_redirect_response=False)

    @override_settings(RATELIMIT_ENABLE=True)
    def test_forged_header_does_not_evade_login_limit(self):
        statuses = [
            self.client.post(
                reverse('user-login'), {'username': f'nobody{n}', 'password': 'x'},
                REMOTE_ADDR='203.0.113.9', HTTP_X_FORWARDED_FOR=f'6.6.6.{n}',
                HTTP_X_REAL_IP=f'6.6.6.{n}',
            ).status_code
            for n in range(4)
        ]
        self.assertEqual(statuses, [200, 200, 200, 429])
