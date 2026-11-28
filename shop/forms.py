from django import forms
from hashlib import sha256
from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth.forms import UserCreationForm

from .models import CustomerAddress, MobileIdentity
from .services.mobile_numbers import normalize_mobile
from .services.delivery import normalize_pin
from django.db import transaction
from .services.payments import enabled as online_payments_enabled


class EmailLoginForm(forms.Form):
    email = forms.EmailField(label='Email address', max_length=254,
        widget=forms.EmailInput(attrs={'autocomplete': 'email', 'placeholder': 'you@example.com', 'autocapitalize': 'none'}))
    password = forms.CharField(strip=False, widget=forms.PasswordInput(
        attrs={'autocomplete': 'current-password', 'placeholder': 'Your password'}))

    def __init__(self, request=None, *args, **kwargs):
        self.request = request
        self.user_cache = None
        super().__init__(*args, **kwargs)

    def clean(self):
        cleaned = super().clean()
        email, password = cleaned.get('email'), cleaned.get('password')
        if email and password:
            users = list(get_user_model().objects.filter(email__iexact=email)[:2])
            # Never pick an arbitrary account if historical emails are duplicated.
            if len(users) == 1:
                self.user_cache = authenticate(self.request, username=users[0].get_username(), password=password)
            else:
                # Match the password-hashing work for nonexistent/ambiguous accounts.
                get_user_model()().set_password(password)
            if self.user_cache is None or self.user_cache.is_staff or self.user_cache.is_superuser:
                self.user_cache = None
                raise forms.ValidationError('The email address or password is incorrect.', code='invalid_login')
        return cleaned

    def get_user(self):
        return self.user_cache


