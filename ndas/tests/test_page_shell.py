"""
Page shell and shared interface (code review story CR-12).
"""
import re
from html import unescape
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.messages import constants
from django.contrib.messages.storage.base import Message
from django.core.cache import cache
from django.core.paginator import Paginator
from django.template.loader import render_to_string
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from institution.models import Institution
from ndas.custom_codes.choice import UserType
from patients.models import Attachment, Bookmark, GMAssessment, Help, Patient
from users.models import DeveloperContacts
from video.models import Video

User = get_user_model()

PAGE_SETTINGS = override_settings(
    MULTI_INSTITUTION_ENABLED=True,
    STORAGES={
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    },
)

SEARCH = 'A&B #1+2'  # each of & # + changes a link that is not URL-encoded


class MessageColourTest(SimpleTestCase):
    """F-071"""

    def test_each_level_has_its_own_colour(self):
        for level, css in (
            (constants.ERROR, 'alert-danger'), (constants.WARNING, 'alert-warning'),
            (constants.SUCCESS, 'alert-success'), (constants.INFO, 'alert-info'),
        ):
            html = render_to_string('src/messages.html', {'messages': [Message(level, 'Text')]})
            classes = re.search(r'class="(alert [^"]*)"', html)[1].split()
            self.assertEqual(classes, ['alert', css, 'alert-dismissible'])


@PAGE_SETTINGS
class ShellBase(TestCase):
    def setUp(self):
        cache.clear()  # rate limits
        self.hospital = Institution.objects.create(name='City Hospital', slug='city')
        self.user = self.make_user('doctor', first_name=SEARCH)
        self.client.force_login(self.user)

    def make_user(self, username, **extra):
        extra.setdefault('institution', self.hospital)
        return User.objects.create_user(
            username=username, password='testpass123', email=f'{username}@test.com',
            is_email_verified=True, **extra)

    def login_super_admin(self):
        self.client.force_login(User.objects.create_superuser(
            username='root', password='x', email='root@test.com'))
        self.enter_hospital()

    def enter_hospital(self):
        self.client.post(reverse('institution:institution-switch', args=[self.hospital.pk]))

    def html(self, name, *args, status=200, **params):
        response = self.client.get(reverse(name, args=args), params)
        self.assertEqual(response.status_code, status)
        return response.content.decode()

    def assertDivsBalanced(self, html):
        self.assertEqual(len(re.findall(r'<div\b', html)), html.count('</div>'))


class SupportPagesTest(ShellBase):
    """F-173, F-207"""

    def test_visitor_sees_the_contact_page(self):
        DeveloperContacts.objects.update_or_create(pk=1, defaults={'name': 'Support Desk'})
        self.client.logout()
        html = self.html('developer-contact')
        self.assertIn('Support Desk', html)
        self.assertIn('Back to sign in', html)
        self.assertNotIn('main-sidebar', html)

    def test_signed_in_user_keeps_the_shell(self):
        html = self.html('developer-contact')
        self.assertIn('main-sidebar', html)
        self.assertNotIn('Back to sign in', html)
        self.assertDivsBalanced(html)

    def test_only_recorded_contacts_are_shown(self):
        DeveloperContacts.objects.update_or_create(
            pk=1, defaults={'mobile_phone': '', 'facebook_url': '', 'twitter_url': '',
                            'youtube_url': '', 'linkedin_url': ''})
        html = self.html('developer-contact')
        for text in ('Mobile Phone', 'tel:', 'Social Media</h3>', 'Facebook'):
            self.assertNotIn(text, html)
        DeveloperContacts.objects.update(mobile_phone='0771234567', facebook_url='https://f.example/x')
        html = self.html('developer-contact')
        self.assertIn('tel:0771234567', html)
        self.assertIn('https://f.example/x', html)
        self.assertNotIn('LinkedIn', html)

    def test_not_found_page_has_working_controls(self):
        for signed_in in (True, False):
            if not signed_in:
                self.client.logout()
            html = self.client.get('/no-such-page/').content.decode()
            self.assertNotIn('type="search"', html)
            self.assertIn(reverse('developer-contact'), html)
            self.assertEqual(reverse('search-start') in html, signed_in)
            self.assertEqual(reverse('help-home') in html, signed_in)
            for link in re.findall(r'<a href="#"[^>]*>', html):
                self.assertIn('data-action', link)

    def test_error_page_links_to_support(self):
        self.assertIn(reverse('developer-contact'), render_to_string('500.html'))


