"""
Story 1.5 — Institution-aware file storage tests.
Tests for path callables and protected media view isolation.
"""
import os
import shutil
import subprocess
import sys
import tempfile

from django.conf import settings
from django.core.signals import request_finished
from django.db import close_old_connections
from django.test import SimpleTestCase, TestCase, RequestFactory, override_settings
from django.contrib.auth import get_user_model
from django.utils import timezone

from institution.models import Institution
from institution.views import protected_media_view
from patients.models import Attachment, Patient
from ndas.custom_codes.validators import (
    get_institution_video_path,
    get_institution_attachment_path,
)
from ndas.custom_codes.choice import UserType, SubscriptionStatus
from video.models import Video

User = get_user_model()


def make_patient(baby_name, institution, bht=None):
    """Helper: create a Patient with all required fields."""
    return Patient.objects.create(
        bht=bht,
        baby_name=baby_name,
        mother_name='Test Mother',
        dob_tob=timezone.now(),
        gender='Male',
        pog_wks=38,
        pog_days=2,
        birth_weight=3000,
        ofc=33,
        mo_delivery='Normal vaginal delivery (NVD)',
        tp_mobile='0711234567',
        institution=institution,
    )


class InstitutionFilePathTest(TestCase):
    """Tests for institution-aware upload_to callables."""

    def setUp(self):
        self.institution_a = Institution.objects.create(
            name='Hospital A',
            slug='hospital-a',
            subscription_status=SubscriptionStatus.ACTIVE,
        )
        self.patient_a = make_patient('Baby A', self.institution_a, bht='FS001')
        self.patient_no_institution = make_patient('Baby No Inst', None, bht='FS002')

    def test_get_institution_video_path_uses_slug(self):
        """AC #1: Video path contains institution slug."""
        class FakeVideo:
            patient = self.patient_a
            patient_id = self.patient_a.pk

        result = get_institution_video_path(FakeVideo(), 'my_video.mp4')
        self.assertTrue(result.startswith('hospital-a/videos/'))
        self.assertIn('my_video.mp4', result)

    def test_get_institution_attachment_path_uses_slug(self):
        """AC #2: Attachment path contains institution slug."""
        class FakeAttachment:
            patient = self.patient_a
            patient_id = self.patient_a.pk

        result = get_institution_attachment_path(FakeAttachment(), 'report.pdf')
        self.assertTrue(result.startswith('hospital-a/attachments/'))
        self.assertIn('report.pdf', result)

    def test_video_path_fallback_when_no_institution(self):
        """Fallback to 'pending' when institution is None."""
        class FakeVideo:
            patient = self.patient_no_institution
            patient_id = self.patient_no_institution.pk

        result = get_institution_video_path(FakeVideo(), 'test.mp4')
        self.assertTrue(result.startswith('pending/videos/'))

    def test_attachment_path_fallback_when_no_institution(self):
        """Fallback to 'pending' when institution is None."""
        class FakeAttachment:
            patient = self.patient_no_institution
            patient_id = self.patient_no_institution.pk

        result = get_institution_attachment_path(FakeAttachment(), 'test.pdf')
        self.assertTrue(result.startswith('pending/attachments/'))

    def test_video_path_fallback_when_no_patient(self):
        """Fallback to 'pending' when patient_id is falsy."""
        class FakeVideo:
            patient = None
            patient_id = None

        result = get_institution_video_path(FakeVideo(), 'test.mp4')
        self.assertTrue(result.startswith('pending/videos/'))

    def test_path_sanitizes_filename(self):
        """Path callable sanitizes dangerous filenames (path traversal)."""
        class FakeVideo:
            patient = self.patient_a
            patient_id = self.patient_a.pk

        result = get_institution_video_path(FakeVideo(), '../../etc/passwd')
        self.assertNotIn('../', result)
        self.assertNotIn('etc/passwd', result)