class RegistrationForm(UserCreationForm):
    phone = forms.CharField(label='Mobile Number', max_length=32, widget=forms.TextInput(attrs={'type': 'tel', 'inputmode': 'tel', 'autocomplete': 'tel', 'placeholder': '9876543210'}))
    full_name = forms.CharField(label='Full name (optional)', max_length=150, required=False)
    email = forms.EmailField(label='Email address (optional)', max_length=254, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['email'].widget.attrs.update({'autocomplete': 'email', 'placeholder': 'you@example.com', 'autocapitalize': 'none'})
        self.fields['password1'].widget.attrs.update({'autocomplete': 'new-password', 'placeholder': 'Create a strong password'})
        self.fields['password2'].widget.attrs.update({'autocomplete': 'new-password', 'placeholder': 'Enter your password again'})

    class Meta:
        model = get_user_model()
        fields = ('phone', 'full_name', 'email', 'password1', 'password2')

    def clean_phone(self):
        phone = normalize_mobile(self.cleaned_data['phone'])
        if MobileIdentity.objects.filter(phone=phone).exists():
            raise forms.ValidationError('This mobile number cannot be registered. Try signing in or contact support.')
        self.instance.username = 'mobile_' + sha256(phone.encode()).hexdigest()
        return phone

    def clean_full_name(self):
        value = self.cleaned_data['full_name'].strip()
        self.instance.first_name = value
        return value

    def clean_email(self):
        email = self.cleaned_data['email'].lower()
        if email and get_user_model().objects.filter(email__iexact=email).exists():
            raise forms.ValidationError('An account already uses this email address.')
        # Django's existing User model still requires a unique username internally.
        # A deterministic opaque ID also makes simultaneous same-email signups
        # collide on the database's existing unique constraint, not create twins.
        if email:
            self.instance.username = 'customer_' + sha256(email.encode('utf-8')).hexdigest()
        return email

    @transaction.atomic
    def save(self, commit=True):
        if not commit:
            raise ValueError('Registration must persist user and mobile identity atomically.')
        self.instance.first_name = self.cleaned_data['full_name']
        user = super().save(commit=True)
        MobileIdentity.objects.create(user=user, phone=self.cleaned_data['phone'])
        return user


class MobileLoginForm(EmailLoginForm):
    email = None
    phone = forms.CharField(label='Mobile Number', max_length=32, widget=forms.TextInput(attrs={'type': 'tel', 'inputmode': 'tel', 'autocomplete': 'tel'}))
    field_order = ['phone', 'password']

    def clean(self):
        cleaned = forms.Form.clean(self)
        phone, password = cleaned.get('phone'), cleaned.get('password')
        if phone and password:
            try:
                phone = normalize_mobile(phone)
            except forms.ValidationError:
                phone = ''
            identity = MobileIdentity.objects.select_related('user').filter(phone=phone).first()
            if identity:
                self.user_cache = authenticate(self.request, username=identity.user.username, password=password)
            else:
                get_user_model()().set_password(password)
            if self.user_cache is None or self.user_cache.is_staff or self.user_cache.is_superuser:
                self.user_cache = None
                raise forms.ValidationError('The mobile number or password is incorrect.')
        return cleaned


class PaymentRadioSelect(forms.RadioSelect):
    def create_option(self, name, value, label, selected, index, subindex=None, attrs=None):
        option = super().create_option(name, value, label, selected, index, subindex, attrs)
        if str(value) == 'online' and not online_payments_enabled():
            option['attrs']['disabled'] = True
        return option


class CheckoutForm(forms.Form):
    PAYMENT_CHOICES = (('cash_on_delivery', 'Cash on Delivery (COD)'), ('online', 'Online Payment'))
    email = forms.EmailField(required=False)
    phone = forms.CharField(max_length=20)
    shipping_name = forms.CharField(max_length=150)
    shipping_address_line_1 = forms.CharField(max_length=255)
    shipping_address_line_2 = forms.CharField(max_length=255, required=False)
    shipping_city = forms.CharField(max_length=100)
    shipping_state = forms.CharField(max_length=100)
    shipping_postal_code = forms.CharField(max_length=20)
    billing_same_as_shipping = forms.BooleanField(required=False, initial=True)
    billing_name = forms.CharField(max_length=150, required=False)
    billing_address_line_1 = forms.CharField(max_length=255, required=False)
    billing_address_line_2 = forms.CharField(max_length=255, required=False)
    billing_city = forms.CharField(max_length=100, required=False)
    billing_state = forms.CharField(max_length=100, required=False)
    billing_postal_code = forms.CharField(max_length=20, required=False)
    payment_method = forms.ChoiceField(choices=PAYMENT_CHOICES, initial='cash_on_delivery')
    notes = forms.CharField(widget=forms.Textarea, required=False)
    save_address = forms.BooleanField(required=False)
    terms = forms.BooleanField(required=True)
    coupon_code = forms.CharField(label='Coupon code', max_length=40, required=False,
        widget=forms.TextInput(attrs={'placeholder': 'Enter coupon code', 'autocomplete': 'off', 'autocapitalize': 'characters'}))

    def __init__(self, *args, require_terms=True, payment_choices=None, **kwargs):
        super().__init__(*args, **kwargs)
        for prefix in ('shipping', 'billing'):
            for suffix, label, autocomplete in [
                ('name', 'Full name', 'name'), ('address_line_1', 'Address', 'address-line1'),
                ('address_line_2', 'Apartment, suite, landmark (optional)', 'address-line2'),
                ('city', 'City', 'address-level2'), ('state', 'State', 'address-level1'), ('postal_code', 'PIN code', 'postal-code')]:
                self.fields[f'{prefix}_{suffix}'].label = label
                self.fields[f'{prefix}_{suffix}'].widget.attrs['autocomplete'] = f'{prefix} {autocomplete}'
        self.fields['email'].label = 'Email address'
        self.fields['email'].widget.attrs.update({'autocomplete': 'email', 'placeholder': 'you@example.com'})
        self.fields['phone'].widget.attrs.update({'autocomplete': 'tel', 'inputmode': 'tel', 'placeholder': 'Mobile number'})
        self.fields['notes'].label = 'Delivery notes (optional)'
        self.fields['notes'].widget.attrs.update({'rows': 2, 'placeholder': 'Anything that will help us deliver your order?'})
        choices = list(payment_choices if payment_choices is not None else self.PAYMENT_CHOICES)
        if not online_payments_enabled():
            choices = [choice for choice in choices if choice[0] != 'online']
        self.fields['payment_method'].choices = choices
        self.fields['payment_method'].required = bool(choices)
        self.fields['payment_method'].widget = PaymentRadioSelect(choices=choices)
        self.fields['terms'].required = require_terms
        self.online_enabled = online_payments_enabled()

    def clean_payment_method(self):
        method = self.cleaned_data['payment_method']
        if method == 'online' and not online_payments_enabled():
            raise forms.ValidationError('Online payments are not available yet. Please choose Cash on Delivery.')
        return method

    def clean_phone(self):
        return normalize_mobile(self.cleaned_data['phone'])

    def clean_shipping_postal_code(self):
        return normalize_pin(self.cleaned_data['shipping_postal_code'])

    def clean_billing_postal_code(self):
        value = self.cleaned_data.get('billing_postal_code', '')
        return normalize_pin(value) if value else ''

    def clean_coupon_code(self):
        return self.cleaned_data['coupon_code'].strip().upper()

    def clean(self):
        cleaned_data = super().clean()
        if not cleaned_data.get('billing_same_as_shipping'):
            for field in ('billing_name', 'billing_address_line_1', 'billing_city', 'billing_state', 'billing_postal_code'):
                if not cleaned_data.get(field):
                    self.add_error(field, 'This field is required for a separate billing address.')
        return cleaned_data


class AddressForm(forms.ModelForm):
    def clean_phone(self):
        return normalize_mobile(self.cleaned_data['phone'])

    def clean_postal_code(self):
        return normalize_pin(self.cleaned_data['postal_code'])

    class Meta:
        model = CustomerAddress
        fields = ('label', 'full_name', 'phone', 'address_line_1', 'address_line_2', 'city', 'state', 'postal_code', 'country', 'is_default_shipping')
