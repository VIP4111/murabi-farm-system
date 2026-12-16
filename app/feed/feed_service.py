"""
حاسبة العلائق — تقدير احتياج يومي لكل رأس، ومقارنة الوصفات الجاهزة لاقتراح
الأرخص من المخزون الفعلي.

**تنبيه مهم**: الأرقام بدالة `PHYSIOLOGICAL_TARGETS` تقديرات مبسّطة عامة
للمجترات الصغيرة (غنم/ماعز)، مو توصية بيطرية معتمدة لمزرعتك. عدّلها حسب
توصية طبيبك أو مرجع تغذية معتمد قبل ما تعتمد عليها فعلياً بقرارات شراء.
"""
from datetime import date, timedelta
from flask_babel import gettext as _
from flask_babel import lazy_gettext as _l
from app.extensions import db
from app.models import Feed, FeedRation, FeedMovement, FeedBarnPlan


BASE_DMI_PERCENT_OF_BODYWEIGHT = 0.025  # 2.5% من وزن الجسم كنقطة بداية

PHYSIOLOGICAL_TARGETS = {
    # state: (multiplier على الكمية, %بروتين خام مستهدف, طاقة ممثلة مستهدفة كيلوكالوري/كجم)
    "maintenance": (1.00, 10.0, 2200),
    "growth": (1.15, 14.0, 2600),
    # تسمين (بند إضافي 215) — أكل أكثر (حوالي 3.75% من الوزن) وطاقة أعلى من
    # نمو الصغار. أرقام تقديرية عامة، يأكدها الطبيب.
    "fattening": (1.50, 14.0, 2750),
    "late_pregnancy": (1.30, 13.0, 2500),
    "lactation": (1.60, 16.0, 2800),
    # فحل بموسم تقريع فعلي (بند إضافي 218) — بروتين +30% (إنتاج
    # الحيوانات المنوية بروتين-مكثّف)، طاقة +14% بس (تركيز على الجودة
    # مو الكمية، حسب توصيتك الصريحة).
    "breeding_active": (1.18, 13.0, 2500),
}

PURPOSE_TO_STATE = {
    "نمو": "growth",
    "تسمين": "fattening",
    "نفاس": "lactation",
    "حمل_متأخر": "late_pregnancy",
    "صيانة": "maintenance",
}

# بند إصلاح (فحص عميق — طلبك: "افحص جميع النوافذ بعمق") — نفس فجوة
# `medicine_class`/`feed_class` بالضبط: نص عربي خام بدون `_l()`.
STATE_LABELS_AR = {
    "maintenance": _l("عادي (صيانة)"),
    "growth": _l("نمو"),
    "fattening": _l("تسمين"),
    "late_pregnancy": _l("حمل متأخر"),
    "lactation": _l("رضاعة (الأم)"),
    "breeding_active": _l("فحل — موسم تقريع فعلي"),
    "nursing_newborn": _l("مولود على حليب أمه"),
    "creep_feeding": _l("مولود — تغذية تأسيسية (Creep Feed)"),
}


def is_nursing_newborn(animal, *, today: date | None = None) -> bool:
    """مولود لسا على حليب أمه بالكامل، قبل بداية التغذية التأسيسية
    (بند إضافي 235، عدّل بند 218) — يُستثنى من حساب العلف الصلب كلياً.
    العمر الفاصل قابل للتعديل من الإعدادات (`creep_feed_start_age_days`،
    افتراضي 20 يوم)، مو ثابتاً بالكود. من هذا العمر لين
    `weaning_solid_feed_age_days`، يدخل بمرحلة "creep_feeding" بدلاً
    من الاستثناء الكامل — راجع `is_in_creep_feeding_window`."""
    if animal.species != "sheep_goat" or not animal.birth_date:
        return False
    from app.models import FarmSettings
    fs = FarmSettings.get()
    today = today or date.today()
    return (today - animal.birth_date).days < fs.creep_feed_start_age_days


def is_in_creep_feeding_window(animal, *, today: date | None = None) -> bool:
    """مولود بمرحلة التغذية التأسيسية (بند إضافي 235) — بين
    `creep_feed_start_age_days` و`weaning_solid_feed_age_days`. تغذية
    حقيقية بمزارع الأغنام/الماعز تبدأ تدريجياً من عمر مبكر (15-21 يوم)
    بدل انتظار الفطام الكامل — استثناء المولود بالكامل لين يوم الفطام
    كان يعطي عجزاً غير مفسَّر باستهلاك الحظيرة الفعلي."""
    if animal.species != "sheep_goat" or not animal.birth_date:
        return False
    from app.models import FarmSettings
    fs = FarmSettings.get()
    today = today or date.today()
    age = (today - animal.birth_date).days
    return fs.creep_feed_start_age_days <= age < fs.weaning_solid_feed_age_days


def creep_feed_progress_ratio(age_days: int, fs) -> float:
    """نسبة تقدّم التدرّج الخطي (0 عند creep_feed_start_age_days، 1 عند
    weaning_solid_feed_age_days) — بند إضافي 235."""
    span = fs.weaning_solid_feed_age_days - fs.creep_feed_start_age_days
    if span <= 0:
        return 1.0
    ratio = (age_days - fs.creep_feed_start_age_days) / span
    return max(0.0, min(1.0, ratio))


def _is_ram_in_active_service(animal, *, today: date) -> bool:
    """فحل له تقريع مسجَّل خلال نافذة "موسم التقريع الفعلي" (بند إضافي
    218) — النافذة قابلة للتعديل من الإعدادات
    (`ram_breeding_season_window_days`)."""
    from app.models import FarmSettings, Mating
    fs = FarmSettings.get()
    cutoff = today - timedelta(days=fs.ram_breeding_season_window_days)
    return Mating.query.filter(Mating.male_id == animal.id, Mating.date >= cutoff).first() is not None


def infer_physiological_state(animal, *, today: date | None = None) -> str:
    """تخمين الحالة الفسيولوجية من دورة الإنتاج الحالية للحيوان — تقدير
    آلي، يقدر المستخدم يتجاوزه يدوياً بشاشة الحاسبة. وسّعت بند إضافي
    218: مولود صغير يستثنى كلياً، وفحل بخدمة فعلية ياخذ حالة مستقلة
    بدل "عادي" الافتراضية."""
    today = today or date.today()
    if is_nursing_newborn(animal, today=today):
        return "nursing_newborn"
    if is_in_creep_feeding_window(animal, today=today):
        return "creep_feeding"
    if animal.gender == "ذكر" and animal.purpose == "تربية" and _is_ram_in_active_service(animal, today=today):
        return "breeding_active"
    wf = animal.workflow
    if not wf:
        return "maintenance"
    if wf.route == "female_breeding" and wf.current_stage == 6:
        return "late_pregnancy"
    if wf.route == "female_breeding" and wf.current_stage in (7, 8):
        return "lactation"
    if wf.route in ("fattening", "newborn") and wf.current_stage in (8, 9):
        # بند إضافي 216 — مسار التسمين ياخذ أرقام التسمين، والمواليد "نمو"
        return "fattening" if wf.route == "fattening" else "growth"
    return "maintenance"


