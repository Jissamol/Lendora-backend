from django.db import transaction
from django.db.models import Q
from rest_framework import generics, status, viewsets
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import AllowAny, IsAuthenticated, IsAuthenticatedOrReadOnly
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Category, Resource, ResourceImage
from .permissions import IsAdminOrReadOnly, IsOwnerOrAdmin
from .serializers import (
    MAX_IMAGES_PER_RESOURCE,
    CategorySerializer,
    ResourceImageSerializer,
    ResourceImageUploadSerializer,
    ResourceSerializer,
)


def is_admin(user):
    return user.is_authenticated and (user.is_staff or user.is_superuser)


class ResourceListCreateView(generics.ListCreateAPIView):
    serializer_class = ResourceSerializer
    parser_classes = (JSONParser, MultiPartParser, FormParser)
    permission_classes = (IsAuthenticatedOrReadOnly,)

    def get_queryset(self):
        user = self.request.user
        queryset = Resource.objects.select_related('owner', 'category').prefetch_related('images')
        if is_admin(user):
            pass
        elif user.is_authenticated:
            queryset = queryset.filter(
                Q(availability_status=Resource.Availability.AVAILABLE) | Q(owner=user)
            )
        else:
            queryset = queryset.filter(availability_status=Resource.Availability.AVAILABLE)

        category = self.request.query_params.get('category') or self.request.query_params.get('category_id')
        if category:
            if not category.isdigit():
                raise ValidationError({'category': 'Provide a valid category ID.'})
            queryset = queryset.filter(category_id=category)

        condition = self.request.query_params.get('condition')
        if condition:
            valid_conditions = Resource.Condition.values
            if condition not in valid_conditions:
                raise ValidationError({'condition': 'Provide a valid resource condition.'})
            queryset = queryset.filter(condition=condition)

        availability = self.request.query_params.get('availability') or self.request.query_params.get('availability_status')
        if availability:
            valid_statuses = Resource.Availability.values
            if availability not in valid_statuses:
                raise ValidationError({'availability': 'Provide a valid availability status.'})
            queryset = queryset.filter(availability_status=availability)

        search = self.request.query_params.get('search', '').strip()
        if search:
            queryset = queryset.filter(
                Q(title__icontains=search) | Q(description__icontains=search)
            )
        return queryset

    def get_permissions(self):
        if self.request.method == 'POST':
            return [IsAuthenticated()]
        return [AllowAny()]

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        uploads = request.FILES.getlist('images')
        image_serializer = ResourceImageUploadSerializer(
            data=[{'image': image} for image in uploads],
            many=True,
        )
        image_serializer.is_valid(raise_exception=True)
        if len(uploads) > MAX_IMAGES_PER_RESOURCE:
            raise ValidationError({
                'images': f'Upload no more than {MAX_IMAGES_PER_RESOURCE} images per resource.',
            })

        with transaction.atomic():
            resource = serializer.save(owner=request.user)
            for image_data in image_serializer.validated_data:
                ResourceImage.objects.create(resource=resource, **image_data)
        headers = self.get_success_headers(serializer.data)
        response_data = self.get_serializer(resource).data
        return Response(response_data, status=status.HTTP_201_CREATED, headers=headers)


class MyResourcesListView(generics.ListAPIView):
    serializer_class = ResourceSerializer
    permission_classes = (IsAuthenticated,)

    def get_queryset(self):
        queryset = (
            Resource.objects.filter(owner=self.request.user)
            .select_related('owner', 'category')
            .prefetch_related('images')
        )
        category = self.request.query_params.get('category') or self.request.query_params.get('category_id')
        if category:
            if not category.isdigit():
                raise ValidationError({'category': 'Provide a valid category ID.'})
            queryset = queryset.filter(category_id=category)

        availability = self.request.query_params.get('availability') or self.request.query_params.get('availability_status')
        if availability:
            if availability not in Resource.Availability.values:
                raise ValidationError({'availability': 'Provide a valid availability status.'})
            queryset = queryset.filter(availability_status=availability)

        search = self.request.query_params.get('search', '').strip()
        if search:
            queryset = queryset.filter(
                Q(title__icontains=search) | Q(description__icontains=search)
            )
        return queryset


