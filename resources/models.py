from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Lower


class Category(models.Model):
    name = models.CharField(max_length=100)
    description = models.TextField(blank=True)
    image = models.ImageField(upload_to='resources/categories/', blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ('name',)
        constraints = [
            models.UniqueConstraint(Lower('name'), name='unique_category_name_ci'),
        ]

    def __str__(self):
        return self.name


class Resource(models.Model):
    class Condition(models.TextChoices):
        NEW = 'new', 'New'
        LIKE_NEW = 'like_new', 'Like New'
        GOOD = 'good', 'Good'
        FAIR = 'fair', 'Fair'

    class Availability(models.TextChoices):
        AVAILABLE = 'available', 'Available'
        UNAVAILABLE = 'unavailable', 'Unavailable'
        PENDING = 'pending', 'Pending'
        BORROWED = 'borrowed', 'Borrowed'

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='resources',
    )
    title = models.CharField(max_length=160)
    description = models.TextField()
    category = models.ForeignKey(
        Category,
        on_delete=models.PROTECT,
        related_name='resources',
    )
    condition = models.CharField(max_length=12, choices=Condition.choices)
    location = models.CharField(max_length=180)
    availability_status = models.CharField(
        max_length=12,
        choices=Availability.choices,
        default=Availability.AVAILABLE,
    )
    minimum_lending_days = models.PositiveSmallIntegerField(blank=True, null=True)
    maximum_lending_days = models.PositiveSmallIntegerField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ('-created_at',)
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(minimum_lending_days__isnull=True)
                    | Q(maximum_lending_days__isnull=True)
                    | Q(minimum_lending_days__lte=F('maximum_lending_days'))
                ),
                name='resource_lending_period_ordered',
            ),
        ]

    def __str__(self):
        return self.title


class ResourceImage(models.Model):
    resource = models.ForeignKey(
        Resource,
        on_delete=models.CASCADE,
        related_name='images',
    )
    image = models.ImageField(upload_to='resources/images/%Y/%m/')
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ('uploaded_at', 'pk')

    def __str__(self):
        return f'Image for {self.resource.title}'
