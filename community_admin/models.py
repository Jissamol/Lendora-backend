from django.conf import settings
from django.db import models
from django.db.models import Q

from resources.models import BorrowRequest


class BorrowingDispute(models.Model):
    class Status(models.TextChoices):
        OPEN = 'open', 'Open'
        INVESTIGATING = 'investigating', 'Investigating'
        RESOLVED = 'resolved', 'Resolved'
        DISMISSED = 'dismissed', 'Dismissed'

    CONDITION_CHOICES = (
        ('new', 'New'),
        ('like_new', 'Like new'),
        ('good', 'Good'),
        ('fair', 'Fair'),
        ('damaged', 'Damaged'),
        ('missing', 'Missing'),
    )

    borrow_request = models.ForeignKey(
        BorrowRequest,
        on_delete=models.CASCADE,
        related_name='disputes',
    )
    reporter = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='reported_borrowing_disputes',
    )
    subject = models.CharField(max_length=160)
    description = models.TextField(max_length=2000)
    condition_before = models.CharField(max_length=16, blank=True)
    condition_after = models.CharField(max_length=16, blank=True)
    status = models.CharField(
        max_length=16,
        choices=Status.choices,
        default=Status.OPEN,
    )
    resolution = models.TextField(max_length=2000, blank=True)
    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name='resolved_borrowing_disputes',
        blank=True,
        null=True,
    )
    resolved_at = models.DateTimeField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ('-created_at', '-pk')
        constraints = [
            models.UniqueConstraint(
                fields=('borrow_request', 'reporter'),
                name='unique_dispute_reporter_per_borrow_request',
            ),
            models.CheckConstraint(
                condition=(
                    Q(condition_before__in=('new', 'like_new', 'good', 'fair', 'damaged', 'missing'))
                    | Q(condition_before='')
                ),
                name='dispute_condition_before_valid',
            ),
            models.CheckConstraint(
                condition=(
                    Q(condition_after__in=('new', 'like_new', 'good', 'fair', 'damaged', 'missing'))
                    | Q(condition_after='')
                ),
                name='dispute_condition_after_valid',
            ),
        ]

    def __str__(self):
        return f'{self.subject} (request {self.borrow_request_id})'


class AdminActionLog(models.Model):
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name='community_admin_actions',
        blank=True,
        null=True,
    )
    action = models.CharField(max_length=60)
    target_type = models.CharField(max_length=60)
    target_id = models.CharField(max_length=64, blank=True)
    summary = models.CharField(max_length=300)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ('-created_at', '-pk')

    def __str__(self):
        return f'{self.action}: {self.summary}'
