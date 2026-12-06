from rest_framework import serializers

from resources.models import Category, Resource
from resources.serializers import SafeImageField, validate_image_file


class ImageAnalysisInputSerializer(serializers.Serializer):
    image = SafeImageField()

    def validate_image(self, image):
        return validate_image_file(image)


class DescriptionInputSerializer(serializers.Serializer):
    title = serializers.CharField(max_length=160)
    category_id = serializers.PrimaryKeyRelatedField(
        source='category',
        queryset=Category.objects.all(),
    )
    condition = serializers.ChoiceField(choices=Resource.Condition.choices)
    details = serializers.CharField(max_length=1000, required=False, allow_blank=True)


class SemanticSearchInputSerializer(serializers.Serializer):
    q = serializers.CharField(min_length=2, max_length=250, trim_whitespace=True)


class RecommendationsInputSerializer(serializers.Serializer):
    categories = serializers.CharField(required=False, allow_blank=True, max_length=200)
    q = serializers.CharField(required=False, allow_blank=True, max_length=250, trim_whitespace=True)

    def validate_categories(self, value):
        values = [item.strip() for item in value.split(',') if item.strip()]
        if len(values) > 20 or any(not item.isdigit() or int(item) < 1 for item in values):
            raise serializers.ValidationError('Use up to 20 comma-separated positive category IDs.')
        return list(dict.fromkeys(int(item) for item in values))


class BorrowingAssistantInputSerializer(serializers.Serializer):
    prompt = serializers.CharField(min_length=3, max_length=1000, trim_whitespace=True)
    latitude = serializers.DecimalField(
        max_digits=9,
        decimal_places=6,
        min_value=-90,
        max_value=90,
        required=False,
    )
    longitude = serializers.DecimalField(
        max_digits=9,
        decimal_places=6,
        min_value=-180,
        max_value=180,
        required=False,
    )

    def validate(self, attrs):
        if ('latitude' in attrs) != ('longitude' in attrs):
            raise serializers.ValidationError(
                {'latitude': 'Provide both coordinates or leave both blank.'}
            )
        return attrs
