from django import forms
from django.contrib import messages
from django.contrib.auth.forms import SetPasswordForm
from django.core.exceptions import ValidationError
from django.db import IntegrityError, OperationalError
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods
from .services.mobile_numbers import normalize_mobile
from .services import mobile_recovery as recovery
from .services.sms import provider, DisabledProvider
from .services.throttling import allowed
from django.conf import settings
from time import monotonic, sleep


class RequestForm(forms.Form):
    phone = forms.CharField(label='Mobile Number', max_length=32,
        widget=forms.TextInput(attrs={'type': 'tel', 'inputmode': 'tel', 'autocomplete': 'tel'}))

    def clean_phone(self):
        return normalize_mobile(self.cleaned_data['phone'])


class EnrollForm(RequestForm):
    password = forms.CharField(label='Current password', strip=False,
        widget=forms.PasswordInput(attrs={'autocomplete': 'current-password'}))


class CodeForm(forms.Form):
    code = forms.RegexField(r'^[0-9]{6}$', label='Six-digit OTP', max_length=6,
        widget=forms.PasswordInput(attrs={'inputmode': 'numeric', 'autocomplete': 'one-time-code', 'maxlength': '6'}))


def page(request, form, title, intro, button, **extra):
    return render(request, 'auth_recovery.html', dict(form=form, title=title, intro=intro, button=button, **extra))


@never_cache
@require_http_methods(['GET', 'POST'])
@sensitive_post_parameters('password')
def request_code(request, enroll=False):
    started = monotonic()
    if enroll and (not request.user.is_authenticated or request.user.is_staff or request.user.is_superuser):
        return redirect('shop:login')
    form = (EnrollForm if enroll else RequestForm)(request.POST or None)
    intro = ('Confirm your current password and verify a mobile number. This does not change your contact or delivery phone.' if enroll else
             'Enter your registered mobile number. If eligible, a six-digit code will be sent. It expires in five minutes.')
    if isinstance(provider(), DisabledProvider):
        intro = 'SMS recovery is currently unavailable. Existing email customers can use email recovery; otherwise contact support.'
    if request.method == 'POST' and form.is_valid():
        if not allowed(request, 'mobile-request-http', limit=15):
            form.add_error(None, 'Too many requests. Please wait before trying again.')
        elif enroll and not allowed(request, 'mobile-enroll-password', limit=10):
            form.add_error(None, 'Please wait before trying again.')
        elif enroll and not request.user.check_password(form.cleaned_data['password']):
            form.add_error(None, 'Unable to verify these details.')
        elif isinstance(provider(), DisabledProvider):
            form.add_error(None, 'SMS is not enabled. No code was sent. Please use an available recovery route or contact support.')
        else:
            try:
                challenge = recovery.issue(request, form.cleaned_data['phone'], 'enroll' if enroll else 'reset', request.user if enroll else None)
            except (OperationalError, IntegrityError):
                challenge = None
            request.session['mobile_challenge'] = challenge
            request.session['mobile_purpose'] = 'enroll' if enroll else 'reset'
            # Match the normal timing envelope for known/unknown/throttled
            # numbers when the synchronous real gateway is enabled. Its timeout
            # is eight seconds. Never delay test doubles or the disabled UI.
            if settings.SMS_ENABLED and settings.SMS_PROVIDER == 'twilio':
                sleep(max(0, 9 - (monotonic() - started)))
            return redirect('shop:mobile_verify')
    return page(request, form, 'Add your mobile number' if enroll else 'Forgot password?', intro, 'Send OTP')


@never_cache
@require_http_methods(['GET', 'POST'])
@sensitive_post_parameters('code')
def verify_code(request):
    form = CodeForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        try:
            valid = recovery.verify(request, request.session.get('mobile_challenge'), form.cleaned_data['code'])
            if valid and request.session.get('mobile_purpose') == 'enroll':
                valid = recovery.finish(request, request.session.get('mobile_challenge'))
                if valid:
                    request.session.pop('mobile_challenge', None)
                    messages.success(request, 'Your mobile login number has been verified and added.')
                    return redirect('shop:security')
            elif valid:
                request.session.cycle_key()
                return redirect('shop:mobile_new_password')
        except (OperationalError, IntegrityError, ValidationError):
            pass
        form.add_error(None, 'The code is invalid, expired or unavailable. Request a new code after the cooldown.')
    return page(request, form, 'Verify your code', 'If an eligible account and SMS service are available, a code was requested. Five attempts maximum. Resend after at least 60 seconds.', 'Verify OTP', resend=True)


@never_cache
@require_http_methods(['GET', 'POST'])
@sensitive_post_parameters('new_password1', 'new_password2')
def new_password(request):
    challenge = request.session.get('mobile_challenge')
    try:
        user = recovery.authorized_user(request, challenge) if request.session.get('mobile_purpose') == 'reset' else None
    except OperationalError:
        user = None
    if not user:
        return redirect('shop:mobile_reset')
    form = SetPasswordForm(user, request.POST or None)
    if request.method == 'POST' and form.is_valid():
        try:
            saved = recovery.finish(request, challenge, form.cleaned_data['new_password1'])
        except (OperationalError, IntegrityError, ValidationError):
            saved = False
        if saved:
            request.session.flush()
            messages.success(request, 'Password updated. Sign in with your mobile number and new password.')
            return redirect('shop:login')
        form.add_error(None, 'Reset authorization expired or was already used. Please start again.')
    return page(request, form, 'Set a new password', 'Choose a unique password. Your other sessions will need to sign in again.', 'Save new password')
