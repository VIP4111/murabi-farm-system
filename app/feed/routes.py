import math
from datetime import date
from flask import render_template, request, redirect, url_for, flash
from flask_babel import gettext as _
from flask_login import login_required, current_user

from app.feed import feed_bp
from app.feed import feed_service as svc
from app.auth.decorators import require_permission
from app.extensions import db
from app.models import Feed, FeedRation, FeedRationItem, FeedBarnPlan, FeedMovement, Barn, Animal, AuditLog

RATION_INGREDIENT_SLOTS = 6


# ---------- مكوّنات العلف ----------

@feed_bp.route("/items")
@login_required
@require_permission("feed.view")
def items_list():
    items = Feed.query.order_by(Feed.name).all()
    stockout = svc.days_until_stockout_bulk(items)
    return render_template(
        "feed/items_list.html", items=items, stockout=stockout,
        feed_class_labels=Feed.FEED_CLASS_LABELS_AR, category_labels=Feed.FEED_ITEM_CATEGORY_LABELS_AR,
    )


@feed_bp.route("/items/new", methods=["GET", "POST"])
@login_required
@require_permission("feed.manage")
def items_new():
    if request.method == "POST":
        # بند إصلاح (فحص عميق مقسَّم — تدقيق شامل للنماذج) — نفس نمط
        # ثغرات deduct_stock/add_stock المُصلَحة، بس هنا القيمة تُدخَل
        # مباشرة بالسجل عند الإنشاء (رصيد افتتاحي) بدون المرور بأي دالة
        # محمية — كمية سالبة أو سعر سالب كانا يُحفظان بصمت، ويكسران فحص
        # "qty > available" بكل عمليات الخصم اللاحقة (رصيد سالب أصلاً
        # يخلي أي خصم موجب يبان "أكبر من المتوفر" حتى لو معقول).
        from app.core import validation_service
        try:
            validation_service.validate_price(float(request.form.get("available_qty") or 0), field_label=_("الكمية المتوفرة"))
            validation_service.validate_price(float(request.form.get("min_stock_qty") or 0), field_label=_("الحد الأدنى للمخزون"))
            # بند إصلاح (فحص شامل سطر بسطر — ميزة العلف) — كانت هذي
            # الحقول تُحفَظ بلا أي فحص، وقيمة سالبة/غير منطقية بأي وحدة
            # فيها تُفسد بصمت حسابات مُحسِّن الخلطات والحاسبة الغذائية
            # (تكلفة سالبة = "ربح مجاني" وهمي بمعادلة المُحسِّن، ونسبة
            # خارج 0-100 تكسر أي حساب لاحق يعتمد عليها).
            if request.form.get("unit_price"):
                validation_service.validate_price(float(request.form["unit_price"]), field_label=_("سعر الوحدة"))
            if request.form.get("unit_weight_kg"):
                validation_service.validate_price(float(request.form["unit_weight_kg"]), field_label=_("وزن الوحدة"))
            if request.form.get("energy_kcal_per_kg"):
                validation_service.validate_price(float(request.form["energy_kcal_per_kg"]), field_label=_("الطاقة"))
            for field, label in (("protein_percent", _("نسبة البروتين")), ("fiber_percent", _("نسبة الألياف")),
                                  ("calcium_percent", _("نسبة الكالسيوم")), ("phosphorus_percent", _("نسبة الفوسفور"))):
                if request.form.get(field):
                    validation_service.validate_percent(float(request.form[field]), field_label=label)
        except ValueError as e:
            flash(str(e), "error")
            return redirect(url_for("feed.items_new"))
        item = Feed(
            name=request.form["name"], category=request.form.get("category"),
            feed_class=request.form.get("feed_class") or None,
            contains_high_copper=bool(request.form.get("contains_high_copper")),
            protein_percent=float(request.form["protein_percent"]) if request.form.get("protein_percent") else None,
            energy_kcal_per_kg=float(request.form["energy_kcal_per_kg"]) if request.form.get("energy_kcal_per_kg") else None,
            fiber_percent=float(request.form["fiber_percent"]) if request.form.get("fiber_percent") else None,
            calcium_percent=float(request.form["calcium_percent"]) if request.form.get("calcium_percent") else None,
            phosphorus_percent=float(request.form["phosphorus_percent"]) if request.form.get("phosphorus_percent") else None,
            unit=request.form.get("unit") if request.form.get("unit") in Feed.UNITS else "كجم",
            unit_weight_kg=float(request.form["unit_weight_kg"]) if request.form.get("unit_weight_kg") else None,
            unit_price=float(request.form["unit_price"]) if request.form.get("unit_price") else None,
            available_qty=float(request.form.get("available_qty") or 0),
            min_stock_qty=float(request.form.get("min_stock_qty") or 0),
            notes=request.form.get("notes"),
        )
        db.session.add(item)
        db.session.commit()
        flash(_("تمت إضافة مكوّن العلف"), "success")
        return redirect(url_for("feed.items_list"))
    return render_template(
        "feed/item_form.html",
        feed_classes=Feed.FEED_CLASSES, feed_class_labels=Feed.FEED_CLASS_LABELS_AR, units=Feed.UNITS,
        category_labels=Feed.FEED_ITEM_CATEGORY_LABELS_AR,
    )


