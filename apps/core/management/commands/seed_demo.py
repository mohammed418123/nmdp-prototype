"""يملأ النظام ببيانات وهمية متسقة للعرض. كل الأسماء والأرقام والرسوم وهمية.

    python manage.py seed_demo
"""

from datetime import timedelta

from django.contrib.auth.models import User
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone
from rest_framework.authtoken.models import Token

from apps.compliance import services as comp
from apps.compliance.catalogue import load_catalogue
from apps.compliance.models import Complaint, PenaltyRule
from apps.core.models import Establishment as E, Fine, Governorate, Pharmacist, Profile, Violation
from apps.registry.models import ActiveSubstance, Manufacturer, ManufacturingSite, Price, PricingFormula, Product
from apps.supply import services as sup
from apps.supply.models import Batch, InspectionVisit, Movement, Sample
from apps.workflow import services as wf
from apps.workflow.models import CommitteeSession, FeeSchedule, Service

PASSWORD = "demo1234"


class Command(BaseCommand):
    help = "تحميل بيانات وهمية للعرض (يحذف البيانات الحالية)"

    def handle(self, *args, **opts):
        call_command("flush", interactive=False, verbosity=0)
        with transaction.atomic():
            # الإفراغ يحذف بيانات الإعدادات الأولية أيضًا، فتُعاد قبل البيانات التجريبية
            from django.apps import apps as django_apps

            from apps.control.seed import ensure_employees, seed
            from apps.docs.seed import seed as seed_docs
            get = lambda n: django_apps.get_model("control", n)  # noqa: E731
            seed(get)
            seed_docs(django_apps.get_model("docs", "DocType"))
            self.build()
            from apps.inspection.models import ChecklistItem, ChecklistTemplate
            from apps.inspection.seed import seed as seed_insp
            seed_insp(ChecklistTemplate, ChecklistItem, PenaltyRule)
            ensure_employees(get, User, Profile)
            self.permits_demo()
        self.stdout.write(self.style.SUCCESS("تم تحميل البيانات الوهمية. كلمة مرور كل الحسابات: " + PASSWORD))

    # ------------------------------------------------------------------
    def user(self, username, name, role, est=None, gov=None):
        u = User.objects.create_user(username, password=PASSWORD, is_superuser=(role == "admin"), is_staff=(role == "admin"))
        Profile.objects.create(user=u, full_name=name, role=role, establishment=est, governorate=gov)
        return u

    def build(self):
        today = timezone.localdate()
        d = lambda n: today + timedelta(days=n)
        load_catalogue(PenaltyRule)
        G = {n: Governorate.objects.create(name=n) for n in ["أمانة العاصمة", "عدن", "تعز", "حضرموت", "الحديدة", "إب"]}

        ph = iter(Pharmacist.objects.create(name=n, practice_license=f"PH-{1000 + i}") for i, n in enumerate([
            "د. منى الشرعبي", "د. وليد باحميد", "د. أسماء العريقي", "د. ياسر الصبري", "د. رشا الكبسي", "د. هشام العزاني",
            "د. فاطمة الوصابي", "د. عمار السقاف", "د. ريم المخلافي", "د. طارق البريهي", "د. ليلى الجبري"]))

        def est(name, kind, gov, expiry, **kw):
            return E.objects.create(name=name, kind=kind, governorate=G[gov], cr_number=f"CR-{E.objects.count() + 2101}",
                                    license_expiry=expiry, pharmacist=next(ph), **kw)

        noor = est("شركة النور للأدوية", "agent", "أمانة العاصمة", d(290), address="شارع الزبيري", risk_score=35)
        bayan = est("مؤسسة البيان للتجارة الدوائية", "importer", "عدن", d(410), address="المعلا", risk_score=40)
        wadi = est("مصنع الوادي للأدوية", "manufacturer", "حضرموت", d(520), address="المكلا — المنطقة الصناعية", risk_score=30)
        salam = est("مخزن السلام للأدوية", "warehouse", "أمانة العاصمة", d(200), risk_score=45)
        rayyan = est("مخزن الريان للأدوية", "warehouse", "عدن", d(150), risk_score=50)
        shifa = est("صيدلية الشفاء", "pharmacy", "تعز", d(20), address="شارع جمال", risk_score=60)
        rahma = est("صيدلية الرحمة", "pharmacy", "أمانة العاصمة", d(180), risk_score=40)
        hikma = est("صيدلية الحكمة", "pharmacy", "أمانة العاصمة", d(45), risk_score=75)
        amal = est("صيدلية الأمل", "pharmacy", "عدن", d(300), risk_score=35)
        nakheel = est("صيدلية النخيل", "pharmacy", "الحديدة", d(240), risk_score=55)
        ibnsina = est("صيدلية ابن سينا", "pharmacy", "إب", d(-12), license_status=E.License.EXPIRED, risk_score=80)

        # المستخدمون
        U = {}
        for key, name, role, e, g in [
            ("admin", "مسؤول النظام", "admin", None, None),
            ("reception", "أمل الشامي", "reception", None, G["أمانة العاصمة"]),
            ("reviewer1", "د. سامي العبسي", "reviewer", None, None),
            ("reviewer2", "د. نجلاء القدسي", "reviewer", None, None),
            ("head", "د. خالد المقطري", "head", None, None),
            ("c1", "د. هدى الأغبري", "committee", None, None),
            ("c2", "د. فؤاد الريمي", "committee", None, None),
            ("c3", "د. ماجد الحميري", "committee", None, None),
            ("dg", "د. عبدالرحمن الإرياني", "dg", None, None),
            ("port", "مهند الحوشبي", "port", None, G["عدن"]),
            ("lab1", "د. سلوى بامطرف", "lab", None, None),
            ("lab2", "د. أنور الشيباني", "lab", None, None),
            ("inspector", "عادل القباطي", "inspector", None, G["تعز"]),
            ("pv", "د. نادية الحداد", "pv", None, None),
            ("finance", "مروان السنباني", "finance", None, None),
            ("auditor", "سمير العديني", "auditor", None, None),
            ("noor", "يحيى النور — مدير المنشأة", "est_manager", noor, None),
            ("noor_staff", "أروى — موظفة إدخال", "est_staff", noor, None),
            ("bayan", "صالح البيان — مدير المنشأة", "est_manager", bayan, None),
            ("wadi", "مدير مصنع الوادي", "est_manager", wadi, None),
            ("salam", "مدير مخزن السلام", "est_manager", salam, None),
            ("shifa", "د. أسماء العريقي — الصيدلي المسؤول", "est_pharmacist", shifa, None),
            ("hikma", "مدير صيدلية الحكمة", "est_manager", hikma, None),
            ("ibnsina", "مدير صيدلية ابن سينا", "est_manager", ibnsina, None),
        ]:
            U[key] = self.user(key, name, role, e, g)
        U["c3"].profile.conflicts.add(noor)  # BR-07: صلة عضو اللجنة بشركة النور
        Token.objects.create(user=U["noor"], key="demo-token-noor-0000000000000000000000")
        Token.objects.create(user=U["salam"], key="demo-token-salam-000000000000000000000")

        # المرجعيات
        S = {n: ActiveSubstance.objects.create(name=n, atc=a, control=c) for n, a, c in [
            ("باراسيتامول", "N02BE01", "normal"), ("أموكسيسيلين", "J01CA04", "normal"), ("ميتفورمين", "A10BA02", "normal"),
            ("أوميبرازول", "A02BC01", "normal"), ("سالبوتامول", "R03AC02", "normal"), ("ديكلوفيناك صوديوم", "M01AB05", "normal"),
            ("ميلوكسيكام", "M01AC06", "normal"), ("ترامادول", "N02AX02", "psychotropic")]}
        def company(name, country, agent, since, expiry):
            return Manufacturer.objects.create(name=name, country=country, agent=agent, registered_on=d(since),
                                               registration_expiry=d(expiry))

        delta = company("دلتا فارما", "الهند", noor, -2200, 1450)
        nahr = company("مختبرات النهرين", "مصر", noor, -1800, 25)  # نافذة تجديد تسجيل الشركة مفتوحة
        pline = company("فارمالاين", "تركيا", bayan, -1300, 525)
        resp = company("ريسبيرا", "الأردن", noor, -2400, -75)  # انتهى تسجيل الشركة
        wadim = company("مصنع الوادي للأدوية", "اليمن", wadi, -2600, 1050)
        s_delta = ManufacturingSite.objects.create(manufacturer=delta, name="المصنع 2", city="أحمد آباد", gmp_expiry=d(400))
        s_nahr = ManufacturingSite.objects.create(manufacturer=nahr, name="المصنع الرئيسي", city="العاشر من رمضان", gmp_expiry=d(600))
        s_pline = ManufacturingSite.objects.create(manufacturer=pline, name="مصنع غبزة", city="غبزة", gmp_expiry=d(300))
        s_resp = ManufacturingSite.objects.create(manufacturer=resp, name="مصنع سحاب", city="عمّان", gmp_expiry=d(-40))
        s_wadi = ManufacturingSite.objects.create(manufacturer=wadim, name="خط الأقراص", city="المكلا", gmp_expiry=d(700))

        PricingFormula.objects.create(decision_no="ق-2026-011", effective_from=d(-200), fx_rate=530, freight_pct=5, customs_pct=5,
                                      importer_margin_pct=15, pharmacist_margin_pct=20)
        for svc, amt in [(Service.REG_NEW, 150000), (Service.PRICING, 30000), (Service.IMPORT, 25000), (Service.EST_RENEW, 20000)]:
            FeeSchedule.objects.create(service=svc, amount=amt, decision_no="ق-2026-004", effective_from=d(-300))

        def product(no, name, sub, strength, form, pack, gtin, site, agent, cif, status="registered", renew=None, **kw):
            renew = renew or d(900)
            p = Product.objects.create(reg_no=no, trade_name=name, substance=S[sub], strength=strength, form=form, pack=pack, gtin=gtin,
                                       site=site, agent=agent, status=status, renewal_date=renew,
                                       registered_on=renew.replace(year=renew.year - 5), **kw)
            if cif:
                r = PricingFormula.current().compute(cif)
                Price.objects.create(product=p, cif_usd=cif, pharmacist_price=r["pharmacist"], public_price=r["public"],
                                     decision_no="ق-2026-020", effective_from=d(-150))
            return p

        citafen = product("REG-2021-0412", "سيتافين", "باراسيتامول", "500 ملغ", "أقراص", "علبة 20 قرصًا", "6291234500018", s_delta, noor, 0.8, renew=d(820),
                          essential=True, strategic=True)
        amoxal = product("REG-2022-1187", "أموكسال", "أموكسيسيلين", "500 ملغ", "كبسولات", "علبة 16 كبسولة", "6291234500025", s_nahr, noor, 1.2, renew=d(540),
                         essential=True, strategic=True)
        gluco = product("REG-2020-0933", "غلوكوفيت", "ميتفورمين", "850 ملغ", "أقراص", "علبة 30 قرصًا", "6291234500032", s_wadi, wadi, 1.5, renew=d(45),
                        essential=True, strategic=True)
        # مسجل منذ ثلاث سنوات ولم تدخل منه تشغيلة: مرشح للإلغاء (لائحة 333 م25)
        product("REG-2023-0310", "ميلوكام", "ميلوكسيكام", "7.5 ملغ", "أقراص", "علبة 20 قرصًا", "6291234500063", s_pline, bayan, 1.1, renew=d(5 * 365 - 3 * 365))
        omez = product("REG-2023-0071", "أوميزول", "أوميبرازول", "20 ملغ", "كبسولات", "علبة 14 كبسولة", "6291234500049", s_pline, bayan, 1.8, renew=d(1150))
        product("REG-2019-0540", "سالبوتين", "سالبوتامول", "100 مكغ/بخة", "بخاخ", "عبوة 200 بخة", "6291234500056", s_resp, noor, 2.6,
                status="suspended", renew=d(-11))

        # ---- طلبات استيراد معتمدة وشحنات وتشغيلات ----
        def full_flow(app, reviewer, approver):
            wf.submit(app, app.created_by)
            wf.confirm_payment(app, app.invoice.reference)
            for a in app.attachments.all():
                a.file_name = a.name + ".pdf"
                a.save()
            wf.check_completeness(app, U["reception"], reviewer)
            while app.status == "under_review":
                wf.review_stage(app, reviewer, "approve", "مطابق")
            wf.decide(app, approver, True, "")
            return app

        imp_noor = full_flow(wf.create_application(U["noor"], noor, Service.IMPORT, citafen, {"quantity": 30000, "port": "ميناء عدن"}),
                             U["reviewer2"], U["head"])
        imp_amox = full_flow(wf.create_application(U["noor"], noor, Service.IMPORT, amoxal, {"quantity": 12000, "port": "ميناء عدن"}),
                             U["reviewer2"], U["head"])
        imp_omez = full_flow(wf.create_application(U["bayan"], bayan, Service.IMPORT, omez, {"quantity": 8000, "port": "ميناء عدن"}),
                             U["reviewer1"], U["head"])

        sh1 = sup.register_shipment(imp_noor.permit, U["port"], "BL-55120", "ميناء عدن", [
            {"number": "B2405", "mfg_date": d(-120), "exp_date": d(-120 + 3 * 365), "quantity": 12000},
            {"number": "B2409", "mfg_date": d(-80), "exp_date": d(-80 + 3 * 365), "quantity": 12000}])
        sh2 = sup.register_shipment(imp_amox.permit, U["port"], "BL-55377", "ميناء عدن", [
            {"number": "A1132", "mfg_date": d(-90), "exp_date": d(-90 + 2 * 365), "quantity": 6000},
            {"number": "A1140", "mfg_date": d(-30), "exp_date": d(-30 + 2 * 365), "quantity": 5000}])

        def lab_pass(batch, values, approve=True):
            s = sup.take_sample(batch, U["port"], sup.sampling_advice(batch)[0])
            r = sup.enter_result(s, U["lab1"], values)
            if approve:
                sup.approve_result(r, U["lab2"])
            return r

        sup.inspect_shipment(sh1, U["port"], True, True, "مطابقة")
        lab_pass(Batch.objects.get(number="B2405"), [99.1, 92, 6, 0.4])
        for b in sh1.batches.all():
            sup.release_batch(b, U["port"])
        sup.inspect_shipment(sh2, U["port"], True, True, "مطابقة")
        lab_pass(Batch.objects.get(number="A1132"), [100.2, 88, 5, 0.6])
        sup.release_batch(Batch.objects.get(number="A1132"), U["port"])
        lab_pass(Batch.objects.get(number="A1140"), [101.0, 71, 7, 0.5])  # ذوبان خارج الحد: غير مطابقة ومحجوزة

        # شحنة أوميزول واصلة الآن: للمسار الكامل في العرض
        sup.register_shipment(imp_omez.permit, U["port"], "BL-56010", "ميناء عدن", [
            {"number": "OM302", "mfg_date": d(-45), "exp_date": d(-45 + 3 * 365), "quantity": 4000}])

        # منتج محلي: إفراج من المصنع
        g = Batch.objects.create(product=gluco, number="G0871", mfg_date=d(-60), exp_date=d(-60 + 3 * 365), quantity=9000,
                                 status=Batch.Status.RELEASED)
        Movement.objects.create(batch=g, kind="release", to_est=wadi, quantity=9000)

        # ---- التوزيع عبر السلسلة (بأرقام فواتير رسمية، لائحة التفتيش م10) ----
        inv = iter(range(7001, 9000))

        def mv(batch, kind, frm, to, qty, price=None, invoice=True):
            return sup.record_movement(batch, kind, frm, to, qty, price, invoice_no=f"F-{next(inv)}" if invoice and kind == "sale" else "")
        for code in ("B2405", "B2409"):
            b = Batch.objects.get(number=code)
            mv(b, "sale", noor, salam, 6000, 480)
            mv(b, "sale", noor, rayyan, 4000, 480)
            mv(b, "sale", salam, rahma, 300, 530)
            mv(b, "sale", salam, hikma, 200, 530)
            mv(b, "sale", salam, shifa, 150, 530)
            mv(b, "sale", rayyan, amal, 250, 530)
            mv(b, "sale", rayyan, nakheel, 200, 530, invoice=code != "B2409")  # بيع بلا فاتورة يظهر في البيان الدوري
        a = Batch.objects.get(number="A1132")
        mv(a, "sale", noor, salam, 3000, 760)
        mv(a, "sale", salam, rahma, 200, 800)
        mv(a, "sale", salam, shifa, 120, 800)
        mv(g, "sale", wadi, rayyan, 5000, 950)
        mv(g, "sale", rayyan, amal, 300, 1000)
        mv(g, "sale", rayyan, nakheel, 150, 1000)
        mv(Batch.objects.get(number="B2405"), "dispense", hikma, None, 2, 900)  # بيع أعلى من السعر المعتمد → تنبيه BR-14

        # ---- طلبات بحالات مختلفة لصندوق المهام ----
        reg1 = wf.create_application(U["noor"], noor, Service.REG_NEW, None, {
            "trade_name": "ديكلوفين", "strength": "50 ملغ", "form": "أقراص", "pack": "علبة 20 قرصًا",
            "substance_id": S["ديكلوفيناك صوديوم"].id, "site_id": s_delta.id, "dispense": "rx", "shelf_life_months": 36, "route": "جديد"})
        wf.submit(reg1, U["noor"]); wf.confirm_payment(reg1, reg1.invoice.reference)
        for at in reg1.attachments.all():
            at.file_name = at.name + ".pdf"; at.save()
        wf.check_completeness(reg1, U["reception"], U["reviewer1"])
        wf.review_stage(reg1, U["reviewer1"], "approve", "البيانات الإدارية مكتملة")

        reg2 = wf.create_application(U["noor"], noor, Service.REG_NEW, None, {
            "trade_name": "ميلوكسين", "strength": "15 ملغ", "form": "أقراص", "pack": "علبة 10 أقراص",
            "substance_id": S["ميلوكسيكام"].id, "site_id": s_nahr.id, "dispense": "rx", "shelf_life_months": 24, "route": "مثيل (جنيس)"})
        wf.submit(reg2, U["noor"]); wf.confirm_payment(reg2, reg2.invoice.reference)
        for at in reg2.attachments.all():
            at.file_name = at.name + ".pdf"; at.save()
        wf.check_completeness(reg2, U["reception"], U["reviewer2"])
        while reg2.status == "under_review":
            wf.review_stage(reg2, U["reviewer2"], "approve", "مطابق للمرجع، والتكافؤ الحيوي مثبت")
        session = CommitteeSession.objects.create(title="جلسة لجنة التسجيل رقم 14", date=today)
        session.agenda.add(reg2)
        wf.vote(session, reg2, U["c1"], "yes", True)

        prc = wf.create_application(U["bayan"], bayan, Service.PRICING, omez, {"cif_usd": 2.1, "origin_price": "2.9 دولار", "reference_prices": "الأردن 3.1، مصر 2.4"})
        wf.submit(prc, U["bayan"]); wf.confirm_payment(prc, prc.invoice.reference)
        for at in prc.attachments.all():
            at.file_name = at.name + ".pdf"; at.save()
        wf.check_completeness(prc, U["reception"], U["reviewer1"])
        prc.due_date = d(-2); prc.save()  # متأخر عن مهلته

        ren = wf.create_application(U["shifa"], shifa, Service.EST_RENEW, None, {})
        wf.submit(ren, U["shifa"]); wf.confirm_payment(ren, ren.invoice.reference)
        for at in ren.attachments.all()[:2]:
            at.file_name = at.name + ".pdf"; at.save()
        wf.check_completeness(ren, U["reception"])  # ينقصه مستند → استيضاح تلقائي

        imp_new = wf.create_application(U["bayan"], bayan, Service.IMPORT, omez, {"quantity": 6000, "port": "ميناء عدن"})
        wf.submit(imp_new, U["bayan"]); wf.confirm_payment(imp_new, imp_new.invoice.reference)
        for at in imp_new.attachments.all():
            at.file_name = at.name + ".pdf"; at.save()  # بانتظار فحص الاكتمال

        draft = wf.create_application(U["noor_staff"], noor, Service.IMPORT, amoxal, {"quantity": 5000, "port": "ميناء عدن"})

        # ---- مخالفات وغرامات من جدول اللائحة ----
        rule = lambda code: PenaltyRule.objects.get(code=code)
        v, _ = comp.record_violation(hikma, U["inspector"], rule("I28-03"), "بيع صنفين بأعلى من سعر الهيئة", items=2)
        comp.record_violation(ibnsina, U["inspector"], rule("I33"), "مزاولة النشاط بترخيص منتهٍ")
        comp.record_violation(salam, U["inspector"], rule("I28-05"), "الرطوبة غير مسجلة وأرفف ملاصقة للجدار")  # مهلة أسبوع
        # تعيين الموزعين (لائحة 333 م51)
        comp.appoint_distributor(U["head"], noor, salam, G["أمانة العاصمة"])
        comp.appoint_distributor(U["head"], noor, rayyan, G["عدن"])
        comp.appoint_distributor(U["head"], wadi, rayyan, G["عدن"])
        # الشكاوى والتظلمات (لائحة التفتيش م15 إلى م17 وم8)
        comp.receive_complaint(U["reception"], Complaint.Kind.COMPLAINT, "عبدالله سيف", "777000111", "تعز، شارع جمال",
                               "رفض صرف دواء بوصفة", "الصيدلية رفضت صرف وصفة أموكسال وطلبت سعرًا أعلى من المكتوب على العبوة",
                               establishment=shifa)
        g = comp.receive_complaint(U["reception"], Complaint.Kind.GRIEVANCE, "مدير صيدلية الحكمة", "771234567", "أمانة العاصمة",
                                   "تظلم من غرامة فرق السعر", "الفرق ناتج عن قائمة أسعار قديمة وصلت من المورد، ونطلب الإعفاء",
                                   violation=v)
        comp.refer_complaint(g, U["head"], "ثبت البيع بسعر أعلى في صنف واحد فقط من الصنفين")

        # ---- سحب سابق للعرض في البوابة العامة ----
        old = Batch.objects.create(product=amoxal, number="A1101", mfg_date=d(-400), exp_date=d(330), quantity=4000, status="released")
        Movement.objects.create(batch=old, kind="release", to_est=noor, quantity=4000, at=timezone.now() - timedelta(days=300))
        mv(old, "sale", noor, salam, 1000, 760); mv(old, "sale", salam, rahma, 80, 800); mv(old, "sale", salam, amal, 60, 800)
        r = sup.issue_recall(old, U["dg"], 2, "تغير لون الكبسولات في عينات من السوق")
        for n in r.notices.all()[:2]:
            sup.acknowledge_recall(n, n.quantity_held)

        # ---- التفتيش والبلاغات ----
        for e, k in [(shifa, "routine"), (ibnsina, "follow"), (hikma, "complaint"), (bayan, "routine")]:
            InspectionVisit.objects.create(establishment=e, inspector=U["inspector"], kind=k, planned_for=today)
        # محضر ضبط في صيدلية الحكمة والعينة في المختبر (لائحة التفتيش م18)
        comp.open_seizure(U["inspector"], hikma, [(Batch.objects.get(number="B2409"), 50)],
                          "عبوات بلون باهت ومشكوك في ظروف تخزينها", rule=rule("I28-13"), violator_signed=True)
        # طلب إتلاف من مخزن السلام للكمية المسحوبة لديه (لائحة التفتيش م42)
        comp.request_destruction(salam, U["salam"], [(old, 860)])
        sup.create_report("adverse", "أموكسال", "طفح جلدي وحكة بعد الجرعة الثانية", "A1132", reporter_type="صيدلي", governorate="عدن")
        sup.create_report("suspect", "سيتافين", "عبوة بلون مختلف ورقم تشغيلة غير مقروء في سوق شعبي", "", governorate="تعز")

    def permits_demo(self):
        """تصاريح نقل بحالات مختلفة. تأتي بعد تهيئة الموظفين لأن الاعتماد يحتاج قرار تعيين."""
        from apps.control.models import Branch, RefItem
        from apps.permits import services as ps
        from apps.permits.models import Driver, PermitItem, TransportPermit as T, Vehicle
        today = timezone.localdate()
        U = {u.username: u for u in User.objects.all()}
        e = {x.name: x for x in E.objects.all()}
        noor, salam, rayyan, wadi = e["شركة النور للأدوية"], e["مخزن السلام للأدوية"], e["مخزن الريان للأدوية"], e["مصنع الوادي للأدوية"]
        kind = RefItem.objects.filter(category="vehicle_kind").first()
        pk_ = RefItem.objects.filter(category="permit_kind").first()
        mode = RefItem.objects.filter(category="transport_mode").first()
        hq = Branch.objects.order_by("pk").first()
        v1 = Vehicle.objects.create(plate="12345/1", kind=kind, color="أبيض", cooled=True, owner=noor)
        v2 = Vehicle.objects.create(plate="67890/2", kind=kind, color="أزرق", cooled=True, owner=wadi)
        d1 = Driver.objects.create(name="سائق تجريبي أول", id_no="01010000001", phone="770000001", license_no="DL-0001", establishment=noor)
        d2 = Driver.objects.create(name="سائق تجريبي ثانٍ", id_no="01010000002", phone="770000002", license_no="DL-0002", establishment=wadi)

        def new(sender, receiver, frm, to, veh, drv, batches, user, invoice):
            p = T.objects.create(sender=sender, receiver=receiver, from_place=frm, to_place=to, vehicle=veh, driver=drv, kind=pk_,
                                 transport_mode=mode, branch=hq, cartons=12, invoice_no=invoice, invoice_date=today, travel_date=today,
                                 created_by=user)
            for i, (num, qty, bonus) in enumerate(batches, 1):
                b = Batch.objects.select_related("product").get(number=num)
                d = ps.enrich_item({"trade_name": b.product.trade_name, "batch_no": b.number, "qty": qty, "bonus": bonus,
                                    "unit": "علبة"})
                PermitItem.objects.create(permit=p, line=i, product_id=d.pop("product", None), batch_id=d.pop("batch", None),
                                          source="registry", **{k: v for k, v in d.items() if hasattr(PermitItem, k)})
            ps.PermitEvent.objects.create(permit=p, user=user, action="create", to_status=p.status)
            return p

        # 1) صادر وساري
        p1 = new(noor, salam, "أمانة العاصمة", "أمانة العاصمة", v1, d1, [("B2405", 200, 10), ("A1132", 100, 0)], U["noor"], "F-9101")
        p1.use = T.Use.MULTI
        p1.save()
        ps.transition(U["noor"], p1, "submit")
        ps.transition(U["reception"], p1, "receive")
        ps.transition(U["reviewer1"], p1, "refer")
        ps.transition(U["dg"], p1, "approve")
        ps.transition(U["inspector"], p1, "execute", place="نقطة تفتيش تجريبية", note="مطابق")
        # 2) بانتظار الاعتماد
        p2 = new(wadi, rayyan, "حضرموت", "عدن", v2, d2, [("G0871", 400, 20)], U["wadi"], "F-9102")
        ps.transition(U["wadi"], p2, "submit")
        ps.transition(U["reception"], p2, "receive")
        ps.transition(U["reviewer2"], p2, "refer")
        # 3) أعيد لاستكمال البيانات
        p3 = new(noor, rayyan, "أمانة العاصمة", "عدن", v1, None, [("B2409", 150, 0)], U["noor"], "F-9103")
        ps.transition(U["noor"], p3, "submit")
        ps.transition(U["reception"], p3, "return", note="بيانات السائق ناقصة")
        # 4) مسودة ومستلم غير مسجل
        p4 = new(noor, None, "أمانة العاصمة", "تعز", v1, d1, [("B2405", 50, 0)], U["noor_staff"], "")
        p4.receiver_name, p4.receiver_address = "مستشفى تجريبي", "تعز"
        p4.save()