@override_settings(MULTI_INSTITUTION_ENABLED=True)
class ProtectedMediaViewTest(TestCase):
    """Tests for protected_media_view institution isolation."""

    def setUp(self):
        self.factory = RequestFactory()
        self.institution_a = Institution.objects.create(
            name='Hospital A',
            slug='hospital-a',
            subscription_status=SubscriptionStatus.ACTIVE,
        )
        self.institution_b = Institution.objects.create(
            name='Hospital B',
            slug='hospital-b',
            subscription_status=SubscriptionStatus.ACTIVE,
        )
        self.clinician_a = User.objects.create_user(
            username='clinician_a_fs',
            password='testpass123',
            first_name='A',
            last_name='Clinician',
            mobile_primary='0771230011',
            user_type=UserType.USER,
            institution=self.institution_a,
        )
        self.superadmin = User.objects.create_user(
            username='superadmin_fs',
            password='testpass123',
            first_name='Super',
            last_name='Admin',
            mobile_primary='0771230012',
            user_type=UserType.SUPERADMIN,
            is_superuser=True,
        )

    def _make_media_request(self, path, user, institution):
        """Helper: create a media request with institution context."""
        request = self.factory.get(f'/media/{path}')
        request.user = user
        request.institution = institution
        return request

    def test_clinician_blocked_from_other_institution_file(self):
        """AC #3: Clinician from Institution A cannot access Institution B files."""
        request = self._make_media_request(
            'hospital-b/videos/secret.mp4',
            self.clinician_a,
            self.institution_a,
        )
        response = protected_media_view(request, path='hospital-b/videos/secret.mp4')
        self.assertEqual(response.status_code, 403)

    def test_clinician_allowed_own_institution_path(self):
        """Clinician from Institution A can access Institution A's path structure.

        The view passes the institution check and tries to open the file.
        Since no actual file exists in the test environment, Http404 is expected —
        that is NOT a 403 and confirms the access check passed.
        """
        from django.http import Http404

        request = self._make_media_request(
            'hospital-a/videos/my_video.mp4',
            self.clinician_a,
            self.institution_a,
        )
        try:
            response = protected_media_view(request, path='hospital-a/videos/my_video.mp4')
            # If a response is returned, it must not be 403
            self.assertNotEqual(response.status_code, 403)
        except Http404:
            # Http404 means the file doesn't exist on disk — access check PASSED
            pass

    def test_superadmin_can_access_any_institution_file(self):
        """AC #3 complement: SUPERADMIN can access any institution's media path."""
        from django.http import Http404

        request = self._make_media_request(
            'hospital-b/videos/secret.mp4',
            self.superadmin,
            None,  # SUPERADMIN has no single institution context
        )
        try:
            response = protected_media_view(request, path='hospital-b/videos/secret.mp4')
            # If response is returned, it must not be 403
            self.assertNotEqual(response.status_code, 403)
        except Http404:
            # Http404 means file doesn't exist on disk — access check PASSED for SUPERADMIN
            pass

    def test_clinician_blocked_from_other_institution_logo(self):
        """Clinician from Institution A cannot access Institution B's logo path."""
        request = self._make_media_request(
            'hospital-b/logo/logo.png',
            self.clinician_a,
            self.institution_a,
        )
        response = protected_media_view(request, path='hospital-b/logo/logo.png')
        self.assertEqual(response.status_code, 403)

    def test_clinician_allowed_own_institution_logo_path(self):
        """Clinician from Institution A can access Institution A's own logo path structure."""
        from django.http import Http404

        request = self._make_media_request(
            'hospital-a/logo/logo.png',
            self.clinician_a,
            self.institution_a,
        )
        try:
            response = protected_media_view(request, path='hospital-a/logo/logo.png')
            self.assertNotEqual(response.status_code, 403)
        except Http404:
            # File doesn't exist on disk — access check PASSED
            pass

    def test_superadmin_can_access_any_institution_logo(self):
        """SUPERADMIN can access any institution's logo path."""
        from django.http import Http404

        request = self._make_media_request(
            'hospital-b/logo/logo.png',
            self.superadmin,
            None,
        )
        try:
            response = protected_media_view(request, path='hospital-b/logo/logo.png')
            self.assertNotEqual(response.status_code, 403)
        except Http404:
            # File doesn't exist on disk — access check PASSED for SUPERADMIN
            pass

    def test_clinician_allowed_own_logo_when_request_institution_unset(self):
        """Regression: InstitutionContextMiddleware exempts '/media/' from context
        resolution, so real media requests never get request.institution set by the
        middleware. The view must fall back to request.user.institution instead of
        treating an unset request.institution as "no institution" (which would 403
        every clinician out of their own institution's logo/video/attachment files).
        """
        from django.http import Http404

        request = self.factory.get('/media/hospital-a/logo/logo.png')
        request.user = self.clinician_a
        # Deliberately NOT setting request.institution — matches real middleware behavior.
        try:
            response = protected_media_view(request, path='hospital-a/logo/logo.png')
            self.assertNotEqual(response.status_code, 403)
        except Http404:
            # File doesn't exist on disk — access check PASSED
            pass

    def test_clinician_blocked_from_other_institution_logo_when_request_institution_unset(self):
        """Regression companion: the fallback must still enforce isolation."""
        request = self.factory.get('/media/hospital-b/logo/logo.png')
        request.user = self.clinician_a
        response = protected_media_view(request, path='hospital-b/logo/logo.png')
        self.assertEqual(response.status_code, 403)

    def test_non_institution_path_not_blocked(self):
        """Non-partitioned paths (e.g. institution_logos/) are not blocked by institution check."""
        from django.http import Http404

        request = self._make_media_request(
            'institution_logos/logo.png',
            self.clinician_a,
            self.institution_a,
        )
        try:
            response = protected_media_view(request, path='institution_logos/logo.png')
            # Not a {slug}/videos/ or {slug}/attachments/ path — no institution check
            self.assertNotEqual(response.status_code, 403)
        except Http404:
            # File doesn't exist on disk — access check was not triggered (correct)
            pass


