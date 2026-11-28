from django.shortcuts import render, get_object_or_404, redirect
from django.http import JsonResponse
from django.core.paginator import Paginator
from django.db.models import Q, Count, Sum, F
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.contrib.auth import login
from .services.accounts import CartMergeError, merge_guest_cart
from django.db import transaction
from django.db import IntegrityError, OperationalError
from urllib.parse import urlsplit
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST
from django.views.decorators.cache import never_cache
from .services.checkout import CheckoutError, place_order, review_token
from .services.coupons import CouponError, checkout_totals
from .models import (
    Category, Subcategory, Product, ProductVariant, 
    ProductImage, Banner, Cart, CartItem
)
from .services.cart import cart_items, cart_totals, get_cart
from .forms import AddressForm, CheckoutForm, EmailLoginForm, MobileLoginForm, RegistrationForm
from .services.throttling import allowed
from django.views.decorators.debug import sensitive_post_parameters
from .models import CustomerAddress, Order, OrderItem

def index(request):
    """Home merchandising shares the catalog's prefetched product cards."""
    from .services.homepage import homepage_context
    return render(request, 'home_new.html', homepage_context())

def category_list(request):
    """List all categories"""
    categories = Category.objects.filter(is_active=True).annotate(
        product_count=Count('products', filter=Q(products__is_active=True))
    ).order_by('order', 'name')
    
    context = {
        'categories': categories,
        'total_count': Product.objects.filter(is_active=True).count(),
    }
    return render(request, 'shop_new.html', context)

def category_detail(request, category_slug):
    """Category detail page with products"""
    category = get_object_or_404(Category.objects.annotate(
        product_count=Count('products', filter=Q(products__is_active=True))
    ), slug=category_slug, is_active=True)
    
    categories = Category.objects.filter(is_active=True).annotate(
        product_count=Count('products', filter=Q(products__is_active=True))
    ).order_by('order', 'name')
    
    products = Product.objects.filter(
        category=category,
        is_active=True
    ).select_related('category', 'subcategory').prefetch_related('images', 'variants')
    
    # Apply filters
    min_price = request.GET.get('min_price')
    max_price = request.GET.get('max_price')
    if min_price:
        products = products.filter(base_price__gte=min_price)
    if max_price:
        products = products.filter(base_price__lte=max_price)
    
    # Apply sorting
    sort = request.GET.get('sort')
    if sort == 'price_asc':
        products = products.order_by('base_price')
    elif sort == 'price_desc':
        products = products.order_by('-base_price')
    elif sort == 'name_asc':
        products = products.order_by('name')
    elif sort == 'name_desc':
        products = products.order_by('-name')
    else:
        products = products.order_by('-created_at')
    
    # Add computed properties to products
    for product in products:
        product.price = product.base_price
        product.is_on_sale = product.discount_percentage > 0
        product.discount_percent = product.discount_percentage
        product.stock_quantity = product.variants.first().stock_quantity if product.variants.first() else 0
    
    # Pagination
    paginator = Paginator(products, 12)
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)
    
    context = {
        'category': category,
        'categories': categories,
        'products': page_obj,
        'is_paginated': page_obj.has_other_pages(),
        'page_obj': page_obj,
        'total_count': products.count(),
    }
    return render(request, 'shop_new.html', context)

