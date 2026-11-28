import os
import subprocess
from pathlib import Path
from unittest import skipUnless

from django.contrib.auth import get_user_model
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import override_settings

from .models import Category, Product, ProductImage, ProductVariant
from .testing_approval import approve_sale


ORIGINAL = "media/svm/products/" + "a" * 64
THUMBNAIL = "media/svm/products/thumbnails/" + "b" * 64
CATEGORY = "media/svm/categories/" + "c" * 64


@skipUnless(os.environ.get("SURYA_BROWSER_NODE"), "Set browser runtime for hybrid-media verification.")
@override_settings(
    CLOUDINARY_DELIVERY_CLOUD_NAME="verified-cloud",
    CLOUDINARY_VERIFIED_PUBLIC_IDS=[ORIGINAL, THUMBNAIL, CATEGORY],
)
class HybridMediaBrowserTests(StaticLiveServerTestCase):
    def test_storefront_and_crm_media_paths(self):
        category = Category.objects.create(name="Dog", image=CATEGORY)
        product = Product.objects.create(
            name="Hybrid exact pack fixture",
            category=category,
            base_price=500,
            selling_price=450,
            stock_quantity=10,
        )
        photo = ProductImage.objects.create(
            product=product,
            image=ORIGINAL,
            thumbnail=THUMBNAIL,
            alt_text="Hybrid exact pack fixture",
            is_primary=True,
        )
        ProductVariant.objects.create(
            product=product,
            name="1 KG",
            price_override=500,
            selling_price=450,
            stock_quantity=10,
            image=photo,
        )
        ProductVariant.objects.create(
            product=product,
            name="2 KG",
            price_override=900,
            selling_price=850,
            stock_quantity=10,
            image=photo,
        )
        approve_sale(product)
        get_user_model().objects.create_superuser(
            "hybrid-media-staff",
            "hybrid-staff@example.com",
            "Hybrid-media-fixture-482!",
        )

        result = subprocess.run(
            [
                os.environ["SURYA_BROWSER_NODE"],
                str(Path(__file__).with_name("hybrid_media_browser_test.cjs")),
                self.live_server_url,
                product.slug,
                str(product.pk),
                str(photo.pk),
            ],
            capture_output=True,
            text=True,
            timeout=180,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

