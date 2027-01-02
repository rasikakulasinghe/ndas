"""
Old per-user subscription rows and the global one (code review finding F-216).

Migration 0004 made one row for each user and 0005 removed only the user
column, so a database older than that still holds the extra rows.
"""
from datetime import date

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from users.models import Subscription

FORM = {
    'subscription_type': 'free', 'status': 'active', 'start_date': '2025-11-09',
    'duration_days': 30, 'billing_amount': '0.00', 'grace_period_days': 7, 'notes': 'LEFTOVER',
}


@override_settings(STORAGES={
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
})
class LeftoverSubscriptionTest(TestCase):
    def setUp(self):
        self.client.force_login(get_user_model().objects.create_superuser(
            username='sub_su', password='x', mobile_primary='0770000897'))
        # bulk_create() skips save(), like the migration that made these rows
        Subscription.objects.bulk_create([
            Subscription(pk=1, start_date=date(2026, 12, 1), duration_days=365, notes='GLOBAL'),
            Subscription(pk=2, start_date=date(2025, 11, 9), duration_days=30, notes='LEFTOVER'),
        ])

    def assert_rows_unchanged(self):
        self.assertEqual(
            list(Subscription.objects.order_by('pk').values_list('pk', 'duration_days', 'notes')),
            [(1, 365, 'GLOBAL'), (2, 30, 'LEFTOVER')])

    def test_admin_lists_only_the_global_row(self):
        response = self.client.get(reverse('admin:users_subscription_changelist'))
        self.assertEqual([row.pk for row in response.context['cl'].result_list], [1])

    def test_admin_cannot_save_a_leftover_row(self):
        self.client.post(reverse('admin:users_subscription_change', args=[2]), FORM)
        self.assert_rows_unchanged()

    def test_saving_a_leftover_row_is_refused(self):
        with self.assertRaises(ValueError):
            Subscription.objects.get(pk=2).save()
        self.assert_rows_unchanged()

    def test_extending_a_leftover_row_is_refused(self):
        with self.assertRaises(ValueError):
            Subscription.objects.get(pk=2).extend_subscription(10)
        self.assert_rows_unchanged()

    def test_admin_can_add_the_global_row_when_only_leftovers_exist(self):
        Subscription.objects.filter(pk=1).delete()
        self.assertEqual(self.client.get(reverse('admin:users_subscription_add')).status_code, 200)
        self.client.post(reverse('admin:users_subscription_add'), {**FORM, 'duration_days': 365, 'notes': 'GLOBAL'})
        self.assert_rows_unchanged()

    def test_admin_cannot_add_a_second_global_row(self):
        self.assertEqual(self.client.get(reverse('admin:users_subscription_add')).status_code, 403)
