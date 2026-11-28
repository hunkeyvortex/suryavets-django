from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse

from shop.forms import AddressForm, CheckoutForm
from shop.models import Cart, Category, Order, Product
from shop.services.cart import cart_items
from shop.services.checkout import review_token
from shop.services.delivery import normalize_pin, quote_delivery
from shop.test_purchase_authorization import approve_fixture
from shop.testing_delivery import TEST_DELIVERY_POLICY


CHECKOUT_DATA = {
    'email': '', 'phone': '+91 99999 99999', 'shipping_name': 'Test Buyer',
    'shipping_address_line_1': '1 Test Street', 'shipping_city': 'Mumbai',
    'shipping_state': 'Maharashtra', 'shipping_postal_code': '400001',
    'billing_same_as_shipping': 'on', 'payment_method': 'cash_on_delivery',
    'terms': 'on',
}


class DeliveryPolicyUnitTests(TestCase):
    def test_indian_pin_validation_is_ascii_and_exact(self):
        self.assertEqual(normalize_pin(' 400001 '), '400001')
        for value in ('', '000001', '40001', '4000010', '４００００１', '400A01'):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                normalize_pin(value)

    @override_settings(SURYAVETS_DELIVERY_POLICY={})
    def test_empty_policy_fails_closed(self):
        quote = quote_delivery('400001', Decimal('500'))
        self.assertFalse(quote.serviceable)
        self.assertFalse(quote.cod_allowed)
        self.assertIsNone(quote.shipping)

    @override_settings(SURYAVETS_DELIVERY_POLICY=TEST_DELIVERY_POLICY)
    def test_explicit_fee_threshold_and_cod_rules(self):
        self.assertEqual(quote_delivery('400001', Decimal('498')).shipping, Decimal('50.00'))
        self.assertEqual(quote_delivery('400001', Decimal('499')).shipping, Decimal('0.00'))
        no_cod = quote_delivery('400002', Decimal('1000'))
        self.assertTrue(no_cod.serviceable)
        self.assertFalse(no_cod.cod_allowed)
        self.assertEqual(no_cod.shipping, Decimal('75.00'))

    def test_checkout_and_saved_address_normalize_mobile_and_pin(self):
        form = CheckoutForm(CHECKOUT_DATA, payment_choices=[('cash_on_delivery', 'Cash on Delivery')])
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data['phone'], '+919999999999')
        self.assertEqual(form.cleaned_data['shipping_postal_code'], '400001')
        address = AddressForm(data={
            'label': 'Home', 'full_name': 'Test Buyer', 'phone': '99999 99999',
            'address_line_1': '1 Test Street', 'address_line_2': '', 'city': 'Mumbai',
            'state': 'Maharashtra', 'postal_code': '400001', 'country': 'India',
            'is_default_shipping': 'on',
        })
        self.assertTrue(address.is_valid(), address.errors)
        self.assertEqual(address.cleaned_data['phone'], '+919999999999')

    def test_checkout_rejects_missing_or_malformed_delivery_fields(self):
        cases = [
            ('phone', '', 'phone'), ('phone', 'not-a-number', 'phone'),
            ('phone', '+441234567890', 'phone'),
            ('shipping_postal_code', '040001', 'shipping_postal_code'),
            ('shipping_postal_code', '40001A', 'shipping_postal_code'),
            ('shipping_address_line_1', '   ', 'shipping_address_line_1'),
            ('shipping_city', '   ', 'shipping_city'), ('shipping_state', '   ', 'shipping_state'),
        ]
        for changed, value, expected_error in cases:
            with self.subTest(field=changed, value=value):
                form = CheckoutForm({**CHECKOUT_DATA, changed: value},
                    payment_choices=[('cash_on_delivery', 'Cash on Delivery')])
                self.assertFalse(form.is_valid())
                self.assertIn(expected_error, form.errors)
        optional_email = CheckoutForm(CHECKOUT_DATA,
            payment_choices=[('cash_on_delivery', 'Cash on Delivery')])
        self.assertTrue(optional_email.is_valid(), optional_email.errors)


@override_settings(SURYAVETS_DELIVERY_POLICY=TEST_DELIVERY_POLICY)
class DeliveryCheckoutSafetyTests(TestCase):
    def setUp(self):
        self.product = Product.objects.create(
            name='Delivery test food', category=Category.objects.create(name='Dog'),
            base_price='200', selling_price='180', stock_quantity=5,
        )
        approve_fixture(self.product)
        self.client.post(reverse('shop:add_to_cart', args=[self.product.pk]), {'quantity': 1})
        self.cart = Cart.objects.get()

    def test_unconfigured_pin_cannot_create_order_or_deduct_stock(self):
        data = {**CHECKOUT_DATA, 'shipping_postal_code': '400099', 'action': 'review_delivery'}
        response = self.client.post(reverse('shop:checkout'), data)
        self.assertContains(response, 'Delivery is not currently configured')
        self.assertFalse(Order.objects.exists())
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock_quantity, 5)

    def test_cod_disabled_pin_never_offers_or_accepts_cod(self):
        data = {**CHECKOUT_DATA, 'shipping_postal_code': '400002', 'action': 'review_delivery'}
        response = self.client.post(reverse('shop:checkout'), data)
        self.assertNotContains(response, 'Cash on Delivery (COD)')
        token = response.context['checkout_token']
        response = self.client.post(reverse('shop:checkout'), {
            **data, 'action': 'place_order', 'checkout_token': token,
        })
        self.assertFalse(Order.objects.exists())
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock_quantity, 5)

    def test_delivery_policy_change_after_review_requires_new_review(self):
        response = self.client.post(reverse('shop:checkout'), {**CHECKOUT_DATA, 'action': 'review_delivery'})
        token = response.context['checkout_token']
        changed = {'400001': {**TEST_DELIVERY_POLICY['400001'], 'shipping_fee': '80.00'}}
        with override_settings(SURYAVETS_DELIVERY_POLICY=changed):
            response = self.client.post(reverse('shop:checkout'), {**CHECKOUT_DATA, 'checkout_token': token})
        self.assertContains(response, 'delivery details or coupon changed')
        self.assertFalse(Order.objects.exists())
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock_quantity, 5)

    def test_reviewed_supported_pin_places_order_with_server_shipping(self):
        response = self.client.post(reverse('shop:checkout'), {**CHECKOUT_DATA, 'action': 'review_delivery'})
        response = self.client.post(reverse('shop:checkout'), {
            **CHECKOUT_DATA, 'checkout_token': response.context['checkout_token'],
        })
        self.assertEqual(response.status_code, 302)
        order = Order.objects.get()
        self.assertEqual(order.shipping_cost, Decimal('50.00'))
        self.assertEqual(order.total, Decimal('230.00'))

    def test_clear_cart_is_post_only_and_scoped_to_current_cart(self):
        other = Cart.objects.create()
        other.items.create(product=self.product, quantity=1)
        self.assertEqual(self.client.get(reverse('shop:clear_cart')).status_code, 405)
        self.assertEqual(self.client.post(reverse('shop:clear_cart')).status_code, 302)
        self.assertFalse(self.cart.items.exists())
        self.assertTrue(other.items.exists())
