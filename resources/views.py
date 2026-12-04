import math

from django.db import transaction
from django.db.models import BooleanField, Count, Exists, ExpressionWrapper, F, FloatField, OuterRef, Q, Value
from django.db.models.functions import Cast, Cos, Lower, Power, Radians, Round, Sqrt
from django.shortcuts import get_object_or_404
from rest_framework import generics, status, viewsets
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import AllowAny, IsAuthenticated, IsAuthenticatedOrReadOnly
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import BorrowRequest, Category, Favorite, Resource, ResourceImage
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


def with_favorite_flag(queryset, user):
    if user.is_authenticated:
        favorite = Favorite.objects.filter(resource_id=OuterRef('pk'), user_id=user.pk)
        return queryset.annotate(is_favorite=Exists(favorite))
    return queryset.annotate(is_favorite=Value(False, output_field=BooleanField()))


def apply_resource_filters(request, queryset):
    category = request.query_params.get('category') or request.query_params.get('category_id')
    if category:
        if not category.isdigit():
            raise ValidationError({'category': 'Provide a valid category ID.'})
        queryset = queryset.filter(category_id=category)

    condition = request.query_params.get('condition')
    if condition:
        if condition not in Resource.Condition.values:
            raise ValidationError({'condition': 'Provide a valid resource condition.'})
        queryset = queryset.filter(condition=condition)

    availability = request.query_params.get('availability') or request.query_params.get('availability_status')
    if availability:
        if availability not in Resource.Availability.values:
            raise ValidationError({'availability': 'Provide a valid availability status.'})
        queryset = queryset.filter(availability_status=availability)

    search = request.query_params.get('search', '').strip()
    if search:
        for term in search.split():
            queryset = queryset.filter(
                Q(title__icontains=term)
                | Q(description__icontains=term)
                | Q(category__name__icontains=term)
                | Q(category__description__icontains=term)
                | Q(tags__icontains=term)
            )

    location = request.query_params.get('location', '').strip()
    if location:
        queryset = queryset.filter(
            Q(location__icontains=location)
            | Q(city__icontains=location)
            | Q(state__icontains=location)
        )
    city = request.query_params.get('city', '').strip()
    if city:
        queryset = queryset.filter(city__icontains=city)
    state = request.query_params.get('state', '').strip()
    if state:
        queryset = queryset.filter(state__icontains=state)

    raw_latitude = request.query_params.get('latitude')
    raw_longitude = request.query_params.get('longitude')
    if bool(raw_latitude) != bool(raw_longitude):
        raise ValidationError({'location': 'Provide both latitude and longitude.'})

    has_origin = bool(raw_latitude and raw_longitude)
    if has_origin:
        try:
            latitude = float(raw_latitude)
            longitude = float(raw_longitude)
        except (TypeError, ValueError):
            raise ValidationError({'location': 'Provide valid latitude and longitude values.'})
        if (
            not math.isfinite(latitude)
            or not math.isfinite(longitude)
            or not -90 <= latitude <= 90
            or not -180 <= longitude <= 180
        ):
            raise ValidationError({'location': 'Latitude or longitude is outside its valid range.'})

        resource_latitude = Cast(Round(F('latitude'), precision=2), FloatField())
        resource_longitude = Cast(Round(F('longitude'), precision=2), FloatField())
        north_south_km = (resource_latitude - Value(latitude)) * Value(111.32)
        east_west_km = (
            (resource_longitude - Value(longitude))
            * Value(111.32)
            * Cos(Radians(Value(latitude)))
        )
        distance = Sqrt(Power(north_south_km, Value(2.0)) + Power(east_west_km, Value(2.0)))
        queryset = queryset.annotate(
            distance_km=ExpressionWrapper(distance, output_field=FloatField())
        )

    raw_distance = request.query_params.get('distance_km')
    if raw_distance is not None and raw_distance != '':
        try:
            distance_km = float(raw_distance)
        except (TypeError, ValueError):
            raise ValidationError({'distance_km': 'Provide a valid distance in kilometers.'})
        if not math.isfinite(distance_km) or not 0 < distance_km <= 500:
            raise ValidationError({'distance_km': 'Distance must be greater than 0 and no more than 500 km.'})
        if not has_origin:
            raise ValidationError({'distance_km': 'Provide latitude and longitude to filter by distance.'})
        # Public distances use two-decimal map coordinates, so pad the candidate
        # box to include resources whose rounded pin lies within the requested radius.
        search_radius = distance_km + 1.5
        latitude_delta = search_radius / 111.32
        queryset = queryset.filter(
            latitude__gte=max(-90, latitude - latitude_delta),
            latitude__lte=min(90, latitude + latitude_delta),
        )
        cosine = abs(math.cos(math.radians(latitude)))
        if cosine > 0.0001:
            longitude_delta = min(180, search_radius / (111.32 * cosine))
            west = longitude - longitude_delta
            east = longitude + longitude_delta
            if west < -180:
                queryset = queryset.filter(
                    Q(longitude__gte=west + 360) | Q(longitude__lte=east)
                )
            elif east > 180:
                queryset = queryset.filter(
                    Q(longitude__gte=west) | Q(longitude__lte=east - 360)
                )
            else:
                queryset = queryset.filter(longitude__range=(west, east))
        queryset = queryset.filter(distance_km__lte=distance_km)

    sort = request.query_params.get('sort', 'recent')
    if sort == 'recent':
        queryset = queryset.order_by('-created_at', 'pk')
    elif sort == 'oldest':
        queryset = queryset.order_by('created_at', 'pk')
    elif sort == 'alphabetical':
        queryset = queryset.order_by(Lower('title'), 'pk')
    elif sort == 'nearest':
        if not has_origin:
            raise ValidationError({'sort': 'Provide latitude and longitude to sort by distance.'})
        queryset = queryset.order_by(F('distance_km').asc(nulls_last=True), '-created_at', 'pk')
    else:
        raise ValidationError({'sort': 'Choose recent, oldest, alphabetical, or nearest.'})
    return queryset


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
        queryset = with_favorite_flag(queryset, user)
        return apply_resource_filters(self.request, queryset)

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
            apply_resource_filters(
                self.request,
                with_favorite_flag(
                    Resource.objects.filter(owner=self.request.user)
                    .select_related('owner', 'category')
                    .prefetch_related('images'),
                    self.request.user,
                ),
            )
        )
        return queryset


