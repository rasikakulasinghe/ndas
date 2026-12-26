"""
referral/signals.py

Signal handlers and custom signals for referral lifecycle notifications (FR67–FR69).

All Notification.objects.create() calls live here — never in view files.
A failure is logged and never breaks the referral action.
"""
import logging
from django.db import transaction
from django.db.models.signals import post_save
from django.dispatch import receiver, Signal
from django.urls import reverse

logger = logging.getLogger(__name__)

# ── Custom signal for lifecycle status changes ─────────────────────────────
# Dispatched from referral_close() after bulk update (bulk update skips post_save).
# kwargs: referral_uuid (UUID), new_status (ReferralStatus), changed_by (User)
referral_status_changed = Signal()


def _name(institution):
    return institution.name if institution else 'another institution'


def _notify(recipient, institution, referral_uuid, notification_type, title, body, actor):
    """
    Create one notification that opens the referral thread.

    A recipient or institution that no longer exists is skipped. Each call has
    its own savepoint, so a failed insert neither rolls back the caller's
    transaction nor stops the notification of the other clinician.
    """
    from referral.models import Notification

    if recipient is None or institution is None:
        logger.warning(
            '%s for referral %s not sent: the recipient no longer exists',
            notification_type, referral_uuid,
        )
        return
    try:
        with transaction.atomic():
            Notification.objects.create(
                recipient=recipient,
                notification_type=notification_type,
                title=title[:200],
                body=body,
                link=reverse('referral:referral-thread-panel', kwargs={'referral_uuid': referral_uuid}),
                institution=institution,
                added_by=actor,
                last_edit_by=actor,
            )
        logger.info(
            '%s notification → %s (referral %s)',
            notification_type, recipient.username, referral_uuid,
        )
    except Exception as exc:
        logger.error('%s notification failed: %s', notification_type, exc, exc_info=True)


def _get_sent(referral_uuid):
    from referral.models import ReferralSent

    sent = ReferralSent.objects.filter(
        referral_uuid=referral_uuid,
    ).select_related(
        'from_clinician', 'to_clinician',
        'from_institution', 'to_institution',
    ).first()
    if sent is None:
        logger.warning('No ReferralSent for uuid=%s: nobody notified', referral_uuid)
    return sent


# ── post_save: ReferralSent — new referral received ────────────────────────
@receiver(post_save, sender='referral.ReferralSent')
def notify_referral_received(sender, instance, created, **kwargs):
    """FR67: Notify receiving clinician when a new referral arrives."""
    if not created:
        return
    from ndas.custom_codes.choice import NotificationType

    _notify(
        instance.to_clinician, instance.to_institution, instance.referral_uuid,
        NotificationType.REFERRAL_RECEIVED,
        title=f'New referral from {_name(instance.from_institution)}',
        body=instance.initial_message[:200],
        actor=instance.from_clinician,
    )


# ── post_save: ReferralMessage — reply sent ────────────────────────────────
@receiver(post_save, sender='referral.ReferralMessage')
def notify_referral_replied(sender, instance, created, **kwargs):
    """FR68: Notify the OTHER party when a reply message is saved."""
    if not created:
        return
    from ndas.custom_codes.choice import NotificationType

    sent = _get_sent(instance.referral_uuid)
    if sent is None:
        return

    # Recipient = the OTHER side's clinician. Decide sides by institution: the
    # sender may be an institution ADMIN rather than the assigned clinician.
    if instance.sender_institution_id == sent.from_institution_id:
        recipient, institution = sent.to_clinician, sent.to_institution
    else:
        recipient, institution = sent.from_clinician, sent.from_institution

    _notify(
        recipient, institution, instance.referral_uuid,
        NotificationType.REFERRAL_REPLIED,
        title=f'Reply from {_name(instance.sender_institution)}',
        body=instance.body[:200],
        actor=instance.sender,
    )


# ── Custom signal receiver: referral_status_changed — closure ──────────────
@receiver(referral_status_changed)
def notify_referral_closed(sender, referral_uuid, new_status, changed_by, **kwargs):
    """FR69: Notify both clinicians when a referral is closed."""
    from ndas.custom_codes.choice import NotificationType, ReferralStatus

    if new_status != ReferralStatus.CLOSED:
        return
    sent = _get_sent(referral_uuid)
    if sent is None:
        return

    # An institution ADMIN may have closed it on the clinician's behalf.
    closer = changed_by.get_full_name() or changed_by.username
    if changed_by == sent.from_clinician:
        sender_title = f'You closed a referral to {_name(sent.to_institution)}'
    else:
        sender_title = f'{closer} closed your referral to {_name(sent.to_institution)}'

    _notify(
        sent.to_clinician, sent.to_institution, referral_uuid,
        NotificationType.REFERRAL_CLOSED,
        title=f'Referral from {_name(sent.from_institution)} has been closed',
        body=f'{closer} closed this referral thread.',
        actor=changed_by,
    )
    _notify(
        sent.from_clinician, sent.from_institution, referral_uuid,
        NotificationType.REFERRAL_CLOSED,
        title=sender_title,
        body='No further replies can be added.',
        actor=changed_by,
    )
