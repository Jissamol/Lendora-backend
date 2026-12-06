from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Lower

from .storage import PrivateReportEvidenceStorage
from .validators import validate_approximate_location


class Category(models.Model):
    name = models.CharField(max_length=100)
    description = models.TextField(blank=True)
    image = models.ImageField(upload_to='resources/categories/', blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ('name',)
        constraints = [
            models.UniqueConstraint(Lower('name'), name='unique_category_name_ci'),
        ]

    def __str__(self):
        return self.name


class Resource(models.Model):
    class Condition(models.TextChoices):
        NEW = 'new', 'New'
        LIKE_NEW = 'like_new', 'Like New'
        GOOD = 'good', 'Good'
        FAIR = 'fair', 'Fair'

    class Availability(models.TextChoices):
        AVAILABLE = 'available', 'Available'
        UNAVAILABLE = 'unavailable', 'Unavailable'
        PENDING = 'pending', 'Pending'
        BORROWED = 'borrowed', 'Borrowed'

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='resources',
    )
    title = models.CharField(max_length=160)
    description = models.TextField()
    category = models.ForeignKey(
        Category,
        on_delete=models.PROTECT,
        related_name='resources',
    )
    condition = models.CharField(max_length=12, choices=Condition.choices)
    location = models.CharField(max_length=180, validators=[validate_approximate_location])
    tags = models.JSONField(default=list, blank=True)
    city = models.CharField(max_length=100, blank=True)
    state = models.CharField(max_length=100, blank=True)
    latitude = models.DecimalField(max_digits=9, decimal_places=6, blank=True, null=True, db_index=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, blank=True, null=True, db_index=True)
    availability_status = models.CharField(
        max_length=12,
        choices=Availability.choices,
        default=Availability.AVAILABLE,
    )
    minimum_lending_days = models.PositiveSmallIntegerField(blank=True, null=True)
    maximum_lending_days = models.PositiveSmallIntegerField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ('-created_at',)
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(minimum_lending_days__isnull=True)
                    | Q(maximum_lending_days__isnull=True)
                    | Q(minimum_lending_days__lte=F('maximum_lending_days'))
                ),
                name='resource_lending_period_ordered',
            ),
            models.CheckConstraint(
                condition=(
                    Q(latitude__isnull=True, longitude__isnull=True)
                    | Q(latitude__isnull=False, longitude__isnull=False)
                ),
                name='resource_coordinates_paired',
            ),
            models.CheckConstraint(
                condition=Q(latitude__isnull=True) | Q(latitude__gte=-90, latitude__lte=90),
                name='resource_latitude_in_range',
            ),
            models.CheckConstraint(
                condition=Q(longitude__isnull=True) | Q(longitude__gte=-180, longitude__lte=180),
                name='resource_longitude_in_range',
            ),
        ]
        indexes = [
            models.Index(
                fields=('availability_status', '-created_at'),
                name='resource_avail_recent_idx',
            ),
        ]

    def __str__(self):
        return self.title


class BorrowRequest(models.Model):
    class Status(models.TextChoices):
        PENDING = 'pending', 'Pending'
        APPROVED = 'approved', 'Approved'
        REJECTED = 'rejected', 'Rejected'
        CANCELLED = 'cancelled', 'Cancelled'
        ACTIVE = 'active', 'Active'
        RETURN_REQUESTED = 'return_requested', 'Return requested'
        COMPLETED = 'completed', 'Completed'
        OVERDUE = 'overdue', 'Overdue'

    resource = models.ForeignKey(
        Resource,
        on_delete=models.CASCADE,
        related_name='borrow_requests',
    )
    borrower = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='borrow_requests',
    )
    start_date = models.DateField()
    expected_return_date = models.DateField()
    message = models.TextField(max_length=1000)
    purpose = models.CharField(max_length=500, blank=True)
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ('-created_at',)
        constraints = [
            models.CheckConstraint(
                condition=Q(expected_return_date__gt=F('start_date')),
                name='borrow_request_return_after_start',
            ),
            models.UniqueConstraint(
                fields=('resource', 'borrower'),
                condition=Q(status__in=(
                    'pending',
                    'approved',
                    'active',
                    'return_requested',
                    'overdue',
                )),
                name='unique_open_borrow_request',
            ),
        ]
        indexes = [
            models.Index(
                fields=('borrower', '-created_at'),
                name='borrow_borrower_created_idx',
            ),
            models.Index(
                fields=('status', 'expected_return_date'),
                name='borrow_status_return_idx',
            ),
        ]

    def __str__(self):
        return f'{self.borrower} requests {self.resource}'