def daily_requirement(*, weight_kg: float, state: str, age_days: int | None = None) -> dict:
    if state == "nursing_newborn":
        return {
            "state": state, "daily_dry_matter_kg": 0.0,
            "target_protein_percent": 0.0, "target_energy_kcal_per_kg": 0,
        }
    if state == "creep_feeding":
        # بند إضافي 235 — تدرّج خطي بجرامات ثابتة (مو % من الوزن، الرقم
        # المرجعي هنا هدف علف بادئ تأسيسي معتمد بالإعدادات)، بدل معادلة
        # الوزن×2.5% اللي ترجع رقم صغير غير منطقي بهالعمر. القيم
        # الغذائية المستهدفة (بروتين/طاقة) نفس هدف "نمو" — علف بادئ
        # المواليد بروتين-مكثّف بطبيعته.
        from app.models import FarmSettings
        fs = FarmSettings.get()
        ratio = creep_feed_progress_ratio(age_days, fs) if age_days is not None else 0.0
        _, protein_target, energy_target = PHYSIOLOGICAL_TARGETS["growth"]
        dmi_kg = round(fs.creep_feed_target_grams_per_day / 1000 * ratio, 3)
        return {
            "state": state, "daily_dry_matter_kg": dmi_kg,
            "target_protein_percent": protein_target, "target_energy_kcal_per_kg": energy_target,
        }
    multiplier, protein_target, energy_target = PHYSIOLOGICAL_TARGETS.get(state, PHYSIOLOGICAL_TARGETS["maintenance"])
    dmi_kg = round(weight_kg * BASE_DMI_PERCENT_OF_BODYWEIGHT * multiplier, 3)
    return {
        "state": state,
        "daily_dry_matter_kg": dmi_kg,
        "target_protein_percent": protein_target,
        "target_energy_kcal_per_kg": energy_target,
    }


def ration_profile(ration: FeedRation) -> dict:
    """يحسب القيمة الغذائية الموزونة وتكلفة الكيلو لوصفة معيّنة من مكوّناتها الفعلية."""
    total_percent = sum(item.percent for item in ration.items) or 1
    protein = sum((item.percent / total_percent) * (item.feed.protein_percent or 0) for item in ration.items)
    energy = sum((item.percent / total_percent) * (item.feed.energy_kcal_per_kg or 0) for item in ration.items)
    cost_per_kg = sum((item.percent / total_percent) * (price_per_kg(item.feed) or 0) for item in ration.items)
    # كالسيوم/فسفور (بند إضافي 51) — أساس حارس نسبة 2:1
    calcium = sum((item.percent / total_percent) * (item.feed.calcium_percent or 0) for item in ration.items)
    phosphorus = sum((item.percent / total_percent) * (item.feed.phosphorus_percent or 0) for item in ration.items)
    return {
        "protein_percent": round(protein, 2), "energy_kcal_per_kg": round(energy, 1), "cost_per_kg": round(cost_per_kg, 3),
        "calcium_percent": round(calcium, 3), "phosphorus_percent": round(phosphorus, 3),
    }


def concentrate_percent(ration: FeedRation) -> float:
    """% وزن الوصفة اللي مصدرها مكوّنات مصنَّفة "مركّز" (`Feed.feed_class`)
    — أساس حارس منع الزيادة المفاجئة (بند إضافي 51)."""
    total = sum(item.percent for item in ration.items) or 1
    concentrate = sum(item.percent for item in ration.items if item.feed.feed_class == "concentrate")
    return round(concentrate / total * 100, 1)


def ca_phosphorus_warning(profile: dict, fs) -> dict | None:
    """تحذير نسبة الكالسيوم:الفسفور (بند إضافي 51) — الهدف 2:1 (قابل
    للتعديل)، بهامش تسامح. تحذير + تجاوز بسبب صريح، مو حظراً (قرارك)."""
    ca, p = profile.get("calcium_percent"), profile.get("phosphorus_percent")
    if not ca or not p:
        return None
    ratio = round(ca / p, 2)
    if abs(ratio - fs.ca_phosphorus_target_ratio) <= fs.ca_phosphorus_tolerance:
        return None
    return {
        "ratio": ratio, "target": fs.ca_phosphorus_target_ratio,
        "message": (
            f"نسبة الكالسيوم:الفسفور بهذي الوصفة {ratio}:1 — بعيدة عن الهدف الآمن "
            f"({fs.ca_phosphorus_target_ratio}:1 ± {fs.ca_phosphorus_tolerance}) — خطر حصوات المثانة "
            "خصوصاً للذكور. راجع التركيبة أو أدخل سبب تجاوز صريح."
        ),
    }


def concentrate_increase_warning(*, barn_id: int, new_ration: FeedRation, new_start_date, fs) -> dict | None:
    """حظر الزيادة المفاجئة للمركزات (بند إضافي 51) — يقارن نسبة
    المركزات بالوصفة الجديدة مقابل الوصفة اللي كانت فعّالة بالحظيرة
    قبل `concentrate_increase_window_days` يوماً (افتراضي 7) — تحذير +
    تجاوز بسبب صريح (قرارك)، مو حظراً نهائياً."""
    from datetime import timedelta
    if not new_ration.items:
        return None
    new_pct = concentrate_percent(new_ration)
    lookback_date = new_start_date - timedelta(days=fs.concentrate_increase_window_days)
    prior_plan = (
        FeedBarnPlan.query.filter(FeedBarnPlan.barn_id == barn_id, FeedBarnPlan.start_date <= lookback_date)
        .order_by(FeedBarnPlan.start_date.desc()).first()
    )
    if not prior_plan or not prior_plan.ration.items:
        return None
    prior_pct = concentrate_percent(prior_plan.ration)
    increase = round(new_pct - prior_pct, 1)
    if increase <= fs.concentrate_increase_max_percent_weekly:
        return None
    return {
        "prior_percent": prior_pct, "new_percent": new_pct, "increase": increase,
        "message": (
            f"نسبة المركزات ترتفع من {prior_pct}% إلى {new_pct}% (زيادة {increase} نقطة) خلال "
            f"{fs.concentrate_increase_window_days} أيام — أعلى من الحد الآمن "
            f"({fs.concentrate_increase_max_percent_weekly}% أسبوعياً)، خطر لكم/تخمّر. "
            "قسّمها على مراحل تدريجية أو أدخل سبب تجاوز صريح."
        ),
    }


def current_barn_daily_cost_per_head(barn_id: int | None) -> float | None:
    """تكلفة الكيلوغرام اليومية الحالية للرأس الواحد بحظيرة معيّنة —
    من خطة التغذية النشطة حالياً (`FeedBarnPlan` بدون `end_date` أو
    بتاريخ نهاية بالمستقبل) — تُستخدم لمقارنة "التوفير" اللي يقترحه
    موازِن العليقة مقابل الوضع الفعلي الحالي، مو رقماً افتراضياً."""
    if not barn_id:
        return None
    today = date.today()
    plan = (
        FeedBarnPlan.query.filter_by(barn_id=barn_id)
        .filter((FeedBarnPlan.end_date.is_(None)) | (FeedBarnPlan.end_date >= today))
        .order_by(FeedBarnPlan.start_date.desc())
        .first()
    )
    if not plan or not plan.ration:
        return None
    cost_per_kg = ration_profile(plan.ration)["cost_per_kg"]
    return round(cost_per_kg * plan.daily_qty_per_animal_kg, 3)