def subcategory_detail(request, category_slug, subcategory_slug):
    """Subcategory detail page with products"""
    category = get_object_or_404(Category.objects.annotate(
        product_count=Count('products', filter=Q(products__is_active=True))
    ), slug=category_slug, is_active=True)
    
    subcategory = get_object_or_404(Subcategory.objects.annotate(
        product_count=Count('products', filter=Q(products__is_active=True))
    ), slug=subcategory_slug, category=category, is_active=True)
    
    categories = Category.objects.filter(is_active=True).annotate(
        product_count=Count('products', filter=Q(products__is_active=True))
    ).order_by('order', 'name')
    
    products = Product.objects.filter(
        subcategory=subcategory,
        is_active=True
    ).select_related('category', 'subcategory').prefetch_related('images', 'variants')
    
    # Apply filters
    min_price = request.GET.get('min_price')
    max_price = request.GET.get('max_price')
    if min_price:
        products = products.filter(base_price__gte=min_price)
    if max_price:
        products = products.filter(base_price__lte=max_price)
    
    # Apply sorting
    sort = request.GET.get('sort')
    if sort == 'price_asc':
        products = products.order_by('base_price')
    elif sort == 'price_desc':
        products = products.order_by('-base_price')
    elif sort == 'name_asc':
        products = products.order_by('name')
    elif sort == 'name_desc':
        products = products.order_by('-name')
    else:
        products = products.order_by('-created_at')
    
    # Add computed properties to products
    for product in products:
        product.price = product.base_price
        product.is_on_sale = product.discount_percentage > 0
        product.discount_percent = product.discount_percentage
        product.stock_quantity = product.variants.first().stock_quantity if product.variants.first() else 0
    
    # Pagination
    paginator = Paginator(products, 12)
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)
    
    context = {
        'category': category,
        'subcategory': subcategory,
        'categories': categories,
        'products': page_obj,
        'is_paginated': page_obj.has_other_pages(),
        'page_obj': page_obj,
        'total_count': products.count(),
    }
    return render(request, 'shop_new.html', context)

def product_detail(request, product_slug):
    """Product detail page"""
    product = get_object_or_404(
        Product.objects.select_related('category', 'subcategory', 'product_type')
        .prefetch_related('images', 'variants', 'specifications'),
        slug=product_slug,
        is_active=True
    )
    
    # Add computed properties
    product.price = product.base_price
    product.is_on_sale = product.discount_percentage > 0
    product.discount_percent = product.discount_percentage
    product.stock_quantity = product.variants.first().stock_quantity if product.variants.first() else 0
    product.sku = str(product.id)[:8].upper()
    
    # Get related products
    related_products = Product.objects.filter(
        category=product.category,
        is_active=True
    ).exclude(id=product.id).select_related('category').prefetch_related('images')[:4]
    
    # Add computed properties to related products
    for related in related_products:
        related.price = related.base_price
        related.is_on_sale = related.discount_percentage > 0
    
    context = {
        'product': product,
        'related_products': related_products,
    }
    return render(request, 'product_detail_new.html', context)

@never_cache
def cart_detail(request):
    """Display the current cart for an anonymous or authenticated shopper."""
    cart = get_cart(request, create=False)
    from .services.purchasing import cart_issues
    items = cart_items(cart)
    context = {'cart': cart, 'cart_items': items, 'purchase_issues': cart_issues(items), **cart_totals(items)}
    return render(request, 'basket.html', context)

def _cart_return_url(request):
    target = request.POST.get('next', '')
    return target if url_has_allowed_host_and_scheme(target, {request.get_host()}, require_https=request.is_secure()) else reverse('shop:cart')


