from datetime import date

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.db.models.functions import TruncMonth
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import generics, serializers, status
from rest_framework.exceptions import ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from notifications.models import Notification
from notifications.services import create_notification
from resources.borrowing_views import refresh_request_statuses
from resources.models import (
    BorrowRequest,
    Category,
    CommunityActivityEvent,
    Report,
    Resource,
    ResourceReport,
)
from resources.report_serializers import AdminReportUpdateSerializer, ReportSerializer

from .models import AdminActionLog, BorrowingDispute
from .permissions import IsCommunityAdmin
from .serializers import (
    AdminActionLogSerializer,
    AdminBorrowRequestSerializer,
    AdminDisputeUpdateSerializer,
    AdminResourceReportSerializer,
    AdminResourceReportUpdateSerializer,
    AdminUserDetailSerializer,
    AdminUserListSerializer,
    BorrowingDisputeSerializer,
    DisputeCreateSerializer,
)
from .services import record_admin_action


User = get_user_model()


def _month_starts():
    current = timezone.localdate().replace(day=1)
    months = []
    for _ in range(12):
        months.append(current)
        current = current.replace(day=1)
        current = date(
            current.year - (current.month == 1),
            12 if current.month == 1 else current.month - 1,
            1,
        )
    return list(reversed(months))


def _month_counts(queryset, field):
    return {
        row['month'].strftime('%Y-%m'): row['count']
        for row in queryset.annotate(month=TruncMonth(field))
        .values('month')
        .annotate(count=Count('pk'))
    }


class CommunityActivityView(APIView):
    permission_classes = (AllowAny,)

    def get(self, request):
        refresh_request_statuses(
            BorrowRequest.objects.filter(
                status__in=(BorrowRequest.Status.APPROVED, BorrowRequest.Status.ACTIVE),
                expected_return_date__lt=timezone.localdate(),
            ),
        )
        months = _month_starts()
        start = months[0]
        active_borrowing_statuses = (
            BorrowRequest.Status.APPROVED,
            BorrowRequest.Status.ACTIVE,
            BorrowRequest.Status.RETURN_REQUESTED,
            BorrowRequest.Status.COMPLETED,
            BorrowRequest.Status.OVERDUE,
        )
        lender_ids = Resource.objects.filter(
            owner__is_active=True,
        ).values_list('owner_id', flat=True)
        borrower_ids = BorrowRequest.objects.filter(
            borrower__is_active=True,
            status__in=active_borrowing_statuses,
        ).values_list('borrower_id', flat=True)
        resource_count = Resource.objects.count()
        completed_requests = BorrowRequest.objects.filter(
            status=BorrowRequest.Status.COMPLETED,
        )

        listing_counts = _month_counts(
            Resource.objects.filter(created_at__date__gte=start),
            'created_at',
        )
        completion_counts = _month_counts(
            completed_requests.filter(updated_at__date__gte=start),
            'updated_at',
        )
        availability_counts = _month_counts(
            CommunityActivityEvent.objects.filter(
                event_type=CommunityActivityEvent.EventType.RESOURCE_AVAILABLE_AGAIN,
                occurred_at__date__gte=start,
            ),
            'occurred_at',
        )
        monthly_activity = []
        for month in months:
            label = month.strftime('%Y-%m')
            monthly_activity.append({
                'month': label,
                'listings': listing_counts.get(label, 0),
                'completed_transactions': completion_counts.get(label, 0),
                'resources_available_again': availability_counts.get(label, 0),
            })

        recent_resources = (
            Resource.objects.filter(
                availability_status=Resource.Availability.AVAILABLE,
                owner__is_active=True,
            )
            .select_related('category')
            .prefetch_related('images')
            .order_by('-created_at', '-pk')[:6]
        )
        recently_added = []
        for resource in recent_resources:
            image = next(iter(resource.images.all()), None)
            recently_added.append({
                'id': resource.pk,
                'title': resource.title,
                'category': resource.category.name,
                'condition': resource.get_condition_display(),
                'availability': resource.get_availability_status_display(),
                'created_at': resource.created_at,
                'image_url': request.build_absolute_uri(image.image.url) if image else None,
            })

        recent_completions = (
            completed_requests.select_related('resource__category')
            .order_by('-updated_at', '-pk')[:6]
        )
        recently_completed = [{
            'resource_title': borrow_request.resource.title,
            'category': borrow_request.resource.category.name,
            'completed_at': borrow_request.updated_at,
        } for borrow_request in recent_completions]

        activity_feed = []
        for resource in Resource.objects.filter(
            owner__is_active=True,
            availability_status=Resource.Availability.AVAILABLE,
        ).select_related('category').order_by('-created_at', '-pk')[:6]:
            activity_feed.append({
                'type': 'resource_listed',
                'resource_id': resource.pk,
                'resource_title': resource.title,
                'category': resource.category.name,
                'occurred_at': resource.created_at,
            })
        for borrow_request in recent_completions:
            activity_feed.append({
                'type': 'borrowing_completed',
                'resource_id': borrow_request.resource_id,
                'resource_title': borrow_request.resource.title,
                'category': borrow_request.resource.category.name,
                'occurred_at': borrow_request.updated_at,
            })
        for event in CommunityActivityEvent.objects.filter(
            event_type=CommunityActivityEvent.EventType.RESOURCE_AVAILABLE_AGAIN,
            resource__owner__is_active=True,
        ).select_related('resource__category').order_by('-occurred_at', '-pk')[:6]:
            activity_feed.append({
                'type': 'resource_available_again',
                'resource_id': event.resource_id,
                'resource_title': event.resource.title,
                'category': event.resource.category.name,
                'occurred_at': event.occurred_at,
            })
        activity_feed.sort(key=lambda event: event['occurred_at'], reverse=True)

        return Response({
            'stats': {
                'total_resources': resource_count,
                'completed_transactions': completed_requests.count(),
                'active_lenders': Resource.objects.filter(
                    owner__is_active=True,
                ).values('owner_id').distinct().count(),
                'active_borrowers': BorrowRequest.objects.filter(
                    borrower__is_active=True,
                    status__in=active_borrowing_statuses,
                ).values('borrower_id').distinct().count(),
                'active_members': lender_ids.union(borrower_ids).count(),
            },
            'popular_categories': list(
                Category.objects.annotate(resource_count=Count('resources'))
                .filter(resource_count__gt=0)
                .order_by('-resource_count', 'name')
                .values('id', 'name', 'resource_count')[:6]
            ),
            'recent_resources': recently_added,
            'recent_completed_transactions': recently_completed,
            'monthly_activity': monthly_activity,
            'activity_feed': activity_feed[:12],
        })