@feed_bp.route("/items/<int:item_id>/edit", methods=["GET", "POST"])
@login_required
@require_permission("feed.manage")
def items_edit(item_id):
    item = Feed.query.get_or_404(item_id)
    if request.method == "POST":
        from app.core import validation_service
        try:
            validation_service.validate_price(float(request.form.get("available_qty") or 0), field_label=_("الكمية المتوفرة"))
            validation_service.validate_price(float(request.form.get("min_stock_qty") or 0), field_label=_("الحد الأدنى للمخزون"))
            if request.form.get("unit_price"):
                validation_service.validate_price(float(request.form["unit_price"]), field_label=_("سعر الوحدة"))
            if request.form.get("unit_weight_kg"):
                validation_service.validate_price(float(request.form["unit_weight_kg"]), field_label=_("وزن الوحدة"))
            if request.form.get("energy_kcal_per_kg"):
                validation_service.validate_price(float(request.form["energy_kcal_per_kg"]), field_label=_("الطاقة"))
            for field, label in (("protein_percent", _("نسبة البروتين")), ("fiber_percent", _("نسبة الألياف")),
                                  ("calcium_percent", _("نسبة الكالسيوم")), ("phosphorus_percent", _("نسبة الفوسفور"))):
                if request.form.get(field):
                    validation_service.validate_percent(float(request.form[field]), field_label=label)
        except ValueError as e:
            flash(str(e), "error")
            return redirect(url_for("feed.items_edit", item_id=item.id))
        item.name = request.form["name"]
        item.category = request.form.get("category")
        item.feed_class = request.form.get("feed_class") or None
        item.contains_high_copper = bool(request.form.get("contains_high_copper"))
        item.protein_percent = float(request.form["protein_percent"]) if request.form.get("protein_percent") else None
        item.energy_kcal_per_kg = float(request.form["energy_kcal_per_kg"]) if request.form.get("energy_kcal_per_kg") else None
        item.fiber_percent = float(request.form["fiber_percent"]) if request.form.get("fiber_percent") else None
        item.calcium_percent = float(request.form["calcium_percent"]) if request.form.get("calcium_percent") else None
        item.phosphorus_percent = float(request.form["phosphorus_percent"]) if request.form.get("phosphorus_percent") else None
        item.unit = request.form.get("unit") if request.form.get("unit") in Feed.UNITS else "كجم"
        item.unit_weight_kg = float(request.form["unit_weight_kg"]) if request.form.get("unit_weight_kg") else None
        item.unit_price = float(request.form["unit_price"]) if request.form.get("unit_price") else None
        item.available_qty = float(request.form.get("available_qty") or 0)
        item.min_stock_qty = float(request.form.get("min_stock_qty") or 0)
        item.notes = request.form.get("notes")
        db.session.commit()
        flash(_("تم تحديث مكوّن العلف"), "success")
        return redirect(url_for("feed.items_list"))
    return render_template(
        "feed/item_form.html", item=item,
        feed_classes=Feed.FEED_CLASSES, feed_class_labels=Feed.FEED_CLASS_LABELS_AR, units=Feed.UNITS,
        category_labels=Feed.FEED_ITEM_CATEGORY_LABELS_AR,
    )


