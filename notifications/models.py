from django.conf import settings
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.db import models
from django.db.models import Q


class Notification(models.Model):
    class Type(models.TextChoices):
        BORROW_REQUEST_RECEIVED = 'borrow_request_received', 'Borrow request received'
        BORROW_REQUEST_APPROVED = 'borrow_request_approved', 'Borrow request approved'
        BORROW_REQUEST_REJECTED = 'borrow_request_rejected', 'Borrow request rejected'
        BORROW_REQUEST_CANCELLED = 'borrow_request_cancelled', 'Borrow request cancelled'
        COLLECTION_CONFIRMED = 'collection_confirmed', 'Collection confirmed'
        RETURN_REQUEST_RECEIVED = 'return_request_received', 'Return request received'
        ITEM_RETURNED = 'item_returned', 'Item returned'
        UPCOMING_RETURN = 'upcoming_return', 'Upcoming return date'
        OVERDUE_RESOURCE = 'overdue_resource', 'Overdue resource'
        NEW_REVIEW = 'new_review', 'New review received'
        REVIEW_REPORTED = 'review_reported', 'Review reported'
        RESOURCE_REPORTED = 'resource_reported', 'Resource listing reported'
        REPORT_RECEIVED = 'report_received', 'Platform report received'
        REPORT_STATUS_UPDATED = 'report_status_updated', 'Report status updated'

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='notifications',
    )
    title = models.CharField(max_length=160)
    message = models.TextField(max_length=1000)
    notification_type = models.CharField(max_length=32, choices=Type.choices)
    related_content_type = models.ForeignKey(
        ContentType,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name='+',
    )
    related_object_id = models.PositiveBigIntegerField(blank=True, null=True)
    related_object = GenericForeignKey('related_content_type', 'related_object_id')
    link = models.CharField(max_length=300, blank=True)
    dedupe_key = models.CharField(max_length=180, blank=True)
    is_read = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ('-created_at', '-pk')
        indexes = [
            models.Index(
                fields=('user', 'is_read', '-created_at'),
                name='notification_user_read_idx',
            ),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=('user', 'dedupe_key'),
                condition=~Q(dedupe_key=''),
                name='unique_notification_dedupe',
            ),
            models.CheckConstraint(
                condition=(
                    Q(related_content_type__isnull=True, related_object_id__isnull=True)
                    | Q(related_content_type__isnull=False, related_object_id__isnull=False)
                ),
                name='notification_related_object_paired',
            ),
        ]

    def __str__(self):
        return f'{self.title} for {self.user}'
