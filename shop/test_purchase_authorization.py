"""Authorization fixtures exist only inside Django's disposable test database."""
from django.test import TestCase, override_settings
from django.contrib.auth.models import AnonymousUser
from django.urls import reverse
from shop.models import Product, ProductVariant, Category, CatalogReviewEvent, Cart, CartItem, Order
from shop.services.catalog_approval import snapshot, digest, verified_approval
from shop.services.purchasing import purchase_state, eligible_variants
from shop.services.checkout import place_order, review_token, CheckoutError
from shop.featured_products import FEATURED_PRODUCT_IDS


def approve_fixture(product):
    from shop.testing_approval import approve_sale
    return approve_sale(product)


class PurchaseAuthorizationTests(TestCase):
    def setUp(self):
        self.category = Category.objects.create(name='Audit fixture')
        self.product = Product.objects.create(name='Audit pack',category=self.category,base_price=100,stock_quantity=10)
        self.variant = ProductVariant.objects.create(product=self.product,name='1 KG',sku='TEST-1',selling_price=90,stock_quantity=10)

    def add(self, **values):
        return self.client.post(reverse('shop:add_to_cart',args=[self.product.pk]),
            {'variant_id':self.variant.pk,'quantity':1,**values})

    def test_missing_approval_denies_http_and_sql(self):
        for intent in ('','buy_now'):
            self.add(intent=intent)
        self.assertFalse(CartItem.objects.exists())
        self.assertFalse(purchase_state(self.product,self.variant).allowed)
        self.assertFalse(eligible_variants(ProductVariant.objects.all()).exists())

    def test_current_approval_allows_and_changes_revoke(self):
        approve_fixture(self.product)
        self.assertTrue(purchase_state(self.product,self.variant).allowed)
        self.assertTrue(eligible_variants(ProductVariant.objects.all()).exists())
        self.add()
        self.assertEqual(CartItem.objects.count(),1)
        ProductVariant.objects.filter(pk=self.variant.pk).update(selling_price=80)
        self.assertFalse(purchase_state(self.product,self.variant).allowed)
        self.assertFalse(eligible_variants(ProductVariant.objects.all()).exists())

    def test_latest_hold_revocation_and_ambiguous_digest_block(self):
        approve_fixture(self.product)
        cached = Product.objects.prefetch_related('catalog_reviews').get(pk=self.product.pk)
        for decision in ('held','revoked','rejected'):
            CatalogReviewEvent.objects.create(product=self.product,decision=decision)
            self.assertFalse(purchase_state(cached,self.variant).allowed)
        approve_fixture(self.product)
        CatalogReviewEvent.objects.filter(product=self.product,decision='approved').update(digest='wrong')
        self.assertIsNone(verified_approval(cached))

    def test_canonical_family_also_requires_current_approval(self):
        root=Product.objects.create(name='Root',category=self.category,base_price=100)
        self.product.variant_family=root; self.product.save()
        approve_fixture(self.product)
        CatalogReviewEvent.objects.filter(product=root).delete()
        self.assertFalse(purchase_state(self.product,self.variant).allowed)
        approve_fixture(root)
        self.assertTrue(purchase_state(self.product,self.variant).allowed)
        CatalogReviewEvent.objects.create(product=root,decision='held')
        self.assertFalse(purchase_state(self.product,self.variant).allowed)

    def test_existing_cart_final_submission_revalidates_without_stock_loss(self):
        approve_fixture(self.product)
        cart=Cart.objects.create()
        item=CartItem.objects.create(cart=cart,product=self.product,product_variant=self.variant,quantity=1)
        token=review_token(cart,[item])
        CatalogReviewEvent.objects.create(product=self.product,decision='held')
        with self.assertRaises(CheckoutError):
            place_order(cart,AnonymousUser(),token,{'payment_method':'cash_on_delivery'})
        self.variant.refresh_from_db()
        self.assertEqual(self.variant.stock_quantity,10)
        self.assertEqual(cart.items.count(),1)
        self.assertFalse(Order.objects.exists())

    def test_existing_http_cart_quantity_and_review_reject_new_hold(self):
        approve_fixture(self.product)
        self.add()
        item=CartItem.objects.get()
        CatalogReviewEvent.objects.create(product=self.product,decision='held')
        response=self.client.post(reverse('shop:update_cart_item',args=[item.pk]),
            {'quantity':2},HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code,400)
        item.refresh_from_db(); self.assertEqual(item.quantity,1)
        self.assertFalse(Order.objects.exists())

    def test_unapproved_detail_has_no_ready_to_buy_price_or_button(self):
        response=self.client.get(reverse('shop:product_detail',args=[self.product.slug]))
        self.assertContains(response,'Currently unavailable')
        self.assertNotContains(response,'Available to add to your cart')

    def test_missing_attestation_and_changed_product_digest_deny(self):
        approve_fixture(self.product)
        CatalogReviewEvent.objects.filter(product=self.product).update(snapshot={'attestations':{'identity':True,'prices':True}})
        self.assertFalse(purchase_state(self.product,self.variant).allowed)
        approve_fixture(self.product)
        Product.objects.filter(pk=self.product.pk).update(catalog_approved_digest='changed')
        self.assertFalse(purchase_state(self.product,self.variant).allowed)

    def test_foreign_variant_never_bypasses_approval(self):
        approve_fixture(self.product)
        other=Product.objects.create(name='Other',category=self.category,base_price=100)
        foreign=ProductVariant.objects.create(product=other,name='2 KG',selling_price=90,stock_quantity=10)
        self.add(variant_id=foreign.pk)
        self.assertFalse(CartItem.objects.exists())

    def test_all_eight_embargoed_in_every_environment_even_with_approval(self):
        for identifier in FEATURED_PRODUCT_IDS:
            p=Product.objects.create(pk=identifier,name='Preview fixture '+identifier,category=self.category,base_price=100)
            v=ProductVariant.objects.create(product=p,name='Exact pack',selling_price=90,stock_quantity=10)
            approve_fixture(p)
            v.refresh_from_db()
            for debug,preview,render in ((True,False,False),(True,True,False),(False,False,True),(False,True,True)):
                with self.subTest(product=identifier,debug=debug,preview=preview,render=render), override_settings(DEBUG=debug,FEATURED_PREVIEW_ENABLED=preview,IS_RENDER=render,SECURE_SSL_REDIRECT=False):
                    self.assertEqual(purchase_state(p,v).code,'development_preview')
                    self.assertFalse(eligible_variants(ProductVariant.objects.filter(pk=v.pk)).exists())
                    self.client.post(reverse('shop:add_to_cart',args=[p.pk]),{'variant_id':v.pk,'quantity':1})
                    self.assertFalse(CartItem.objects.exists())
                    cart=Cart.objects.create()
                    item=CartItem.objects.create(cart=cart,product=p,product_variant=v,quantity=1)
                    token=review_token(cart,[item])
                    with self.assertRaises(CheckoutError):
                        place_order(cart,AnonymousUser(),token,{'payment_method':'cash_on_delivery'})
                    cart.delete()
                    v.refresh_from_db(); self.assertEqual(v.stock_quantity,10)
        self.assertFalse(Order.objects.exists())
