"""
patients/tests/test_bookmark_security.py

Regression tests for the bookmark_manager_user IDOR fix.
Part of spec-fix-auth-permission-bypasses.

Ensures a user cannot view another user's private bookmark list, while
still allowing the owning user and superusers to view it.

Also includes BookmarkEditSecurityTest, a regression test for the
bookmark_edit write-access IDOR fix. Part of
spec-fix-bookmark-edit-idor-and-patientlist-bug.

Also includes BookmarkViewRoutingTest, a regression test for bookmark_view
no longer assuming object_id always refers to a Patient — see the
"bookmark_view doesn't route by bookmark_type" entry in deferred-work.md.

BookmarkIndicatorTest and BookmarkVisibilityTest cover T5 in
CODE_REVIEW_FINDINGS.md: `owner` is the only ownership key, and only the owner
(or a superuser) may see a private bookmark.
"""
import json
from datetime import timedelta

from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import TestCase, Client, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.contrib.auth import get_user_model

from django.utils import timezone

from institution.models import Institution
from ndas.templatetags.delete_modal_tags import delete_modal_id as get_delete_modal_id
from patients.models import (
    Attachment,
    Bookmark,
    CDICRecord,
    DevelopmentalAssessment,
    GeneralPaediatricAssessment,
    GMAssessment,
    HINEAssessment,
    Patient,
)
from video.models import Video

User = get_user_model()

# Pinned to single-institution mode: with it on, a superuser who has not picked
# an institution is redirected to the selector before reaching these views.
STATIC_OVERRIDE = override_settings(
    MULTI_INSTITUTION_ENABLED=False,
    STORAGES={"staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"}},
)


@STATIC_OVERRIDE
class BookmarkManagerUserSecurityTest(TestCase):
    def setUp(self):
        self.client = Client()
        self.owner = User.objects.create_user(
            username='bm_owner',
            password='Testpass1!',
            email='owner@example.com',
            is_staff=True,
        )
        self.other_user = User.objects.create_user(
            username='bm_other',
            password='Testpass1!',
            email='other@example.com',
            is_staff=True,
        )
        self.superuser = User.objects.create_user(
            username='bm_super',
            password='Testpass1!',
            email='super@example.com',
            is_staff=True,
            is_superuser=True,
        )

    def test_own_username_succeeds(self):
        """Given a user requesting their own bookmark list, expect 200."""
        self.client.force_login(self.owner)
        response = self.client.get(
            reverse('bookmark-manager-user', kwargs={'username': self.owner.username})
        )
        self.assertEqual(response.status_code, 200)

    def test_other_username_is_forbidden(self):
        """Given a non-superuser requesting another user's list, expect 403 (IDOR fix)."""
        self.client.force_login(self.other_user)
        response = self.client.get(
            reverse('bookmark-manager-user', kwargs={'username': self.owner.username})
        )
        self.assertEqual(response.status_code, 403)

    def test_superuser_succeeds_for_any_username(self):
        """Given a superuser requesting any user's list, expect 200 (unchanged)."""
        self.client.force_login(self.superuser)
        response = self.client.get(
            reverse('bookmark-manager-user', kwargs={'username': self.owner.username})
        )
        self.assertEqual(response.status_code, 200)