class AdminDashboardView(APIView):
    permission_classes = (IsCommunityAdmin,)

    def get(self, request):
        refresh_request_statuses(
            BorrowRequest.objects.filter(
                status__in=(BorrowRequest.Status.APPROVED, BorrowRequest.Status.ACTIVE),
                expected_return_date__lt=timezone.localdate(),
            ),
        )
        months = _month_starts()
        start = months[0]
        user_counts = _month_counts(
            User.objects.filter(date_joined__date__gte=start),
            'date_joined',
        )
        resource_counts = _month_counts(
            Resource.objects.filter(created_at__date__gte=start),
            'created_at',
        )

        borrowing_rows = (
            BorrowRequest.objects.filter(created_at__date__gte=start)
            .annotate(month=TruncMonth('created_at'))
            .values('month')
            .annotate(
                borrowing=Count('pk'),
                completed=Count(
                    'pk',
                    filter=Q(status=BorrowRequest.Status.COMPLETED),
                ),
            )
        )
        borrowing_counts = {
            row['month'].strftime('%Y-%m'): {
                'borrowing': row['borrowing'],
                'completed': row['completed'],
            }
            for row in borrowing_rows
        }

        overdue_rows = (
            BorrowRequest.objects.filter(
                status=BorrowRequest.Status.OVERDUE,
                expected_return_date__gte=start,
            )
            .annotate(month=TruncMonth('expected_return_date'))
            .values('month')
            .annotate(count=Count('resource_id', distinct=True))
        )
        overdue_counts = {
            row['month'].strftime('%Y-%m'): row['count']
            for row in overdue_rows
        }

        monthly = []
        for month in months:
            label = month.strftime('%Y-%m')
            monthly.append({
                'month': label,
                'registrations': user_counts.get(label, 0),
                'listings': resource_counts.get(label, 0),
                'borrowing': borrowing_counts.get(label, {}).get('borrowing', 0),
                'completed': borrowing_counts.get(label, {}).get('completed', 0),
                'overdue': overdue_counts.get(label, 0),
            })

        open_disputes = BorrowingDispute.objects.filter(
            status__in=(BorrowingDispute.Status.OPEN, BorrowingDispute.Status.INVESTIGATING),
        ).count()
        open_report_count = ResourceReport.objects.filter(status=ResourceReport.Status.OPEN).count()
        community_report_count = Report.objects.filter(is_legacy_listing_report=False).count()
        open_community_report_count = Report.objects.filter(
            is_legacy_listing_report=False,
            status__in=(Report.Status.PENDING, Report.Status.UNDER_REVIEW),
        ).count()
        return Response({
            'stats': {
                'total_users': User.objects.count(),
                'active_users': User.objects.filter(is_active=True).count(),
                'total_resources': Resource.objects.count(),
                'available_resources': Resource.objects.filter(
                    availability_status=Resource.Availability.AVAILABLE,
                ).count(),
                'active_borrowings': BorrowRequest.objects.filter(
                    status__in=(BorrowRequest.Status.ACTIVE, BorrowRequest.Status.RETURN_REQUESTED),
                ).count(),
                'pending_requests': BorrowRequest.objects.filter(
                    status=BorrowRequest.Status.PENDING,
                ).count(),
                'overdue_resources': BorrowRequest.objects.filter(
                    status=BorrowRequest.Status.OVERDUE,
                ).values('resource_id').distinct().count(),
                'completed_transactions': BorrowRequest.objects.filter(
                    status=BorrowRequest.Status.COMPLETED,
                ).count(),
                'reported_listings': ResourceReport.objects.filter(
                    status=ResourceReport.Status.OPEN,
                ).values('resource_id').distinct().count(),
                'open_listing_reports': open_report_count,
                'community_reports': community_report_count,
                'open_community_reports': open_community_report_count,
                'open_disputes': open_disputes,
            },
            'monthly': monthly,
            'popular_categories': list(
                Category.objects.annotate(resource_count=Count('resources'))
                .filter(resource_count__gt=0)
                .order_by('-resource_count', 'name')
                .values('id', 'name', 'resource_count')[:8]
            ),
        })