class ResourceDetailView(generics.RetrieveUpdateDestroyAPIView):
    serializer_class = ResourceSerializer
    permission_classes = (IsAuthenticatedOrReadOnly, IsOwnerOrAdmin)
    parser_classes = (JSONParser, MultiPartParser, FormParser)
    queryset = Resource.objects.select_related('owner', 'category').prefetch_related('images')

    def get_queryset(self):
        user = self.request.user
        if is_admin(user):
            return self.queryset
        queryset = self.queryset.filter(
            availability_status=Resource.Availability.AVAILABLE
        )
        if user.is_authenticated:
            queryset = self.queryset.filter(
                Q(availability_status=Resource.Availability.AVAILABLE) | Q(owner=user)
            )
        return queryset

    def perform_update(self, serializer):
        uploads = self.request.FILES.getlist('images')
        request_data = self.request.data
        if hasattr(request_data, 'getlist'):
            remove_image_ids = request_data.getlist('remove_image_ids')
        else:
            remove_image_ids = request_data.get('remove_image_ids', [])
            if not isinstance(remove_image_ids, (list, tuple)):
                remove_image_ids = [remove_image_ids]
        try:
            remove_image_ids = {int(image_id) for image_id in remove_image_ids}
        except (TypeError, ValueError):
            raise ValidationError({'remove_image_ids': 'Provide valid image IDs.'})
        image_serializer = ResourceImageUploadSerializer(
            data=[{'image': image} for image in uploads],
            many=True,
        )
        image_serializer.is_valid(raise_exception=True)
        resource = serializer.instance
        existing_images = resource.images.all()
        if not remove_image_ids.issubset(set(existing_images.values_list('pk', flat=True))):
            raise ValidationError({'remove_image_ids': 'One or more images do not belong to this resource.'})
        remaining_count = existing_images.exclude(pk__in=remove_image_ids).count()
        if remaining_count + len(uploads) > MAX_IMAGES_PER_RESOURCE:
            raise ValidationError({
                'images': f'A resource can have no more than {MAX_IMAGES_PER_RESOURCE} images.',
            })
        with transaction.atomic():
            serializer.save()
            existing_images.filter(pk__in=remove_image_ids).delete()
            for image_data in image_serializer.validated_data:
                ResourceImage.objects.create(resource=resource, **image_data)


class CategoryViewSet(viewsets.ModelViewSet):
    queryset = Category.objects.all()
    serializer_class = CategorySerializer
    permission_classes = (IsAdminOrReadOnly,)
    pagination_class = None

    def perform_destroy(self, instance):
        if instance.resources.exists():
            raise ValidationError({
                'detail': 'This category is in use by resources and cannot be deleted.',
            })
        instance.delete()


class ResourceImageListCreateView(APIView):
    parser_classes = (MultiPartParser, FormParser)

    def get_permissions(self):
        if self.request.method == 'POST':
            return [IsAuthenticated()]
        return [AllowAny()]

    def get_resource(self):
        queryset = Resource.objects.select_related('owner')
        user = self.request.user
        if is_admin(user):
            pass
        elif user.is_authenticated:
            queryset = queryset.filter(
                Q(availability_status=Resource.Availability.AVAILABLE) | Q(owner=user)
            )
        else:
            queryset = queryset.filter(availability_status=Resource.Availability.AVAILABLE)
        try:
            return queryset.get(pk=self.kwargs['resource_id'])
        except Resource.DoesNotExist as error:
            raise NotFound('Resource not found.') from error

    def get(self, request, resource_id):
        resource = self.get_resource()
        images = resource.images.all()
        return Response(ResourceImageSerializer(images, many=True, context={'request': request}).data)

    def post(self, request, resource_id):
        resource = self.get_resource()
        if not (is_admin(request.user) or resource.owner_id == request.user.id):
            return Response(
                {'detail': 'You can only add images to your own resources.'},
                status=status.HTTP_403_FORBIDDEN,
            )
        uploads = request.FILES.getlist('images')
        if not uploads:
            raise ValidationError({'images': 'Upload at least one image.'})
        if resource.images.count() + len(uploads) > MAX_IMAGES_PER_RESOURCE:
            raise ValidationError({
                'images': f'A resource can have no more than {MAX_IMAGES_PER_RESOURCE} images.',
            })
        serializer = ResourceImageUploadSerializer(
            data=[{'image': image} for image in uploads],
            many=True,
        )
        serializer.is_valid(raise_exception=True)
        created = [
            ResourceImage.objects.create(resource=resource, **image_data)
            for image_data in serializer.validated_data
        ]
        return Response(
            ResourceImageSerializer(created, many=True, context={'request': request}).data,
            status=status.HTTP_201_CREATED,
        )


class ResourceImageDeleteView(APIView):
    permission_classes = (IsAuthenticated,)

    def delete(self, request, resource_id, image_id):
        try:
            image = ResourceImage.objects.select_related('resource').get(
                pk=image_id,
                resource_id=resource_id,
            )
        except ResourceImage.DoesNotExist as error:
            raise NotFound('Resource image not found.') from error
        if not (is_admin(request.user) or image.resource.owner_id == request.user.id):
            return Response(
                {'detail': 'You can only remove images from your own resources.'},
                status=status.HTTP_403_FORBIDDEN,
            )
        image.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
