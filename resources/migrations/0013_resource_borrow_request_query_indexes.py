from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('resources', '0012_communityactivityevent'),
    ]

    operations = [
        migrations.AddIndex(
            model_name='resource',
            index=models.Index(
                fields=['availability_status', '-created_at'],
                name='resource_avail_recent_idx',
            ),
        ),
        migrations.AddIndex(
            model_name='borrowrequest',
            index=models.Index(
                fields=['borrower', '-created_at'],
                name='borrow_borrower_created_idx',
            ),
        ),
        migrations.AddIndex(
            model_name='borrowrequest',
            index=models.Index(
                fields=['status', 'expected_return_date'],
                name='borrow_status_return_idx',
            ),
        ),
    ]