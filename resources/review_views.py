from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from rest_framework import generics
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny, IsAuthenticated

from notifications.models import Notification
from notifications.services import create_notification

from .models import Resource
from .review_serializers import ResourceReportSerializer, ResourceReviewSerializer


class ResourceReviewListCreateView(generics.ListCreateAPIView):
    serializer_class = ResourceReviewSerializer
    permission_classes = (IsAuthenticated,)

    def get_permissions(self):
        if self.request.method == 'GET':
            return (AllowAny(),)
        return super().get_permissions()

    def get_resource(self):
        return get_object_or_404(Resource.objects.select_related('owner'), pk=self.kwargs['resource_id'])

    def get_queryset(self):
        return self.get_resource().reviews.select_related('reviewer')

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
        admins = User.objects.filter(is_staff=True).exclude(pk=self.request.user.pk)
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
                        link=f'/admin/resources',
                    )
        except IntegrityError as error:
            raise ValidationError('You have already reported this resource.') from error