class CommunityActivityEvent(models.Model):
    class EventType(models.TextChoices):
        RESOURCE_LISTED = 'resource_listed', 'Resource listed'
        BORROWING_COMPLETED = 'borrowing_completed', 'Borrowing completed'
        RESOURCE_AVAILABLE_AGAIN = 'resource_available_again', 'Resource available again'

    event_type = models.CharField(max_length=32, choices=EventType.choices)
    resource = models.ForeignKey(
        Resource,
        on_delete=models.CASCADE,
        related_name='community_activity_events',
    )
    borrow_request = models.ForeignKey(
        BorrowRequest,
        on_delete=models.CASCADE,
        related_name='community_activity_events',
        blank=True,
        null=True,
    )
    occurred_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ('-occurred_at', '-pk')
        indexes = [
            models.Index(fields=('event_type', '-occurred_at'), name='community_event_type_date_idx'),
        ]

    def __str__(self):
        return f'{self.get_event_type_display()} for resource {self.resource_id}'


class UserReview(models.Model):
    borrow_request = models.ForeignKey(
        BorrowRequest,
        on_delete=models.CASCADE,
        related_name='participant_reviews',
    )
    reviewer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='given_reviews',
    )
    reviewee = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='received_reviews',
    )
    rating = models.PositiveSmallIntegerField()
    comment = models.TextField(max_length=2000, blank=True)
    is_visible = models.BooleanField(default=True)
    moderation_note = models.CharField(max_length=500, blank=True)
    moderator = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name='moderated_user_reviews',
        blank=True,
        null=True,
    )
    moderated_at = models.DateTimeField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ('-created_at', '-pk')
        constraints = [
            models.UniqueConstraint(
                fields=('borrow_request', 'reviewer'),
                name='unique_participant_review_per_request',
            ),
            models.CheckConstraint(
                condition=Q(rating__gte=1, rating__lte=5),
                name='participant_review_rating_range',
            ),
            models.CheckConstraint(
                condition=~Q(reviewer=F('reviewee')),
                name='participant_review_not_self',
            ),
        ]
        indexes = [
            models.Index(
                fields=('reviewee', 'is_visible', '-created_at'),
                name='user_review_profile_idx',
            ),
        ]

    def __str__(self):
        return f'{self.rating}-star review of {self.reviewee}'


