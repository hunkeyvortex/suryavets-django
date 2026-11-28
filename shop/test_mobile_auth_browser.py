import os
import subprocess
from pathlib import Path
from unittest import skipUnless
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import override_settings
from shop.models import MobileIdentity
from shop.services.sms import TestOnlyFakeProvider


@skipUnless(os.environ.get('SURYA_BROWSER_NODE'),'Enable the existing isolated browser runtime.')
@override_settings(SMS_PROVIDER='test_fake',SMS_ENABLED=False)
class MobileAuthBrowserTests(StaticLiveServerTestCase):
    def test_five_auth_screens_and_complete_recovery(self):
        TestOnlyFakeProvider.outbox.clear();TestOnlyFakeProvider.outcome='accepted'
        for n in range(8):
            user=get_user_model().objects.create_user(f'auth-browser-{n}',password='Previous-password-482!')
            MobileIdentity.objects.create(user=user,phone=f'+919876501{n:03}')
        with patch('shop.services.mobile_recovery.secrets.randbelow',return_value=234567):
            result=subprocess.run([os.environ['SURYA_BROWSER_NODE'],str(Path(__file__).with_name('mobile_auth_browser_test.cjs')),self.live_server_url],capture_output=True,text=True,timeout=240)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertEqual(len(TestOnlyFakeProvider.outbox),8)
        for n in range(8):
            self.assertTrue(get_user_model().objects.get(username=f'auth-browser-{n}').check_password('New-browser-password-938!'))
        registered=MobileIdentity.objects.get(phone='+918765432199').user
        self.assertEqual(registered.email,'')
        self.assertFalse(registered.is_staff)
