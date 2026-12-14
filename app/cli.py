import click
from app.extensions import db
from app.models import Role, Permission, User, ServiceToggle, DiseaseType, Symptom, DiseaseSymptomLink, DailyTaskTemplate, EmergencySymptom, ChecklistItem, Feed, Task
from app.permissions_registry import PERMISSIONS, DEFAULT_ROLES
from app.disease_library_data import DISEASE_LIBRARY_V2, DISEASE_ALIAS_MAP

# مهام يومية ثابتة افتراضية (بند إضافي 107) — كانت مكتوبة بالكود مباشرة
# بـdaily_task_service._rule_definitions قبل هذا البند؛ صارت بيانات
# بقاعدة البيانات، قابلة للتعديل من شاشة "مهام العامل التلقائية" بدون
# أي تعديل كود.
DEFAULT_DAILY_TASK_TEMPLATES = [
    ("🧹 تنظيف المعالف والحظائر", "راجع جفاف الأرضية والتهوية والزحام، ونظّف المعالف والمشارب."),
    ("💧 فحص الماء والأملاح", "تأكد من نظافة المشارب وتوفر ماء نظيف وأملاح مناسبة طوال اليوم."),
    ("🔍 فحص يومي للقطيع", "افحص الشهية والاجترار والحركة والتنفس والبراز والعرج والجروح بكل الحظائر."),
]


DEFAULT_SERVICES = [
    ("crm", "إدارة العملاء (CRM)", "يحتاج: بيانات العملاء الأساسية (اسم، جوال) قبل تسجيل أول عملية بيع."),
    ("multi_branch", "تعدد الفروع", "يحتاج: اسم كل فرع وموقعه. التقارير تصير موحّدة لك تلقائياً."),
    ("multi_language", "لغات إضافية للعمال", "يحتاج: تحديد لغة كل عامل من ملفه الشخصي (عربي/إنجليزي/أمهرية/هندية)."),
    ("suppliers", "إدارة الموردين والمشتريات", "يحتاج: تسجيل بيانات كل مورد قبل ربط فواتير الشراء به."),
    ("genetics", "الأنساب والقيمة الوراثية", "يحتاج: تعبئة الأب والأم لكل حيوان قدر الإمكان لدقة أفضل."),
    # بند إضافي 123 — تسجيل دخول سريع للتجربة/التطوير بس. تحذير أمني
    # صريح بالنشرة نفسها لأن الفحص الخادمي بـ`auth.quick_login` يرفض
    # الطلب لو الخدمة موقوفة، بس القرار بالتفعيل يبقى للمالك.
    ("dev_quick_login", "تسجيل دخول سريع (وضع تجربة)",
     "⚠️ تحذير أمني: يعرض قائمة كل الحسابات على شاشة الدخول ويدخل بضغطة وحدة بدون كلمة مرور. "
     "للتجربة أو التطوير فقط — لا تفعّلها على موقع حقيقي يستخدمه فريقك."),
]

# قائمة أمراض شائعة بالأغنام والماعز (بند إضافي، 2026-07-23) — أسماء
# معروفة فقط لتسريع الإدخال، بدون أي علاج أو جرعة. نقطة بداية معقولة،
# قابلة للتوسيع بالكامل من شاشة "الأمراض الشائعة" لاحقاً بدون كود.
DEFAULT_DISEASE_TYPES = [
    "التهاب الضرع", "الجرب", "الديدان المعوية", "الإسهال", "الالتهاب الرئوي",
    "التسمم الدموي المعوي", "الحمى القلاعية", "تعفن الظلف", "التهاب الملتحمة",
    "الجدري", "الكزاز", "نقص الكالسيوم",
]

# شجرة القرار التشخيصية (بند إضافي، 2026-07-24) — روابط مرض↔عرض معروفة
# ومنشورة بمراجع صحة الحيوان الأساسية (نفس مستوى "قائمة أمراض شائعة"
# الموجودة أصلاً)، الوزن (1-3) يعكس قوة الدلالة: 3=دليل قوي مميّز،
# 2=شائع، 1=محتمل/مصاحب. **مرجع مطابقة أنماط للمساعدة بترتيب الاحتمالات
# بس** — الحالة تبقى "مفتوحة" لين ما يراجعها الدكتور فعلياً ويوثّق
# تعافي (نفس قاعدة 12.3 الموجودة أصلاً، `Disease.status`).
DEFAULT_SYMPTOMS_PRIMARY = [
    "حرارة", "إسهال", "عرج", "سعال وصعوبة تنفس", "تورم أو احمرار بالضرع",
    "حكة وتساقط شعر", "تقرحات بالفم أو القوائم", "إفرازات من العين",
    "تيبّس بالعضلات وتشنجات", "ضعف عام وعدم قدرة على الوقوف",
    "بثور أو حبوب على الجلد", "فقدان وزن رغم الأكل",
    # عرض طوارئ (بند إضافي 51) — اسمه محجوز حرفياً بمنطق
    # health_service.EMERGENCY_SYMPTOMS، أي تعديل بالنص يكسر الربط.
    "عمى مفاجئ / عتامة العين",
]

DISEASE_SYMPTOMS = {
    "التهاب الضرع": [("تورم أو احمرار بالضرع", 3), ("حرارة", 2), ("انخفاض إنتاج الحليب المفاجئ", 3), ("تكتل أو تغيّر قوام الحليب", 2)],
    "الجرب": [("حكة وتساقط شعر", 3), ("تقشّر بالجلد", 2), ("فقدان وزن رغم الأكل", 1)],
    "الديدان المعوية": [("فقدان وزن رغم الأكل", 3), ("إسهال", 2), ("شحوب الأغشية المخاطية", 2), ("انتفاخ بالبطن", 1)],
    "الإسهال": [("إسهال", 3), ("ضعف عام وعدم قدرة على الوقوف", 1), ("جفاف", 2)],
    "الالتهاب الرئوي": [("سعال وصعوبة تنفس", 3), ("حرارة", 2), ("إفرازات من الأنف", 2), ("ضعف عام وعدم قدرة على الوقوف", 1)],
    "التسمم الدموي المعوي": [("إسهال", 2), ("دم بالبراز", 3), ("انتفاخ بالبطن", 2), ("ضعف حاد مفاجئ", 3)],
    "الحمى القلاعية": [("تقرحات بالفم أو القوائم", 3), ("حرارة", 2), ("سيلان لعاب زائد", 3), ("عرج", 2)],
    "تعفن الظلف": [("عرج", 3), ("رائحة كريهة من الظلف", 3), ("احمرار أو تورم بين الأصابع", 2)],
    "التهاب الملتحمة": [("إفرازات من العين", 3), ("احمرار العين", 3), ("تورّم الجفن", 1)],
    "الجدري": [("بثور أو حبوب على الجلد", 3), ("حرارة", 2), ("تقرحات بالفم أو القوائم", 1)],
    "الكزاز": [("تيبّس بالعضلات وتشنجات", 3), ("صرير أسنان وصعوبة فتح الفم", 3), ("حساسية زائدة للصوت أو اللمس", 2)],
    "نقص الكالسيوم": [("ضعف عام وعدم قدرة على الوقوف", 3), ("حديث الولادة", 2), ("برودة الأطراف", 2)],
}

