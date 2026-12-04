from django.contrib.auth import get_user_model
from django.db.models import Q
from rest_framework import serializers

from resources.models import BorrowRequest, Resource, ResourceReport

from .models import AdminActionLog, BorrowingDispute


User = get_user_model()
DISPUTE_CONDITION_CHOICES = BorrowingDispute.CONDITION_CHOICES


class AdminUserListSerializer(serializers.ModelSerializer):
    name = serializers.SerializerMethodField()
    role = serializers.SerializerMethodField()
    resource_count = serializers.IntegerField(read_only=True)
    borrow_request_count = serializers.IntegerField(read_only=True)
    incoming_request_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = User
        fields = (
            'id',
            'name',
            'email',
            'role',
            'is_active',
            'date_joined',
            'last_login',
            'resource_count',
            'borrow_request_count',
            'incoming_request_count',
        )

    def get_name(self, user):
        return user.get_full_name().strip() or 'Lendora member'

    def get_role(self, user):
        return 'admin' if user.is_staff or user.is_superuser else user.role


class AdminUserDetailSerializer(AdminUserListSerializer):
    recent_resources = serializers.SerializerMethodField()
    recent_borrow_requests = serializers.SerializerMethodField()

    class Meta(AdminUserListSerializer.Meta):
        fields = AdminUserListSerializer.Meta.fields + (
            'recent_resources',
            'recent_borrow_requests',
        )

    def get_recent_resources(self, user):
        resources = Resource.objects.filter(owner=user).select_related('category').order_by('-created_at')[:5]
        return [
            {
                'id': item.pk,
                'title': item.title,
                'category': item.category.name,
                'availability_status': item.availability_status,
                'created_at': item.created_at,
            }
            for item in resources
        ]

    def get_recent_borrow_requests(self, user):
        requests = BorrowRequest.objects.filter(
            Q(borrower=user) | Q(resource__owner=user),
        ).select_related('resource', 'resource__owner').order_by('-created_at')[:5]
        return [
            {
                'id': item.pk,
                'resource_title': item.resource.title,
                'participation': 'borrower' if item.borrower_id == user.pk else 'lender',
                'status': item.status,
                'start_date': item.start_date,
                'expected_return_date': item.expected_return_date,
                'created_at': item.created_at,
            }
            for item in requests
        ]


class AdminResourceReportSerializer(serializers.ModelSerializer):
    reporter_name = serializers.SerializerMethodField()
    resource = serializers.SerializerMethodField()

    class Meta:
        model = ResourceReport
        fields = (
            'id',
            'resource',
            'resource_title',
            'reporter_name',
            'reason',
            'details',
            'status',
            'moderation_note',
            'reviewed_at',
            'created_at',
        )
        read_only_fields = fields

    def get_reporter_name(self, report):
        return report.reporter.get_full_name().strip() or 'Lendora member'

    def get_resource(self, report):
        if not report.resource:
            return None
        return {
            'id': report.resource_id,
            'title': report.resource.title,
            'availability_status': report.resource.availability_status,
        }


class AdminResourceReportUpdateSerializer(serializers.ModelSerializer):
    class Meta:
        model = ResourceReport
        fields = ('status', 'moderation_note')


