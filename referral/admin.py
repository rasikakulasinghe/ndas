from django.contrib import admin
from referral.models import ReferralSent, ReferralReceived, ReferralMessage


class ReadOnlyAdmin(admin.ModelAdmin):
    """
    A referral is a pair of records that must agree, and its snapshot and
    messages are a clinical record: Django admin may only look at them.
    """

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(ReferralSent)
class ReferralSentAdmin(ReadOnlyAdmin):
    list_display = ['referral_uuid', 'from_institution', 'to_institution', 'status', 'created_at']
    list_filter = ['status', 'from_institution']


@admin.register(ReferralReceived)
class ReferralReceivedAdmin(ReadOnlyAdmin):
    list_display = ['referral_uuid', 'from_institution', 'to_institution', 'status', 'created_at']
    list_filter = ['status', 'to_institution']


@admin.register(ReferralMessage)
class ReferralMessageAdmin(ReadOnlyAdmin):
    list_display = ['referral_uuid', 'sender', 'message_type', 'created_at']
