from types import SimpleNamespace

from PIL import Image
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.settings import api_settings
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from resources.models import Category
from resources.serializers import ResourceSerializer

from .serializers import (
    BorrowingAssistantInputSerializer,
    DescriptionInputSerializer,
    ImageAnalysisInputSerializer,
    RecommendationsInputSerializer,
    SemanticSearchInputSerializer,
)
from .services import (
    analyze_resource_image,
    extract_borrowing_intent,
    filter_for_borrowing_duration,
    generate_description,
    search_resources,
)


def paginated_resources(request, resources, scores, mode, message=''):
    paginator = PageNumberPagination()
    paginator.page_size = api_settings.PAGE_SIZE
    page = paginator.paginate_queryset(resources, request)
    serialized = ResourceSerializer(
        page,
        many=True,
        context={'request': request},
    ).data
    for item in serialized:
        score = scores.get(item['id'])
        if score is not None:
            item['relevance_score'] = round(float(score), 3)
    response = paginator.get_paginated_response(serialized)
    response.data['mode'] = mode
    if message:
        response.data['message'] = message
    return response


class AIImageAnalysisView(APIView):
    permission_classes = (IsAuthenticated,)
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = 'ai_image'

    def post(self, request):
        serializer = ImageAnalysisInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        image = serializer.validated_data['image']
        image.seek(0)
        with Image.open(image) as uploaded_image:
            image_format = uploaded_image.format
        image.seek(0)
        mime_type = {
            'JPEG': 'image/jpeg',
            'PNG': 'image/png',
            'WEBP': 'image/webp',
        }[image_format]
        result = analyze_resource_image(
            image.read(),
            mime_type,
            list(Category.objects.order_by('name')),
        )
        return Response(result)


class AIDescriptionView(APIView):
    permission_classes = (IsAuthenticated,)
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = 'ai_description'

    def post(self, request):
        serializer = DescriptionInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = generate_description(
            serializer.validated_data['title'],
            serializer.validated_data['category'],
            serializer.validated_data['condition'],
            serializer.validated_data.get('details', ''),
        )
        return Response(result)


class AIResourceSearchView(APIView):
    permission_classes = (AllowAny,)
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = 'ai_search'

    def get(self, request):
        serializer = SemanticSearchInputSerializer(data=request.query_params)
        serializer.is_valid(raise_exception=True)
        resources, scores, mode = search_resources(
            serializer.validated_data['q'],
            request,
        )
        message = (
            'Semantic search is unavailable; showing available resources matching your keywords.'
            if mode == 'lexical_fallback'
            else ''
        )
        return paginated_resources(request, resources, scores, mode, message)


class AIRecommendationsView(APIView):
    permission_classes = (IsAuthenticated,)
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = 'ai_recommendations'

    def get(self, request):
        serializer = RecommendationsInputSerializer(data=request.query_params)
        serializer.is_valid(raise_exception=True)
        category_ids = serializer.validated_data.get('categories', [])
        query = serializer.validated_data.get('q', '')
        resources, scores, mode = search_resources(
            query,
            request,
            category_ids=category_ids,
            use_preferred_location=True,
            exclude_owner=True,
        )
        return paginated_resources(request, resources, scores, mode)


class AIBorrowingAssistantView(APIView):
    permission_classes = (IsAuthenticated,)
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = 'ai_assistant'

    def post(self, request):
        serializer = BorrowingAssistantInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        values = serializer.validated_data
        intent = extract_borrowing_intent(values['prompt'])

        params = request.query_params.copy()
        if 'latitude' in values:
            params['latitude'] = str(values['latitude'])
            params['longitude'] = str(values['longitude'])
        search_request = SimpleNamespace(query_params=params, user=request.user)
        category_ids = []
        if intent['category_hint']:
            category = Category.objects.filter(
                name__iexact=intent['category_hint'],
            ).first()
            if category is None:
                category = Category.objects.filter(
                    name__icontains=intent['category_hint'],
                ).first()
            if category:
                category_ids = [category.pk]

        resources, scores, search_mode = search_resources(
            intent['query'],
            search_request,
            category_ids=category_ids,
            use_preferred_location=True,
            exclude_owner=True,
        )
        resources = filter_for_borrowing_duration(resources, intent['duration_days'])
        if resources:
            message = f'I found {len(resources)} available resource(s) matching your request.'
        else:
            message = 'I could not find an available resource matching those details right now.'
        paginated = paginated_resources(request, resources, scores, search_mode)
        return Response({
            'message': message,
            'mode': intent['mode'],
            'search_mode': search_mode,
            'count': paginated.data['count'],
            'next': paginated.data['next'],
            'previous': paginated.data['previous'],
            'criteria': {
                'query': intent['query'],
                'duration_days': intent['duration_days'],
                'category_hint': intent['category_hint'],
                'requirements': intent['requirements'],
            },
            'results': paginated.data['results'],
        })