@require_POST
@transaction.atomic
def add_to_cart(request, product_id):
    """Add a product to a session cart, respecting variant and stock choices."""
    cart = Cart.objects.select_for_update().get(pk=get_cart(request).pk)
    try:
        quantity = int(request.POST.get('quantity', 1))
        if not 1 <= quantity <= 10000:
            raise ValueError
    except (TypeError, ValueError):
        messages.error(request, 'Please enter a quantity between 1 and 10000.')
        return redirect(_cart_return_url(request))
    product = get_object_or_404(Product, id=product_id, is_active=True)
    if product.variant_family_id:
        get_object_or_404(Product, pk=product.variant_family_id, is_active=True)
    variant_id = request.POST.get('variant_id')
    variant = None
    if variant_id:
        if not variant_id.isdecimal():
            messages.error(request, 'Please choose a valid pack.')
            return redirect('shop:product_detail', product_slug=product.slug)
        root_id = product.variant_family_id or product.pk
        variant = get_object_or_404(ProductVariant.objects.select_related('product').filter(
            Q(product_id=root_id) | Q(product__variant_family_id=root_id)), id=variant_id)
        product = variant.product  # Preserve the existing SKU's stock/cart/order ownership.
    else:
        from .services.pack_families import buying_variants
        active_variants = buying_variants(product)
        if len(active_variants) > 1:
            messages.info(request, 'Please choose a pack or variant before adding this product.')
            return redirect('shop:product_detail', product_slug=product.slug)
        variant = active_variants[0] if active_variants else None
        if variant:
            product = variant.product
        if variant is None and product.variants.exists():
            messages.error(request, 'This product has no available packs.')
            return redirect('shop:product_detail', product_slug=product.slug)

    from .services.purchasing import purchase_state, rejected
    state = purchase_state(product, variant, quantity)
    if not state.allowed:
        rejected(state, product, variant, 'add_to_cart')
        messages.error(request, state.message)
        return redirect(_cart_return_url(request))

    item, created = CartItem.objects.get_or_create(
        cart=cart, product=product, product_variant=variant, defaults={'quantity': quantity}
    )
    if not created:
        desired_quantity = item.quantity + quantity
        if not purchase_state(product, variant, desired_quantity).allowed:
            messages.error(request, 'There is not enough stock to add more of this item.')
            return redirect(_cart_return_url(request))
        item.quantity = desired_quantity
        item.save(update_fields=['quantity'])
    messages.success(request, f'{product.name} was added to your cart.')
    from django.conf import settings
    if settings.ANALYTICS_EVENTS_ENABLED:
        request.session['commerce_event'] = {'event': 'add_to_cart', 'item_id': str(product.pk), 'variant_id': variant.pk if variant else None, 'quantity': quantity}
    return redirect('shop:checkout' if request.POST.get('intent') == 'buy_now' else 'shop:cart')

@require_POST
@transaction.atomic
def update_cart_item(request, item_id):
    """CSRF-protected quantity update with an optional authoritative JSON snapshot."""
    cart = get_cart(request, create=False)
    cart = get_object_or_404(Cart.objects.select_for_update(), pk=cart.pk if cart else None)
    item = get_object_or_404(CartItem, id=item_id, cart=cart)
    asynchronous = request.headers.get('X-Requested-With') == 'XMLHttpRequest'
    error = ''
    try:
        quantity = int(request.POST.get('quantity', 1))
        if not (1 if asynchronous else 0) <= quantity <= 10000:
            raise ValueError
    except (TypeError, ValueError):
        error = 'Please enter a quantity between 1 and 10000.' if asynchronous else 'Please enter a quantity between 0 and 10000.'
    if error:
        pass
    elif quantity < 1:
        item.delete()
    else:
        from .services.purchasing import purchase_state, rejected
        state = purchase_state(item.product, item.product_variant, quantity, required_variant=bool(item.product_variant_id))
        if not state.allowed:
            rejected(state, item.product, item.product_variant, 'cart_quantity')
            error = state.message + ' Your previous quantity has been kept.'
        else:
            item.quantity = quantity
            item.save(update_fields=['quantity'])
    if asynchronous:
        from .services.cart import cart_snapshot
        response = JsonResponse({'ok': not error, 'message': error or 'Basket updated.', **cart_snapshot(cart)}, status=400 if error else 200)
        response['Cache-Control'] = 'no-store'
        return response
    if error:
        messages.error(request, error)
    return redirect('shop:cart')

@require_POST
@transaction.atomic
def remove_from_cart(request, item_id):
    """Remove item from cart"""
    cart = get_cart(request, create=False)
    cart = get_object_or_404(Cart.objects.select_for_update(), pk=cart.pk if cart else None)
    cart_item = get_object_or_404(CartItem, id=item_id, cart=cart)
    cart_item.delete()
    return redirect('shop:cart')


@require_POST
@transaction.atomic
def clear_cart(request):
    cart = get_cart(request, create=False)
    if cart:
        cart = Cart.objects.select_for_update().get(pk=cart.pk)
        cart.items.all().delete()
        request.session.pop('checkout_coupon', None)
        messages.success(request, 'Your cart has been cleared.')
    return redirect('shop:cart')