@STATIC_OVERRIDE
class BookmarkEditSecurityTest(TestCase):
    """
    Regression tests for the bookmark_edit write-access IDOR fix.

    Previously, bookmark_edit had no ownership check, so any authenticated
    user could view and overwrite another user's bookmark by guessing/
    incrementing pk. This mirrors bookmark_manager_user's permission model:
    allow when request.user == selected_bm.owner or request.user.is_superuser;
    block (403) otherwise.
    """

    def setUp(self):
        self.client = Client()
        self.owner = User.objects.create_user(
            username='be_owner',
            password='Testpass1!',
            email='be_owner@example.com',
            is_staff=True,
        )
        self.other_user = User.objects.create_user(
            username='be_other',
            password='Testpass1!',
            email='be_other@example.com',
            is_staff=True,
        )
        self.superuser = User.objects.create_user(
            username='be_super',
            password='Testpass1!',
            email='be_super@example.com',
            is_staff=True,
            is_superuser=True,
        )
        # Using a real Patient (rather than Video) keeps this fixture's bookmark
        # existence-check exercised regardless of which bookmark_type is chosen —
        # see test_models.py::BookmarkVideoMappingTest for Video-specific coverage.
        self.patient = Patient.objects.create(
            bht='BE-BHT-001',
            baby_name='Bookmark Test Baby',
            mother_name='Bookmark Test Mother',
            dob_tob=timezone.now(),
            gender='Male',
            pog_wks=38,
            pog_days=0,
            birth_weight=3000,
            ofc=33,
            mo_delivery='Normal vaginal delivery (NVD)',
            tp_mobile='0711234599',
            added_by=self.owner,
        )
        self.bookmark = Bookmark.objects.create(
            title='Owner Bookmark',
            bookmark_type='Patient',
            object_id=self.patient.pk,
            owner=self.owner,
            added_by=self.owner,
        )

    def _edit_url(self):
        return reverse('bookmark-edit', kwargs={'pk': self.bookmark.pk})

    def test_non_owner_get_is_forbidden(self):
        """Given a non-owner, non-superuser, GET returns 403 and no form is rendered."""
        self.client.force_login(self.other_user)
        response = self.client.get(self._edit_url())
        self.assertEqual(response.status_code, 403)

    def test_non_owner_post_is_forbidden(self):
        """Given a non-owner, non-superuser, POST returns 403 and no data is changed."""
        self.client.force_login(self.other_user)
        response = self.client.post(
            self._edit_url(),
            {'title': 'Hijacked Title', 'description': 'Hijacked'},
        )
        self.assertEqual(response.status_code, 403)
        self.bookmark.refresh_from_db()
        self.assertEqual(self.bookmark.title, 'Owner Bookmark')

    def test_owner_get_succeeds(self):
        """Given the bookmark's owner, GET behaves unchanged (200)."""
        self.client.force_login(self.owner)
        response = self.client.get(self._edit_url())
        self.assertEqual(response.status_code, 200)

    def test_owner_post_succeeds(self):
        """Given the bookmark's owner, POST behaves unchanged (redirect to bookmark-view)."""
        self.client.force_login(self.owner)
        response = self.client.post(
            self._edit_url(),
            {'title': 'Updated Title', 'description': 'Updated'},
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse('bookmark-view', kwargs={'pk': self.bookmark.pk}))
        self.bookmark.refresh_from_db()
        self.assertEqual(self.bookmark.title, 'Updated Title')

    def test_superuser_get_succeeds_for_others_bookmark(self):
        """Given a superuser editing another user's bookmark, GET behaves unchanged (200)."""
        self.client.force_login(self.superuser)
        response = self.client.get(self._edit_url())
        self.assertEqual(response.status_code, 200)

    def test_superuser_post_succeeds_for_others_bookmark(self):
        """Given a superuser editing another user's bookmark, POST behaves unchanged (redirect)."""
        self.client.force_login(self.superuser)
        response = self.client.post(
            self._edit_url(),
            {'title': 'Superuser Update', 'description': 'Updated by superuser'},
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse('bookmark-view', kwargs={'pk': self.bookmark.pk}))
        self.bookmark.refresh_from_db()
        self.assertEqual(self.bookmark.title, 'Superuser Update')

    def test_editing_orphaned_bookmark_post_does_not_500(self):
        """
        Regression: Bookmark.save() now genuinely validates that object_id
        still exists (see spec-fix-gma-timeline-and-video-bookmark-mapping).
        Editing a bookmark whose target was since deleted must show a clean
        error, not raise an uncaught ValidationError/ValueError.
        """
        self.patient.delete()

        self.client.force_login(self.owner)
        response = self.client.post(
            self._edit_url(),
            {'title': 'Attempted Update', 'description': 'Updated'},
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            response.url,
            reverse('bookmark-manager-user', kwargs={'username': self.owner.username}),
        )
        self.bookmark.refresh_from_db()
        self.assertNotEqual(self.bookmark.title, 'Attempted Update')

    def test_editing_orphaned_bookmark_get_redirects(self):
        """GET must also redirect, not render an edit form for a dead reference."""
        self.patient.delete()

        self.client.force_login(self.owner)
        response = self.client.get(self._edit_url())
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            response.url,
            reverse('bookmark-manager-user', kwargs={'username': self.owner.username}),
        )

    def test_editing_orphaned_video_bookmark_does_not_500(self):
        """Same orphan check for a Video-type bookmark — the type whose model_mapping was wrong."""
        video = Video.objects.create(
            patient=self.patient,
            title='Orphan Test Video',
            recorded_on=timezone.now(),
            added_by=self.owner,
        )
        video_bookmark = Bookmark.objects.create(
            title='Video Bookmark',
            bookmark_type='Video',
            object_id=video.pk,
            owner=self.owner,
            added_by=self.owner,
        )
        video.delete()

        self.client.force_login(self.owner)
        response = self.client.post(
            reverse('bookmark-edit', kwargs={'pk': video_bookmark.pk}),
            {'title': 'Attempted Update', 'description': 'Updated'},
        )
        self.assertEqual(response.status_code, 302)
        video_bookmark.refresh_from_db()
        self.assertNotEqual(video_bookmark.title, 'Attempted Update')