def recommend_rations(*, requirement: dict, limit: int = 5) -> list[dict]:
    """يرتّب الوصفات الموجودة حسب أقرب تطابق للاحتياج وأرخص تكلفة، مع علامة
    توفّر المخزون الحالي."""
    results = []
    for ration in FeedRation.query.all():
        if not ration.items:
            continue
        profile = ration_profile(ration)
        daily_cost = round(profile["cost_per_kg"] * requirement["daily_dry_matter_kg"], 2)
        protein_gap = abs(profile["protein_percent"] - requirement["target_protein_percent"])
        energy_gap = abs(profile["energy_kcal_per_kg"] - requirement["target_energy_kcal_per_kg"])
        match_score = max(0, 100 - protein_gap * 4 - energy_gap / 20)

        stock_ok = True
        for item in ration.items:
            needed_for_item = requirement["daily_dry_matter_kg"] * (item.percent / 100)
            if stock_kg(item.feed) < needed_for_item:
                stock_ok = False
                break

        results.append({
            "ration": ration,
            "profile": profile,
            "daily_cost_per_animal": daily_cost,
            "match_score": round(match_score),
            "stock_ok": stock_ok,
        })

    results.sort(key=lambda r: (-r["match_score"], r["daily_cost_per_animal"]))
    return results[:limit]


def record_movement(*, feed: Feed, movement_type: str, quantity: float, barn_id=None,
                     animal_id=None, note=None, created_by_id=None) -> FeedMovement:
    # ربط إجباري بالحظيرة عند الاستهلاك (بند إضافي، 2026-07-23) — حركة
    # "صادر" بدون حظيرة تفقد تتبّعها بالكامل ويستحيل حساب تكلفة يومية
    # صحيحة لأي حظيرة منها (بند 18 وتقرير تكلفة الرأس الفردي بند 45
    # كلاهما يعتمدان على ربط الاستهلاك بحظيرة). الوارد (شراء) ما يحتاج
    # حظيرة أصلاً — يدخل المخزون العام قبل التوزيع.
    if movement_type == "out" and not barn_id:
        raise ValueError(_('حركة الصادر (الاستهلاك) لازم تُربَط بحظيرة — بدونها ما تنحسب التكلفة اليومية صح.'))

    before = feed.available_qty or 0
    if movement_type == "in":
        feed.add_stock(quantity)
    else:
        feed.deduct_stock(quantity)
        from app.core.stock_alert_service import check_feed_stock
        check_feed_stock(feed)
    after = feed.available_qty or 0

    mv = FeedMovement(
        feed_id=feed.id, movement_type=movement_type, quantity=quantity,
        before_qty=before, after_qty=after, barn_id=barn_id, animal_id=animal_id,
        note=note, created_by_id=created_by_id,
    )
    db.session.add(mv)
    db.session.add(feed)
    db.session.commit()
    return mv


def barn_daily_blend(*, barn_id: int) -> dict:
    """خلطة علف يومية **مجمَّعة لكل الحظيرة** (بند إضافي 134) — الفرق
    عن `optimizer()` الموجودة أصلاً: تلك تحسب لرأس واحد يختاره المستخدم
    يدوياً، هذي تجمع احتياج كل الرؤوس النشطة بالحظيرة (كل رأس بوزنه
    وحالته الفسيولوجية المستنتجة تلقائياً عبر `infer_physiological_state`)
    بطلب واحد لـ`optimize_blend` — نفس فلسفة "النظام يقرر" اللي طلبتها،
    بدون ما تحتاج تفتح الحاسبة لكل رأس لحاله. النعام مستثنى (أهدافه
    الغذائية مختلفة تماماً عن المجترات، نفس استثناء فلتر "المرضعات")."""
    from app.models import Animal

    animals = Animal.query.filter_by(barn_id=barn_id, status="active").filter(Animal.species != "ostrich").all()
    with_weight = [a for a in animals if a.weight]
    skipped_no_weight = len(animals) - len(with_weight)

    if not with_weight:
        return {
            "feasible": False,
            "reason": _("ما فيه رؤوس نشطة بهذي الحظيرة عندها وزن مسجَّل — سجّل وزن الرؤوس أولاً."),
            "animals_included": 0, "animals_skipped": skipped_no_weight,
            "breakdown": {}, "nursing_excluded": 0,
        }

    # تفصيل حسب الفئة (بند إضافي 218) — بدل ما يُرمى الاحتياج الفردي
    # بمجرد ما يُجمَع، يُحفَظ مصنَّفاً حسب الحالة الفسيولوجية عشان
    # التقرير يقدر يقولك "كم رأس نمو، كم فحل فعّال، كم حمل متأخر..."
    # مو رقم إجمالي واحد بس. المواليد على حليب أمهم (`nursing_newborn`)
    # تُستثنى كلياً من حساب العلف الصلب — تُعدّ بس، ما تدخل مجموع DMI.
    breakdown: dict[str, dict] = {}
    requirements = []
    nursing_excluded = 0
    today = date.today()
    for a in with_weight:
        state = infer_physiological_state(a, today=today)
        age_days = (today - a.birth_date).days if a.birth_date else None
        req = daily_requirement(weight_kg=a.weight, state=state, age_days=age_days)
        bucket = breakdown.setdefault(state, {"count": 0, "daily_dry_matter_kg": 0.0})
        bucket["count"] += 1
        if state == "nursing_newborn":
            nursing_excluded += 1
            continue
        bucket["daily_dry_matter_kg"] = round(bucket["daily_dry_matter_kg"] + req["daily_dry_matter_kg"], 3)
        requirements.append(req)

    if not requirements:
        return {
            "feasible": False,
            "reason": _("كل رؤوس هذي الحظيرة (النشطة وعندها وزن) لسا على حليب أمهاتهم — ما فيه احتياج علف صلب يُحسب."),
            "animals_included": 0, "animals_skipped": skipped_no_weight,
            "breakdown": breakdown, "nursing_excluded": nursing_excluded,
        }

    total_dmi = sum(r["daily_dry_matter_kg"] for r in requirements)
    target_protein = sum(r["target_protein_percent"] * r["daily_dry_matter_kg"] for r in requirements) / total_dmi
    target_energy = sum(r["target_energy_kcal_per_kg"] * r["daily_dry_matter_kg"] for r in requirements) / total_dmi

    aggregate_requirement = {
        "state": "barn_aggregate",
        "daily_dry_matter_kg": round(total_dmi, 3),
        "target_protein_percent": round(target_protein, 2),
        "target_energy_kcal_per_kg": round(target_energy, 1),
    }
    usable_feeds = Feed.query.filter_by(status="active").all()
    result = optimize_blend(requirement=aggregate_requirement, feeds=usable_feeds)
    result["animals_included"] = len(requirements)
    result["animals_skipped"] = skipped_no_weight
    result["breakdown"] = breakdown
    result["nursing_excluded"] = nursing_excluded
    return result


