from datetime import timedelta

from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from resources.borrowing_views import refresh_request_statuses
from resources.models import BorrowRequest, Category, Resource

from .models import Notification
from .services import create_borrowing_reminders


class NotificationWorkflowTests(APITestCase):
    def setUp(self):
        user_model = get_user_model()
        self.lender = user_model.objects.create_user(
            username='lender@example.com',
            email='lender@example.com',
            password='strong-password-123',
        )
        self.borrower = user_model.objects.create_user(
            username='borrower@example.com',
            email='borrower@example.com',
            password='strong-password-123',
        )
        self.admin = user_model.objects.create_superuser(
            username='admin@example.com',
            email='admin@example.com',
            password='strong-password-123',
        )
        self.category = Category.objects.create(name='Books')
        self.resource = Resource.objects.create(
            owner=self.lender,
            title='Community cookbook',
            description='A well-kept cookbook.',
            category=self.category,
            condition=Resource.Condition.GOOD,
            location='Kochi',
        )

    def create_request(self, *, status_value=BorrowRequest.Status.PENDING, start_date=None, return_date=None):
        today = timezone.localdate()
        return BorrowRequest.objects.create(
            resource=self.resource,
            borrower=self.borrower,
            start_date=start_date or today + timedelta(days=1),
            expected_return_date=return_date or today + timedelta(days=3),
            message='I would like to borrow this.',
            status=status_value,
        )

    def test_borrow_request_notifications_and_user_scoped_read_actions(self):
        self.client.force_authenticate(self.borrower)
        response = self.client.post('/api/borrow-requests/', {
            'resource_id': self.resource.pk,
            'start_date': (timezone.localdate() + timedelta(days=1)).isoformat(),
            'expected_return_date': (timezone.localdate() + timedelta(days=3)).isoformat(),
            'message': 'I would like to borrow this.',
        })
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        request_id = response.data['id']

        lender_notification = Notification.objects.get(user=self.lender)
        self.assertEqual(
            lender_notification.notification_type,
            Notification.Type.BORROW_REQUEST_RECEIVED,
        )

        self.client.force_authenticate(self.lender)
        response = self.client.get('/api/notifications/')
        self.assertEqual(response.data['unread_count'], 1)
        self.assertEqual(len(response.data['results']), 1)
        self.assertEqual(
            self.client.post(f'/api/notifications/{lender_notification.pk}/read/').status_code,
            status.HTTP_200_OK,
        )
        self.assertEqual(
            self.client.delete(f'/api/notifications/{lender_notification.pk}/').status_code,
            status.HTTP_204_NO_CONTENT,
        )

        self.client.force_authenticate(self.borrower)
        self.assertEqual(
            self.client.get('/api/notifications/').data['results'],
            [],
        )
        self.assertEqual(
            self.client.post(f'/api/notifications/{lender_notification.pk}/read/').status_code,
            status.HTTP_404_NOT_FOUND,
        )

        self.client.force_authenticate(self.lender)
        self.assertEqual(
            self.client.post(f'/api/borrow-requests/{request_id}/approve/').status_code,
            status.HTTP_200_OK,
        )
        borrower_notification = Notification.objects.get(
            user=self.borrower,
            notification_type=Notification.Type.BORROW_REQUEST_APPROVED,
        )
        self.assertFalse(borrower_notification.is_read)

    def test_status_changes_and_upcoming_reminders_are_idempotent(self):
        today = timezone.localdate()
        borrow_request = self.create_request(
            status_value=BorrowRequest.Status.APPROVED,
            start_date=today - timedelta(days=1),
            return_date=today + timedelta(days=1),
        )
        refresh_request_statuses(BorrowRequest.objects.filter(pk=borrow_request.pk))
        borrow_request.refresh_from_db()
        self.assertEqual(borrow_request.status, BorrowRequest.Status.APPROVED)
        self.assertFalse(Notification.objects.filter(
            notification_type=Notification.Type.COLLECTION_CONFIRMED,
            related_object_id=borrow_request.pk,
        ).exists())

        self.client.force_authenticate(self.borrower)
        collected = self.client.post(f'/api/borrow-requests/{borrow_request.pk}/start/')
        borrow_request.refresh_from_db()
        self.assertEqual(collected.status_code, status.HTTP_200_OK)
        self.assertEqual(borrow_request.status, BorrowRequest.Status.ACTIVE)
        self.assertEqual(Notification.objects.filter(
            notification_type=Notification.Type.COLLECTION_CONFIRMED,
            related_object_id=borrow_request.pk,
        ).count(), 2)

        create_borrowing_reminders()
        create_borrowing_reminders()
        self.assertEqual(
            Notification.objects.filter(
                notification_type=Notification.Type.UPCOMING_RETURN,
                related_object_id=borrow_request.pk,
            ).count(),
            2,
        )

    def test_overdue_transition_notifies_borrower_and_lender(self):
        today = timezone.localdate()
        borrow_request = self.create_request(
            status_value=BorrowRequest.Status.ACTIVE,
            start_date=today - timedelta(days=3),
            return_date=today - timedelta(days=1),
        )
        refresh_request_statuses(BorrowRequest.objects.filter(pk=borrow_request.pk))

        self.assertEqual(
            Notification.objects.filter(
                notification_type=Notification.Type.OVERDUE_RESOURCE,
                related_object_id=borrow_request.pk,
            ).count(),
            2,
        )

    def test_review_and_report_events_are_created_for_the_right_recipients(self):
        today = timezone.localdate()
        self.create_request(
            status_value=BorrowRequest.Status.COMPLETED,
            start_date=today - timedelta(days=3),
            return_date=today - timedelta(days=1),
        )
        self.client.force_authenticate(self.borrower)
        review_response = self.client.post(
            f'/api/resources/{self.resource.pk}/reviews/',
            {'rating': 5, 'comment': 'Very helpful.'},
        )
        self.assertEqual(review_response.status_code, status.HTTP_201_CREATED)
        self.assertTrue(Notification.objects.filter(
            user=self.lender,
            notification_type=Notification.Type.NEW_REVIEW,
        ).exists())

        report_response = self.client.post(
            f'/api/resources/{self.resource.pk}/reports/',
            {'reason': 'Incorrect listing details', 'details': 'The description is incomplete.'},
        )
        self.assertEqual(report_response.status_code, status.HTTP_201_CREATED)
        self.assertTrue(Notification.objects.filter(
            user=self.admin,
            notification_type=Notification.Type.RESOURCE_REPORTED,
        ).exists())
        self.assertFalse(Notification.objects.filter(
            user=self.lender,
            notification_type=Notification.Type.RESOURCE_REPORTED,
        ).exists())

        list_reviews = self.client.get(f'/api/resources/{self.resource.pk}/reviews/')
        self.assertEqual(list_reviews.status_code, status.HTTP_200_OK)
        self.assertEqual(list_reviews.data['average_rating'], 5.0)
        self.assertTrue(list_reviews.data['has_reviewed'])
        self.assertFalse(list_reviews.data['can_review'])
        admin_notif = Notification.objects.get(
            user=self.admin,
            notification_type=Notification.Type.RESOURCE_REPORTED,
        )
        self.assertEqual(admin_notif.link, '/admin-portal')
