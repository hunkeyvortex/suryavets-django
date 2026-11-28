"""Read-only legacy contact audit. Reports IDs, never phone/email values."""
import json
from collections import defaultdict
from django.core.management.base import BaseCommand
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from shop.models import CustomerProfile,CustomerAddress,Order
from shop.services.mobile_numbers import normalize_mobile


class Command(BaseCommand):
    help = 'Read-only legacy phone/email ambiguity report; never claims or merges accounts.'

    def handle(self, *args, **options):
        groups, emails = defaultdict(list), defaultdict(list)
        invalid = []
        for row in CustomerProfile.objects.exclude(phone='').iterator():
            try:
                groups[normalize_mobile(row.phone)].append(row.user_id)
            except ValidationError:
                invalid.append(row.user_id)
        users = get_user_model().objects.filter(is_staff=False, is_superuser=False)
        for pk, email in users.exclude(email='').values_list('pk', 'email').iterator():
            emails[email.strip().lower()].append(pk)
        delivery_users=defaultdict(set)
        invalid_delivery=0
        for rows in [CustomerAddress.objects.values_list('user_id','phone'),Order.objects.filter(user__isnull=False).values_list('user_id','phone')]:
            for user_id,phone in rows.iterator():
                try:
                    delivery_users[normalize_mobile(phone)].add(user_id)
                except ValidationError:
                    invalid_delivery+=1
        self.stdout.write(json.dumps({'customer_count': users.count(),
            'customers_without_email': users.filter(email='').count(),
            'legacy_phone_records': sum(map(len, groups.values())) + len(invalid),
            'invalid_phone_user_ids': invalid,
            'ambiguous_phone_user_ids': [ids for ids in groups.values() if len(ids)>1],
            'ambiguous_email_user_ids': [ids for ids in emails.values() if len(ids)>1],
            'delivery_phone_shared_by_user_ids': [sorted(ids) for ids in delivery_users.values() if len(ids)>1],
            'invalid_delivery_phone_records': invalid_delivery,
            'delivery_note': 'Recipient phones may legitimately be shared. Never import them as login identities.',
            'action': 'No records modified. Historical contacts are not verified identities.'}, indent=2))