# ---------- الوصفات ----------

@feed_bp.route("/rations")
@login_required
@require_permission("feed.view")
def rations_list():
    rations = FeedRation.query.order_by(FeedRation.name).all()
    profiles = {r.id: svc.ration_profile(r) for r in rations if r.items}
    return render_template("feed/rations_list.html", rations=rations, profiles=profiles)


@feed_bp.route("/rations/new", methods=["GET", "POST"])
@login_required
@require_permission("feed.manage")
def rations_new():
    if request.method == "POST":
        from app.models import FarmSettings

        ration = FeedRation(
            name=request.form["name"], purpose=request.form.get("purpose") or None,
            notes=request.form.get("notes"),
        )
        db.session.add(ration)
        db.session.flush()
        for i in range(RATION_INGREDIENT_SLOTS):
            feed_id = request.form.get(f"feed_id_{i}")
            percent = request.form.get(f"percent_{i}")
            if feed_id and percent:
                db.session.add(FeedRationItem(ration_id=ration.id, feed_id=int(feed_id), percent=float(percent)))
        db.session.flush()
        db.session.expire(ration, ["items"])

        override_reason = request.form.get("ratio_override_reason") or None
        ratio_warning = svc.ca_phosphorus_warning(svc.ration_profile(ration), FarmSettings.get()) if ration.items else None
        if ratio_warning and not override_reason:
            db.session.rollback()
            flash(_("%(msg)s اكتب سبب التجاوز بالحقل المخصص لو متأكد.", msg=ratio_warning["message"]), "warning")
            return redirect(url_for("feed.rations_new"))
        if ratio_warning and override_reason:
            db.session.add(AuditLog(
                actor_user_id=current_user.id, action="feed.ca_phosphorus_override",
                entity_type="FeedRation", entity_id=ration.id,
                details=f"نسبة {ratio_warning['ratio']}:1 — {override_reason}",
            ))

        db.session.add(AuditLog(actor_user_id=current_user.id, action="feed_ration.create",
                                 entity_type="FeedRation", entity_id=ration.id))
        db.session.commit()
        flash(_("تمت إضافة الوصفة"), "success")
        return redirect(url_for("feed.ration_detail", ration_id=ration.id))
    return render_template(
        "feed/ration_form.html",
        feeds=Feed.query.filter_by(status="active").order_by(Feed.name).all(),
        slots=range(RATION_INGREDIENT_SLOTS),
    )


@feed_bp.route("/rations/<int:ration_id>")
@login_required
@require_permission("feed.view")
def ration_detail(ration_id):
    ration = FeedRation.query.get_or_404(ration_id)
    profile = svc.ration_profile(ration) if ration.items else None
    return render_template("feed/ration_detail.html", ration=ration, profile=profile)


# ---------- خطط تغذية الحظائر ----------

@feed_bp.route("/barn-plans")
@login_required
@require_permission("feed.view")
def barn_plans_list():
    plans = FeedBarnPlan.query.order_by(FeedBarnPlan.start_date.desc()).all()
    return render_template("feed/barn_plans_list.html", plans=plans)