# عرض "إجباري" لكل مرض (بند إضافي 137) — قبل هذا البند محرك التشخيص
# الموزون (بند 127) كان يدعم `is_required`/`is_exclusionary` بالكود
# بدون أي مرض فعلياً يستخدمهما (0 من 52 مرض) — يعني مرحلة "الجزاء عند
# غياب عرض حاسم" كانت معطّلة صامتة لكل الأمراض. هذي قائمة اجتهادية
# مبنية على معرفة بيطرية عامة معروفة (العرض الأكثر تحديداً/تشخيصاً لكل
# مرض من العشرة أمراض "الأساسية" الأكثر اكتمالاً بالبيانات) — **مو
# توصية بيطرية معتمدة لمزرعتك تحديداً**، راجعها مع طبيبك وعدّلها من
# شاشة "ربط الأعراض" لو رأى تصنيفاً مختلفاً. تعمّدت استثناء "التسمم
# الدموي المعوي" — عرضه الأكيد يتفاوت بشدة بين الشكل فوق الحاد (موت
# مفاجئ بدون أعراض) والحاد (إسهال دموي)، ما فيه عرض واحد آمن يُلزَم به."""
REQUIRED_SYMPTOM_UPDATES = {
    "التهاب الضرع": "تورم أو احمرار بالضرع",
    "الجرب": "حكة وتساقط شعر",
    "الديدان المعوية": "شحوب الأغشية المخاطية",
    "الالتهاب الرئوي": "سعال وصعوبة تنفس",
    "الحمى القلاعية": "تقرحات بالفم أو القوائم",
    "تعفن الظلف": "رائحة كريهة من الظلف",
    "الجدري": "بثور أو حبوب على الجلد",
    "الكزاز": "تيبّس بالعضلات وتشنجات",
    "نقص الكالسيوم": "حديث الولادة",
}

# عرض "إجباري" اجتهادي لبقية أمراض DISEASE_LIBRARY_V2 (بند إضافي،
# تكملة 137) — نفس منطق REQUIRED_SYMPTOM_UPDATES فوق بس لتغطية الـ40
# مرض المتبقية اللي دخلت بالمكتبة الموسّعة ولها DiseaseType مستقل (مو
# مرتبطة بـDISEASE_ALIAS_MAP بأحد الأمراض الأساسية التسعة). **اجتهادية
# مبنية على معرفة بيطرية عامة معروفة، مو توصية معتمدة لمزرعتك تحديداً
# — راجعها مع طبيبك.** تعمّدت استثناء "التسمم بالنباتات السامة" لنفس
# سبب استثناء "التسمم الدموي المعوي" بالقائمة الأولى: الأعراض تتفاوت
# بشدة حسب نوع النبات المتناول، ما فيه عرض واحد آمن يُلزَم به.
REQUIRED_SYMPTOM_UPDATES_V2 = {
    "طاعون المجترات الصغيرة (PPR)": "تقرحات بيضاء داخل الفم ورائحة كريهة",
    "داء المتدثرات / الإجهاض المعدي (Chlamydiosis)": "إجهاض في الشهرين الأخيرين من الحمل",
    "مرض السل الكاذب / الهزل (Caseous Lymphadenitis)": "خراجات ممتلئة بصديد أخضر شبيه بالجبن",
    "حمى الضأن / التسمم الدموي البكتيري (Pasteurellosis)": "موت مفاجئ مع خروج رغوة مدمية من الأنف",
    "داء الكلب المستخف / السعار (Rabies)": "تغيرات سلوكية وحركات عصبية وعدوانية",
    "القمل وذباب الجلد (Lice & Ked Infestation)": "رؤية الطفيليات بالعين المجردة بين الصوف",
    "داء النغف / الدود الجروحي (Myiasis / Screwworm)": "رؤية يراد والدود يتغذى داخل الجرح",
    "الديدان الكبدية (Fascioliasis / Liver Fluke)": "انتفاخ رخو تحت الفك السفلي (Bottle Jaw)",
    "داء الكوكيديا / إسهال الصخال (Coccidiosis)": "إسهال أسود أو مدمى في المواليد والصخال بعمر (3-8 أسابيع)",
    "طفيليات الدم / النغار (Babesiosis / Theileriosis)": "بول مدمى أو بني داكن أحمر",
    "مرض آنابلازما (Anaplasmosis)": "فقر دم حاد (بياض شاحب في العين واللثة) بدون بول مدمى",
    "نقص المغنيسيوم / كزاز الربيع (Grass Tetany)": "تشنجات عضلية حادة ورعشة بالوجه والجسم",
    "مرض العضلة البيضاء / نقص فيتامين هـ وسيلينيوم (White Muscle)": "شلال أو عرج في المواليد الحديثة وتيبس الأرجل",
    "تسمم الحمل / كيتوزيز الأمهات (Pregnancy Toxemia)": "انبعاث رائحة أسيتون (تفاح فاسد) من الفم",
    "نقص فيتامين ب1 / التلين الدماغي (Polioencephalomalacia)": "دوران الحيوان حول نفسه والرفع الرأس للأعلى (Star Gazing)",
    "النفاخ الحاد (Bloat / Tympany)": "انتفاخ شديد وبروز الخاصرة اليسرى للكرش كالكورة",
    "التسمم بالنترات / العلف الفاسد (Nitrate Poisoning)": "تغير لون الدم إلى البني الداكن (لغة الشوكولاتة)",
    "التسمم بالنحاس (Copper Toxicity)": "بول أحمر غامق إلى أسود",
    "إكزيما الإضاءة / الحساسية الضوئية (Photosensitization)": "تورم وتقشر واحمرار الجلد الخالي من الصوف (الأذن/الوجه)",
    "عسر الولادة وتداخل الأجنة (Dystocia)": "طلوق مستمرة لأكثر من ساعتين دون خروج الجنين",
    "انقلاب الرحم / انزلاق المهبل (Prolapse)": "خروج كتلة حمراء كبيرة من فتحة الحياء خلف الحيوان",
    "التهاب الرحم الصديدي (Metritis)": "خروج إفرازات رحيمة كريهة الرائحة ذات لون بني أو صديدي",
    "احتباس المشيمة (Retained Placenta)": "عدم نزول المشيمة (السلا) بعد 12 ساعة من الولادة",
    "التهاب العين الساري / الرمد (Pink Eye / Keratoconjunctivitis)": "عكورة في القرنية وتكون غشاوة بيضاء أو قرحة",
    "مرض السرع / الأكثيما المعدية (Orf / Contagious Ecthyma)": "قشور سميكة وثآليل سوداء على الشفتين وفتحات الأنف",
    "داء البروسيلاب / الحمى مالطية (Brucellosis)": "إجهاض جماعي في المراح في أواخر الحمل (الشهر 4)",
    "الداء الليستيري / مرض الدوران (Listeriosis)": "شلال نصف الوجه (تدلي الأذن والجفن وشفة واحدة)",
    "التهاب المفاصل الفيروسي (CAE / Arthritis)": "تورم وتصلب المفاصل خاصة مفصل الركبة",
    "التسمم الزئبقي / المبيدات (Pesticide Toxicity)": "تشنجات عضلية حدقة العين ضيقة جداً (Pinpoint)",
    "تسمم الرصاص (Lead Poisoning)": "عمى ناجم عن الجهاز العصبي صرير الأسنان",
    "لقمة الكرش / انسداد الكرش بالتصاق الأجسام الغريبة": "انقطاع المجش والتبرز كلياً أو روث قليل جداً",
    "حمى الوادي المتنقل / الفيروسية (Rift Valley Fever)": "إجهاض جماعي ومباغت للأمهات",
    "اليرقان الشحوبي / أنيميا الطفيليات (Anemic Jaundice)": "اصفرار ولون باهت شاحب بياض العين واللثة",
    "انسداد مجرى البول في الفحول (Urinary Calculi)": "تحذيق وصعوبة وتبول قطرات دم أو انقطاع البول",
    "التهاب الأذن الداخلية / توازن الأذن (Otitis Media)": "ميلان الرأس لجهة واحدة بوضوح شديد",
    "حمى القش / الحساسية التنفسية (Hay Fever)": "عطاس مستمر ورشح مائي شفاف من الأنف",
    "داء المشعرات الرحمي (Trichomoniasis)": "شبق وتكرار تفويت دورة الشياع وعدم مسك الحمل",
    "السالمونيلا / إسهال المواليد (Salmonellosis)": "إسهال مائي شديد لونه أصفر أو أخضر كريه جداً",
    "ورم الفك / الفك الخشبي (Actinomycosis / Lumpy Jaw)": "انتفاخ وتورم صلب صخري غير مؤلم في عظام الفك",
}

