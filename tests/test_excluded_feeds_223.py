"""بند إضافي 223 — سبب استبعاد كل صنف علّمت عليه وما دخل الجدول."""
from app.feed import feed_service as svc
from factories import make_feed


def _f(name, protein, energy, feed_class, price=1.0):
    return make_feed(name=name, protein_percent=protein, energy_kcal_per_kg=energy, feed_class=feed_class, unit_price=price)


def _farmer(alfalfa_price=10.0):
    return [_f("رودس مجفف", 9, 1900, "roughage"), _f("شعير مجروش", 11.5, 2988, "concentrate"),
            _f("نخالة قمح", 14.5, 2510, "concentrate"), _f("كسب فول الصويا", 48, 3155, "concentrate"),
            _f("برسيم مجفف", 17, 2271, "roughage", price=alfalfa_price)]


def _post(client, feeds, **extra):
    data = {"heads": "10", "weight": "40", "state": "fattening", "mode": "economic",
            "feed_ids": [str(f.id) for f in feeds]}
    data.update(extra)
    return client.post("/feed/my-mix", data=data).data.decode()


def test_economic_mode_says_expensive_feed_was_left_out_with_numbers(logged_in_client, app):
    feeds = _farmer(alfalfa_price=10.0)
    html = _post(logged_in_client, feeds)
    assert "أصناف علّمت عليها وما دخلت الجدول" in html
    assert "برسيم مجفف" in html.split("أصناف علّمت عليها")[1]
    assert "أغلى من البدائل" in html and "ترتفع تكلفة كيلو الخلطة من" in html


def test_my_own_percentages_zero_means_not_specified(logged_in_client, app):
    feeds = _farmer()
    data = {f"percent_{f.id}": v for f, v in zip(feeds, ("30", "61", "0", "9", ""))}
    html = _post(logged_in_client, feeds, mode="manual", **data)
    tail = html.split("أصناف علّمت عليها")[1]
    assert "نخالة قمح" in tail and "برسيم مجفف" in tail and "ما حددت له نسبة" in tail


def test_blocker_reason_is_specific(app):
    feeds = [_f("برسيم", 17, 2271, "roughage"), _f("شعير", 11.5, 2988, "concentrate"),
             _f("صويا", 48, 3155, "concentrate"), _f("تبن", 3.5, 1554, "roughage")]
    req = svc.daily_requirement(weight_kg=40, state="fattening")
    req["weight_kg"] = 40
    prices = {f.id: 1.0 for f in feeds}
    solved = svc.economic_mix(requirement=req, feeds=feeds[:3], prices=prices)
    out = svc.explain_exclusions(requirement=req, selected=feeds, shares=solved["shares"], prices=prices, mode="economic")
    straw = next(e for e in out if e["feed"].name == "تبن")
    assert any(w in straw["reason"] for w in ("الطاقة", "البروتين", "أغلى", "الخشن", "ما احتجناه"))
    assert all(e["feed"].name != "برسيم" for e in out if e["feed"].id in {s[0].id for s in solved["shares"]})