@feed_bp.route("/barn-plans/new", methods=["GET", "POST"])
@login_required
@require_permission("feed.manage")
def barn_plans_new():
    if request.method == "POST":
        from app.models import FarmSettings

        barn_id = int(request.form["barn_id"])
        ration = FeedRation.query.get_or_404(int(request.form["ration_id"]))
        start_date_ = date.fromisoformat(request.form["start_date"])
        end_date_ = date.fromisoformat(request.form["end_date"]) if request.form.get("end_date") else None
        override_reason = request.form.get("increase_override_reason") or None

        # بند إصلاح (فحص عميق — قسم الأعلاف) — `daily_qty_per_animal_kg`
        # ما كان عليها أي تحقق، عكس نفس الحقل بحاسبة العلف الفردية —
        # قيمة سالبة أو صفرية كانت تُحفظ بصمت وتنكسر بها تكلفة الرأس
        # اليومية المحسوبة منها مباشرة (`current_barn_daily_cost_per_head`)
        # وتقارير التكلفة الشهرية اللي تعتمد عليها. وتاريخ نهاية أقدم
        # من تاريخ البداية (خطأ إدخال شائع بحقلي تاريخ منفصلين) كان يمر
        # بصمت أيضاً، يخلي الخطة "منتهية قبل ما تبدأ" فعلياً.
        from app.core import validation_service
        try:
            daily_qty = float(request.form["daily_qty_per_animal_kg"])
            validation_service.validate_price(daily_qty, field_label=_("الكمية اليومية للرأس"))
            if daily_qty <= 0:
                raise ValueError(_("الكمية اليومية للرأس لازم تكون رقماً موجباً أكبر من صفر."))
            if end_date_ and end_date_ < start_date_:
                raise ValueError(_("تاريخ نهاية الخطة ما يقدر يكون قبل تاريخ بدايتها."))
        except ValueError as e:
            flash(str(e), "error")
            return redirect(url_for("feed.barn_plans_new"))

        warning = svc.concentrate_increase_warning(
            barn_id=barn_id, new_ration=ration, new_start_date=start_date_, fs=FarmSettings.get(),
        )
        if warning and not override_reason:
            flash(_("%(msg)s اكتب سبب التجاوز بالحقل المخصص لو متأكد.", msg=warning["message"]), "warning")
            return redirect(url_for("feed.barn_plans_new"))
        if warning and override_reason:
            db.session.add(AuditLog(
                actor_user_id=current_user.id, action="feed.concentrate_increase_override",
                entity_type="FeedBarnPlan", details=f"{warning['prior_percent']}% → {warning['new_percent']}% — {override_reason}",
            ))

        plan = FeedBarnPlan(
            barn_id=barn_id,
            ration_id=ration.id,
            daily_qty_per_animal_kg=daily_qty,
            start_date=start_date_,
            end_date=end_date_,
            notes=request.form.get("notes"),
        )
        db.session.add(plan)
        db.session.commit()
        flash(_("تمت إضافة خطة التغذية"), "success")
        return redirect(url_for("feed.barn_plans_list"))
    return render_template(
        "feed/barn_plan_form.html",
        barns=Barn.query.order_by(Barn.barn_name).all(),
        rations=FeedRation.query.order_by(FeedRation.name).all(),
    )


# ---------- حركة المخزون ----------

@feed_bp.route("/purchase", methods=["GET", "POST"])
@login_required
@require_permission("feed.manage")
def purchase_new():
    """شراء علف موحّد (بند إضافي 203) — يزيد المخزون ويسجّل العملية
    المالية بضغطة وحدة، بدل ما تدخل من "حركة المخزون" و"المالية" كل
    مرة لحالها. يحتاج صلاحية إدارة العلف **و** المالية معاً — أي زيادة
    مخزون مربوطة هنا بمبلغ فعلي يخرج من حساب المزرعة."""
    if not current_user.has_permission("finance.full.manage"):
        flash(_("تحتاج صلاحية إدارة المالية كمان عشان تسجّل شراء (يُنشئ عملية مالية)."), "error")
        return redirect(url_for("feed.items_list"))
    if request.method == "POST":
        feed = Feed.query.get_or_404(int(request.form["feed_id"]))
        try:
            from app.core.stock_purchase_service import record_purchase
            record_purchase(
                kind="feed", item=feed,
                quantity=float(request.form["quantity"]),
                unit_price=float(request.form["unit_price"]),
                purchase_date=date.fromisoformat(request.form["date"]),
                invoice_file=request.files.get("invoice_file"),
                note=request.form.get("note"), created_by_id=current_user.id,
            )
        except ValueError as e:
            flash(str(e), "error")
            return redirect(url_for("feed.purchase_new"))
        flash(_("تم تسجيل الشراء — زاد المخزون وانسجلت العملية المالية معاً"), "success")
        return redirect(url_for("feed.items_list"))
    return render_template(
        "feed/purchase_form.html",
        feeds=Feed.query.filter_by(status="active").order_by(Feed.name).all(),
    )