class UserReviewReport(models.Model):
    class Status(models.TextChoices):
        OPEN = 'open', 'Open'
        REVIEWED = 'reviewed', 'Reviewed'
        RESOLVED = 'resolved', 'Resolved'

    review = models.ForeignKey(
        UserReview,
        on_delete=models.CASCADE,
        related_name='reports',
    )
    reporter = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='user_review_reports',
    )
    reason = models.CharField(max_length=160)
    details = models.TextField(max_length=1000, blank=True)
    status = models.CharField(
        max_length=12,
        choices=Status.choices,
        default=Status.OPEN,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ('-created_at', '-pk')
        constraints = [
            models.UniqueConstraint(
                fields=('review', 'reporter'),
                name='unique_review_report_per_user',
            ),
        ]

    def __str__(self):
        return f'Report for review {self.review_id}'


class Favorite(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='resource_favorites',
    )
    resource = models.ForeignKey(
        Resource,
        on_delete=models.CASCADE,
        related_name='favorites',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ('-created_at',)
        constraints = [
            models.UniqueConstraint(fields=('user', 'resource'), name='unique_user_resource_favorite'),
        ]

    def __str__(self):
        return f'{self.user} saved {self.resource}'


class ResourceImage(models.Model):
    resource = models.ForeignKey(
        Resource,
        on_delete=models.CASCADE,
        related_name='images',
    )
    image = models.ImageField(upload_to='resources/images/%Y/%m/')
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ('uploaded_at', 'pk')

    def __str__(self):
        return f'Image for {self.resource.title}'


class ResourceReview(models.Model):
    resource = models.ForeignKey(
        Resource,
        on_delete=models.CASCADE,
        related_name='reviews',
    )
    reviewer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='resource_reviews',
    )
    rating = models.PositiveSmallIntegerField()
    comment = models.TextField(max_length=2000, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ('-created_at',)
        constraints = [
            models.UniqueConstraint(
                fields=('resource', 'reviewer'),
                name='unique_resource_review_per_user',
            ),
            models.CheckConstraint(
                condition=Q(rating__gte=1, rating__lte=5),
                name='resource_review_rating_range',
            ),
        ]

    def __str__(self):
        return f'{self.rating}-star review for {self.resource}'


class ResourceReport(models.Model):
    class Status(models.TextChoices):
        PENDING = 'pending', 'Pending'
        UNDER_REVIEW = 'under_review', 'Under review'
        REJECTED = 'rejected', 'Rejected'
        OPEN = 'open', 'Open'
        REVIEWED = 'reviewed', 'Reviewed'
        RESOLVED = 'resolved', 'Resolved'
        DISMISSED = 'dismissed', 'Dismissed'

    class Category(models.TextChoices):
        INAPPROPRIATE_LISTING = 'inappropriate_listing', 'Inappropriate listing'
        MISLEADING_LISTING = 'misleading_listing', 'Misleading listing'
        SUSPICIOUS_ACCOUNT = 'suspicious_account', 'Fake or suspicious account'
        DAMAGED_RESOURCE = 'damaged_resource', 'Damaged resource'
        NON_RETURN = 'non_return', 'Borrowed resource not returned'
        MISCONDUCT = 'misconduct', 'Misconduct during a transaction'
        OTHER = 'other', 'Other platform issue'

    resource = models.ForeignKey(
        Resource,
        on_delete=models.SET_NULL,
        related_name='reports',
        blank=True,
        null=True,
    )
    reported_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name='reports_against',
        blank=True,
        null=True,
    )
    borrow_request = models.ForeignKey(
        'BorrowRequest',
        on_delete=models.SET_NULL,
        related_name='reports',
        blank=True,
        null=True,
    )
    resource_title = models.CharField(max_length=160, blank=True)
    reporter = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='resource_reports',
    )
    category = models.CharField(
        max_length=32,
        choices=Category.choices,
        default=Category.INAPPROPRIATE_LISTING,
    )
    reason = models.CharField(max_length=120)
    details = models.TextField(max_length=1000, blank=True)
    status = models.CharField(
        max_length=16,
        choices=Status.choices,
        default=Status.OPEN,
    )
    is_legacy_listing_report = models.BooleanField(default=True)
    moderation_note = models.TextField(max_length=1000, blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name='reviewed_resource_reports',
        blank=True,
        null=True,
    )
    reviewed_at = models.DateTimeField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ('-created_at',)
        indexes = [
            models.Index(
                fields=('reporter', '-created_at'),
                name='reporter_reports_created_idx',
            ),
            models.Index(
                fields=('is_legacy_listing_report', 'status', '-created_at'),
                name='report_legacy_status_idx',
            ),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=('resource', 'reporter'),
                name='unique_resource_report_per_user',
                condition=Q(is_legacy_listing_report=True),
            ),
            models.UniqueConstraint(
                fields=('resource', 'reporter'),
                name='unique_community_report_per_resource_user',
                condition=Q(is_legacy_listing_report=False),
            ),
        ]

    def __str__(self):
        return f'Report for {self.resource_title or self.resource_id or "removed resource"}'


# Report is the shared reporting model; ResourceReport remains as a compatibility alias.
Report = ResourceReport


class ReportEvidence(models.Model):
    report = models.ForeignKey(
        ResourceReport,
        on_delete=models.CASCADE,
        related_name='evidence',
    )
    image = models.ImageField(
        upload_to='%Y/%m/',
        storage=PrivateReportEvidenceStorage(),
    )
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ('uploaded_at', 'pk')

    def __str__(self):
        return f'Evidence for report {self.report_id}'