def optimize_blend(*, requirement: dict, feeds: list, max_fraction: float = 0.6) -> dict:
    """موازِن العليقة التلقائي (بند إضافي، 2026-07-24) — يحل "مسألة
    الحمية" (Diet Problem) الكلاسيكية ببرمجة خطية حقيقية
    (`scipy.optimize.linprog`)، مو ترتيب وصفات جاهزة (تلك موجودة أصلاً
    بـ`recommend_rations`). يبني خلطة **من الصفر** من كل مكوّنات العلف
    الخام النشطة، بأقل تكلفة تحقق أهداف البروتين والطاقة المطلوبة.

    `max_fraction` = أقصى نسبة يسمح بيها لأي مكوّن واحد من إجمالي الخلطة
    (افتراضياً 60%) — قيد واقعي بسيط يمنع الحل من اقتراح مكوّن واحد
    بنسبة 100% حتى لو كان الأرخص، لأن خلطة حقيقية عملياً تحتاج تنويعاً.
    **تنبيه صادق**: القيد مبسّط اجتهادي، مو معادلة تغذية معتمدة — راجع
    طبيب/مختص تغذية قبل اعتماد أي خلطة فعلياً بمزرعتك."""
    complete = [f for f in feeds if f.unit_price is not None and f.protein_percent is not None and f.energy_kcal_per_kg is not None]
    # بند إضافي 217 — سعر الطن/الكيس مو سعر كيلو: لازم نعرف وزن الوحدة
    usable_feeds = [f for f in complete if kg_per_unit(f)]
    skipped = [f.name for f in complete if not kg_per_unit(f)]
    if not usable_feeds:
        reason = _("ما فيه مكوّنات علف عندها بروتين وطاقة وسعر وحدة مسجَّلة بالكامل — أكمل بيانات مكوّنات العلف أولاً.")
        return {"feasible": False, "reason": reason, "skipped_no_unit_weight": skipped}

    # بند إضافي 216 — نفس أمان "خلطتي": ما نقترح خلطة كلها حبوب
    if not any(is_roughage(f) for f in usable_feeds):
        return {"feasible": False, "reason": _("ما فيه علف خشن (برسيم أو تبن) ببيانات كاملة وسعر — أضفه أو أكمل بياناته، الخلطة ما تصير بدونه."),
                "skipped_no_unit_weight": skipped}

    from scipy.optimize import linprog

    dmi = requirement["daily_dry_matter_kg"]
    target_protein = requirement["target_protein_percent"]
    target_energy = requirement["target_energy_kcal_per_kg"]
    n = len(usable_feeds)

    c = [price_per_kg(f) for f in usable_feeds]
    A_eq = [[1.0] * n]
    b_eq = [dmi]
    A_ub = [
        [-(f.protein_percent / 100.0) for f in usable_feeds],
        [-(f.energy_kcal_per_kg) for f in usable_feeds],
        [-1.0 if is_roughage(f) else 0.0 for f in usable_feeds],
    ]
    b_ub = [-(target_protein / 100.0) * dmi, -target_energy * dmi, -MIX_MIN_ROUGHAGE * dmi]
    # سقف واقعي لكل مكوّن، لكن **بدون ما يخلي المسألة مستحيلة رياضياً** —
    # لو عدد المكوّنات المتاحة قليل، سقف صارم (60%) يمنع قيد "المجموع =
    # الاحتياج اليومي" من التحقق أصلاً (مثال: مكوّن وحيد بسقف 60% ما
    # يقدر يوصل لـ100% من الاحتياج، فيصير الحل "غير ممكن" بالغلط رغم إن
    # المكوّن كافٍ غذائياً). نرفع السقف الفعّال لأي مكوّن لأعلى قيمة بين
    # النسبة المطلوبة وحصته المتساوية من عدد المكوّنات (1/n) لضمان إن
    # مجموع السقوف يغطي 100% دائماً.
    effective_fraction = max(max_fraction, 1.0 / n)
    bounds = [(0, effective_fraction * dmi) for _ in usable_feeds]

    res = linprog(c=c, A_ub=A_ub, b_ub=b_ub, A_eq=A_eq, b_eq=b_eq, bounds=bounds, method="highs")

    if not res.success:
        return {
            "feasible": False,
            "reason": _("ما فيه خلطة ممكنة بمكوّنات العلف الحالية تحقق الاحتياج المطلوب — أضف مكوّنات أعلى بروتين/طاقة، أو راجع الأهداف."),
            "skipped_no_unit_weight": skipped,
        }

    blend = []
    total_cost = 0.0
    for feed, qty in zip(usable_feeds, res.x):
        if qty < 0.001:
            continue
        cost = round(qty * price_per_kg(feed), 3)
        total_cost += cost
        blend.append({
            "feed": feed, "quantity_kg": round(qty, 3),
            "percent": round(100 * qty / dmi, 1) if dmi else 0,
            "cost": cost,
            "stock_ok": stock_kg(feed) >= qty,
        })
    blend.sort(key=lambda b: -b["percent"])

    return {
        "feasible": True,
        "daily_dry_matter_kg": dmi,
        "blend": blend,
        "total_daily_cost": round(total_cost, 2),
        "all_stock_ok": all(b["stock_ok"] for b in blend),
        "skipped_no_unit_weight": skipped,
    }


# ---------- خلطتي: عليقة قطيع من الأصناف الموجودة (بند إضافي 215) ----------

MIX_MIN_ROUGHAGE = 0.30  # أقل حصة للعلف الخشن — تمنع خلطة كلها حبوب (انتفاخ/حموضة)
# أقل خشن حسب الغرض (بند إضافي 216) — الخشن هو اللي "يشبّع"، وكل ما قلّ
# احتياج الرأس قلّ المسموح من الحبوب. أرقام تقديرية يأكدها الطبيب.
MIX_MIN_ROUGHAGE_BY_STATE = {
    "maintenance": 0.60, "late_pregnancy": 0.40, "lactation": 0.40,
    "breeding_active": 0.40, "growth": 0.30, "fattening": 0.30,
}
MIX_MAX_PROTEIN = 20.0  # فوقه زيادة بروتين (مثلاً كسب صويا كثير)
MIX_MAX_SINGLE = 0.60
# بند إضافي 222 — لو النسب وحدها ما توصل البروتين/الطاقة، النظام يزيد الكمية
# اليومية للرأس (مو النسب) لين تكفي، بحد أعلى آمن:
MIX_MAX_INTAKE_PERCENT_BW = 4.5   # أكثر شي ياكله الرأس: 4.5% من وزنه جاف
MIX_MAX_QUANTITY_FACTOR = 1.15    # وما نزيد عن +15% من الكمية العادية (أكثر منها التبن والخشن الضعيف يثقّل الكرش)
ROUGHAGE_CATEGORIES = {"دريس", "تبن", "سيلاج"}


def is_roughage(feed: Feed) -> bool:
    if feed.feed_class:
        return feed.feed_class == "roughage"
    return feed.category in ROUGHAGE_CATEGORIES


def kg_per_unit(feed: Feed) -> float | None:
    """كم كيلو بوحدة الصنف — لازم لتحويل سعر الوحدة (طن/كيس/ربطة) لسعر كيلو."""
    unit = feed.unit or "كجم"
    if unit == "كجم":
        return 1.0
    if unit == "طن":
        return 1000.0
    return feed.unit_weight_kg or None


def price_per_kg(feed: Feed) -> float | None:
    weight = kg_per_unit(feed)
    if feed.unit_price is None or not weight:
        return None
    return feed.unit_price / weight


def kg_to_units(feed: Feed, quantity_kg: float) -> float | None:
    """من كيلو لوحدة الصنف (المخزون وحركاته محفوظة بوحدة الصنف، مو بالكيلو)."""
    weight = kg_per_unit(feed)
    return None if not weight else round(quantity_kg / weight, 6)


def stock_kg(feed: Feed) -> float:
    """المخزون المتوفر بالكيلو — صنف ما نعرف وزن وحدته يُعتبر صفراً."""
    return (feed.available_qty or 0) * (kg_per_unit(feed) or 0)


def movement_kg(movement: FeedMovement) -> float:
    # وزن وحدة غير معروف: نبقيها كما هي (نفس السلوك السابق)
    return movement.quantity * (kg_per_unit(movement.feed) or 1)


def _has_nutrition(feed: Feed) -> bool:
    return feed.protein_percent is not None and feed.energy_kcal_per_kg is not None


def min_roughage_for(state: str) -> float:
    return MIX_MIN_ROUGHAGE_BY_STATE.get(state, MIX_MIN_ROUGHAGE)


