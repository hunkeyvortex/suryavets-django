"""Safely configure the owner-selected homepage products after CRM approval."""

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from shop.models import CRMActivity, Product
from shop.featured_products import FEATURED_SELECTIONS as SELECTIONS, Selection
from shop.services.catalog_approval import issues, verified_approval
from shop.services.merchandising import eligibility
from shop.services.pack_review_snapshot import snapshot


class Command(BaseCommand):
    help = 'Configure the approved eight-product Featured Products section. Dry-run unless --apply is supplied.'

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true')

    @transaction.atomic
    def handle(self, *args, **options):
        evidence = snapshot()
        failures = []
        products = []
        for rank, selection in enumerate(SELECTIONS, 1):
            product = Product.objects.filter(pk=selection.product_id).prefetch_related(
                'images', 'variants', 'family_members__images', 'family_members__variants', 'catalog_reviews'
            ).first()
            reasons = []
            if not product:
                reasons.append('product ID not found')
            else:
                products.append((rank, product))
                if product.name != selection.name:
                    reasons.append(f'name mismatch: {product.name!r}')
                actual_brand = product.brand.name if product.brand else ''
                if actual_brand.casefold() != selection.brand.casefold():
                    reasons.append(f'brand mismatch: expected {selection.brand!r}, found {actual_brand!r}')
                if product.category.slug == 'uncategorized':
                    reasons.append('storefront category is Uncategorized')
                packs = [variant for variant in product.variants.all() if variant.is_active]
                if len(packs) != 1 or packs[0].name != selection.pack:
                    reasons.append(f'exact pack mismatch: expected {selection.pack!r}')
                elif selection.sku and packs[0].sku != selection.sku:
                    reasons.append(f'exact source SKU mismatch: expected {selection.sku!r}, found {packs[0].sku!r}')
                if not verified_approval(product):
                    reasons.append('current CRM identity, price and physical-stock approval is required')
                reasons.extend(issues(product))
                # Evaluate the exact same homepage policy with the intended local
                # selection in memory; no database mutation occurs in dry-run.
                product.merchandising_active = True
                reason = eligibility(product, evidence, require_image=True)
                if reason:
                    reasons.append(reason)
            if reasons:
                failures.append(f'{rank}. {selection.name}: ' + '; '.join(dict.fromkeys(reasons)))
            else:
                self.stdout.write(f'READY {rank}: {product.name} — {selection.pack} — ₹{packs[0].current_price}')

        if failures:
            for failure in failures:
                self.stderr.write('BLOCKED ' + failure)
            if options['apply']:
                raise CommandError('No merchandising changes applied; every selected product must pass validation.')
            self.stdout.write('DRY RUN: no changes. Resolve every blocked item before using --apply.')
            return

        if not options['apply']:
            self.stdout.write('DRY RUN: all eight products are ready; rerun with --apply to configure Featured Products.')
            return

        for rank, product in products:
            Product.objects.filter(pk=product.pk).update(
                merchandising_active=True,
                merchandising_rank=rank,
                is_featured=True,
                is_bestseller=False,
            )
        CRMActivity.objects.create(
            kind='note',
            text='Configured the eight owner-selected, CRM-approved homepage Featured Products in verified rank order. No stock, price, image or approval data changed.',
        )
        self.stdout.write(self.style.SUCCESS('Configured eight approved Featured Products.'))