class AdminUserListView(generics.ListAPIView):
    permission_classes = (IsCommunityAdmin,)
    serializer_class = AdminUserListSerializer
    pagination_class = PageNumberPagination

    def get_queryset(self):
        search = self.request.query_params.get('search', '').strip()
        role = self.request.query_params.get('role', '')
        active = self.request.query_params.get('status', '')
        if len(search) > 100:
            raise ValidationError({'search': 'Search must be 100 characters or fewer.'})
        if role and role not in ('borrower', 'lender', 'admin'):
            raise ValidationError({'role': 'Choose borrower, lender, or admin.'})
        if active and active not in ('active', 'suspended'):
            raise ValidationError({'status': 'Choose active or suspended.'})

        queryset = User.objects.annotate(
            resource_count=Count('resources', distinct=True),
            borrow_request_count=Count('borrow_requests', distinct=True),
            incoming_request_count=Count('resources__borrow_requests', distinct=True),
        )
        if search:
            queryset = queryset.filter(
                Q(email__icontains=search)
                | Q(first_name__icontains=search)
                | Q(last_name__icontains=search)
                | Q(username__icontains=search)
            )
        if role == 'admin':
            queryset = queryset.filter(Q(is_staff=True) | Q(is_superuser=True))
        elif role:
            queryset = queryset.filter(role=role, is_staff=False, is_superuser=False)
        if active == 'active':
            queryset = queryset.filter(is_active=True)
        elif active == 'suspended':
            queryset = queryset.filter(is_active=False)
        return queryset.order_by('-date_joined', '-pk')


class AdminUserDetailView(generics.RetrieveAPIView):
    permission_classes = (IsCommunityAdmin,)
    serializer_class = AdminUserDetailSerializer
    queryset = User.objects.annotate(
        resource_count=Count('resources', distinct=True),
        borrow_request_count=Count('borrow_requests', distinct=True),
        incoming_request_count=Count('resources__borrow_requests', distinct=True),
    )


class AdminUserStatusInputSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=250, required=False, allow_blank=True)