def _solve_fractions(feeds: list, cost: list, *, min_roughage: float,
                     protein_target=None, energy_target=None, cap=None, lower=None):
    """برمجة خطية على *حصص* الخلطة (مجموعها 1) مع حد أدنى للعلف الخشن."""
    from scipy.optimize import linprog

    n = len(feeds)
    A_ub = [[-1.0 if is_roughage(f) else 0.0 for f in feeds]]
    b_ub = [-min_roughage]
    if protein_target is not None:
        A_ub.append([-f.protein_percent for f in feeds])
        b_ub.append(-protein_target)
        A_ub.append([f.protein_percent for f in feeds])
        b_ub.append(MIX_MAX_PROTEIN)
    if energy_target is not None:
        A_ub.append([-f.energy_kcal_per_kg for f in feeds])
        b_ub.append(-energy_target)
    if cap is None:
        cap = max(MIX_MAX_SINGLE, 1.0 / n)
    lower = lower or {}
    return linprog(c=cost, A_ub=A_ub, b_ub=b_ub, A_eq=[[1.0] * n], b_eq=[1.0],
                   bounds=[(lower.get(i, 0), cap) for i in range(n)], method="highs")


def _infeasible_help(requirement: dict, usable: list, *, capped: bool) -> tuple[str, list[str]]:
    """بند إضافي 220 — شرح وين النقص بالأرقام + عدة اقتراحات (مو اقتراح واحد)."""
    min_rough = min_roughage_for(requirement["state"])
    p_t = requirement["target_protein_percent"]
    e_t = requirement["target_energy_kcal_per_kg"]
    cap = None if capped else 1.0

    def best(cost, **kw):
        res = _solve_fractions(usable, cost, min_roughage=min_rough, cap=cap, **kw)
        return -res.fun if res.success else None

    max_p = best([-f.protein_percent for f in usable])
    max_e = best([-f.energy_kcal_per_kg for f in usable])
    energy_with_protein = best([-f.energy_kcal_per_kg for f in usable], protein_target=p_t)

    intro = _("المطلوب لهذا الغرض: بروتين %(p)s وطاقة %(e)s وعلف خشن %(r)s على الأقل.",
              p=f"{p_t:g}%", e=f"{e_t:g}", r=f"{min_rough * 100:.0f}%")
    energy_gap = False
    if max_p is not None and max_p < p_t - 1e-6:
        core = _("البروتين ناقص: أقصى ما توصله أصنافك %(best)s والمطلوب %(target)s (ناقص %(gap)s).",
                 best=f"{max_p:.1f}%", target=f"{p_t:g}%", gap=f"{p_t - max_p:.1f}%")
        low_protein = True
    else:
        low_protein = False
        eff = energy_with_protein if energy_with_protein is not None else max_e
        if max_e is not None and max_e < e_t - 1e-6:
            energy_gap = True
            core = _("الطاقة ناقصة: أقصى ما توصله أصنافك %(best)s والمطلوب %(target)s (ناقص %(gap)s)، لأن العلف الخشن ياخذ جزء من الخلطة وطاقته قليلة.",
                     best=f"{eff:.0f}", target=f"{e_t:g}", gap=f"{e_t - eff:.0f}")
        elif energy_with_protein is not None and energy_with_protein < e_t - 1e-6:
            energy_gap = True
            core = _("لو حققنا البروتين المطلوب تنزل الطاقة إلى %(best)s والمطلوب %(target)s (ناقص %(gap)s)، ولو رفعنا الطاقة أكثر يختل البروتين.",
                     best=f"{eff:.0f}", target=f"{e_t:g}", gap=f"{e_t - eff:.0f}")
        else:
            core = _("ما تقدر أصنافك تجمع البروتين والطاقة المطلوبين مع بعض.")

    tips = []
    if (energy_gap or not low_protein) and not any(f.energy_kcal_per_kg >= 3200 for f in usable):
        tips.append(_("أضف حبوب عالية الطاقة مثل الذرة الصفراء."))
    if not any(f.protein_percent >= 40 for f in usable):
        tips.append(_("أضف صنف عالي البروتين مثل كسب فول الصويا."))
    roughages = [f for f in usable if is_roughage(f)]
    if roughages and max(f.energy_kcal_per_kg for f in roughages) < 2200:
        tips.append(_("بدّل %(names)s ببرسيم مجفف، فبروتينه وطاقته أعلى.", names="، ".join(f.name for f in roughages)))
    top = max_quantity_factor(requirement)
    dmi = requirement.get("daily_dry_matter_kg") or 0
    if energy_gap and top > 1.001 and dmi:
        core += " " + _("وحتى بزيادة الكمية اليومية للرأس إلى %(max)s كجم (أقصى حد آمن) ما تكفي.", max=f"{dmi * top:.2f}")
    if requirement["state"] != "maintenance":
        tips.append(_("إذا تقبل نمو أبطأ، اختر غرض احتياجه أقل (مثل «عادي» أو «نمو الصغار»)."))
    return f"{intro} {core}", tips


def max_quantity_factor(requirement: dict) -> float:
    """أقصى مضاعف للكمية اليومية (1.0 = ما فيه زيادة). يحتاج requirement['weight_kg']."""
    weight = requirement.get("weight_kg")
    base = requirement.get("daily_dry_matter_kg") or 0
    if not weight or not base:
        return 1.0
    return max(1.0, min(MIX_MAX_QUANTITY_FACTOR, MIX_MAX_INTAKE_PERCENT_BW / 100 * weight / base))


def solve_with_quantity(requirement: dict, solve, cost_per_kg=None) -> dict:
    """يجرّب الكمية العادية ثم يزيدها بخطوات 2% لين الحد الآمن. `solve(factor)` ترجع
    نتيجة فيها "reason" لو فشلت. بدون `cost_per_kg`: أول كمية تنحل (أقل زيادة).
    مع `cost_per_kg(result)` (سعر كيلو الخلطة): نختار الأرخص *بالمجموع* (الكمية × سعر الكيلو).
    لو فشل كل شي: نرجع شرح الكمية العادية (الأصدق)."""
    top = max_quantity_factor(requirement)
    first, best, best_cost = None, None, None
    step = 0
    while True:
        factor = 1.0 + 0.02 * step
        if factor > top + 1e-9:
            break
        result = solve(factor)
        if "reason" in result:
            first = first or result
        else:
            result["factor"] = round(factor, 2)
            if cost_per_kg is None:
                return result
            total = factor * cost_per_kg(result)
            if best is None or total < best_cost - 1e-9:
                best, best_cost = result, total
        step += 1
    return best or first


def needed_factor(requirement: dict, shares: list) -> float:
    """مضاعف الكمية اللي يعوّض نقص البروتين/الطاقة بنسب المستخدم (1.0 لو ما يكفي الحد الآمن)."""
    import math
    if any(not _has_nutrition(f) for f, _share in shares):
        return 1.0
    protein = sum(share * f.protein_percent for f, share in shares)
    energy = sum(share * f.energy_kcal_per_kg for f, share in shares)
    need = max(1.0,
               requirement["target_protein_percent"] / protein if protein else 1.0,
               requirement["target_energy_kcal_per_kg"] / energy if energy else 1.0)
    if need > max_quantity_factor(requirement) + 1e-9:
        return 1.0
    return math.ceil(need * 100 - 1e-9) / 100


