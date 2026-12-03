from django.db.models.signals import post_delete, post_save, pre_save
from django.dispatch import receiver

from .models import (
    BorrowRequest,
    Category,
    CommunityActivityEvent,
    ReportEvidence,
    Resource,
    ResourceImage,
)


@receiver(post_delete, sender=Category)
def remove_category_image(sender, instance, **kwargs):
    if instance.image:
        instance.image.delete(save=False)


@receiver(post_delete, sender=ResourceImage)
def remove_resource_image(sender, instance, **kwargs):
    if instance.image:
        instance.image.delete(save=False)


@receiver(post_delete, sender=ReportEvidence)
def remove_report_evidence(sender, instance, **kwargs):
    if instance.image:
        instance.image.delete(save=False)


@receiver(pre_save, sender=Resource)
def capture_resource_availability(sender, instance, **kwargs):
    if instance.pk:
        instance._previous_availability_status = sender.objects.filter(
            pk=instance.pk,
        ).values_list('availability_status', flat=True).first()
    else:
        instance._previous_availability_status = None


@receiver(post_save, sender=Resource)
def record_resource_activity(sender, instance, created, **kwargs):
    if created and instance.availability_status == Resource.Availability.AVAILABLE:
        event_type = CommunityActivityEvent.EventType.RESOURCE_LISTED
    elif (
        not created
        and instance._previous_availability_status != Resource.Availability.AVAILABLE
        and instance.availability_status == Resource.Availability.AVAILABLE
    ):
        event_type = CommunityActivityEvent.EventType.RESOURCE_AVAILABLE_AGAIN
    else:
        return

    CommunityActivityEvent.objects.create(resource=instance, event_type=event_type)


@receiver(pre_save, sender=BorrowRequest)
def capture_borrow_request_status(sender, instance, **kwargs):
    if instance.pk:
        instance._previous_status = sender.objects.filter(
            pk=instance.pk,
        ).values_list('status', flat=True).first()
    else:
        instance._previous_status = None


@receiver(post_save, sender=BorrowRequest)
def record_completed_borrowing(sender, instance, created, **kwargs):
    if (
        not created
        and instance._previous_status != BorrowRequest.Status.COMPLETED
        and instance.status == BorrowRequest.Status.COMPLETED
    ):
        CommunityActivityEvent.objects.create(
            event_type=CommunityActivityEvent.EventType.BORROWING_COMPLETED,
            resource=instance.resource,
            borrow_request=instance,
        )