# قائمة أعراض الطوارئ الأولية (بند إضافي 127، المرحلة 4) — قائمة أسماء
# صريحة معتمَدة، تُبذر مرة وحدة هنا ثم تُدار بالكامل من الواجهة
# (`/health/emergency-symptoms`) بعدها. كل عرض جديد يشغّل عزلاً
# تلقائياً فوراً لو دخل بشجرة المساعد التشخيصي.
DEFAULT_EMERGENCY_SYMPTOMS = [
    {
        "symptom": "عمى مفاجئ / عتامة العين",
        "severity": "شديدة",
        "differential": "اشتباه ليستريا / نقص فيتامين B1 (PEM) / التهاب ملتحمة معدٍ (Pinkeye)",
        "advice": "راجع الفحص البيطري الفوري (حرارة، توازن، ردة فعل الحدقة) والسجل العلفي (تغيّر مفاجئ بالعليقة يرفع اشتباه PEM).",
    },
    {
        "symptom": "إسهال مدمى حاد",
        "severity": "حرجة",
        "differential": "اشتباه تسمم دموي معوي (Enterotoxemia) / كوكسيديا حادة / سالمونيلا",
        "advice": "فحص بيطري عاجل + عزل فوري لخطر انتقال العدوى + مراقبة الجفاف الشديد ومحلول إلكتروليت فوري.",
    },
    {
        "symptom": "إجهاض مفاجئ",
        "severity": "حرجة",
        "differential": "اشتباه بروسيلا / كلاميديا (إجهاض معدي) / حمى الوادي المتصدع",
        "advice": "عزل فوري + تعامل آمن مع الجنين والمشيمة (قفازات، حرق أو ردم صحي) + تقييم بيطري لعينة قبل أي تصرّف.",
    },
]


