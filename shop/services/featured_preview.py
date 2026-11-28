"""Read-only localhost preview; never supplies approval or inventory evidence."""
from dataclasses import dataclass

from django.conf import settings

from shop.featured_products import FEATURED_PRODUCT_IDS, FEATURED_SELECTIONS
from shop.models import Product


@dataclass(frozen=True)
class PreviewItem:
    product: Product
    pack: object
    image: str
    alt: str

    @property
    def price(self):
        return self.pack.current_price


def enabled():
    return bool(
        settings.DEBUG
        and not getattr(settings, 'IS_RENDER', False)
        and getattr(settings, 'FEATURED_PREVIEW_ENABLED', False)
    )


def is_preview_product(product):
    """Return True only for one of the explicitly selected preview records."""
    return enabled() and str(product.pk) in FEATURED_PRODUCT_IDS


def items():
    if not enabled():
        return []
    products = Product.objects.filter(
        pk__in=[selection.product_id for selection in FEATURED_SELECTIONS],
        is_active=True,
    ).select_related('brand', 'category').prefetch_related('variants', 'images')
    by_id = {str(product.pk): product for product in products}
    result = []
    for selection in FEATURED_SELECTIONS:
        product = by_id.get(selection.product_id)
        if not product:
            continue
        packs = [pack for pack in product.variants.all()
                 if pack.is_active and pack.name == selection.pack and pack.sku == selection.sku]
        if len(packs) != 1:
            continue
        pack = packs[0]
        photo = pack.image
        if (not photo or not photo.is_active or photo.check_error or not photo.checked_at
                or (not photo.image and not photo.source_url.startswith('https://'))):
            continue
        result.append(PreviewItem(
            product=product,
            pack=pack,
            image=photo.thumbnail_url,
            alt=photo.alt_text or f'{product.name} {pack.name}',
        ))
    return result
