import json
from time import perf_counter
from django.test import TestCase
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from shop.models import Category, Product, ProductVariant, CatalogReviewEvent
from shop.testing_approval import approve_sale
from shop.catalog_views import _product_queryset
from shop.services.purchasing import purchase_state
from shop.services.product_cards import product_card


class ApprovalBatchingTests(TestCase):
    def setUp(self):
        category=Category.objects.create(name='Dog',slug='dog')
        self.products=[]
        for n in range(8):
            p=Product.objects.create(name=f'Batch food {n}',category=category,base_price=100,
                stock_quantity=10,merchandising_active=True,is_featured=True)
            ProductVariant.objects.create(product=p,name='1 KG',selling_price=90,stock_quantity=10)
            approve_sale(p); self.products.append(p)

    def test_measure_six_journeys(self):
        p=self.products[0]; pack=p.variants.get()
        self.client.post(reverse('shop:add_to_cart',args=[p.pk]),{'variant_id':pack.pk})
        results={}
        for name,url in [('listing','/categories/'),('search','/search/?q=Batch'),('home','/'),
                         ('detail',p.get_absolute_url()),('cart','/cart/'),('checkout','/checkout/')]:
            start=perf_counter()
            with CaptureQueriesContext(connection) as queries:
                response=self.client.get(url)
            self.assertEqual(response.status_code,200)
            results[name]={'queries':len(queries),'ms':round((perf_counter()-start)*1000,2)}
        print('APPROVAL_QUERY_MEASUREMENTS '+json.dumps(results,sort_keys=True))

    def test_prefetched_evidence_never_authorizes_after_hold(self):
        p=_product_queryset().get(pk=self.products[0].pk)
        self.assertTrue(product_card(p)['selected']['available'])
        CatalogReviewEvent.objects.create(product=p,decision='held')
        self.assertFalse(purchase_state(p,p.variants.all()[0]).allowed)
        self.client.post(reverse('shop:add_to_cart',args=[p.pk]),{'variant_id':p.variants.all()[0].pk})
        from shop.models import CartItem
        self.assertFalse(CartItem.objects.exists())

    def test_prefetched_evidence_never_authorizes_changed_pack(self):
        p=_product_queryset().get(pk=self.products[0].pk)
        self.assertTrue(product_card(p)['selected']['available'])
        pack=p.variants.all()[0]
        ProductVariant.objects.filter(pk=pack.pk).update(selling_price=80)
        self.assertFalse(purchase_state(p,pack).allowed)

    def test_prefetched_snapshot_matches_authoritative_serialization(self):
        from shop.services.catalog_approval import presentation_snapshot, snapshot
        from shop.models import ProductImage
        ProductImage.objects.create(product=self.products[0],source_url='https://example.com/inactive.png',is_active=False)
        p=_product_queryset().get(pk=self.products[0].pk)
        self.assertEqual(presentation_snapshot(p),snapshot(p))
        self.assertFalse(product_card(p)['selected']['available'])

    def test_final_order_ignores_prior_presentation_approval(self):
        from django.contrib.auth.models import AnonymousUser
        from shop.models import Cart, CartItem, Order, InventoryMovement
        from shop.services.checkout import place_order,review_token,CheckoutError
        p=_product_queryset().get(pk=self.products[0].pk)
        pack=p.variants.all()[0]
        self.assertTrue(product_card(p)['selected']['available'])
        cart=Cart.objects.create()
        item=CartItem.objects.create(cart=cart,product=p,product_variant=pack,quantity=1)
        token=review_token(cart,[item])
        Product.objects.filter(pk=p.pk).update(name='Changed since approval')
        with self.assertRaises(CheckoutError):
            place_order(cart,AnonymousUser(),token,{'payment_method':'cash_on_delivery'})
        pack.refresh_from_db(); self.assertEqual(pack.stock_quantity,10)
        self.assertFalse(Order.objects.exists()); self.assertFalse(InventoryMovement.objects.exists())
