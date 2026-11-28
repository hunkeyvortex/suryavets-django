from datetime import timedelta
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase, TransactionTestCase, Client, RequestFactory, override_settings
from django.utils import timezone
from shop.forms import RegistrationForm, CheckoutForm
from shop.models import MobileIdentity, MobileChallenge, MobileCooldown, RequestThrottle, CustomerProfile, Order, OrderNotification
from shop.services.mobile_numbers import normalize_mobile
from shop.services import mobile_recovery as recovery
from shop.services.sms import TestOnlyFakeProvider, DisabledProvider, TwilioProvider

PASSWORD = 'Carefully-chosen-password-482!'
NEW_PASSWORD = 'Changed-care-password-938!'


@override_settings(SMS_PROVIDER='test_fake', SMS_ENABLED=False)
class MobileAuthTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user('legacy', email='parent@example.com', password=PASSWORD)
        self.identity = MobileIdentity.objects.create(user=self.user, phone='+919876543210')
        TestOnlyFakeProvider.outbox.clear()
        TestOnlyFakeProvider.outcome = 'accepted'

    def request_code(self, client=None, phone='9876543210'):
        client = client or self.client
        response = client.post('/password-reset/mobile/', {'phone': phone})
        return response, client.session.get('mobile_challenge')

    def code(self):
        return TestOnlyFakeProvider.outbox[-1][1]

    def verified(self):
        self.request_code()
        code = self.code()
        self.assertRedirects(self.client.post('/password-reset/mobile/verify/', {'code': code}), '/password-reset/mobile/new/')
        return code

    def test_normalization_and_invalid_formats(self):
        for value in ['9876543210', '+91 98765 43210', '(98765) 43210', '+91-9876543210']:
            self.assertEqual(normalize_mobile(value), '+919876543210')
        for value in ['', '1234567890', '+449876543210', '919876543210', '9876543210x', '９８７６５４３２１０', '++919876543210']:
            with self.assertRaises(ValidationError): normalize_mobile(value)

    def test_registration_without_email_uses_password_framework(self):
        response = self.client.post('/register/', {'phone':'8765432109', 'password1':PASSWORD, 'password2':PASSWORD})
        self.assertEqual(response.status_code,302)
        user = MobileIdentity.objects.get(phone='+918765432109').user
        self.assertEqual(user.email,'')
        self.assertTrue(user.check_password(PASSWORD))
        self.assertFalse(user.is_staff)
        self.assertIsNone(user.mobile_identity.verified_at)
        self.assertEqual(TestOnlyFakeProvider.outbox, [])

    def test_registration_any_email_and_duplicate_normalized_number(self):
        form=RegistrationForm({'phone':'+91 9876543210','email':'other@outlook.com','password1':PASSWORD,'password2':PASSWORD})
        self.assertFalse(form.is_valid()); self.assertIn('phone',form.errors)
        form=RegistrationForm({'phone':'8765432109','email':'new@outlook.com','password1':PASSWORD,'password2':PASSWORD})
        self.assertTrue(form.is_valid(),form.errors)
        self.assertEqual(form.save().email,'new@outlook.com')

    def test_database_uniqueness_and_canonical_constraint(self):
        other=get_user_model().objects.create_user('other')
        for phone in ['+919876543210','9876543210']:
            with self.assertRaises(IntegrityError),transaction.atomic(): MobileIdentity.objects.create(user=other,phone=phone)

    def test_password_mismatch_and_validators(self):
        for first,second in [('123','123'),(PASSWORD,'different')]:
            form=RegistrationForm({'phone':'8765432109','password1':first,'password2':second})
            self.assertFalse(form.is_valid())

    def test_password_similarity_validator_receives_optional_name(self):
        form=RegistrationForm({'phone':'8765432109','full_name':'UniqueMoonlightCompanion','password1':'UniqueMoonlightCompanion123!','password2':'UniqueMoonlightCompanion123!'})
        self.assertFalse(form.is_valid())
        self.assertIn('password2',form.errors)

    def test_mobile_login_normalization_safe_next_and_no_otp(self):
        response=self.client.post('/login/',{'phone':'+91 9876543210','password':PASSWORD,'next':'https://evil.example/'})
        self.assertRedirects(response,'/account/')
        self.assertEqual(int(self.client.session['_auth_user_id']),self.user.pk)
        self.assertFalse(MobileChallenge.objects.exists())

    def test_mobile_login_merges_guest_cart_with_security_checks(self):
        from shop.models import Product,Category,CartItem
        from shop.testing_approval import approve_sale
        from django.urls import reverse
        product=Product.objects.create(name='Disposable mobile cart fixture',category=Category.objects.create(name='Dog'),base_price=100,stock_quantity=10)
        approve_sale(product)
        self.client.post(reverse('shop:add_to_cart',args=[product.pk]),{'quantity':2})
        self.client.post('/login/',{'phone':'9876543210','password':PASSWORD,'next':'/checkout/'})
        self.assertEqual(CartItem.objects.get(cart__user=self.user).quantity,2)

    def test_unknown_and_wrong_password_same_public_error(self):
        for phone,password in [('9876543210','wrong'),('8765432109',PASSWORD)]:
            response=self.client.post('/login/',{'phone':phone,'password':password})
            self.assertContains(response,'The mobile number or password is incorrect.')
            self.assertNotIn('_auth_user_id',self.client.session)

    def test_staff_cannot_use_customer_login_but_keeps_crm(self):
        self.user.is_staff=True; self.user.is_superuser=True; self.user.save()
        for route,data in [('/login/',{'phone':'9876543210'}),('/login/legacy-email/',{'email':self.user.email})]:
            self.client.post(route,dict(data,password=PASSWORD))
            self.assertNotIn('_auth_user_id',self.client.session)
        response=self.client.post('/crm/login/',{'username':self.user.username,'password':PASSWORD})
        self.assertEqual(response.status_code,302)

    def test_legacy_profile_not_claimed_and_email_login_preserved(self):
        self.identity.delete()
        CustomerProfile.objects.create(user=self.user,phone='9876543210')
        self.client.post('/login/',{'phone':'9876543210','password':PASSWORD})
        self.assertNotIn('_auth_user_id',self.client.session)
        self.client.post('/login/legacy-email/',{'email':'PARENT@example.com','password':PASSWORD})
        self.assertEqual(int(self.client.session['_auth_user_id']),self.user.pk)
        self.assertFalse(MobileIdentity.objects.exists())

    def test_unknown_reset_same_redirect_no_send(self):
        known,_=self.request_code()
        TestOnlyFakeProvider.outbox.clear()
        unknown,_=self.request_code(Client(),phone='8765432109')
        self.assertEqual(known.url,unknown.url)
        self.assertEqual(TestOnlyFakeProvider.outbox,[])

    def test_verifier_not_plaintext_no_code_in_html(self):
        _,pk=self.request_code(); code=self.code(); record=MobileChallenge.objects.get(pk=pk)
        self.assertNotEqual(record.verifier,code)
        self.assertEqual(len(record.verifier),64)
        self.assertNotContains(self.client.get('/password-reset/mobile/verify/'),code)

    def test_valid_reset_one_use_and_existing_session_invalidation(self):
        other=Client(); other.force_login(self.user)
        code=self.verified()
        pk=self.client.session['mobile_challenge']
        binding=self.client.session['mobile_binding']
        result=self.client.post('/password-reset/mobile/new/',{'new_password1':NEW_PASSWORD,'new_password2':NEW_PASSWORD})
        self.assertRedirects(result,'/login/')
        self.user.refresh_from_db(); self.assertTrue(self.user.check_password(NEW_PASSWORD))
        self.assertEqual(other.get('/account/').status_code,302)
        session=self.client.session; session['mobile_challenge']=pk; session['mobile_binding']=binding; session['mobile_purpose']='reset'; session.save()
        self.assertRedirects(self.client.get('/password-reset/mobile/new/'),'/password-reset/mobile/')
        self.assertFalse(MobileChallenge.objects.filter(user=self.user,state='accepted').exists())

    def test_invalid_code_five_attempts_lockout(self):
        _,pk=self.request_code(); code=self.code(); wrong='000000' if code!='000000' else '111111'
        for _ in range(5): self.client.post('/password-reset/mobile/verify/',{'code':wrong})
        self.assertEqual(MobileChallenge.objects.get(pk=pk).attempts,5)
        self.assertEqual(self.client.post('/password-reset/mobile/verify/',{'code':code}).status_code,200)

    def test_expired_code_and_grant(self):
        _,pk=self.request_code(); code=self.code()
        MobileChallenge.objects.filter(pk=pk).update(expires_at=timezone.now()-timedelta(seconds=1))
        self.assertEqual(self.client.post('/password-reset/mobile/verify/',{'code':code}).status_code,200)
        MobileChallenge.objects.filter(pk=pk).update(expires_at=timezone.now()+timedelta(minutes=5))
        self.client.post('/password-reset/mobile/verify/',{'code':code})
        MobileChallenge.objects.filter(pk=pk).update(grant_expires_at=timezone.now()-timedelta(seconds=1))
        self.assertRedirects(self.client.get('/password-reset/mobile/new/'),'/password-reset/mobile/')

    def test_verified_code_cannot_be_redeemed_again(self):
        code=self.verified()
        self.assertEqual(self.client.post('/password-reset/mobile/verify/',{'code':code}).status_code,200)

    def test_binding_prevents_other_browser_using_code_or_grant(self):
        _,pk=self.request_code(); code=self.code()
        other=Client(); session=other.session; session['mobile_challenge']=pk; session['mobile_purpose']='reset';session.save()
        self.assertEqual(other.post('/password-reset/mobile/verify/',{'code':code}).status_code,200)
        self.client.post('/password-reset/mobile/verify/',{'code':code})
        self.assertRedirects(other.get('/password-reset/mobile/new/'),'/password-reset/mobile/')

    def test_resend_cooldown_and_old_otp_invalidated(self):
        _,old=self.request_code()
        self.request_code(); self.assertEqual(len(TestOnlyFakeProvider.outbox),1)
        MobileCooldown.objects.update(expires_at=timezone.now()-timedelta(seconds=1))
        self.request_code(); self.assertEqual(len(TestOnlyFakeProvider.outbox),2)
        self.assertEqual(MobileChallenge.objects.get(pk=old).state,'invalid')

    def test_provider_failure_and_timeout_fail_closed(self):
        for outcome in ['failed','unknown']:
            RequestThrottle.objects.all().delete(); MobileCooldown.objects.all().delete()
            TestOnlyFakeProvider.outcome=outcome
            _,pk=self.request_code(); code=self.code()
            self.assertEqual(MobileChallenge.objects.get(pk=pk).state,'failed')
            self.assertEqual(self.client.post('/password-reset/mobile/verify/',{'code':code}).status_code,200)
        RequestThrottle.objects.all().delete(); MobileCooldown.objects.all().delete()
        with patch.object(TestOnlyFakeProvider,'send',side_effect=TimeoutError):
            _,pk=self.request_code()
        self.assertEqual(MobileChallenge.objects.get(pk=pk).state,'failed')

    @override_settings(SMS_PROVIDER='disabled')
    def test_disabled_provider_no_sms_no_false_success(self):
        response=self.client.post('/password-reset/mobile/',{'phone':'9876543210'})
        self.assertContains(response,'No code was sent')
        self.assertFalse(MobileChallenge.objects.exists())

    def test_new_password_validation_keeps_old_password(self):
        self.verified()
        response=self.client.post('/password-reset/mobile/new/',{'new_password1':'123','new_password2':'123'})
        self.assertEqual(response.status_code,200)
        self.user.refresh_from_db();self.assertTrue(self.user.check_password(PASSWORD))

    def test_legacy_enrollment_requires_password_and_sms(self):
        self.identity.delete(); self.client.force_login(self.user)
        self.client.post('/account/mobile/',{'phone':'9876543210','password':'wrong'})
        self.assertFalse(MobileChallenge.objects.exists())
        self.client.post('/account/mobile/',{'phone':'9876543210','password':PASSWORD})
        self.assertFalse(MobileIdentity.objects.exists())
        self.client.post('/password-reset/mobile/verify/',{'code':self.code()})
        self.assertIsNotNone(MobileIdentity.objects.get(user=self.user).verified_at)

    def test_email_reset_does_not_bypass_mobile_otp(self):
        from shop.public_views import LegacyPasswordResetForm
        self.assertEqual(list(LegacyPasswordResetForm().get_users(self.user.email)),[])
        self.identity.delete()
        self.assertEqual(list(LegacyPasswordResetForm().get_users(self.user.email)),[self.user])

    def test_old_email_token_cannot_bypass_mobile_enrollment(self):
        from django.contrib.auth.tokens import default_token_generator
        from django.utils.http import urlsafe_base64_encode
        from django.utils.encoding import force_bytes
        token=default_token_generator.make_token(self.user)
        url='/reset/'+urlsafe_base64_encode(force_bytes(self.user.pk))+'/'+token+'/'
        response=self.client.get(url)
        self.assertFalse(response.context['validlink'])

    def test_send_limits_per_phone_account_and_ip(self):
        for _ in range(4):
            MobileCooldown.objects.all().delete()
            self.request_code()
        self.assertEqual(len(TestOnlyFakeProvider.outbox),3)
        RequestThrottle.objects.all().delete(); MobileCooldown.objects.all().delete()
        for n in range(11):
            self.request_code(phone=f'87654321{n:02d}')
        self.assertEqual(MobileChallenge.objects.filter(user__isnull=True).count(),10)

    def test_password_changed_after_verification_invalidates_grant(self):
        self.verified()
        self.user.set_password('Separately-changed-password-831!');self.user.save()
        self.assertRedirects(self.client.get('/password-reset/mobile/new/'),'/password-reset/mobile/')

    def test_stale_profile_save_cannot_revert_reset_password(self):
        from shop.account_forms import ProfileForm
        form=ProfileForm({'first_name':'Parent','last_name':'','phone':''},instance=self.user)
        self.assertTrue(form.is_valid(),form.errors)
        fresh=get_user_model().objects.get(pk=self.user.pk)
        fresh.set_password(NEW_PASSWORD);fresh.save(update_fields=['password'])
        form.save()
        self.user.refresh_from_db();self.assertTrue(self.user.check_password(NEW_PASSWORD))

    def test_simultaneous_validated_registration_cannot_duplicate_phone(self):
        data={'phone':'8765432109','password1':PASSWORD,'password2':PASSWORD}
        a,b=RegistrationForm(data),RegistrationForm(data)
        self.assertTrue(a.is_valid());self.assertTrue(b.is_valid())
        a.save()
        with self.assertRaises(IntegrityError),transaction.atomic():b.save()
        self.assertEqual(MobileIdentity.objects.filter(phone='+918765432109').count(),1)

    def test_fake_provider_disabled_outside_test_process(self):
        with patch('shop.services.sms.sys.argv',['manage.py','runserver']):
            self.assertEqual(TestOnlyFakeProvider().send('+919876543210','123456'),'disabled')
        self.assertEqual(TestOnlyFakeProvider.outbox,[])

    @override_settings(SMS_TWILIO_ACCOUNT_SID='AC'+'a'*32,SMS_TWILIO_AUTH_TOKEN='test-only',SMS_TWILIO_MESSAGING_SERVICE_SID='MG'+'b'*32,SMS_OTP_TEMPLATE='Code {code}; expires in five minutes.')
    def test_gateway_acknowledgement_not_ambiguous_response(self):
        import json
        from unittest.mock import MagicMock
        for status,payload,expected in [(201,{'sid':'SM'+'c'*32,'status':'queued'},'accepted'),(200,{},'unknown'),(201,{'sid':'SM'+'c'*32,'status':'failed'},'unknown')]:
            response=MagicMock();response.status=status;response.read.return_value=json.dumps(payload).encode()
            response.__enter__.return_value=response
            with patch('shop.services.sms.urlopen',return_value=response) as send:
                self.assertEqual(TwilioProvider().send('+919876543210','123456'),expected)
                self.assertEqual(send.call_count,1)
        with patch('shop.services.sms.urlopen',side_effect=TimeoutError) as send:
            self.assertEqual(TwilioProvider().send('+919876543210','123456'),'unknown')
            self.assertEqual(send.call_count,1)

    def test_checkout_optional_email_and_separate_recipient_validation(self):
        self.assertFalse(CheckoutForm().fields['email'].required)
        from shop.test_checkout import CHECKOUT_DATA
        data=dict(CHECKOUT_DATA,email='',phone='9876543210')
        form=CheckoutForm(data);self.assertTrue(form.is_valid(),form.errors)
        self.assertEqual(form.cleaned_data['phone'],'+919876543210')
        data['phone']='invalid';self.assertFalse(CheckoutForm(data).is_valid())

    def test_customer_email_not_queued_without_address(self):
        from shop.services.order_tracking import record_event
        order=Order.objects.create(email='',subtotal=0,total=0)
        record_event(order,'confirmed')
        self.assertFalse(OrderNotification.objects.filter(event__order=order,audience='customer').exists())

    def test_csrf_protection_all_mutations(self):
        client=Client(enforce_csrf_checks=True)
        for url in ['/register/','/login/','/password-reset/mobile/','/password-reset/mobile/verify/','/password-reset/mobile/new/']:
            self.assertEqual(client.post(url,{}).status_code,403)


