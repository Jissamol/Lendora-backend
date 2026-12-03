from .models import AdminActionLog


def record_admin_action(actor, action, target_type, target_id='', summary=''):
    return AdminActionLog.objects.create(
        actor=actor,
        action=action,
        target_type=target_type,
        target_id=str(target_id) if target_id else '',
        summary=summary[:300],
    )