# دليل المربي المبتدئ ومحرك التوجيه اليومي/الأسبوعي (بند إضافي 168) —
# بيانات ابتدائية idempotent (نفس نمط DEFAULT_EMERGENCY_SYMPTOMS فوق)،
# قابلة للتوسيع لاحقاً من لوحة إدارة بدون كود. `code` فريد وثابت —
# استخدمه لتحديث بند موجود، لا تغيّره أبداً بعد النشر (يكسر تتبّع
# إنجاز المستخدمين له).
DEFAULT_CHECKLIST_ITEMS = [
    # عام — يظهر دائماً، لمرة وحدة (مسار الترحيب)
    {"code": "onb_animals_list", "stage": "general", "frequency": "once", "role": "all",
     "title": "سجّل حيوانك الأول (أو استورد قطيعك الحالي)",
     "title_en": "Register your first animal (or import your current herd)",
     "description": "من 'سجل الحيوانات' ← '+ حيوان جديد'، أو 'شراء دفعة جديدة' لو عندك عدة رؤوس دفعة وحدة.",
     "description_en": "From 'Animal registry' → '+ New animal', or 'New batch purchase' if you have several heads at once.",
     "rationale": "كل شاشة بالنظام (الصحة، التكاثر، العلف، التقارير) مبنية على وجود سجل حيوان أولاً — بدونه ما فيه شي تربطه به المهام والتنبيهات.",
     "rationale_en": "Every screen in the system (health, breeding, feed, reports) is built on an animal record existing first — without it there's nothing for tasks and alerts to attach to.",
     "link_endpoint": "core.animals_list", "sort_order": 1},
    {"code": "onb_barns", "stage": "general", "frequency": "once", "role": "owner",
     "title": "جهّز حظائرك — خصوصاً حظيرة عزل واحدة على الأقل",
     "title_en": "Set up your barns — especially at least one isolation barn",
     "description": "العزل التلقائي بعد الولادة والحيوان الوافد الجديد يحتاجان حظيرة بنوع 'عزل' موجودة فعلاً.",
     "description_en": "Automatic isolation after birth and for newly arrived animals needs an actual barn of type 'isolation' to exist.",
     "rationale": "العزل يمنع انتقال العدوى من رأس جديد/مولود للقطيع السليم قبل ما تتأكد من سلامته — بدون حظيرة عزل فعلية، النظام ما يقدر يفعّل هذا الحاجز التلقائي.",
     "rationale_en": "Isolation prevents infection spreading from a new/newborn head to the healthy herd before you confirm it's safe — without an actual isolation barn, the system can't enforce this safeguard automatically.",
     "link_endpoint": "core.barns_list", "sort_order": 2},
    {"code": "onb_team", "stage": "general", "frequency": "once", "role": "owner",
     "title": "أضف فريقك (دكتور/عمال) بحساباتهم",
     "title_en": "Add your team (doctor/workers) with their accounts",
     "description": "كل عضو فريق يحتاج حساب مستقل بمسمى وظيفي مناسب — يقدر يسجّل ملاحظاته ومهامه بنفسه.",
     "description_en": "Every team member needs their own account with the right job title — so they can log their own notes and tasks.",
     "rationale": "متابعة القطيع يومياً عمل ميداني، مو مكتبي — كل ملاحظة تسجّلها أنت بنفسك بعيد عن الحظيرة تكون متأخرة. الفريق هو من يلتقط الحالة لحظة حدوثها.",
     "rationale_en": "Following the herd day to day is field work, not office work — any note you log yourself while away from the barn arrives late. Your team is who catches the situation the moment it happens.",
     "link_endpoint": "team.members_list", "sort_order": 3},
    {"code": "onb_assistant", "stage": "general", "frequency": "once", "role": "beginner",
     "title": "جرّب المساعد الذكي لأي سؤال تشغيلي عام",
     "title_en": "Try the AI assistant for any general operational question",
     "description": "يجاوب على أسئلة عامة (تحصينات، عزل...) لكنه مساعد قرار مو طبيب — القرار الطبي النهائي يبقى للطبيب دائماً.",
     "description_en": "It answers general questions (vaccinations, isolation...) but it's a decision-support assistant, not a doctor — the final medical decision always stays with the vet.",
     "rationale": "بداية التربية فيها أسئلة كثيرة بسيطة (كيف يشتغل العزل بالنظام، وش معنى فترة السحب...) — أسرع تحصل جوابها من المساعد بدل ما توقف شغلك وتسأل أحد.",
     "rationale_en": "Starting out in farming raises many simple questions (how does isolation work in the system, what does withdrawal period mean...) — you'll get an answer faster from the assistant than by stopping your work to ask someone.",
     "link_endpoint": "assistant.chat", "sort_order": 4},
    {"code": "onb_vet_relationship", "stage": "general", "frequency": "once", "role": "beginner",
     "title": "تأكد إن عندك طبيب بيطري تقدر توصله وقت الحاجة",
     "title_en": "Make sure you have a vet you can reach when needed",
     "description": "النظام ينظّم بياناتك ويذكّرك بالمواعيد — لكنه ما يشخّص ولا يعالج. أضف بيانات طبيبك بشاشة 'دليل الأطباء'.",
     "description_en": "The system organizes your data and reminds you of due dates — but it doesn't diagnose or treat. Add your vet's details in the 'Vet directory' screen.",
     "rationale": "أي حالة طارئة حقيقية (سقوط مفاجئ، إسهال مدمّى) تحتاج قرار طبيب بيطري حقيقي خلال دقائق — نظام إدارة مهما كان ذكياً ما يقدر يشخّص أو يعالج، وتأخير هذا القرار لحين تدوّر طبيب هو الخطر الحقيقي.",
     "rationale_en": "Any real emergency (sudden collapse, bloody diarrhea) needs a real vet's decision within minutes — no matter how smart a management system is, it can't diagnose or treat, and delaying that decision until you go find a vet is the real danger.",
     "sort_order": 5},

    # يومي عام — للجميع، يظهر كل يوم
    {"code": "daily_water_feed", "stage": "general", "frequency": "daily", "role": "worker",
     "title": "تأكد من نظافة الماء وتوفر العلف بكل الحظائر",
     "title_en": "Check water cleanliness and feed availability in every barn",
     "rationale": "الماء الملوّث أو نفاد العلف من أكثر أسباب انتشار المرض وتراجع الوزن شيوعاً — وأسهلها منعاً لو فُحصت يومياً بدل ما تُكتشف بعد ظهور أعراض.",
     "rationale_en": "Contaminated water or running out of feed are among the most common causes of disease spread and weight loss — and among the easiest to prevent if checked daily instead of discovered after symptoms appear.",
     "sort_order": 10},
    {"code": "daily_visual_check", "stage": "general", "frequency": "daily", "role": "worker",
     "title": "فحص بصري سريع للقطيع: شهية، حركة، تنفس، عرج",
     "title_en": "Quick visual check of the herd: appetite, movement, breathing, limping",
     "rationale": "أغلب الأمراض تبدأ بعلامات خفيفة (تراجع شهية، تباطؤ حركة) قبل ما تتفاقم — اكتشافها بيومها الأول يعني علاج أسرع وأرخص وأقل خطراً من انتظار أعراض واضحة.",
     "rationale_en": "Most diseases start with mild signs (reduced appetite, slower movement) before worsening — catching them on day one means faster, cheaper, and safer treatment than waiting for obvious symptoms.",
     "sort_order": 11},

    # تجهيز — عام لكل مزرعة
    {"code": "prep_isolation_ready", "stage": "prep", "frequency": "weekly", "role": "owner",
     "title": "تأكد إن حظيرة العزل جاهزة ونظيفة",
     "title_en": "Make sure the isolation barn is ready and clean",
     "rationale": "حظيرة عزل غير جاهزة وقت الحاجة الفعلية (ولادة مفاجئة، حيوان مريض) تعني تأخير قرار عزل حرج — التجهيز المسبق يفرغك من هذا الضغط وقت الحدث نفسه.",
     "rationale_en": "An isolation barn that isn't ready when actually needed (a sudden birth, a sick animal) means delaying a critical isolation decision — preparing it in advance frees you from that pressure when the event actually happens.",
     "sort_order": 20},

    # شياع — لو فيه رؤوس جاهزة للتقريع
    {"code": "estrus_ready_to_mate", "stage": "estrus", "frequency": "weekly", "role": "doctor",
     "title": "راجع قائمة 'جاهزة للتقريع' وخطّط لعملية التقريع",
     "title_en": "Review the 'ready to mate' list and plan the mating",
     "rationale": "تأخير تقريع أنثى جاهزة يمدّد فترة عدم الإنتاج بدون داعٍ — النظام يحدد الجاهزية تلقائياً من العمر وفترة الراحة، لكن قرار التوقيت والفحل المناسب يبقى تقديرك.",
     "rationale_en": "Delaying mating a ready female needlessly extends her non-productive period — the system determines readiness automatically from age and rest period, but the timing and choice of sire remains your judgment.",
     "link_endpoint": "core.animals_list", "sort_order": 30},

    # حمل
    {"code": "pregnancy_feed_check", "stage": "pregnancy", "frequency": "weekly", "role": "worker",
     "title": "تأكد من تطبيق خطة علف الحوامل بالشهور الأخيرة",
     "title_en": "Make sure the late-pregnancy feed plan is being followed",
     "rationale": "احتياج الأم الغذائي يرتفع بوضوح بالثلث الأخير من الحمل (نمو الجنين السريع) — نقص التغذية بهذي الفترة يزيد خطر ولادة ضعيفة أو مولود منخفض الوزن.",
     "rationale_en": "The mother's nutritional needs rise sharply in the last third of pregnancy (rapid fetal growth) — under-feeding during this period increases the risk of a weak birth or a low-weight newborn.",
     "sort_order": 40},
    {"code": "pregnancy_sonar_followup", "stage": "pregnancy", "frequency": "weekly", "role": "doctor",
     "title": "راجع الحمول غير المؤكَّدة وحدّد موعد فحص سونار",
     "title_en": "Review unconfirmed pregnancies and schedule a sonar exam",
     "rationale": "حمل غير مؤكَّد يبقى تخميناً — يأثّر على قرارات العلف والحظيرة وتوقيت الولادة المتوقع. التأكيد المبكر بالسونار يقلّل المفاجآت.",
     "rationale_en": "An unconfirmed pregnancy stays a guess — it affects feed and barn decisions and the expected birth timing. Early sonar confirmation reduces surprises.",
     "link_endpoint": "repro.pregnancies_list", "sort_order": 41},

    # ولادة — عزل نشط حالياً
    {"code": "birth_isolation_checks", "stage": "birth", "frequency": "daily", "role": "worker",
     "title": "أنجز مهام فحص العزل اليومي للمواليد الجدد",
     "title_en": "Complete the daily isolation check tasks for new births",
     "rationale": "أول أيام حياة المولود هي الأخطر — جهازه المناعي ضعيف والقابلية للجفاف أو العدوى عالية. الفحص اليومي المنتظم يلتقط أي تدهور بسرعة كافية للتدخل.",
     "rationale_en": "A newborn's first days are the most dangerous — its immune system is weak and susceptibility to dehydration or infection is high. Regular daily checks catch any decline fast enough to intervene.",
     "link_endpoint": "team.tasks_list", "sort_order": 50},
    {"code": "birth_doctor_review", "stage": "birth", "frequency": "daily", "role": "doctor",
     "title": "راجع فحص الطبيب الإلزامي خلال أول 48 ساعة لكل مولود جديد",
     "title_en": "Complete the mandatory doctor exam within the first 48 hours for every new birth",
     "rationale": "أول 48 ساعة تحدد نجاح الرضاعة الأولى (اللبأ) والتأكد من عدم وجود عيوب خلقية — تأخير هذا الفحص يقلّل فرصة التدخل المبكر لو فيه مشكلة.",
     "rationale_en": "The first 48 hours determine whether the first (colostrum) feeding succeeds and whether there are any birth defects — delaying this exam reduces the chance of early intervention if there's a problem.",
     "sort_order": 51},

    # تسمين
    {"code": "fattening_weight_track", "stage": "fattening", "frequency": "weekly", "role": "worker",
     "title": "زن رؤوس التسمين بانتظام لمتابعة معدل الزيادة",
     "title_en": "Weigh fattening heads regularly to track their growth rate",
     "rationale": "معدل زيادة الوزن هو المؤشر الوحيد الموضوعي لنجاح خطة التسمين — بدون وزن منتظم تعرف إن فيه مشكلة (تغذية أو صحية) بعد فوات وقت طويل من الخسارة الاقتصادية.",
     "rationale_en": "The weight gain rate is the only objective indicator of a fattening plan's success — without regular weighing, you'll only discover a problem (feed or health related) long after the economic loss has already happened.",
     "sort_order": 60},
]


