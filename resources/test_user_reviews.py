from datetime import timedelta

from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from notifications.models import Notification

from .models import BorrowRequest, Category, Resource, UserReview, UserReviewReport


class UserReviewApiTests(APITestCase):
    def setUp(self):
        user_model = get_user_model()
        self.lender = user_model.objects.create_user(
            username='review-lender@example.com',
            email='review-lender@example.com',
            first_name='Lender',
            password='strong-password-123',
        )
        self.borrower = user_model.objects.create_user(
            username='review-borrower@example.com',
            email='review-borrower@example.com',
            first_name='Borrower',
            password='strong-password-123',
        )
        self.other_user = user_model.objects.create_user(
            username='review-outsider@example.com',
            email='review-outsider@example.com',
            password='strong-password-123',
        )
        self.admin = user_model.objects.create_superuser(
            username='review-admin@example.com',
            email='review-admin@example.com',
            password='strong-password-123',
        )
        category = Category.objects.create(name='Review test resources')
        self.resource = Resource.objects.create(
            owner=self.lender,
            title='A community resource',
            description='Available to neighbors.',
            category=category,
            condition=Resource.Condition.GOOD,
            location='Kochi',
        )
        today = timezone.localdate()
        self.borrow_request = BorrowRequest.objects.create(
            resource=self.resource,
            borrower=self.borrower,
            start_date=today - timedelta(days=4),
            expected_return_date=today - timedelta(days=1),
            message='I took good care of it.',
            status=BorrowRequest.Status.COMPLETED,
        )

    def post_review(self, user, rating=5, comment='Helpful and kind.'):
        self.client.force_authenticate(user)
        return self.client.post(
            f'/api/borrow-requests/{self.borrow_request.pk}/reviews/',
            {'rating': rating, 'comment': comment},
            format='json',
        )

    def test_completed_participants_can_review_each_other_once(self):
        self.client.force_authenticate(self.borrower)
        response = self.client.post(
            f'/api/borrow-requests/{self.borrow_request.pk}/reviews/',
            {'rating': 0, 'comment': 'Too low.'},
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

        borrower_review = self.post_review(self.borrower)
        self.assertEqual(borrower_review.status_code, status.HTTP_201_CREATED)
        self.assertEqual(borrower_review.data['reviewer_id'], self.borrower.pk)
        self.assertEqual(borrower_review.data['reviewee_id'], self.lender.pk)
        self.assertEqual(borrower_review.data['reviewer_name'], 'Borrower')
        self.assertNotIn('email', borrower_review.data)
        self.assertEqual(
            self.post_review(self.borrower).status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        lender_review = self.post_review(self.lender, rating=4)
        self.assertEqual(lender_review.status_code, status.HTTP_201_CREATED)
        self.assertEqual(lender_review.data['reviewee_id'], self.borrower.pk)
        self.assertEqual(UserReview.objects.filter(borrow_request=self.borrow_request).count(), 2)
        review_url = f'/api/borrow-requests/{self.borrow_request.pk}/reviews/'
        self.assertEqual(
            self.client.put(review_url, {'rating': 1}, format='json').status_code,
            status.HTTP_405_METHOD_NOT_ALLOWED,
        )
        self.assertEqual(
            self.client.delete(review_url).status_code,
            status.HTTP_405_METHOD_NOT_ALLOWED,
        )

        self.client.force_authenticate(self.other_user)
        self.assertEqual(
            self.client.post(
                f'/api/borrow-requests/{self.borrow_request.pk}/reviews/',
                {'rating': 5},
                format='json',
            ).status_code,
            status.HTTP_404_NOT_FOUND,
        )

        profile = self.client.get(f'/api/profiles/{self.lender.pk}/reviews/')
        self.assertEqual(profile.status_code, status.HTTP_200_OK)
        self.assertEqual(profile.data['average_rating'], 5.0)
        self.assertEqual(profile.data['review_count'], 1)
        self.assertEqual(profile.data['reviews'][0]['reviewer_name'], 'Borrower')
        self.assertNotIn('email', profile.data['user'])

    def test_reviews_require_completion_and_are_immutable_to_members(self):
        self.borrow_request.status = BorrowRequest.Status.ACTIVE
        self.borrow_request.save(update_fields=('status',))
        self.assertEqual(
            self.post_review(self.borrower).status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        self.borrow_request.status = BorrowRequest.Status.COMPLETED
        self.borrow_request.save(update_fields=('status',))
        self.client.force_authenticate(self.borrower)
        self.assertEqual(
            self.client.put(
                f'/api/borrow-requests/{self.borrow_request.pk}/reviews/',
                {'rating': 2},
                format='json',
            ).status_code,
            status.HTTP_405_METHOD_NOT_ALLOWED,
        )
        self.assertEqual(
            self.client.delete(
                f'/api/borrow-requests/{self.borrow_request.pk}/reviews/',
            ).status_code,
            status.HTTP_405_METHOD_NOT_ALLOWED,
        )

        self.resource.owner = self.borrower
        self.resource.save(update_fields=('owner',))
        self.assertEqual(
            self.post_review(self.borrower).status_code,
            status.HTTP_400_BAD_REQUEST,
        )
        self.assertFalse(UserReview.objects.exists())

    def test_review_reports_are_staff_moderated_and_hidden_from_profiles(self):
        review_response = self.post_review(self.borrower)
        review_id = review_response.data['id']
        self.client.force_authenticate(self.borrower)
        self.assertEqual(
            self.client.post(
                f'/api/user-reviews/{review_id}/reports/',
                {'reason': 'My own review'},
                format='json',
            ).status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        self.client.force_authenticate(self.lender)
        report_response = self.client.post(
            f'/api/user-reviews/{review_id}/reports/',
            {'reason': 'Inappropriate feedback', 'details': 'Contains private information.'},
            format='json',
        )
        self.assertEqual(report_response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(
            self.client.post(
                f'/api/user-reviews/{review_id}/reports/',
                {'reason': 'Duplicate report'},
                format='json',
            ).status_code,
            status.HTTP_400_BAD_REQUEST,
        )
        report = UserReviewReport.objects.get(review_id=review_id)
        self.assertTrue(Notification.objects.filter(
            user=self.admin,
            notification_type=Notification.Type.REVIEW_REPORTED,
            related_object_id=report.pk,
        ).exists())
        self.assertEqual(
            self.client.get('/api/admin/review-reports/').status_code,
            status.HTTP_403_FORBIDDEN,
        )

        self.client.force_authenticate(self.admin)
        reports = self.client.get('/api/admin/review-reports/')
        self.assertEqual(reports.status_code, status.HTTP_200_OK)
        self.assertTrue(reports.data['results'][0]['review_is_visible'])
        self.assertEqual(
            self.client.patch(
                f'/api/admin/review-reports/{report.pk}/',
                {'status': UserReviewReport.Status.REVIEWED},
                format='json',
            ).status_code,
            status.HTTP_200_OK,
        )
        self.assertEqual(
            self.client.patch(
                f'/api/admin/user-reviews/{review_id}/',
                {'is_visible': False, 'moderation_note': 'Hidden after moderation.'},
                format='json',
            ).status_code,
            status.HTTP_200_OK,
        )
        profile = self.client.get(f'/api/profiles/{self.lender.pk}/reviews/')
        self.assertEqual(profile.data['review_count'], 0)

        self.assertEqual(
            self.client.delete(f'/api/admin/user-reviews/{review_id}/').status_code,
            status.HTTP_204_NO_CONTENT,
        )
        self.assertFalse(UserReview.objects.filter(pk=review_id).exists())
        self.assertFalse(UserReviewReport.objects.filter(pk=report.pk).exists())