@feed_bp.route("/movements")
@login_required
@require_permission("feed.view")
def movements_list():
    rows = FeedMovement.query.order_by(FeedMovement.created_at.desc()).limit(200).all()
    return render_template("feed/movements_list.html", rows=rows)


@feed_bp.route("/movements/new", methods=["GET", "POST"])
@login_required
@require_permission("feed.manage")
def movements_new():
    if request.method == "POST":
        feed = Feed.query.get_or_404(int(request.form["feed_id"]))
        try:
            svc.record_movement(
                feed=feed, movement_type=request.form["movement_type"],
                quantity=float(request.form["quantity"]),
                barn_id=request.form.get("barn_id") or None,
                animal_id=request.form.get("animal_id") or None,
                note=request.form.get("note"), created_by_id=current_user.id,
            )
        except ValueError as e:
            flash(str(e), "error")
            return redirect(url_for("feed.movements_new"))
        flash(_("تم تسجيل حركة المخزون"), "success")
        return redirect(url_for("feed.movements_list"))
    return render_template(
        "feed/movement_form.html",
        feeds=Feed.query.filter_by(status="active").order_by(Feed.name).all(),
        barns=Barn.query.order_by(Barn.barn_name).all(),
        animals=Animal.query.order_by(Animal.animal_no).all(),
    )


# ---------- معدل التحويل الغذائي FCR (بند إضافي، 2026-07-24) ----------

@feed_bp.route("/fcr", methods=["GET", "POST"])
@login_required
@require_permission("feed.view")
def fcr_report():
    result = None
    animal_breakdown = None
    barn_id = None
    start_date = None
    end_date = None
    if request.method == "POST":
        barn_id = int(request.form["barn_id"])
        start_date = date.fromisoformat(request.form["start_date"])
        end_date = date.fromisoformat(request.form["end_date"])
        result = svc.calculate_fcr(barn_id=barn_id, start_date=start_date, end_date=end_date)
        animal_breakdown = svc.calculate_fcr_by_animal(barn_id=barn_id, start_date=start_date, end_date=end_date)

    return render_template(
        "feed/fcr_report.html",
        barns=Barn.query.order_by(Barn.barn_name).all(),
        result=result, animal_breakdown=animal_breakdown,
        barn_id=barn_id, start_date=start_date, end_date=end_date,
        today=date.today().isoformat(),
    )


# ---------- موازِن العليقة التلقائي (بند إضافي، 2026-07-24) ----------

@feed_bp.route("/optimizer", methods=["GET", "POST"])
@login_required
@require_permission("feed.view")
def optimizer():
    result = None
    requirement = None
    selected_animal = None
    current_daily_cost = None
    daily_savings = None
    if request.method == "POST":
        animal_id = request.form.get("animal_id")
        state = request.form.get("state")
        if animal_id:
            selected_animal = Animal.query.get(int(animal_id))
            weight = selected_animal.weight
            if not state:
                state = svc.infer_physiological_state(selected_animal)
        else:
            weight = float(request.form["weight"])
            state = state or "maintenance"

        if weight:
            age_days = (date.today() - selected_animal.birth_date).days if selected_animal and selected_animal.birth_date else None
            requirement = svc.daily_requirement(weight_kg=weight, state=state, age_days=age_days)
            usable_feeds = Feed.query.filter_by(status="active").all()
            result = svc.optimize_blend(requirement=requirement, feeds=usable_feeds)
            barn_id = selected_animal.barn_id if selected_animal else None
            current_daily_cost = svc.current_barn_daily_cost_per_head(barn_id)
            if current_daily_cost is not None and result and result.get("feasible"):
                daily_savings = round(current_daily_cost - result["total_daily_cost"], 3)
        else:
            flash(_("الحيوان المختار ما له وزن مسجّل — أدخل وزن يدوي"), "error")

    return render_template(
        "feed/optimizer.html",
        animals=Animal.query.filter_by(status="active").order_by(Animal.animal_no).all(),
        states=svc.PHYSIOLOGICAL_TARGETS.keys(), state_labels=svc.STATE_LABELS_AR,
        requirement=requirement, result=result, selected_animal=selected_animal,
        current_daily_cost=current_daily_cost, daily_savings=daily_savings,
    )


