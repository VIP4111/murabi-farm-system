"""بند إضافي 220 — رسالة "ما تقدر أصنافك..." تشرح النقص بالأرقام وتعطي عدة اقتراحات."""
from app.extensions import db
from app.feed import feed_service as svc
from factories import make_feed


def _f(name, protein, energy, feed_class):
    return make_feed(name=name, protein_percent=protein, energy_kcal_per_kg=energy, feed_class=feed_class)


def _farmer_feeds():
    return [_f("رودس مجفف", 9, 1900, "roughage"), _f("شعير مجروش", 11.5, 2988, "concentrate"),
            _f("نخالة قمح", 14.5, 2510, "concentrate"), _f("كسب فول الصويا", 48, 3155, "concentrate")]


def test_fattening_with_rhodes_explains_numbers_and_gives_several_tips(app):
    feeds = _farmer_feeds()
    req = svc.daily_requirement(weight_kg=40, state="fattening")
    result = svc.suggest_mix(requirement=req, feeds=feeds, wanted={f.id: 0.25 for f in feeds})
    assert "الطاقة ناقصة" in result["reason"] or "تنزل الطاقة" in result["reason"]
    assert "2750" in result["reason"]  # المطلوب مكتوب بالأرقام
    tips = " | ".join(result["tips"])
    assert len(result["tips"]) >= 3
    assert "الذرة" in tips and "برسيم" in tips and "اختر غرض" in tips


def test_protein_short_gives_protein_tips(app):
    feeds = [_f("شعير", 11.5, 2988, "concentrate"), _f("تبن", 3.5, 1554, "roughage")]
    req = svc.daily_requirement(weight_kg=40, state="fattening")
    result = svc.suggest_mix(requirement=req, feeds=feeds, wanted={f.id: 0.5 for f in feeds})
    assert result["reason"].count("البروتين ناقص") == 1
    assert any("الصويا" in t for t in result["tips"])


def test_screen_shows_explanation_and_suggestions(logged_in_client, app):
    # تبن + شعير: حتى بزيادة الكمية البروتين ما يكفي — الشرح والاقتراحات تظهر
    feeds = [_f("تبن", 3.5, 1554, "roughage"), _f("شعير", 11.5, 2988, "concentrate")]
    html = logged_in_client.post("/feed/my-mix", data={
        "heads": "10", "weight": "40", "state": "fattening", "mode": "manual",
        "feed_ids": [str(f.id) for f in feeds],
    }).data.decode()
    assert "اقتراحات:" in html and html.count("<li>") >= 2 and "المطلوب لهذا الغرض" in html


def test_alfalfa_without_soy_is_told_to_add_soy_not_alfalfa(app):
    feeds = [_f("برسيم مجفف", 17, 2271, "roughage"), _f("شعير مجروش", 11.5, 2988, "concentrate"),
             _f("ذرة صفراء", 8.5, 3227, "concentrate"), _f("نخالة قمح", 14.5, 2510, "concentrate")]
    req = svc.daily_requirement(weight_kg=40, state="fattening")
    result = svc.suggest_mix(requirement=req, feeds=feeds, wanted={f.id: 0.25 for f in feeds})
    tips = " | ".join(result["tips"])
    assert "الصويا" in tips            # الناقص بروتين قوي
    assert "ببرسيم" not in tips        # البرسيم موجود أصلاً