class ResourceFavoritesListView(generics.ListAPIView):
    serializer_class = ResourceSerializer
    permission_classes = (IsAuthenticated,)

    def get_queryset(self):
        queryset = Resource.objects.filter(
            favorites__user=self.request.user,
        ).select_related('owner', 'category').prefetch_related('images')
        queryset = with_favorite_flag(queryset.distinct(), self.request.user)
        return apply_resource_filters(self.request, queryset)


class ResourceFavoriteView(APIView):
    permission_classes = (IsAuthenticated,)

    def post(self, request, resource_id):
        resource = get_object_or_404(
            Resource.objects.filter(availability_status=Resource.Availability.AVAILABLE),
            pk=resource_id,
        )
        if resource.owner_id == request.user.pk:
            raise ValidationError('You cannot favorite your own resource.')
        _, created = Favorite.objects.get_or_create(user=request.user, resource=resource)
        return Response(
            {'is_favorite': True},
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )

    def delete(self, request, resource_id):
        Favorite.objects.filter(user=request.user, resource_id=resource_id).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class ResourceFavoriteCheckView(APIView):
    permission_classes = (IsAuthenticated,)

    def get(self, request, resource_id):
        get_object_or_404(Resource, pk=resource_id)
        is_favorite = Favorite.objects.filter(
            user=request.user,
            resource_id=resource_id,
        ).exists()
        return Response({'is_favorite': is_favorite})


