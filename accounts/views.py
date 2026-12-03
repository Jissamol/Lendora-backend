import hashlib
import hmac
import logging

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.tokens import default_token_generator
from django.contrib.auth.password_validation import validate_password
from django.core.cache import cache
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import generics, serializers, status
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.views import TokenObtainPairView
from rest_framework_simplejwt.tokens import RefreshToken

from .email_services import (
    AuthEmailDeliveryError,
    InvalidVerificationToken,
    blacklist_user_refresh_tokens,
    get_user_from_uid,
    send_password_reset_email,
    send_verification_email,
    verify_email_token,
)
from .serializers import (
    LoginSerializer,
    MyProfileSerializer,
    PreferredLocationSerializer,
    ProfileUpdateSerializer,
    PublicUserProfileSerializer,
    SignupSerializer,
)


logger = logging.getLogger(__name__)
User = get_user_model()
GENERIC_VERIFICATION_MESSAGE = (
    'If this address belongs to an active, unverified Lendora account, verification instructions will be sent.'
)
GENERIC_PASSWORD_RESET_MESSAGE = (
    'If an account exists for this address, password reset instructions will be sent.'
)
INVALID_VERIFICATION_MESSAGE = 'This verification link is invalid, expired, or already used.'
INVALID_PASSWORD_RESET_MESSAGE = 'This password reset link is invalid, expired, or already used.'


class EmailAddressSerializer(serializers.Serializer):
    email = serializers.EmailField(max_length=150)

    def validate_email(self, value):
        return value.strip().lower()


class VerifyEmailSerializer(serializers.Serializer):
    token = serializers.CharField(max_length=512, trim_whitespace=True)


class PasswordResetConfirmSerializer(serializers.Serializer):
    uid = serializers.CharField(max_length=128)
    token = serializers.CharField(max_length=256)
    new_password = serializers.CharField(
        write_only=True,
        trim_whitespace=False,
        max_length=128,
    )
    confirm_password = serializers.CharField(
        write_only=True,
        trim_whitespace=False,
        max_length=128,
    )

    def validate(self, attrs):
        if attrs['new_password'] != attrs['confirm_password']:
            raise serializers.ValidationError({
                'confirm_password': 'Passwords do not match.',
            })
        user = get_user_from_uid(attrs['uid'])
        if not user or not default_token_generator.check_token(user, attrs['token']):
            raise serializers.ValidationError({'token': INVALID_PASSWORD_RESET_MESSAGE})
        try:
            validate_password(attrs['new_password'], user=user)
        except DjangoValidationError as error:
            raise serializers.ValidationError({'new_password': error.messages}) from error
        attrs['user_id'] = user.pk
        return attrs


def _email_cooldown_key(scope, email):
    digest = hmac.new(
        settings.SECRET_KEY.encode(),
        f'{scope}:{email}'.encode(),
        hashlib.sha256,
    ).hexdigest()
    return f'auth-email-cooldown:{scope}:{digest}'


def _log_email_delivery_error(action, error):
    logger.error(
        'Authentication %s email delivery failed (%s).',
        action,
        type(error).__name__,
    )


class SignupView(generics.CreateAPIView):
    serializer_class = SignupSerializer
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'auth_signup'

    def create(self, request, *args, **kwargs):
        self.verification_email_sent = True
        response = super().create(request, *args, **kwargs)
        response.data = {
            'detail': (
                'Account created. Check your email to verify your address before logging in.'
                if self.verification_email_sent
                else 'Account created, but the verification email could not be sent. Please request another email.'
            ),
            'verification_email_sent': self.verification_email_sent,
        }
        return response

    def perform_create(self, serializer):
        user = serializer.save()
        try:
            send_verification_email(user)
        except AuthEmailDeliveryError as error:
            self.verification_email_sent = False
            _log_email_delivery_error('verification', error)


