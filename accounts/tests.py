from datetime import date, timedelta
from io import BytesIO
from tempfile import TemporaryDirectory
import time
from urllib.parse import parse_qs, urlparse

from django.contrib.auth import get_user_model
from django.core import mail
from django.core import signing
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from PIL import Image
from rest_framework import status
from rest_framework.test import APITestCase

from resources.models import BorrowRequest, Category, Resource


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class SignupApiTests(APITestCase):
    def test_signup_creates_user_with_hashed_password(self):
        response = self.client.post(
            '/api/auth/signup/',
            {
                'name': 'Lendora Member',
                'email': 'member@example.com',
                'role': 'lender',
                'password': 'a-strong-password-123',
                'confirm_password': 'a-strong-password-123',
            },
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        user = get_user_model().objects.get(email='member@example.com')
        self.assertEqual(user.first_name, 'Lendora Member')
        self.assertEqual(user.role, get_user_model().Role.LENDER)
        self.assertTrue(user.check_password('a-strong-password-123'))

    def test_signup_rejects_duplicate_email_case_insensitively(self):
        get_user_model().objects.create_user(
            username='member@example.com',
            email='member@example.com',
            password='a-strong-password-123',
        )

        response = self.client.post(
            '/api/auth/signup/',
            {
                'name': 'Another Member',
                'email': 'MEMBER@example.com',
                'role': 'borrower',
                'password': 'a-strong-password-123',
                'confirm_password': 'a-strong-password-123',
            },
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_signup_rejects_mismatched_password_confirmation(self):
        response = self.client.post(
            '/api/auth/signup/',
            {
                'name': 'Lendora Member',
                'email': 'member@example.com',
                'role': 'borrower',
                'password': 'a-strong-password-123',
                'confirm_password': 'a-different-password-123',
            },
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('confirm_password', response.data)

    def test_signup_rejects_admin_role(self):
        response = self.client.post(
            '/api/auth/signup/',
            {
                'name': 'New Admin',
                'email': 'admin@example.com',
                'role': 'admin',
                'password': 'a-strong-password-123',
                'confirm_password': 'a-strong-password-123',
            },
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_login_returns_jwt_tokens_for_email_and_password(self):
        get_user_model().objects.create_user(
            username='member@example.com',
            email='member@example.com',
            password='a-strong-password-123',
        )

        response = self.client.post(
            '/api/auth/login/',
            {'username': 'member@example.com', 'password': 'a-strong-password-123'},
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn('access', response.data)
        self.assertIn('refresh', response.data)
        self.assertIn('access_token', response.data)
        self.assertIn('refresh_token', response.data)
        self.assertEqual(response.data['role'], get_user_model().Role.BORROWER)

    def test_superuser_login_returns_admin_role(self):
        user = get_user_model().objects.create_superuser(
            username='admin',
            email='admin@gmail.com',
            password='a-strong-password-123',
        )

        response = self.client.post(
            '/api/auth/login/',
            {'username': 'admin@gmail.com', 'password': 'a-strong-password-123'},
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['role'], 'admin')

        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {response.data['access']}")
        me_response = self.client.get('/api/auth/me/')
        self.assertEqual(me_response.status_code, status.HTTP_200_OK)
        self.assertEqual(me_response.data['role'], 'admin')

        self.client.credentials()
        self.assertTrue(self.client.login(username=user.username, password='a-strong-password-123'))
        admin_response = self.client.get('/admin/')
        self.assertEqual(admin_response.status_code, status.HTTP_200_OK)

    def test_refresh_verify_me_and_logout_token_flow(self):
        user = get_user_model().objects.create_user(
            username='member@example.com',
            email='member@example.com',
            password='a-strong-password-123',
            role=get_user_model().Role.BORROWER,
        )

        login_response = self.client.post(
            '/api/auth/login/',
            {'username': 'member@example.com', 'password': 'a-strong-password-123'},
            format='json',
        )
        self.assertEqual(login_response.status_code, status.HTTP_200_OK)

        access_token = login_response.data['access']
        refresh_token = login_response.data['refresh']
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {access_token}')

        verify_response = self.client.post(
            '/api/auth/verify/',
            {'token': access_token},
            format='json',
        )
        self.assertEqual(verify_response.status_code, status.HTTP_200_OK)

        me_response = self.client.get('/api/auth/me/')
        self.assertEqual(me_response.status_code, status.HTTP_200_OK)
        self.assertEqual(me_response.data['email'], user.email)

        refresh_response = self.client.post(
            '/api/auth/refresh/',
            {'refresh': refresh_token},
            format='json',
        )
        self.assertEqual(refresh_response.status_code, status.HTTP_200_OK)
        self.assertIn('access', refresh_response.data)
        self.assertIn('refresh', refresh_response.data)

        rotated_refresh_token = refresh_response.data['refresh']
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {refresh_response.data["access"]}')
        logout_response = self.client.post(
            '/api/auth/logout/',
            {'refresh': rotated_refresh_token},
            format='json',
        )
        self.assertEqual(logout_response.status_code, status.HTTP_204_NO_CONTENT)

    def test_logout_rejects_another_users_refresh_token(self):
        user_model = get_user_model()
        user_a = user_model.objects.create_user(
            username='a@example.com',
            email='a@example.com',
            password='a-strong-password-123',
        )
        user_b = user_model.objects.create_user(
            username='b@example.com',
            email='b@example.com',
            password='a-strong-password-123',
        )
        login_a = self.client.post(
            '/api/auth/login/',
            {'username': user_a.email, 'password': 'a-strong-password-123'},
            format='json',
        )
        login_b = self.client.post(
            '/api/auth/login/',
            {'username': user_b.email, 'password': 'a-strong-password-123'},
            format='json',
        )

        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {login_b.data['access']}")
        response = self.client.post(
            '/api/auth/logout/',
            {'refresh': login_a.data['refresh']},
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        refresh_a = self.client.post(
            '/api/auth/refresh/',
            {'refresh': login_a.data['refresh']},
            format='json',
        )
        self.assertEqual(refresh_a.status_code, status.HTTP_200_OK)

    @override_settings(REST_FRAMEWORK={
        'DEFAULT_AUTHENTICATION_CLASSES': (
            'rest_framework_simplejwt.authentication.JWTAuthentication',
        ),
        'DEFAULT_PAGINATION_CLASS': 'rest_framework.pagination.PageNumberPagination',
        'PAGE_SIZE': 12,
        'DEFAULT_THROTTLE_RATES': {
            'auth_login': '2/min',
            'auth_refresh': '60/min',
            'auth_signup': '10/hour',
            'auth_verification': '5/hour',
            'auth_password_reset': '5/hour',
        },
    })
    def test_login_is_rate_limited(self):
        cache.clear()
        for _ in range(2):
            self.client.post(
                '/api/auth/login/',
                {'username': 'unknown@example.com', 'password': 'wrong-password'},
                format='json',
            )
        throttled = self.client.post(
            '/api/auth/login/',
            {'username': 'unknown@example.com', 'password': 'wrong-password'},
            format='json',
        )
        cache.clear()
        self.assertEqual(throttled.status_code, status.HTTP_429_TOO_MANY_REQUESTS)


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class EmailLifecycleApiTests(APITestCase):
    def setUp(self):
        cache.clear()
        mail.outbox.clear()

    def signup(self, email):
        return self.client.post(
            '/api/auth/signup/',
            {
                'name': 'Email Lifecycle Member',
                'email': email,
                'role': 'borrower',
                'password': 'strong-password-123',
                'confirm_password': 'strong-password-123',
            },
            format='json',
        )

    def email_query_value(self, index, endpoint, key):
        body = mail.outbox[index].body
        link = next(
            line.strip()
            for line in body.splitlines()
            if f'/{endpoint}?' in line
        )
        return parse_qs(urlparse(link).query)[key][0]

    def test_signup_does_not_require_verification_email_before_login(self):
        email = 'member-without-verification@example.com'
        signup_response = self.signup(email)

        self.assertEqual(signup_response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(signup_response.data['detail'], 'Account created. You can log in now.')
        self.assertEqual(mail.outbox, [])
        user = get_user_model().objects.get(email=email)
        self.assertTrue(user.email_verified)
        login = self.client.post(
            '/api/auth/login/',
            {'username': email, 'password': 'strong-password-123'},
            format='json',
        )
        self.assertEqual(login.status_code, status.HTTP_200_OK)

    def test_existing_unverified_account_can_log_in(self):
        email = 'legacy-unverified@example.com'
        get_user_model().objects.create_user(
            username=email,
            email=email,
            password='strong-password-123',
            email_verified=False,
        )

        response = self.client.post(
            '/api/auth/login/',
            {'username': email, 'password': 'strong-password-123'},
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)

    @override_settings(EMAIL_VERIFICATION_TIMEOUT_SECONDS=1)
    def test_expired_verification_token_is_rejected(self):
        from accounts.email_services import EMAIL_VERIFICATION_SALT

        user = get_user_model().objects.create_user(
            username='expired-verify@example.com',
            email='expired-verify@example.com',
            password='strong-password-123',
            email_verified=False,
        )
        token = signing.dumps(
            {'user_id': user.pk, 'email': user.email},
            salt=EMAIL_VERIFICATION_SALT,
            compress=True,
        )
        time.sleep(2.1)

        response = self.client.post(
            '/api/auth/verify-email/',
            {'token': token},
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_resend_verification_uses_the_same_safe_message_for_unknown_email(self):
        email = 'resend-member@example.com'
        get_user_model().objects.create_user(
            username=email,
            email=email,
            password='strong-password-123',
            email_verified=False,
        )
        existing = self.client.post(
            '/api/auth/resend-verification/',
            {'email': email},
            format='json',
        )
        unknown = self.client.post(
            '/api/auth/resend-verification/',
            {'email': 'unknown-member@example.com'},
            format='json',
        )

        self.assertEqual(existing.status_code, status.HTTP_202_ACCEPTED)
        self.assertEqual(unknown.status_code, status.HTTP_202_ACCEPTED)
        self.assertEqual(existing.data, unknown.data)
        self.assertNotIn(email, str(existing.data))
        self.assertEqual(len(mail.outbox), 1)

    def test_password_reset_is_generic_single_use_and_revokes_old_refresh_token(self):
        email = 'reset-member@example.com'
        user = get_user_model().objects.create_user(
            username=email,
            email=email,
            password='old-password-123',
            email_verified=True,
        )
        old_login = self.client.post(
            '/api/auth/login/',
            {'username': email, 'password': 'old-password-123'},
            format='json',
        )
        old_refresh = old_login.data['refresh']
        existing = self.client.post(
            '/api/auth/password-reset/request/',
            {'email': email},
            format='json',
        )
        unknown = self.client.post(
            '/api/auth/password-reset/request/',
            {'email': 'unknown-reset@example.com'},
            format='json',
        )
        uid = self.email_query_value(0, 'reset-password', 'uid')
        token = self.email_query_value(0, 'reset-password', 'token')
        payload = {
            'uid': uid,
            'token': token,
            'new_password': 'new-strong-password-12345',
            'confirm_password': 'new-strong-password-12345',
        }

        self.assertEqual(existing.status_code, status.HTTP_202_ACCEPTED)
        self.assertEqual(existing.data, unknown.data)
        self.assertNotIn(email, str(existing.data))
        self.assertEqual(len(mail.outbox), 1)
        reset = self.client.post(
            '/api/auth/password-reset/confirm/',
            payload,
            format='json',
        )
        replay = self.client.post(
            '/api/auth/password-reset/confirm/',
            payload,
            format='json',
        )
        old_login_after_reset = self.client.post(
            '/api/auth/login/',
            {'username': email, 'password': 'old-password-123'},
            format='json',
        )
        new_login = self.client.post(
            '/api/auth/login/',
            {'username': email, 'password': 'new-strong-password-12345'},
            format='json',
        )
        old_refresh_response = self.client.post(
            '/api/auth/refresh/',
            {'refresh': old_refresh},
            format='json',
        )

        self.assertEqual(reset.status_code, status.HTTP_200_OK)
        self.assertNotIn(token, str(reset.data))
        self.assertEqual(replay.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(old_login_after_reset.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(new_login.status_code, status.HTTP_200_OK)
        self.assertEqual(old_refresh_response.status_code, status.HTTP_401_UNAUTHORIZED)
        user.refresh_from_db()
        self.assertTrue(user.check_password('new-strong-password-12345'))

    @override_settings(PASSWORD_RESET_TIMEOUT=1)
    def test_expired_password_reset_token_is_rejected(self):
        email = 'expired-reset@example.com'
        get_user_model().objects.create_user(
            username=email,
            email=email,
            password='old-password-123',
            email_verified=True,
        )
        self.client.post(
            '/api/auth/password-reset/request/',
            {'email': email},
            format='json',
        )
        uid = self.email_query_value(0, 'reset-password', 'uid')
        token = self.email_query_value(0, 'reset-password', 'token')
        time.sleep(2.1)

        response = self.client.post(
            '/api/auth/password-reset/confirm/',
            {
                'uid': uid,
                'token': token,
                'new_password': 'new-strong-password-12345',
                'confirm_password': 'new-strong-password-12345',
            },
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)


class PreferredLocationApiTests(APITestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username='location@example.com',
            email='location@example.com',
            password='strong-password-123',
        )
        self.other_user = user_model.objects.create_user(
            username='other-location@example.com',
            email='other-location@example.com',
            password='strong-password-123',
        )

    def test_preferred_location_is_authenticated_and_private(self):
        self.assertEqual(
            self.client.get('/api/auth/location/').status_code,
            status.HTTP_401_UNAUTHORIZED,
        )
        self.client.force_authenticate(self.user)
        saved = self.client.put(
            '/api/auth/location/',
            {
                'latitude': '10.012345',
                'longitude': '76.012345',
                'city': 'Kochi',
                'state': 'Kerala',
            },
            format='json',
        )

        self.assertEqual(saved.status_code, status.HTTP_200_OK)
        self.assertEqual(saved.data['latitude'], '10.012345')
        self.assertEqual(saved.data['city'], 'Kochi')
        self.client.force_authenticate(self.other_user)
        other_location = self.client.get('/api/auth/location/')
        self.assertIsNone(other_location.data['latitude'])
        self.assertEqual(other_location.data['city'], '')

    def test_preferred_location_requires_valid_coordinate_pairs(self):
        self.client.force_authenticate(self.user)
        missing_pair = self.client.put(
            '/api/auth/location/',
            {'latitude': '10.0', 'city': 'Kochi'},
            format='json',
        )
        out_of_range = self.client.put(
            '/api/auth/location/',
            {'latitude': '91', 'longitude': '76'},
            format='json',
        )

        self.assertEqual(missing_pair.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(out_of_range.status_code, status.HTTP_400_BAD_REQUEST)


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class ProfileApiTests(APITestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.media_dir = TemporaryDirectory()
        cls.media_settings = override_settings(MEDIA_ROOT=cls.media_dir.name)
        cls.media_settings.enable()

    @classmethod
    def tearDownClass(cls):
        cls.media_settings.disable()
        cls.media_dir.cleanup()
        super().tearDownClass()

    def setUp(self):
        mail.outbox.clear()
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username='profile-owner@example.com',
            email='profile-owner@example.com',
            password='strong-password-123',
            first_name='Profile Owner',
            role=user_model.Role.BORROWER,
        )
        self.other_user = user_model.objects.create_user(
            username='profile-other@example.com',
            email='profile-other@example.com',
            password='strong-password-123',
            first_name='Other Member',
            role=user_model.Role.LENDER,
        )
        self.category = Category.objects.create(name='Profile tools')

    def image_upload(self, name='avatar.png'):
        content = BytesIO()
        Image.new('RGB', (2, 2), color='green').save(content, format='PNG')
        return SimpleUploadedFile(name, content.getvalue(), content_type='image/png')

    def create_resource(self, owner, title, availability=Resource.Availability.AVAILABLE):
        return Resource.objects.create(
            owner=owner,
            title=title,
            description='A profile test resource.',
            category=self.category,
            condition=Resource.Condition.GOOD,
            location='Kochi',
            city='Kochi',
            availability_status=availability,
        )

    def create_request(self, resource, borrower, request_status):
        return BorrowRequest.objects.create(
            resource=resource,
            borrower=borrower,
            start_date=date.today(),
            expected_return_date=date.today() + timedelta(days=2),
            message='A profile activity test.',
            status=request_status,
        )

    def test_self_profile_requires_authentication_and_exposes_only_profile_fields(self):
        self.assertEqual(self.client.get('/api/profile/').status_code, status.HTTP_401_UNAUTHORIZED)
        self.client.force_authenticate(self.user)

        response = self.client.get('/api/profile/')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['email'], self.user.email)
        self.assertEqual(response.data['full_name'], 'Profile Owner')
        for field in ('password', 'role', 'is_staff', 'is_superuser', 'last_login'):
            self.assertNotIn(field, response.data)

    def test_profile_update_changes_only_authenticated_users_profile(self):
        self.client.force_authenticate(self.user)
        response = self.client.patch(
            '/api/profile/update/',
            {
                'full_name': 'Updated Profile Name',
                'email': 'updated-profile@example.com',
                'current_password': 'strong-password-123',
                'phone_number': '+1 (415) 555-0132',
                'bio': 'Sharing tools with my neighbors.',
                'city': 'Oakland',
                'location': 'Temescal',
                'role': 'lender',
                'is_staff': True,
                'is_superuser': True,
                'password': 'attacker-chosen-password',
            },
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['email'], 'updated-profile@example.com')
        self.assertNotIn('verification_email_sent', response.data)
        self.assertEqual(mail.outbox, [])
        self.assertEqual(response.data['full_name'], 'Updated Profile Name')
        self.assertEqual(response.data['phone_number'], '+1 (415) 555-0132')
        self.user.refresh_from_db()
        self.assertEqual(self.user.username, 'updated-profile@example.com')
        self.assertTrue(self.user.email_verified)
        self.assertEqual(self.user.role, get_user_model().Role.BORROWER)
        self.assertFalse(self.user.is_staff)
        self.assertFalse(self.user.is_superuser)
        self.assertTrue(self.user.check_password('strong-password-123'))
        self.client.force_authenticate(user=None)
        login_response = self.client.post(
            '/api/auth/login/',
            {'username': 'updated-profile@example.com', 'password': 'strong-password-123'},
            format='json',
        )
        self.assertEqual(login_response.status_code, status.HTTP_200_OK)

        self.client.force_authenticate(self.other_user)
        other_response = self.client.patch(
            '/api/profile/update/',
            {'full_name': 'Updated Other Member'},
            format='json',
        )
        self.assertEqual(other_response.status_code, status.HTTP_200_OK)
        self.user.refresh_from_db()
        self.assertEqual(self.user.get_full_name(), 'Updated Profile Name')

    def test_profile_update_validates_email_phone_and_image(self):
        user_model = get_user_model()
        user_model.objects.create_user(
            username='taken@example.com',
            email='taken@example.com',
            password='strong-password-123',
        )
        self.client.force_authenticate(self.user)

        duplicate_email = self.client.patch(
            '/api/profile/update/',
            {'email': 'TAKEN@example.com'},
            format='json',
        )
        invalid_phone = self.client.patch(
            '/api/profile/update/',
            {'phone_number': 'call me'},
            format='json',
        )
        invalid_image = self.client.patch(
            '/api/profile/update/',
            {'profile_picture': SimpleUploadedFile(
                'not-an-image.png',
                b'not an image',
                content_type='image/png',
            )},
            format='multipart',
        )
        valid_image = self.client.patch(
            '/api/profile/update/',
            {'profile_picture': self.image_upload()},
            format='multipart',
        )

        self.assertEqual(duplicate_email.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(invalid_phone.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(invalid_image.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(valid_image.status_code, status.HTTP_200_OK)
        self.assertTrue(valid_image.data['profile_picture'].endswith('.png'))

    def test_profile_email_change_requires_valid_current_password(self):
        self.client.force_authenticate(self.user)
        missing_password = self.client.patch(
            '/api/profile/update/',
            {'email': 'new-email@example.com'},
            format='json',
        )
        wrong_password = self.client.patch(
            '/api/profile/update/',
            {'email': 'new-email@example.com', 'current_password': 'wrong-password'},
            format='json',
        )

        self.assertEqual(missing_password.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('current_password', missing_password.data)
        self.assertEqual(wrong_password.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('current_password', wrong_password.data)
        self.user.refresh_from_db()
        self.assertEqual(self.user.email, 'profile-owner@example.com')

    def test_public_profile_excludes_private_data_and_unavailable_resources(self):
        available = self.create_resource(self.user, 'Available public item')
        self.create_resource(
            self.user,
            'Unavailable private item',
            availability=Resource.Availability.UNAVAILABLE,
        )
        self.user.phone_number = '+1 415 555 0132'
        self.user.location = 'Private home location'
        self.user.city = 'Oakland'
        self.user.save()

        response = self.client.get(f'/api/users/{self.user.pk}/')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['full_name'], 'Profile Owner')
        self.assertEqual(response.data['city'], 'Oakland')
        self.assertEqual(response.data['listed_resources_count'], 1)
        self.assertEqual([item['id'] for item in response.data['listed_resources']], [available.pk])
        for field in ('email', 'phone_number', 'location', 'role', 'is_staff', 'is_superuser', 'activity'):
            self.assertNotIn(field, response.data)

    def test_private_activity_counts_are_available_only_on_own_profile(self):
        own_resource = self.create_resource(self.user, 'Lent resource')
        borrowed_resource = self.create_resource(self.other_user, 'Borrowed resource')
        self.create_request(own_resource, self.other_user, BorrowRequest.Status.COMPLETED)
        self.create_request(borrowed_resource, self.user, BorrowRequest.Status.COMPLETED)
        self.client.force_authenticate(self.user)

        own_profile = self.client.get('/api/profile/')
        public_profile = self.client.get(f'/api/users/{self.user.pk}/')

        self.assertEqual(own_profile.data['activity']['lending']['completed_count'], 1)
        self.assertEqual(own_profile.data['activity']['borrowing']['completed_count'], 1)
        self.assertNotIn('activity', public_profile.data)