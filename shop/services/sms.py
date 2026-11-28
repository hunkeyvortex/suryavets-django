"""No logging, automatic retries or ambiguous-success conversion."""
import base64
import json
import re
import sys
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from django.conf import settings
from django.db import connection


class DisabledProvider:
    def send(self, phone, code):
        return 'disabled'


class TestOnlyFakeProvider:
    outbox = []
    outcome = 'accepted'

    def send(self, phone, code):
        db = str(connection.settings_dict['NAME'])
        if 'test' not in sys.argv or not (db == ':memory:' or db.startswith('file:memorydb_') or db.startswith('test_')):
            return 'disabled'
        self.outbox.append((phone, code))
        return self.outcome


class TwilioProvider:
    def send(self, phone, code):
        sid = settings.SMS_TWILIO_ACCOUNT_SID
        token = settings.SMS_TWILIO_AUTH_TOKEN
        service = settings.SMS_TWILIO_MESSAGING_SERVICE_SID
        template = settings.SMS_OTP_TEMPLATE
        if not (re.fullmatch(r'AC[0-9a-fA-F]{32}', sid) and token and re.fullmatch(r'MG[0-9a-fA-F]{32}', service) and template.count('{code}') == 1):
            return 'disabled'
        body = urlencode({'To': phone, 'MessagingServiceSid': service, 'Body': template.replace('{code}', code)}).encode()
        request = Request(f'https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json', data=body,
            headers={'Authorization': 'Basic ' + base64.b64encode(f'{sid}:{token}'.encode()).decode(),
                     'Content-Type': 'application/x-www-form-urlencoded'})
        try:
            with urlopen(request, timeout=8) as response:
                payload = json.loads(response.read(65536))
                if response.status == 201 and re.fullmatch(r'SM[0-9a-fA-F]{32}', str(payload.get('sid', ''))) and payload.get('status') in ('accepted', 'queued', 'sending', 'sent', 'delivered'):
                    return 'accepted'  # Provider acceptance, NOT proof of delivery.
        except Exception:
            pass  # Never expose provider bodies, phone, OTP or credentials.
        return 'unknown'  # No automatic retries; challenge fails closed.


def provider():
    if settings.SMS_PROVIDER == 'test_fake':
        return TestOnlyFakeProvider()
    if settings.SMS_ENABLED and settings.SMS_PROVIDER == 'twilio':
        return TwilioProvider()
    return DisabledProvider()
