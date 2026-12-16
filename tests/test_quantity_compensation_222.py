"""بند إضافي 222 — النظام يزيد الكمية اليومية بنفسه لتعويض نقص البروتين/الطاقة
(بدل ما يرفض أو يطلب منك)، ويعطي جدول مفصل."""
from app.extensions import db
from app.feed import feed_service as svc
from factories import make_feed


def _farmer_feeds(price=1.0):
    specs = [("رودس مجفف", 9, 1900, "roughage"), ("شعير مجروش", 11.5, 2988, "concentrate"),
             ("نخالة قمح", 14.5, 2510, "concentrate"), ("كسب فول الصويا", 48, 3155, "concentrate")]
    return [make_feed(name=n, protein_percent=p, energy_kcal_per_kg=e, feed_class=c, unit_price=price)
            for n, p, e, c in specs]


def _post(client, feeds, state, **extra):
    data = {"heads": "10", "weight": "40", "state": state, "mode": extra.pop("mode", "manual"),
            "feed_ids": [str(f.id) for f in feeds]}
    data.update({f"{k}_{feeds[i].id}": v for k, (i, v) in extra.items()})
    return client.post("/feed/my-mix", data=data).data.decode()


def test_fattening_with_rhodes_auto_raises_the_quantity(logged_in_client, app):
    html = _post(logged_in_client, _farmer_feeds(), "fattening")
    assert "زدنا الكمية اليومية" in html
    assert "اقتراحات:" not in html and "خلطتك مرفوضة" not in html
    for column in ("لكل وجبة", "في الشهر", "تكلفة الشهر"):
        assert column in html


def test_lactation_gets_more_kg_per_head_and_covers_energy(app):
    feeds = _farmer_feeds()
    req = svc.daily_requirement(weight_kg=40, state="lactation")
    req["weight_kg"] = 40
    solved = svc.solve_with_quantity(req, lambda f: svc.suggest_mix(
        requirement=req, feeds=feeds, wanted={x.id: 0.25 for x in feeds}, factor=f))
    assert "percents" in solved and solved["factor"] > 1.0
    shares = [(x, solved["percents"][x.id] / 100) for x in feeds if solved["percents"].get(x.id)]
    result = svc.group_mix_result(requirement=req, shares=shares, prices={}, heads=1, factor=solved["factor"])
    assert result["energy_kcal_head"] >= result["need_energy_kcal_head"] * 0.99
    assert result["protein_g_head"] >= result["need_protein_g_head"] * 0.99
    assert result["kg_per_head"] <= 40 * 0.045 + 1e-6  # حد الأمان 4.5% من الوزن


def test_no_increase_when_ratios_alone_are_enough(app):
    feeds = _farmer_feeds()
    req = svc.daily_requirement(weight_kg=40, state="maintenance")
    req["weight_kg"] = 40
    solved = svc.solve_with_quantity(req, lambda f: svc.suggest_mix(
        requirement=req, feeds=feeds, wanted={x.id: 0.25 for x in feeds}, factor=f))
    assert solved["factor"] == 1.0


def test_my_own_ratios_are_accepted_with_more_quantity_instead_of_rejected(logged_in_client, app):
    feeds = _farmer_feeds()
    html = logged_in_client.post("/feed/my-mix", data={
        "heads": "10", "weight": "40", "state": "fattening", "mode": "manual",
        "feed_ids": [str(f.id) for f in feeds],
        f"percent_{feeds[0].id}": "30", f"percent_{feeds[1].id}": "61", f"percent_{feeds[2].id}": "0",
        f"percent_{feeds[3].id}": "9",
    }).data.decode()
    assert "خلطتك مرفوضة" not in html and "زدنا الكمية اليومية" in html


def test_economic_mode_also_raises_quantity(logged_in_client, app):
    feeds = _farmer_feeds(price=1.5)
    html = _post(logged_in_client, feeds, "fattening", mode="economic")
    assert "زدنا الكمية اليومية" in html and "تكلفة الشهر" in html


def test_beyond_safe_limit_still_explains(logged_in_client, app):
    # تبن + شعير: حتى 4.5% من الوزن ما يكفي البروتين → شرح بدل زيادة خطرة
    feeds = [make_feed(name="تبن", protein_percent=3.5, energy_kcal_per_kg=1554, feed_class="roughage"),
             make_feed(name="شعير", protein_percent=11.5, energy_kcal_per_kg=2988, feed_class="concentrate")]
    html = _post(logged_in_client, feeds, "lactation")
    assert "اقتراحات:" in html and "زدنا الكمية اليومية" not in html


def test_factor_is_capped_at_safe_intake(app):
    req = svc.daily_requirement(weight_kg=40, state="lactation")
    req["weight_kg"] = 40
    assert svc.max_quantity_factor(req) <= 1.15
    assert req["daily_dry_matter_kg"] * svc.max_quantity_factor(req) <= 40 * 0.045 + 1e-6


def test_auto_mode_does_not_flood_the_mix_with_soy(app):
    feeds = _farmer_feeds()
    req = svc.daily_requirement(weight_kg=40, state="fattening")
    req["weight_kg"] = 40
    wanted = {x.id: 0.25 for x in feeds}
    solved = svc.solve_with_quantity(req, lambda f: svc.suggest_mix(
        requirement=req, feeds=feeds, wanted=wanted, factor=f, max_protein=req["target_protein_percent"] / f + 1))
    soy = next(x for x in feeds if "الصويا" in x.name)
    assert solved["factor"] > 1.0 and solved["percents"][soy.id] < 15  # مو 25%


def test_economic_mode_picks_cheapest_total_not_smallest_increase(app):
    feeds = _farmer_feeds()
    prices = {feeds[0].id: 1.0, feeds[1].id: 1.0, feeds[2].id: 1.0, feeds[3].id: 4.0}  # الصويا غالية
    req = svc.daily_requirement(weight_kg=40, state="fattening")
    req["weight_kg"] = 40
    solve = lambda f: svc.economic_mix(requirement=req, feeds=feeds, prices=prices, factor=f)
    cost = lambda res: sum(share * prices[x.id] for x, share in res["shares"])
    cheapest = svc.solve_with_quantity(req, solve, cost_per_kg=cost)
    first = svc.solve_with_quantity(req, solve)
    assert cheapest["factor"] * cost(cheapest) <= first["factor"] * cost(first) + 1e-9
