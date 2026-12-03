import os
import subprocess
import sys
from pathlib import Path

from django.test import SimpleTestCase


BACKEND_ROOT = Path(__file__).resolve().parent.parent


class DjangoEnvironmentSettingTests(SimpleTestCase):
    def import_settings(self, django_env=None):
        environment = os.environ.copy()
        for key in ('DJANGO_ENV', 'DJANGO_DEBUG', 'DJANGO_SECRET_KEY', 'JWT_SIGNING_KEY'):
            environment.pop(key, None)
        environment['PYTHON_DOTENV_DISABLED'] = '1'
        if django_env is not None:
            environment['DJANGO_ENV'] = django_env
        return subprocess.run(
            [sys.executable, '-c', 'import config.settings'],
            cwd=BACKEND_ROOT,
            env=environment,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_environment_must_be_explicit(self):
        result = self.import_settings()

        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Set DJANGO_ENV explicitly', result.stderr)

    def test_explicit_development_environment_is_accepted(self):
        result = self.import_settings('development')

        self.assertEqual(result.returncode, 0, result.stderr)