class DisputeCreateSerializer(serializers.ModelSerializer):
    borrow_request_id = serializers.PrimaryKeyRelatedField(
        source='borrow_request',
        queryset=BorrowRequest.objects.select_related('resource', 'resource__owner', 'borrower'),
        write_only=True,
    )
    condition_before = serializers.ChoiceField(
        choices=DISPUTE_CONDITION_CHOICES,
        required=False,
        allow_blank=True,
    )
    condition_after = serializers.ChoiceField(
        choices=DISPUTE_CONDITION_CHOICES,
        required=False,
        allow_blank=True,
    )

    class Meta:
        model = BorrowingDispute
        fields = (
            'id',
            'borrow_request_id',
            'subject',
            'description',
            'condition_before',
            'condition_after',
            'created_at',
        )
        read_only_fields = ('id', 'created_at')

    def validate_borrow_request_id(self, borrow_request):
        request = self.context['request']
        if request.user.pk not in (borrow_request.borrower_id, borrow_request.resource.owner_id):
            raise serializers.ValidationError('Only a borrower or lender in this transaction can report an issue.')
        if borrow_request.status not in (
            BorrowRequest.Status.ACTIVE,
            BorrowRequest.Status.RETURN_REQUESTED,
            BorrowRequest.Status.OVERDUE,
            BorrowRequest.Status.COMPLETED,
        ):
            raise serializers.ValidationError('Issues can be reported during or after an active borrowing.')
        return borrow_request

    def validate(self, attrs):
        borrow_request = attrs['borrow_request']
        reporter = self.context['request'].user
        if BorrowingDispute.objects.filter(
            borrow_request=borrow_request,
            reporter=reporter,
        ).exists():
            raise serializers.ValidationError('You have already reported an issue for this transaction.')
        return attrs


class BorrowingDisputeSerializer(serializers.ModelSerializer):
    reporter_name = serializers.SerializerMethodField()
    borrower_name = serializers.SerializerMethodField()
    lender_name = serializers.SerializerMethodField()
    resource_title = serializers.CharField(source='borrow_request.resource.title', read_only=True)
    resolved_by_name = serializers.SerializerMethodField()

    class Meta:
        model = BorrowingDispute
        fields = (
            'id',
            'borrow_request_id',
            'resource_title',
            'reporter_name',
            'borrower_name',
            'lender_name',
            'subject',
            'description',
            'condition_before',
            'condition_after',
            'status',
            'resolution',
            'resolved_by_name',
            'resolved_at',
            'created_at',
            'updated_at',
        )
        read_only_fields = fields

    def get_reporter_name(self, dispute):
        return dispute.reporter.get_full_name().strip() or 'Lendora member'

    def get_borrower_name(self, dispute):
        borrower = dispute.borrow_request.borrower
        return borrower.get_full_name().strip() or 'Lendora member'

    def get_lender_name(self, dispute):
        lender = dispute.borrow_request.resource.owner
        return lender.get_full_name().strip() or 'Lendora member'

    def get_resolved_by_name(self, dispute):
        if not dispute.resolved_by:
            return ''
        return dispute.resolved_by.get_full_name().strip() or 'Community admin'


class AdminDisputeUpdateSerializer(serializers.ModelSerializer):
    class Meta:
        model = BorrowingDispute
        fields = ('status', 'resolution')

    def validate(self, attrs):
        status_value = attrs.get('status', self.instance.status)
        resolution = attrs.get('resolution', self.instance.resolution)
        if status_value == BorrowingDispute.Status.RESOLVED and not resolution.strip():
            raise serializers.ValidationError({
                'resolution': 'Provide a resolution before closing a dispute as resolved.',
            })
        return attrs


class AdminActionLogSerializer(serializers.ModelSerializer):
    actor_name = serializers.SerializerMethodField()

    class Meta:
        model = AdminActionLog
        fields = ('id', 'actor_name', 'action', 'target_type', 'target_id', 'summary', 'created_at')

    def get_actor_name(self, log):
        if not log.actor:
            return 'Former administrator'
        return log.actor.get_full_name().strip() or 'Community admin'


class AdminBorrowRequestSerializer(serializers.ModelSerializer):
    resource_id = serializers.IntegerField(source='resource.pk', read_only=True)
    resource_title = serializers.CharField(source='resource.title', read_only=True)
    borrower_name = serializers.SerializerMethodField()
    lender_name = serializers.SerializerMethodField()

    class Meta:
        model = BorrowRequest
        fields = (
            'id',
            'resource_id',
            'resource_title',
            'borrower_name',
            'lender_name',
            'start_date',
            'expected_return_date',
            'status',
            'created_at',
            'updated_at',
        )
        read_only_fields = fields

    def get_borrower_name(self, borrow_request):
        return borrow_request.borrower.get_full_name().strip() or 'Lendora member'

    def get_lender_name(self, borrow_request):
        return borrow_request.resource.owner.get_full_name().strip() or 'Lendora member'
