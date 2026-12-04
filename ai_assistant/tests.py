from io import BytesIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image
from rest_framework import status
from rest_framework.test import APITestCase

from resources.models import Category, Resource

from .models import ResourceEmbedding
from .services import _duration_from_prompt, _fallback_assistant_intent


class AIResourceApiTests(APITestCase):
    def setUp(self):
        user_model = get_user_model()
        self.owner = user_model.objects.create_user(
            username='ai-owner@example.com',
            email='ai-owner@example.com',
            password='strong-password-123',
        )
        self.borrower = user_model.objects.create_user(
            username='ai-borrower@example.com',
            email='ai-borrower@example.com',
            password='strong-password-123',
        )
        self.category = Category.objects.create(name='Electronics')
        self.laptop = Resource.objects.create(
            owner=self.owner,
            title='Laptop for Python learning',
            description='A computer suitable for learning Python programming.',
            category=self.category,
            condition=Resource.Condition.GOOD,
            location='Kochi',
            minimum_lending_days=2,
            maximum_lending_days=7,
            tags=['computer', 'programming'],
        )
        self.long_laptop = Resource.objects.create(
            owner=self.owner,
            title='Laptop for study',
            description='A laptop for study sessions.',
            category=self.category,
            condition=Resource.Condition.GOOD,
            location='Kochi',
            minimum_lending_days=5,
            maximum_lending_days=10,
        )
        self.unavailable_laptop = Resource.objects.create(
            owner=self.owner,
            title='Unavailable Python laptop',
            description='A laptop for Python learning.',
            category=self.category,
            condition=Resource.Condition.GOOD,
            location='Kochi',
            availability_status=Resource.Availability.UNAVAILABLE,
        )
        self.borrowers_own_laptop = Resource.objects.create(
            owner=self.borrower,
            title='Borrowers own Python laptop',
            description='A laptop for learning Python.',
            category=self.category,
            condition=Resource.Condition.GOOD,
            location='Kochi',
        )

    def test_semantic_search_uses_real_available_resources_and_lexical_fallback(self):
        with patch('ai_assistant.services.get_sentence_encoder', return_value=None):
            response = self.client.get('/api/ai/search/?q=learn+Python+coding')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['mode'], 'lexical_fallback')
        result_ids = {item['id'] for item in response.data['results']}
        self.assertIn(self.laptop.pk, result_ids)
        self.assertNotIn(self.unavailable_laptop.pk, result_ids)
        self.assertEqual(response.data['count'], len(result_ids))

    def test_ai_search_applies_category_and_condition_filters(self):
        with patch('ai_assistant.services.get_sentence_encoder', return_value=None):
            response = self.client.get(
                f'/api/ai/search/?q=Python&category={self.category.pk}&condition=good'
            )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(all(item['category']['id'] == self.category.pk for item in response.data['results']))
        self.assertTrue(all(item['condition'] == Resource.Condition.GOOD for item in response.data['results']))

    def test_semantic_search_ranks_embeddings_and_persists_them(self):
        class FakeEncoder:
            def encode(self, texts, **kwargs):
                return [
                    [1.0, 0.0] if 'python' in text.lower() else [0.0, 1.0]
                    for text in texts
                ]

        with patch('ai_assistant.services.get_sentence_encoder', return_value=FakeEncoder()):
            response = self.client.get('/api/ai/search/?q=python+coding')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['mode'], 'sentence_transformers')
        result_ids = [item['id'] for item in response.data['results']]
        self.assertIn(self.laptop.pk, result_ids)
        self.assertNotIn(self.long_laptop.pk, result_ids)
        self.assertEqual(ResourceEmbedding.objects.count(), 3)

    def test_recommendations_filter_unavailable_resources(self):
        self.client.force_authenticate(self.borrower)
        response = self.client.get(
            f'/api/ai/recommendations/?categories={self.category.pk}'
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        result_ids = {item['id'] for item in response.data['results']}
        self.assertIn(self.laptop.pk, result_ids)
        self.assertIn(self.long_laptop.pk, result_ids)
        self.assertNotIn(self.unavailable_laptop.pk, result_ids)

    def test_borrowing_assistant_returns_only_database_matches_within_duration(self):
        self.client.force_authenticate(self.borrower)
        intent = {
            'query': 'laptop Python learning',
            'duration_days': 3,
            'category_hint': 'Electronics',
            'requirements': ['learning Python'],
            'mode': 'rule_based',
        }
        with (
            patch('ai_assistant.views.extract_borrowing_intent', return_value=intent),
            patch('ai_assistant.services.get_sentence_encoder', return_value=None),
        ):
            response = self.client.post(
                '/api/ai/assistant/',
                {'prompt': 'I need a laptop for learning Python for three days'},
                format='json',
            )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual([item['id'] for item in response.data['results']], [self.laptop.pk])
        self.assertEqual(response.data['criteria']['duration_days'], 3)
        self.assertIsNone(response.data['next'])
        self.assertIsNone(response.data['previous'])
        self.assertNotIn(self.unavailable_laptop.pk, [item['id'] for item in response.data['results']])
        self.assertNotIn(self.borrowers_own_laptop.pk, [item['id'] for item in response.data['results']])

    def test_assistant_requires_authentication_and_valid_coordinate_pairs(self):
        unauthorized = self.client.post(
            '/api/ai/assistant/',
            {'prompt': 'Find something for gardening'},
            format='json',
        )
        self.client.force_authenticate(self.borrower)
        invalid_coordinates = self.client.post(
            '/api/ai/assistant/',
            {'prompt': 'Find something for gardening', 'latitude': 10.0},
            format='json',
        )

        self.assertEqual(unauthorized.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(invalid_coordinates.status_code, status.HTTP_400_BAD_REQUEST)

    def test_description_generation_falls_back_to_editable_factual_template(self):
        self.client.force_authenticate(self.owner)
        with patch('ai_assistant.services.gemini_json', return_value=None):
            response = self.client.post(
                '/api/ai/generate-description/',
                {
                    'title': 'Cordless drill',
                    'category_id': self.category.pk,
                    'condition': Resource.Condition.GOOD,
                    'details': 'Includes a carrying case.',
                },
                format='json',
            )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['mode'], 'template_fallback')
        self.assertIn('Cordless drill', response.data['description'])
        self.assertIn('Includes a carrying case.', response.data['description'])

    def test_image_suggestions_require_authentication_and_validated_image(self):
        def image_upload():
            image_content = BytesIO()
            Image.new('RGB', (2, 2), color='green').save(image_content, format='PNG')
            return SimpleUploadedFile('item.png', image_content.getvalue(), content_type='image/png')

        unauthenticated = self.client.post(
            '/api/ai/analyze-image/',
            {'image': image_upload()},
            format='multipart',
        )
        self.client.force_authenticate(self.owner)
        with patch('ai_assistant.views.analyze_resource_image', return_value={
            'mode': 'gemini',
            'title': 'Cordless drill',
            'category_id': self.category.pk,
            'category_suggestion': self.category.name,
            'tags': ['tool'],
            'message': 'Review the suggestions.',
        }):
            authenticated = self.client.post(
                '/api/ai/analyze-image/',
                {'image': image_upload()},
                format='multipart',
            )

        self.assertEqual(unauthenticated.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(authenticated.status_code, status.HTTP_200_OK, authenticated.data)
        self.assertEqual(authenticated.data['category_id'], self.category.pk)

    def test_resource_tags_accept_json_in_multipart_requests(self):
        self.client.force_authenticate(self.owner)
        response = self.client.post(
            '/api/resources/',
            {
                'title': 'Gardening gloves',
                'description': 'A pair of gloves for gardening.',
                'category_id': self.category.pk,
                'condition': 'good',
                'location': 'Kochi',
                'tags': '["Gardening", "outdoors", "gardening"]',
            },
            format='multipart',
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data['tags'], ['Gardening', 'outdoors'])


class BorrowingIntentTests(TestCase):
    def test_rule_based_duration_extraction_supports_days_and_weeks(self):
        self.assertEqual(_duration_from_prompt('I need it for three days'), 3)
        self.assertEqual(_duration_from_prompt('Borrow it for 2 weeks'), 14)

    def test_rule_based_intent_removes_duration_and_common_request_words(self):
        intent = _fallback_assistant_intent('I need a laptop for three days')

        self.assertEqual(intent['query'], 'a laptop for')
        self.assertEqual(intent['duration_days'], 3)
