from django.contrib import admin

from .models import Category, Resource, ResourceImage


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
