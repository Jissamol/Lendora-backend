from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import (
    CategoryViewSet,
    MyResourcesListView,
    ResourceFavoriteView,
    ResourceFavoritesListView,
    ResourceDetailView,
    ResourceImageDeleteView,
    ResourceImageListCreateView,
    ResourceListCreateView,
)
from .borrowing_views import (
    BorrowRequestActionView,
    BorrowRequestDetailView,
    BorrowRequestListCreateView,
    IncomingBorrowRequestListView,
)
from .review_views import ResourceReportCreateView, ResourceReviewListCreateView


router = DefaultRouter()
router.register('categories', CategoryViewSet, basename='category')

urlpatterns = [
    path(
        'borrow-requests/',
        BorrowRequestListCreateView.as_view(),
        name='borrow-request-list',
    ),
    path(
        'borrow-requests/incoming/',
        IncomingBorrowRequestListView.as_view(),
        name='incoming-borrow-requests',
    ),
    path(
        'borrow-requests/<int:request_id>/<str:action>/',
        BorrowRequestActionView.as_view(),
        name='borrow-request-action',
    ),
    path(
        'borrow-requests/<int:pk>/',
        BorrowRequestDetailView.as_view(),
        name='borrow-request-detail',
    ),
    path('resources/', ResourceListCreateView.as_view(), name='resource-list'),
    path(
        'resources/<int:resource_id>/reviews/',
        ResourceReviewListCreateView.as_view(),
        name='resource-reviews',
    ),
    path(
        'resources/<int:resource_id>/reports/',
        ResourceReportCreateView.as_view(),
        name='resource-report',
    ),
    path('resources/favorites/', ResourceFavoritesListView.as_view(), name='resource-favorites'),
    path('resources/my-resources/', MyResourcesListView.as_view(), name='my-resources'),
    path(
        'resources/<int:resource_id>/favorite/',
        ResourceFavoriteView.as_view(),
        name='resource-favorite',
    ),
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
