from rest_framework import serializers

from .models import UserReview, UserReviewReport


class UserReviewSerializer(serializers.ModelSerializer):
    reviewer_id = serializers.IntegerField(read_only=True)
    reviewee_id = serializers.IntegerField(read_only=True)
    reviewer_name = serializers.SerializerMethodField()
    reviewee_name = serializers.SerializerMethodField()

    class Meta:
        model = UserReview
        fields = (
            'id',
            'borrow_request',
            'reviewer_id',
            'reviewer_name',
            'reviewee_id',
            'reviewee_name',
            'rating',
            'comment',
            'created_at',
        )
        read_only_fields = fields

    def get_reviewer_name(self, review):
        return review.reviewer.get_full_name().strip() or 'Lendora member'

    def get_reviewee_name(self, review):
        return review.reviewee.get_full_name().strip() or 'Lendora member'


class UserReviewCreateSerializer(serializers.Serializer):
    rating = serializers.IntegerField(min_value=1, max_value=5)
    comment = serializers.CharField(max_length=2000, required=False, allow_blank=True)


class UserReviewReportCreateSerializer(serializers.ModelSerializer):
    class Meta:
        model = UserReviewReport
        fields = ('reason', 'details')

    def validate(self, attrs):
        review = self.context['review']
        reporter = self.context['request'].user
        if review.reviewer_id == reporter.pk:
            raise serializers.ValidationError('You cannot report your own review.')
        if UserReviewReport.objects.filter(review=review, reporter=reporter).exists():
            raise serializers.ValidationError('You have already reported this review.')
        return attrs


class AdminUserReviewReportSerializer(serializers.ModelSerializer):
    review = UserReviewSerializer(read_only=True)
    review_is_visible = serializers.BooleanField(source='review.is_visible', read_only=True)
    reporter_name = serializers.SerializerMethodField()

    class Meta:
        model = UserReviewReport
        fields = (
            'id',
            'review',
            'review_is_visible',
            'reporter_name',
            'reason',
            'details',
            'status',
            'created_at',
        )
        read_only_fields = fields

    def get_reporter_name(self, report):
        return report.reporter.get_full_name().strip() or 'Lendora member'


class AdminUserReviewReportStatusSerializer(serializers.ModelSerializer):
    class Meta:
        model = UserReviewReport
        fields = ('status',)


class AdminUserReviewModerationSerializer(serializers.ModelSerializer):
    reviewer_name = serializers.SerializerMethodField()
    reviewee_name = serializers.SerializerMethodField()

    class Meta:
        model = UserReview
        fields = (
            'id',
            'borrow_request',
            'reviewer_name',
            'reviewee_name',
            'rating',
            'comment',
            'is_visible',
            'moderation_note',
            'moderator',
            'moderated_at',
            'created_at',
        )
        read_only_fields = (
            'id',
            'borrow_request',
            'reviewer_name',
            'reviewee_name',
            'rating',
            'comment',
            'moderator',
            'moderated_at',
            'created_at',
        )

    def get_reviewer_name(self, review):
        return review.reviewer.get_full_name().strip() or 'Lendora member'

    def get_reviewee_name(self, review):
        return review.reviewee.get_full_name().strip() or 'Lendora member'