def render_checkout(request, cart, form, items, code='', *, token=None, status=200, coupon_message=''):
    from .services.purchasing import cart_issues
    problems = cart_issues(items)
    if problems:
        for problem in problems:
            messages.error(request, problem)
        return render(request, 'basket.html', {'cart': cart, 'cart_items': items,
            'purchase_issues': problems, **cart_totals(items)})
    coupon_error = ''
    try:
        postal_code = (form.data.get('shipping_postal_code', '') if form.is_bound else form.initial.get('shipping_postal_code', ''))
        pricing = checkout_totals(items, code, postal_code=postal_code)
    except CouponError as error:
        coupon_error = str(error)
        pricing = checkout_totals(items, postal_code=postal_code)
    if request.method == 'POST' and request.POST.get('action') in ('apply_coupon', 'remove_coupon'):
        if pricing['coupon']:
            request.session['checkout_coupon'] = {'cart': str(cart.pk), 'code': pricing['coupon'].code}
        else:
            request.session.pop('checkout_coupon', None)
    delivery = pricing['delivery_quote']
    payment_choices = []
    if delivery.serviceable and delivery.cod_allowed:
        payment_choices.append(('cash_on_delivery', 'Cash on Delivery (COD)'))
    from .services.payments import enabled as online_payments_enabled
    if delivery.serviceable and online_payments_enabled():
        payment_choices.append(('online', 'Online Payment'))
    if list(form.fields['payment_method'].choices) != payment_choices:
        form.fields['payment_method'].choices = payment_choices
        form.fields['payment_method'].widget = form.fields['payment_method'].widget.__class__(choices=payment_choices)
        form.fields['payment_method'].required = bool(payment_choices)
    return render(request, 'checkout_new.html', {'form': form, 'cart_items': items,
        'checkout_token': token if token is not None else review_token(cart, items, pricing=pricing),
        'coupon_error': coupon_error, 'coupon_message': coupon_message,
        'saved_addresses': request.user.addresses.all() if request.user.is_authenticated else [],
        'delivery_ready': delivery.serviceable, 'payment_available': bool(payment_choices), **pricing}, status=status)