@override_settings(MULTI_INSTITUTION_ENABLED=True, DEBUG=False, MEDIA_SERVE_MODE='x-accel')
class ProtectedMediaViewXAccelModeTest(TestCase):
    """
    Regression test for the NDAS-01 fix: with MEDIA_SERVE_MODE='x-accel',
    Nginx must never serve /media/ from disk directly, since that bypasses
    institution isolation entirely. protected_media_view must instead
    perform the same authorization check and then hand serving off to
    Nginx via X-Accel-Redirect, rather than skipping the check.
    """

    def setUp(self):
        self.factory = RequestFactory()
        self.institution_a = Institution.objects.create(
            name='Hospital A',
            slug='hospital-a',
            subscription_status=SubscriptionStatus.ACTIVE,
        )
        self.institution_b = Institution.objects.create(
            name='Hospital B',
            slug='hospital-b',
            subscription_status=SubscriptionStatus.ACTIVE,
        )
        self.clinician_a = User.objects.create_user(
            username='clinician_a_prod',
            password='testpass123',
            first_name='A',
            last_name='Clinician',
            mobile_primary='0771230021',
            user_type=UserType.USER,
            institution=self.institution_a,
        )

    def _make_media_request(self, path, user, institution):
        request = self.factory.get(f'/media/{path}')
        request.user = user
        request.institution = institution
        return request

    def test_authorized_request_gets_x_accel_redirect_not_raw_bytes(self):
        """A clinician's own-institution file is authorized, then delegated to
        Nginx via X-Accel-Redirect — Django never reads the file from disk."""
        request = self._make_media_request(
            'hospital-a/videos/assessment.mp4',
            self.clinician_a,
            self.institution_a,
        )
        response = protected_media_view(request, path='hospital-a/videos/assessment.mp4')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response['X-Accel-Redirect'],
            '/x-accel-media/hospital-a/videos/assessment.mp4',
        )

    def test_cross_institution_request_still_blocked_before_x_accel_redirect(self):
        """The authorization check must still run — and still 403 — before any
        X-Accel-Redirect is issued, even when Django isn't serving the bytes itself."""
        request = self._make_media_request(
            'hospital-b/videos/secret.mp4',
            self.clinician_a,
            self.institution_a,
        )
        response = protected_media_view(request, path='hospital-b/videos/secret.mp4')

        self.assertEqual(response.status_code, 403)
        self.assertNotIn('X-Accel-Redirect', response)