@STATIC_OVERRIDE
class BookmarkViewRoutingTest(TestCase):
    """
    Regression tests for bookmark_view no longer assuming object_id always
    refers to a Patient.

    Previously bookmark_view always did
    get_object_or_404(Patient.objects.for_institution(...), id=bookmark.object_id)
    regardless of bookmark.bookmark_type, so every non-Patient bookmark type
    (Video/GMA/HINE/Attachment/DA/CDICR/GPA) 404'd unless its object_id
    coincidentally also matched an existing Patient row. The fix uses the
    generic, MODEL_MAPPING-driven bookmarked_object_exists property instead.

    Uses a superuser to keep these tests focused on the routing bug rather
    than the separate, pre-existing institution-context guard that bookmark_view
    shares with bookmark_delete (request.institution required for non-superusers).
    """

    def setUp(self):
        self.client = Client()
        self.owner = User.objects.create_user(
            username='bvr_owner',
            password='Testpass1!',
            email='bvr_owner@example.com',
            is_staff=True,
            is_superuser=True,
        )
        self.patient = Patient.objects.create(
            bht='BVR-BHT-001',
            baby_name='Routing Test Baby',
            mother_name='Routing Test Mother',
            dob_tob=timezone.now(),
            gender='Male',
            pog_wks=38,
            pog_days=0,
            birth_weight=3000,
            ofc=33,
            mo_delivery='Normal vaginal delivery (NVD)',
            tp_mobile='0711234598',
            added_by=self.owner,
        )
        self.video = Video.objects.create(
            patient=self.patient,
            title='Routing Test Video',
            recorded_on=timezone.now(),
            added_by=self.owner,
        )

    def _view_url(self, bookmark):
        return reverse('bookmark-view', kwargs={'pk': bookmark.pk})

    def test_patient_bookmark_view_succeeds(self):
        """Patient-type bookmarks keep working exactly as before the fix."""
        bookmark = Bookmark.objects.create(
            title='Patient Bookmark',
            bookmark_type='Patient',
            object_id=self.patient.pk,
            owner=self.owner,
            added_by=self.owner,
        )
        self.client.force_login(self.owner)
        response = self.client.get(self._view_url(bookmark))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, reverse('view-patient', kwargs={'pk': self.patient.pk}))

    def test_video_bookmark_view_no_longer_404s(self):
        """
        Regression: a Video-type bookmark must render, not 404, even though
        object_id (the video's pk) does not correspond to any Patient row.
        """
        bookmark = Bookmark.objects.create(
            title='Video Bookmark',
            bookmark_type='Video',
            object_id=self.video.pk,
            owner=self.owner,
            added_by=self.owner,
        )
        self.client.force_login(self.owner)
        response = self.client.get(self._view_url(bookmark))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, reverse('video:view', kwargs={'video_id': self.video.pk}))

    def test_orphaned_video_bookmark_redirects_instead_of_500(self):
        """A bookmark whose target was since deleted must redirect cleanly, not 404/500."""
        bookmark = Bookmark.objects.create(
            title='Video Bookmark',
            bookmark_type='Video',
            object_id=self.video.pk,
            owner=self.owner,
            added_by=self.owner,
        )
        self.video.delete()

        self.client.force_login(self.owner)
        response = self.client.get(self._view_url(bookmark), follow=False)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            response.url,
            reverse('bookmark-manager-user', kwargs={'username': self.owner.username}),
        )