# ---------- خلطتي: عليقة قطيع من الأصناف الموجودة (بند إضافي 215) ----------

def _positive_number(raw: str | None, *, allow_zero: bool = False) -> float | None:
    """رقم من الفورم: فاضي = None، وغير الصالح يرفع ValueError."""
    if raw is None or not raw.strip():
        return None
    value = float(raw)
    if not math.isfinite(value) or value < 0 or (value == 0 and not allow_zero):
        raise ValueError(raw)
    return value


@feed_bp.route("/my-mix", methods=["GET", "POST"])
@login_required
@require_permission("feed.view")
def my_mix():
    feeds = Feed.query.filter_by(status="active").order_by(Feed.name).all()
    states = list(svc.PHYSIOLOGICAL_TARGETS.keys())
    result = None
    reason = None
    tips = []
    excluded = []
    factor = 1.0  # مضاعف الكمية اللي يزيدها النظام (بند إضافي 222)
    skipped = []
    requirement = None
    rejected = None
    auto_filled = False

    if request.method == "POST":
        selected_ids = set(request.form.getlist("feed_ids"))
        selected = [f for f in feeds if str(f.id) in selected_ids]
        mode = "manual" if request.form.get("mode") == "manual" else "economic"
        state = request.form.get("state") if request.form.get("state") in states else "maintenance"
        try:
            heads = int(request.form.get("heads", ""))
            weight = _positive_number(request.form.get("weight"))
            if heads < 1 or weight is None:
                raise ValueError("heads/weight")
            if not 5 <= weight <= 150:
                raise OverflowError("weight")
            typed_prices = {f.id: _positive_number(request.form.get(f"price_{f.id}")) for f in selected}
            # بند إضافي 221 — السعر بالكيلو أو بالكيس (ونعرف كم كيلو بالكيس)
            bag_kg = {f.id: _positive_number(request.form.get(f"bagkg_{f.id}")) for f in selected}
            by_bag = {f.id for f in selected if request.form.get(f"unit_{f.id}") == "bag"}
            no_weight = [f.name for f in selected if f.id in by_bag and typed_prices[f.id] is not None and not bag_kg[f.id]]
            if no_weight:
                raise LookupError("bag")
            typed_kg_price = {
                f.id: (typed_prices[f.id] / bag_kg[f.id] if f.id in by_bag else typed_prices[f.id])
                if typed_prices[f.id] is not None else None
                for f in selected
            }
            percents = {f.id: _positive_number(request.form.get(f"percent_{f.id}"), allow_zero=True) for f in selected}
            proteins = {f.id: _positive_number(request.form.get(f"protein_{f.id}"), allow_zero=True) for f in selected}
            if any(v is not None and v > 100 for v in proteins.values()):
                raise ValueError("protein")
        except LookupError:
            reason = _("اكتب كم كيلو بالكيس لـ: %(names)s", names="، ".join(no_weight))
        except OverflowError:
            reason = _("وزن الرأس الواحد لازم يكون بين 5 و150 كيلو — لا تكتب وزن القطيع كله.")
        except ValueError:
            reason = _("تأكد من الأرقام: عدد الرؤوس والوزن لازم أكبر من صفر، وما فيه رقم سالب.")
        else:
            if not selected:
                reason = _("علّم على الأصناف الموجودة عندك أولاً.")
            else:
                prices = {}
                saved = []
                for f in selected:
                    prices[f.id] = svc.price_per_kg(f)
                    typed = typed_kg_price[f.id]  # سعر الكيلو اللي كتبته (محوَّل من الكيس لو اخترت كيس)
                    if typed is not None:
                        prices[f.id] = typed
                        # الصنف وحدته كيس/ربطة وما نعرف وزنها: نحفظ وزن الكيس اللي كتبته
                        if not svc.kg_per_unit(f) and f.id in by_bag and bag_kg[f.id]:
                            f.unit_weight_kg = bag_kg[f.id]
                        unit_kg = svc.kg_per_unit(f)
                        new_price = round(typed * unit_kg, 3) if unit_kg else None
                        # الوحدة والمخزون ما نغيّرهم أبداً — بس سعر الوحدة
                        if new_price is not None and new_price != f.unit_price and current_user.has_permission("feed.manage"):
                            db.session.add(AuditLog(
                                actor_user_id=current_user.id, action="feed.price_set",
                                entity_type="Feed", entity_id=f.id, details=f"{f.name}: {f.unit_price} -> {new_price}",
                            ))
                            f.unit_price = new_price
                            saved.append(f.name)
                # تعديل البروتين من نفس الشاشة (بند إضافي 219)
                changed = []
                if current_user.has_permission("feed.manage"):
                    for f in selected:
                        value = proteins[f.id]
                        if value is not None and value != f.protein_percent:
                            db.session.add(AuditLog(
                                actor_user_id=current_user.id, action="feed.protein_set",
                                entity_type="Feed", entity_id=f.id, details=f"{f.name}: {f.protein_percent} -> {value}",
                            ))
                            f.protein_percent = value
                            changed.append(f.name)
                if saved or changed:
                    db.session.commit()
                if saved:
                    flash(_("تم حفظ سعر: %(names)s", names="، ".join(saved)), "success")
                if changed:
                    flash(_("تم حفظ البروتين: %(names)s", names="، ".join(changed)), "success")

                requirement = svc.daily_requirement(weight_kg=weight, state=state)
                requirement["weight_kg"] = weight  # عشان حد الكمية الآمن
                shares = None
                if mode == "economic":
                    solved = svc.solve_with_quantity(
                        requirement,
                        lambda f: svc.economic_mix(requirement=requirement, feeds=selected, prices=prices, factor=f),
                        cost_per_kg=lambda res: sum(share * prices[feed.id] for feed, share in res["shares"]),
                    )
                    shares, reason, skipped = solved.get("shares"), solved.get("reason"), solved["skipped"]
                    tips, factor = solved.get("tips", []), solved.get("factor", 1.0)
                elif all(v is None for v in percents.values()):
                    # ما كتب نسب — النظام يحطها (أقرب شي للتساوي ويحقق الاحتياج)
                    wanted = {f.id: 1 / len(selected) for f in selected}
                    # بند إضافي 219 — بدون نسب منك: نخلي البروتين قريب من المطلوب
                    # (الزيادة صويا على الفاضي)، ولو ما ضبطت نرجع للحد الأعلى.
                    # نجرّب كل الكميات بنسب "رشيقة" (بروتين قريب من المطلوب) أولاً،
                    # وبعدها بدون هالقيد لو ما انحلّت.
                    solved = svc.solve_with_quantity(requirement, lambda f: svc.suggest_mix(
                        requirement=requirement, feeds=selected, wanted=wanted, factor=f,
                        max_protein=requirement["target_protein_percent"] / f + 1))
                    if "reason" in solved:
                        solved = svc.solve_with_quantity(requirement, lambda f: svc.suggest_mix(
                            requirement=requirement, feeds=selected, wanted=wanted, factor=f))
                    if "percents" in solved:
                        factor = solved.get("factor", 1.0)
                        shares = [(f, solved["percents"][f.id] / 100) for f in selected if solved["percents"].get(f.id)]
                        auto_filled = True
                    else:
                        reason, tips = solved["reason"], solved.get("tips", [])
                else:
                    total = sum(v or 0 for v in percents.values())
                    problems = []
                    if abs(total - 100) > 0.5:
                        problems.append(_("مجموع النسب لازم يكون 100 — مجموعها الحين %(total)s.", total=f"{total:g}"))
                    mine = [(f, percents[f.id] / total) for f in selected if percents[f.id]] if total else []
                    if mine:
                        factor = svc.needed_factor(requirement, mine)  # نعوّض النقص بالكمية لو يكفي
                        problems += svc.check_mix(requirement=requirement, shares=mine, factor=factor)
                    if problems:
                        factor = 1.0
                        wanted_mine = {f.id: x for f, x in mine}
                        solved = svc.solve_with_quantity(requirement, lambda f: svc.suggest_mix(
                            requirement=requirement, feeds=selected, wanted=wanted_mine, factor=f))
                        suggested = solved.get("percents")
                        suggested_factor = solved.get("factor", 1.0)
                        rejected = {"problems": problems, "reason": solved.get("reason"), "tips": solved.get("tips", []), "rows": [
                            {"feed": f, "mine": percents[f.id] or 0, "percent": suggested.get(f.id, 0),
                             "kg_per_head": round(suggested.get(f.id, 0) / 100 * requirement["daily_dry_matter_kg"] * suggested_factor, 3)}
                            for f in selected
                        ] if suggested else []}
                    else:
                        shares = mine
                if shares:
                    result = svc.group_mix_result(requirement=requirement, shares=shares, prices=prices, heads=heads, factor=factor)
                    excluded = svc.explain_exclusions(
                        requirement=requirement, selected=selected, shares=shares, prices=prices, factor=factor,
                        mode="economic" if mode == "economic" else ("auto" if auto_filled else "percents"))

    return render_template(
        "feed/my_mix.html",
        feeds=feeds, saved_prices={f.id: svc.price_per_kg(f) for f in feeds},
        roughage_ids={f.id for f in feeds if svc.is_roughage(f)},
        states=states, state_labels=svc.STATE_LABELS_AR,
        requirement=requirement, result=result, reason=reason, tips=tips, skipped=skipped,
        rejected=rejected, auto_filled=auto_filled, excluded=excluded,
    )


