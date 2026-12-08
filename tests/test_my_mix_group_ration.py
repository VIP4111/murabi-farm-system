"""بند إضافي 215 — "خلطتي": عليقة قطيع من الأصناف اللي يعلّم عليها صاحب الحلال،
خلطة اقتصادية أو نسب يحددها هو، بدون إدخال كميات."""
import pytest

from app.extensions import db
from app.feed import feed_service as svc
from app.models import Feed


def _feed(name, feed_class, protein, energy, price=None, unit="كجم"):
    f = Feed(name=name, feed_class=feed_class, protein_percent=protein,
             energy_kcal_per_kg=energy, unit_price=price, unit=unit, status="active")
    db.session.add(f)
    db.session.commit()
    return f


@pytest.fixture()
def feeds(app):
    return {
        "barley": _feed("شعير", "concentrate", 11.5, 2988, price=1.0),
        "alfalfa": _feed("برسيم", "roughage", 17.0, 2271, price=2.0),
        "corn": _feed("ذرة", "concentrate", 8.5, 3227, price=0.8),
    }


def _req(state="late_pregnancy"):
    return svc.daily_requirement(weight_kg=50, state=state)


def test_economic_mix_meets_targets_and_keeps_minimum_roughage(feeds):
    selected = list(feeds.values())
    prices = {f.id: svc.price_per_kg(f) for f in selected}
    solved = svc.economic_mix(requirement=_req(), feeds=selected, prices=prices)
    result = svc.group_mix_result(requirement=_req(), shares=solved["shares"], prices=prices, heads=20)
    assert result["protein_ok"] and result["energy_ok"] and result["roughage_ok"]
    assert result["kg_per_head"] == 1.625
    assert result["kg_total"] == 32.5
    assert sum(r["kg_total"] for r in result["rows"]) == pytest.approx(32.5, abs=0.05)


def test_cheap_grain_never_pushes_roughage_below_minimum(feeds):
    selected = list(feeds.values())
    prices = {feeds["barley"].id: 0.1, feeds["corn"].id: 0.1, feeds["alfalfa"].id: 50.0}
    solved = svc.economic_mix(requirement=_req("maintenance"), feeds=selected, prices=prices)
    roughage = sum(x for f, x in solved["shares"] if svc.is_roughage(f))
    assert roughage >= svc.MIX_MIN_ROUGHAGE - 1e-6


def test_grain_only_selection_is_refused(feeds):
    selected = [feeds["barley"], feeds["corn"]]
    solved = svc.economic_mix(requirement=_req("maintenance"), feeds=selected,
                              prices={f.id: 1.0 for f in selected})
    assert "shares" not in solved
    assert "خشن" in solved["reason"]


def test_lactation_without_protein_source_says_protein_is_short(feeds):
    selected = list(feeds.values())
    solved = svc.economic_mix(requirement=_req("lactation"), feeds=selected,
                              prices={f.id: 1.0 for f in selected})
    assert "البروتين ناقص" in solved["reason"]


def test_ton_and_bag_prices_are_converted_to_per_kg(app):
    assert svc.price_per_kg(_feed("طن", "roughage", 10, 2000, price=1500, unit="طن")) == 1.5
    bag = _feed("كيس", "concentrate", 10, 2000, price=60, unit="كيس")
    assert svc.price_per_kg(bag) is None  # وزن الكيس غير معروف
    bag.unit_weight_kg = 50
    assert svc.price_per_kg(bag) == 1.2


def _post(client, feeds, **extra):
    data = {"heads": "20", "weight": "50", "state": "late_pregnancy", "mode": "economic",
            "feed_ids": [str(f.id) for f in feeds]}
    data.update(extra)
    return client.post("/feed/my-mix", data=data)


def test_screen_shows_per_head_and_herd_totals(logged_in_client, feeds):
    html = _post(logged_in_client, feeds.values()).data.decode()
    assert "الخلطة في اليوم" in html
    assert "1.625" in html and "32.5" in html


def test_typed_price_is_saved_for_item_without_price(logged_in_client, feeds):
    feeds["barley"].unit_price = None
    db.session.commit()
    fid = feeds["barley"].id
    _post(logged_in_client, feeds.values(), **{f"price_{fid}": "1.25"})
    assert Feed.query.get(fid).unit_price == 1.25


def test_typed_price_never_overwrites_a_saved_price(logged_in_client, feeds):
    fid = feeds["barley"].id
    _post(logged_in_client, feeds.values(), **{f"price_{fid}": "9"})
    assert Feed.query.get(fid).unit_price == 1.0


def test_economic_mode_asks_for_missing_price(logged_in_client, feeds):
    feeds["corn"].unit_price = None
    db.session.commit()
    html = _post(logged_in_client, feeds.values()).data.decode()
    assert "اكتب سعر الكيلو لـ: ذرة" in html
    assert "الخلطة في اليوم" not in html


def test_open_price_mode_uses_my_percentages_without_prices(logged_in_client, feeds):
    for f in feeds.values():
        f.unit_price = None
    db.session.commit()
    extra = {"mode": "manual", f"percent_{feeds['barley'].id}": "40",
             f"percent_{feeds['alfalfa'].id}": "40", f"percent_{feeds['corn'].id}": "20"}
    html = _post(logged_in_client, feeds.values(), **extra).data.decode()
    assert "0.65" in html and "13.0" in html and "6.5" in html


def test_open_price_mode_rejects_percentages_not_summing_to_100(logged_in_client, feeds):
    extra = {"mode": "manual", f"percent_{feeds['barley'].id}": "40"}
    html = _post(logged_in_client, feeds.values(), **extra).data.decode()
    assert "مجموع النسب لازم يكون 100" in html


def test_open_price_mode_warns_when_roughage_is_low(logged_in_client, feeds):
    html = _post(logged_in_client, [feeds["barley"], feeds["corn"]], mode="manual").data.decode()
    assert "خطر انتفاخ وحموضة" in html


def test_bad_numbers_and_empty_selection_are_handled(logged_in_client, feeds):
    assert "تأكد من الأرقام" in _post(logged_in_client, feeds.values(), heads="0").data.decode()
    assert "تأكد من الأرقام" in _post(logged_in_client, feeds.values(), weight="nan").data.decode()
    assert "علّم على الأصناف" in _post(logged_in_client, []).data.decode()


def test_fattening_is_its_own_purpose_with_more_feed_than_growth(feeds):
    assert "fattening" in svc.PHYSIOLOGICAL_TARGETS
    growth, fattening = _req("growth"), _req("fattening")
    assert fattening["daily_dry_matter_kg"] > growth["daily_dry_matter_kg"]
    assert fattening["target_energy_kcal_per_kg"] > growth["target_energy_kcal_per_kg"]


def test_fattening_mix_is_solvable_with_a_protein_source(feeds):
    soy = _feed("كسب صويا", "concentrate", 44.0, 3155, price=3.0)
    selected = list(feeds.values()) + [soy]
    prices = {f.id: svc.price_per_kg(f) for f in selected}
    solved = svc.economic_mix(requirement=_req("fattening"), feeds=selected, prices=prices)
    result = svc.group_mix_result(requirement=_req("fattening"), shares=solved["shares"], prices=prices, heads=10)
    assert result["protein_ok"] and result["energy_ok"] and result["roughage_ok"]


def test_screen_offers_fattening_and_names_growth_as_young(logged_in_client, feeds):
    html = logged_in_client.get("/feed/my-mix").data.decode()
    assert 'value="fattening"' in html and "تسمين" in html and "نمو الصغار" in html
