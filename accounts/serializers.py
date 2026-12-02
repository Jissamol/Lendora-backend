from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from rest_framework import serializers
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer


User = get_user_model()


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