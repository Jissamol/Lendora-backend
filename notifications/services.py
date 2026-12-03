from datetime import timedelta

from django.contrib.contenttypes.models import ContentType
from django.db.models import Q
from django.utils import timezone

from .models import Notification


def create_notification(
    *,
    user,
    title,
    message,
    notification_type,
    related_object=None,
    link='',
    dedupe_key='',
):
    content_type = None
    object_id = None
    if related_object is not None:
        content_type = ContentType.objects.get_for_model(related_object, for_concrete_model=False)
        object_id = related_object.pk
    values = {
        'title': title,
        'message': message,
        'notification_type': notification_type,
        'related_content_type': content_type,
        'related_object_id': object_id,
        'link': link,
    }
    if dedupe_key:
        notification, _ = Notification.objects.get_or_create(
            user=user,
            dedupe_key=dedupe_key,
            defaults=values,
        )
        return notification
    return Notification.objects.create(user=user, **values)


def create_borrowing_reminders():
    from resources.borrowing_views import refresh_request_statuses
    from resources.models import BorrowRequest

    today = timezone.localdate()
    due_requests = BorrowRequest.objects.filter(
        status__in=(BorrowRequest.Status.APPROVED, BorrowRequest.Status.ACTIVE),
    ).filter(
        Q(start_date__lte=today)
        | Q(expected_return_date__lt=today)
    )
    refresh_request_statuses(due_requests)

    upcoming = BorrowRequest.objects.filter(
        status=BorrowRequest.Status.ACTIVE,
        expected_return_date=today + timedelta(days=1),
    ).select_related('resource', 'resource__owner', 'borrower')
    for borrow_request in upcoming:
        borrower_name = borrow_request.borrower.get_full_name().strip() or 'The borrower'
        recipient_messages = (
            (
                borrow_request.borrower,
                f'{borrow_request.resource.title} is due back tomorrow. Contact the lender to coordinate the return.',
            ),
            (
                borrow_request.resource.owner,
                f'{borrow_request.resource.title}, borrowed by {borrower_name}, is due back tomorrow.',
            ),
        )
        for user, message in recipient_messages:
            create_notification(
                user=user,
                title='Return due tomorrow',
                message=message,
                notification_type=Notification.Type.UPCOMING_RETURN,
                related_object=borrow_request,
                link=f'/borrow-requests/{borrow_request.pk}',
                dedupe_key=f'borrow-request:{borrow_request.pk}:upcoming-return',
            )
