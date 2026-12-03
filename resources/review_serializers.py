from rest_framework import serializers

from .models import BorrowRequest, ResourceReport, ResourceReview


class ResourceReviewSerializer(serializers.ModelSerializer):
    rating = serializers.IntegerField(min_value=1, max_value=5)
    reviewer_name = serializers.SerializerMethodField()

    class Meta:
        model = ResourceReview
        fields = ('id', 'rating', 'comment', 'reviewer_name', 'created_at')
        read_only_fields = ('id', 'reviewer_name', 'created_at')

    def get_reviewer_name(self, review):
        return review.reviewer.get_full_name().strip() or 'Lendora member'

    def validate(self, attrs):
        resource = self.context['resource']
        user = self.context['request'].user
        if not BorrowRequest.objects.filter(
            resource=resource,
            borrower=user,
            status=BorrowRequest.Status.COMPLETED,
        ).exists():
            raise serializers.ValidationError(
                'You can review a resource only after a completed borrowing.'
            )
        if ResourceReview.objects.filter(resource=resource, reviewer=user).exists():
            raise serializers.ValidationError('You have already reviewed this resource.')
        return attrs


class ResourceReportSerializer(serializers.ModelSerializer):
    class Meta:
        model = ResourceReport
        fields = ('id', 'reason', 'details', 'created_at')
        read_only_fields = ('id', 'created_at')

    def validate(self, attrs):
        resource = self.context['resource']
        user = self.context['request'].user
        if ResourceReport.objects.filter(resource=resource, reporter=user).exists():
            raise serializers.ValidationError('You have already reported this resource.')
        return attrs