class AdminUserStatusView(APIView):
    permission_classes = (IsCommunityAdmin,)
    action = ''

    def post(self, request, user_id):
        serializer = AdminUserStatusInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        reason = serializer.validated_data.get('reason', '').strip()
        with transaction.atomic():
            target = get_object_or_404(User.objects.select_for_update(), pk=user_id)
            if target.pk == request.user.pk and self.action == 'suspend':
                raise ValidationError({'detail': 'You cannot suspend your own administrator account.'})
            if self.action == 'suspend':
                if target.is_staff or target.is_superuser:
                    active_admins = User.objects.filter(
                        is_active=True,
                    ).filter(Q(is_staff=True) | Q(is_superuser=True)).count()
                    if target.is_active and active_admins <= 1:
                        raise ValidationError({'detail': 'The last active administrator cannot be suspended.'})
                if not target.is_active:
                    return Response({'id': target.pk, 'is_active': False})
                target.is_active = False
                action = 'user.suspend'
                summary = f'Suspended user #{target.pk}'
            else:
                if target.is_active:
                    return Response({'id': target.pk, 'is_active': True})
                target.is_active = True
                action = 'user.reactivate'
                summary = f'Reactivated user #{target.pk}'
            target.save(update_fields=('is_active',))
            if reason:
                summary = f'{summary}: {reason}'
            record_admin_action(request.user, action, 'user', target.pk, summary)
        return Response({'id': target.pk, 'is_active': target.is_active})


class SuspendUserView(AdminUserStatusView):
    action = 'suspend'


class ReactivateUserView(AdminUserStatusView):
    action = 'reactivate'


class AdminResourceReportListView(generics.ListAPIView):
    permission_classes = (IsCommunityAdmin,)
    serializer_class = AdminResourceReportSerializer
    queryset = ResourceReport.objects.filter(is_legacy_listing_report=True).select_related(
        'resource',
        'reporter',
        'reviewed_by',
    )

    def get_queryset(self):
        queryset = super().get_queryset()
        status_value = self.request.query_params.get('status', '')
        search = self.request.query_params.get('search', '').strip()
        if status_value and status_value not in ResourceReport.Status.values:
            raise ValidationError({'status': 'Choose a valid report status.'})
        if status_value:
            queryset = queryset.filter(status=status_value)
        if search:
            queryset = queryset.filter(
                Q(resource_title__icontains=search)
                | Q(reason__icontains=search)
                | Q(details__icontains=search)
                | Q(reporter__email__icontains=search)
            )
        return queryset


class AdminResourceReportUpdateView(generics.UpdateAPIView):
    permission_classes = (IsCommunityAdmin,)
    serializer_class = AdminResourceReportUpdateSerializer
    queryset = ResourceReport.objects.filter(is_legacy_listing_report=True)

    def perform_update(self, serializer):
        with transaction.atomic():
            report = serializer.save(reviewed_by=self.request.user, reviewed_at=timezone.now())
            record_admin_action(
                self.request.user,
                'listing_report.update',
                'resource_report',
                report.pk,
                f'Updated listing report #{report.pk} to {report.status}.',
            )


class AdminReportListView(generics.ListAPIView):
    permission_classes = (IsCommunityAdmin,)
    serializer_class = ReportSerializer
    queryset = Report.objects.filter(is_legacy_listing_report=False).select_related(
        'reporter',
        'reported_user',
        'resource',
        'borrow_request__resource',
    ).prefetch_related('evidence')
    pagination_class = PageNumberPagination

    def get_queryset(self):
        queryset = super().get_queryset()
        status_value = self.request.query_params.get('status', '').strip()
        search = self.request.query_params.get('search', '').strip()
        if status_value and status_value not in (
            Report.Status.PENDING,
            Report.Status.UNDER_REVIEW,
            Report.Status.RESOLVED,
            Report.Status.REJECTED,
        ):
            raise ValidationError({'status': 'Choose a valid report status.'})
        if status_value:
            queryset = queryset.filter(status=status_value)
        if search:
            queryset = queryset.filter(
                Q(reason__icontains=search)
                | Q(details__icontains=search)
                | Q(reporter__email__icontains=search)
                | Q(reported_user__email__icontains=search)
                | Q(resource_title__icontains=search)
            )
        return queryset


