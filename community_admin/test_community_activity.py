from datetime import timedelta

from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from resources.models import (
    BorrowRequest,
    Category,
    CommunityActivityEvent,
    Resource,
)


class CommunityActivityApiTests(APITestCase):
    def setUp(self):
        user_model = get_user_model()
        self.lender = user_model.objects.create_user(
            username='activity-lender@example.com',
            email='activity-lender@example.com',
            password='strong-password-123',
            role='lender',
        )
        self.borrower = user_model.objects.create_user(
            username='activity-borrower@example.com',
            email='activity-borrower@example.com',
            password='strong-password-123',
            role='borrower',
        )
        self.category = Category.objects.create(name='Garden tools')
        self.resource = Resource.objects.create(
            owner=self.lender,
            title='Pruning shears',
            description='Useful for garden maintenance.',
            category=self.category,
            condition=Resource.Condition.GOOD,
            location='Kochi',
        )

    def test_public_dashboard_uses_database_activity_without_private_details(self):
        borrow_request = BorrowRequest.objects.create(
            resource=self.resource,
            borrower=self.borrower,
            start_date=timezone.localdate() - timedelta(days=4),
            expected_return_date=timezone.localdate() - timedelta(days=1),
            message='Private borrowing message',
            purpose='Private borrowing purpose',
            status=BorrowRequest.Status.PENDING,
        )
        borrow_request.status = BorrowRequest.Status.COMPLETED
        borrow_request.save(update_fields=('status', 'updated_at'))

        response = self.client.get('/api/community/activity/')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['stats'], {
            'total_resources': 1,
            'completed_transactions': 1,
            'active_lenders': 1,
            'active_borrowers': 1,
            'active_members': 2,
        })
        self.assertEqual(response.data['popular_categories'][0]['name'], 'Garden tools')
        self.assertEqual(response.data['recent_resources'][0]['title'], 'Pruning shears')
        self.assertEqual(
            response.data['recent_completed_transactions'][0]['resource_title'],
            'Pruning shears',
        )
        self.assertEqual(response.data['activity_feed'][0]['type'], 'borrowing_completed')
        self.assertNotIn('borrower', response.data['activity_feed'][0])
        self.assertNotIn('message', response.data['activity_feed'][0])
        self.assertNotIn('purpose', response.data['activity_feed'][0])
        self.assertNotIn('email', response.data['activity_feed'][0])
        self.assertEqual(len(response.data['monthly_activity']), 12)

    def test_feed_records_a_resource_becoming_available_again(self):
        self.resource.availability_status = Resource.Availability.UNAVAILABLE
        self.resource.save(update_fields=('availability_status', 'updated_at'))
        self.resource.availability_status = Resource.Availability.AVAILABLE
        self.resource.save(update_fields=('availability_status', 'updated_at'))

        response = self.client.get('/api/community/activity/')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(
            CommunityActivityEvent.objects.filter(
                resource=self.resource,
                event_type=CommunityActivityEvent.EventType.RESOURCE_AVAILABLE_AGAIN,
            ).exists()
        )
        self.assertEqual(response.data['activity_feed'][0]['type'], 'resource_available_again')