class HelpArticleTest(ShellBase):
    """F-176"""

    def test_article_shows_formatted_text_videos_and_author(self):
        article = Help.objects.create(
            title='Filming a baby', video_1='tutorials/2026/01/one.mp4', added_by=self.user,
            description='<p>Keep <strong>still</strong></p><script>alert(1)</script>'
                        '<img src="x" onerror="alert(2)">')
        html = self.html('help-article', article.pk)
        self.assertIn('<p>Keep <strong>still</strong></p>', html)
        self.assertNotIn('alert(1)</script>', html)
        self.assertNotIn('onerror', html)
        self.assertEqual(html.count('<video'), 1)
        self.assertIn('/tutorials/2026/01/one.mp4"', html)
        self.assertIn(f'Created by: {SEARCH.replace("&", "&amp;")}', html)
        self.assertIn('Help - Filming a baby', html)

    def test_article_without_text_video_or_author(self):
        article = Help.objects.create(title='Empty')
        html = self.html('help-article', article.pk)
        for text in ('<video', 'Created by', 'None'):
            self.assertNotIn(text, html.split('main-footer')[0].split('Article :')[1])


class PageLinksTest(ShellBase):
    """F-178, F-208"""

    def setUp(self):
        super().setUp()
        for n in range(3):
            patient = Patient.objects.create(
                bht=f'{SEARCH} {n}', baby_name='Baby', mother_name='Mother', gender='Male',
                dob_tob=timezone.now(), mo_delivery='Normal vaginal delivery (NVD)', pog_wks=38,
                pog_days=0, birth_weight=3000, ofc=34, tp_mobile='0771234567',
                added_by=self.user, institution=self.hospital)
            video = Video.objects.create(
                patient=patient, title=f'{SEARCH} {n}', recorded_on=timezone.now(), added_by=self.user)
            GMAssessment.objects.create(
                patient=patient, video_file=video, date_of_assessment=timezone.now(),
                diagnosis_conclusion='NORMAL', added_by=self.user)
            Attachment.objects.bulk_create([Attachment(  # save() needs the real file
                patient=patient, title=f'{SEARCH} {n}', attachment='attachments/a.pdf', added_by=self.user)])
            Bookmark.objects.bulk_create([Bookmark(  # clean() refuses the title
                title=f'{SEARCH} {n}', bookmark_type='Patient', object_id=patient.pk, owner=self.user,
                added_by=self.user)])
            self.make_user(f'nurse{n}', first_name=SEARCH)

    def test_page_links_keep_the_search_text(self):
        admin = self.make_user('admin', user_type=UserType.ADMIN)
        init = Paginator.__init__

        def one_per_page(paginator, object_list, per_page, *args, **kwargs):
            init(paginator, object_list, 1, *args, **kwargs)

        with mock.patch.object(Paginator, '__init__', one_per_page):
            for name in ('manage-patients', 'assessment-manager', 'attachment-manager',
                         'video:manager', 'bookmark-manager', 'admin-user-list'):
                with self.subTest(name):
                    self.client.force_login(admin if name.startswith('admin') else self.user)
                    if name == 'bookmark-manager':
                        self.assertEqual(Bookmark.objects.count(), 3)
                    url = reverse(name)
                    html = self.html(name, search=SEARCH, page=2)
                    links = {unescape(link) for link in re.findall(
                        r'class="page-link[^"]*" href="([^"]*)"', html)}
                    pages = set()
                    for link in links:
                        request = self.client.get(url + link).wsgi_request
                        self.assertEqual(request.GET['search'], SEARCH)
                        self.assertEqual(len(request.GET.getlist('page')), 1)
                        pages.add(request.GET['page'])
                    self.assertLessEqual({'1', '3'}, pages)

    def test_list_script_loads_once_after_jquery(self):
        for name in ('manage-patients', 'bookmark-manager', 'hine-assessment-manager'):
            with self.subTest(name):
                html = self.html(name)
                self.assertEqual(html.count('js/manager.js'), 1)
                self.assertLess(html.index('jquery.min.js'), html.index('js/manager.js'))


