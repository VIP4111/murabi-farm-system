"""بند إضافي 217 — سعر ومخزون العلف محفوظين بوحدة الصنف (طن/كيس/ربطة)، وحساب
الخلطة بالكيلو: لازم تحويل بالسعر والمخزون والخصم."""
from datetime import date

from app.extensions import db
from app.feed import feed_service as svc
from app.models import Feed, FeedMovement, Task
from app.team import task_service
from factories import make_animal, make_barn, make_feed


def _feed(name, *, unit="كجم", unit_price=1.0, unit_weight_kg=None, available_qty=100,
          protein=14, energy=2700, feed_class="roughage"):
    f = make_feed(name=name, unit_price=unit_price, protein_percent=protein, energy_kcal_per_kg=energy,
                  available_qty=available_qty, feed_class=feed_class)
    f.unit, f.unit_weight_kg = unit, unit_weight_kg
    db.session.commit()
    return f


def _req():
    return svc.daily_requirement(weight_kg=40, state="maintenance")


def test_optimizer_compares_ton_price_per_kg(app):
    ton = _feed("برسيم بالطن", unit="طن", unit_price=900, available_qty=2)  # 0.9 للكيلو
    kg = _feed("برسيم بالكيلو", unit_price=2.0)
    result = svc.optimize_blend(requirement=_req(), feeds=[ton, kg])
    rows = {b["feed"].name: b for b in result["blend"]}
    assert rows["برسيم بالطن"]["percent"] > rows["برسيم بالكيلو"]["percent"]  # الأرخص فعلاً
    assert result["total_daily_cost"] < 2.0 * _req()["daily_dry_matter_kg"]
    assert rows["برسيم بالطن"]["stock_ok"]  # طنّين تكفي


def test_optimizer_skips_bag_with_unknown_weight_and_says_so(app):
    bag = _feed("كيس مجهول", unit="كيس", unit_price=1.0)
    kg = _feed("برسيم", unit_price=2.0)
    result = svc.optimize_blend(requirement=_req(), feeds=[bag, kg])
    assert result["feasible"] is True
    assert [b["feed"].name for b in result["blend"]] == ["برسيم"]
    assert result["skipped_no_unit_weight"] == ["كيس مجهول"]


def test_feeding_task_deducts_tons_not_kilograms(app, owner):
    ton = _feed("برسيم بالطن", unit="طن", unit_price=900, available_qty=2)
    barn = make_barn(barn_no="U-01")
    animal = make_animal(animal_no="U-A1", barn_id=barn.id)
    animal.weight = 40
    task = Task(title="وجبة علف", barn_id=barn.id, assignee_id=owner.id, due_date=date.today())
    db.session.add(task)
    db.session.commit()
    needed_kg = svc.barn_daily_blend(barn_id=barn.id)["blend"][0]["quantity_kg"]

    task_service._distribute_barn_feed(task)

    movement = FeedMovement.query.filter_by(feed_id=ton.id).one()
    assert movement.quantity == round(needed_kg / 1000, 6)
    assert Feed.query.get(ton.id).available_qty == 2 - movement.quantity
    assert svc.movement_kg(movement) == round(needed_kg, 3)


def test_ration_cost_and_stock_use_kilograms(app):
    from app.models import FeedRation, FeedRationItem
    ton = _feed("برسيم بالطن", unit="طن", unit_price=900, available_qty=1)
    ration = FeedRation(name="وصفة")
    ration.items.append(FeedRationItem(feed=ton, percent=100))
    db.session.add(ration)
    db.session.commit()
    assert svc.ration_profile(ration)["cost_per_kg"] == 0.9
    assert svc.recommend_rations(requirement=_req())[0]["stock_ok"] is True