@never_cache
def checkout(request):
    """Review and submit an idempotent, stock-checked order."""
    cart = get_cart(request, create=False)
    if not cart:
        return redirect('shop:cart')
    items = list(cart_items(cart))
    if not items and request.method != 'POST':
        return redirect('shop:cart')
    selection = request.session.get('checkout_coupon', {})
    selected_code = selection.get('code', '') if selection.get('cart') == str(cart.pk) else ''
    initial = {'coupon_code': selected_code}
    if request.user.is_authenticated:
        initial['email'] = request.user.email
    address = request.user.addresses.filter(is_default_shipping=True).first() if request.user.is_authenticated else None
    if request.GET.get('address') and request.user.is_authenticated:
        from django.http import Http404
        try: address_id = int(request.GET['address'])
        except (ValueError, TypeError): raise Http404
        address = get_object_or_404(request.user.addresses, pk=address_id)
    if address:
        initial.update({
            'phone': address.phone, 'shipping_name': address.full_name,
            'shipping_address_line_1': address.address_line_1,
            'shipping_address_line_2': address.address_line_2, 'shipping_city': address.city,
            'shipping_state': address.state, 'shipping_postal_code': address.postal_code,
        })
    if request.method == 'POST':
        action = request.POST.get('action', 'place_order')
        if action in ('apply_coupon', 'remove_coupon'):
            # Preserve address inputs without validating an unfinished delivery form.
            initial = request.POST.dict()
            for checkbox in ('billing_same_as_shipping', 'save_address', 'terms'):
                initial[checkbox] = checkbox in request.POST
            code = '' if action == 'remove_coupon' else request.POST.get('coupon_code', '').strip().upper()
            initial['coupon_code'] = code
            form = CheckoutForm(initial=initial, require_terms=False, payment_choices=[])
            message = 'Coupon removed.' if action == 'remove_coupon' else ('Enter a coupon code to apply it.' if not code else '')
            return render_checkout(request, cart, form, items, code, coupon_message=message)
        if action == 'review_delivery':
            form = CheckoutForm(request.POST, require_terms=False, payment_choices=[])
            if form.is_valid():
                pricing = checkout_totals(items, form.cleaned_data.get('coupon_code', ''),
                    postal_code=form.cleaned_data['shipping_postal_code'])
                if not pricing['delivery_quote'].serviceable:
                    form.add_error('shipping_postal_code', pricing['delivery_quote'].message)
                else:
                    choices = [('cash_on_delivery', 'Cash on Delivery (COD)')] if pricing['delivery_quote'].cod_allowed else []
                    from .services.payments import enabled as online_payments_enabled
                    if online_payments_enabled():
                        choices.append(('online', 'Online Payment'))
                    form = CheckoutForm(initial=request.POST.dict(), payment_choices=choices)
            return render_checkout(request, cart, form, items, request.POST.get('coupon_code', ''))
        preliminary = cart_totals(items, request.POST.get('shipping_postal_code', ''))['delivery_quote']
        choices = [('cash_on_delivery', 'Cash on Delivery (COD)')] if preliminary.serviceable and preliminary.cod_allowed else []
        from .services.payments import enabled as online_payments_enabled
        if preliminary.serviceable and online_payments_enabled():
            choices.append(('online', 'Online Payment'))
        form = CheckoutForm(request.POST, payment_choices=choices)
        if form.is_valid():
            try:
                order = place_order(cart, request.user, request.POST.get('checkout_token'), form.cleaned_data)
            except CheckoutError as error:
                form.add_error(None, str(error))
            except OperationalError:
                form.add_error(None, 'Checkout is busy. Please retry in a moment; do not change your cart.')
                return render_checkout(request, cart, form, items, request.POST.get('coupon_code', ''),
                    token=request.POST.get('checkout_token', ''), status=503)
            else:
                request.session.pop('checkout_coupon', None)
                if order.payment_method == 'online' and order.payment_status != 'paid':
                    return redirect('shop:payment', order_id=order.pk)
                return redirect('shop:order_confirmation', order_id=order.pk)
    else:
        preliminary = checkout_totals(items, selected_code, postal_code=initial.get('shipping_postal_code', ''))['delivery_quote']
        choices = [('cash_on_delivery', 'Cash on Delivery (COD)')] if preliminary.serviceable and preliminary.cod_allowed else []
        form = CheckoutForm(initial=initial, require_terms=preliminary.serviceable, payment_choices=choices)
    items = list(cart_items(cart))
    return render_checkout(request, cart, form, items, request.POST.get('coupon_code', '') if request.method == 'POST' else selected_code)


def order_confirmation(request, order_id):
    if request.user.is_authenticated:
        orders = Order.objects.filter(user=request.user)
    else:
        cart = get_cart(request, create=False)
        orders = Order.objects.filter(user__isnull=True, checkout_cart=cart) if cart else Order.objects.none()
    order = get_object_or_404(orders, pk=order_id)
    if order.payment_method == 'online' and order.payment_status == 'pending':
        return redirect('shop:payment', order_id=order.pk)
    response = render(request, 'order_success.html', {'order': order})
    response['Cache-Control'] = 'private, no-store'
    return response

def search(request):
    """Product search"""
    query = request.GET.get('q', '')
    
    if query:
        products = Product.objects.filter(
            Q(name__icontains=query) |
            Q(description__icontains=query) |
            Q(manufacturer__icontains=query),
            is_active=True
        ).select_related('category', 'subcategory').prefetch_related('images', 'variants')
    else:
        products = Product.objects.none()
    
    # Pagination
    paginator = Paginator(products, 12)
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)
    
    context = {
        'query': query,
        'products': page_obj,
        'is_paginated': page_obj.has_other_pages(),
        'page_obj': page_obj,
    }
    return render(request, 'search.html', context)

