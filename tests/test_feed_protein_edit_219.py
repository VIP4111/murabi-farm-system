"""بند إضافي 219 — صاحب الحلال يغيّر نسبة البروتين (مثلاً صويا 48) وتثبت."""
from app.extensions import db
from app.models import Feed


def _seed(app):
    result = app.test_cli_runner().invoke(args=["seed"])
    assert result.exit_code == 0, result.output


def _soy():
    return Feed.query.filter_by(name="كسب فول الصويا").one()


def test_reseeding_keeps_the_owner_protein(app):
    _seed(app)
    _soy().protein_percent = 48
    db.session.commit()
    _seed(app)
    assert _soy().protein_percent == 48


def test_old_soy_name_is_renamed_not_duplicated(app):
    db.session.add(Feed(name="كسب فول الصويا 44%", protein_percent=48, status="active"))
    db.session.commit()
    _seed(app)
    assert Feed.query.filter(Feed.name.like("كسب فول الصويا%")).count() == 1
    assert _soy().protein_percent == 48
    assert _soy().feed_class == "concentrate"  # الفاضي ينعبّى


def _post(client, feed, protein):
    return client.post("/feed/my-mix", data={
        "heads": "1", "weight": "40", "state": "maintenance", "mode": "manual",
        "feed_ids": [str(feed.id)], f"protein_{feed.id}": protein,
    })


def test_mix_screen_saves_and_uses_the_new_protein(logged_in_client, app):
    _seed(app)
    soy_id = _soy().id
    html = logged_in_client.get("/feed/my-mix").data.decode()
    assert f'name="protein_{soy_id}"' in html and 'value="44.0"' in html

    _post(logged_in_client, _soy(), "48")
    assert _soy().protein_percent == 48


def test_blank_protein_leaves_it_and_out_of_range_is_refused(logged_in_client, app):
    _seed(app)
    _post(logged_in_client, _soy(), "")
    assert _soy().protein_percent == 44
    assert "تأكد من الأرقام" in _post(logged_in_client, _soy(), "150").data.decode()
    assert _soy().protein_percent == 44


def test_automatic_ratios_do_not_overshoot_protein(logged_in_client, app):
    import re
    _seed(app)
    _soy().protein_percent = 48
    db.session.commit()
    names = ["برسيم مجفف", "شعير مجروش", "كسب فول الصويا", "نخالة قمح"]
    html = logged_in_client.post("/feed/my-mix", data={
        "heads": "20", "weight": "40", "state": "fattening", "mode": "manual",
        "feed_ids": [str(Feed.query.filter_by(name=n).one().id) for n in names],
    }).data.decode()
    protein = float(re.search(r"البروتين: <b>([0-9.]+)%", html).group(1))
    assert 14 <= protein <= 15