class AdminReportUpdateView(generics.UpdateAPIView):
    permission_classes = (IsCommunityAdmin,)
    serializer_class = AdminReportUpdateSerializer
    queryset = Report.objects.filter(is_legacy_listing_report=False).select_related('reporter')

    def perform_update(self, serializer):
        with transaction.atomic():
            locked_report = Report.objects.select_for_update().get(pk=serializer.instance.pk)
            previous_status = locked_report.status
            report = serializer.save(reviewed_by=self.request.user, reviewed_at=timezone.now())
            record_admin_action(
                self.request.user,
                'report.update',
                'report',
                report.pk,
                f'Updated report #{report.pk} to {report.status}.',
            )
            if report.status != previous_status or report.moderation_note:
                create_notification(
                    user=report.reporter,
                    title='Your report was updated',
                    message=f'Your {report.get_category_display().lower()} report is now {report.get_status_display().lower()}.',
                    notification_type=Notification.Type.REPORT_STATUS_UPDATED,
                    related_object=report,
                    link='/my-reports',
                )


class BorrowingDisputeListCreateView(APIView):
    permission_classes = (IsAuthenticated,)

    def _get_borrow_request(self, request, request_id):
        return get_object_or_404(
            BorrowRequest.objects.select_related('resource', 'resource__owner', 'borrower'),
            Q(borrower=request.user) | Q(resource__owner=request.user),
            pk=request_id,
        )

    def get(self, request, request_id):
        is_participant = True
        if request.user.is_staff or request.user.is_superuser:
            borrow_request = get_object_or_404(
                BorrowRequest.objects.select_related('resource', 'resource__owner', 'borrower'),
                pk=request_id,
            )
            is_participant = request.user.pk in (
                borrow_request.borrower_id,
                borrow_request.resource.owner_id,
            )
        else:
            borrow_request = self._get_borrow_request(request, request_id)
        disputes = BorrowingDispute.objects.filter(
            borrow_request=borrow_request,
        ).select_related('borrow_request__resource', 'borrow_request__borrower', 'reporter', 'resolved_by')
        return Response({
            'results': BorrowingDisputeSerializer(disputes, many=True).data,
            'can_report': (
                is_participant and borrow_request.status in (
                    BorrowRequest.Status.ACTIVE,
                    BorrowRequest.Status.RETURN_REQUESTED,
                    BorrowRequest.Status.OVERDUE,
                    BorrowRequest.Status.COMPLETED,
                )
                and not disputes.filter(reporter=request.user).exists()
            ),
        })

    def post(self, request, request_id):
        borrow_request = self._get_borrow_request(request, request_id)
        payload = request.data.copy()
        payload['borrow_request_id'] = request_id
        serializer = DisputeCreateSerializer(
            data=payload,
            context={'request': request},
        )
        serializer.is_valid(raise_exception=True)
        try:
            with transaction.atomic():
                dispute = serializer.save(reporter=request.user)
                other_party = (
                    borrow_request.resource.owner
                    if request.user.pk == borrow_request.borrower_id
                    else borrow_request.borrower
                )
                create_notification(
                    user=other_party,
                    title='Borrowing dispute submitted',
                    message=f'An issue was reported for {borrow_request.resource.title}: {dispute.subject}.',
                    notification_type=Notification.Type.REPORT_RECEIVED,
                    related_object=dispute,
                    link=f'/borrow-requests/{borrow_request.pk}',
                )
                admins = User.objects.filter(is_active=True).filter(
                    Q(is_staff=True) | Q(is_superuser=True)
                ).exclude(pk=request.user.pk)
                for admin in admins:
                    create_notification(
                        user=admin,
                        title='Borrowing dispute submitted',
                        message=f'A dispute was reported for {borrow_request.resource.title}: {dispute.subject}.',
                        notification_type=Notification.Type.REPORT_RECEIVED,
                        related_object=dispute,
                        link='/admin-portal',
                    )
        except IntegrityError as error:
            raise ValidationError('You have already reported an issue for this transaction.') from error
        return Response(
            BorrowingDisputeSerializer(dispute).data,
            status=status.HTTP_201_CREATED,
        )
