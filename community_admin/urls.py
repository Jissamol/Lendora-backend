from django.urls import path

from .views import (
    AdminActivityListView,
    AdminBorrowRequestListView,
    AdminDashboardView,
    AdminDisputeListView,
    AdminDisputeUpdateView,
    AdminReportListView,
    AdminReportUpdateView,
    AdminResourceReportListView,
    AdminResourceReportUpdateView,
    AdminUserDetailView,
    AdminUserListView,
    BorrowingDisputeListCreateView,
    CommunityActivityView,
    ReactivateUserView,
    SuspendUserView,
)


urlpatterns = [
    path('community/activity/', CommunityActivityView.as_view(), name='community-activity'),
    path('admin/dashboard/', AdminDashboardView.as_view(), name='community-admin-dashboard'),
    path('admin/users/', AdminUserListView.as_view(), name='community-admin-users'),
    path('admin/users/<int:user_id>/suspend/', SuspendUserView.as_view(), name='community-admin-suspend-user'),
    path('admin/users/<int:user_id>/reactivate/', ReactivateUserView.as_view(), name='community-admin-reactivate-user'),
    path('admin/users/<int:pk>/', AdminUserDetailView.as_view(), name='community-admin-user-detail'),
    path('admin/resource-reports/', AdminResourceReportListView.as_view(), name='community-admin-resource-reports'),
    path(
        'admin/resource-reports/<int:pk>/',
        AdminResourceReportUpdateView.as_view(),
        name='community-admin-resource-report-update',
    ),
    path('admin/reports/', AdminReportListView.as_view(), name='community-admin-reports'),
    path('admin/reports/<int:pk>/', AdminReportUpdateView.as_view(), name='community-admin-report-update'),
    path('admin/disputes/', AdminDisputeListView.as_view(), name='community-admin-disputes'),
    path('admin/disputes/<int:pk>/', AdminDisputeUpdateView.as_view(), name='community-admin-dispute-update'),
    path('admin/borrow-requests/', AdminBorrowRequestListView.as_view(), name='community-admin-borrow-requests'),
    path('admin/activity/', AdminActivityListView.as_view(), name='community-admin-activity'),
    path(
        'borrow-requests/<int:request_id>/disputes/',
        BorrowingDisputeListCreateView.as_view(),
        name='borrow-request-disputes',
    ),
]