GPA_TEXT = dict(
    current_problems='cp', physical_examination='pe', investigation_summary='is',
    prescribed_medications='pm', next_plan='np',
)


@override_settings(
    MULTI_INSTITUTION_ENABLED=True,
    RATELIMIT_ENABLE=False,
    STORAGES={
        "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    },
)
class BookmarkOwnershipTestBase(TestCase):
    """Two non-staff clinicians (a, b) and one of every bookmarkable record."""

    PASSWORD = 'Testpass1!'

    def setUp(self):
        self.inst = Institution.objects.create(name='Own Hospital', slug='own-hospital')
        self.other_inst = Institution.objects.create(name='Far Hospital', slug='far-hospital')
        self.a = self._user('own_a', institution=self.inst)
        self.b = self._user('own_b', institution=self.inst)
        self.far = self._user('own_far', institution=self.other_inst)
        self.superuser = self._user('own_super', is_staff=True, is_superuser=True)
        self.records = self._make_records('1')
        self.patient = self.records['Patient']

    def _user(self, username, **kwargs):
        return User.objects.create_user(
            username=username, password=self.PASSWORD,
            email=f'{username}@example.com', **kwargs,
        )

    def _make_records(self, tag):
        now = timezone.now()
        patient = Patient.objects.create(
            bht=f'OWN-BHT-{tag}', baby_name=f'Own Baby {tag}', mother_name='Own Mother',
            dob_tob=now - timedelta(days=60), gender='Male', pog_wks=38, pog_days=0,
            birth_weight=3000, ofc=33, mo_delivery='Normal vaginal delivery (NVD)',
            tp_mobile='0711234577', institution=self.inst, added_by=self.a,
        )
        video = Video.objects.create(
            patient=patient, title=f'Own Video {tag}', recorded_on=now, added_by=self.a,
            video_file=SimpleUploadedFile(f'own{tag}.mp4', b'bytes'),
        )
        return {
            'Patient': patient,
            'Video': video,
            'GMA': GMAssessment.objects.create(
                patient=patient, video_file=video, date_of_assessment=now,
                diagnosis_conclusion='NORMAL', added_by=self.a,
            ),
            'HINE': HINEAssessment.objects.create(
                patient=patient, date_of_assessment=now, score=75,
                assessment_done_by='Dr H', added_by=self.a,
            ),
            'DA': DevelopmentalAssessment.objects.create(
                patient=patient, date_of_assessment=now,
                assessment_done_by='Dr D', added_by=self.a,
            ),
            'CDICR': CDICRecord.objects.create(
                patient=patient, assessment_date=now.date(), added_by=self.a,
            ),
            'GPA': GeneralPaediatricAssessment.objects.create(
                patient=patient, assessment_date=now, healthcare_provider='Dr G',
                added_by=self.a, **GPA_TEXT,
            ),
            'Attachment': Attachment.objects.create(
                patient=patient, title=f'Own Attachment {tag}', attachment_type='document',
                attachment=SimpleUploadedFile(f'own{tag}.txt', b'bytes'), added_by=self.a,
            ),
        }

    def _bookmark(self, owner, bookmark_type='Patient', obj=None, **kwargs):
        # added_by is deliberately left unset: ownership must not depend on it.
        return Bookmark.objects.create(
            title=kwargs.pop('title', f'{owner.username} {bookmark_type}'),
            bookmark_type=bookmark_type,
            object_id=(obj or self.records[bookmark_type]).pk,
            owner=owner, **kwargs,
        )

    def _login(self, user):
        self.client.force_login(user)
        if user.is_superuser:
            session = self.client.session
            session['active_institution_id'] = self.inst.pk
            session.save()

    def _delete(self, bookmark, password=None):
        return self.client.delete(
            reverse('bookmark-delete', args=[bookmark.pk]),
            data=json.dumps({'password': password or self.PASSWORD}),
            content_type='application/json',
        )

    @staticmethod
    def _link(bookmark):
        return reverse('bookmark-view', args=[bookmark.pk])

    def _list_pages(self):
        """(bookmark_type, url, context name of the page object)."""
        pid = self.patient.pk
        return [
            ('Patient', reverse('manage-patients'), 'patients_page_obj'),
            ('Video', reverse('video:manager'), 'file_list'),
            ('Video', reverse('video:manager-by-patient', args=[pid]), 'file_list'),
            ('GMA', reverse('assessment-manager'), 'assessment_page_obj'),
            ('GMA', reverse('assessment-manager-patient', args=[pid]), 'assessment_page_obj'),
            ('HINE', reverse('hine-assessment-manager'), 'hine_record_list'),
            ('HINE', reverse('hine-assessment-manager-patient', args=[pid]), 'hine_record_list'),
            ('DA', reverse('da-assessment-manager'), 'da_record_list'),
            ('DA', reverse('da-assessment-manager-patient', args=[pid]), 'da_record_list'),
            ('CDICR', reverse('cdic-assessment-manager'), 'cdic_record_list'),
            ('CDICR', reverse('cdic-assessment-manager-patient', args=[pid]), 'cdic_record_list'),
            ('Attachment', reverse('attachment-manager'), 'attachment_page_obj'),
            ('Attachment', reverse('attachment-manager-patient', args=[pid]), 'attachment_page_obj'),
        ]

    def _detail_pages(self):
        r = self.records
        return [
            ('Patient', reverse('view-patient', args=[r['Patient'].pk])),
            ('Video', reverse('video:view', args=[r['Video'].pk])),
            ('GMA', reverse('assessment-view', args=[r['GMA'].pk])),
            ('GMA', reverse('assessment-view-by-file-id', args=[r['Video'].pk])),
            ('HINE', reverse('hine-assessment-view', args=[r['HINE'].pk])),
            ('DA', reverse('da-assessment-view', args=[r['DA'].pk])),
            ('CDICR', reverse('cdic-assessment-view', args=[r['CDICR'].pk])),
            ('Attachment', reverse('attachment-view', args=[r['Attachment'].pk])),
        ]


class BookmarkIndicatorTest(BookmarkOwnershipTestBase):
    """ADV-17, ADV-18, ADV-19, EDGE-20, EDGE-21, EDGE-22."""

    # List pages that link to the bookmark; the other two only show a badge.
    LINKING_LISTS = {'Video', 'GMA', 'DA', 'CDICR', 'Attachment'}

    def test_two_users_bookmarking_one_record_each_see_their_own(self):
        mine = {t: self._bookmark(self.a, t) for t in self.records}
        theirs = {t: self._bookmark(self.b, t) for t in self.records}
        self._login(self.a)
        for btype, url, page_name in self._list_pages():
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)
                row = list(response.context[page_name])[0]
                self.assertEqual(row.user_bookmark, mine[btype])
                self.assertNotContains(response, self._link(theirs[btype]))
                if btype in self.LINKING_LISTS:
                    self.assertContains(response, self._link(mine[btype]))
                else:
                    self.assertContains(response, 'BOOKMARKED')
        for btype, url in self._detail_pages():
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertContains(response, self._link(mine[btype]))
                self.assertNotContains(response, self._link(theirs[btype]))

    def test_da_list_renders_the_delete_modal_its_delete_button_targets(self):
        # The Delete button opens `deleteDevelopmentalAssessmentModal<id>`;
        # the modal must be rendered on the page or the button does nothing.
        self._login(self.a)
        da = self.records['DA']
        modal_id = 'deleteDevelopmentalAssessmentModal%s' % da.pk
        for url in (reverse('da-assessment-manager'),
                    reverse('da-assessment-manager-patient', args=[self.patient.pk])):
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertContains(response, 'data-modal-target="%s"' % modal_id)
                self.assertContains(response, 'id="%s"' % modal_id)

    def test_gpa_lists_render_when_two_users_bookmarked_one_record(self):
        self._bookmark(self.a, 'GPA')
        self._bookmark(self.b, 'GPA')
        self._login(self.a)
        for url in (reverse('gpa-manager'),
                    reverse('gpa-manager-patient', args=[self.patient.pk])):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_only_a_colleagues_bookmark_is_not_shown(self):
        # Public, to show that indicators ignore visibility and use ownership.
        theirs = {t: self._bookmark(self.b, t, is_public=True) for t in self.records}
        self._login(self.a)
        for btype, url, page_name in self._list_pages():
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertIsNone(list(response.context[page_name])[0].user_bookmark)
                self.assertNotContains(response, self._link(theirs[btype]))
                self.assertNotContains(response, 'BOOKMARKED')
        for btype, url in self._detail_pages():
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertNotContains(response, self._link(theirs[btype]))
                # The Add button must post the record's own type.
                self.assertContains(
                    response,
                    reverse('bookmark-add', args=[self.records[btype].pk, btype]),
                )

    def test_single_match_patient_search_shows_own_bookmark(self):
        Patient.objects.filter(pk=self.patient.pk).update(
            bht='1234', pin='1234567890', nnc_no='12324', baby_name='Solo', mother_name='Alone',
        )
        theirs = self._bookmark(self.b)
        self._login(self.a)
        searches = [('pts_bht', '1234'), ('pts_phn', '1234567890'), ('pts_nnc_no', '12324'),
                    ('pts_name_baby', 'Solo'), ('pts_name_mother', 'Alone')]

        def search(param, text):
            return self.client.post(reverse('search-results'), {
                'combo_record_type': 'rtype_pt', 'combo_pt_param_type': param, 'search_text': text,
            }, follow=True)

        add_url = reverse('bookmark-add', args=[self.patient.pk, 'Patient'])
        for param, text in searches:
            with self.subTest(param=param, bookmarked_by='colleague only'):
                response = search(param, text)
                self.assertContains(response, add_url)
                self.assertNotContains(response, self._link(theirs))
        mine = self._bookmark(self.a)
        for param, text in searches:
            with self.subTest(param=param, bookmarked_by='both'):
                response = search(param, text)
                self.assertContains(response, self._link(mine))
                self.assertNotContains(response, add_url)

    def test_patient_page_attachment_icon_is_owner_scoped(self):
        self._bookmark(self.b, 'Attachment')
        self._login(self.a)
        url = reverse('view-patient', args=[self.patient.pk])
        icon = 'far fa-bookmark text-warning'
        self.assertNotContains(self.client.get(url), icon)
        self._bookmark(self.a, 'Attachment')
        self.assertContains(self.client.get(url), icon)

    def test_video_bookmarked_through_the_view_shows_everywhere(self):
        self._login(self.a)
        video = self.records['Video']
        response = self.client.post(
            reverse('bookmark-add', args=[video.pk, 'Video']),
            {'title': 'My video', 'description': 'note'},
        )
        bookmark = Bookmark.objects.get()
        self.assertRedirects(response, self._link(bookmark))
        self.assertEqual(
            (bookmark.owner, bookmark.added_by, bookmark.last_edit_by), (self.a,) * 3
        )
        for url in (reverse('video:view', args=[video.pk]), reverse('video:manager'),
                    reverse('video:manager') + '?bookmarked_only=1'):
            with self.subTest(url=url):
                self.assertContains(self.client.get(url), self._link(bookmark))

    def test_new_videos_list_shows_own_bookmark(self):
        video = Video.objects.create(
            patient=self.patient, title='Unassessed', recorded_on=timezone.now(), added_by=self.a,
            video_file=SimpleUploadedFile('unassessed.mp4', b'bytes'),
        )
        mine = self._bookmark(self.a, 'Video', video)
        theirs = self._bookmark(self.b, 'Video', video)
        self._login(self.a)
        response = self.client.get(reverse('video:manager-new-only'))
        self.assertContains(response, self._link(mine))
        self.assertNotContains(response, self._link(theirs))

    def test_bookmarked_filters_use_only_own_bookmarks(self):
        self._bookmark(self.b, 'Attachment')
        self._bookmark(self.b, 'Video')
        self._login(self.a)
        attachment_urls = [
            base + query
            for base in (reverse('attachment-manager'),
                         reverse('attachment-manager-patient', args=[self.patient.pk]))
            for query in ('?type=bookmarked', '?bookmarked_only=1')
        ]
        video_url = reverse('video:manager') + '?bookmarked_only=1'
        for url in attachment_urls + [video_url]:
            with self.subTest(url=url, bookmarked_by='colleague only'):
                self.assertEqual(self.client.get(url).context['total_count'], 0)
        self._bookmark(self.a, 'Attachment')
        self._bookmark(self.a, 'Video')
        for url in attachment_urls + [video_url]:
            with self.subTest(url=url, bookmarked_by='both'):
                self.assertEqual(self.client.get(url).context['total_count'], 1)

    def test_lists_load_bookmark_state_with_one_query(self):
        for tag in ('2', '3'):
            extra = self._make_records(tag)
            for btype, obj in extra.items():
                self._bookmark(self.a, btype, obj)
        self._login(self.a)
        table = Bookmark._meta.db_table
        for _btype, url, page_name in self._list_pages():
            with self.subTest(url=url), CaptureQueriesContext(connection) as queries:
                response = self.client.get(url)
                if '/patient/%d/' % self.patient.pk not in url:
                    self.assertEqual(len(response.context[page_name]), 3)
                hits = [q for q in queries if f'FROM "{table}"' in q['sql']]
                self.assertEqual(len(hits), 1, hits)


