"""بند إضافي 218 — الرودس ضمن مكتبة الأعلاف، بسعر ووزن الربطة."""
from app.extensions import db
from app.feed import feed_service as svc
from app.models import Feed


def _seed(app):
    result = app.test_cli_runner().invoke(args=["seed"])
    assert result.exit_code == 0, result.output


def test_seed_adds_rhodes_as_roughage_priced_per_bale(app):
    _seed(app)
    feed = Feed.query.filter_by(name="رودس مجفف").one()
    assert svc.is_roughage(feed)
    assert (feed.unit, feed.unit_weight_kg, feed.unit_price) == ("ربطة", 14, 15)
    assert round(svc.price_per_kg(feed), 2) == 1.07


def test_reseeding_keeps_the_owner_price(app):
    _seed(app)
    Feed.query.filter_by(name="رودس مجفف").one().unit_price = 18
    db.session.commit()
    _seed(app)
    assert Feed.query.filter_by(name="رودس مجفف").one().unit_price == 18
