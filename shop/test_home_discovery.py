from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from unittest.mock import patch
from .models import Brand, Category, Product, ProductVariant, ProductImage, CatalogReviewEvent, Banner
from .services.homepage import homepage_context
from .services.catalog_approval import digest, snapshot as approval_snapshot


class HomeDiscoveryTests(TestCase):
    def setUp(self):
        self.evidence = patch('shop.services.merchandising.snapshot', return_value={'generated_at': 'test', 'by_product': {}})
        self.evidence.start()
        self.addCleanup(self.evidence.stop)
        self.dog = Category.objects.create(name='Dog', slug='dog')
        self.food = Category.objects.create(name='Dog Food', slug='food-for-dogs', parent=self.dog)
        self.wet = Category.objects.create(name='Wet Food', parent=self.food)
        self.cat = Category.objects.create(name='Cat', slug='cat')
        self.cat_food = Category.objects.create(name='Cat Food', slug='food-for-cats', parent=self.cat)
        self.brand = Brand.objects.create(name='Test brand')
        self.product = Product.objects.create(name='Daily food', category=self.wet, brand=self.brand,
            base_price=100, is_bestseller=True, stock_quantity=10, merchandising_active=True)
        ProductImage.objects.create(product=self.product, source_url='https://example.com/pack.jpg')
        self.pack = ProductVariant.objects.create(product=self.product, name='3 KG', selling_price=90, stock_quantity=10)
        self.approve(self.product)

    def approve(self, product):
        from shop.testing_approval import approve_sale
        approve_sale(product)

    def test_sections_are_database_driven_and_preserve_purchase_controls(self):
        response = self.client.get('/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['top_products'], [self.product])
        self.assertContains(response, 'Featured Products')
        self.assertNotContains(response, 'Top Selling Products')
        self.assertContains(response, 'Healthy Pets. Happier Lives.')
        self.assertContains(response, 'Everyday care for cats.')
        self.assertContains(response, 'Shop essentials')
        self.assertNotContains(response, 'Mealtime favourites')
        self.assertContains(response, 'sv-home-shortcuts')
        self.assertContains(response, 'Shop by brand')
        self.assertContains(response, '3 KG')
        self.assertContains(response, 'data-card-add')
        self.assertContains(response, 'name="quantity" value="1"')
        self.assertNotContains(response, 'data-card-step')

    def test_shop_essentials_only_uses_categories_that_exist(self):
        context = homepage_context()
        self.assertEqual([category.slug for category in context['shop_categories']],
            ['food-for-dogs', 'food-for-cats'])
        self.assertEqual(context['hero_dog_category'], self.dog)
        self.assertEqual(context['hero_cat_category'], self.cat)

    def test_campaign_copy_images_and_destinations_match(self):
        context = homepage_context()
        self.assertEqual([c['url'] for c in context['home_campaigns']],
            [self.dog.get_absolute_url(), self.cat.get_absolute_url(), reverse('shop:category_list')])
        self.assertEqual([c['image'] for c in context['home_campaigns']],
            ['images/Collection-Dog.png', 'images/Collection-Cat.png', 'images/reference-grooming.jpg'])
        self.assertTrue(all(not c['preview'] for c in context['home_campaigns']))
        self.assertEqual(context['home_pet_categories'], [self.dog, self.cat])
        self.dog.is_active = False
        self.dog.save()
        self.assertEqual(homepage_context()['home_campaigns'][0]['url'], reverse('shop:category_list'))

    @override_settings(DEBUG=True, IS_RENDER=False, FEATURED_PREVIEW_ENABLED=True)
    def test_original_three_campaigns_are_explicit_local_artwork_previews(self):
        Banner.objects.create(title='Unverified extra offer', image='banners/extra.jpg', is_active=True)
        response = self.client.get('/')
        campaigns = response.context['home_campaigns']
        self.assertEqual([c['image'] for c in campaigns],
            [f'images/Banner-{i}_jpg.jpg' for i in (1, 2, 3)])
        self.assertContains(response, 'data-campaign-slide', count=3)
        self.assertContains(response, 'Artwork preview only · 20% offer not active')
        self.assertNotContains(response, 'banners/extra.jpg')
        for campaign in campaigns:
            self.assertTrue(campaign['preview'])
            self.assertNotIn('20%', campaign['title'])
            self.assertEqual(self.client.get(campaign['url']).status_code, 200)

    def test_discount_artwork_is_never_published_outside_local_preview(self):
        for settings in (
            dict(DEBUG=False, IS_RENDER=False, FEATURED_PREVIEW_ENABLED=True),
            dict(DEBUG=True, IS_RENDER=True, FEATURED_PREVIEW_ENABLED=True),
            dict(DEBUG=True, IS_RENDER=False, FEATURED_PREVIEW_ENABLED=False),
        ):
            with self.subTest(settings=settings), override_settings(**settings):
                response = self.client.get('/')
                self.assertContains(response, 'data-campaign-slide', count=3)
                self.assertNotContains(response, 'images/Banner-')
                self.assertNotContains(response, '20% offer')

    def test_sections_follow_the_approved_storefront_order(self):
        body = self.client.get('/').content.decode()
        self.assertLess(body.index('data-hero-slider'), body.index('home-pets-title'))
        self.assertLess(body.index('home-pets-title'), body.index('home-shop-title'))
        self.assertLess(body.index('home-shop-title'), body.index('id="best-sellers"'))
        self.assertLess(body.index('id="best-sellers"'), body.index('home-brands-title'))
        self.assertLess(body.index('home-shop-title'), body.index('home-brands-title'))

    def test_homepage_assets_are_scoped_and_shortcuts_have_no_repeated_photos(self):
        response = self.client.get('/')
        self.assertContains(response, 'class="sv-homepage"')
        self.assertNotContains(response, 'css/home.css')
        self.assertContains(response, 'css/home-discovery.css')
        shortcuts = response.content.decode().split('<div class="sv-home-shortcuts">')[1].split('</div>')[0]
        self.assertNotIn('<img', shortcuts)
        self.assertIn(self.food.get_absolute_url(), shortcuts)
        self.assertIn(self.cat_food.get_absolute_url(), shortcuts)
        for url in ('/categories/', '/search/?q=food', '/cart/', '/login/'):
            page = self.client.get(url)
            self.assertNotContains(page, 'class="sv-homepage"')
            self.assertNotContains(page, 'css/home-discovery.css')

    def test_empty_pet_categories_keep_a_working_campaign_destination(self):
        Category.objects.update(is_active=False)
        response = self.client.get('/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'data-campaign-slide', count=3)
        self.assertTrue(all(c['url'] == reverse('shop:category_list') for c in response.context['home_campaigns']))

    def test_homepage_assets_are_versioned_and_hidden_slides_do_not_take_space(self):
        response = self.client.get('/')
        self.assertContains(response, '/static/css/home-discovery.css?v=')
        self.assertContains(response, '/static/css/surya-phase1.css?v=')
        self.assertContains(response, '/static/js/storefront.js?v=')
        self.assertContains(response, 'aria-hidden="true" inert hidden', count=2)
        self.assertNotContains(response, 'home-hero__slide')
        self.assertContains(response, 'sv-home-product-grid')
        self.assertNotContains(response, 'data-product-carousel')

    def test_collection_membership_and_descendants_do_not_duplicate_food_cards(self):
        self.product.collections.add(self.food, self.wet)
        other = Product.objects.create(name='Cat food', category=self.cat_food, base_price=200)
        other.merchandising_active = True
        other.save()
        ProductVariant.objects.create(product=other, name='1 KG', stock_quantity=10)
        ProductImage.objects.create(product=other, source_url='https://example.com/cat.jpg')
        self.approve(other)
        context = homepage_context()
        self.assertEqual(context['home_food_tabs'][0]['products'], [self.product])
        self.assertEqual(context['home_food_tabs'][1]['products'], [other])

    def test_hidden_products_and_family_children_never_become_extra_cards(self):
        Product.objects.create(name='Hidden', category=self.food, base_price=1, is_bestseller=True, is_active=False)
        Product.objects.create(name='Family child', category=self.food, base_price=1, is_bestseller=True, variant_family=self.product)
        self.assertEqual(homepage_context()['top_products'], [self.product])

    def test_inactive_ancestor_hides_food_tab_and_need_link(self):
        self.dog.is_active = False
        self.dog.save()
        context = homepage_context()
        self.assertEqual(context['home_food_tabs'], [])
        self.assertNotIn(self.food, [item['category'] for item in context['home_needs']])

    def test_featured_fallback_is_not_mislabelled_as_best_selling(self):
        self.product.is_bestseller = False
        self.product.is_featured = True
        self.product.save()
        context = homepage_context()
        self.assertEqual(context['home_best_title'], 'Featured Products')
        self.assertEqual(context['top_products'], [self.product])

    def test_brand_counts_ignore_hidden_products_and_linked_children(self):
        Product.objects.create(name='Hidden', category=self.food, brand=self.brand, base_price=1, is_active=False)
        Product.objects.create(name='Child', category=self.food, brand=self.brand, base_price=1, variant_family=self.product)
        brand = list(homepage_context()['home_brands'])[0]
        self.assertEqual(brand.product_count, 1)
        self.assertContains(self.client.get('/'), f'?brand={self.brand.slug}')

    def test_uncategorized_not_promoted_as_pet(self):
        Category.objects.create(name='Uncategorized', slug='uncategorized')
        self.assertNotIn('uncategorized', [c.slug for c in homepage_context()['categories']])

    def test_queries_and_product_counts_stay_bounded(self):
        for number in range(20):
            p = Product.objects.create(name=f'Extra {number}', category=self.food, base_price=100, is_bestseller=True, merchandising_active=True)
            ProductImage.objects.create(product=p, source_url='https://example.com/pack.jpg')
            ProductVariant.objects.create(product=p, name='Pack', stock_quantity=10)
            self.approve(p)
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get('/')
        self.assertEqual(len(response.context['top_products']), 8)
        self.assertEqual(len(response.context['home_food_tabs'][0]['products']), 4)
        self.assertLess(len(queries), 65)

    def test_home_prefers_real_selected_pack_images_without_changing_catalog(self):
        pictured = Product.objects.create(name='Photographed food', category=self.food, base_price=100, is_bestseller=True, merchandising_active=True, merchandising_rank=1)
        ProductImage.objects.create(product=pictured, source_url='https://example.com/actual-product.jpg')
        ProductVariant.objects.create(product=pictured, name='1 KG', stock_quantity=10)
        self.approve(pictured)
        context = homepage_context()
        self.assertEqual(context['top_products'][0], pictured)
        self.assertIn(self.product, context['top_products'])
        self.assertEqual(Product.objects.count(), 2)

    def test_empty_catalog_and_mobile_destinations_are_safe(self):
        CatalogReviewEvent.objects.all().delete()
        Product.objects.all().delete()
        response = self.client.get('/')
        self.assertNotContains(response, 'id="best-sellers"')
        self.assertContains(response, 'aria-label="Mobile navigation"')
        self.assertContains(response, 'data-category-sheet-open')
        for route in ('profile', 'wishlist'):
            self.assertEqual(self.client.get(reverse(f'shop:{route}')).status_code, 302)