class ResourceDetailView(generics.RetrieveUpdateDestroyAPIView):
    serializer_class = ResourceSerializer
    permission_classes = (IsAuthenticatedOrReadOnly, IsOwnerOrAdmin)
    parser_classes = (JSONParser, MultiPartParser, FormParser)
    queryset = Resource.objects.select_related('owner', 'category').prefetch_related('images')

    def get_queryset(self):
        user = self.request.user
        if is_admin(user):
            queryset = self.queryset
        else:
            queryset = self.queryset.filter(
                availability_status=Resource.Availability.AVAILABLE
            )
            if user.is_authenticated:
                participant_requests = BorrowRequest.objects.filter(
                    resource_id=OuterRef('pk'),
                    borrower_id=user.pk,
                )
                queryset = self.queryset.filter(
                    Q(availability_status=Resource.Availability.AVAILABLE)
                    | Q(owner=user)
                    | Exists(participant_requests)
                )
        return with_favorite_flag(queryset, user)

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
        new_availability = serializer.validated_data.get(
            'availability_status',
            resource.availability_status,
        )
        if new_availability in (
            Resource.Availability.AVAILABLE,
            Resource.Availability.PENDING,
        ) and resource.borrow_requests.filter(
            status__in=(
                BorrowRequest.Status.ACTIVE,
                BorrowRequest.Status.RETURN_REQUESTED,
                BorrowRequest.Status.OVERDUE,
            ),
        ).exists():
            raise ValidationError({
                'availability_status': (
                    'This resource has an active borrowing and cannot be marked available until it is returned.'
                ),
            })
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
            if is_admin(self.request.user):
                from community_admin.services import record_admin_action

                record_admin_action(
                    self.request.user,
                    'resource.update',
                    'resource',
                    resource.pk,
                    f'Updated resource listing "{resource.title}".',
                )

    def perform_destroy(self, instance):
        if not is_admin(self.request.user) and instance.borrow_requests.filter(
            status__in=(
                BorrowRequest.Status.APPROVED,
                BorrowRequest.Status.ACTIVE,
                BorrowRequest.Status.RETURN_REQUESTED,
                BorrowRequest.Status.OVERDUE,
            ),
        ).exists():
            raise ValidationError({
                'detail': 'This resource has active or approved borrowings and cannot be deleted.',
            })
        with transaction.atomic():
            if is_admin(self.request.user):
                from community_admin.services import record_admin_action

                record_admin_action(
                    self.request.user,
                    'resource.delete',
                    'resource',
                    instance.pk,
                    f'Removed resource listing "{instance.title}".',
                )
            instance.delete()


class CategoryViewSet(viewsets.ModelViewSet):
    serializer_class = CategorySerializer
    permission_classes = (IsAdminOrReadOnly,)
    pagination_class = None

    def get_queryset(self):
        return Category.objects.annotate(resource_count=Count('resources'))

    def perform_create(self, serializer):
        with transaction.atomic():
            category = serializer.save()
            from community_admin.services import record_admin_action

            record_admin_action(
                self.request.user,
                'category.create',
                'category',
                category.pk,
                f'Created category "{category.name}".',
            )

    def perform_update(self, serializer):
        old_image = serializer.instance.image
        old_image_name = old_image.name if old_image else None
        with transaction.atomic():
            category = serializer.save()
            from community_admin.services import record_admin_action

            record_admin_action(
                self.request.user,
                'category.update',
                'category',
                category.pk,
                f'Updated category "{category.name}".',
            )
        new_image_name = category.image.name if category.image else None
        if old_image_name and old_image_name != new_image_name:
            old_image.storage.delete(old_image_name)

    def perform_destroy(self, instance):
        if instance.resources.exists():
            raise ValidationError({
                'detail': 'This category is in use by resources and cannot be deleted.',
            })
        from community_admin.services import record_admin_action

        with transaction.atomic():
            record_admin_action(
                self.request.user,
                'category.delete',
                'category',
                instance.pk,
                f'Deleted category "{instance.name}".',
            )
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
