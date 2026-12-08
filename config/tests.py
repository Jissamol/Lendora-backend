import os
import subprocess
import sys
from pathlib import Path

from django.test import SimpleTestCase


BACKEND_ROOT = Path(__file__).resolve().parent.parent


class DjangoEnvironmentSettingTests(SimpleTestCase):
    def _base_production_env(self):
        return {
            'DJANGO_ENV': 'production',
            'DJANGO_DEBUG': 'false',
            'DJANGO_SECRET_KEY': 'x' * 55,
            'JWT_SIGNING_KEY': 'y' * 55,
            'DJANGO_ALLOWED_HOSTS': 'api.lendora.example',
            'DATABASE_URL': 'postgresql://user:pass@db.lendora.example:5432/lendora?sslmode=require',
            'CORS_ALLOWED_ORIGINS': 'https://lendora.pages.dev',
            'CSRF_TRUSTED_ORIGINS': 'https://api.lendora.example',
            'FRONTEND_URL': 'https://lendora.pages.dev',
            'MEDIA_STORAGE': 's3',
            'AWS_STORAGE_BUCKET_NAME': 'lendora-media',
            'AWS_S3_ENDPOINT_URL': 'https://acct.r2.cloudflarestorage.com',
            'AWS_S3_REGION_NAME': 'auto',
            'AWS_ACCESS_KEY_ID': 'testkey',
            'AWS_SECRET_ACCESS_KEY': 'testsecret',
            'EMAIL_HOST': 'smtp.lendora.example',
            'EMAIL_PORT': '587',
            'EMAIL_USE_TLS': 'true',
            'DEFAULT_FROM_EMAIL': 'Lendora <noreply@lendora.example>',
        }

    def import_settings(self, django_env=None, overrides=None):
        environment = os.environ.copy()
        for key in (
            'DJANGO_ENV',
            'DJANGO_DEBUG',
            'DJANGO_SECRET_KEY',
            'JWT_SIGNING_KEY',
            'DJANGO_ALLOWED_HOSTS',
            'DATABASE_URL',
            'DB_NAME',
            'DB_USER',
            'DB_PASSWORD',
            'DB_HOST',
            'CORS_ALLOWED_ORIGINS',
            'CSRF_TRUSTED_ORIGINS',
            'FRONTEND_URL',
            'MEDIA_STORAGE',
            'EMAIL_HOST',
            'EMAIL_USE_TLS',
            'EMAIL_USE_SSL',
            'DEFAULT_FROM_EMAIL',
        ):
            environment.pop(key, None)
        environment['PYTHON_DOTENV_DISABLED'] = '1'
        if django_env is not None:
            environment['DJANGO_ENV'] = django_env
        if overrides:
            environment.update(overrides)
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

    def test_production_settings_load_and_configure_logging(self):
        environment = os.environ.copy()
        environment['PYTHON_DOTENV_DISABLED'] = '1'
        environment.update(self._base_production_env())
        result = subprocess.run(
            [
                sys.executable,
                '-c',
                (
                    'import config.settings as s; '
                    'assert not s.DEBUG; '
                    'assert s.SESSION_COOKIE_SECURE and s.CSRF_COOKIE_SECURE and s.SECURE_SSL_REDIRECT; '
                    'assert "console" in s.LOGGING["handlers"]; '
                    'assert "django.request" in s.LOGGING["loggers"]'
                ),
            ],
            cwd=BACKEND_ROOT,
            env=environment,
            capture_output=True,
            text=True,
            check=False,
        )

        self.assertEqual(result.returncode, 0, result.stderr)

    def test_production_rejects_allowed_hosts_with_scheme(self):
        overrides = self._base_production_env()
        overrides['DJANGO_ALLOWED_HOSTS'] = 'https://api.lendora.example'
        result = self.import_settings(overrides=overrides)

        self.assertNotEqual(result.returncode, 0)
        self.assertIn('DJANGO_ALLOWED_HOSTS', result.stderr)

    def test_production_requires_cors_allowed_origins(self):
        overrides = self._base_production_env()
        overrides['CORS_ALLOWED_ORIGINS'] = ''
        result = self.import_settings(overrides=overrides)

        self.assertNotEqual(result.returncode, 0)
        self.assertIn('CORS_ALLOWED_ORIGINS', result.stderr)

    def test_production_rejects_example_from_email(self):
        overrides = self._base_production_env()
        overrides['DEFAULT_FROM_EMAIL'] = 'Lendora <noreply@example.com>'
        result = self.import_settings(overrides=overrides)

        self.assertNotEqual(result.returncode, 0)
        self.assertIn('DEFAULT_FROM_EMAIL', result.stderr)
