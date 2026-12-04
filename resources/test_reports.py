from datetime import timedelta
from io import BytesIO
from tempfile import TemporaryDirectory

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.utils import timezone
from PIL import Image
from rest_framework import status
from rest_framework.test import APITestCase

from notifications.models import Notification

from .models import BorrowRequest, Category, Report, Resource


class ReportApiTests(APITestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.evidence_dir = TemporaryDirectory()
        cls.evidence_settings = override_settings(REPORT_EVIDENCE_ROOT=cls.evidence_dir.name)
        cls.evidence_settings.enable()

    @classmethod
    def tearDownClass(cls):
        cls.evidence_settings.disable()
        cls.evidence_dir.cleanup()
        super().tearDownClass()

    def setUp(self):
        user_model = get_user_model()
        self.reporter = user_model.objects.create_user(
            username='reporter@example.com',
            email='reporter@example.com',
            password='strong-password-123',
        )
        self.other = user_model.objects.create_user(
            username='other@example.com',
            email='other@example.com',
            password='strong-password-123',
        )
        self.admin = user_model.objects.create_user(
            username='admin@example.com',
            email='admin@example.com',
            password='strong-password-123',
            is_staff=True,
        )
        self.category = Category.objects.create(name='Tools')
        self.resource = Resource.objects.create(
            owner=self.other,
            title='Cordless drill',
            description='A drill for household repairs.',
            category=self.category,
            condition=Resource.Condition.GOOD,
            location='Kochi',
        )
        self.borrow_request = BorrowRequest.objects.create(
            resource=self.resource,
            borrower=self.reporter,
            start_date=timezone.localdate() - timedelta(days=4),
            expected_return_date=timezone.localdate() - timedelta(days=1),
            message='Need this for a repair.',
            status=BorrowRequest.Status.COMPLETED,
        )

    def image_upload(self, name='evidence.png'):
        content = BytesIO()
        Image.new('RGB', (2, 2), color='green').save(content, format='PNG')
        return SimpleUploadedFile(name, content.getvalue(), content_type='image/png')

    def test_report_submission_is_private_and_evidence_requires_owner_or_admin(self):
        self.client.force_authenticate(self.reporter)
        created = self.client.post(
            '/api/reports/',
            {
                'category': Report.Category.INAPPROPRIATE_LISTING,
                'resource_id': self.resource.pk,
                'description': 'The listing contains misleading information.',
                'status': Report.Status.RESOLVED,
                'evidence': [self.image_upload()],
            },
            format='multipart',
        )

        self.assertEqual(created.status_code, status.HTTP_201_CREATED)
        report = Report.objects.get(pk=created.data['id'])
        self.assertEqual(report.reporter, self.reporter)
        self.assertEqual(report.status, Report.Status.PENDING)
        self.assertFalse(report.is_legacy_listing_report)
        self.assertEqual(report.evidence.count(), 1)
        self.assertNotIn('email', created.data['reporter_name'].lower())
        status_change = self.client.patch(
            f'/api/reports/{report.pk}/',
            {'status': Report.Status.RESOLVED},
            format='json',
        )
        self.assertEqual(status_change.status_code, status.HTTP_405_METHOD_NOT_ALLOWED)

        self.client.force_authenticate(self.other)
        self.assertEqual(self.client.get('/api/reports/').data['count'], 0)
        self.assertEqual(
            self.client.get(f'/api/reports/{report.pk}/').status_code,
            status.HTTP_404_NOT_FOUND,
        )
        self.assertEqual(
            self.client.get(created.data['evidence'][0]['image_url']).status_code,
            status.HTTP_404_NOT_FOUND,
        )

        self.client.force_authenticate(self.reporter)
        evidence = self.client.get(created.data['evidence'][0]['image_url'])
        self.assertEqual(evidence.status_code, status.HTTP_200_OK)
        self.assertEqual(evidence['Content-Type'], 'image/png')
        self.assertNotIn('image', created.data['evidence'][0])
        self.assertTrue(b''.join(evidence.streaming_content))

    def test_report_target_and_evidence_are_validated(self):
        self.client.force_authenticate(self.reporter)
        self_report = self.client.post(
            '/api/reports/',
            {
                'category': Report.Category.SUSPICIOUS_ACCOUNT,
                'reported_user_id': self.reporter.pk,
                'description': 'This is a test.',
            },
            format='json',
        )
        invalid_image = self.client.post(
            '/api/reports/',
            {
                'category': Report.Category.INAPPROPRIATE_LISTING,
                'resource_id': self.resource.pk,
                'description': 'This is a test.',
                'evidence': [SimpleUploadedFile('fake.png', b'not an image', content_type='image/png')],
            },
            format='multipart',
        )

        self.assertEqual(self_report.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(invalid_image.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(Report.objects.filter(is_legacy_listing_report=False).exists())

    def test_transaction_report_requires_participation_and_admin_can_update(self):
        outsider = get_user_model().objects.create_user(
            username='outsider@example.com',
            email='outsider@example.com',
            password='strong-password-123',
        )
        outside_request = BorrowRequest.objects.create(
            resource=self.resource,
            borrower=outsider,
            start_date=timezone.localdate() + timedelta(days=1),
            expected_return_date=timezone.localdate() + timedelta(days=2),
            message='Borrow request.',
            status=BorrowRequest.Status.ACTIVE,
        )
        self.client.force_authenticate(self.reporter)
        forbidden = self.client.post(
            '/api/reports/',
            {
                'category': Report.Category.MISCONDUCT,
                'borrow_request_id': outside_request.pk,
                'description': 'This should not be allowed.',
            },
            format='json',
        )
        self.assertEqual(forbidden.status_code, status.HTTP_400_BAD_REQUEST)

        created = self.client.post(
            '/api/reports/',
            {
                'category': Report.Category.NON_RETURN,
                'borrow_request_id': self.borrow_request.pk,
                'reported_user_id': self.other.pk,
                'description': 'The borrowed item was not returned.',
            },
            format='json',
        )
        self.assertEqual(created.status_code, status.HTTP_201_CREATED)
        self.assertTrue(Notification.objects.filter(
            user=self.admin,
            notification_type=Notification.Type.REPORT_RECEIVED,
        ).exists())

        self.client.force_authenticate(self.other)
        not_admin = self.client.get('/api/admin/reports/')
        self.assertEqual(not_admin.status_code, status.HTTP_403_FORBIDDEN)
        self.client.force_authenticate(self.admin)
        admin_list = self.client.get('/api/admin/reports/?status=pending')
        updated = self.client.patch(
            f'/api/admin/reports/{created.data["id"]}/',
            {'status': Report.Status.RESOLVED, 'admin_response': 'Return was confirmed.'},
            format='json',
        )

        self.assertEqual(admin_list.status_code, status.HTTP_200_OK)
        self.assertEqual(admin_list.data['results'][0]['borrow_request']['id'], self.borrow_request.pk)
        self.assertEqual(updated.status_code, status.HTTP_200_OK)
        self.assertEqual(updated.data['admin_response'], 'Return was confirmed.')
        self.assertTrue(Report.objects.get(pk=created.data['id']).reporter.notifications.filter(
            notification_type=Notification.Type.REPORT_STATUS_UPDATED,
        ).exists())

    def test_anonymous_users_cannot_submit_or_list_reports(self):
        submission = self.client.post(
            '/api/reports/',
            {
                'category': Report.Category.OTHER,
                'description': 'Platform issue.',
            },
            format='json',
        )
        listing = self.client.get('/api/reports/')

        self.assertEqual(submission.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(listing.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_duplicate_transaction_and_account_reports_are_rejected(self):
        self.client.force_authenticate(self.reporter)
        first_tx = self.client.post(
            '/api/reports/',
            {
                'category': Report.Category.MISCONDUCT,
                'borrow_request_id': self.borrow_request.pk,
                'description': 'First transaction report.',
            },
            format='json',
        )
        duplicate_tx = self.client.post(
            '/api/reports/',
            {
                'category': Report.Category.DAMAGED_RESOURCE,
                'borrow_request_id': self.borrow_request.pk,
                'description': 'Duplicate transaction report.',
            },
            format='json',
        )
        first_account = self.client.post(
            '/api/reports/',
            {
                'category': Report.Category.SUSPICIOUS_ACCOUNT,
                'reported_user_id': self.other.pk,
                'description': 'Suspicious behavior.',
            },
            format='json',
        )
        duplicate_account = self.client.post(
            '/api/reports/',
            {
                'category': Report.Category.SUSPICIOUS_ACCOUNT,
                'reported_user_id': self.other.pk,
                'description': 'Duplicate suspicious behavior.',
            },
            format='json',
        )

        self.assertEqual(first_tx.status_code, status.HTTP_201_CREATED)
        self.assertEqual(duplicate_tx.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(first_account.status_code, status.HTTP_201_CREATED)
        self.assertEqual(duplicate_account.status_code, status.HTTP_400_BAD_REQUEST)