def explain_exclusions(*, requirement: dict, selected: list, shares: list, prices: dict,
                       factor: float = 1.0, mode: str = "auto") -> list[dict]:
    """بند إضافي 223 — لكل صنف علّم عليه المستخدم وما دخل الجدول: السبب (محسوب فعلاً).
    `mode`: "economic" | "auto" | "percents". نجرّب نجبر الصنف بنسبة 5% ونشوف وش يصير."""
    used = {f.id for f, _share in shares}
    usable = [f for f in selected if _has_nutrition(f)]
    out = []
    if mode == "percents":
        for f in usable:
            if f.id not in used:
                out.append({"feed": f, "reason": _("ما حددت له نسبة في خلطتك (صفر).")})
        return out

    min_rough = min_roughage_for(requirement["state"])
    p_t = requirement["target_protein_percent"] / factor
    e_t = requirement["target_energy_kcal_per_kg"] / factor
    economic = mode == "economic" and all(prices.get(f.id) is not None for f in usable)
    cost = [prices[f.id] for f in usable] if economic else [0.0] * len(usable)
    cap = None if mode == "economic" else 1.0
    base_cost = sum(share * prices[f.id] for f, share in shares) if economic else None

    def solve(i, **override):
        args = {"min_roughage": min_rough, "protein_target": p_t, "energy_target": e_t}
        args.update(override)
        return _solve_fractions(usable, cost, cap=cap, lower={i: 0.05}, **args)

    for i, f in enumerate(usable):
        if f.id in used:
            continue
        res = solve(i)
        if res.success:
            if economic and base_cost is not None and res.fun > base_cost + 1e-6:
                reason = _("أغلى من البدائل: لو دخل بنسبة 5 بالمية ترتفع تكلفة كيلو الخلطة من %(base)s إلى %(new)s.",
                           base=f"{base_cost:.3f}", new=f"{res.fun:.3f}")
            else:
                reason = _("ما احتجناه: الخلطة تحقق الشروط بدونه.")
        elif solve(i, energy_target=None).success:
            reason = _("إدخاله ينزّل الطاقة تحت المطلوب (طاقته %(e)s).", e=f"{f.energy_kcal_per_kg:g}")
        elif solve(i, protein_target=None).success:
            reason = _("إدخاله يخلّ بالبروتين (بروتينه %(p)s).", p=f"{f.protein_percent:g}%")
        elif solve(i, min_roughage=0).success:
            reason = _("إدخاله يخلّ بحد العلف الخشن.")
        else:
            reason = _("إدخاله يخلّ بشروط الخلطة مجتمعة.")
        out.append({"feed": f, "reason": reason})
    return out


def _no_roughage_reason() -> str:
    return _("علّم على صنف علف خشن واحد على الأقل (برسيم أو تبن) وعنده بروتين وطاقة مسجَّلة.")


def economic_mix(*, requirement: dict, feeds: list, prices: dict, factor: float = 1.0) -> dict:
    """أرخص حصص تحقق البروتين والطاقة والحد الأدنى للخشن من الأصناف المختارة فقط.
    `prices` = {feed.id: سعر الكيلو}. ترجع {"shares": [(feed, حصة)]} أو {"reason": ...}."""
    usable = [f for f in feeds if _has_nutrition(f)]
    skipped = [f.name for f in feeds if not _has_nutrition(f)]
    if not any(is_roughage(f) for f in usable):
        return {"reason": _no_roughage_reason(), "skipped": skipped}
    missing_price = [f.name for f in usable if prices.get(f.id) is None]
    if missing_price:
        return {"reason": _("الخلطة الاقتصادية تحتاج سعر كل صنف — اكتب سعر الكيلو لـ: %(names)s", names="، ".join(missing_price)), "skipped": skipped}

    res = _solve_fractions(
        usable, [prices[f.id] for f in usable], min_roughage=min_roughage_for(requirement["state"]),
        protein_target=requirement["target_protein_percent"] / factor,
        energy_target=requirement["target_energy_kcal_per_kg"] / factor,
    )
    if res.success:
        return {"shares": [(f, x) for f, x in zip(usable, res.x) if x > 0.0005], "skipped": skipped}
    reason, tips = _infeasible_help(requirement, usable, capped=True)
    return {"reason": reason, "tips": tips, "skipped": skipped}


def check_mix(*, requirement: dict, shares: list, factor: float = 1.0) -> list[str]:
    """أسباب رفض خلطة المستخدم (بند إضافي 216). قائمة فاضية = مقبولة."""
    missing = [f.name for f, _share in shares if not _has_nutrition(f)]
    if missing:
        return [_("ما أقدر أتأكد من الخلطة — أكمل البروتين والطاقة لـ: %(names)s", names="، ".join(missing))]
    problems = []
    protein = sum(share * f.protein_percent for f, share in shares)
    energy = sum(share * f.energy_kcal_per_kg for f, share in shares)
    roughage = sum(share for f, share in shares if is_roughage(f))
    min_rough = min_roughage_for(requirement["state"])
    if roughage < min_rough - 0.001:
        problems.append(_("الحبوب والمركّز زايدة: العلف الخشن %(now)s وأقل شي %(min)s.",
                          now=f"{roughage * 100:.0f}%", min=f"{min_rough * 100:.0f}%"))
    if protein < requirement["target_protein_percent"] / factor - 0.05:
        problems.append(_("البروتين ناقص: %(now)s والمطلوب %(target)s.",
                          now=f"{protein:.1f}%", target=f"{requirement['target_protein_percent']:g}%"))
    if protein > MIX_MAX_PROTEIN + 0.05:
        problems.append(_("البروتين زايد: %(now)s وأعلى شي %(max)s.",
                          now=f"{protein:.1f}%", max=f"{MIX_MAX_PROTEIN:g}%"))
    if energy < requirement["target_energy_kcal_per_kg"] / factor - 0.5:
        problems.append(_("الطاقة ناقصة: %(now)s والمطلوب %(target)s.",
                          now=f"{energy:.0f}", target=f"{requirement['target_energy_kcal_per_kg']:g}"))
    return problems


def suggest_mix(*, requirement: dict, feeds: list, wanted: dict, max_protein: float = MIX_MAX_PROTEIN,
                factor: float = 1.0) -> dict:
    """أقرب نسب *صحيحة* لرغبة المستخدم `wanted` = {feed.id: حصة} — أقل تغيير
    ممكن يخليها تشبّع وتعطي البروتين والطاقة. ترجع {"percents": {id: نسبة}}
    (مجموعها 100) أو {"reason": ...}."""
    from scipy.optimize import linprog

    usable = [f for f in feeds if _has_nutrition(f)]
    if not any(is_roughage(f) for f in usable):
        return {"reason": _no_roughage_reason()}

    n = len(usable)
    # المتغيّرات: n حصص ثم n فروقات |الحصة - المطلوبة| ونصغّر مجموعها
    cost = [0.0] * n + [1.0] * n
    A_ub, b_ub = [], []
    for i, f in enumerate(usable):
        diff = [0.0] * (2 * n)
        diff[i], diff[n + i] = 1.0, -1.0
        A_ub.append(diff)
        b_ub.append(wanted.get(f.id, 0.0))
        diff = [0.0] * (2 * n)
        diff[i], diff[n + i] = -1.0, -1.0
        A_ub.append(diff)
        b_ub.append(-wanted.get(f.id, 0.0))
    zeros = [0.0] * n
    # هامش صغير عشان تقريب النسب لخانة عشرية ما يطيّحها تحت الحد
    A_ub.append([-1.0 if is_roughage(f) else 0.0 for f in usable] + zeros)
    b_ub.append(-(min_roughage_for(requirement["state"]) + 0.002))
    A_ub.append([-f.protein_percent for f in usable] + zeros)
    b_ub.append(-(requirement["target_protein_percent"] / factor + 0.05))
    A_ub.append([f.protein_percent for f in usable] + zeros)
    b_ub.append(max_protein - 0.05)
    A_ub.append([-f.energy_kcal_per_kg for f in usable] + zeros)
    b_ub.append(-(requirement["target_energy_kcal_per_kg"] / factor + 2))

    res = linprog(c=cost, A_ub=A_ub, b_ub=b_ub, A_eq=[[1.0] * n + zeros], b_eq=[1.0],
                  bounds=[(0, 1)] * (2 * n), method="highs")
    if not res.success:
        reason, tips = _infeasible_help(requirement, usable, capped=False)
        return {"reason": reason, "tips": tips}

    percents = {f.id: round(float(x) * 100, 1) for f, x in zip(usable, res.x[:n])}
    biggest = max(percents, key=percents.get)
    percents[biggest] = round(percents[biggest] + 100 - sum(percents.values()), 1)
    return {"percents": percents}


