"""Isolated storage configuration checks: no real credentials, uploads or database writes."""
import os
from importlib.util import find_spec
from pathlib import Path
import subprocess
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
CLOUDINARY = 'cloudinary_storage.storage.MediaCloudinaryStorage'


class MediaSettingsTests(unittest.TestCase):
    def run_settings(self, overrides=None, assertions='', succeeds=True):
        # Do not inherit production credentials or connection settings.
        env = {key: os.environ[key] for key in (
            'SYSTEMROOT', 'WINDIR', 'PATH', 'TEMP', 'TMP', 'USERPROFILE',
        ) if key in os.environ}
        env.update({
            'DJANGO_SETTINGS_MODULE': 'suryavets.settings',
            'PYTHONDONTWRITEBYTECODE': '1',
            'DEBUG': 'False',
            'DJANGO_SECRET_KEY': 'dummy-test-key-not-a-real-secret-' * 3,
            'DJANGO_ALLOWED_HOSTS': 'example.invalid',
            'DATABASE_URL': 'postgresql://dummy:dummy@127.0.0.1:1/dummy',
            'PUBLIC_SITE_URL': 'https://example.invalid',
            'MEDIA_STORAGE_BACKEND': CLOUDINARY,
            'CLOUDINARY_CLOUD_NAME': 'dummy-cloud',
            'CLOUDINARY_DELIVERY_CLOUD_NAME': 'dummy-cloud',
            'CLOUDINARY_API_KEY': 'dummy-key',
            'CLOUDINARY_API_SECRET': 'dummy-secret',
        })
        env.update(overrides or {})
        script = (
            'import socket\n'
            'def no_network(*args, **kwargs):\n'
            '    raise AssertionError("Network access is forbidden in storage tests")\n'
            'socket.socket.connect = no_network\n'
            'import django\ndjango.setup()\n'
            'from django.conf import settings\n'
            'from django.core.files.storage import storages\n'
            + assertions
        )
        result = subprocess.run([sys.executable, '-c', script], cwd=ROOT,
                                env=env, capture_output=True, text=True, timeout=60)
        if succeeds:
            self.assertEqual(result.returncode, 0, result.stderr)
        else:
            self.assertNotEqual(result.returncode, 0)
        return result

    @unittest.skipUnless(find_spec('cloudinary_storage') and find_spec('cloudinary'),
                         'Install requirements-media.txt for the Cloudinary integration check')
    def test_cloudinary_initializes_without_network_and_static_is_unchanged(self):
        self.run_settings(assertions='''
from django.core.management import get_commands, call_command
from django.db.models import ImageField, FileField
assert storages['default'].__class__.__name__ == 'MediaCloudinaryStorage'
assert storages['staticfiles'].__class__.__name__ == 'CompressedStaticFilesStorage'
assert get_commands()['collectstatic'] == 'django.contrib.staticfiles'
assert settings.DATABASES['default']['ENGINE'] == 'django.db.backends.postgresql'
assert 'whitenoise.middleware.WhiteNoiseMiddleware' in settings.MIDDLEWARE
for field in (ImageField(), FileField()):
    url = field.storage.url('products/example.jpg')
    assert url.startswith('https://res.cloudinary.com/dummy-cloud/')
call_command('check', verbosity=0)
# Real static collection to an automatically removed test directory, never media.
import tempfile
from django.test import override_settings
with tempfile.TemporaryDirectory(prefix='surya-static-test-') as directory:
    with override_settings(STATIC_ROOT=directory):
        call_command('collectstatic', interactive=False, verbosity=0)
        from pathlib import Path
        assert (Path(directory) / 'admin/css/base.css').exists()
''')

    def test_missing_cloudinary_credentials_fail_without_echoing_values(self):
        for variable in ('CLOUDINARY_CLOUD_NAME', 'CLOUDINARY_API_KEY', 'CLOUDINARY_API_SECRET'):
            with self.subTest(variable=variable):
                result = self.run_settings({variable: ''}, succeeds=False)
                self.assertIn('Cloudinary media requires', result.stderr)
                self.assertNotIn('dummy-secret', result.stderr)

    def test_production_filesystem_uploads_without_persistent_root_are_rejected(self):
        result = self.run_settings({
            'MEDIA_STORAGE_BACKEND': 'django.core.files.storage.FileSystemStorage',
            'CRM_MEDIA_UPLOADS_ENABLED': 'True',
        }, succeeds=False)
        self.assertIn('CRM media uploads require persistent/external storage', result.stderr)

    def test_read_only_production_filesystem_is_supported_with_uploads_disabled(self):
        self.run_settings({
            'MEDIA_STORAGE_BACKEND': 'django.core.files.storage.FileSystemStorage',
            'CRM_MEDIA_UPLOADS_ENABLED': 'False',
        }, assertions="assert settings.CRM_MEDIA_UPLOADS_ENABLED is False")

    def test_production_maintenance_and_database_read_only_must_match(self):
        for overrides in (
            {'MAINTENANCE_MODE': 'True', 'DATABASE_RUNTIME_READ_ONLY': 'False'},
            {'MAINTENANCE_MODE': 'False', 'DATABASE_RUNTIME_READ_ONLY': 'True'},
        ):
            with self.subTest(overrides=overrides):
                result = self.run_settings(overrides, succeeds=False)
                self.assertIn('must be enabled together', result.stderr)

    def test_read_only_runtime_preserves_existing_postgresql_options(self):
        self.run_settings({
            'MAINTENANCE_MODE': 'True',
            'DATABASE_RUNTIME_READ_ONLY': 'True',
            'MEDIA_STORAGE_BACKEND': 'django.core.files.storage.FileSystemStorage',
            'CRM_MEDIA_UPLOADS_ENABLED': 'False',
            'DATABASE_URL': (
                'postgresql://dummy:dummy@127.0.0.1:1/dummy'
                '?options=-c%20statement_timeout%3D5000'
            ),
        }, assertions="""
options = settings.DATABASES['default']['OPTIONS']['options']
assert '-c statement_timeout=5000' in options
assert '-c default_transaction_read_only=on' in options
assert '-c application_name=suryavets-web-maintenance' in options
assert settings.CLOUDINARY_INLINE_ALLOWLIST_ENABLED is False
""")

    def test_read_only_runtime_rejects_conflicting_database_url_options(self):
        result = self.run_settings({
            'MAINTENANCE_MODE': 'True',
            'DATABASE_RUNTIME_READ_ONLY': 'True',
            'DATABASE_URL': (
                'postgresql://dummy:dummy@127.0.0.1:1/dummy'
                '?options=-c%20default_transaction_read_only%3Doff'
            ),
        }, succeeds=False)
        self.assertIn('must not override the maintenance read-only', result.stderr)

    def test_production_rejects_inline_cloudinary_ids_without_echoing_them(self):
        marker = 'media/svm/products/inline-secret-marker'
        result = self.run_settings({
            'CLOUDINARY_VERIFIED_PUBLIC_IDS_JSON': '["' + marker + '"]',
        }, succeeds=False)
        self.assertIn('Inline Cloudinary verification IDs are not allowed in production', result.stderr)
        self.assertNotIn(marker, result.stderr)

    def test_explicit_persistent_filesystem_remains_supported(self):
        self.run_settings({
            'MEDIA_STORAGE_BACKEND': 'django.core.files.storage.FileSystemStorage',
            'PERSISTENT_MEDIA_ROOT': str(ROOT / 'media'),
            'CRM_MEDIA_UPLOADS_ENABLED': 'True',
        }, assertions="assert storages['default'].__class__.__name__ == 'FileSystemStorage'")

    def test_local_default_does_not_register_optional_apps(self):
        self.run_settings({
            'DEBUG': 'True', 'DATABASE_URL': '',
            'MEDIA_STORAGE_BACKEND': 'django.core.files.storage.FileSystemStorage',
        }, assertions="""
assert 'cloudinary_storage' not in settings.INSTALLED_APPS
assert 'cloudinary' not in settings.INSTALLED_APPS
assert storages['default'].__class__.__name__ == 'FileSystemStorage'
assert settings.CLOUDINARY_INLINE_ALLOWLIST_ENABLED is True
""")

    def test_s3_configuration_remains_supported(self):
        self.run_settings({
            'MEDIA_STORAGE_BACKEND': 'storages.backends.s3.S3Storage',
            'AWS_STORAGE_BUCKET_NAME': 'dummy-bucket',
        }, assertions="""
assert settings.STORAGES['default']['OPTIONS']['bucket_name'] == 'dummy-bucket'
assert settings.STORAGES['default']['OPTIONS']['file_overwrite'] is False
assert 'cloudinary_storage' not in settings.INSTALLED_APPS
""")
