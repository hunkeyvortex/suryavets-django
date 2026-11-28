from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from .models import (
    Brand,
    CatalogReviewEvent,
    Category,
    Product,
    ProductImage,
    ProductType,
    ProductVariant,
)


class CatalogModernizationTests(TestCase):
    def setUp(self):
        self.root = Category.objects.create(name='Dog', slug='dog')
        self.category = Category.objects.create(name='Dog Food', slug='food-for-dogs', parent=self.root)
        self.brand = Brand.objects.create(name='Fixture Brand')
        self.kind = ProductType.objects.create(name='Dry Food')

    def product(self, number=0, **fields):
        return Product.objects.create(
            name=f'Complete Food {number}',
            sku=f'FOOD-{number}',
            category=self.category,
            brand=self.brand,
            product_type=self.kind,
            base_price=Decimal('200.00'),
            selling_price=Decimal('180.00'),
            stock_quantity=10,
            **fields,
        )

    def test_listing_prioritizes_first_row_images_and_labels_cards(self):
        for number in range(4):
            product = self.product(number)
            ProductImage.objects.create(
                product=product,
                source_url=f'https://example.com/food-{number}.webp',
                alt_text=f'Complete Food {number} exact pack',
            )
        response = self.client.get(reverse('shop:category_detail', args=[self.category.slug]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'SURYAVETS CATALOGUE')
        self.assertEqual(response.content.count(b'loading="eager"'), 3)
        self.assertEqual(response.content.count(b'fetchpriority="high"'), 3)
        self.assertContains(response, 'loading="lazy"')
        self.assertContains(response, 'View details', count=4)
        self.assertContains(response, 'aria-labelledby="product-card-')

    def test_pagination_has_descriptive_first_previous_next_last_links(self):
        for number in range(14):
            self.product(number)
        first = self.client.get(reverse('shop:category_detail', args=[self.category.slug]))
        self.assertContains(first, 'aria-label="Next page"')
        self.assertContains(first, 'aria-label="Last page"')
        second = self.client.get(reverse('shop:category_detail', args=[self.category.slug]), {'page': 2})
        self.assertContains(second, 'aria-label="First page"')
        self.assertContains(second, 'aria-label="Previous page"')

    def test_detail_uses_verified_identity_neutral_copy_and_initial_gallery_state(self):
        product = self.product(
            description='<strong>Verified feeding information.</strong>',
            short_description='<em>Complete daily food.</em>',
            requires_prescription=True,
        )
        photo = ProductImage.objects.create(
            product=product,
            source_url='https://example.com/exact-pack.webp',
            alt_text='Complete Food exact 1 kg pack',
        )
        ProductVariant.objects.create(
            product=product,
            name='1 kg',
            sku='FOOD-PACK-1',
            selling_price=Decimal('180.00'),
            price_override=Decimal('200.00'),
            stock_quantity=10,
            image=photo,
        )
        response = self.client.get(reverse('shop:product_detail', args=[product.slug]))
        self.assertContains(response, 'class="product-breadcrumb"')
        self.assertContains(response, 'Brand: Fixture Brand')
        self.assertContains(response, 'SKU:')
        self.assertContains(response, 'Veterinary prescription required')
        self.assertContains(response, 'Exact pack')
        self.assertContains(response, 'Server-checked')
        self.assertContains(response, 'Cart review')
        self.assertContains(response, 'Verified feeding information.')
        self.assertNotContains(response, '<strong>Verified feeding information.</strong>')
        self.assertContains(response, 'class="is-active"')
        self.assertNotContains(response, 'Best Price')
        self.assertNotContains(response, 'Customer Reviews')

    def test_held_product_has_clear_unavailable_card_state(self):
        product = self.product()
        CatalogReviewEvent.objects.create(
            product=product,
            decision='held',
            evidence='Fixture hold for explicit unavailable-state coverage.',
        )
        response = self.client.get(reverse('shop:category_detail', args=[self.category.slug]))
        self.assertContains(response, 'sv-card__stock is-unavailable')
        self.assertContains(response, 'Currently unavailable')
        self.assertContains(response, 'View details')
        self.assertNotContains(response, 'awaiting catalog review')

    def test_name_desc_sort_is_supported_and_exposed_in_both_controls(self):
        alpha = self.product(1)
        alpha.name = 'Alpha Food'
        alpha.save(update_fields=['name'])
        zulu = self.product(2)
        zulu.name = 'Zulu Food'
        zulu.save(update_fields=['name'])
        response = self.client.get(reverse('shop:category_list'), {'sort': 'name_desc'})
        self.assertEqual([product.name for product in response.context['products']], ['Zulu Food', 'Alpha Food'])
        self.assertContains(response, 'value="name_desc"', count=2)
        self.assertContains(response, 'Name: Z–A', count=2)