# ---------- حاسبة الاحتياج اليومي ----------

@feed_bp.route("/calculator", methods=["GET", "POST"])
@login_required
@require_permission("feed.view")
def calculator():
    result = None
    recommendations = None
    selected_animal = None
    if request.method == "POST":
        animal_id = request.form.get("animal_id")
        state = request.form.get("state")
        if animal_id:
            selected_animal = Animal.query.get(int(animal_id))
            weight = selected_animal.weight
            if not state:
                state = svc.infer_physiological_state(selected_animal)
        else:
            weight = float(request.form["weight"])
            state = state or "maintenance"

        if weight:
            age_days = (date.today() - selected_animal.birth_date).days if selected_animal and selected_animal.birth_date else None
            result = svc.daily_requirement(weight_kg=weight, state=state, age_days=age_days)
            recommendations = svc.recommend_rations(requirement=result)
        else:
            flash(_("الحيوان المختار ما له وزن مسجّل — أدخل وزن يدوي"), "error")

    return render_template(
        "feed/calculator.html",
        animals=Animal.query.filter_by(status="active").order_by(Animal.animal_no).all(),
        states=svc.PHYSIOLOGICAL_TARGETS.keys(), state_labels=svc.STATE_LABELS_AR,
        result=result, recommendations=recommendations, selected_animal=selected_animal,
    )


# ---------- تقرير علف الحظيرة المفصَّل حسب الفئة (بند إضافي 218) ----------

@feed_bp.route("/barn-report")
@login_required
@require_permission("feed.view")
def barn_report():
    """تقرير مستقل بقسم العلف (كان الحساب مدفوناً جوا تفاصيل مهمة
    "وجبة علف" التلقائية بس) — يعرض احتياج كل حظيرة **مفصَّلاً حسب
    الفئة** (نمو، حمل متأخر، رضاعة، فحل بخدمة فعلية، عادي، مواليد على
    حليب أمهاتهم) بدل رقم إجمالي واحد يخفي التفاصيل."""
    barn_id = request.args.get("barn_id", type=int)
    result = None
    barn = None
    if barn_id:
        barn = Barn.query.get_or_404(barn_id)
        result = svc.barn_daily_blend(barn_id=barn_id)
    return render_template(
        "feed/barn_report.html",
        barns=Barn.query.order_by(Barn.barn_name).all(),
        barn=barn, result=result, state_labels=svc.STATE_LABELS_AR,
    )
