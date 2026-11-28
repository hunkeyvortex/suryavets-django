"""Explicit fixture preparation, only callable in a disposable test database.

Never installed as a signal, middleware, setting bypass or automatic factory.
Callers choose the products whose positive purchase path they intend to test.
Prices, quantities, activity and inventory-tracking policy are not changed.
"""
from django.contrib.auth import get_user_model
from django.db import connection
from shop.models import Product, ProductImage
from shop.services.catalog_approval import decide, review_token


def approve_sale(product):
    db = str(connection.settings_dict['NAME'])
    if 'memory' not in db and not db.startswith('test_'):
        raise RuntimeError('Approval fixtures may only run in a disposable test database.')
    product.refresh_from_db()
    if product.variant_family_id:
        approve_sale(product.variant_family)
    reviewer, _ = get_user_model().objects.get_or_create(username='disposable-catalog-reviewer',
        defaults={'is_staff': True, 'is_superuser': True})
    if not product.sku:
        product.sku = f'TEST-{product.pk}'
        product.save(update_fields=['sku'])
    packs = list(product.variants.filter(is_active=True))
    for pack in packs:
        fields=[]
        if not pack.sku:
            pack.sku=f'TEST-PACK-{pack.pk}'; fields.append('sku')
        if not pack.image_id:
            photo=product.images.first() if len(packs)==1 else None
            pack.image=photo or ProductImage.objects.create(product=product,
                source_url=f'https://example.com/test-pack-{pack.pk}.png')
            fields.append('image')
        if fields:
            pack.save(update_fields=fields)
    if not packs and not product.images.exists():
        ProductImage.objects.create(product=product,source_url=f'https://example.com/test-product-{product.pk}.png')
    event=decide(reviewer,product.pk,review_token(reviewer,product),'approved',
        'Disposable fixture: exact test identity/image, source price and counted stock.',
        identity=True,prices=True,inventory=True)
    product.refresh_from_db()
    return event
