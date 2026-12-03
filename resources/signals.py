from django.db.models.signals import post_delete
from django.dispatch import receiver

from .models import Category, ReportEvidence, ResourceImage


@receiver(post_delete, sender=Category)
def remove_category_image(sender, instance, **kwargs):
    if instance.image:
        instance.image.delete(save=False)


@receiver(post_delete, sender=ResourceImage)
def remove_resource_image(sender, instance, **kwargs):
    if instance.image:
        instance.image.delete(save=False)


@receiver(post_delete, sender=ReportEvidence)
def remove_report_evidence(sender, instance, **kwargs):
    if instance.image:
        instance.image.delete(save=False)