@override_settings(SMS_PROVIDER='test_fake',SMS_ENABLED=False)
class RecoveryConcurrencyTests(TransactionTestCase):
    def setUp(self):
        self.user=get_user_model().objects.create_user('race-user',password=PASSWORD)
        MobileIdentity.objects.create(user=self.user,phone='+919876543210')
        self.request=RequestFactory().post('/password-reset/mobile/')
        self.request.session={};self.request.user=AnonymousUser()
        TestOnlyFakeProvider.outbox.clear();TestOnlyFakeProvider.outcome='accepted'
        self.pk=recovery.issue(self.request,'9876543210')
        self.code=TestOnlyFakeProvider.outbox[-1][1]

    def race(self, operation):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        from django.db import close_old_connections,connections,OperationalError
        import time
        barrier=Barrier(2)
        def run():
            close_old_connections();barrier.wait()
            try:
                for _ in range(10):
                    try:return operation()
                    except OperationalError:time.sleep(.025)
                return False
            finally:connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as pool:
            values=list(pool.map(lambda _:run(),range(2)))
        self.assertEqual(sum(values),1,values)

    def test_concurrent_code_redemption_only_once(self):
        self.race(lambda:recovery.verify(self.request,self.pk,self.code))
        self.assertEqual(MobileChallenge.objects.get(pk=self.pk).state,'verified')

    def test_concurrent_reset_grant_consumption_only_once(self):
        self.assertTrue(recovery.verify(self.request,self.pk,self.code))
        self.race(lambda:recovery.finish(self.request,self.pk,NEW_PASSWORD))
        self.user.refresh_from_db();self.assertTrue(self.user.check_password(NEW_PASSWORD))
