import smtplib
from urllib.parse import urlencode

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.tokens import default_token_generator
from django.core import signing
from django.core.mail import BadHeaderError, send_mail
from django.db import transaction
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken


EMAIL_VERIFICATION_SALT = 'accounts.email-verification'


class AuthEmailDeliveryError(Exception):
    pass


class InvalidVerificationToken(Exception):
    pass


def _send_auth_email(*, subject, message, email):
    try:
        sent_count = send_mail(
            subject,
            message,
            settings.DEFAULT_FROM_EMAIL,
            [email],
            fail_silently=False,
        )
    except (OSError, smtplib.SMTPException, BadHeaderError) as error:
        raise AuthEmailDeliveryError from error
    if sent_count != 1:
        raise AuthEmailDeliveryError


def send_verification_email(user):
    token = signing.dumps(
        {'user_id': user.pk, 'email': user.email},
        salt=EMAIL_VERIFICATION_SALT,
        compress=True,
    )
    link = f'{settings.FRONTEND_URL}/verify-email?{urlencode({"token": token})}'
    timeout_hours = max(1, (settings.EMAIL_VERIFICATION_TIMEOUT_SECONDS + 3599) // 3600)
    timeout_unit = 'hour' if timeout_hours == 1 else 'hours'
    _send_auth_email(
        subject='Verify your Lendora email address',
        message=(
            f'Hello {user.get_full_name().strip() or "Lendora member"},\n\n'
            f'Verify your email address by opening this link:\n{link}\n\n'
            f'This link expires in about {timeout_hours} {timeout_unit} '
            'and can only be used once. If you did not create this account, you can ignore this email.'
        ),
        email=user.email,
    )


def send_password_reset_email(user):
    uid = urlsafe_base64_encode(force_bytes(user.pk))
    token = default_token_generator.make_token(user)
    link = f'{settings.FRONTEND_URL}/reset-password?{urlencode({"uid": uid, "token": token})}'
    timeout_hours = max(1, settings.PASSWORD_RESET_TIMEOUT // 3600)
    timeout_unit = 'hour' if timeout_hours == 1 else 'hours'
    _send_auth_email(
        subject='Reset your Lendora password',
        message=(
            f'Hello {user.get_full_name().strip() or "Lendora member"},\n\n'
            f'Reset your Lendora password by opening this link:\n{link}\n\n'
            f'This link expires in about {timeout_hours} {timeout_unit} and can only be used once. '
            'If you did not request a reset, you can ignore this email.'
        ),
        email=user.email,
    )


@transaction.atomic
def verify_email_token(token):
    try:
        payload = signing.loads(
            token,
            salt=EMAIL_VERIFICATION_SALT,
            max_age=settings.EMAIL_VERIFICATION_TIMEOUT_SECONDS,
        )
        if not isinstance(payload, dict):
            raise InvalidVerificationToken
        user = get_user_model().objects.select_for_update().get(
            pk=payload.get('user_id'),
            email=payload.get('email'),
            is_active=True,
            email_verified=False,
        )
    except (
        signing.BadSignature,
        TypeError,
        ValueError,
        OverflowError,
        get_user_model().DoesNotExist,
    ) as error:
        raise InvalidVerificationToken from error

    user.email_verified = True
    user.save(update_fields=('email_verified',))
    return user


def get_user_from_uid(uid):
    try:
        user_id = force_str(urlsafe_base64_decode(uid))
        return get_user_model().objects.filter(pk=user_id, is_active=True).first()
    except (TypeError, ValueError, OverflowError, UnicodeDecodeError):
        return None


def blacklist_user_refresh_tokens(user):
    for token in OutstandingToken.objects.filter(user=user):
        BlacklistedToken.objects.get_or_create(token=token)