# مكتبة الأعلاف الافتراضية (بند إضافي 189) — قيم مرجعية شائعة بأدلة
# تغذية المجترات الصغيرة (بروتين خام CP%، طاقة ممثلة ME محوَّلة من
# MJ/kg إلى kcal/kg بمعامل 239 القياسي، ألياف خام CF%) — **مرجع عام
# تقريبي، مو تحليل مخبري فعلي لأعلافك أنت**. `unit_price` متروك فاضياً
# عمداً — يعبّيه صاحب الحلال بسعره الفعلي الحالي، وإلا موازِن العليقة
# (`optimize_blend`) ما يقدر يستخدم الصنف أصلاً (يحتاج سعر مسجَّل).
DEFAULT_FEED_LIBRARY = [
    {"name": "شعير مجروش", "feed_class": "concentrate", "protein_percent": 11.5, "energy_kcal_per_kg": 2988, "fiber_percent": 6.0},
    {"name": "مكعب مركّز 13%", "feed_class": "concentrate", "protein_percent": 13.0, "energy_kcal_per_kg": 2749, "fiber_percent": 8.0},
    {"name": "مكعب مركّز 18% (بهم)", "feed_class": "concentrate", "protein_percent": 18.0, "energy_kcal_per_kg": 3059, "fiber_percent": 6.0},
    {"name": "برسيم مجفف", "feed_class": "roughage", "protein_percent": 17.0, "energy_kcal_per_kg": 2271, "fiber_percent": 25.0},
    {"name": "تبن قمح/شعير", "feed_class": "roughage", "protein_percent": 3.5, "energy_kcal_per_kg": 1554, "fiber_percent": 38.0},
    {"name": "كسب فول الصويا", "old_name": "كسب فول الصويا 44%", "feed_class": "concentrate", "protein_percent": 44.0, "energy_kcal_per_kg": 3155, "fiber_percent": 6.0},
    {"name": "نخالة قمح", "feed_class": "concentrate", "protein_percent": 14.5, "energy_kcal_per_kg": 2510, "fiber_percent": 11.0},
    {"name": "ذرة صفراء", "feed_class": "concentrate", "protein_percent": 8.5, "energy_kcal_per_kg": 3227, "fiber_percent": 2.5},
    # بند إضافي 218 — الرودس بطلبك. `on_create` = سعر ووزن الربطة وقت الإضافة
    # أول مرة بس؛ النشر اللي بعده ما يكتب فوق سعرك لو غيّرته.
    {"name": "رودس مجفف", "feed_class": "roughage", "protein_percent": 9.0, "energy_kcal_per_kg": 1900, "fiber_percent": 33.0,
     "on_create": {"unit": "ربطة", "unit_weight_kg": 14, "unit_price": 15}},
]


