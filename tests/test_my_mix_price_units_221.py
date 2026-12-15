"""بند إضافي 221 — السعر في "خلطتي" بالكيلو أو بالكيس (مع وزن الكيس)."""
from app.extensions import db
from app.models import Feed
from factories import make_feed


def _feed(name="شعير", unit="كجم", unit_price=None, unit_weight_kg=None):
    f = make_feed(name=name, unit_price=unit_price, protein_percent=11.5, energy_kcal_per_kg=2988, feed_class="concentrate")
    f.unit, f.unit_weight_kg = unit, unit_weight_kg
    db.session.commit()
    return f


def _post(client, feed, **extra):
    data = {"heads": "1", "weight": "40", "state": "maintenance", "mode": "economic", "feed_ids": [str(feed.id)]}
    data.update({f"{k}_{feed.id}": v for k, v in extra.items()})
    return client.post("/feed/my-mix", data=data).data.decode()


def _price(feed):
    return db.session.get(Feed, feed.id).unit_price


def test_bag_price_is_converted_to_price_per_kg(logged_in_client, app):
    f = _feed()
    _post(logged_in_client, f, price="100", unit="bag", bagkg="25")
    assert _price(f) == 4.0  # الصنف بالكيلو: سعر الكيلو 4


def test_wrong_registered_price_can_be_corrected_by_bag(logged_in_client, app):
    f = _feed(unit_price=88)
    _post(logged_in_client, f, price="88", unit="bag", bagkg="25")
    assert _price(f) == 3.52


def test_bag_without_weight_asks_for_it_and_saves_nothing(logged_in_client, app):
    f = _feed()
    html = _post(logged_in_client, f, price="100", unit="bag", bagkg="")
    assert "اكتب كم كيلو بالكيس" in html and _price(f) is None


def test_bag_item_with_unknown_weight_keeps_unit_and_learns_weight(logged_in_client, app):
    f = _feed(unit="كيس")
    _post(logged_in_client, f, price="60", unit="bag", bagkg="20")
    saved = db.session.get(Feed, f.id)
    assert (saved.unit, saved.unit_weight_kg, saved.unit_price) == ("كيس", 20, 60)


def test_kg_price_on_a_bag_item_is_converted_to_bag_price(logged_in_client, app):
    f = _feed(unit="كيس", unit_weight_kg=25)
    _post(logged_in_client, f, price="3", unit="kg")
    assert _price(f) == 75


def test_screen_has_unit_choice_and_change_price_option(logged_in_client, app):
    plain = _feed("بلا سعر")
    priced = _feed("بسعر", unit_price=88)
    html = logged_in_client.get("/feed/my-mix").data.decode()
    assert f'name="unit_{plain.id}"' in html and f'name="bagkg_{plain.id}"' in html
    assert f'name="unit_{priced.id}"' in html and "غيّر السعر" in html
