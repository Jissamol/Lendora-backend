from PIL import Image, UnidentifiedImageError
from rest_framework import serializers

from .models import Category, Resource, ResourceImage


MAX_IMAGE_SIZE = 5 * 1024 * 1024
ALLOWED_IMAGE_FORMATS = {'JPEG', 'PNG', 'WEBP'}
MAX_IMAGES_PER_RESOURCE = 8


def validate_image_file(image):
    if image.size > MAX_IMAGE_SIZE:
        raise serializers.ValidationError('Each image must be 5 MB or smaller.')

    try:
        image.seek(0)
        with Image.open(image) as uploaded_image:
            if uploaded_image.format not in ALLOWED_IMAGE_FORMATS:
                raise serializers.ValidationError('Upload a JPEG, PNG, or WebP image.')
            uploaded_image.verify()
        image.seek(0)
    except (UnidentifiedImageError, OSError, ValueError):
        raise serializers.ValidationError('The uploaded file is not a valid image.')
    return image


class CategorySerializer(serializers.ModelSerializer):
    image = serializers.ImageField(required=False, allow_null=True)

    class Meta:
        model = Category
        fields = ('id', 'name', 'description', 'image', 'created_at')
        read_only_fields = ('id', 'created_at')

    def validate_name(self, value):
        normalized = value.strip()
        categories = Category.objects.filter(name__iexact=normalized)
        if self.instance:
            categories = categories.exclude(pk=self.instance.pk)
        if categories.exists():
            raise serializers.ValidationError('A category with this name already exists.')
        return normalized

    def validate_image(self, image):
        if image is not None:
            validate_image_file(image)
        return image


class ResourceOwnerSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    name = serializers.SerializerMethodField()

    def get_name(self, owner):
        return owner.get_full_name().strip() or owner.get_username()


class ResourceImageSerializer(serializers.ModelSerializer):
    class Meta:
        model = ResourceImage
        fields = ('id', 'image', 'uploaded_at')
        read_only_fields = ('id', 'uploaded_at')


class ResourceImageUploadSerializer(serializers.Serializer):
    image = serializers.ImageField()

    def validate_image(self, image):
        return validate_image_file(image)


class NullableDurationField(serializers.IntegerField):
    def to_internal_value(self, data):
        if data == '':
            return None
        return super().to_internal_value(data)


class ResourceSerializer(serializers.ModelSerializer):
    owner = ResourceOwnerSerializer(read_only=True)
    category = CategorySerializer(read_only=True)
    category_id = serializers.PrimaryKeyRelatedField(
        source='category',
        queryset=Category.objects.all(),
        write_only=True,
    )
    images = ResourceImageSerializer(many=True, read_only=True)
    minimum_lending_days = NullableDurationField(
        min_value=1,
        max_value=32767,
        required=False,
        allow_null=True,
    )
    maximum_lending_days = NullableDurationField(
        min_value=1,
        max_value=32767,
        required=False,
        allow_null=True,
    )

    class Meta:
        model = Resource
        fields = (
            'id',
            'owner',
            'title',
            'description',
            'category',
            'category_id',
            'condition',
            'location',
            'availability_status',
            'minimum_lending_days',
            'maximum_lending_days',
            'images',
            'created_at',
            'updated_at',
        )
        read_only_fields = ('id', 'owner', 'created_at', 'updated_at')

    def validate(self, attrs):
        minimum = attrs.get(
            'minimum_lending_days',
            getattr(self.instance, 'minimum_lending_days', None),
        )
        maximum = attrs.get(
            'maximum_lending_days',
            getattr(self.instance, 'maximum_lending_days', None),
        )
        if minimum is not None and maximum is not None and minimum > maximum:
            raise serializers.ValidationError({
                'maximum_lending_days': 'Maximum lending duration must be at least the minimum duration.',
            })
        return attrs