def register_cli(app):
    @app.cli.command("reset-password")
    @click.argument("phone")
    @click.argument("new_password")
    def reset_password(phone, new_password):
        """إعادة تعيين كلمة مرور أي حساب (يشمل حساب المالك نفسه) —
        بند إضافي 88، نقطة 3 من التحليل الثاني. النظام ما فيه بريد
        إلكتروني أصلاً (تسجيل الدخول برقم الجوال بس)، فما فيه معنى
        لخطوة "استرجاع عبر إيميل" — البديل هذا الأمر، يُشغَّل من تبويب
        Shell بلوحة Render مباشرة، بدون أي بنية بريد جديدة.
        يصفّر أيضاً قفل بند 86 (failed_login_attempts/locked_until)
        عشان الحساب يرجع يشتغل فوراً بعد التغيير."""
        user = User.query.filter_by(phone=phone).first()
        if not user:
            click.echo(f"ما فيه حساب برقم الجوال: {phone}")
            return
        user.set_password(new_password)
        user.failed_login_attempts = 0
        user.locked_until = None
        db.session.commit()
        click.echo(f"تم تغيير كلمة مرور {user.name} ({phone}) بنجاح.")

    @app.cli.command("seed")
    def seed():
        """تهيئة النظام أول مرة: الصلاحيات، الأدوار الافتراضية، حساب المالك، والخدمات."""

        # 1) الصلاحيات
        code_to_permission = {}
        for code, description in PERMISSIONS:
            perm = Permission.query.filter_by(code=code).first()
            if not perm:
                perm = Permission(code=code, description=description)
                db.session.add(perm)
            code_to_permission[code] = perm
        db.session.flush()

        # 2) الأدوار الافتراضية
        # بند إضافي (2026-08-31) — خلل حقيقي كان يمحو أي تعديل يدوي
        # لصلاحيات دور جاهز: `flask seed` يشتغل تلقائياً بكل نشر على
        # Render (Procfile: `release: flask db upgrade && flask seed`)،
        # وكان يعيد تعيين `role.permissions` من `DEFAULT_ROLES` بدون
        # قيد حتى لو الدور موجود مسبقاً ومُعدَّل يدوياً بشاشة "تعديل
        # صلاحيات الدور". الحل: `Role.permissions_customized` — بمجرد
        # أول حفظ يدوي فعلي (`role_edit()`)، الدور يصير محصَّناً ضد أي
        # إعادة كتابة تلقائية هنا مستقبلاً؛ يبقى فقط دور "ما لُمس بعد"
        # يتزامن تلقائياً مع أي صلاحية جديدة تُضاف مستقبلاً بالكود.
        owner_role = None
        for name, cfg in DEFAULT_ROLES.items():
            role = Role.query.filter_by(name=name).first()
            is_new = role is None
            if is_new:
                role = Role(name=name, display_name=cfg["display_name"], is_system=cfg["is_system"])
                db.session.add(role)
                db.session.flush()
            if is_new or not role.permissions_customized:
                role.permissions = [code_to_permission[c] for c in cfg["permissions"]]
            if name == "owner":
                owner_role = role
        db.session.commit()

        # 3) أول حساب مالك
        owner_phone = app.config["OWNER_PHONE"]
        if not User.query.filter_by(phone=owner_phone).first():
            owner = User(
                name=app.config["OWNER_NAME"],
                phone=owner_phone,
                role_id=owner_role.id,
                language="ar",
            )
            owner.set_password(app.config["OWNER_PASSWORD"])
            db.session.add(owner)
            click.echo(f"تم إنشاء حساب المالك برقم جوال: {owner_phone}")
        else:
            click.echo("حساب المالك موجود مسبقاً، تم تخطيه.")

        # 4) الخدمات الاختيارية (كلها موقوفة افتراضياً)
        for key, name, note in DEFAULT_SERVICES:
            if not ServiceToggle.query.filter_by(key=key).first():
                db.session.add(ServiceToggle(key=key, name=name, requirements_note=note, is_enabled=False))

        # 5) قائمة الأمراض الشائعة (أسماء فقط، بدون علاج أو جرعة)
        for name in DEFAULT_DISEASE_TYPES:
            if not DiseaseType.query.filter_by(name=name).first():
                db.session.add(DiseaseType(name=name))
        db.session.commit()

        # 6) شجرة القرار التشخيصية (بند إضافي، 2026-07-24) — أعراض +
        # روابطها بالأمراض الشائعة أعلاه.
        symptom_by_name = {}
        for name in DEFAULT_SYMPTOMS_PRIMARY:
            s = Symptom.query.filter_by(name=name).first()
            if not s:
                s = Symptom(name=name, is_primary=True)
                db.session.add(s)
            symptom_by_name[name] = s
        for links in DISEASE_SYMPTOMS.values():
            for symptom_name, _weight in links:
                if symptom_name not in symptom_by_name:
                    s = Symptom.query.filter_by(name=symptom_name).first()
                    if not s:
                        s = Symptom(name=symptom_name, is_primary=False)
                        db.session.add(s)
                    symptom_by_name[symptom_name] = s
        db.session.flush()

        for disease_name, links in DISEASE_SYMPTOMS.items():
            disease_type = DiseaseType.query.filter_by(name=disease_name).first()
            if not disease_type:
                continue
            for symptom_name, weight in links:
                symptom = symptom_by_name[symptom_name]
                exists = DiseaseSymptomLink.query.filter_by(
                    disease_type_id=disease_type.id, symptom_id=symptom.id
                ).first()
                if not exists:
                    db.session.add(DiseaseSymptomLink(
                        disease_type_id=disease_type.id, symptom_id=symptom.id, weight=weight,
                    ))

        # عرض "إجباري" اجتهادي للأمراض الأساسية (بند إضافي 137) —
        # idempotent: يحدّث `is_required=True` بس على رابط موجود أصلاً
        # (من الحلقة فوق)، ما ينشئ رابطاً جديداً ولا يلمس رابط ثانٍ.
        for disease_name, symptom_name in REQUIRED_SYMPTOM_UPDATES.items():
            disease_type = DiseaseType.query.filter_by(name=disease_name).first()
            symptom = Symptom.query.filter_by(name=symptom_name).first()
            if not disease_type or not symptom:
                continue
            link = DiseaseSymptomLink.query.filter_by(
                disease_type_id=disease_type.id, symptom_id=symptom.id,
            ).first()
            if link and not link.is_required:
                link.is_required = True

        # قوالب المهام اليومية الافتراضية (بند إضافي 107)
        if not DailyTaskTemplate.query.first():
            for order, (title, notes) in enumerate(DEFAULT_DAILY_TASK_TEMPLATES):
                db.session.add(DailyTaskTemplate(title=title, notes=notes, sort_order=order))

        # بند إصلاح — بلاغ مستخدم بصورة شاشة: نفس المهمة اليومية تكررت
        # عدة مرات بجدول المهام المعتمدة كل يوم. السبب: قوالب فعّالة
        # مكرَّرة بنفس العنوان بجدول DailyTaskTemplate — كل قالب يولّد
        # مهمة منفصلة يومياً (idempotency مبنية على معرّف القالب نفسه
        # مو على العنوان). منعنا إضافة قالب جديد بعنوان مكرَّر من شاشة
        # "مهام العامل التلقائية" (بند سابق)، بس هذا ما ينظّف القوالب
        # المكرَّرة الموجودة أصلاً بقاعدة البيانات — تحتاج تنظيف فعلي
        # مرة وحدة. بدل ما نطلب من المستخدم يوقفها يدوياً واحدة واحدة،
        # ننظّفها هنا تلقائياً بكل نشر: لكل مجموعة قوالب فعّالة بنفس
        # العنوان، نبقي الأقدم (أصغر id) بس ونوقف الباقي. idempotent —
        # ما فيها أثر لو ما فيه تكرار أصلاً.
        active_templates = DailyTaskTemplate.query.filter_by(is_active=True).order_by(DailyTaskTemplate.id).all()
        seen_titles = set()
        for t in active_templates:
            if t.title in seen_titles:
                t.is_active = False
            else:
                seen_titles.add(t.title)

        # نفس المنطق فوق بس على المهام اليومية اللي اتولّدت فعلاً قبل
        # هذا الإصلاح (`Task.source_type == "DailyHusbandry"`) — إيقاف
        # القوالب المكرَّرة ما يمسح المهام المكرَّرة اللي سبق اتولّدت
        # منها. لكل مجموعة (عنوان + موعد) مكرَّرة، نحذف كل نسخة لسا
        # "قيد الانتظار" (ما بدأها أو أنجزها حد فعلياً) عدا الأقدم —
        # ما نلمس أي مهمة قيد التنفيذ أو منجزة أو متعذّرة، حتى لو كانت
        # جزءاً من مجموعة مكرَّرة، لأنها تمثّل عمل فعلي حصل.
        duplicate_rows = (
            Task.query.filter(
                Task.source_type == "DailyHusbandry",
                Task.status.in_(["suggested", "pending"]),
            ).order_by(Task.title, Task.due_date, Task.id).all()
        )
        seen_task_keys = set()
        for t in duplicate_rows:
            key = (t.title, t.due_date)
            if key in seen_task_keys:
                db.session.delete(t)
            else:
                seen_task_keys.add(key)

        db.session.commit()

        # 7) مكتبة الأمراض الموسّعة (بند إضافي 127، تكملة) — تدمج بأمراض
        # موجودة أصلاً حسب DISEASE_ALIAS_MAP، أو تنشئ مرض جديد. بيانات
        # الدواء/الجرعة تُخزَّن كنص مرجعي بـ`notes` فقط (راجع التوثيق
        # بأعلى app/disease_library_data.py لسبب عدم إنشاء TreatmentProtocol
        # تلقائياً). كل خطوة idempotent — إعادة تشغيل seed ما تكرر شي.
        for entry in DISEASE_LIBRARY_V2:
            target_name = DISEASE_ALIAS_MAP.get(entry["disease_name"], entry["disease_name"])
            disease = DiseaseType.query.filter_by(name=target_name).first()
            med_note = (
                f"دواء مرجعي: {entry['medication_name']}\n"
                f"الجرعة المرجعية: {entry['standard_dosage_note']}\n"
                f"طريقة الإعطاء: {entry['administration_route']}\n"
                f"فترة السحب: {entry['withdrawal_period']}\n"
                + "\n".join(f"• {i}" for i in entry["operational_instructions"])
            )
            if not disease:
                disease = DiseaseType(name=target_name, notes=med_note)
                db.session.add(disease)
                db.session.flush()
            elif not disease.notes:
                disease.notes = med_note

            for sym in entry["symptoms"]:
                symptom = Symptom.query.filter_by(name=sym["name"]).first()
                if not symptom:
                    symptom = Symptom(name=sym["name"], is_primary=False)
                    db.session.add(symptom)
                    db.session.flush()
                link_exists = DiseaseSymptomLink.query.filter_by(
                    disease_type_id=disease.id, symptom_id=symptom.id,
                ).first()
                if not link_exists:
                    db.session.add(DiseaseSymptomLink(
                        disease_type_id=disease.id, symptom_id=symptom.id,
                        weight=min(3, sym["weight"]),
                    ))
        db.session.commit()

        # عرض "إجباري" اجتهادي لبقية الأمراض (بند إضافي، تكملة 137) —
        # idempotent مثل تحديث الأمراض الأساسية فوق: يحدّث is_required=True
        # بس على رابط موجود أصلاً من الحلقة اللي فوق، ما ينشئ رابطاً جديداً.
        for disease_name, symptom_name in REQUIRED_SYMPTOM_UPDATES_V2.items():
            target_name = DISEASE_ALIAS_MAP.get(disease_name, disease_name)
            disease_type = DiseaseType.query.filter_by(name=target_name).first()
            symptom = Symptom.query.filter_by(name=symptom_name).first()
            if not disease_type or not symptom:
                continue
            link = DiseaseSymptomLink.query.filter_by(
                disease_type_id=disease_type.id, symptom_id=symptom.id,
            ).first()
            if link and not link.is_required:
                link.is_required = True
        db.session.commit()

        # 8) قائمة أعراض الطوارئ الأولية (بند إضافي 127، المرحلة 4) —
        # idempotent (يتفادى تكرار نفس العرض)، تعديل/إضافة بعدها من
        # `/health/emergency-symptoms` مباشرة بدون كود.
        for entry in DEFAULT_EMERGENCY_SYMPTOMS:
            symptom = Symptom.query.filter_by(name=entry["symptom"]).first()
            if not symptom:
                symptom = Symptom(name=entry["symptom"], is_primary=True)
                db.session.add(symptom)
                db.session.flush()
            if not EmergencySymptom.query.filter_by(symptom_id=symptom.id).first():
                db.session.add(EmergencySymptom(
                    symptom_id=symptom.id, severity=entry["severity"],
                    differential=entry["differential"], advice=entry["advice"],
                ))
        db.session.commit()

        # 9) دليل المربي المبتدئ ومحرك التوجيه اليومي (بند إضافي 168) —
        # idempotent عبر `code` الفريد؛ يحدّث النصوص لو تغيّرت بالكود
        # بدون ما يكرّر الصف ولا يفقد سجلات إنجاز المستخدمين المرتبطة.
        for entry in DEFAULT_CHECKLIST_ITEMS:
            item = ChecklistItem.query.filter_by(code=entry["code"]).first()
            if not item:
                item = ChecklistItem(code=entry["code"])
                db.session.add(item)
            item.stage = entry["stage"]
            item.frequency = entry["frequency"]
            item.target_role = entry["role"]
            item.title = entry["title"]
            item.title_en = entry.get("title_en")
            item.description = entry.get("description")
            item.description_en = entry.get("description_en")
            item.rationale = entry.get("rationale")
            item.rationale_en = entry.get("rationale_en")
            item.link_endpoint = entry.get("link_endpoint")
            item.sort_order = entry["sort_order"]
            item.is_active = True
        db.session.commit()

        # 10) مكتبة الأعلاف الافتراضية (بند إضافي 189) — idempotent عبر
        # `name`، صفر سعر مفروض (يعبّيه المالك بنفسه).
        for entry in DEFAULT_FEED_LIBRARY:
            feed = Feed.query.filter_by(name=entry["name"]).first()
            if not feed and entry.get("old_name"):
                feed = Feed.query.filter_by(name=entry["old_name"]).first()
                if feed:
                    feed.name = entry["name"]
            if not feed:
                feed = Feed(name=entry["name"], status="active", **entry.get("on_create", {}))
                db.session.add(feed)
            # بند إضافي 219 — نعبّي الفاضي بس: كان كل نشر يكتب فوق أرقامك
            # (مثلاً صويا 48 ترجع 44).
            for field in ("feed_class", "protein_percent", "energy_kcal_per_kg", "fiber_percent"):
                if getattr(feed, field) is None:
                    setattr(feed, field, entry[field])
        db.session.commit()

        click.echo("تمت التهيئة بنجاح.")

    @app.cli.command("telegram-updates")
    def telegram_updates():
        """يطبع اسم و Chat ID كل شخص راسل بوت تيليجرام مؤخراً (بند
        إضافي 157) — تشغّله من Shell بلوحة Render بعد ما تضيف متغير
        `TELEGRAM_BOT_TOKEN` وكل عضو فريق يراسل البوت مرة وحدة، عشان
        تنسخ Chat ID كل واحد وتحطه بشاشة "تعديل عضو الفريق"."""
        from app.core.telegram_service import fetch_recent_chats
        chats = fetch_recent_chats()
        if not chats:
            click.echo("ما فيه رسائل وصلت للبوت بعد (أو التوكن غير مضبوط) — تأكد كل عضو راسل البوت أول، ثم أعد المحاولة.")
            return
        for c in chats:
            click.echo(f"{c['name']}: {c['chat_id']}")

    @app.cli.command("generate-vapid-keys")
    def generate_vapid_keys():
        """يولّد زوج مفاتيح VAPID جديد لإشعارات Push (بند إضافي، طلبك
        الصريح: إشعارات مثل الواتساب) — شغّلها مرة وحدة من Shell بلوحة
        Render، وحط الناتجين كمتغيرات بيئة `VAPID_PRIVATE_KEY_B64URL`
        و`VAPID_PUBLIC_KEY_B64URL` (نفس أسلوب `TELEGRAM_BOT_TOKEN`).
        المفتاح الخاص سرّي — لا تشاركه ولا تحطه بأي مكان غير متغيرات
        بيئة Render."""
        from app.core.push_service import generate_vapid_keys as _generate
        private_b64url, public_b64url = _generate()
        click.echo("انسخ هذين المتغيرين لإعدادات بيئة Render (Environment):\n")
        click.echo(f"VAPID_PRIVATE_KEY_B64URL={private_b64url}")
        click.echo(f"VAPID_PUBLIC_KEY_B64URL={public_b64url}")
        click.echo("\n⚠️ المتغير الأول سرّي (خاص) — لا تشاركه مع أحد. الثاني عام وآمن للمشاركة.")

    @app.cli.command("telegram-status")
    def telegram_status():
        """تشخيص مباشر لسبب توقف/فشل إرسال تيليجرام (بند إضافي 232) —
        شغّلها من Shell بلوحة Render. ترجع سبب التوقف مباشرة (توكن غير
        مضبوط/منسحب، webhook منكسر، أو خطأ آخر مسجَّل عند تيليجرام
        نفسه) بدل التخمين."""
        from app.core.telegram_service import diagnose
        info = diagnose()
        click.echo(f"التوكن مضبوط: {'نعم' if info.get('token_set') else 'لا'}")
        if info.get("token_valid") is not None:
            click.echo(f"التوكن صالح: {'نعم' if info.get('token_valid') else 'لا'}")
        if info.get("bot_username"):
            click.echo(f"اسم البوت: @{info['bot_username']}")
        if "webhook_url" in info:
            click.echo(f"رابط الـwebhook المسجَّل: {info.get('webhook_url') or '(ما فيه)'}")
            click.echo(f"تحديثات معلَّقة: {info.get('pending_update_count')}")
            if info.get("last_error_message"):
                click.echo(f"آخر خطأ عند تيليجرام: {info['last_error_message']} (بتاريخ {info.get('last_error_date')})")
        click.echo(f"\n📋 التشخيص: {info.get('diagnosis')}")

    @app.cli.command("simulate-farm-month")
    @click.option("--days", default=30, help="عدد أيام المحاكاة (افتراضي 30).")
    def simulate_farm_month(days):
        """محاكاة تشغيلية لشهر كامل (بند إضافي 180) — تولّد نشاطاً واقعياً
        (شراء، تقريع، أمراض، إنجاز مهام) على قاعدة البيانات المتصلة
        حالياً، ثم ترسل تقرير ملخص ميداني ومالي بالبريد لصاحب الحلال عبر
        نفس مسار البريد الفعلي بالنظام (Resend — بدون إعداد = صفر إرسال
        بصمت، نفس فلسفة `email_service.py`).

        ⚠️ **تحذير صريح**: هذا الأمر يكتب بيانات فعلية (حيوانات، حركات
        مالية، أمراض...) بقاعدة البيانات المتصلة — شغّله بس على قاعدة
        تطوير/اختبار محلية، **أبداً على قاعدة الإنتاج الحقيقية على
        Render** (يلوّث بيانات المزرعة الفعلية بسجلات وهمية).

        المنطق الفعلي انتقل لـ`app/core/simulation_service.run_farm_month_simulation`
        (بند إضافي 211) — يُستدعى أيضاً من زر "وضع عرض تجريبي" بشاشة
        الإعدادات، بدون تكرار منطق التوليد."""
        from app.core.simulation_service import run_farm_month_simulation

        result = run_farm_month_simulation(days, send_email=True)
        if not result["ok"]:
            click.echo(result["message"])
            return

        click.echo(result["body"])
        click.echo("")
        if result["sent"]:
            click.echo("✅ تم إرسال التقرير فعلياً لبريد المالك.")
        else:
            click.echo(
                "⚠️ ما انبعث بريد فعلي — إما بريد المالك فاضي بحسابه، أو "
                "RESEND_API_KEY/EMAIL_FROM_ADDRESS غير مضبوطين بهذي البيئة "
                "(نفس سلوك بقية النظام: صفر إعداد = صفر إرسال بصمت). "
                "المحتوى أعلاه هو نفسه اللي كان بيُرسَل."
            )

    @app.cli.command("purge-simulation-data")
    @click.option("--yes", is_flag=True, help="تنفيذ الحذف فعلياً (بدونه: عرض فقط بدون حذف).")
    def purge_simulation_data(yes):
        """يحذف كل بيانات المحاكاة اللي ولّدها `flask simulate-farm-month`
        تحديداً (بند إضافي 181) — يعتمد على بادئة `animal_no` (SIM-) و
        `Task.source_type` (FarmSimulation)، صفر لمس لأي بيانات حقيقية.
        بدون `--yes` يعرض العدد بس، ما يحذف شي — أمان مزدوج."""
        from app.core import simulation_purge_service as svc
        preview = svc.preview_simulation_data()
        click.echo(
            f"بيانات محاكاة موجودة: {preview['animals']} حيوان، "
            f"{preview['finance_rows']} حركة مالية، {preview['matings']} تقريع، "
            f"{preview['diseases']} حالة مرضية، {preview['tasks']} مهمة."
        )
        if not yes:
            click.echo("عرض فقط — أضف `--yes` عشان تحذف فعلياً.")
            return
        counts = svc.purge_simulation_data()
        click.echo(f"تم الحذف: {counts}")
