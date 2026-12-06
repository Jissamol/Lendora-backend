import warnings
from decimal import Decimal, ROUND_HALF_UP

from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils import timezone
from PIL import Image, UnidentifiedImageError
from rest_framework import serializers

from .models import BorrowRequest, Category, ReportEvidence, Resource, ResourceImage
from .validators import validate_approximate_location


MAX_IMAGE_SIZE = 5 * 1024 * 1024
MAX_IMAGE_PIXELS = 40_000_000
ALLOWED_IMAGE_FORMATS = {'JPEG', 'PNG', 'WEBP'}
MAX_IMAGES_PER_RESOURCE = 8
MAX_REPORT_EVIDENCE_FILES = 5


class SafeImageField(serializers.ImageField):
    def to_internal_value(self, data):
        try:
            with warnings.catch_warnings():
                warnings.simplefilter('error', Image.DecompressionBombWarning)
                return super().to_internal_value(data)
        except (Image.DecompressionBombError, Image.DecompressionBombWarning) as error:
            raise serializers.ValidationError('Image dimensions exceed the allowed limit.') from error


def validate_image_file(image):
    if image.size > MAX_IMAGE_SIZE:
        raise serializers.ValidationError('Each image must be 5 MB or smaller.')

    try:
        image.seek(0)
        with warnings.catch_warnings():
            warnings.simplefilter('error', Image.DecompressionBombWarning)
            with Image.open(image) as uploaded_image:
                if uploaded_image.format not in ALLOWED_IMAGE_FORMATS:
                    raise serializers.ValidationError('Upload a JPEG, PNG, or WebP image.')
                if uploaded_image.width * uploaded_image.height > MAX_IMAGE_PIXELS:
                    raise serializers.ValidationError('Each image must be 40 megapixels or smaller.')
                uploaded_image.verify()
        image.seek(0)
    except (
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
        UnidentifiedImageError,
        OSError,
        ValueError,
    ):
        raise serializers.ValidationError('The uploaded file is not a valid image.')
    return image


class CategorySerializer(serializers.ModelSerializer):
    image = SafeImageField(required=False, allow_null=True)
    resource_count = serializers.SerializerMethodField()

    class Meta:
        model = Category
        fields = ('id', 'name', 'description', 'image', 'created_at', 'resource_count')
        read_only_fields = ('id', 'created_at', 'resource_count')

    def get_resource_count(self, category):
        return getattr(category, 'resource_count', None)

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
    name = serializers.SerializerMethodField()

    def get_name(self, owner):
        return owner.get_full_name().strip() or 'Lendora member'


class ResourceImageSerializer(serializers.ModelSerializer):
    class Meta:
        model = ResourceImage
        fields = ('id', 'image', 'uploaded_at')
        read_only_fields = ('id', 'uploaded_at')


class ResourceImageUploadSerializer(serializers.Serializer):
    image = SafeImageField()

    def validate_image(self, image):
        return validate_image_file(image)


class ReportEvidenceUploadSerializer(serializers.Serializer):
    image = SafeImageField()

    def validate_image(self, image):
        return validate_image_file(image)


class NullableDurationField(serializers.IntegerField):
    def to_internal_value(self, data):
        if data == '':
            return None
        return super().to_internal_value(data)


class PrivateCoordinateField(serializers.DecimalField):
    def to_internal_value(self, data):
        if data == '':
            return None
        return super().to_internal_value(data)

    def get_attribute(self, instance):
        request = self.context.get('request')
        user = getattr(request, 'user', None)
        if not (
            user
            and user.is_authenticated
            and (
                user.is_staff
                or user.is_superuser
                or instance.owner_id == user.pk
            )
        ):
            return None
        return super().get_attribute(instance)


