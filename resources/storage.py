import os

from django.conf import settings
from django.utils.deconstruct import deconstructible


if settings.MEDIA_STORAGE == 's3':
    from storages.backends.s3 import S3Storage

    @deconstructible
    class PrivateReportEvidenceStorage(S3Storage):
        def url(self, *args, **kwargs):
            raise ValueError('Private report evidence has no public URL.')

else:
    from django.core.files.storage import FileSystemStorage

    @deconstructible
    class PrivateReportEvidenceStorage(FileSystemStorage):
        def __init__(self):
            super().__init__(location=None)

        @property
        def base_location(self):
            return str(settings.REPORT_EVIDENCE_ROOT)

        @property
        def location(self):
            return os.path.abspath(self.base_location)

        def url(self, name):
            raise ValueError('Private report evidence has no public URL.')