@override_settings(MULTI_INSTITUTION_ENABLED=True, RATELIMIT_ENABLE=False)
class MediaDenyByDefaultTest(TestCase):
    """
    ADV-01/ADV-02: /media/ serves only paths it can positively authorize.

    Goes through the test client, and every path below exists on disk, so a
    403 can only come from the authorization check and a 200 in 'django' mode
    means the bytes really were served.
    """

    FILES = (
        'hospital-a/videos/f.mp4',
        'hospital-b/videos/f.mp4',
        'hospital-b/attachments/f.pdf',
        'reports/temp/x.pdf',
        'reports/logos/2025/08/l.png',
        'exports/network/x.xlsx',
        'exports/institution/x.xlsx',
        'profile_pictures/2025/08/p.jpg',
        'developer_logos/2025/08/d.png',
        'tutorials/2025/08/t.png',
        'institution_logos/i.png',
        'tutorials/videos/secret.mp4',
        'pending/videos/a.mp4',
        'pending/videos/b.mp4',
        'pending/videos/none.mp4',
        'pending/videos/orphan.mp4',
        'pending/attachments/a.pdf',
        'pending/attachments/b.pdf',
        'videos/2025/a.mp4',
        'videos/2025/b.mp4',
        'x/keep.txt',
    )

    def setUp(self):
        media_root = tempfile.mkdtemp(prefix='ndas_media_access_')
        self.addCleanup(shutil.rmtree, media_root, ignore_errors=True)
        overrides = override_settings(MEDIA_ROOT=media_root)
        overrides.enable()
        self.addCleanup(overrides.disable)
        for name in self.FILES:
            full_path = os.path.join(media_root, *name.split('/'))
            os.makedirs(os.path.dirname(full_path), exist_ok=True)
            with open(full_path, 'wb') as f:
                f.write(b'content')

        self.institution_a, self.institution_b = (
            Institution.objects.create(
                name=f'Hospital {letter}',
                slug=f'hospital-{letter.lower()}',
                subscription_status=SubscriptionStatus.ACTIVE,
            )
            for letter in 'AB'
        )
        self.clinician_a = self._make_user('1', institution=self.institution_a)
        self.no_institution = self._make_user('2')
        self.deactivated = self._make_user('4', institution=Institution.objects.create(
            name='Hospital C', slug='hospital-c', is_active=False,
            subscription_status=SubscriptionStatus.ACTIVE,
        ))
        self.superadmin = self._make_user(
            '3', user_type=UserType.SUPERADMIN, is_superuser=True,
        )

        patient_a = make_patient('Baby A', self.institution_a, bht='MA001')
        patient_b = make_patient('Baby B', self.institution_b, bht='MA002')
        patient_none = make_patient('Baby None', None, bht='MA003')
        # bulk_create skips save(), which probes the real file.
        Video.objects.bulk_create([
            Video(patient=patient, title='V', video_file=name, recorded_on=timezone.now())
            for patient, name in (
                (patient_a, 'pending/videos/a.mp4'),
                (patient_a, 'videos/2025/a.mp4'),
                (patient_b, 'pending/videos/b.mp4'),
                (patient_b, 'videos/2025/b.mp4'),
                (patient_none, 'pending/videos/none.mp4'),
            )
        ])
        Attachment.objects.bulk_create([
            Attachment(patient=patient, title='A', attachment=name)
            for patient, name in (
                (patient_a, 'pending/attachments/a.pdf'),
                (patient_b, 'pending/attachments/b.pdf'),
            )
        ])

    def _make_user(self, suffix, **kwargs):
        return User.objects.create_user(
            username=f'media_user_{suffix}',
            password='testpass123',
            mobile_primary=f'077123004{suffix}',
            **{'user_type': UserType.USER, **kwargs},
        )

    def _assert_access(self, user, paths, allowed):
        """Check every path for `user`, in both serving modes."""
        self.client.force_login(user)
        for mode in ('django', 'x-accel'):
            for path in paths:
                with self.subTest(user=user.username, mode=mode, path=path), \
                        override_settings(MEDIA_SERVE_MODE=mode):
                    response = self.client.get(f'/media/{path}')
                    if not allowed:
                        self.assertEqual(response.status_code, 403)
                        self.assertNotIn('X-Accel-Redirect', response)
                    elif mode == 'django':
                        self.assertEqual(response.status_code, 200)
                        self.assertEqual(b''.join(response.streaming_content), b'content')
                    else:
                        self.assertEqual(response.status_code, 200)
                        self.assertEqual(response['X-Accel-Redirect'], f'/x-accel-media/{path}')

    def test_anonymous_is_redirected_to_login(self):
        for path in ('profile_pictures/2025/08/p.jpg', 'x/../hospital-b/videos/f.mp4'):
            with self.subTest(path=path):
                response = self.client.get(f'/media/{path}')
                self.assertEqual(response.status_code, 302)
                self.assertIn('login', response.url)

    def test_partitioned_files_follow_the_slug(self):
        """M1, M2."""
        self._assert_access(self.clinician_a, ['hospital-a/videos/f.mp4'], True)
        self._assert_access(self.clinician_a, ['hospital-b/videos/f.mp4'], False)
        self._assert_access(
            self.superadmin, ['hospital-a/videos/f.mp4', 'hospital-b/videos/f.mp4'], True,
        )

    def test_unsafe_paths_are_rejected(self):
        """M3: for every user, even where the resolved file is their own."""
        paths = [
            'x/../hospital-b/videos/f.mp4',
            'x/%2e%2e/hospital-b/videos/f.mp4',
            'x%2f%2e%2e%2fhospital-b%2fvideos%2ff.mp4',
            'profile_pictures/../hospital-b/videos/f.mp4',
            'hospital-a/videos/../../hospital-b/videos/f.mp4',
            'profile_pictures/..%5chospital-b%5cvideos%5cf.mp4',
            'hospital-b%5cvideos%5cf.mp4',
            'profile_pictures/%5c..%5creports/temp/x.pdf',
            'hospital-b/./videos/f.mp4',
            './hospital-b/videos/f.mp4',
            'hospital-b//videos/f.mp4',
            '/hospital-b/videos/f.mp4',
            'reports/logos/../temp/x.pdf',
            'profile_pictures/2025/08/p.jpg%00',
        ]
        for user in (self.clinician_a, self.superadmin):
            self._assert_access(user, paths, False)

    def test_near_miss_folder_is_rejected(self):
        """M4: Windows strips the trailing dot and opens 'videos'."""
        self._assert_access(
            self.clinician_a,
            [
                'hospital-b/videos./f.mp4',
                'hospital-b/videos%20/f.mp4',
                'hospital-b/VIDEOS/f.mp4',
                'hospital-b/ATTACH~1/f.pdf',
            ],
            False,
        )

    def test_generated_reports_are_rejected(self):
        """M5: for every user, superadmin included."""
        for user in (self.clinician_a, self.no_institution, self.superadmin):
            self._assert_access(
                user,
                [
                    'reports/temp/x.pdf',
                    'exports/network/x.xlsx',
                    'exports/institution/x.xlsx',
                    'x/keep.txt',
                ],
                False,
            )

    def test_shared_images_are_served(self):
        """M6."""
        for user in (self.clinician_a, self.superadmin):
            self._assert_access(
                user,
                [
                    'profile_pictures/2025/08/p.jpg',
                    'developer_logos/2025/08/d.png',
                    'tutorials/2025/08/t.png',
                    'institution_logos/i.png',
                    'reports/logos/2025/08/l.png',
                ],
                True,
            )

    def test_institution_named_like_a_shared_folder_stays_protected(self):
        self._assert_access(self.clinician_a, ['tutorials/videos/secret.mp4'], False)

    def test_pending_and_legacy_files_follow_their_record(self):
        """M7, M8."""
        own = ['pending/videos/a.mp4', 'pending/attachments/a.pdf', 'videos/2025/a.mp4']
        other = [
            'pending/videos/b.mp4', 'pending/attachments/b.pdf',
            'videos/2025/b.mp4', 'pending/videos/none.mp4',
        ]
        self._assert_access(self.clinician_a, own, True)
        self._assert_access(self.clinician_a, other, False)
        self._assert_access(self.superadmin, own + other, True)
        for user in (self.clinician_a, self.no_institution, self.superadmin):
            self._assert_access(user, ['pending/videos/orphan.mp4'], False)

    def test_users_without_an_active_institution_get_no_file(self):
        """T13 E3: 403 for every path, and the session survives."""
        for user in (self.no_institution, self.deactivated):
            self._assert_access(
                user,
                [
                    'hospital-a/videos/f.mp4', 'hospital-c/logo/l.png',
                    'pending/videos/a.mp4', 'pending/videos/none.mp4',
                    'pending/attachments/a.pdf', 'videos/2025/a.mp4',
                    'profile_pictures/2025/08/p.jpg', 'institution_logos/i.png',
                ],
                False,
            )
            self.assertEqual(self.client.session['_auth_user_id'], str(user.pk))

    @override_settings(MULTI_INSTITUTION_ENABLED=False)
    def test_phase1_media_access_is_unchanged(self):
        """T13 E5."""
        for user in (self.no_institution, self.deactivated):
            self._assert_access(user, ['profile_pictures/2025/08/p.jpg'], True)
        self._assert_access(
            self.no_institution, ['pending/videos/a.mp4', 'pending/videos/none.mp4'], True,
        )


