"""Bounded, database-driven homepage merchandising; no invented sales ranking."""
from django.db.models import Count, Exists, OuterRef, Q
from django.conf import settings
from django.urls import reverse
from urllib.parse import urlencode
from shop.models import Banner, Brand, Product
from shop.catalog_views import _product_queryset
from .navigation import navigation_tree
from .merchandising import curated
from .featured_preview import items as featured_preview_items
from .featured_preview import enabled as development_preview_enabled


PET_ART = {'cat': 'reference-cat.png', 'dog': 'reference-dog.png',
    'farm-animals': 'reference-farm.jpg', 'fish-and-reptiles': 'reference-reptiles.png',
    'vaccination': 'reference-vaccination.jpg', 'pet-grooming': 'reference-grooming.jpg'}
SHOP_CATEGORY_ART = {
    'food-for-dogs': 'reference-dog.png',
    'food-for-cats': 'reference-cat.png',
    'treats-for-dogs': 'reference-dog.png',
    'treats-for-cats': 'reference-cat.png',
    'pet-grooming': 'reference-grooming.jpg',
}
SHOP_CATEGORY_SLUGS = tuple(SHOP_CATEGORY_ART)
NEEDS = (
    ('food-for-dogs', 'Daily nutrition', 'bowl'),
    ('food-for-cats', 'Meals for your cat', 'bowl'),
    ('medicine-for-dogs', 'Veterinary care', 'medical'),
    ('medicine-for-cats', 'Veterinary care', 'medical'),
    ('supplements-for-dogs', 'Everyday support', 'heart'),
    ('pet-grooming', 'Clean & comfortable', 'sparkle'),
)


def _flatten(nodes):
    for node in nodes:
        yield node
        yield from _flatten(node.menu_children)


def _in_category(products, category):
    ids = [node.pk for node in _flatten([category])]
    collection = Product.collections.through.objects.filter(product_id=OuterRef('pk'), category_id__in=ids)
    return products.filter(Q(category_id__in=ids) | Exists(collection))


def _campaigns(by_slug):
    """Original discount artwork is review-only, not an active offer.

    The dated Shopify artwork has no verified current campaign terms. Reuse
    the existing local-only preview gate; DEBUG=False or Render can never
    publish that artwork through this path. No database approval is implied.
    """
    catalogue = reverse('shop:category_list')
    if development_preview_enabled():
        specs = (
            ('Royal Canin nutrition', 'Banner-1_jpg.jpg', 'royal canin'),
            ('VetLife nutrition', 'Banner-2_jpg.jpg', 'vetlife'),
            ('SuryaVets pet care', 'Banner-3_jpg.jpg', ''),
        )
        return [{'title': title, 'image': 'images/' + image,
                 'url': reverse('shop:search') + '?' + urlencode({'q': query}) if query else catalogue,
                 'cta': 'View range', 'preview': True,
                 'alt': f'Archived {title} campaign artwork showing 20% off; offer not verified or active.'}
                for title, image, query in specs]
    # Safe non-promotional content remains available outside local preview.
    return [{'title': title, 'copy': copy, 'image': 'images/' + image,
             'url': by_slug[slug].get_absolute_url() if slug in by_slug else catalogue,
             'cta': 'Shop Now', 'preview': False, 'alt': alt}
            for slug, title, copy, image, alt in (
                ('dog', 'Healthy Pets. Happier Lives.', 'Pet food, healthcare and everyday essentials.', 'Collection-Dog.png', 'A puppy with a chew toy'),
                ('cat', 'Everyday care for cats.', 'Nutrition, treats and care for every stage of life.', 'Collection-Cat.png', 'A cat beside its food bowl'),
                ('pet-grooming', 'Care made simple.', 'Grooming and everyday essentials for happier pets.', 'reference-grooming.jpg', 'Pet grooming and everyday care'),
            )]


def homepage_context():
    roots = navigation_tree()
    by_slug = {node.slug: node for node in _flatten(roots)}
    pets = [node for node in roots if node.slug != 'uncategorized']
    # The customer-facing discovery order is deliberate: the two primary pet
    # collections lead on mobile while the remaining active roots keep their
    # existing navigation order.
    pet_priority = {'dog': 0, 'cat': 1}
    pets.sort(key=lambda node: (pet_priority.get(node.slug, 2), node.order, node.name))
    for category in pets:
        category.reference_image = 'images/' + PET_ART[category.slug] if category.slug in PET_ART else ''
    shop_categories = []
    for slug in SHOP_CATEGORY_SLUGS:
        category = by_slug.get(slug)
        if category:
            category.reference_image = 'images/' + SHOP_CATEGORY_ART[slug]
            shop_categories.append(category)
    # Presentation metadata only: no invented routes or catalog writes.
    shortcut_specs = (
        ('food-for-dogs', 'Dog food', 'bowl'),
        ('food-for-cats', 'Cat food', 'bowl'),
        ('treats-for-dogs', 'Dog treats', 'dog'),
        ('treats-for-cats', 'Cat treats', 'cat'),
        ('pet-grooming', 'Grooming', 'pet-grooming'),
        ('medicine-for-dogs', 'Dog healthcare', 'medical'),
        ('medicine-for-cats', 'Cat healthcare', 'medical'),
        ('supplements-for-dogs', 'Supplements', 'heart'),
    )
    shortcuts = [{'category': by_slug[slug], 'label': label, 'icon': icon}
        for slug, label, icon in shortcut_specs if slug in by_slug]
    campaigns = _campaigns(by_slug)
    products = _product_queryset().order_by('-is_featured', '-created_at', 'pk')
    limit = max(1, min(8, int(getattr(settings, 'HOMEPAGE_MERCHANDISING_LIMIT', 8))))
    best = curated(products.filter(is_bestseller=True), limit, require_image=False)
    # The homepage remains honest about ranking evidence. Curated records can
    # be featured without claiming that imported tags prove sales volume.
    title = 'Featured Products'
    if not best:
        best = curated(products.filter(is_featured=True), limit, require_image=False)
    preview = featured_preview_items()
    if preview:
        # Preview has its own non-purchasable cards and never changes the real
        # approved merchandising result or its database flags.
        title = 'Featured Products'
    food_tabs = []
    for species in ('dog', 'cat'):
        category = by_slug.get(f'food-for-{species}s')
        if category:
            food_tabs.append({'key': species, 'category': category,
                'products': curated(_in_category(products, category), 4)})
    food_tabs = [tab for tab in food_tabs if tab['products']]
    needs = [{'category': by_slug[slug], 'description': description, 'icon': icon}
             for slug, description, icon in NEEDS if slug in by_slug]
    brands = Brand.objects.filter(is_active=True).annotate(product_count=Count('products',
        filter=Q(products__is_active=True, products__variant_family__isnull=True))).filter(
        product_count__gt=0).order_by('-product_count', 'name')[:6]
    return {'categories': pets, 'shop_categories': shop_categories,
        'home_pet_categories': [pet for pet in pets if pet.slug in ('dog', 'cat')],
        'home_shortcuts': shortcuts, 'home_campaigns': campaigns,
        'hero_dog_category': by_slug.get('dog'), 'hero_cat_category': by_slug.get('cat'),
        'banners': Banner.objects.filter(is_active=True).order_by('order', 'pk')[:3],
        'top_products': best, 'home_best_title': title, 'home_food_tabs': food_tabs,
        'featured_preview_products': preview, 'home_needs': needs, 'home_brands': brands}
