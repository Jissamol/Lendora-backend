from io import BytesIO
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from PIL import Image
from rest_framework import status
from rest_framework.test import APITestCase

from .models import Category, Favorite, Resource, ResourceImage


class ResourceApiTests(APITestCase):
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
        user_model = get_user_model()
        self.owner = user_model.objects.create_user(
            username='owner@example.com',
            email='owner@example.com',
            password='strong-password-123',
        )
        self.other_user = user_model.objects.create_user(
            username='other@example.com',
            email='other@example.com',
            password='strong-password-123',
        )
        self.admin = user_model.objects.create_superuser(
            username='admin@example.com',
            email='admin@example.com',
            password='strong-password-123',
        )
        self.category = Category.objects.create(name='Tools')
        self.resource = Resource.objects.create(
            owner=self.owner,
            title='Cordless drill',
            description='A useful household drill.',
            category=self.category,
            condition=Resource.Condition.GOOD,
            location='Kochi',
        )

    def image_upload(self, name):
        content = BytesIO()
        Image.new('RGB', (2, 2), color='green').save(content, format='PNG')
        return SimpleUploadedFile(name, content.getvalue(), content_type='image/png')

    def test_create_resource_assigns_authenticated_owner_and_uploads_multiple_images(self):
        self.client.force_authenticate(self.owner)
        response = self.client.post(
            '/api/resources/',
            {
                'title': 'Garden shears',
                'description': 'Sharp, clean, and ready to use.',
                'category_id': self.category.pk,
                'condition': 'like_new',
                'location': 'Kochi',
                'availability_status': 'available',
                'minimum_lending_days': 1,
                'maximum_lending_days': 7,
                'owner': self.other_user.pk,
                'images': [self.image_upload('first.png'), self.image_upload('second.png')],
            },
            format='multipart',
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        resource = Resource.objects.get(pk=response.data['id'])
        self.assertEqual(resource.owner, self.owner)
        self.assertEqual(resource.images.count(), 2)

    def test_unauthenticated_users_cannot_create_resources(self):
        response = self.client.post(
            '/api/resources/',
            {'title': 'Ladder'},
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_invalid_image_content_is_rejected(self):
        self.client.force_authenticate(self.owner)
        response = self.client.post(
            '/api/resources/',
            {
                'title': 'Garden shears',
                'description': 'Ready to use.',
                'category_id': self.category.pk,
                'condition': 'good',
                'location': 'Kochi',
                'images': [SimpleUploadedFile('not-image.png', b'not an image', content_type='image/png')],
            },
            format='multipart',
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(Resource.objects.filter(title='Garden shears').exists())

    @patch('resources.serializers.MAX_IMAGE_SIZE', 1)
    def test_image_size_limit_is_enforced(self):
        self.client.force_authenticate(self.owner)
        response = self.client.post(
            '/api/resources/',
            {
                'title': 'Garden shears',
                'description': 'Ready to use.',
                'category_id': self.category.pk,
                'condition': 'good',
                'location': 'Kochi',
                'images': [self.image_upload('large.png')],
            },
            format='multipart',
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(Resource.objects.filter(title='Garden shears').exists())

    def test_browsing_search_and_category_filter(self):
        response = self.client.get('/api/resources/?search=household&category=%s' % self.category.pk)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['count'], 1)
        self.assertEqual(response.data['results'][0]['title'], self.resource.title)

    def test_available_resource_details_are_readable_without_authentication(self):
        response = self.client.get(f'/api/resources/{self.resource.pk}/')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['owner'], {'name': 'Lendora member'})
        self.assertNotIn('email', response.data['owner'])
        self.assertIsNone(response.data['latitude'])
        self.assertIsNone(response.data['longitude'])

    def test_owner_coordinates_are_private_and_public_location_is_approximate(self):
        self.resource.latitude = '10.012345'
        self.resource.longitude = '76.012345'
        self.resource.save()

        self.client.force_authenticate(self.other_user)
        public_response = self.client.get(f'/api/resources/{self.resource.pk}/')
        self.client.force_authenticate(self.owner)
        owner_response = self.client.get(f'/api/resources/{self.resource.pk}/')

        self.assertIsNone(public_response.data['latitude'])
        self.assertIsNone(public_response.data['longitude'])
        self.assertEqual(owner_response.data['latitude'], '10.012345')
        self.assertEqual(owner_response.data['longitude'], '76.012345')

    def test_owner_can_clear_optional_coordinates(self):
        self.resource.latitude = '10.012345'
        self.resource.longitude = '76.012345'
        self.resource.save()
        self.client.force_authenticate(self.owner)

        response = self.client.patch(
            f'/api/resources/{self.resource.pk}/',
            {'latitude': '', 'longitude': ''},
            format='multipart',
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.resource.refresh_from_db()
        self.assertIsNone(self.resource.latitude)
        self.assertIsNone(self.resource.longitude)

    def test_search_matches_category_case_insensitively_and_location_filter(self):
        response = self.client.get('/api/resources/?search=TOOLS&location=chI')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['count'], 1)

    def test_nearest_sort_and_distance_filter_use_private_coordinates(self):
        self.resource.latitude = '10.000000'
        self.resource.longitude = '76.000000'
        self.resource.save()
        farther = Resource.objects.create(
            owner=self.owner,
            title='Farther resource',
            description='Another shared item.',
            category=self.category,
            condition=Resource.Condition.GOOD,
            location='Kochi',
            latitude='10.100000',
            longitude='76.100000',
        )
        response = self.client.get(
            '/api/resources/?latitude=10.001&longitude=76.001&sort=nearest&distance_km=5',
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['count'], 1)
        self.assertEqual(response.data['results'][0]['id'], self.resource.pk)
        self.assertIsNotNone(response.data['results'][0]['distance_km'])
        self.assertIsNone(response.data['results'][0]['latitude'])
        self.assertIsNone(response.data['results'][0]['longitude'])
        self.assertNotEqual(farther.pk, response.data['results'][0]['id'])

    def test_nearest_sort_requires_an_origin(self):
        response = self.client.get('/api/resources/?sort=nearest')

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('sort', response.data)

    def test_resource_location_rejects_street_addresses_and_postal_codes(self):
        self.client.force_authenticate(self.owner)
        response = self.client.post(
            '/api/resources/',
            {
                'title': 'Ladder',
                'description': 'A sturdy ladder.',
                'category_id': self.category.pk,
                'condition': 'good',
                'location': '12 Main Road, Kochi 682001',
            },
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('location', response.data)

    def test_authenticated_user_can_save_and_remove_a_favorite(self):
        self.client.force_authenticate(self.other_user)
        save_response = self.client.post(f'/api/resources/{self.resource.pk}/favorite/')
        favorites_response = self.client.get('/api/resources/favorites/')
        remove_response = self.client.delete(f'/api/resources/{self.resource.pk}/favorite/')
        empty_response = self.client.get('/api/resources/favorites/')

        self.assertEqual(save_response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(favorites_response.data['count'], 1)
        self.assertTrue(favorites_response.data['results'][0]['is_favorite'])
        self.assertEqual(remove_response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertEqual(empty_response.data['count'], 0)
        self.assertFalse(Favorite.objects.filter(user=self.other_user).exists())

    def test_condition_and_availability_filters(self):
        response = self.client.get('/api/resources/?condition=good&availability=available')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['count'], 1)

    def test_resource_lists_are_paginated(self):
        Resource.objects.bulk_create([
            Resource(
                owner=self.owner,
                title=f'Community item {index}',
                description='A shared community resource.',
                category=self.category,
                condition=Resource.Condition.GOOD,
                location='Kochi',
            )
            for index in range(13)
        ])

        response = self.client.get('/api/resources/')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['count'], 14)
        self.assertEqual(len(response.data['results']), 12)
        self.assertIsNotNone(response.data['next'])

    def test_only_resource_owner_can_remove_an_image(self):
        image = ResourceImage.objects.create(
            resource=self.resource,
            image=self.image_upload('resource.png'),
        )
        self.client.force_authenticate(self.other_user)
        forbidden_response = self.client.delete(
            f'/api/resources/{self.resource.pk}/images/{image.pk}/',
        )
        self.client.force_authenticate(self.owner)
        deleted_response = self.client.delete(
            f'/api/resources/{self.resource.pk}/images/{image.pk}/',
        )

        self.assertEqual(forbidden_response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(deleted_response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(ResourceImage.objects.filter(pk=image.pk).exists())

    def test_users_cannot_update_or_delete_another_owners_resource(self):
        self.client.force_authenticate(self.other_user)
        update_response = self.client.patch(
            f'/api/resources/{self.resource.pk}/',
            {'title': 'Taken over'},
            format='json',
        )
        delete_response = self.client.delete(f'/api/resources/{self.resource.pk}/')

        self.assertEqual(update_response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(delete_response.status_code, status.HTTP_403_FORBIDDEN)
        self.resource.refresh_from_db()
        self.assertEqual(self.resource.title, 'Cordless drill')

    def test_owner_can_update_and_delete_resource(self):
        self.client.force_authenticate(self.owner)
        update_response = self.client.patch(
            f'/api/resources/{self.resource.pk}/',
            {'title': 'Updated drill'},
            format='json',
        )
        delete_response = self.client.delete(f'/api/resources/{self.resource.pk}/')

        self.assertEqual(update_response.status_code, status.HTTP_200_OK)
        self.assertEqual(delete_response.status_code, status.HTTP_204_NO_CONTENT)

    def test_admin_can_manage_another_users_resource(self):
        self.client.force_authenticate(self.admin)
        response = self.client.patch(
            f'/api/resources/{self.resource.pk}/',
            {'availability_status': 'unavailable'},
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.resource.refresh_from_db()
        self.assertEqual(self.resource.availability_status, Resource.Availability.UNAVAILABLE)

    def test_regular_users_only_browse_available_resources(self):
        self.resource.availability_status = Resource.Availability.BORROWED
        self.resource.save()

        anonymous_response = self.client.get('/api/resources/')
        self.client.force_authenticate(self.other_user)
        borrower_response = self.client.get('/api/resources/')
        self.client.force_authenticate(self.owner)
        owner_response = self.client.get('/api/resources/my-resources/')

        self.assertEqual(anonymous_response.data['count'], 0)
        self.assertEqual(borrower_response.data['count'], 0)
        self.assertEqual(owner_response.data['count'], 1)

    def test_invalid_lending_period_is_rejected(self):
        self.client.force_authenticate(self.owner)
        response = self.client.post(
            '/api/resources/',
            {
                'title': 'Ladder',
                'description': 'A sturdy ladder.',
                'category_id': self.category.pk,
                'condition': 'good',
                'location': 'Kochi',
                'minimum_lending_days': 8,
                'maximum_lending_days': 2,
            },
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('maximum_lending_days', response.data)

    def test_categories_are_readable_but_only_admins_can_create_them(self):
        public_response = self.client.get('/api/categories/')
        self.client.force_authenticate(self.owner)
        forbidden_response = self.client.post(
            '/api/categories/',
            {'name': 'Books'},
            format='json',
        )
        self.client.force_authenticate(self.admin)
        created_response = self.client.post(
            '/api/categories/',
            {'name': 'Books', 'description': 'Reading material'},
            format='json',
        )

        self.assertEqual(public_response.status_code, status.HTTP_200_OK)
        self.assertEqual(forbidden_response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(created_response.status_code, status.HTTP_201_CREATED)

    def test_category_in_use_cannot_be_deleted(self):
        self.client.force_authenticate(self.admin)
        response = self.client.delete(f'/api/categories/{self.category.pk}/')

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertTrue(Category.objects.filter(pk=self.category.pk).exists())

    def test_category_names_are_unique_without_case_sensitivity(self):
        self.client.force_authenticate(self.admin)
        response = self.client.post('/api/categories/', {'name': 'tools'}, format='json')

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
