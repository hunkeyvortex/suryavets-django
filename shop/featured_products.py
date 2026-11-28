"""The owner-selected Featured Products order; contains no approval state."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Selection:
    product_id: str
    name: str
    pack: str
    brand: str
    sku: str = ''


FEATURED_SELECTIONS = (
    Selection('65d6a557-f63f-4f96-b28b-e3400b58adaf', 'KITEKAT ADULT TUNA DRY FOOD (M)', '1KG', 'KITEKAT', "'6561"),
    Selection('5f2167d1-ad4f-47cb-9381-0c4c6049d7de', 'MANKINDS PETSTAR PUPPY CHIC DRY FOOD (S)', '1KG', 'MANKIND', "'6748"),
    Selection('d77b5234-c20b-41ed-a718-6952f83e26e3', 'FURST CAT ADULT TUNA DRY FOOD (S)', '400GM', 'AVANTIPET', "'8222"),
    Selection('fce86555-a585-4a3a-b849-0763e4173dd8', 'KUKU MA-U OCEAN FISH CAT DRY FOOD', '800GM', 'KUKU MA-U', "'8879"),
    Selection('9070a816-db10-410a-8b5b-7a3835dc16ae', 'FRESH COAT SPRAY (S)', '150ML', 'HIMALAYA', "'3308"),
    Selection('5a9b8930-54df-4f72-8c29-1116b410f5c7', 'ROYAL CANIN PERSIAN KITTEN DRY FOOD (S)', '400GM', 'Royal canin', "'4055"),
    Selection('aa73a4ce-fdb5-4ca4-a7a7-62bec81750f9', 'N&D GF CHIC ADU MINI DRY FOOD (S)', '800GM', 'N&D', "'7072"),
    Selection('06ecfa2c-f5ae-4ac2-b4a1-b0a08a1354da', 'PRO-KOLIN ADVANCE PET SYRINGES (S)', '15ML', 'PROTEXIN', "'4940"),
)

FEATURED_PRODUCT_IDS = tuple(selection.product_id for selection in FEATURED_SELECTIONS)
