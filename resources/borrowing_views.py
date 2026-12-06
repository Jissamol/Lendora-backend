from django.db import IntegrityError, transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import generics, status
from rest_framework.exceptions import APIException, PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import BorrowRequest, Resource
from .serializers import BorrowRequestSerializer
from notifications.models import Notification
from notifications.services import create_notification


OPEN_REQUEST_STATUSES = (
    BorrowRequest.Status.PENDING,
    BorrowRequest.Status.APPROVED,
    BorrowRequest.Status.ACTIVE,
    BorrowRequest.Status.RETURN_REQUESTED,
    BorrowRequest.Status.OVERDUE,
)
BOOKED_STATUSES = (
    BorrowRequest.Status.APPROVED,
    BorrowRequest.Status.ACTIVE,
    BorrowRequest.Status.RETURN_REQUESTED,
    BorrowRequest.Status.OVERDUE,
)


class RequestConflict(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = 'These dates overlap another approved borrowing for this resource.'
    default_code = 'booking_conflict'


def refresh_request_statuses(queryset):
    today = timezone.localdate()
    now = timezone.now()
    resources_to_mark_borrowed = set()
    candidates = queryset.filter(
        Q(status__in=(
            BorrowRequest.Status.ACTIVE,
            BorrowRequest.Status.RETURN_REQUESTED,
            BorrowRequest.Status.OVERDUE,
        ))
        | Q(
            status=BorrowRequest.Status.APPROVED,
            expected_return_date__lt=today,
        )
    ).order_by().values_list(
        'pk', 'status', 'expected_return_date', 'resource_id',
    )
    for request_id, current_status, return_date, resource_id in candidates.iterator(chunk_size=1000):
        updated_status = current_status
        if current_status == BorrowRequest.Status.APPROVED and return_date < today:
            updated_status = BorrowRequest.Status.CANCELLED
        elif current_status == BorrowRequest.Status.ACTIVE and return_date < today:
            updated_status = BorrowRequest.Status.OVERDUE

        if updated_status != current_status:
            with transaction.atomic():
                changed = BorrowRequest.objects.filter(
                    pk=request_id,
                    status=current_status,
                ).update(status=updated_status, updated_at=now)
                if changed:
                    borrow_request = BorrowRequest.objects.select_related(
                        'resource',
                        'resource__owner',
                        'borrower',
                    ).get(pk=request_id)
                    if updated_status == BorrowRequest.Status.CANCELLED:
                        for user in (borrow_request.borrower, borrow_request.resource.owner):
                            create_notification(
                                user=user,
                                title='Collection was not confirmed',
                                message=(
                                    f'The approved borrowing for {borrow_request.resource.title} '
                                    'expired before collection was confirmed.'
                                ),
                                notification_type=Notification.Type.BORROW_REQUEST_CANCELLED,
                                related_object=borrow_request,
                                link=f'/borrow-requests/{request_id}',
                                dedupe_key=f'borrow-request:{request_id}:collection-expired:{user.pk}',
                            )
                    elif updated_status == BorrowRequest.Status.OVERDUE:
                        for user, message in (
                            (
                                borrow_request.borrower,
                                f'{borrow_request.resource.title} is overdue. Please arrange its return.',
                            ),
                            (
                                borrow_request.resource.owner,
                                f'{borrow_request.resource.title} has not been returned by the expected date.',
                            ),
                        ):
                            create_notification(
                                user=user,
                                title='Resource is overdue',
                                message=message,
                                notification_type=Notification.Type.OVERDUE_RESOURCE,
                                related_object=borrow_request,
                                link=f'/borrow-requests/{request_id}',
                                dedupe_key=f'borrow-request:{request_id}:overdue:{user.pk}',
                            )
        if updated_status in (
            BorrowRequest.Status.ACTIVE,
            BorrowRequest.Status.RETURN_REQUESTED,
            BorrowRequest.Status.OVERDUE,
        ):
            resources_to_mark_borrowed.add(resource_id)
    if resources_to_mark_borrowed:
        Resource.objects.filter(
            pk__in=resources_to_mark_borrowed,
            availability_status=Resource.Availability.AVAILABLE,
        ).update(
            availability_status=Resource.Availability.BORROWED,
            updated_at=now,
        )


def request_queryset():
    return BorrowRequest.objects.select_related(
        'resource',
        'resource__owner',
        'resource__category',
        'borrower',
    ).prefetch_related('resource__images')


def apply_request_group(request, queryset):
    group = request.query_params.get('group')
    if group == 'open':
        return queryset.filter(status=BorrowRequest.Status.PENDING)
    if group == 'loans':
        return queryset.filter(status__in=(
            BorrowRequest.Status.APPROVED,
            BorrowRequest.Status.ACTIVE,
            BorrowRequest.Status.RETURN_REQUESTED,
            BorrowRequest.Status.OVERDUE,
        ))
    if group == 'history':
        return queryset.filter(status__in=(
            BorrowRequest.Status.REJECTED,
            BorrowRequest.Status.CANCELLED,
            BorrowRequest.Status.COMPLETED,
        ))
    if group:
        raise ValidationError({'group': 'Choose open, loans, or history.'})
    return queryset


def serialized_request(request, borrow_request):
    return BorrowRequestSerializer(
        borrow_request,
        context={'request': request},
    ).data


class BorrowRequestListCreateView(generics.ListCreateAPIView):
    serializer_class = BorrowRequestSerializer
    permission_classes = (IsAuthenticated,)

    def get_queryset(self):
        queryset = request_queryset().filter(borrower=self.request.user)
        refresh_request_statuses(queryset)
        return apply_request_group(self.request, queryset)

    def perform_create(self, serializer):
        try:
            with transaction.atomic():
                resource = Resource.objects.select_for_update().get(
                    pk=serializer.validated_data['resource'].pk,
                )
                can_request_borrowed = (
                    resource.availability_status == Resource.Availability.BORROWED
                    and BorrowRequest.objects.filter(
                        resource=resource,
                        status__in=BOOKED_STATUSES,
                    ).exists()
                )
                if resource.availability_status != Resource.Availability.AVAILABLE and not can_request_borrowed:
                    raise ValidationError({
                        'resource_id': 'This resource is not currently available.',
                    })
                borrow_request = serializer.save(resource=resource, borrower=self.request.user)
                create_notification(
                    user=resource.owner,
                    title='New borrow request',
                    message=f'A neighbor requested to borrow {resource.title}.',
                    notification_type=Notification.Type.BORROW_REQUEST_RECEIVED,
                    related_object=borrow_request,
                    link=f'/borrow-requests/{borrow_request.pk}',
                )
        except IntegrityError as error:
            raise ValidationError({
                'resource_id': 'You already have an open request for this resource.',
            }) from error


class IncomingBorrowRequestListView(generics.ListAPIView):
    serializer_class = BorrowRequestSerializer
    permission_classes = (IsAuthenticated,)

    def get_queryset(self):
        queryset = request_queryset().filter(resource__owner=self.request.user)
        refresh_request_statuses(queryset)
        return apply_request_group(self.request, queryset)


class BorrowRequestDetailView(generics.RetrieveAPIView):
    serializer_class = BorrowRequestSerializer
    permission_classes = (IsAuthenticated,)
    queryset = request_queryset()

    def get_queryset(self):
        if self.request.user.is_staff or self.request.user.is_superuser:
            queryset = self.queryset
        else:
            queryset = self.queryset.filter(
                Q(borrower=self.request.user) | Q(resource__owner=self.request.user),
            )
        refresh_request_statuses(queryset)
        return queryset


class BorrowRequestActionView(APIView):
    permission_classes = (IsAuthenticated,)

    def post(self, request, request_id, action):
        if action not in ('approve', 'reject', 'complete', 'cancel', 'start', 'return'):
            raise ValidationError({'action': 'Unknown borrowing request action.'})
        visible_request = get_object_or_404(
            BorrowRequest.objects.select_related('resource'),
            Q(borrower=request.user) | Q(resource__owner=request.user),
            pk=request_id,
        )
        owner_action = action in ('approve', 'reject', 'complete')
        if owner_action and visible_request.resource.owner_id != request.user.pk:
            raise PermissionDenied('Only the resource owner can perform this action.')
        if not owner_action and visible_request.borrower_id != request.user.pk:
            raise PermissionDenied('Only the borrower can perform this action.')

        with transaction.atomic():
            resource = Resource.objects.select_for_update().get(
                pk=visible_request.resource_id,
            )
            borrow_request = BorrowRequest.objects.select_for_update().get(
                pk=visible_request.pk,
            )
            today = timezone.localdate()
            notifications = []

            if action == 'approve':
                if borrow_request.status != BorrowRequest.Status.PENDING:
                    raise ValidationError({'status': 'Only pending requests can be approved.'})
                existing_bookings = BorrowRequest.objects.filter(
                    resource=resource,
                    status__in=BOOKED_STATUSES,
                )
                if (
                    resource.availability_status != Resource.Availability.AVAILABLE
                    and not (
                        resource.availability_status == Resource.Availability.BORROWED
                        and existing_bookings.exists()
                    )
                ):
                    raise ValidationError({
                        'resource': 'This resource is no longer available.',
                    })
                overlaps = existing_bookings.filter(
                    start_date__lte=borrow_request.expected_return_date,
                    expected_return_date__gte=borrow_request.start_date,
                ).exclude(pk=borrow_request.pk)
                if overlaps.exists():
                    raise RequestConflict()
                borrow_request.status = BorrowRequest.Status.APPROVED
                notifications.append((
                    borrow_request.borrower,
                    Notification.Type.BORROW_REQUEST_APPROVED,
                    'Borrow request approved',
                    f'Your request to borrow {resource.title} was approved.',
                ))
            elif action == 'reject':
                if borrow_request.status != BorrowRequest.Status.PENDING:
                    raise ValidationError({'status': 'Only pending requests can be rejected.'})
                borrow_request.status = BorrowRequest.Status.REJECTED
                notifications.append((
                    borrow_request.borrower,
                    Notification.Type.BORROW_REQUEST_REJECTED,
                    'Borrow request declined',
                    f'Your request to borrow {resource.title} was declined.',
                ))
            elif action == 'cancel':
                if borrow_request.status != BorrowRequest.Status.PENDING:
                    raise ValidationError({'status': 'Only pending requests can be cancelled.'})
                borrow_request.status = BorrowRequest.Status.CANCELLED
                notifications.append((
                    resource.owner,
                    Notification.Type.BORROW_REQUEST_CANCELLED,
                    'Borrow request cancelled',
                    f'The request to borrow {resource.title} was cancelled.',
                ))
            elif action == 'start':
                if borrow_request.status != BorrowRequest.Status.APPROVED:
                    raise ValidationError({'status': 'Only approved requests can be started.'})
                if borrow_request.start_date > today:
                    raise ValidationError({
                        'start_date': 'The borrowing cannot start before its requested start date.',
                    })
                if borrow_request.expected_return_date < today:
                    raise ValidationError({
                        'expected_return_date': (
                            'The requested borrowing period has ended. Please submit a new request.'
                        ),
                    })
                if BorrowRequest.objects.filter(
                    resource=resource,
                    status__in=(
                        BorrowRequest.Status.ACTIVE,
                        BorrowRequest.Status.RETURN_REQUESTED,
                        BorrowRequest.Status.OVERDUE,
                    ),
                ).exclude(pk=borrow_request.pk).exists():
                    raise ValidationError({
                        'status': 'This resource is currently held by another active borrowing.',
                    })
                borrow_request.status = BorrowRequest.Status.ACTIVE
                resource.availability_status = Resource.Availability.BORROWED
                resource.save(update_fields=('availability_status', 'updated_at'))
                notifications.extend((
                    (
                        borrow_request.borrower,
                        Notification.Type.COLLECTION_CONFIRMED,
                        'Collection confirmed',
                        f'Your borrowing period for {resource.title} has started.',
                    ),
                    (
                        resource.owner,
                        Notification.Type.COLLECTION_CONFIRMED,
                        'Collection confirmed',
                        f'The borrowing period for {resource.title} has started.',
                    ),
                ))
            elif action == 'return':
                if borrow_request.status not in (
                    BorrowRequest.Status.ACTIVE,
                    BorrowRequest.Status.OVERDUE,
                ):
                    raise ValidationError({
                        'status': 'Only active or overdue borrowings can be returned.',
                    })
                borrow_request.status = BorrowRequest.Status.RETURN_REQUESTED
                notifications.append((
                    resource.owner,
                    Notification.Type.RETURN_REQUEST_RECEIVED,
                    'Return requested',
                    f'The borrower has requested to return {resource.title}.',
                ))
            elif action == 'complete':
                if borrow_request.status != BorrowRequest.Status.RETURN_REQUESTED:
                    raise ValidationError({
                        'status': 'Only return-requested borrowings can be completed.',
                    })
                borrow_request.status = BorrowRequest.Status.COMPLETED
                notifications.append((
                    borrow_request.borrower,
                    Notification.Type.ITEM_RETURNED,
                    'Item marked returned',
                    f'The lender confirmed that {resource.title} was returned.',
                ))
                if resource.availability_status == Resource.Availability.BORROWED:
                    resource.availability_status = Resource.Availability.AVAILABLE
                    resource.save(update_fields=('availability_status', 'updated_at'))
            else:
                raise ValidationError({'action': 'Unknown borrowing request action.'})

            borrow_request.save(update_fields=('status', 'updated_at'))
            for user, notification_type, title, message in notifications:
                create_notification(
                    user=user,
                    title=title,
                    message=message,
                    notification_type=notification_type,
                    related_object=borrow_request,
                    link=f'/borrow-requests/{borrow_request.pk}',
                )
            refresh_request_statuses(
                BorrowRequest.objects.filter(pk=borrow_request.pk),
            )
            borrow_request.refresh_from_db()

        return Response(serialized_request(request, borrow_request), status=status.HTTP_200_OK)