class ResourceSerializer(serializers.ModelSerializer):
    owner = ResourceOwnerSerializer(read_only=True)
    owner_profile_id = serializers.IntegerField(source='owner_id', read_only=True)
    tags = serializers.JSONField(required=False)
    category = CategorySerializer(read_only=True)
    category_id = serializers.PrimaryKeyRelatedField(
        source='category',
        queryset=Category.objects.all(),
        write_only=True,
    )
    images = ResourceImageSerializer(many=True, read_only=True)
    latitude = PrivateCoordinateField(
        max_digits=9,
        decimal_places=6,
        min_value=-90,
        max_value=90,
        required=False,
        allow_null=True,
    )
    longitude = PrivateCoordinateField(
        max_digits=9,
        decimal_places=6,
        min_value=-180,
        max_value=180,
        required=False,
        allow_null=True,
    )
    distance_km = serializers.SerializerMethodField()
    map_latitude = serializers.SerializerMethodField()
    map_longitude = serializers.SerializerMethodField()
    is_favorite = serializers.SerializerMethodField()
    is_owner = serializers.SerializerMethodField()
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
            'owner_profile_id',
            'title',
            'description',
            'category',
            'category_id',
            'condition',
            'location',
            'tags',
            'city',
            'state',
            'availability_status',
            'latitude',
            'longitude',
            'map_latitude',
            'map_longitude',
            'distance_km',
            'is_favorite',
            'is_owner',
            'minimum_lending_days',
            'maximum_lending_days',
            'images',
            'created_at',
            'updated_at',
        )
        read_only_fields = ('id', 'owner', 'created_at', 'updated_at')

    def validate_location(self, value):
        location = value.strip()
        try:
            validate_approximate_location(location)
        except DjangoValidationError as error:
            raise serializers.ValidationError(error.messages)
        return location

    def validate_tags(self, value):
        if not isinstance(value, list):
            raise serializers.ValidationError('Provide tags as a list of strings.')
        tags = []
        for value_item in value:
            if not isinstance(value_item, str):
                raise serializers.ValidationError('Each tag must be text.')
            tag = value_item.strip()
            if len(tag) > 40:
                raise serializers.ValidationError('Each tag must be 40 characters or fewer.')
            if tag and tag.casefold() not in {existing.casefold() for existing in tags}:
                tags.append(tag)
            if len(tags) > 12:
                raise serializers.ValidationError('A resource can have up to 12 tags.')
        return tags

    def validate_city(self, value):
        return value.strip()

    def validate_state(self, value):
        return value.strip()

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
        latitude = attrs.get('latitude', getattr(self.instance, 'latitude', None))
        longitude = attrs.get('longitude', getattr(self.instance, 'longitude', None))
        if (latitude is None) != (longitude is None):
            raise serializers.ValidationError({
                'latitude': 'Provide both approximate latitude and longitude, or leave both blank.',
            })
        return attrs

    def get_distance_km(self, resource):
        distance = getattr(resource, 'distance_km', None)
        return round(float(distance), 1) if distance is not None else None

    def get_map_latitude(self, resource):
        if resource.latitude is None:
            return None
        return float(resource.latitude.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP))

    def get_map_longitude(self, resource):
        if resource.longitude is None:
            return None
        return float(resource.longitude.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP))

    def get_is_favorite(self, resource):
        if hasattr(resource, 'is_favorite'):
            return bool(resource.is_favorite)
        request = self.context.get('request')
        user = getattr(request, 'user', None)
        return bool(
            user
            and user.is_authenticated
            and resource.favorites.filter(user=user).exists()
        )

    def get_is_owner(self, resource):
        request = self.context.get('request')
        user = getattr(request, 'user', None)
        return bool(user and user.is_authenticated and resource.owner_id == user.pk)


