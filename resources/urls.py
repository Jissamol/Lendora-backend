from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import (
    CategoryViewSet,
    MyResourcesListView,
    ResourceFavoriteCheckView,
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
from .report_views import ReportDetailView, ReportEvidenceView, ReportListCreateView
from .user_review_views import (
    AdminUserReviewModerationView,
    AdminUserReviewReportListView,
    AdminUserReviewReportStatusView,
    BorrowRequestReviewView,
    UserReviewProfileView,
    UserReviewReportCreateView,
)


router = DefaultRouter()
router.register('categories', CategoryViewSet, basename='category')

urlpatterns = [
    path('reports/', ReportListCreateView.as_view(), name='reports'),
    path('reports/<int:pk>/', ReportDetailView.as_view(), name='report-detail'),
    path(
        'reports/<int:report_id>/evidence/<int:evidence_id>/',
        ReportEvidenceView.as_view(),
        name='report-evidence',
    ),
    path(
        'admin/review-reports/',
        AdminUserReviewReportListView.as_view(),
        name='admin-review-reports',
    ),
    path(
        'admin/review-reports/<int:pk>/',
        AdminUserReviewReportStatusView.as_view(),
        name='admin-review-report-status',
    ),
    path(
        'admin/user-reviews/<int:pk>/',
        AdminUserReviewModerationView.as_view(),
        name='admin-user-review-moderation',
    ),
    path(
        'profiles/<int:user_id>/reviews/',
        UserReviewProfileView.as_view(),
        name='user-review-profile',
    ),
    path(
        'user-reviews/<int:review_id>/reports/',
        UserReviewReportCreateView.as_view(),
        name='user-review-report',
    ),
    path(
        'borrow-requests/<int:request_id>/reviews/',
        BorrowRequestReviewView.as_view(),
        name='borrow-request-reviews',
    ),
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
    path('favourites/', ResourceFavoritesListView.as_view(), name='favourites'),
    path(
        'favourites/check/<int:resource_id>/',
        ResourceFavoriteCheckView.as_view(),
        name='favourite-check',
    ),
    path(
        'favourites/<int:resource_id>/',
        ResourceFavoriteView.as_view(),
        name='favourite-detail',
    ),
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