class AdminDisputeListView(generics.ListAPIView):
    permission_classes = (IsCommunityAdmin,)
    serializer_class = BorrowingDisputeSerializer
    queryset = BorrowingDispute.objects.select_related(
        'borrow_request__resource',
        'borrow_request__resource__owner',
        'borrow_request__borrower',
        'reporter',
        'resolved_by',
    )

    def get_queryset(self):
        queryset = super().get_queryset()
        status_value = self.request.query_params.get('status', '')
        search = self.request.query_params.get('search', '').strip()
        if status_value and status_value not in BorrowingDispute.Status.values:
            raise ValidationError({'status': 'Choose a valid dispute status.'})
        if status_value:
            queryset = queryset.filter(status=status_value)
        if search:
            queryset = queryset.filter(
                Q(subject__icontains=search)
                | Q(description__icontains=search)
                | Q(borrow_request__resource__title__icontains=search)
                | Q(borrow_request__borrower__email__icontains=search)
                | Q(borrow_request__resource__owner__email__icontains=search)
            )
        return queryset


class AdminDisputeUpdateView(generics.UpdateAPIView):
    permission_classes = (IsCommunityAdmin,)
    serializer_class = AdminDisputeUpdateSerializer
    queryset = BorrowingDispute.objects.all()

    def perform_update(self, serializer):
        status_value = serializer.validated_data.get('status', serializer.instance.status)
        with transaction.atomic():
            if status_value in (BorrowingDispute.Status.RESOLVED, BorrowingDispute.Status.DISMISSED):
                dispute = serializer.save(resolved_by=self.request.user, resolved_at=timezone.now())
            else:
                dispute = serializer.save(resolved_by=None, resolved_at=None)
            record_admin_action(
                self.request.user,
                'dispute.update',
                'borrowing_dispute',
                dispute.pk,
                f'Updated dispute #{dispute.pk} to {dispute.status}.',
            )
            create_notification(
                user=dispute.reporter,
                title='Borrowing dispute updated',
                message=f'Dispute "{dispute.subject}" is now {dispute.get_status_display().lower()}.',
                notification_type=Notification.Type.REPORT_STATUS_UPDATED,
                related_object=dispute,
                link=f'/borrow-requests/{dispute.borrow_request_id}',
            )
            if status_value in (BorrowingDispute.Status.RESOLVED, BorrowingDispute.Status.DISMISSED):
                other_party = (
                    dispute.borrow_request.resource.owner
                    if dispute.reporter_id == dispute.borrow_request.borrower_id
                    else dispute.borrow_request.borrower
                )
                if other_party.pk != dispute.reporter_id:
                    create_notification(
                        user=other_party,
                        title='Borrowing dispute updated',
                        message=f'Dispute "{dispute.subject}" was marked {dispute.get_status_display().lower()}.',
                        notification_type=Notification.Type.REPORT_STATUS_UPDATED,
                        related_object=dispute,
                        link=f'/borrow-requests/{dispute.borrow_request_id}',
                    )


class AdminBorrowRequestListView(generics.ListAPIView):
    permission_classes = (IsCommunityAdmin,)
    serializer_class = AdminBorrowRequestSerializer
    pagination_class = PageNumberPagination

    def get_queryset(self):
        status_value = self.request.query_params.get('status', '').strip()
        search = self.request.query_params.get('search', '').strip()
        if status_value and status_value not in BorrowRequest.Status.values:
            raise ValidationError({'status': 'Choose a valid borrowing status.'})
        refresh_request_statuses(
            BorrowRequest.objects.filter(
                status__in=(BorrowRequest.Status.APPROVED, BorrowRequest.Status.ACTIVE),
                expected_return_date__lt=timezone.localdate(),
            ),
        )
        queryset = BorrowRequest.objects.select_related(
            'resource',
            'resource__owner',
            'borrower',
        )
        if status_value:
            queryset = queryset.filter(status=status_value)
        if search:
            queryset = queryset.filter(
                Q(resource__title__icontains=search)
                | Q(borrower__email__icontains=search)
                | Q(borrower__first_name__icontains=search)
                | Q(resource__owner__email__icontains=search)
                | Q(resource__owner__first_name__icontains=search)
            )
        return queryset.order_by('-updated_at', '-pk')


class AdminActivityListView(generics.ListAPIView):
    permission_classes = (IsCommunityAdmin,)
    serializer_class = AdminActionLogSerializer
    queryset = AdminActionLog.objects.select_related('actor')
