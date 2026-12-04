from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.db.models import Count, Q
from rest_framework import serializers
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer

from resources.models import BorrowRequest, Resource
from resources.serializers import validate_image_file


User = get_user_model()
PROFILE_RESOURCE_LIMIT = 6
ACTIVE_BORROW_STATUSES = (
    BorrowRequest.Status.APPROVED,
    BorrowRequest.Status.ACTIVE,
    BorrowRequest.Status.RETURN_REQUESTED,
    BorrowRequest.Status.OVERDUE,
)


class ProfileResourceSerializer(serializers.ModelSerializer):
    category = serializers.CharField(source='category.name', read_only=True)
    image = serializers.SerializerMethodField()
    approximate_location = serializers.SerializerMethodField()

    class Meta:
        model = Resource
        fields = (
            'id',
            'title',
            'category',
            'condition',
            'availability_status',
            'approximate_location',
            'image',
            'created_at',
        )

    def get_image(self, resource):
        image = next(iter(resource.images.all()), None)
        if not image:
            return None
        url = image.image.url
        request = self.context.get('request')
        if request and not url.startswith(('http://', 'https://')):
            return request.build_absolute_uri(url)
        return url

    def get_approximate_location(self, resource):
        return resource.city or resource.location


def profile_resources(user, *, public):
    resources = Resource.objects.filter(owner=user)
    if public:
        resources = resources.filter(availability_status=Resource.Availability.AVAILABLE)
    return resources.select_related('category').prefetch_related('images').order_by('-created_at', '-pk')


class ProfileUpdateSerializer(serializers.ModelSerializer):
    full_name = serializers.CharField(max_length=150, required=False)
    email = serializers.EmailField(max_length=150, required=False)
    profile_picture = serializers.ImageField(required=False, allow_null=True)
    remove_profile_picture = serializers.BooleanField(write_only=True, required=False, default=False)
    current_password = serializers.CharField(
        write_only=True,
        required=False,
        allow_blank=True,
        trim_whitespace=False,
    )

    class Meta:
        model = User
        fields = (
            'full_name',
            'email',
            'phone_number',
            'bio',
            'city',
            'location',
            'profile_picture',
            'remove_profile_picture',
            'current_password',
        )
        extra_kwargs = {
            'email': {'required': False},
            'phone_number': {'required': False, 'allow_blank': True},
            'bio': {'required': False, 'allow_blank': True},
            'city': {'required': False, 'allow_blank': True},
            'location': {'required': False, 'allow_blank': True},
        }

    def validate_full_name(self, value):
        full_name = ' '.join(value.split())
        if not full_name:
            raise serializers.ValidationError('Enter your full name.')
        return full_name

    def validate_email(self, value):
        email = value.strip().lower()
        other_users = User.objects.exclude(pk=self.instance.pk)
        if other_users.filter(email__iexact=email).exists():
            raise serializers.ValidationError('An account with this email already exists.')
        if other_users.filter(username__iexact=email).exists():
            raise serializers.ValidationError('This email cannot be used as a login name.')
        return email

    def validate_phone_number(self, value):
        phone_number = value.strip()
        digits = sum(character.isdigit() for character in phone_number)
        if phone_number and (digits < 7 or digits > 15 or any(
            not (character.isdigit() or character in '+().- ')
            for character in phone_number
        )):
            raise serializers.ValidationError('Enter a valid phone number with 7 to 15 digits.')
        return phone_number

    def validate_profile_picture(self, image):
        if image is not None:
            validate_image_file(image)
        return image

    def validate(self, attrs):
        if attrs.get('remove_profile_picture') and attrs.get('profile_picture') is not None:
            raise serializers.ValidationError({
                'profile_picture': 'Upload a new picture or remove the current picture, not both.',
            })
        new_email = attrs.get('email')
        if new_email is not None and new_email.casefold() != self.instance.email.casefold():
            current_password = attrs.get('current_password', '')
            if not current_password or not self.instance.check_password(current_password):
                raise serializers.ValidationError({
                    'current_password': 'Enter your current password to change your email address.',
                })
        return attrs

    def update(self, instance, validated_data):
        full_name = validated_data.pop('full_name', None)
        remove_picture = validated_data.pop('remove_profile_picture', False)
        validated_data.pop('current_password', None)
        old_picture = instance.profile_picture
        old_picture_name = old_picture.name if old_picture else None
        if full_name is not None:
            first_name, separator, last_name = full_name.partition(' ')
            instance.first_name = first_name
            instance.last_name = last_name if separator else ''
        if 'email' in validated_data:
            instance.username = validated_data['email']
        if remove_picture:
            instance.profile_picture = None
        for field, value in validated_data.items():
            setattr(instance, field, value)
        instance.save()
        new_picture_name = instance.profile_picture.name if instance.profile_picture else None
        if old_picture_name and old_picture_name != new_picture_name:
            old_picture.storage.delete(old_picture_name)
        return instance


