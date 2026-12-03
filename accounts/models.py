from django.contrib.auth.models import AbstractUser
from django.db import models
from django.db.models import F, Q


class User(AbstractUser):
    class Role(models.TextChoices):
        BORROWER = 'borrower', 'Borrower'
        LENDER = 'lender', 'Lender'

    email = models.EmailField(unique=True)
    email_verified = models.BooleanField(default=True)
    role = models.CharField(max_length=8, choices=Role.choices, default=Role.BORROWER)
    profile_picture = models.ImageField(upload_to='profiles/%Y/%m/', blank=True, null=True)
    phone_number = models.CharField(max_length=32, blank=True)
    bio = models.CharField(max_length=500, blank=True)
    city = models.CharField(max_length=100, blank=True)
    location = models.CharField(max_length=180, blank=True)
    preferred_latitude = models.DecimalField(max_digits=9, decimal_places=6, blank=True, null=True)
    preferred_longitude = models.DecimalField(max_digits=9, decimal_places=6, blank=True, null=True)
    preferred_city = models.CharField(max_length=100, blank=True)
    preferred_state = models.CharField(max_length=100, blank=True)

    class Meta:
        verbose_name = 'user'
        verbose_name_plural = 'users'
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(preferred_latitude__isnull=True, preferred_longitude__isnull=True)
                    | Q(preferred_latitude__isnull=False, preferred_longitude__isnull=False)
                ),
                name='user_preferred_coordinates_paired',
            ),
            models.CheckConstraint(
                condition=(
                    Q(preferred_latitude__isnull=True)
                    | Q(preferred_latitude__gte=-90, preferred_latitude__lte=90)
                ),
                name='user_preferred_latitude_in_range',
            ),
            models.CheckConstraint(
                condition=(
                    Q(preferred_longitude__isnull=True)
                    | Q(preferred_longitude__gte=-180, preferred_longitude__lte=180)
                ),
                name='user_preferred_longitude_in_range',
            ),
        ]

    def __str__(self):
        return self.email
   