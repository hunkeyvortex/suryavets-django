from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .models import Brand, Category, Product


class MobileJourneyDiscoveryTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.category = Category.objects.create(name='Dogs', image='categories/dog.png')
        cls.brand = Brand.objects.create(name='Trusted Test Brand')
        cls.product = Product.objects.create(
            name='Complete Adult Dog Food',
            sku='TRUSTED-1KG',
            category=cls.category,
            brand=cls.brand,
            base_price=Decimal('499.00'),
            stock_quantity=3,
        )

    def test_category_discovery_uses_real_categories_counts_and_destinations(self):
        response = self.client.get(reverse('shop:category_discovery'))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'catalog/category_discovery.html')
        self.assertContains(response, self.category.name)
        self.assertContains(response, '1 product')
        self.assertContains(response, self.category.get_absolute_url())

    def test_brand_discovery_and_brand_listing_are_functional(self):
        response = self.client.get(reverse('shop:brand_list'))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'catalog/brand_list.html')
        self.assertContains(response, self.brand.name)
        self.assertContains(response, '1 product')
        detail = self.client.get(reverse('shop:brand_detail', args=[self.brand.slug]))
        self.assertContains(detail, self.product.name)
        self.assertEqual(detail.context['brand_page'], self.brand)

    def test_search_uses_header_query_real_count_and_drawer_controls(self):
        response = self.client.get(reverse('shop:search'), {'q': 'Adult Dog'})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="mobile-search"')
        self.assertContains(response, 'value="Adult Dog"')
        self.assertNotContains(response, 'id="results-search-input"')
        self.assertContains(response, '<strong>1</strong> product', html=True)
        self.assertContains(response, 'name="availability"')
        self.assertContains(response, 'name="sort"')

    def test_shared_menu_and_footer_link_to_real_discovery_pages(self):
        response = self.client.get(reverse('shop:index'))
        self.assertContains(response, reverse('shop:category_discovery'))
        self.assertContains(response, reverse('shop:brand_list'))
        self.assertContains(response, 'mobile-navigation__quick')


class MobileJourneyAccountTests(TestCase):
    def test_account_stays_private_and_authenticated_dashboard_uses_mobile_rows(self):
        account_url = reverse('shop:profile')
        response = self.client.get(account_url)
        self.assertRedirects(response, f'{reverse("shop:login")}?next={account_url}')

        user = get_user_model().objects.create_user(
            username='mobile-customer', email='mobile@example.com', password='Safe-test-482!'
        )
        self.client.force_login(user)
        response = self.client.get(account_url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'account-tile__copy')
        self.assertContains(response, 'Account details')
        self.assertContains(response, 'Help &amp; support')
        self.assertIn('private, no-store', response['Cache-Control'])