def group_mix_result(*, requirement: dict, shares: list, prices: dict, heads: int, factor: float = 1.0) -> dict:
    """من حصص الخلطة: كمية كل صنف للرأس وللقطيع (باليوم والوجبة والشهر)، التكلفة،
    وهل تكفي الغرض. `factor` = مضاعف الكمية اللي زادها النظام (بند 222)."""
    base = requirement["daily_dry_matter_kg"]
    dmi = base * factor
    rows = []
    for feed, share in shares:
        per_head = share * dmi
        price = prices.get(feed.id)
        cost_day = None if price is None else round(per_head * heads * price, 2)
        rows.append({
            "feed": feed, "percent": round(share * 100, 1),
            "kg_per_head": round(per_head, 3), "kg_total": round(per_head * heads, 2),
            "kg_meal": round(per_head * heads / 2, 2), "kg_month": round(per_head * heads * 30, 1),
            "cost_total": cost_day,
            "cost_month": None if price is None else round(per_head * heads * price * 30, 2),
        })
    rows.sort(key=lambda r: -r["percent"])

    all_priced = all(prices.get(f.id) is not None for f, _share in shares)
    cost_per_head = sum(share * dmi * prices[f.id] for f, share in shares) if all_priced else None

    protein = energy = None
    if all(_has_nutrition(f) for f, _share in shares):
        protein = sum(share * f.protein_percent for f, share in shares)
        energy = sum(share * f.energy_kcal_per_kg for f, share in shares)
    roughage = sum(share for f, share in shares if is_roughage(f))
    p_t = requirement["target_protein_percent"]
    e_t = requirement["target_energy_kcal_per_kg"]

    return {
        "rows": rows, "heads": heads, "factor": round(factor, 2), "base_kg_per_head": round(base, 3),
        "kg_per_head": round(dmi, 3), "kg_total": round(dmi * heads, 2),
        "kg_meal": round(dmi * heads / 2, 2), "kg_month": round(dmi * heads * 30, 1),
        "cost_per_head": None if cost_per_head is None else round(cost_per_head, 2),
        "cost_total": None if cost_per_head is None else round(cost_per_head * heads, 2),
        "cost_month": None if cost_per_head is None else round(cost_per_head * heads * 30, 2),
        "protein": None if protein is None else round(protein, 1),
        "energy": None if energy is None else round(energy),
        "protein_g_head": None if protein is None else round(protein / 100 * dmi * 1000),
        "need_protein_g_head": round(p_t / 100 * base * 1000),
        "energy_kcal_head": None if energy is None else round(energy * dmi),
        "need_energy_kcal_head": round(e_t * base),
        "protein_ok": None if protein is None else protein >= p_t / factor - 0.05,
        "energy_ok": None if energy is None else energy >= e_t / factor - 0.5,
        "roughage_percent": round(roughage * 100),
        "roughage_ok": roughage >= min_roughage_for(requirement["state"]) - 0.001,
        "high_copper": [f.name for f, _share in shares if f.contains_high_copper],
    }


def calculate_fcr(*, barn_id: int, start_date: date, end_date: date) -> dict:
    """معدل التحويل الغذائي FCR لحظيرة خلال فترة (بند إضافي، 2026-07-24)
    — FCR = كجم علف مستهلك ÷ كجم زيادة وزن، لكل رؤوس الحظيرة النشطة
    الحالية مجتمعة (رقم أقل = كفاءة تحويل أعلى).

    **تنبيهات صادقة**: (1) دقته تعتمد على انتظام تسجيل الوزن بجدول
    "الأوزان" لكل حيوان — رأس بدون وزنين مسجَّلين بالفترة يُستبعد من
    حساب الزيادة (يظهر بـ`animals_with_data` مقابل `animals_total`).
    (2) التكلفة تُحسب بسعر الوحدة *الحالي* للعلف — النظام ما يتتبّع
    تاريخ تغيّر الأسعار بعد (نفس القيد الموثّق بتقرير تكلفة الرأس
    الشهرية، بند 18). (3) الرؤوس المحسوبة هي المسجَّلة بالحظيرة *الآن*،
    مو بالضرورة كل رأس كان فيها طوال الفترة بالكامل."""
    from datetime import datetime, time
    from app.models import Animal
    from app.models.animal_log import AnimalWeight

    range_start = datetime.combine(start_date, time.min)
    range_end = datetime.combine(end_date, time.max)
    movements = (FeedMovement.query
                 .filter_by(barn_id=barn_id, movement_type="out")
                 .filter(FeedMovement.created_at >= range_start, FeedMovement.created_at <= range_end)
                 .all())
    total_feed_kg = sum(movement_kg(m) for m in movements)
    total_feed_cost = sum(m.quantity * (m.feed.unit_price or 0) for m in movements)

    animals = Animal.query.filter_by(barn_id=barn_id, status="active").all()
    total_gain = 0.0
    animals_with_data = 0
    for animal in animals:
        start_w = (AnimalWeight.query.filter(AnimalWeight.animal_id == animal.id, AnimalWeight.date <= start_date)
                   .order_by(AnimalWeight.date.desc()).first())
        end_w = (AnimalWeight.query.filter(AnimalWeight.animal_id == animal.id, AnimalWeight.date <= end_date)
                 .order_by(AnimalWeight.date.desc()).first())
        if start_w and end_w and end_w.id != start_w.id and end_w.weight > start_w.weight:
            total_gain += (end_w.weight - start_w.weight)
            animals_with_data += 1

    return {
        "total_feed_kg": round(total_feed_kg, 2),
        "total_feed_cost": round(total_feed_cost, 2),
        "total_weight_gain_kg": round(total_gain, 2),
        "fcr": round(total_feed_kg / total_gain, 2) if total_gain else None,
        "cost_per_kg_gained": round(total_feed_cost / total_gain, 2) if total_gain else None,
        "animals_with_data": animals_with_data,
        "animals_total": len(animals),
    }


