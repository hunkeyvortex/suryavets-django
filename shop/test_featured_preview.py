from decimal import Decimal
from types import SimpleNamespace
from django.template.loader import render_to_string

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .featured_products import FEATURED_SELECTIONS
from .models import Brand, CartItem, Category, CatalogReviewEvent, Product, ProductImage, ProductVariant
from .services.featured_preview import enabled, items
from .services.purchasing import purchase_state


class FeaturedPreviewTests(TestCase):
    prices = ('160.00', '759.00', '145.00', '285.00', '230.00', '558.00', '816.00', '1230.00')

    def setUp(self):
        self.products = []
        self.variants = []
        categories = {}
        for selection, price in zip(FEATURED_SELECTIONS, self.prices):
            category_name = 'Pet Grooming' if selection.pack == '150ML' else ('Cat' if selection.brand in {'KITEKAT', 'AVANTIPET', 'KUKU MA-U', 'Royal canin'} else 'Dog')
            category = categories.setdefault(category_name, Category.objects.create(name=category_name) if category_name not in categories else categories[category_name])
            brand, _ = Brand.objects.get_or_create(name=selection.brand)
            product = Product.objects.create(pk=selection.product_id, name=selection.name,
                category=category, brand=brand, base_price=Decimal(price), is_featured=True)
            photo = ProductImage.objects.create(product=product,
                source_url=f'https://example.com/{selection.product_id}.webp', checked_at=timezone.now())
            variant = ProductVariant.objects.create(product=product, name=selection.pack,
                sku=selection.sku, selling_price=Decimal(price), stock_quantity=10, image=photo)
            self.products.append(product)
            self.variants.append(variant)

    @override_settings(DEBUG=True, IS_RENDER=False, FEATURED_PREVIEW_ENABLED=True)
    def test_preview_renders_exact_order_prices_and_non_purchase_cards(self):
        preview = items()
        self.assertEqual([str(item.product.pk) for item in preview], [s.product_id for s in FEATURED_SELECTIONS])
        self.assertEqual([str(item.price) for item in preview], list(self.prices))
        response = self.client.get('/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Featured Products')
        self.assertContains(response, 'Preview — Not Available for Purchase', count=8)
        self.assertContains(response, 'data-featured-preview', count=8)
        self.assertNotContains(response, 'data-card-add')
        body = response.content.decode()
        self.assertLess(body.index('home-pets-title'), body.index('home-shop-title'))
        self.assertLess(body.index('home-shop-title'), body.index('id="featured-products"'))
        self.assertLess(body.index('store-product-card__price'), body.index('sv-preview-card__badge'))
        positions = [body.index(reverse('shop:product_detail', args=[product.slug])) for product in self.products]
        self.assertEqual(positions, sorted(positions))

    @override_settings(DEBUG=True, IS_RENDER=False, FEATURED_PREVIEW_ENABLED=True)
    def test_preview_product_cannot_be_added_through_another_route(self):
        product, variant = self.products[0], self.variants[0]
        state = purchase_state(product, variant)
        self.assertEqual(state.code, 'development_preview')
        self.client.post(reverse('shop:add_to_cart', args=[product.pk]), {
            'variant_id': variant.pk, 'quantity': 1,
        })
        self.assertFalse(CartItem.objects.exists())
        detail = self.client.get(reverse('shop:product_detail', args=[product.slug]))
        self.assertContains(detail, 'Preview only — not available for purchase.')
        self.assertContains(detail, f'https://example.com/{product.pk}.webp')
        self.assertContains(detail, f'₹{variant.selling_price}')
        self.assertContains(detail, 'data-add-to-cart disabled')
        self.assertContains(detail, 'class="buying-now" name="intent" value="buy_now" disabled')
        self.assertFalse(CatalogReviewEvent.objects.exists())
        product.refresh_from_db()
        self.assertFalse(product.merchandising_active)

    @override_settings(DEBUG=True, IS_RENDER=False, FEATURED_PREVIEW_ENABLED=True)
    def test_card_uses_one_disabled_preview_notice_without_duplicate_unavailable_button(self):
        html = render_to_string('includes/featured_preview_card.html', {'item': items()[0]})
        self.assertEqual(html.count('Preview — Not Available for Purchase'), 1)
        self.assertIn('disabled aria-disabled="true">Preview', html)
        self.assertNotIn('>Unavailable</button>', html)
        self.assertNotIn('<form', html)
        self.assertIn('data-preview-photo-missing hidden', html)

    def test_missing_preview_image_has_neutral_fallback_without_substitution(self):
        item = SimpleNamespace(product=self.products[0], pack=self.variants[0],
            price=self.variants[0].current_price, image='', alt='Exact pack')
        html = render_to_string('includes/featured_preview_card.html', {'item': item})
        self.assertIn('data-preview-image hidden', html)
        self.assertIn('data-preview-photo-missing >', html)
        self.assertNotIn('src=""', html)
        self.assertIn('Image unavailable', html)
        self.assertIn('Preview — Not Available for Purchase', html)

    @override_settings(DEBUG=False, IS_RENDER=False, FEATURED_PREVIEW_ENABLED=True)
    def test_preview_cannot_run_when_debug_is_false(self):
        self.assertFalse(enabled())
        response = self.client.get('/')
        self.assertNotContains(response, 'data-featured-preview')

    @override_settings(DEBUG=True, IS_RENDER=True, FEATURED_PREVIEW_ENABLED=True)
    def test_preview_cannot_run_on_render(self):
        self.assertFalse(enabled())
        self.assertEqual(items(), [])