class MyProfileSerializer(serializers.ModelSerializer):
    full_name = serializers.SerializerMethodField()
    joined_at = serializers.DateTimeField(source='date_joined', read_only=True)
    activity = serializers.SerializerMethodField()
    listed_resources_count = serializers.SerializerMethodField()
    listed_resources = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = (
            'id',
            'full_name',
            'email',
            'email_verified',
            'phone_number',
            'bio',
            'city',
            'location',
            'profile_picture',
            'joined_at',
            'activity',
            'listed_resources_count',
            'listed_resources',
        )
        read_only_fields = fields

    def get_full_name(self, user):
        return user.get_full_name().strip() or 'Lendora member'

    def get_activity(self, user):
        lending = BorrowRequest.objects.filter(resource__owner=user).aggregate(
            request_count=Count('pk'),
            active_count=Count('pk', filter=Q(status__in=ACTIVE_BORROW_STATUSES)),
            completed_count=Count('pk', filter=Q(status=BorrowRequest.Status.COMPLETED)),
        )
        borrowing = BorrowRequest.objects.filter(borrower=user).aggregate(
            request_count=Count('pk'),
            active_count=Count('pk', filter=Q(status__in=ACTIVE_BORROW_STATUSES)),
            completed_count=Count('pk', filter=Q(status=BorrowRequest.Status.COMPLETED)),
        )
        return {'lending': lending, 'borrowing': borrowing}

    def get_listed_resources_count(self, user):
        return Resource.objects.filter(owner=user).count()

    def get_listed_resources(self, user):
        resources = profile_resources(user, public=False)[:PROFILE_RESOURCE_LIMIT]
        return ProfileResourceSerializer(resources, many=True, context=self.context).data


class PublicUserProfileSerializer(serializers.ModelSerializer):
    full_name = serializers.SerializerMethodField()
    joined_at = serializers.DateTimeField(source='date_joined', read_only=True)
    listed_resources_count = serializers.SerializerMethodField()
    listed_resources = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = (
            'id',
            'full_name',
            'bio',
            'city',
            'profile_picture',
            'joined_at',
            'listed_resources_count',
            'listed_resources',
        )
        read_only_fields = fields

    def get_full_name(self, user):
        return user.get_full_name().strip() or 'Lendora member'

    def get_listed_resources_count(self, user):
        return Resource.objects.filter(
            owner=user,
            availability_status=Resource.Availability.AVAILABLE,
        ).count()

    def get_listed_resources(self, user):
        resources = profile_resources(user, public=True)[:PROFILE_RESOURCE_LIMIT]
        return ProfileResourceSerializer(resources, many=True, context=self.context).data


class SignupSerializer(serializers.Serializer):
    name = serializers.CharField(source='first_name', max_length=150)
    email = serializers.EmailField(max_length=150)
    role = serializers.ChoiceField(choices=User.Role.choices)
    password = serializers.CharField(write_only=True, trim_whitespace=False)
    confirm_password = serializers.CharField(write_only=True, trim_whitespace=False)

    def validate_email(self, value):
        normalized_email = value.strip().lower()
        if User.objects.filter(email__iexact=normalized_email).exists():
            raise serializers.ValidationError('An account with this email already exists.')
        return normalized_email

    def validate_password(self, value):
        validate_password(value)
        return value

    def validate(self, attrs):
        if attrs['password'] != attrs['confirm_password']:
            raise serializers.ValidationError({'confirm_password': 'Passwords do not match.'})
        return attrs

    def create(self, validated_data):
        email = validated_data['email']
        return User.objects.create_user(
            username=email,
            email=email,
            first_name=validated_data['first_name'].strip(),
            role=validated_data['role'],
            password=validated_data['password'],
            email_verified=True,
        )


class LoginSerializer(TokenObtainPairSerializer):
    @classmethod
    def get_token(cls, user):
        token = super().get_token(user)
        token['role'] = user.role
        token['email'] = user.email
        token['name'] = user.get_full_name()
        token['is_superuser'] = user.is_superuser
        return token

    def validate(self, attrs):
        identifier = attrs.get(get_user_model().USERNAME_FIELD)
        if isinstance(identifier, str) and '@' in identifier:
            user = get_user_model().objects.filter(
                email__iexact=identifier.strip(),
            ).only('username').first()
            if user:
                attrs[get_user_model().USERNAME_FIELD] = user.get_username()
        data = super().validate(attrs)
        data['role'] = 'admin' if self.user.is_superuser or self.user.is_staff else self.user.role
        data['access_token'] = data['access']
        data['refresh_token'] = data['refresh']
        return data


class PreferredLocationSerializer(serializers.ModelSerializer):
    latitude = serializers.DecimalField(
        source='preferred_latitude',
        max_digits=9,
        decimal_places=6,
        min_value=-90,
        max_value=90,
        required=False,
        allow_null=True,
    )
    longitude = serializers.DecimalField(
        source='preferred_longitude',
        max_digits=9,
        decimal_places=6,
        min_value=-180,
        max_value=180,
        required=False,
        allow_null=True,
    )
    city = serializers.CharField(source='preferred_city', max_length=100, required=False, allow_blank=True)
    state = serializers.CharField(source='preferred_state', max_length=100, required=False, allow_blank=True)

    class Meta:
        model = User
        fields = ('latitude', 'longitude', 'city', 'state')

    def validate(self, attrs):
        latitude = attrs.get('preferred_latitude', self.instance.preferred_latitude)
        longitude = attrs.get('preferred_longitude', self.instance.preferred_longitude)
        if (latitude is None) != (longitude is None):
            raise serializers.ValidationError({
                'latitude': 'Provide both coordinates or clear both coordinates.',
            })
        if 'preferred_city' in attrs:
            attrs['preferred_city'] = attrs['preferred_city'].strip()
        if 'preferred_state' in attrs:
            attrs['preferred_state'] = attrs['preferred_state'].strip()
        return attrs