class BookmarkVisibilityTest(BookmarkOwnershipTestBase):
    """ADV-20, ADV-53, EDGE-23: who may list, open and delete a bookmark."""

    def setUp(self):
        super().setUp()
        self.mine = self._bookmark(self.a)
        self.private = self._bookmark(self.b, title='B private')
        self.public = self._bookmark(self.b, 'Video', title='B public', is_public=True)
        self.far_public = self._bookmark(self.far, title='Far public', is_public=True)

    def _listed(self, url=None):
        response = self.client.get(url or reverse('bookmark-manager'))
        self.assertEqual(response.status_code, 200)
        return set(response.context['bookmark_page_obj'])

    def test_manager_lists_own_and_same_institution_public(self):
        self._login(self.a)
        self.assertEqual(self._listed(), {self.mine, self.public})

    def test_superuser_lists_active_institution_private_included(self):
        own = self._bookmark(self.superuser)
        self._login(self.superuser)
        self.assertEqual(self._listed(), {self.mine, self.private, self.public, own})
        self.assertEqual(
            self._listed(reverse('bookmark-manager-user', args=['own_b'])),
            {self.private, self.public},
        )

    def test_view_access(self):
        cases = [
            (self.a, self.mine, 200), (self.a, self.public, 200),
            (self.a, self.private, 404), (self.a, self.far_public, 404),
            (self.superuser, self.private, 200),
        ]
        for user, bookmark, status in cases:
            with self.subTest(user=user.username, bookmark=bookmark.title):
                self._login(user)
                self.assertEqual(self.client.get(self._link(bookmark)).status_code, status)

    def test_delete_access(self):
        cases = [
            (self.a, self.private, 404), (self.a, self.far_public, 404),
            (self.a, self.public, 403), (self.a, self.mine, 200),
            (self.superuser, self.private, 200),
        ]
        for user, bookmark, status in cases:
            with self.subTest(user=user.username, bookmark=bookmark.title):
                self._login(user)
                response = self._delete(bookmark)
                self.assertEqual(response.status_code, status)
                self.assertEqual(response.json()['success'], status == 200)
                self.assertEqual(
                    Bookmark.objects.filter(pk=bookmark.pk).exists(), status != 200
                )

    def test_non_staff_owner_still_needs_the_password(self):
        self.assertFalse(self.a.is_staff)
        self._login(self.a)
        self.assertEqual(self._delete(self.mine, 'wrong').status_code, 401)
        self.assertTrue(Bookmark.objects.filter(pk=self.mine.pk).exists())

    def test_edit_and_delete_controls_only_for_owner_or_superuser(self):
        def controls(response, bookmark):
            html = response.content.decode()
            modal_id = get_delete_modal_id('Bookmark', bookmark.pk)
            return (
                reverse('bookmark-edit', args=[bookmark.pk]) in html,
                f'data-modal-target="{modal_id}"' in html,
                f'id="{modal_id}"' in html,
            )

        for user, bookmark, shown in (
            (self.a, self.mine, True), (self.a, self.public, False),
            (self.superuser, self.public, True),
        ):
            self._login(user)
            for url in (reverse('bookmark-manager'), self._link(bookmark)):
                with self.subTest(user=user.username, bookmark=bookmark.title, url=url):
                    self.assertEqual(
                        controls(self.client.get(url), bookmark), (shown,) * 3
                    )

    def test_user_without_institution_is_logged_out(self):
        loner = self._user('own_loner')
        own = self._bookmark(loner)
        for url in (reverse('bookmark-manager'), self._link(own), self._link(self.public)):
            with self.subTest(url=url):
                self._login(loner)
                self.assertRedirects(
                    self.client.get(url), reverse('user-login'), fetch_redirect_response=False,
                )

    @override_settings(MULTI_INSTITUTION_ENABLED=False)
    def test_user_without_institution_reaches_only_own_bookmarks(self):
        """Phase 1 only: with the flag on, such a user cannot get this far."""
        loner = self._user('own_loner')
        own = self._bookmark(loner)
        self._login(loner)
        self.assertEqual(self._listed(), {own})
        self.assertEqual(self.client.get(self._link(own)).status_code, 200)
        self.assertEqual(self.client.get(self._link(self.public)).status_code, 404)
        self.assertEqual(self._delete(self.public).status_code, 404)
        self.assertEqual(self._delete(own).status_code, 200)

    def test_missing_institution_context_is_denied_not_swallowed(self):
        """A user with an institution but no request context is a misconfiguration.

        With the flag on the middleware always sets the context, so simulate it
        failing to (flag off no longer counts: Phase 1 has no context by design).
        """
        with override_settings(MULTI_INSTITUTION_ENABLED=True), patch(
            'institution.middleware.InstitutionContextMiddleware.process_request', return_value=None,
        ):
            self._login(self.a)
            for url in (reverse('bookmark-manager'), self._link(self.mine)):
                with self.subTest(url=url):
                    self.assertEqual(self.client.get(url).status_code, 403)
            # The own list touches nobody else's data, so it needs no context.
            self.assertEqual(
                self._listed(reverse('bookmark-manager-user', args=['own_a'])), {self.mine}
            )
