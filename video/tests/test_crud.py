"""
CRUD operation tests for the video app.

Covers: Video manager (list), add (GET), view (detail), edit, delete.
Note: Actual file upload tests are skipped because validate_video_file
      requires real MIME type inspection. The focus here is on view
      access control, GET rendering, and DELETE mechanics.

Lives under video/tests/ (not a top-level video/tests.py) because a
top-level tests.py collides with this tests/ package and breaks
`manage.py test` discovery for the whole project. Do not reintroduce
a top-level video/tests.py.
"""

import json
from datetime import timedelta
from django.test import TestCase, Client, override_settings
from django.urls import reverse
from django.utils import timezone
from django.contrib.auth import get_user_model

from institution.models import Institution
from patients.models import Patient
from video.models import Video

User = get_user_model()

STATIC_OVERRIDE = override_settings(
    STORAGES={
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    }
)


# ---------------------------------------------------------------------------
# Shared setUp base
# ---------------------------------------------------------------------------

class VideoTestBase(TestCase):
    """Shared setup for all video CRUD tests."""

    PASSWORD = 'SecurePass123!'

    def _select_institution(self):
        # A superuser must pick an institution before the middleware lets
        # requests through.
        session = self.client.session
        session['active_institution_id'] = self.institution.id
        session.save()

    def setUp(self):
        self.client = Client()

        self.institution = Institution.objects.create(
            name='Test Hospital', slug='test-hospital',
        )
        self.superuser = User.objects.create_superuser(
            username='admin',
            password=self.PASSWORD,
            email='admin@test.com',
        )
        self.staff_user = User.objects.create_user(
            username='staff',
            password=self.PASSWORD,
            email='staff@test.com',
            is_staff=True,
            institution=self.institution,
        )
        self.other_staff = User.objects.create_user(
            username='other_staff',
            password='OtherPass123!',
            email='other@test.com',
            is_staff=True,
            institution=self.institution,
        )

        self.patient = Patient.objects.create(
            bht='BHT-VID-001',
            baby_name='Video Baby',
            mother_name='Video Mother',
            gender='Male',
            dob_tob=timezone.now() - timedelta(days=30),
            mo_delivery='Normal vaginal delivery (NVD)',
            pog_wks=38,
            pog_days=0,
            birth_weight=3000,
            ofc=34,
            tp_mobile='0771234567',
            added_by=self.staff_user,
            institution=self.institution,
        )

        # Create a Video record directly (bypass file validation for unit tests)
        self.video = Video(
            title='Test Video 001',
            patient=self.patient,
            recorded_on=timezone.now() - timedelta(days=1),
            added_by=self.staff_user,
        )
        self.video.video_file.name = 'videos/test_video_001.mp4'
        self.video.save()


# ---------------------------------------------------------------------------
# 1. Video List (manager)
# ---------------------------------------------------------------------------

@STATIC_OVERRIDE
class VideoManagerViewTest(VideoTestBase):
    """Test video manager (list) view."""

    def test_manager_returns_200_for_staff(self):
        self.client.force_login(self.staff_user)
        response = self.client.get(reverse('video:manager'))
        self.assertEqual(response.status_code, 200)

    def test_manager_redirects_unauthenticated(self):
        response = self.client.get(reverse('video:manager'))
        self.assertEqual(response.status_code, 302)
        self.assertIn('login', response.url)

    def test_manager_by_patient_returns_200(self):
        self.client.force_login(self.staff_user)
        url = reverse('video:manager-by-patient', kwargs={'patient_id': self.patient.pk})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)


# ---------------------------------------------------------------------------
# 2. Video Add (GET only — POST requires real file)
# ---------------------------------------------------------------------------

@STATIC_OVERRIDE
class VideoAddViewTest(VideoTestBase):
    """Test video add view."""

    def test_add_get_returns_200(self):
        self.client.force_login(self.staff_user)
        url = reverse('video:add', kwargs={'patient_id': self.patient.pk})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)

    def test_add_get_with_invalid_patient_redirects(self):
        # @handle_view_errors catches Http404 and redirects rather than propagating 404
        self.client.force_login(self.staff_user)
        url = reverse('video:add', kwargs={'patient_id': 99999})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 302)

    def test_add_redirects_unauthenticated(self):
        url = reverse('video:add', kwargs={'patient_id': self.patient.pk})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 302)
        self.assertIn('login', response.url)


# ---------------------------------------------------------------------------
# 3. Video Detail View
# ---------------------------------------------------------------------------

