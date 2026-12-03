from rest_framework import serializers

from .models import Notification


class NotificationSerializer(serializers.ModelSerializer):
    related_type = serializers.SerializerMethodField()

    class Meta:
        model = Notification
        fields = (
            'id',
            'title',
            'message',
            'notification_type',
            'related_type',
            'related_object_id',
            'link',
            'is_read',
            'created_at',
        )
        read_only_fields = fields

    def get_related_type(self, notification):
        return (
            notification.related_content_type.model
            if notification.related_content_type_id
            else None
        )