class ProfileActionsTest(ShellBase):
    """F-179"""

    OWN = ('user-change-password', 'reset-password', 'user-activity')

    def assertActions(self, html, own, edit, admin, pk):
        actions = html.split('id="actions-section"')[1].split('<footer')[0]
        for name in self.OWN:
            self.assertEqual(f'href="{reverse(name)}"' in actions, own, name)
        self.assertEqual(reverse('user-edit', args=[pk]) in actions, edit)
        self.assertEqual(reverse('admin-user-edit', args=[pk]) in actions, admin)
        self.assertDivsBalanced(html)

    def test_actions_match_the_account_and_the_role(self):
        other = self.make_user('colleague')
        self.assertActions(self.html('user-view', self.user.pk), True, True, False, self.user.pk)
        self.assertActions(self.html('user-view', other.pk), False, False, False, other.pk)
        self.client.force_login(self.make_user('staff', is_staff=True))
        self.assertActions(self.html('user-view', other.pk), False, False, False, other.pk)
        self.client.force_login(self.make_user('admin', user_type=UserType.ADMIN))
        self.assertActions(self.html('user-view', other.pk), False, True, True, other.pk)

    def test_edit_page_does_not_close_the_shell(self):
        self.assertDivsBalanced(self.html('user-edit', self.user.pk))

    def test_activity_page_has_no_export_button(self):
        self.assertNotIn(reverse('user-activity-api'), self.html('user-activity'))

    def test_subscription_page_says_staff_are_not_exempt(self):
        self.login_super_admin()
        self.assertIn('Staff are not exempt', self.html('subscription-update'))


class SidebarTest(ShellBase):
    """F-175: the server marks the current page, and no script changes it."""

    def sidebar(self, url):
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200, url)
        html = response.content.decode()
        return html[html.index('nav-sidebar'):html.index('/.sidebar-menu')]

    def active(self, menu):
        return [href for href, css in re.findall(
            r'<a\s+href="([^"]*)"\s+class="([^"]*)"', menu) if 'active' in css.split()]

    def assertMarks(self, url, item, parent):
        menu = self.sidebar(url)
        self.assertEqual(self.active(menu), ['#', item] if parent else [item], url)
        self.assertEqual(menu.count('menu-open'), int(parent), url)

    def check_every_item(self):
        menu = self.sidebar(reverse('home') if not self.superuser else reverse('subscription-update'))
        nested = set()
        for block in re.findall(r'<ul class="nav nav-treeview">(.*?)</ul>', menu, re.S):
            nested.update(re.findall(r'href="([^"#]+)"', block))
        links = re.findall(r'href="([^"#]+)"', menu)
        self.assertGreater(len(links), 12)
        for url in links:
            with self.subTest(url):
                cache.clear()
                if self.superuser:
                    self.enter_hospital()  # the institution list leaves it
                self.assertMarks(url, url, url in nested)

    def test_each_item_marks_itself(self):
        self.superuser = False
        self.client.force_login(self.make_user('admin', user_type=UserType.ADMIN))
        self.check_every_item()

    def test_each_item_marks_itself_for_a_super_admin(self):
        self.superuser = True
        self.login_super_admin()
        self.check_every_item()

    def test_related_pages_mark_their_item(self):
        self.assertMarks(
            reverse('manage-patients-filtered', args=['discharged']), reverse('manage-patients'), False)
        self.assertMarks(
            reverse('assessment-manager-normal'), reverse('assessment-manager'), True)
        self.assertMarks(reverse('video:manager-new-only'), reverse('video:manager'), True)
        admin = self.make_user('admin', user_type=UserType.ADMIN)
        self.client.force_login(admin)
        self.assertMarks(
            reverse('admin-user-edit', args=[self.user.pk]), reverse('admin-user-list'), True)

    def test_no_stray_character_under_the_position(self):
        html = self.html('home')
        panel = html[html.index('user-panel'):html.index('nav-sidebar')]
        self.assertNotRegex(panel, r'</small>\s*>')
