from django.contrib.auth import get_user_model
from rest_framework import serializers

from .models import BorrowRequest, Report, ReportEvidence, Resource
from .serializers import ReportEvidenceUploadSerializer


class ReportEvidenceSerializer(serializers.ModelSerializer):
    image_url = serializers.SerializerMethodField()

    class Meta:
        model = ReportEvidence
        fields = ('id', 'image_url', 'uploaded_at')
        read_only_fields = fields

    def get_image_url(self, evidence):
        return f'/api/reports/{evidence.report_id}/evidence/{evidence.pk}/'


class ReportSerializer(serializers.ModelSerializer):
    reporter_name = serializers.SerializerMethodField()
    reported_user = serializers.SerializerMethodField()
    resource = serializers.SerializerMethodField()
    borrow_request = serializers.SerializerMethodField()
    description = serializers.CharField(source='details', read_only=True)
    admin_response = serializers.CharField(source='moderation_note', read_only=True)
    evidence = ReportEvidenceSerializer(many=True, read_only=True)

    class Meta:
        model = Report
        fields = (
            'id',
            'category',
            'reason',
            'description',
            'status',
            'admin_response',
            'reporter_name',
            'reported_user',
            'resource',
            'borrow_request',
            'evidence',
            'created_at',
            'updated_at',
        )
        read_only_fields = fields

    def get_reporter_name(self, report):
        return report.reporter.get_full_name().strip() or 'Lendora member'

    def get_reported_user(self, report):
        if not report.reported_user_id:
            return None
        return {
            'id': report.reported_user_id,
            'name': report.reported_user.get_full_name().strip() or 'Lendora member',
        }

    def get_resource(self, report):
        if not report.resource_id:
            return None
        return {
            'id': report.resource_id,
            'title': report.resource.title,
            'availability_status': report.resource.availability_status,
        }

    def get_borrow_request(self, report):
        if not report.borrow_request_id:
            return None
        borrow_request = report.borrow_request
        return {
            'id': borrow_request.pk,
            'resource_title': borrow_request.resource.title,
            'status': borrow_request.status,
        }


class ReportCreateSerializer(serializers.Serializer):
    resource_id = serializers.PrimaryKeyRelatedField(
        source='resource',
        queryset=Resource.objects.all(),
        required=False,
        allow_null=True,
    )
    reported_user_id = serializers.PrimaryKeyRelatedField(
        source='reported_user',
        queryset=get_user_model().objects.all(),
        required=False,
        allow_null=True,
    )
    borrow_request_id = serializers.PrimaryKeyRelatedField(
        source='borrow_request',
        queryset=BorrowRequest.objects.select_related('resource', 'borrower', 'resource__owner'),
        required=False,
        allow_null=True,
    )
    category = serializers.ChoiceField(choices=Report.Category.choices)
    description = serializers.CharField(max_length=1000, trim_whitespace=True)

    def validate(self, attrs):
        user = self.context['request'].user
        resource = attrs.get('resource')
        reported_user = attrs.get('reported_user')
        borrow_request = attrs.get('borrow_request')
        category = attrs['category']

        listing_categories = {
            Report.Category.INAPPROPRIATE_LISTING,
            Report.Category.MISLEADING_LISTING,
        }
        transaction_categories = {
            Report.Category.DAMAGED_RESOURCE,
            Report.Category.NON_RETURN,
            Report.Category.MISCONDUCT,
        }

        if reported_user and reported_user.pk == user.pk:
            raise serializers.ValidationError({
                'reported_user_id': 'You cannot report your own account.',
            })
        if resource and Report.objects.filter(resource=resource, reporter=user).exists():
            raise serializers.ValidationError({
                'resource_id': 'You have already submitted a community report for this resource.',
            })
        if category in listing_categories and (not resource or reported_user or borrow_request):
            raise serializers.ValidationError({
                'resource_id': 'Select the listing you are reporting.',
            })
        if category == Report.Category.SUSPICIOUS_ACCOUNT and (
            not reported_user or resource or borrow_request
        ):
            raise serializers.ValidationError({
                'reported_user_id': 'Select the account you are reporting.',
            })
        if (
            category == Report.Category.SUSPICIOUS_ACCOUNT
            and reported_user
            and Report.objects.filter(
                reported_user=reported_user,
                reporter=user,
                category=Report.Category.SUSPICIOUS_ACCOUNT,
                is_legacy_listing_report=False,
            ).exists()
        ):
            raise serializers.ValidationError({
                'reported_user_id': 'You have already submitted a report for this account.',
            })
        if category in transaction_categories or (
            category == Report.Category.OTHER and borrow_request
        ):
            if not borrow_request:
                raise serializers.ValidationError({
                    'borrow_request_id': 'Select the borrowing transaction related to this report.',
                })
            if Report.objects.filter(
                borrow_request=borrow_request,
                reporter=user,
                is_legacy_listing_report=False,
            ).exists():
                raise serializers.ValidationError({
                    'borrow_request_id': 'You have already submitted a report for this borrowing request.',
                })
            if user.pk not in (borrow_request.borrower_id, borrow_request.resource.owner_id):
                raise serializers.ValidationError({
                    'borrow_request_id': 'Only a transaction participant can report this borrowing request.',
                })
            if borrow_request.status not in (
                BorrowRequest.Status.ACTIVE,
                BorrowRequest.Status.RETURN_REQUESTED,
                BorrowRequest.Status.OVERDUE,
                BorrowRequest.Status.COMPLETED,
            ):
                raise serializers.ValidationError({
                    'borrow_request_id': 'Reports are available during or after an active borrowing.',
                })
            if resource and resource.pk != borrow_request.resource_id:
                raise serializers.ValidationError({
                    'resource_id': 'The resource must belong to the selected borrowing request.',
                })
            other_party_id = (
                borrow_request.resource.owner_id
                if user.pk == borrow_request.borrower_id
                else borrow_request.borrower_id
            )
            if reported_user and reported_user.pk != other_party_id:
                raise serializers.ValidationError({
                    'reported_user_id': 'Select the other participant in this transaction.',
                })
        elif borrow_request:
            raise serializers.ValidationError({
                'borrow_request_id': 'Borrowing requests are only valid for transaction reports.',
            })
        return attrs


class AdminReportUpdateSerializer(serializers.ModelSerializer):
    admin_response = serializers.CharField(
        source='moderation_note',
        max_length=1000,
        required=False,
        allow_blank=True,
    )

    class Meta:
        model = Report
        fields = ('status', 'admin_response')

    def validate_status(self, value):
        if value not in (
            Report.Status.PENDING,
            Report.Status.UNDER_REVIEW,
            Report.Status.RESOLVED,
            Report.Status.REJECTED,
        ):
            raise serializers.ValidationError('Choose a valid report status.')
        return value
