from django.contrib import admin

from .models import Category, Resource, ResourceImage, ResourceReport, ResourceReview


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ('name', 'created_at')
    search_fields = ('name',)


class ResourceImageInline(admin.TabularInline):
    model = ResourceImage
    extra = 0


@admin.register(Resource)
class ResourceAdmin(admin.ModelAdmin):
    list_display = ('title', 'owner', 'category', 'condition', 'availability_status', 'created_at')
    list_filter = ('category', 'condition', 'availability_status')
    search_fields = ('title', 'description', 'owner__email')
    readonly_fields = ('created_at', 'updated_at')
    inlines = (ResourceImageInline,)


@admin.register(ResourceReview)
class ResourceReviewAdmin(admin.ModelAdmin):
    list_display = ('resource', 'reviewer', 'rating', 'created_at')
    list_filter = ('rating', 'created_at')
    search_fields = ('resource__title', 'reviewer__email', 'comment')
    readonly_fields = ('created_at',)


@admin.register(ResourceReport)
class ResourceReportAdmin(admin.ModelAdmin):
    list_display = ('resource', 'reporter', 'reason', 'created_at')
    list_filter = ('created_at',)
    search_fields = ('resource__title', 'reporter__email', 'reason', 'details')
    readonly_fields = ('created_at',)
