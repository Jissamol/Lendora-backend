from django.contrib.auth import get_user_model
from rest_framework import status
from rest_framework.test import APITestCase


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
            username='admin@example.com',
            email='admin@example.com',
            password='a-strong-password-123',
        )

        response = self.client.post(
            '/api/auth/login/',
            {'username': 'admin@example.com', 'password': 'a-strong-password-123'},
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