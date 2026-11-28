import hashlib
import json
from pathlib import Path
from unittest.mock import MagicMock, patch

from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.contrib.sessions.models import Session
from django.test import SimpleTestCase, TestCase, override_settings

from .crm_catalog_forms import ProductEditorForm
from .models import RequestThrottle
from .services.media_urls import cloudinary_url, verified_public_ids


class ReleaseConfigurationTests(SimpleTestCase):
    def test_packaged_allowlist_is_canonical_and_pinned(self):
        path = Path(__file__).resolve().parent / 'data' / 'cloudinary_verified_public_ids.json'
        payload = json.loads(path.read_text(encoding='utf-8'))
        self.assertEqual(len(payload), 4700)
        self.assertEqual(len(set(payload)), 4700)
        self.assertEqual(payload, sorted(payload))
        self.assertEqual(
            hashlib.sha256(path.read_bytes().replace(b'\r\n', b'\n')).hexdigest(),
            'b91fb47735f24fd3ed8e151710103bdf8c286bc89ac3b843fe10b1f3fe8c2526',
        )

    @override_settings(
        CLOUDINARY_DELIVERY_CLOUD_NAME='verified-cloud',
        CLOUDINARY_VERIFIED_PUBLIC_IDS=[],
        CLOUDINARY_VERIFIED_PUBLIC_IDS_FILE='shop/data/cloudinary_verified_public_ids.json',
    )
    def test_packaged_allowlist_loads_and_unknown_ids_fail_closed(self):
        verified_public_ids.cache_clear() if hasattr(verified_public_ids, 'cache_clear') else None
        known = 'media/svm/categories/' + '78486f3ca5e9319190a36f89a1e600d5393696f987cb67aaef93bd3f5ed4f937'
        unknown = 'media/svm/products/' + '0' * 64
        self.assertIn(known, verified_public_ids())
        self.assertIn(known, cloudinary_url(known))
        self.assertEqual(cloudinary_url(unknown), '')

    @override_settings(CRM_MEDIA_UPLOADS_ENABLED=False)
    def test_crm_upload_field_is_disabled_and_forged_upload_is_rejected(self):
        upload = SimpleUploadedFile('pack.png', b'not-an-image', content_type='image/png')
        form = ProductEditorForm(data={}, files={'image': upload})
        self.assertTrue(form.fields['image'].disabled)
        self.assertFalse(form.is_valid())
        self.assertIn('New media uploads are not enabled', form.errors['image'][0])


class MaintenanceModeTests(TestCase):
    def test_maintenance_middleware_is_the_outermost_gate(self):
        self.assertEqual(settings.MIDDLEWARE[0], 'shop.seo.MaintenanceModeMiddleware')

    @override_settings(MAINTENANCE_MODE=True, DATABASE_RUNTIME_READ_ONLY=True)
    def test_maintenance_blocks_all_non_health_requests_without_sessions(self):
        requests = (
            ('get', '/'),
            ('head', '/login/'),
            ('post', '/login/'),
            ('put', '/account/profile/'),
            ('patch', '/crm/'),
            ('delete', '/cart/clear/'),
            ('options', '/health/'),
            ('post', '/payments/razorpay/webhook/'),
        )
        for method, path in requests:
            with self.subTest(method=method, path=path):
                response = getattr(self.client, method)(path)
                self.assertEqual(response.status_code, 503)
                self.assertEqual(response['Retry-After'], '120')
                self.assertEqual(response['Cache-Control'], 'no-store')
                self.assertEqual(response['X-Robots-Tag'], 'noindex, nofollow')
                self.assertFalse(response.cookies)
        self.assertEqual(Session.objects.count(), 0)
        self.assertEqual(RequestThrottle.objects.count(), 0)

    @override_settings(MAINTENANCE_MODE=True, DATABASE_RUNTIME_READ_ONLY=True)
    def test_maintenance_health_proves_read_only_connection(self):
        context = MagicMock()
        cursor = context.__enter__.return_value
        cursor.fetchone.side_effect = [('on',), (1,)]
        with patch('shop.seo.connection.cursor', return_value=context):
            response = self.client.get('/health/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'status': 'maintenance'})
        self.assertEqual(
            [entry.args[0] for entry in cursor.execute.call_args_list],
            ['SHOW transaction_read_only', 'SELECT 1'],
        )

    @override_settings(MAINTENANCE_MODE=True, DATABASE_RUNTIME_READ_ONLY=True)
    def test_maintenance_health_fails_when_connection_is_writable(self):
        context = MagicMock()
        cursor = context.__enter__.return_value
        cursor.fetchone.return_value = ('off',)
        with patch('shop.seo.connection.cursor', return_value=context):
            response = self.client.get('/health/')
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {'status': 'unavailable'})
        self.assertNotContains(response, 'off', status_code=503)