def calculate_fcr_by_animal(*, barn_id: int, start_date: date, end_date: date) -> dict:
    """تفصيل نمو كل رأس بالحظيرة خلال نفس فترة `calculate_fcr` (بند
    إضافي 182) — يرتّب الرؤوس حسب معدل النمو الفعلي (كجم/يوم) لكشف
    الأبطأ نمواً، ويجمّع متوسط النمو حسب السلالة.

    **تنبيه صادق مهم**: هذا مو "FCR فردي" حقيقي — العلف يُستهلك جماعياً
    من نفس المعلف بكل حظيرة، والنظام ما يتتبّع كمية علف كل رأس لحاله
    (يحتاج تقنية تغذية فردية غير متوفرة). البديل الصادق: ترتيب الرؤوس
    حسب معدل نموها الفعلي وهي بنفس ظروف التغذية المشتركة — رأس نما
    أبطأ من زملائه بنفس الحظيرة ونفس العليقة مرشّح للمراجعة (سبب صحي أو
    وراثي)، مو دليل قاطع إنه "يهدر علف أكثر" حرفياً."""
    from app.models import Animal
    from app.models.animal_log import AnimalWeight

    animals = Animal.query.filter_by(barn_id=barn_id, status="active").all()
    rows = []
    for animal in animals:
        start_w = (AnimalWeight.query.filter(AnimalWeight.animal_id == animal.id, AnimalWeight.date <= start_date)
                   .order_by(AnimalWeight.date.desc()).first())
        end_w = (AnimalWeight.query.filter(AnimalWeight.animal_id == animal.id, AnimalWeight.date <= end_date)
                 .order_by(AnimalWeight.date.desc()).first())
        if not start_w or not end_w or end_w.id == start_w.id:
            continue
        days = (end_w.date - start_w.date).days
        if days <= 0:
            continue
        gain = end_w.weight - start_w.weight
        rows.append({
            "animal": animal,
            "breed": animal.breed or "عام/غير محدد",
            "gain_kg": round(gain, 2),
            "days": days,
            "gain_per_day": round(gain / days, 3),
        })

    rows.sort(key=lambda r: r["gain_per_day"])  # الأبطأ نمواً أولاً

    by_breed: dict = {}
    for r in rows:
        by_breed.setdefault(r["breed"], []).append(r["gain_per_day"])
    breed_summary = [
        {"breed": breed, "count": len(values), "avg_gain_per_day": round(sum(values) / len(values), 3)}
        for breed, values in by_breed.items()
    ]
    breed_summary.sort(key=lambda b: b["avg_gain_per_day"])

    return {
        "animals": rows,
        "by_breed": breed_summary,
        "animals_with_data": len(rows),
        "animals_total": len(animals),
    }


HEAT_RECENT_WINDOW_DAYS = 3
HEAT_BASELINE_WINDOW_DAYS = 14
HEAT_DROP_THRESHOLD_PERCENT = 15.0


def heat_fcr_signal(*, barn_id: int, as_of_date: date | None = None) -> dict | None:
    """يربط انخفاض استهلاك العلف بموجة حر بمؤشر THI (بند إضافي 49) —
    يقارن كجم علف/رأس/يوم بآخر أيام حر بمتوسط فترة أساس أهدأ قبلها.
    **توصية فقط يراجعها المالك** (بقرارك الصريح) — ما يشغّل موازِن
    العليقة تلقائياً ولا يعدّل أي وصفة، فقط يقترح مراجعتها.

    **تنبيه صادق**: يفترض عدد رؤوس الحظيرة النشط *الحالي* ثابت طوال
    الفترتين (نفس قيد `calculate_fcr` أعلاه) — تغيّر عدد الرؤوس بمنتصف
    الفترة (بيع/شراء) يشوّه المقارنة."""
    from datetime import datetime, time
    from app.models import Animal, WeatherReading

    as_of = as_of_date or date.today()
    recent_start = as_of - timedelta(days=HEAT_RECENT_WINDOW_DAYS - 1)
    baseline_end = recent_start - timedelta(days=1)
    baseline_start = baseline_end - timedelta(days=HEAT_BASELINE_WINDOW_DAYS - 1)

    animals_count = Animal.query.filter_by(barn_id=barn_id, status="active").count()
    if not animals_count:
        return None

    hot_days = (
        WeatherReading.query.filter(
            WeatherReading.date >= recent_start,
            WeatherReading.date <= as_of,
            WeatherReading.stress_level.in_(("moderate", "severe", "emergency")),
        ).all()
    )
    if not hot_days:
        return None

    def _avg_daily_per_animal(start, end):
        range_start = datetime.combine(start, time.min)
        range_end = datetime.combine(end, time.max)
        movements = FeedMovement.query.filter(
            FeedMovement.barn_id == barn_id,
            FeedMovement.movement_type == "out",
            FeedMovement.created_at >= range_start,
            FeedMovement.created_at <= range_end,
        ).all()
        total = sum(movement_kg(m) for m in movements)
        days = (end - start).days + 1
        return total / days / animals_count

    recent_avg = _avg_daily_per_animal(recent_start, as_of)
    baseline_avg = _avg_daily_per_animal(baseline_start, baseline_end)
    if baseline_avg <= 0 or recent_avg <= 0:
        return None

    drop_pct = round((1 - recent_avg / baseline_avg) * 100, 1)
    if drop_pct < HEAT_DROP_THRESHOLD_PERCENT:
        return None

    worst = max(hot_days, key=lambda r: r.thi)
    return {
        "recent_avg_kg_per_head": round(recent_avg, 3),
        "baseline_avg_kg_per_head": round(baseline_avg, 3),
        "drop_pct": drop_pct,
        "peak_thi": worst.thi,
        "recommendation": (
            f"استهلاك العلف انخفض {drop_pct}% بالحظيرة أثناء إجهاد حراري "
            f"(THI={worst.thi}) مقارنة بمعدلها المعتاد — فكّر بزيادة تركيز "
            f"المركزات بالعليقة (طاقة/بروتين بحجم أصغر) بدل زيادة الكمية "
            f"اللي الحيوان أصلاً مقلّل أكلها. راجع موازِن العليقة لإعادة "
            f"احتساب خلطة مناسبة — القرار والتنفيذ يرجعان للمالك."
        ),
    }


def days_until_stockout(feed: Feed, lookback_days: int = 14) -> float | None:
    """متوسط الاستهلاك اليومي بآخر N يوم، مقسوم على المتوفر حالياً."""
    since = date.today() - timedelta(days=lookback_days)
    consumed = (db.session.query(db.func.coalesce(db.func.sum(FeedMovement.quantity), 0))
                .filter(FeedMovement.feed_id == feed.id, FeedMovement.movement_type == "out",
                        FeedMovement.created_at >= since)
                .scalar())
    if not consumed:
        return None
    avg_daily = consumed / lookback_days
    if avg_daily <= 0:
        return None
    return round((feed.available_qty or 0) / avg_daily, 1)


def days_until_stockout_bulk(feeds: list, lookback_days: int = 14) -> dict:
    """بند إصلاح (فحص شامل سطر بسطر — ميزة العلف) — شاشة "مكوّنات العلف"
    كانت تستدعي `days_until_stockout()` مرة لكل صف (استعلام تجميع
    منفصل لكل مكوّن) — استعلام واحد مجمَّع (GROUP BY feed_id) يجيب
    مجموع الاستهلاك لكل المكوّنات معاً بضربة وحدة، بدل استعلام لكل صف."""
    if not feeds:
        return {}
    since = date.today() - timedelta(days=lookback_days)
    feed_ids = [f.id for f in feeds]
    consumed_by_feed = dict(
        db.session.query(FeedMovement.feed_id, db.func.coalesce(db.func.sum(FeedMovement.quantity), 0))
        .filter(FeedMovement.feed_id.in_(feed_ids), FeedMovement.movement_type == "out",
                FeedMovement.created_at >= since)
        .group_by(FeedMovement.feed_id).all()
    )
    result = {}
    for feed in feeds:
        consumed = consumed_by_feed.get(feed.id)
        if not consumed:
            result[feed.id] = None
            continue
        avg_daily = consumed / lookback_days
        result[feed.id] = round((feed.available_qty or 0) / avg_daily, 1) if avg_daily > 0 else None
    return result
