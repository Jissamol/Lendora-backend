from datetime import timedelta
from io import BytesIO
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.utils import timezone
from PIL import Image
from rest_framework import status
from rest_framework.test import APITestCase

from notifications.models import Notification

from .models import BorrowRequest, Category, Favorite, Resource, ResourceImage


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

    def test_search_matches_resource_tags(self):
        self.resource.tags = ['cordless', 'carpentry']
        self.resource.save(update_fields=('tags',))

        response = self.client.get('/api/resources/?search=carpentry')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['count'], 1)
        self.assertEqual(response.data['results'][0]['id'], self.resource.pk)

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
        self.resource.city = 'Kochi'
        self.resource.state = 'Kerala'
        self.resource.save()

        self.client.force_authenticate(self.other_user)
        public_response = self.client.get(f'/api/resources/{self.resource.pk}/')
        self.client.force_authenticate(self.owner)
        owner_response = self.client.get(f'/api/resources/{self.resource.pk}/')

        self.assertIsNone(public_response.data['latitude'])
        self.assertIsNone(public_response.data['longitude'])
        self.assertEqual(public_response.data['map_latitude'], 10.01)
        self.assertEqual(public_response.data['map_longitude'], 76.01)
        self.assertEqual(public_response.data['city'], 'Kochi')
        self.assertEqual(public_response.data['state'], 'Kerala')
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

    def test_location_filter_matches_city_and_state(self):
        self.resource.city = 'Kochi'
        self.resource.state = 'Kerala'
        self.resource.save()

        response = self.client.get('/api/resources/?city=kochi&state=KERALA')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['count'], 1)
        self.assertEqual(response.data['results'][0]['city'], 'Kochi')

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

    def test_one_kilometer_radius_uses_database_filtering(self):
        self.resource.latitude = '10.000000'
        self.resource.longitude = '76.000000'
        self.resource.save()
        nearby = Resource.objects.create(
            owner=self.owner,
            title='Nearby item',
            description='Within one kilometer.',
            category=self.category,
            condition=Resource.Condition.GOOD,
            location='Kochi',
            latitude='10.003000',
            longitude='76.000000',
        )
        Resource.objects.create(
            owner=self.owner,
            title='Distant item',
            description='Outside one kilometer.',
            category=self.category,
            condition=Resource.Condition.GOOD,
            location='Kochi',
            latitude='10.020000',
            longitude='76.000000',
        )

        response = self.client.get(
            '/api/resources/?latitude=10&longitude=76&distance_km=1&sort=nearest',
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['count'], 2)
        self.assertEqual(
            {item['id'] for item in response.data['results']},
            {self.resource.pk, nearby.pk},
        )

    def test_zero_distance_radius_is_rejected(self):
        response = self.client.get(
            '/api/resources/?latitude=10&longitude=76&distance_km=0',
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('distance_km', response.data)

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
        save_response = self.client.post(f'/api/favourites/{self.resource.pk}/')
        duplicate_response = self.client.post(f'/api/resources/{self.resource.pk}/favorite/')
        check_response = self.client.get(f'/api/favourites/check/{self.resource.pk}/')
        favorites_response = self.client.get('/api/favourites/')
        remove_response = self.client.delete(f'/api/resources/{self.resource.pk}/favorite/')
        empty_response = self.client.get('/api/resources/favorites/')

        self.assertEqual(save_response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(duplicate_response.status_code, status.HTTP_200_OK)
        self.assertTrue(check_response.data['is_favorite'])
        self.assertEqual(favorites_response.data['count'], 1)
        self.assertTrue(favorites_response.data['results'][0]['is_favorite'])
        self.assertEqual(favorites_response.data['results'][0]['title'], self.resource.title)
        self.assertEqual(favorites_response.data['results'][0]['category']['name'], self.category.name)
        self.assertEqual(remove_response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertEqual(empty_response.data['count'], 0)
        self.assertFalse(Favorite.objects.filter(user=self.other_user).exists())

    def test_favorite_endpoints_require_authentication(self):
        self.assertEqual(self.client.get('/api/favourites/').status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(
            self.client.post(f'/api/favourites/{self.resource.pk}/').status_code,
            status.HTTP_401_UNAUTHORIZED,
        )
        self.assertEqual(
            self.client.get(f'/api/favourites/check/{self.resource.pk}/').status_code,
            status.HTTP_401_UNAUTHORIZED,
        )

    def test_users_cannot_favorite_their_own_resources(self):
        self.client.force_authenticate(self.owner)

        response = self.client.post(f'/api/favourites/{self.resource.pk}/')

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(Favorite.objects.filter(user=self.owner, resource=self.resource).exists())

    def test_check_endpoint_returns_false_for_unfavorited_resource(self):
        self.client.force_authenticate(self.other_user)

        response = self.client.get(f'/api/favourites/check/{self.resource.pk}/')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data, {'is_favorite': False})

    def test_favorite_list_is_private_and_retains_unavailable_resources(self):
        self.client.force_authenticate(self.other_user)
        self.client.post(f'/api/favourites/{self.resource.pk}/')
        self.resource.availability_status = Resource.Availability.UNAVAILABLE
        self.resource.save()

        favorite_owner_response = self.client.get('/api/favourites/')
        self.client.force_authenticate(self.owner)
        owner_response = self.client.get('/api/favourites/')
        check_response = self.client.get(f'/api/favourites/check/{self.resource.pk}/')

        self.assertEqual(favorite_owner_response.data['count'], 1)
        self.assertEqual(
            favorite_owner_response.data['results'][0]['availability_status'],
            Resource.Availability.UNAVAILABLE,
        )
        self.assertEqual(owner_response.data['count'], 0)
        self.assertFalse(check_response.data['is_favorite'])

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

    def test_owner_cannot_delete_or_reset_availability_during_active_borrowing(self):
        today = timezone.localdate()
        BorrowRequest.objects.create(
            resource=self.resource,
            borrower=self.other_user,
            start_date=today,
            expected_return_date=today + timedelta(days=2),
            message='Need this drill.',
            status=BorrowRequest.Status.ACTIVE,
        )
        self.resource.availability_status = Resource.Availability.BORROWED
        self.resource.save(update_fields=('availability_status',))

        self.client.force_authenticate(self.other_user)
        participant_detail = self.client.get(f'/api/resources/{self.resource.pk}/')
        self.assertEqual(participant_detail.status_code, status.HTTP_200_OK)

        self.client.force_authenticate(self.owner)
        reset_response = self.client.patch(
            f'/api/resources/{self.resource.pk}/',
            {'availability_status': Resource.Availability.AVAILABLE},
            format='json',
        )
        delete_response = self.client.delete(f'/api/resources/{self.resource.pk}/')

        self.assertEqual(reset_response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(delete_response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertTrue(Resource.objects.filter(pk=self.resource.pk).exists())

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


class BorrowRequestApiTests(APITestCase):
    def setUp(self):
        user_model = get_user_model()
        self.owner = user_model.objects.create_user(
            username='lender@example.com',
            email='lender@example.com',
            password='strong-password-123',
        )
        self.borrower = user_model.objects.create_user(
            username='borrower@example.com',
            email='borrower@example.com',
            password='strong-password-123',
        )
        self.other_borrower = user_model.objects.create_user(
            username='other-borrower@example.com',
            email='other-borrower@example.com',
            password='strong-password-123',
        )
        category = Category.objects.create(name='Borrowing test tools')
        self.resource = Resource.objects.create(
            owner=self.owner,
            title='Community drill',
            description='A drill available to neighbors.',
            category=category,
            condition=Resource.Condition.GOOD,
            location='Kochi',
            minimum_lending_days=1,
            maximum_lending_days=14,
        )
        self.today = timezone.localdate()

    def create_request(self, borrower=None, start_date=None, return_date=None, resource=None):
        borrower = borrower or self.borrower
        start_date = start_date or self.today + timedelta(days=2)
        return_date = return_date or start_date + timedelta(days=3)
        self.client.force_authenticate(borrower)
        return self.client.post(
            '/api/borrow-requests/',
            {
                'resource_id': (resource or self.resource).pk,
                'start_date': start_date.isoformat(),
                'expected_return_date': return_date.isoformat(),
                'message': 'I would take good care of it.',
                'purpose': 'Repair a bookshelf',
                'borrower': self.owner.pk,
            },
            format='json',
        )

    def test_create_request_assigns_borrower_and_lists_for_both_parties(self):
        response = self.create_request()

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data['status'], BorrowRequest.Status.PENDING)
        self.assertEqual(response.data['borrower']['name'], 'Lendora member')
        self.assertEqual(response.data['lender']['name'], 'Lendora member')
        self.assertEqual(response.data['resource']['id'], self.resource.pk)

        borrower_list = self.client.get('/api/borrow-requests/')
        self.client.force_authenticate(self.owner)
        lender_list = self.client.get('/api/borrow-requests/incoming/')
        self.assertEqual(borrower_list.data['count'], 1)
        self.assertEqual(lender_list.data['count'], 1)

    def test_rejects_own_unavailable_invalid_and_duplicate_requests(self):
        own_resource_response = self.create_request(resource=Resource.objects.create(
            owner=self.borrower,
            title='Borrower-owned resource',
            description='Not borrowable by its owner.',
            category=self.resource.category,
            condition=Resource.Condition.GOOD,
            location='Kochi',
        ))
        self.assertEqual(own_resource_response.status_code, status.HTTP_400_BAD_REQUEST)

        self.resource.availability_status = Resource.Availability.UNAVAILABLE
        self.resource.save()
        unavailable_response = self.create_request()
        self.assertEqual(unavailable_response.status_code, status.HTTP_400_BAD_REQUEST)

        self.resource.availability_status = Resource.Availability.AVAILABLE
        self.resource.save()
        past_response = self.create_request(start_date=self.today - timedelta(days=1))
        invalid_range_response = self.create_request(
            start_date=self.today + timedelta(days=1),
            return_date=self.today + timedelta(days=1),
        )
        self.assertEqual(past_response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(invalid_range_response.status_code, status.HTTP_400_BAD_REQUEST)

        first_response = self.create_request()
        duplicate_response = self.create_request()
        self.assertEqual(first_response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(duplicate_response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_only_owner_can_approve_and_approved_dates_cannot_overlap(self):
        start = self.today + timedelta(days=3)
        end = start + timedelta(days=3)
        first = self.create_request(start_date=start, return_date=end)
        second = self.create_request(
            borrower=self.other_borrower,
            start_date=start + timedelta(days=1),
            return_date=end + timedelta(days=1),
        )
        self.assertEqual(first.status_code, status.HTTP_201_CREATED)
        self.assertEqual(second.status_code, status.HTTP_201_CREATED)

        self.client.force_authenticate(self.borrower)
        forbidden = self.client.post(f"/api/borrow-requests/{first.data['id']}/approve/")
        self.client.force_authenticate(self.owner)
        approved = self.client.post(f"/api/borrow-requests/{first.data['id']}/approve/")
        overlapping = self.client.post(f"/api/borrow-requests/{second.data['id']}/approve/")

        self.assertEqual(forbidden.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(approved.status_code, status.HTTP_200_OK)
        self.assertEqual(approved.data['status'], BorrowRequest.Status.APPROVED)
        self.assertEqual(overlapping.status_code, status.HTTP_409_CONFLICT)

    def test_borrower_can_cancel_pending_request_and_request_again(self):
        created = self.create_request()
        self.client.force_authenticate(self.owner)
        forbidden = self.client.post(f"/api/borrow-requests/{created.data['id']}/cancel/")
        self.client.force_authenticate(self.borrower)
        cancelled = self.client.post(f"/api/borrow-requests/{created.data['id']}/cancel/")
        next_request = self.create_request()

        self.assertEqual(forbidden.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(cancelled.data['status'], BorrowRequest.Status.CANCELLED)
        self.assertEqual(next_request.status_code, status.HTTP_201_CREATED)

    def test_owner_can_reject_pending_request(self):
        created = self.create_request()
        self.client.force_authenticate(self.owner)
        rejected = self.client.post(f"/api/borrow-requests/{created.data['id']}/reject/")

        self.assertEqual(rejected.status_code, status.HTTP_200_OK)
        self.assertEqual(rejected.data['status'], BorrowRequest.Status.REJECTED)

    def test_active_request_becomes_overdue_after_return_date(self):
        created = self.create_request(
            start_date=self.today,
            return_date=self.today + timedelta(days=2),
        )
        self.client.force_authenticate(self.owner)
        approved = self.client.post(f"/api/borrow-requests/{created.data['id']}/approve/")
        self.client.force_authenticate(self.borrower)
        collection = self.client.post(f"/api/borrow-requests/{created.data['id']}/start/")
        borrow_request = BorrowRequest.objects.get(pk=created.data['id'])
        borrow_request.start_date = self.today - timedelta(days=3)
        borrow_request.expected_return_date = self.today - timedelta(days=1)
        borrow_request.save(update_fields=('start_date', 'expected_return_date'))

        response = self.client.get(f"/api/borrow-requests/{created.data['id']}/")

        self.assertEqual(approved.data['status'], BorrowRequest.Status.APPROVED)
        self.assertEqual(collection.data['status'], BorrowRequest.Status.ACTIVE)
        self.assertEqual(response.data['status'], BorrowRequest.Status.OVERDUE)

    def test_active_borrowing_can_be_returned_and_completed(self):
        created = self.create_request(
            start_date=self.today,
            return_date=self.today + timedelta(days=2),
        )
        self.client.force_authenticate(self.owner)
        approved = self.client.post(f"/api/borrow-requests/{created.data['id']}/approve/")

        self.assertEqual(approved.data['status'], BorrowRequest.Status.APPROVED)
        self.client.force_authenticate(self.borrower)
        collected = self.client.post(f"/api/borrow-requests/{created.data['id']}/start/")
        self.assertEqual(collected.data['status'], BorrowRequest.Status.ACTIVE)
        collection_notifications = Notification.objects.filter(
            notification_type=Notification.Type.COLLECTION_CONFIRMED,
            related_object_id=created.data['id'],
        )
        self.assertEqual(collection_notifications.count(), 2)
        self.assertSetEqual(
            set(collection_notifications.values_list('user_id', flat=True)),
            {self.borrower.pk, self.owner.pk},
        )
        self.resource.refresh_from_db()
        self.assertEqual(self.resource.availability_status, Resource.Availability.BORROWED)

        returned = self.client.post(f"/api/borrow-requests/{created.data['id']}/return/")
        self.client.force_authenticate(self.owner)
        completed = self.client.post(f"/api/borrow-requests/{created.data['id']}/complete/")

        self.assertEqual(returned.data['status'], BorrowRequest.Status.RETURN_REQUESTED)
        self.assertEqual(completed.data['status'], BorrowRequest.Status.COMPLETED)
        self.resource.refresh_from_db()
        self.assertEqual(self.resource.availability_status, Resource.Availability.AVAILABLE)

    def test_collection_requires_borrower_and_does_not_start_before_requested_date(self):
        start = self.today + timedelta(days=1)
        created = self.create_request(
            start_date=start,
            return_date=start + timedelta(days=2),
        )
        self.client.force_authenticate(self.owner)
        approved = self.client.post(f"/api/borrow-requests/{created.data['id']}/approve/")
        owner_cannot_collect = self.client.post(
            f"/api/borrow-requests/{created.data['id']}/start/",
        )
        self.client.force_authenticate(self.borrower)
        too_early = self.client.post(f"/api/borrow-requests/{created.data['id']}/start/")

        self.assertEqual(approved.data['status'], BorrowRequest.Status.APPROVED)
        self.assertEqual(owner_cannot_collect.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(too_early.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(
            BorrowRequest.objects.get(pk=created.data['id']).status,
            BorrowRequest.Status.APPROVED,
        )

    def test_approved_request_expires_if_collection_was_not_confirmed(self):
        created = self.create_request(
            start_date=self.today,
            return_date=self.today + timedelta(days=2),
        )
        self.client.force_authenticate(self.owner)
        approved = self.client.post(f"/api/borrow-requests/{created.data['id']}/approve/")
        borrow_request = BorrowRequest.objects.get(pk=created.data['id'])
        borrow_request.start_date = self.today - timedelta(days=3)
        borrow_request.expected_return_date = self.today - timedelta(days=1)
        borrow_request.save(update_fields=('start_date', 'expected_return_date'))

        self.client.force_authenticate(self.borrower)
        response = self.client.get(f"/api/borrow-requests/{created.data['id']}/")

        self.assertEqual(approved.data['status'], BorrowRequest.Status.APPROVED)
        self.assertEqual(response.data['status'], BorrowRequest.Status.CANCELLED)
        self.assertEqual(
            Notification.objects.filter(
                notification_type=Notification.Type.BORROW_REQUEST_CANCELLED,
                related_object_id=created.data['id'],
            ).count(),
            2,
        )
        self.assertFalse(Notification.objects.filter(
            notification_type=Notification.Type.COLLECTION_CONFIRMED,
            related_object_id=created.data['id'],
        ).exists())

    def test_request_details_are_private_to_borrower_and_lender(self):
        created = self.create_request()
        self.client.force_authenticate(self.other_borrower)
        response = self.client.get(f"/api/borrow-requests/{created.data['id']}/")

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_future_booking_allowed_while_borrowed_and_start_blocks_concurrent_active(self):
        first = self.create_request(
            start_date=self.today,
            return_date=self.today + timedelta(days=2),
        )
        self.client.force_authenticate(self.owner)
        self.client.post(f"/api/borrow-requests/{first.data['id']}/approve/")
        self.client.force_authenticate(self.borrower)
        self.client.post(f"/api/borrow-requests/{first.data['id']}/start/")

        future_request = self.create_request(
            borrower=self.other_borrower,
            start_date=self.today + timedelta(days=4),
            return_date=self.today + timedelta(days=6),
        )
        self.assertEqual(future_request.status_code, status.HTTP_201_CREATED)

        self.client.force_authenticate(self.owner)
        approved_future = self.client.post(f"/api/borrow-requests/{future_request.data['id']}/approve/")
        self.assertEqual(approved_future.status_code, status.HTTP_200_OK)

        BorrowRequest.objects.filter(pk=future_request.data['id']).update(start_date=self.today)
        self.client.force_authenticate(self.other_borrower)
        concurrent_start = self.client.post(f"/api/borrow-requests/{future_request.data['id']}/start/")
        self.assertEqual(concurrent_start.status_code, status.HTTP_400_BAD_REQUEST)

    def test_unknown_borrow_action_returns_bad_request(self):
        created = self.create_request()
        self.client.force_authenticate(self.owner)
        response = self.client.post(f"/api/borrow-requests/{created.data['id']}/unknown/")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
