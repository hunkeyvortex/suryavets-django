"""Explicit disposable delivery policy used only by isolated tests."""

TEST_DELIVERY_POLICY = {
    '400001': {
        'delivery_enabled': True,
        'cod_enabled': True,
        'shipping_fee': '50.00',
        'free_shipping_threshold': '499.00',
    },
    '400002': {
        'delivery_enabled': True,
        'cod_enabled': False,
        'shipping_fee': '75.00',
        'free_shipping_threshold': None,
    },
}
