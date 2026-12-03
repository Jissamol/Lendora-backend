from django.urls import path

from .views import (
    AIBorrowingAssistantView,
    AIDescriptionView,
    AIImageAnalysisView,
    AIRecommendationsView,
    AIResourceSearchView,
)


urlpatterns = [
    path('analyze-image/', AIImageAnalysisView.as_view(), name='ai-analyze-image'),
    path('generate-description/', AIDescriptionView.as_view(), name='ai-generate-description'),
    path('search/', AIResourceSearchView.as_view(), name='ai-resource-search'),
    path('recommendations/', AIRecommendationsView.as_view(), name='ai-recommendations'),
    path('assistant/', AIBorrowingAssistantView.as_view(), name='ai-borrowing-assistant'),
]
