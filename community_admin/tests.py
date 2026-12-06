from datetime import timedelta

from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from resources.models import BorrowRequest, Category, Resource, ResourceReport
from notifications.models import Notification

from .models import AdminActionLog, BorrowingDispute


class CommunityAdminApiTests(APITestCase):
    def setUp(self):
        user_model = get_user_model()
        self.admin = user_model.objects.create_user(
            username='admin@example.com',
            email='admin@example.com',
            password='strong-password-123',
            is_staff=True,
        )
        self.member = user_model.objects.create_user(
            username='member@example.com',
            email='member@example.com',
            first_name='Community Member',
            password='strong-password-123',
            role='borrower',
        )
        self.lender = user_model.objects.create_user(
            username='lender@example.com',
            email='lender@example.com',
            password='strong-password-123',
            role='lender',
        )
        self.category = Category.objects.create(name='Tools')
        self.resource = Resource.objects.create(
            owner=self.lender,
            title='Cordless drill',
            description='A drill for household jobs.',
            category=self.category,
            condition=Resource.Condition.GOOD,
            location='Kochi',
        )
        self.borrow_request = BorrowRequest.objects.create(
            resource=self.resource,
            borrower=self.member,
            start_date=timezone.localdate() - timedelta(days=4),
            expected_return_date=timezone.localdate() - timedelta(days=1),
            message='Need this for a repair.',
            status=BorrowRequest.Status.OVERDUE,
        )
        self.report = ResourceReport.objects.create(
            resource=self.resource,
            resource_title=self.resource.title,
            reporter=self.member,
            reason='Unsafe listing',
            details='The description has concerning information.',
        )

    def test_admin_dashboard_returns_real_database_counts(self):
        BorrowingDispute.objects.create(
            borrow_request=self.borrow_request,
            reporter=self.member,
            subject='Damaged item',
            description='The drill casing is cracked.',
            condition_before='good',
            condition_after='damaged',
        )
        self.client.force_authenticate(self.admin)
        response = self.client.get('/api/admin/dashboard/')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['stats']['total_users'], 3)
        self.assertEqual(response.data['stats']['active_users'], 3)
        self.assertEqual(response.data['stats']['total_resources'], 1)
        self.assertEqual(response.data['stats']['available_resources'], 1)
        self.assertEqual(response.data['stats']['overdue_resources'], 1)
        self.assertEqual(response.data['stats']['open_listing_reports'], 1)
        self.assertEqual(response.data['stats']['open_disputes'], 1)
        self.assertEqual(len(response.data['monthly']), 12)
        self.assertEqual(response.data['popular_categories'][0]['resource_count'], 1)

    def test_admin_user_search_filter_detail_and_suspension_are_audited(self):
        self.client.force_authenticate(self.admin)
        listing = self.client.get('/api/admin/users/?search=member&role=borrower&status=active')
        detail = self.client.get(f'/api/admin/users/{self.member.pk}/')
        suspended = self.client.post(
            f'/api/admin/users/{self.member.pk}/suspend/',
            {'reason': 'Policy review'},
            format='json',
        )

        self.assertEqual(listing.status_code, status.HTTP_200_OK)
        self.assertEqual(listing.data['count'], 1)
        self.assertEqual(listing.data['results'][0]['email'], self.member.email)
        self.assertEqual(detail.status_code, status.HTTP_200_OK)
        self.assertEqual(detail.data['borrow_request_count'], 1)
        self.assertEqual(detail.data['recent_borrow_requests'][0]['participation'], 'borrower')
        self.assertEqual(suspended.status_code, status.HTTP_200_OK)
        self.member.refresh_from_db()
        self.assertFalse(self.member.is_active)
        self.assertTrue(AdminActionLog.objects.filter(action='user.suspend').exists())

        restored = self.client.post(
            f'/api/admin/users/{self.member.pk}/reactivate/',
            {},
            format='json',
        )
        self.assertEqual(restored.status_code, status.HTTP_200_OK)
        self.member.refresh_from_db()
        self.assertTrue(self.member.is_active)

    def test_non_admin_cannot_access_admin_api_and_admin_cannot_suspend_self(self):
        self.client.force_authenticate(self.member)
        forbidden = self.client.get('/api/admin/dashboard/')
        self.client.force_authenticate(self.admin)
        self_suspend = self.client.post(
            f'/api/admin/users/{self.admin.pk}/suspend/',
            {},
            format='json',
        )

        self.assertEqual(forbidden.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(self_suspend.status_code, status.HTTP_400_BAD_REQUEST)
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.is_active)

    def test_listing_report_moderation_and_resource_deletion_keep_report_history(self):
        self.client.force_authenticate(self.admin)
        reports = self.client.get('/api/admin/resource-reports/?status=open')
        update = self.client.patch(
            f'/api/admin/resource-reports/{self.report.pk}/',
            {'status': 'resolved', 'moderation_note': 'Reviewed and addressed.'},
            format='json',
        )
        deleted = self.client.delete(f'/api/resources/{self.resource.pk}/')

        self.assertEqual(reports.status_code, status.HTTP_200_OK)
        self.assertEqual(reports.data['results'][0]['resource']['title'], self.resource.title)
        self.assertEqual(update.status_code, status.HTTP_200_OK)
        self.assertEqual(deleted.status_code, status.HTTP_204_NO_CONTENT)
        self.report.refresh_from_db()
        self.assertIsNone(self.report.resource)
        self.assertEqual(self.report.resource_title, 'Cordless drill')
        self.assertTrue(AdminActionLog.objects.filter(action='resource.delete').exists())
        self.assertTrue(AdminActionLog.objects.filter(action='listing_report.update').exists())

    def test_dispute_creation_is_participant_only_and_resolution_requires_details(self):
        self.client.force_authenticate(self.admin)
        admin_view = self.client.get(f'/api/borrow-requests/{self.borrow_request.pk}/disputes/')
        self.assertEqual(admin_view.status_code, status.HTTP_200_OK)
        self.assertFalse(admin_view.data['can_report'])

        self.client.force_authenticate(self.member)
        created = self.client.post(
            f'/api/borrow-requests/{self.borrow_request.pk}/disputes/',
            {
                'subject': 'Damaged casing',
                'description': 'The casing was cracked after use.',
                'condition_before': 'good',
                'condition_after': 'damaged',
            },
            format='json',
        )
        outsider = get_user_model().objects.create_user(
            username='outsider@example.com',
            email='outsider@example.com',
            password='strong-password-123',
        )
        self.client.force_authenticate(outsider)
        forbidden = self.client.get(f'/api/borrow-requests/{self.borrow_request.pk}/disputes/')
        self.client.force_authenticate(self.admin)
        missing_resolution = self.client.patch(
            f'/api/admin/disputes/{created.data["id"]}/',
            {'status': 'resolved'},
            format='json',
        )
        resolved = self.client.patch(
            f'/api/admin/disputes/{created.data["id"]}/',
            {'status': 'resolved', 'resolution': 'Replacement agreed by both parties.'},
            format='json',
        )

        self.assertEqual(created.status_code, status.HTTP_201_CREATED)
        self.assertEqual(forbidden.status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(missing_resolution.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(resolved.status_code, status.HTTP_200_OK)
        self.assertEqual(resolved.data['status'], BorrowingDispute.Status.RESOLVED)
        self.assertEqual(resolved.data['resolution'], 'Replacement agreed by both parties.')
        self.assertTrue(AdminActionLog.objects.filter(action='dispute.update').exists())
        self.assertTrue(Notification.objects.filter(
            user=self.lender,
            notification_type=Notification.Type.REPORT_RECEIVED,
        ).exists())
        self.assertTrue(Notification.objects.filter(
            user=self.member,
            notification_type=Notification.Type.REPORT_STATUS_UPDATED,
        ).exists())

    def test_admin_borrow_requests_endpoint_lists_and_filters_overdue_loans(self):
        self.client.force_authenticate(self.member)
        self.assertEqual(self.client.get('/api/admin/borrow-requests/').status_code, status.HTTP_403_FORBIDDEN)

        self.client.force_authenticate(self.admin)
        overdue = self.client.get('/api/admin/borrow-requests/?status=overdue')
        self.assertEqual(overdue.status_code, status.HTTP_200_OK)
        self.assertEqual(overdue.data['count'], 1)
        self.assertEqual(overdue.data['results'][0]['id'], self.borrow_request.pk)

    def test_category_deletion_is_blocked_when_in_use_and_resource_count_is_returned(self):
        self.client.force_authenticate(self.admin)
        categories = self.client.get('/api/categories/')
        deleted = self.client.delete(f'/api/categories/{self.category.pk}/')

        self.assertEqual(categories.status_code, status.HTTP_200_OK)
        self.assertEqual(categories.data[0]['resource_count'], 1)
        self.assertEqual(deleted.status_code, status.HTTP_400_BAD_REQUEST)

