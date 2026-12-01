from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import (
    CategoryViewSet,
    MyResourcesListView,
    ResourceDetailView,
    ResourceImageDeleteView,
    ResourceImageListCreateView,
    ResourceListCreateView,
)


router = DefaultRouter()
router.register('categories', CategoryViewSet, basename='category')

urlpatterns = [
    path('resources/', ResourceListCreateView.as_view(), name='resource-list'),
    path('resources/my-resources/', MyResourcesListView.as_view(), name='my-resources'),
    path('resources/<int:pk>/', ResourceDetailView.as_view(), name='resource-detail'),
    path(
        'resources/<int:resource_id>/images/',
        ResourceImageListCreateView.as_view(),
        name='resource-images',
    ),
    path(
        'resources/<int:resource_id>/images/<int:image_id>/',
        ResourceImageDeleteView.as_view(),
        name='resource-image-detail',
    ),
    path('', include(router.urls)),
]