@STATIC_OVERRIDE
class VideoDetailViewTest(VideoTestBase):
    """Test video detail (view) operation."""

    def test_view_returns_200_for_owner(self):
        self.client.force_login(self.staff_user)
        url = reverse('video:view', kwargs={'video_id': self.video.pk})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)

    def test_view_returns_200_for_superuser(self):
        self.client.force_login(self.superuser)
        self._select_institution()
        url = reverse('video:view', kwargs={'video_id': self.video.pk})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)

    def test_view_nonexistent_video_returns_404(self):
        self.client.force_login(self.staff_user)
        url = reverse('video:view', kwargs={'video_id': 99999})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 404)

    def test_view_redirects_unauthenticated(self):
        url = reverse('video:view', kwargs={'video_id': self.video.pk})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 302)
        self.assertIn('login', response.url)

    def test_other_staff_can_view_video(self):
        self.client.force_login(self.other_staff)
        url = reverse('video:view', kwargs={'video_id': self.video.pk})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)

    def test_colleague_without_staff_flag_can_view_video(self):
        """F-004: the institution decides, not is_staff or who uploaded it."""
        non_owner = User.objects.create_user(
            username='non_owner',
            password=self.PASSWORD,
            email='nonowner@test.com',
            institution=self.institution,
        )
        self.client.force_login(non_owner)
        url = reverse('video:view', kwargs={'video_id': self.video.pk})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)

        other = User.objects.create_user(
            username='elsewhere', password=self.PASSWORD, email='elsewhere@test.com',
            institution=type(self.institution).objects.create(name='Elsewhere', slug='elsewhere'),
        )
        self.client.force_login(other)
        self.assertEqual(self.client.get(url).status_code, 404)


# ---------------------------------------------------------------------------
# 4. Video Edit View
# ---------------------------------------------------------------------------

@STATIC_OVERRIDE
class VideoEditViewTest(VideoTestBase):
    """Test video edit operation."""

    def test_edit_get_returns_200_for_owner(self):
        self.client.force_login(self.staff_user)
        url = reverse('video:edit', kwargs={'video_id': self.video.pk})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)

    def test_edit_get_for_superuser_returns_200(self):
        self.client.force_login(self.superuser)
        self._select_institution()
        url = reverse('video:edit', kwargs={'video_id': self.video.pk})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)

    def test_other_staff_cannot_edit_video(self):
        """video_edit blocks any non-superuser, non-owner user, staff included."""
        self.client.force_login(self.other_staff)
        url = reverse('video:edit', kwargs={'video_id': self.video.pk})
        response = self.client.get(url)
        # Permission check: `not is_superuser and added_by != user` blocks this user.
        self.assertEqual(response.status_code, 302)

    def test_non_owner_non_staff_cannot_edit_video(self):
        """Non-staff user who did not upload the video is blocked from editing."""
        non_owner = User.objects.create_user(
            username='non_owner_edit',
            password=self.PASSWORD,
            email='nonowner_edit@test.com',
            institution=self.institution,
        )
        self.client.force_login(non_owner)
        url = reverse('video:edit', kwargs={'video_id': self.video.pk})
        response = self.client.get(url)
        # Permission check: `not is_superuser and added_by != user` blocks this user.
        self.assertEqual(response.status_code, 302)

    def test_edit_post_redirects(self):
        # Video edit POST without a file clears the FileField (FileInput behaviour),
        # which causes the view to redirect (either to view on success, or to manager
        # via @handle_view_errors). Either way a redirect is expected.
        self.client.force_login(self.staff_user)
        url = reverse('video:edit', kwargs={'video_id': self.video.pk})
        response = self.client.post(url, {
            'title': 'Updated Title 001',
            'recorded_on': (timezone.now() - timedelta(days=2)).strftime('%Y-%m-%d %H:%M:%S'),
        })
        self.assertEqual(response.status_code, 302)
        self.video.refresh_from_db()
        self.assertEqual(self.video.title, 'Updated Title 001')
        self.assertTrue(self.video.video_file.name)  # file reference preserved

    def test_edit_nonexistent_video_redirects(self):
        # @handle_view_errors catches Http404 and redirects rather than propagating 404
        self.client.force_login(self.staff_user)
        url = reverse('video:edit', kwargs={'video_id': 99999})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 302)

    def test_edit_redirects_unauthenticated(self):
        url = reverse('video:edit', kwargs={'video_id': self.video.pk})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 302)
        self.assertIn('login', response.url)


# ---------------------------------------------------------------------------
# 5. Video Delete View
# ---------------------------------------------------------------------------