def account_next(request):
    target = request.POST.get('next') or request.GET.get('next', '')
    if not url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return reverse('shop:profile')
    if urlsplit(target).path in [reverse('shop:login'), reverse('shop:legacy_login'), reverse('shop:register'), reverse('shop:logout')]:
        return reverse('shop:profile')
    return target


@never_cache
@sensitive_post_parameters('password')
def login_view(request, legacy=False):
    target = account_next(request)
    if request.user.is_authenticated:
        return redirect(target)
    form = (EmailLoginForm if legacy else MobileLoginForm)(request, data=request.POST if request.method == 'POST' else None)
    valid = request.method == 'POST' and form.is_valid()
    if request.method == 'POST' and not allowed(request, 'customer-login', limit=15):
        form.add_error(None, 'Too many sign-in attempts. Please try again later.')
        valid = False
    if valid:
        try:
            merge_guest_cart(request, form.get_user())
        except (CartMergeError, OperationalError) as exc:
            form.add_error(None, str(exc) if isinstance(exc, CartMergeError) else 'Your basket is busy. Please try signing in again.')
        else:
            login(request, form.get_user())
            return redirect(target)
    return render(request, 'auth_login.html', {'form': form, 'next': target, 'legacy': legacy})

@never_cache
@sensitive_post_parameters('password1', 'password2')
def register_view(request):
    target = account_next(request)
    if request.user.is_authenticated:
        return redirect(target)
    form = RegistrationForm(request.POST or None)
    valid = request.method == 'POST' and form.is_valid()
    if request.method == 'POST' and not allowed(request, 'customer-register', limit=5):
        form.add_error(None, 'Too many registration attempts. Please try again later.')
        valid = False
    if valid:
        try:
            with transaction.atomic():
                user = form.save()
                merge_guest_cart(request, user)
        except (CartMergeError, OperationalError, IntegrityError) as exc:
            form.add_error(None, str(exc) if isinstance(exc, CartMergeError) else 'Your account could not be created. Try signing in with this email, or contact our team.')
        else:
            login(request, user)
            return redirect(target)
    return render(request, 'auth_register.html', {'form': form, 'next': target})

@login_required
def profile_view(request):
    return render(request, 'profile.html', {'orders': request.user.orders.prefetch_related('items')[:10]})

@login_required
def addresses_view(request):
    form = AddressForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        address = form.save(commit=False)
        address.user = request.user
        if address.is_default_shipping:
            request.user.addresses.update(is_default_shipping=False)
        address.save()
        messages.success(request, 'Address saved.')
        return redirect('shop:addresses')
    return render(request, 'addresses.html', {'form': form, 'addresses': request.user.addresses.all()})

@login_required
def order_detail(request, order_id):
    order = get_object_or_404(request.user.orders.prefetch_related('items'), id=order_id)
    return render(request, 'order_detail.html', {'order': order})

@require_POST
def logout_view(request):
    """Logout view"""
    from django.contrib.auth import logout
    logout(request)
    return redirect('shop:index')

def about(request):
    """About page"""
    return render(request, 'about.html')

def contact(request):
    """Contact page"""
    return render(request, 'contact.html')

def help(request):
    """Help center page"""
    return render(request, 'help.html')

def shipping(request):
    """Shipping policy page"""
    return render(request, 'shipping.html')

def privacy(request):
    """Privacy policy page"""
    return render(request, 'privacy.html')

def terms(request):
    """Terms and conditions page"""
    return render(request, 'terms.html')

def returns(request):
    """Return and refund policy page"""
    return render(request, 'returns.html')

def newsletter_signup(request):
    """Newsletter signup"""
    if request.method == 'POST':
        email = request.POST.get('email')
        # Here you would typically save to a newsletter model
        # For now, just return success
        return JsonResponse({'success': True, 'message': 'Thank you for subscribing!'})
    
    return JsonResponse({'success': False, 'message': 'Invalid request'})
