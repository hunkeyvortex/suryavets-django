import re
from django.core.exceptions import ValidationError


def normalize_mobile(value):
    value = str(value or '').strip()
    if not re.fullmatch(r'\+?[0-9 ()-]+', value):
        raise ValidationError('Enter a valid Indian mobile number.')
    digits = re.sub(r'[ ()-]', '', value)
    if re.fullmatch(r'[6-9][0-9]{9}', digits):
        return '+91' + digits
    if re.fullmatch(r'\+91[6-9][0-9]{9}', digits):
        return digits
    raise ValidationError('Enter a ten-digit Indian mobile number or +91 followed by the number.')
