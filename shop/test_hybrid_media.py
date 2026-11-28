import json
from pathlib import Path
from types import SimpleNamespace
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.core.files.storage import FileSystemStorage
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import Category, Product, ProductImage, ProductVariant
from .services.media_urls import cloudinary_url, file_url, source_url
from .services.catalog_approval import issues
from .services.pack_images import pack_photos


ORIGINAL = "media/svm/products/" + "a" * 64
THUMBNAIL = "media/svm/products/thumbnails/" + "b" * 64


@override_settings(
    CLOUDINARY_DELIVERY_CLOUD_NAME="verified-cloud",
    CLOUDINARY_VERIFIED_PUBLIC_IDS=[ORIGINAL, THUMBNAIL],
)
class HybridMediaResolverTests(TestCase):
    def setUp(self):
        self.category = Category.objects.create(name="Dog")
        self.product = Product.objects.create(name="Exact pack", category=self.category, base_price=100)

    def test_local_original_and_thumbnail_keep_storage_urls(self):
        photo = ProductImage.objects.create(
            product=self.product,
            image="products/local.webp",
            thumbnail="products/thumbnails/local.webp",
        )
        self.assertEqual(photo.display_url, "/media/products/local.webp")
        self.assertEqual(photo.thumbnail_url, "/media/products/thumbnails/local.webp")

    def test_verified_cloudinary_original_and_thumbnail_need_no_api(self):
        photo = ProductImage.objects.create(product=self.product, image=ORIGINAL, thumbnail=THUMBNAIL)
        with patch("urllib.request.urlopen") as network:
            self.assertEqual(
                photo.display_url,
                f"https://res.cloudinary.com/verified-cloud/image/upload/v1/{ORIGINAL}",
            )
            self.assertEqual(
                photo.thumbnail_url,
                f"https://res.cloudinary.com/verified-cloud/image/upload/v1/{THUMBNAIL}",
            )
        network.assert_not_called()

    def test_mixed_cloudinary_original_and_local_thumbnail(self):
        photo = ProductImage.objects.create(
            product=self.product,
            image=ORIGINAL,
            thumbnail="products/thumbnails/local.webp",
        )
        self.assertIn(ORIGINAL, photo.display_url)
        self.assertEqual(photo.thumbnail_url, "/media/products/thumbnails/local.webp")

    def test_unapproved_broken_or_unsafe_public_ids_fail_closed(self):
        unapproved = "media/svm/products/" + "c" * 64
        for value in [unapproved, "media/svm/products/../secret", "media/svm/products/not-a-digest"]:
            self.assertEqual(cloudinary_url(value), "")
            self.assertEqual(file_url(SimpleNamespace(name=value, url="/must-not-be-used")), "")

    def test_verified_manifest_file_scales_without_trusting_namespace(self):
        approved = "media/svm/products/" + "d" * 64
        unapproved = "media/svm/products/" + "e" * 64
        with TemporaryDirectory() as folder:
            manifest = Path(folder) / "verified.json"
            manifest.write_text(json.dumps([approved, "invalid", 42]), encoding="utf-8")
            with override_settings(
                CLOUDINARY_DELIVERY_CLOUD_NAME="verified-cloud",
                CLOUDINARY_VERIFIED_PUBLIC_IDS=[],
                CLOUDINARY_VERIFIED_PUBLIC_IDS_FILE=str(manifest),
            ):
                self.assertIn(approved, cloudinary_url(approved))
                self.assertEqual(cloudinary_url(unapproved), "")

    def test_missing_or_malformed_manifest_file_fails_closed(self):
        candidate = "media/svm/products/" + "f" * 64
        with TemporaryDirectory() as folder:
            malformed = Path(folder) / "malformed.json"
            malformed.write_text("not-json", encoding="utf-8")
            for path in (malformed, Path(folder) / "missing.json"):
                with override_settings(
                    CLOUDINARY_DELIVERY_CLOUD_NAME="verified-cloud",
                    CLOUDINARY_VERIFIED_PUBLIC_IDS=[],
                    CLOUDINARY_VERIFIED_PUBLIC_IDS_FILE=str(path),
                ):
                    self.assertEqual(cloudinary_url(candidate), "")

    def test_production_ignores_inline_ids_and_uses_only_manifest(self):
        manifest_id = "media/svm/products/" + "1" * 64
        inline_only_id = "media/svm/products/" + "2" * 64
        with TemporaryDirectory() as folder:
            manifest = Path(folder) / "verified.json"
            manifest.write_text(json.dumps([manifest_id]), encoding="utf-8")
            with override_settings(
                DEBUG=False,
                CLOUDINARY_INLINE_ALLOWLIST_ENABLED=False,
                CLOUDINARY_DELIVERY_CLOUD_NAME="verified-cloud",
                CLOUDINARY_VERIFIED_PUBLIC_IDS=[inline_only_id],
                CLOUDINARY_VERIFIED_PUBLIC_IDS_FILE=str(manifest),
            ):
                self.assertIn(manifest_id, cloudinary_url(manifest_id))
                self.assertEqual(cloudinary_url(inline_only_id), "")

    def test_legacy_local_path_traversal_is_rejected(self):
        for value in ["../secret", "products/../../secret", "/absolute/file", "C:/private/file", "products\\file.webp"]:
            self.assertEqual(file_url(SimpleNamespace(name=value, url="/must-not-be-used")), "")

    def test_source_url_accepts_safe_https_and_rejects_active_or_private_urls(self):
        self.assertEqual(source_url("https://cdn.shopify.com/file.webp?x=1#fragment"), "https://cdn.shopify.com/file.webp?x=1")
        for value in ["http://example.com/file", "data:image/png;base64,AAAA", "https://localhost/file", "https://127.0.0.1/file", "https://user:pass@example.com/file"]:
            self.assertEqual(source_url(value), "")

    def test_missing_failed_and_unapproved_images_preserve_neutral_state(self):
        self.assertEqual(ProductImage(product=self.product).display_url, "")
        self.assertEqual(ProductImage(product=self.product, image=ORIGINAL, check_error="failed").display_url, "")
        unknown = ProductImage(product=self.product, image="media/svm/products/" + "c" * 64)
        self.assertEqual(unknown.display_url, "")

    def test_variant_identity_conflict_is_not_rendered(self):
        other = Product.objects.create(name="Other product", category=self.category, base_price=100)
        foreign_photo = ProductImage.objects.create(product=other, image=ORIGINAL)
        variant = ProductVariant.objects.create(product=self.product, name="1 KG", image=foreign_photo)
        self.assertEqual(pack_photos(variant), [])

    def test_product_level_image_is_not_borrowed_by_multi_variant_product(self):
        ProductImage.objects.create(product=self.product, image=ORIGINAL)
        variant = ProductVariant.objects.create(product=self.product, name="1 KG")
        ProductVariant.objects.create(product=self.product, name="2 KG")
        self.assertEqual(pack_photos(variant), [])

    def test_crm_preview_uses_resolver_and_permissions_remain_required(self):
        photo = ProductImage.objects.create(product=self.product, image=ORIGINAL, thumbnail=THUMBNAIL)
        url = reverse("crm:image_edit", args=[self.product.pk, photo.pk])
        anonymous = self.client.get(url)
        self.assertIn(anonymous.status_code, (302, 403))
        user = get_user_model().objects.create_superuser("media-staff", "staff@example.com", "Fixture-pass-198!")
        self.client.force_login(user)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, f"https://res.cloudinary.com/verified-cloud/image/upload/v1/{THUMBNAIL}")

    def test_local_upload_workflow_remains_compatible(self):
        with TemporaryDirectory() as root:
            photo = ProductImage(product=self.product)
            storage = FileSystemStorage(location=root, base_url="/media/")
            photo.image.storage = storage
            photo.image.save("local-upload.webp", ContentFile(b"fixture"), save=False)
            self.assertTrue(photo.image.name.startswith("products/"))
            self.assertTrue(storage.exists(photo.image.name))

    def test_catalog_review_accepts_only_allowlisted_cloudinary_reference(self):
        photo = ProductImage.objects.create(product=self.product, image=ORIGINAL)
        ProductVariant.objects.create(
            product=self.product,
            name="1 KG",
            sku="fixture-1kg",
            price_override=100,
            selling_price=90,
            stock_quantity=1,
            image=photo,
        )
        self.assertNotIn("the image file could not be verified in storage", " ".join(issues(self.product)))
        photo.image = "media/svm/products/" + "c" * 64
        photo.save(update_fields=["image"])
        self.assertIn("the image file could not be verified in storage", " ".join(issues(self.product)))
