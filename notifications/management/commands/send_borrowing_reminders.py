from django.core.management.base import BaseCommand

from notifications.services import create_borrowing_reminders


class Command(BaseCommand):
    help = 'Update borrowing statuses and send idempotent return reminders.'

    def handle(self, *args, **options):
        create_borrowing_reminders()
        self.stdout.write(self.style.SUCCESS('Borrowing reminders processed.'))