class BorrowRequestSerializer(serializers.ModelSerializer):
    resource_id = serializers.PrimaryKeyRelatedField(
        source='resource',
        queryset=Resource.objects.select_related('owner', 'category').prefetch_related('images'),
        write_only=True,
    )
    resource = ResourceSerializer(read_only=True)
    borrower = ResourceOwnerSerializer(read_only=True)
    lender = ResourceOwnerSerializer(source='resource.owner', read_only=True)
    borrower_profile_id = serializers.IntegerField(source='borrower_id', read_only=True)
    lender_profile_id = serializers.IntegerField(source='resource.owner_id', read_only=True)
    viewer_is_borrower = serializers.SerializerMethodField()
    viewer_is_lender = serializers.SerializerMethodField()
    can_confirm_collection = serializers.SerializerMethodField()

    class Meta:
        model = BorrowRequest
        fields = (
            'id',
            'resource',
            'resource_id',
            'borrower',
            'borrower_profile_id',
            'lender',
            'lender_profile_id',
            'viewer_is_borrower',
            'viewer_is_lender',
            'can_confirm_collection',
            'start_date',
            'expected_return_date',
            'message',
            'purpose',
            'status',
            'created_at',
            'updated_at',
        )
        read_only_fields = ('id', 'borrower', 'status', 'created_at', 'updated_at')

    def get_viewer_is_borrower(self, borrow_request):
        request = self.context.get('request')
        user = getattr(request, 'user', None)
        return bool(user and user.is_authenticated and borrow_request.borrower_id == user.pk)

    def get_viewer_is_lender(self, borrow_request):
        request = self.context.get('request')
        user = getattr(request, 'user', None)
        return bool(user and user.is_authenticated and borrow_request.resource.owner_id == user.pk)

    def get_can_confirm_collection(self, borrow_request):
        request = self.context.get('request')
        user = getattr(request, 'user', None)
        today = timezone.localdate()
        return bool(
            user
            and user.is_authenticated
            and borrow_request.borrower_id == user.pk
            and borrow_request.status == BorrowRequest.Status.APPROVED
            and borrow_request.start_date <= today <= borrow_request.expected_return_date
        )

    def validate(self, attrs):
        resource = attrs.get('resource')
        start_date = attrs.get('start_date')
        return_date = attrs.get('expected_return_date')
        if not resource:
            return attrs

        request = self.context.get('request')
        if not request or not request.user.is_authenticated:
            raise serializers.ValidationError({'detail': 'Authentication is required.'})
        if resource.owner_id == request.user.pk:
            raise serializers.ValidationError({'resource_id': 'You cannot request your own resource.'})
        booked_statuses = (
            BorrowRequest.Status.APPROVED,
            BorrowRequest.Status.ACTIVE,
            BorrowRequest.Status.RETURN_REQUESTED,
            BorrowRequest.Status.OVERDUE,
        )
        can_request_borrowed = (
            resource.availability_status == Resource.Availability.BORROWED
            and BorrowRequest.objects.filter(resource=resource, status__in=booked_statuses).exists()
        )
        if resource.availability_status != Resource.Availability.AVAILABLE and not can_request_borrowed:
            raise serializers.ValidationError({'resource_id': 'This resource is not currently available.'})

        if start_date and start_date < timezone.localdate():
            raise serializers.ValidationError({'start_date': 'The start date cannot be in the past.'})

        if start_date and return_date:
            duration = (return_date - start_date).days
            if duration < 1:
                raise serializers.ValidationError({
                    'expected_return_date': 'The expected return date must be after the start date.',
                })
            if resource.minimum_lending_days and duration < resource.minimum_lending_days:
                raise serializers.ValidationError({
                    'expected_return_date': (
                        f'This resource must be borrowed for at least '
                        f'{resource.minimum_lending_days} days.'
                    ),
                })
            if resource.maximum_lending_days and duration > resource.maximum_lending_days:
                raise serializers.ValidationError({
                    'expected_return_date': (
                        f'This resource can be borrowed for no more than '
                        f'{resource.maximum_lending_days} days.'
                    ),
                })

        open_statuses = (
            BorrowRequest.Status.PENDING,
            BorrowRequest.Status.APPROVED,
            BorrowRequest.Status.ACTIVE,
            BorrowRequest.Status.RETURN_REQUESTED,
            BorrowRequest.Status.OVERDUE,
        )
        if BorrowRequest.objects.filter(
            resource=resource,
            borrower=request.user,
            status__in=open_statuses,
        ).exists():
            raise serializers.ValidationError({
                'resource_id': 'You already have an open request for this resource.',
            })
        return attrs
