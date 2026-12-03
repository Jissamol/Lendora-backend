from django.db import models

from resources.models import Resource


class ResourceEmbedding(models.Model):
    resource = models.OneToOneField(
        Resource,
        on_delete=models.CASCADE,
        related_name='ai_embedding',
    )
    embedding = models.JSONField(default=list)
    content_hash = models.CharField(max_length=64)
    model_name = models.CharField(max_length=160)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f'Embedding for resource {self.resource_id}'
