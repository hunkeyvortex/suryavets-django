"""Database-backed, session-bound, single-use SMS recovery and legacy enrolment."""
import secrets
from datetime import timedelta
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac
from django.views.decorators.debug import sensitive_variables
from shop.models import MobileIdentity, MobileChallenge, MobileCooldown
from .mobile_numbers import normalize_mobile
from .throttling import allowed
from .sms import provider


def keyed(value):
    return salted_hmac('surya.mobile.v1', str(value), algorithm='sha256').hexdigest()


def session_binding(request):
    if 'mobile_binding' not in request.session:
        request.session['mobile_binding'] = secrets.token_urlsafe(32)
    return keyed(request.session['mobile_binding'])


def active_customer(user):
    return bool(user and user.is_active and not user.is_staff and not user.is_superuser and user.has_usable_password())


@sensitive_variables('code')
def issue(request, phone, purpose='reset', user=None):
    phone = normalize_mobile(phone)
    checks = [allowed(request, 'mobile-send-ip', limit=10),
              allowed(request, 'mobile-send-phone', limit=3, identity=phone)]
    if purpose == 'reset':
        identity = MobileIdentity.objects.select_related('user').filter(phone=phone).first()
        user = identity.user if identity else None
    elif purpose != 'enroll':
        return None
    if user:
        checks.append(allowed(request, 'mobile-send-user', limit=3, identity=str(user.pk)))
    if not all(checks):
        return None
    now = timezone.now()
    with transaction.atomic():
        if user:
            user = get_user_model().objects.select_for_update().get(pk=user.pk)
        if not active_customer(user):
            user = None
        if purpose == 'enroll' and (not user or MobileIdentity.objects.filter(user=user).exists() or MobileIdentity.objects.filter(phone=phone).exists()):
            user = None
        key = keyed('cooldown:' + phone)
        MobileCooldown.objects.get_or_create(key=key, defaults={'expires_at': now})
        if not MobileCooldown.objects.filter(key=key, expires_at__lte=now).update(expires_at=now + timedelta(seconds=60)):
            return None
        MobileChallenge.objects.filter(phone=phone).exclude(state='used').update(state='invalid', verifier='')
        challenge = MobileChallenge(user=user, phone=phone, purpose=purpose,
            binding=session_binding(request), expires_at=now + timedelta(minutes=5),
            password_digest=keyed(user.password) if user else '')
        code = f'{secrets.randbelow(1000000):06d}'
        challenge.verifier = keyed(f'{challenge.pk}:{code}')
        challenge.save()
    # Never hold database locks during a provider network operation.
    try:
        outcome = provider().send(phone, code) if user else 'disabled'
    except Exception:
        outcome = 'unknown'
    MobileChallenge.objects.filter(pk=challenge.pk, state='pending').update(
        state='accepted' if outcome == 'accepted' else 'failed')
    return str(challenge.pk)


def locked_challenge(request, challenge_id):
    try:
        record = MobileChallenge.objects.filter(pk=challenge_id).first()
    except (ValueError, TypeError, ValidationError):
        return None, None
    if not record or not record.user_id or not constant_time_compare(record.binding, session_binding(request)):
        return None, None
    user = get_user_model().objects.select_for_update().get(pk=record.user_id)
    record = MobileChallenge.objects.select_for_update().get(pk=record.pk)
    if not active_customer(user) or not constant_time_compare(record.password_digest, keyed(user.password)):
        return None, None
    if record.purpose == 'reset' and not MobileIdentity.objects.filter(user=user, phone=record.phone).exists():
        return None, None
    if record.purpose == 'enroll' and (not request.user.is_authenticated or request.user.pk != user.pk):
        return None, None
    return record, user


@sensitive_variables('code')
def verify(request, challenge_id, code):
    if not allowed(request, 'mobile-verify-ip', limit=30):
        return False
    with transaction.atomic():
        record, user = locked_challenge(request, challenge_id)
        if not record or record.state != 'accepted' or record.expires_at <= timezone.now() or record.attempts >= 5:
            return False
        changed = MobileChallenge.objects.filter(pk=record.pk, state='accepted', attempts__lt=5).update(attempts=F('attempts') + 1)
        if not changed:
            return False
        if not constant_time_compare(record.verifier, keyed(f'{record.pk}:{code}')):
            return False
        return bool(MobileChallenge.objects.filter(pk=record.pk, state='accepted').update(
            state='verified', verifier='', grant_expires_at=timezone.now() + timedelta(minutes=5)))


@transaction.atomic
def authorized_user(request, challenge_id):
    record, user = locked_challenge(request, challenge_id)
    if not record or record.state != 'verified' or not record.grant_expires_at or record.grant_expires_at <= timezone.now():
        return None
    return user


@sensitive_variables('password')
@transaction.atomic
def finish(request, challenge_id, password=None):
    record, user = locked_challenge(request, challenge_id)
    if not record or record.state != 'verified' or not record.grant_expires_at or record.grant_expires_at <= timezone.now():
        return False
    if record.purpose == 'reset':
        if not password:
            return False
        validate_password(password, user)
    elif record.purpose != 'enroll' or MobileIdentity.objects.filter(user=user).exists():
        return False
    if not MobileChallenge.objects.filter(pk=record.pk, state='verified').update(state='used'):
        return False
    if record.purpose == 'enroll':
        MobileIdentity.objects.create(user=user, phone=record.phone, verified_at=timezone.now())
    else:
        user.set_password(password)
        user.save(update_fields=['password'])
        MobileIdentity.objects.filter(user=user, phone=record.phone).update(verified_at=timezone.now())
    MobileChallenge.objects.filter(user=user).exclude(pk=record.pk).exclude(state='used').update(state='invalid', verifier='')
    return True
