import tempfile
from pathlib import Path
from unittest.mock import patch

from django.test import SimpleTestCase

from .templatetags.asset_tags import versioned_static


class VersionedStaticTests(SimpleTestCase):
    @patch('shop.templatetags.asset_tags.static', return_value='/static/home.css')
    def test_content_change_gets_a_new_url_and_unchanged_content_is_stable(self, static_url):
        with tempfile.TemporaryDirectory() as directory:
            asset = Path(directory) / 'home.css'
            asset.write_text('.home { display: block; }')
            with patch('shop.templatetags.asset_tags.finders.find', return_value=str(asset)):
                first = versioned_static('home.css')
                self.assertRegex(first, r'^/static/home\.css\?v=[0-9a-f]{16}$')
                self.assertEqual(first, versioned_static('home.css'))
                asset.write_text('.home { display: grid; gap: 12px; }')
                self.assertNotEqual(first, versioned_static('home.css'))

    @patch('shop.templatetags.asset_tags.static', return_value='/static/missing.css')
    @patch('shop.templatetags.asset_tags.finders.find', return_value=None)
    @patch('shop.templatetags.asset_tags.staticfiles_storage.path', side_effect=NotImplementedError)
    def test_remote_storage_retains_its_own_asset_url(self, storage_path, finder, static_url):
        self.assertEqual(versioned_static('missing.css'), '/static/missing.css')

    @patch('shop.templatetags.asset_tags.static', return_value='/static/home.css?theme=light')
    def test_existing_query_is_preserved(self, static_url):
        with tempfile.TemporaryDirectory() as directory:
            asset = Path(directory) / 'home.css'
            asset.write_text('body { color: green; }')
            with patch('shop.templatetags.asset_tags.finders.find', return_value=str(asset)):
                self.assertIn('?theme=light&v=', versioned_static('home.css'))