@override_settings(MULTI_INSTITUTION_ENABLED=True, RATELIMIT_ENABLE=False, DEBUG=False)
class DjangoMediaServingTest(TestCase):
    """The default MEDIA_SERVE_MODE: Django sends the bytes, with single-range support."""

    CONTENT = b'0123456789'
    URL = '/media/hospital-a/videos/f.mp4'

    def setUp(self):
        self.media_root = tempfile.mkdtemp(prefix='ndas_media_range_')
        self.addCleanup(shutil.rmtree, self.media_root, ignore_errors=True)
        overrides = override_settings(MEDIA_ROOT=self.media_root)
        overrides.enable()
        self.addCleanup(overrides.disable)
        self._write('hospital-a/videos/f.mp4', self.CONTENT)
        self._write('hospital-b/videos/f.mp4', self.CONTENT)

        self.client.force_login(User.objects.create_user(
            username='range_user', password='testpass123', mobile_primary='0771230050',
            user_type=UserType.USER,
            institution=Institution.objects.create(
                name='Hospital A', slug='hospital-a',
                subscription_status=SubscriptionStatus.ACTIVE,
            ),
        ))

    def _write(self, name, content):
        full_path = os.path.join(self.media_root, *name.split('/'))
        os.makedirs(os.path.dirname(full_path), exist_ok=True)
        with open(full_path, 'wb') as f:
            f.write(content)

    def _assert_full(self, response):
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.getvalue(), self.CONTENT)
        self.assertEqual(response['Content-Length'], '10')
        self.assertEqual(response['Accept-Ranges'], 'bytes')
        self.assertNotIn('Content-Range', response)
        self.assertNotIn('X-Accel-Redirect', response)

    def test_full_file(self):
        """M1: with no mode configured by the test, the default sends the bytes."""
        response = self.client.get(self.URL)
        self._assert_full(response)
        self.assertEqual(response['Content-Type'], 'video/mp4')

    def test_file_larger_than_one_chunk(self):
        content = os.urandom(200_000)
        self._write('hospital-a/videos/big.mp4', content)
        url = '/media/hospital-a/videos/big.mp4'
        self.assertEqual(self.client.get(url).getvalue(), content)
        response = self.client.get(url, headers={'Range': 'bytes=1000-150000'})
        self.assertEqual(response.getvalue(), content[1000:150001])

    def test_single_ranges(self):
        """M2."""
        for header, body, content_range in (
            ('bytes=2-4', b'234', 'bytes 2-4/10'),
            ('bytes=2-', b'23456789', 'bytes 2-9/10'),
            ('bytes=-3', b'789', 'bytes 7-9/10'),
            ('bytes=0-0', b'0', 'bytes 0-0/10'),
            ('bytes=8-99', b'89', 'bytes 8-9/10'),
            ('bytes=-99', self.CONTENT, 'bytes 0-9/10'),
        ):
            with self.subTest(header=header):
                response = self.client.get(self.URL, headers={'Range': header})
                self.assertEqual(response.status_code, 206)
                self.assertEqual(response.getvalue(), body)
                self.assertEqual(response['Content-Range'], content_range)
                self.assertEqual(response['Content-Length'], str(len(body)))
                self.assertEqual(response['Accept-Ranges'], 'bytes')
                self.assertNotIn('ETag', response)

    def test_unsatisfiable_ranges(self):
        """M3."""
        for header in ('bytes=10-', 'bytes=50-60', 'bytes=-0'):
            with self.subTest(header=header):
                response = self.client.get(self.URL, headers={'Range': header})
                self.assertEqual(response.status_code, 416)
                self.assertEqual(response['Content-Range'], 'bytes */10')
                self.assertEqual(response.content, b'')

    def test_ignored_ranges_send_the_full_file(self):
        """M4."""
        for header in (
            'bytes=', 'bytes=-', 'bytes=a-b', 'bytes=4-2', 'items=0-1', 'garbage',
            'bytes=0-1,3-4', 'bytes=' + '9' * 5000 + '-',
        ):
            with self.subTest(header=header[:20]):
                self._assert_full(self.client.get(self.URL, headers={'Range': header}))
        self._assert_full(self.client.get(self.URL, headers={'Range': 'bytes=2-4', 'If-Range': '"x"'}))

    def _get_etag(self):
        response = self.client.get(self.URL)
        self._assert_full(response)
        self.assertEqual(response['Cache-Control'], 'private, no-cache')
        return response['ETag']

    def test_unchanged_file_is_not_sent_again(self):
        etag = self._get_etag()
        for method in (self.client.get, self.client.head):
            for extra in ({}, {'Range': 'bytes=2-4'}):
                with self.subTest(method=method.__name__, extra=extra):
                    response = method(self.URL, headers={'If-None-Match': etag, **extra})
                    self.assertEqual(response.status_code, 304)
                    self.assertEqual(response.content, b'')
                    self.assertEqual(response['ETag'], etag)
                    self.assertEqual(response['Cache-Control'], 'private, no-cache')

    def test_changed_file_is_sent_again(self):
        etag = self._get_etag()
        path = os.path.join(self.media_root, 'hospital-a', 'videos', 'f.mp4')
        os.utime(path, ns=(0, os.stat(path).st_mtime_ns + 10**9))
        self._assert_full(self.client.get(self.URL, headers={'If-None-Match': etag}))
        self._assert_full(self.client.get(self.URL, headers={'Range': 'bytes=2-4', 'If-Range': etag}))

    def test_if_range_with_the_current_etag_sends_the_range(self):
        etag = self._get_etag()
        response = self.client.get(self.URL, headers={'Range': 'bytes=2-4', 'If-Range': etag})
        self.assertEqual(response.status_code, 206)
        self.assertEqual(response.getvalue(), b'234')
        self.assertEqual(response['ETag'], etag)
        for value in (f'W/{etag}', 'Thu, 24 Dec 2026 00:00:00 GMT'):
            with self.subTest(if_range=value):
                self._assert_full(self.client.get(self.URL, headers={'Range': 'bytes=2-4', 'If-Range': value}))

    def test_if_unmodified_since(self):
        for date, status in (('Thu, 01 Jan 2099 00:00:00 GMT', 200), ('Thu, 01 Jan 1998 00:00:00 GMT', 412)):
            with self.subTest(date=date):
                response = self.client.get(self.URL, headers={'If-Unmodified-Since': date})
                response.getvalue()  # reads to the end, which closes the file
                self.assertEqual(response.status_code, status)

    @override_settings(MEDIA_SERVE_MODE='x-accel')
    def test_x_accel_files_are_checked_again_before_reuse(self):
        self.assertEqual(self.client.get(self.URL)['Cache-Control'], 'private, no-cache')
        self.assertNotIn('Cache-Control', self.client.get(self.URL, headers={'Range': 'bytes=0-'}))

    def test_other_institutions_file_is_not_revalidated(self):
        response = self.client.get('/media/hospital-b/videos/f.mp4', headers={'If-None-Match': '*'})
        self.assertEqual(response.status_code, 403)

    def test_head_sends_headers_only(self):
        response = self.client.head(self.URL)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Length'], '10')
        self.assertEqual(response['Accept-Ranges'], 'bytes')

    def test_empty_file(self):
        self._write('hospital-a/videos/empty.mp4', b'')
        response = self.client.get('/media/hospital-a/videos/empty.mp4')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.getvalue(), b'')
        self.assertEqual(response['Content-Length'], '0')

    def test_missing_file_and_folder_are_404(self):
        """M5."""
        os.makedirs(os.path.join(self.media_root, 'hospital-a', 'videos', 'folder'))
        for name in ('missing.mp4', 'folder'):
            with self.subTest(name=name):
                response = self.client.get(f'/media/hospital-a/videos/{name}')
                self.assertEqual(response.status_code, 404)
                self.assertNotIn(self.media_root, response.content.decode())

    def test_other_institutions_file_is_403_in_both_modes(self):
        """M6."""
        for mode in ('django', 'x-accel'):
            with self.subTest(mode=mode), override_settings(MEDIA_SERVE_MODE=mode):
                response = self.client.get(
                    '/media/hospital-b/videos/f.mp4', headers={'Range': 'bytes=2-4'},
                )
                self.assertEqual(response.status_code, 403)
                self.assertNotIn(self.CONTENT[2:5], response.content)
                self.assertNotIn('X-Accel-Redirect', response)

    def test_file_is_closed_even_if_nothing_was_read(self):
        response = self.client.get(self.URL)
        # close() ends the request, which would also close the test database.
        request_finished.disconnect(close_old_connections)
        self.addCleanup(request_finished.connect, close_old_connections)
        response.close()
        os.remove(os.path.join(self.media_root, 'hospital-a', 'videos', 'f.mp4'))  # fails on Windows if open


class MediaServeModeSettingTest(SimpleTestCase):
    """MEDIA_SERVE_MODE is checked when the settings load, in a fresh process."""

    def _load_settings(self, mode):
        return subprocess.run(
            [sys.executable, '-c', 'import ndas.settings as s; print("mode=" + s.MEDIA_SERVE_MODE)'],
            cwd=settings.BASE_DIR, env={**os.environ, 'MEDIA_SERVE_MODE': mode},
            capture_output=True, text=True, timeout=120,
        )

    def test_known_modes_load(self):
        for value, expected in (('django', 'django'), ('x-accel', 'x-accel'), (' X-Accel ', 'x-accel')):
            with self.subTest(value=value):
                result = self._load_settings(value)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(f'mode={expected}', result.stdout)

    def test_unknown_mode_refuses_to_start(self):
        for value in ('nginx', ''):
            with self.subTest(value=value):
                result = self._load_settings(value)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('ImproperlyConfigured', result.stderr)
                self.assertIn('MEDIA_SERVE_MODE', result.stderr)