@STATIC_OVERRIDE
class VideoDeleteViewTest(VideoTestBase):
    """Test video delete operation (DELETE + JSON password)."""

    def _delete_request(self, video_id, password, user):
        self.client.force_login(user)
        if user.is_superuser:
            self._select_institution()
        url = reverse('video:delete', kwargs={'video_id': video_id})
        return self.client.delete(
            url,
            data=json.dumps({'password': password}),
            content_type='application/json',
        )

    def test_superuser_can_delete_video(self):
        response = self._delete_request(self.video.pk, self.PASSWORD, self.superuser)
        data = json.loads(response.content)
        self.assertTrue(data.get('success'), msg=data)
        self.assertFalse(Video.objects.filter(pk=self.video.pk).exists())

    def test_owner_can_delete_own_video(self):
        response = self._delete_request(self.video.pk, self.PASSWORD, self.staff_user)
        data = json.loads(response.content)
        self.assertTrue(data.get('success'), msg=data)
        self.assertFalse(Video.objects.filter(pk=self.video.pk).exists())

    def test_file_removed_only_after_row_delete_commits(self):
        from unittest import mock
        from django.core.files.storage import FileSystemStorage
        with mock.patch.object(FileSystemStorage, 'delete') as storage_delete:
            with self.captureOnCommitCallbacks(execute=False) as callbacks:
                response = self._delete_request(self.video.pk, self.PASSWORD, self.staff_user)
            self.assertTrue(json.loads(response.content).get('success'))
            self.assertFalse(Video.objects.filter(pk=self.video.pk).exists())
            storage_delete.assert_not_called()  # nothing removed before commit
            for callback in callbacks:
                callback()
            storage_delete.assert_any_call('videos/test_video_001.mp4')

    def test_file_kept_when_row_delete_fails(self):
        from unittest import mock
        from django.core.files.storage import FileSystemStorage
        with mock.patch.object(FileSystemStorage, 'delete') as storage_delete, \
                mock.patch.object(Video, 'delete', side_effect=RuntimeError('db down')):
            with self.captureOnCommitCallbacks(execute=True):
                response = self._delete_request(self.video.pk, self.PASSWORD, self.staff_user)
            self.assertEqual(response.status_code, 500)
            storage_delete.assert_not_called()
        self.assertTrue(Video.objects.filter(pk=self.video.pk).exists())

    def test_non_owner_cannot_delete(self):
        response = self._delete_request(self.video.pk, 'OtherPass123!', self.other_staff)
        self.assertEqual(response.status_code, 403)
        self.assertTrue(Video.objects.filter(pk=self.video.pk).exists())

    def test_video_used_by_gma_cannot_be_deleted(self):
        from patients.models import GMAssessment
        assessment = GMAssessment.objects.create(
            patient=self.patient, video_file=self.video,
            date_of_assessment=timezone.now(), added_by=self.staff_user, diagnosis_conclusion='NORMAL',
        )
        response = self._delete_request(self.video.pk, self.PASSWORD, self.staff_user)
        self.assertEqual(response.status_code, 400)
        self.assertIn('assessment', json.loads(response.content)['message'].lower())
        self.assertTrue(Video.objects.filter(pk=self.video.pk).exists())
        self.assertTrue(GMAssessment.objects.filter(pk=assessment.pk).exists())

    def test_wrong_password_is_rejected(self):
        self.client.force_login(self.superuser)
        self._select_institution()
        url = reverse('video:delete', kwargs={'video_id': self.video.pk})
        response = self.client.delete(
            url,
            data=json.dumps({'password': 'WrongPassword!'}),
            content_type='application/json',
        )
        self.assertEqual(response.status_code, 401)
        self.assertTrue(Video.objects.filter(pk=self.video.pk).exists())

    def test_missing_password_returns_400(self):
        self.client.force_login(self.superuser)
        self._select_institution()
        url = reverse('video:delete', kwargs={'video_id': self.video.pk})
        response = self.client.delete(
            url,
            data=json.dumps({}),
            content_type='application/json',
        )
        self.assertEqual(response.status_code, 400)

    def test_delete_nonexistent_video_returns_error(self):
        # get_object_or_404 raises Http404 which is now explicitly caught
        # inside video_delete and returned as 404 JSON.
        self.client.force_login(self.superuser)
        self._select_institution()
        url = reverse('video:delete', kwargs={'video_id': 99999})
        response = self.client.delete(
            url,
            data=json.dumps({'password': self.PASSWORD}),
            content_type='application/json',
        )
        self.assertEqual(response.status_code, 404)
        data = json.loads(response.content)
        self.assertFalse(data.get('success'))

    def test_delete_requires_authentication(self):
        url = reverse('video:delete', kwargs={'video_id': self.video.pk})
        response = self.client.delete(
            url,
            data=json.dumps({'password': self.PASSWORD}),
            content_type='application/json',
        )
        self.assertEqual(response.status_code, 302)
