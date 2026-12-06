from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.db.models import Avg, Q
from django.shortcuts import get_object_or_404
from rest_framework import generics
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny, IsAuthenticated

from notifications.models import Notification
from notifications.services import create_notification

from .models import BorrowRequest, Resource, ResourceReview
from .review_serializers import ResourceReportSerializer, ResourceReviewSerializer


class ResourceReviewListCreateView(generics.ListCreateAPIView):
    serializer_class = ResourceReviewSerializer
    permission_classes = (IsAuthenticated,)

    def get_permissions(self):
        if self.request.method == 'GET':
            return (AllowAny(),)
        return super().get_permissions()

    def get_resource(self):
        if not hasattr(self, '_review_resource'):
            self._review_resource = get_object_or_404(
                Resource.objects.select_related('owner'),
                pk=self.kwargs['resource_id'],
            )
        return self._review_resource

    def get_queryset(self):
        return self.get_resource().reviews.select_related('reviewer')

    def list(self, request, *args, **kwargs):
        resource = self.get_resource()
        queryset = resource.reviews.select_related('reviewer')
        page = self.paginate_queryset(queryset)
        serializer = self.get_serializer(page if page is not None else queryset, many=True)
        response = (
            self.get_paginated_response(serializer.data)
            if page is not None
            else generics.Response(serializer.data)
        )
        avg = queryset.aggregate(average_rating=Avg('rating'))['average_rating']
        has_reviewed = (
            request.user.is_authenticated
            and ResourceReview.objects.filter(resource=resource, reviewer=request.user).exists()
        )
        can_review = (
            request.user.is_authenticated
            and not has_reviewed
            and resource.owner_id != request.user.pk
            and BorrowRequest.objects.filter(
                resource=resource,
                borrower=request.user,
                status=BorrowRequest.Status.COMPLETED,
            ).exists()
        )
        response.data['average_rating'] = round(float(avg), 2) if avg is not None else None
        response.data['has_reviewed'] = has_reviewed
        response.data['can_review'] = can_review
        return response

    def get_serializer_context(self):
        context = super().get_serializer_context()
        context['resource'] = self.get_resource()
        return context

    def perform_create(self, serializer):
        resource = self.get_resource()
        try:
            with transaction.atomic():
                review = serializer.save(resource=resource, reviewer=self.request.user)
                create_notification(
                    user=resource.owner,
                    title='New resource review',
                    message=f'A borrower left a review for {resource.title}.',
                    notification_type=Notification.Type.NEW_REVIEW,
                    related_object=review,
                    link=f'/resources/{resource.pk}',
                )
        except IntegrityError as error:
            raise ValidationError('You have already reviewed this resource.') from error


class ResourceReportCreateView(generics.CreateAPIView):
    serializer_class = ResourceReportSerializer
    permission_classes = (IsAuthenticated,)

    def get_resource(self):
        return get_object_or_404(Resource.objects.only('pk', 'title'), pk=self.kwargs['resource_id'])

    def get_serializer_context(self):
        context = super().get_serializer_context()
        context['resource'] = self.get_resource()
        return context

    def perform_create(self, serializer):
        resource = self.get_resource()
        User = get_user_model()
        admins = User.objects.filter(is_active=True).filter(
            Q(is_staff=True) | Q(is_superuser=True)
        ).exclude(pk=self.request.user.pk)
        try:
            with transaction.atomic():
                report = serializer.save(
                    resource=resource,
                    resource_title=resource.title,
                    reporter=self.request.user,
                )
                for admin in admins:
                    create_notification(
                        user=admin,
                        title='Resource listing reported',
                        message=f'{resource.title} was reported: {report.reason}.',
                        notification_type=Notification.Type.RESOURCE_REPORTED,
                        related_object=report,
                        link='/admin-portal',
                    )
        except IntegrityError as error:
            raise ValidationError('You have already reported this resource.') from error
