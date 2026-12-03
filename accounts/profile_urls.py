from django.urls import path

from .views import MyProfileView, ProfileUpdateView, PublicUserProfileView


urlpatterns = [
    path('profile/', MyProfileView.as_view(), name='my-profile'),
    path('profile/update/', ProfileUpdateView.as_view(), name='profile-update'),
    path('users/<int:user_id>/', PublicUserProfileView.as_view(), name='public-user-profile'),
]
