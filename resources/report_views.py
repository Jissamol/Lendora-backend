from pathlib import Path
import mimetypes

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import FileResponse
from django.shortcuts import get_object_or_404
from rest_framework import generics, status
from rest_framework.exceptions import ValidationError
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from notifications.models import Notification
from notifications.services import create_notification

from .models import Report, ReportEvidence
from .report_serializers import ReportCreateSerializer, ReportSerializer
from .serializers import MAX_REPORT_EVIDENCE_FILES, ReportEvidenceUploadSerializer


def _is_admin(user):
    return bool(user.is_authenticated and (user.is_staff or user.is_superuser))


class ReportListCreateView(generics.ListAPIView):
    permission_classes = (IsAuthenticated,)
    serializer_class = ReportSerializer
    queryset = Report.objects.none()
    parser_classes = (JSONParser, FormParser, MultiPartParser)

    def get_queryset(self):
        return Report.objects.filter(reporter=self.request.user).select_related(
            'reporter',
            'reported_user',
            'resource',
            'borrow_request__resource',
        ).prefetch_related('evidence')

    def post(self, request):
        serializer = ReportCreateSerializer(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)
        uploads = request.FILES.getlist('evidence')
        if len(uploads) > MAX_REPORT_EVIDENCE_FILES:
            raise ValidationError({
                'evidence': f'Upload no more than {MAX_REPORT_EVIDENCE_FILES} evidence images.',
            })
        evidence_serializer = ReportEvidenceUploadSerializer(
            data=[{'image': image} for image in uploads],
            many=True,
        )
        evidence_serializer.is_valid(raise_exception=True)

        values = serializer.validated_data
        category = values['category']
        try:
            with transaction.atomic():
                report = Report.objects.create(
                    reporter=request.user,
                    category=category,
                    reason=Report.Category(category).label,
                    details=values['description'],
                    status=Report.Status.PENDING,
                    is_legacy_listing_report=False,
                    **{
                        key: values.get(key)
                        for key in ('resource', 'reported_user', 'borrow_request')
                        if values.get(key) is not None
                    },
                    resource_title=values.get('resource').title if values.get('resource') else '',
                )
                ReportEvidence.objects.bulk_create([
                    ReportEvidence(report=report, **evidence)
                    for evidence in evidence_serializer.validated_data
                ])

                User = get_user_model()
                admins = User.objects.filter(is_active=True).filter(
                    Q(is_staff=True) | Q(is_superuser=True)
                ).exclude(pk=request.user.pk)
                for admin in admins:
                    create_notification(
                        user=admin,
                        title='A community report was submitted',
                        message=f'A member submitted a {report.get_category_display().lower()} report.',
                        notification_type=Notification.Type.REPORT_RECEIVED,
                        related_object=report,
                        link='/admin-portal',
                    )
        except IntegrityError as error:
            raise ValidationError(
                'You have already submitted a community report for this resource.'
            ) from error

        report = self.get_queryset().get(pk=report.pk)
        return Response(
            ReportSerializer(report, context={'request': request}).data,
            status=status.HTTP_201_CREATED,
        )


class ReportDetailView(generics.RetrieveAPIView):
    permission_classes = (IsAuthenticated,)
    serializer_class = ReportSerializer

    def get_queryset(self):
        queryset = Report.objects.select_related(
            'reporter',
            'reported_user',
            'resource',
            'borrow_request__resource',
        ).prefetch_related('evidence')
        if _is_admin(self.request.user):
            return queryset
        return queryset.filter(reporter=self.request.user)


class ReportEvidenceView(APIView):
    permission_classes = (IsAuthenticated,)

    def get(self, request, report_id, evidence_id):
        report = get_object_or_404(Report.objects.only('pk', 'reporter_id'), pk=report_id)
        if report.reporter_id != request.user.pk and not _is_admin(request.user):
            from rest_framework.exceptions import NotFound

            raise NotFound('Report evidence not found.')
        evidence = get_object_or_404(
            ReportEvidence.objects.filter(report=report),
            pk=evidence_id,
        )
        filename = Path(evidence.image.name).name
        return FileResponse(
            evidence.image.open('rb'),
            content_type=mimetypes.guess_type(filename)[0] or 'application/octet-stream',
            as_attachment=False,
            filename=filename,
        )
