from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.db.models import Avg, Count, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import generics, status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from community_admin.permissions import IsCommunityAdmin
from notifications.models import Notification
from notifications.services import create_notification
from community_admin.services import record_admin_action

from .models import BorrowRequest, UserReview, UserReviewReport
from .user_review_serializers import (
    AdminUserReviewModerationSerializer,
    AdminUserReviewReportSerializer,
    AdminUserReviewReportStatusSerializer,
    UserReviewCreateSerializer,
    UserReviewReportCreateSerializer,
    UserReviewSerializer,
)


def participant_reviewee(borrow_request, reviewer):
    if reviewer.pk == borrow_request.borrower_id:
        return borrow_request.resource.owner
    if reviewer.pk == borrow_request.resource.owner_id:
        return borrow_request.borrower
    raise PermissionDenied('Only the borrower or lender can access these reviews.')


def review_request_for_user(request_id, user):
    return get_object_or_404(
        BorrowRequest.objects.select_related('resource', 'resource__owner', 'borrower'),
        Q(borrower=user) | Q(resource__owner=user),
        pk=request_id,
    )


class BorrowRequestReviewView(APIView):
    permission_classes = (IsAuthenticated,)

    def get(self, request, request_id):
        borrow_request = review_request_for_user(request_id, request.user)
        participant_reviewee(borrow_request, request.user)
        reviews = UserReview.objects.filter(
            borrow_request=borrow_request,
            is_visible=True,
        ).select_related('reviewer', 'reviewee')
        has_reviewed = UserReview.objects.filter(
            borrow_request=borrow_request,
            reviewer=request.user,
        ).exists()
        reviewee = participant_reviewee(borrow_request, request.user)
        can_review = (
            borrow_request.status == BorrowRequest.Status.COMPLETED
            and not has_reviewed
            and reviewee.pk != request.user.pk
        )
        return Response({
            'results': UserReviewSerializer(reviews, many=True).data,
            'can_review': can_review,
            'has_reviewed': has_reviewed,
            'reviewee_name': reviewee.get_full_name().strip() or 'Lendora member',
        })

    def post(self, request, request_id):
        borrow_request = review_request_for_user(request_id, request.user)
        reviewee = participant_reviewee(borrow_request, request.user)
        if reviewee.pk == request.user.pk:
            raise ValidationError('You cannot review yourself.')
        if borrow_request.status != BorrowRequest.Status.COMPLETED:
            raise ValidationError('Reviews can be submitted only after the borrowing is completed.')
        serializer = UserReviewCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            with transaction.atomic():
                review = UserReview.objects.create(
                    borrow_request=borrow_request,
                    reviewer=request.user,
                    reviewee=reviewee,
                    **serializer.validated_data,
                )
                create_notification(
                    user=reviewee,
                    title='New member review',
                    message='You received a new review after a completed borrowing.',
                    notification_type=Notification.Type.NEW_REVIEW,
                    related_object=review,
                    link=f'/profiles/{reviewee.pk}',
                )
        except IntegrityError as error:
            raise ValidationError('You have already reviewed this borrowing.') from error
        return Response(
            UserReviewSerializer(review).data,
            status=status.HTTP_201_CREATED,
        )


class UserReviewProfileView(APIView):
    permission_classes = (AllowAny,)

    def get(self, request, user_id):
        user = get_object_or_404(get_user_model(), pk=user_id)
        reviews = UserReview.objects.filter(
            reviewee=user,
            is_visible=True,
        ).select_related('reviewer', 'reviewee')
        summary = reviews.aggregate(average_rating=Avg('rating'), review_count=Count('pk'))
        average_rating = summary['average_rating']
        return Response({
            'user': {
                'id': user.pk,
                'name': user.get_full_name().strip() or 'Lendora member',
            },
            'average_rating': round(float(average_rating), 2) if average_rating is not None else None,
            'review_count': summary['review_count'],
            'reviews': UserReviewSerializer(reviews[:10], many=True).data,
        })


class UserReviewReportCreateView(generics.CreateAPIView):
    serializer_class = UserReviewReportCreateSerializer
    permission_classes = (IsAuthenticated,)

    def get_review(self):
        return get_object_or_404(
            UserReview.objects.select_related('reviewer', 'reviewee'),
            pk=self.kwargs['review_id'],
        )

    def get_serializer_context(self):
        context = super().get_serializer_context()
        context['review'] = self.get_review()
        return context

    def perform_create(self, serializer):
        review = self.get_review()
        admins = get_user_model().objects.filter(is_active=True).filter(
            Q(is_staff=True) | Q(is_superuser=True)
        ).exclude(pk=self.request.user.pk)
        try:
            with transaction.atomic():
                report = serializer.save(review=review, reporter=self.request.user)
                for admin in admins:
                    create_notification(
                        user=admin,
                        title='Member review reported',
                        message=f'A review was reported: {report.reason}.',
                        notification_type=Notification.Type.REVIEW_REPORTED,
                        related_object=report,
                        link='/admin-portal',
                    )
        except IntegrityError as error:
            raise ValidationError('You have already reported this review.') from error


class AdminUserReviewReportListView(generics.ListAPIView):
    serializer_class = AdminUserReviewReportSerializer
    permission_classes = (IsCommunityAdmin,)
    queryset = UserReviewReport.objects.select_related(
        'reporter',
        'review',
        'review__reviewer',
        'review__reviewee',
    )

    def get_queryset(self):
        queryset = super().get_queryset()
        status_value = self.request.query_params.get('status', '').strip()
        if status_value and status_value not in UserReviewReport.Status.values:
            raise ValidationError({'status': 'Choose a valid review report status.'})
        if status_value:
            queryset = queryset.filter(status=status_value)
        return queryset


class AdminUserReviewReportStatusView(generics.UpdateAPIView):
    serializer_class = AdminUserReviewReportStatusSerializer
    permission_classes = (IsCommunityAdmin,)
    queryset = UserReviewReport.objects.all()

    def perform_update(self, serializer):
        with transaction.atomic():
            report = serializer.save()
            record_admin_action(
                self.request.user,
                'member_review_report.update',
                'user_review_report',
                report.pk,
                f'Updated member review report #{report.pk} to {report.status}.',
            )


class AdminUserReviewModerationView(generics.RetrieveUpdateDestroyAPIView):
    serializer_class = AdminUserReviewModerationSerializer
    permission_classes = (IsCommunityAdmin,)
    queryset = UserReview.objects.select_related(
        'borrow_request',
        'reviewer',
        'reviewee',
        'moderator',
    )

    def perform_update(self, serializer):
        with transaction.atomic():
            review = serializer.save(moderator=self.request.user, moderated_at=timezone.now())
            record_admin_action(
                self.request.user,
                'member_review.moderate',
                'user_review',
                review.pk,
                f'Moderated member review #{review.pk}.',
            )

    def perform_destroy(self, instance):
        with transaction.atomic():
            record_admin_action(
                self.request.user,
                'member_review.delete',
                'user_review',
                instance.pk,
                f'Removed member review #{instance.pk}.',
            )
            instance.delete()