class VerifyEmailView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'auth_verification'

    def post(self, request):
        serializer = VerifyEmailSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            verify_email_token(serializer.validated_data['token'])
        except InvalidVerificationToken:
            return Response(
                {'detail': INVALID_VERIFICATION_MESSAGE},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response({'detail': 'Email verified. You can now sign in.'})


class ResendVerificationEmailView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'auth_verification'

    def post(self, request):
        serializer = EmailAddressSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email = serializer.validated_data['email']
        user = User.objects.filter(
            email__iexact=email,
            is_active=True,
            email_verified=False,
        ).first()
        if user and cache.add(
            _email_cooldown_key('verification', email),
            True,
            timeout=settings.AUTH_EMAIL_REQUEST_COOLDOWN_SECONDS,
        ):
            try:
                send_verification_email(user)
            except AuthEmailDeliveryError as error:
                _log_email_delivery_error('verification', error)
        return Response(
            {'detail': GENERIC_VERIFICATION_MESSAGE},
            status=status.HTTP_202_ACCEPTED,
        )


class PasswordResetRequestView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'auth_password_reset'

    def post(self, request):
        serializer = EmailAddressSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email = serializer.validated_data['email']
        user = User.objects.filter(
            email__iexact=email,
            is_active=True,
        ).first()
        if user and cache.add(
            _email_cooldown_key('password-reset', email),
            True,
            timeout=settings.AUTH_EMAIL_REQUEST_COOLDOWN_SECONDS,
        ):
            try:
                send_password_reset_email(user)
            except AuthEmailDeliveryError as error:
                _log_email_delivery_error('password reset', error)
        return Response(
            {'detail': GENERIC_PASSWORD_RESET_MESSAGE},
            status=status.HTTP_202_ACCEPTED,
        )


class PasswordResetConfirmView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'auth_password_reset'

    def post(self, request):
        serializer = PasswordResetConfirmSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        token = serializer.validated_data['token']
        with transaction.atomic():
            user = User.objects.select_for_update().filter(
                pk=serializer.validated_data['user_id'],
                is_active=True,
            ).first()
            if not user or not default_token_generator.check_token(user, token):
                return Response(
                    {'detail': INVALID_PASSWORD_RESET_MESSAGE},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            user.set_password(serializer.validated_data['new_password'])
            user.save(update_fields=('password',))
            blacklist_user_refresh_tokens(user)
        return Response({'detail': 'Password reset. You can now sign in with your new password.'})


class LoginView(TokenObtainPairView):
    serializer_class = LoginSerializer


class MeView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        user = request.user
        role = 'admin' if user.is_superuser or user.is_staff else user.role
        return Response({
            'id': user.id,
            'name': user.get_full_name(),
            'email': user.email,
            'role': role,
        })


class PreferredLocationView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        serializer = PreferredLocationSerializer(request.user)
        return Response(serializer.data)

    def put(self, request):
        serializer = PreferredLocationSerializer(request.user, data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)

    def patch(self, request):
        serializer = PreferredLocationSerializer(request.user, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)


class MyProfileView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        serializer = MyProfileSerializer(
            request.user,
            context={'request': request},
        )
        return Response(serializer.data)


class ProfileUpdateView(APIView):
    permission_classes = [IsAuthenticated]
    parser_classes = [JSONParser, MultiPartParser, FormParser]

    def patch(self, request):
        previous_email = request.user.email
        serializer = ProfileUpdateSerializer(
            request.user,
            data=request.data,
            partial=True,
            context={'request': request},
        )
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        email_changed = user.email.casefold() != previous_email.casefold()
        verification_email_sent = None
        if email_changed:
            blacklist_user_refresh_tokens(user)
            verification_email_sent = True
            try:
                send_verification_email(user)
            except AuthEmailDeliveryError as error:
                verification_email_sent = False
                _log_email_delivery_error('verification', error)
        response_data = MyProfileSerializer(user, context={'request': request}).data
        if email_changed:
            response_data['verification_email_sent'] = verification_email_sent
        return Response(response_data)


class PublicUserProfileView(APIView):
    permission_classes = [AllowAny]

    def get(self, request, user_id):
        user = get_object_or_404(get_user_model(), pk=user_id, is_active=True)
        serializer = PublicUserProfileSerializer(
            user,
            context={'request': request},
        )
        return Response(serializer.data)


class LogoutView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        refresh_token = request.data.get('refresh')
        if not refresh_token:
            return Response(
                {'detail': 'Refresh token is required.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            RefreshToken(refresh_token).blacklist()
        except Exception:
            return Response(
                {'detail': 'Invalid refresh token.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        return Response(status=status.HTTP_204_NO_CONTENT)