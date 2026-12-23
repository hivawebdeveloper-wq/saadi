"""
تست‌های امور مالی و حسابرسی.

مهم‌ترین تست‌های این فایل درباره‌ی چیزهایی‌اند که اگر بشکنند، هیچ خطایی
تولید نمی‌کنند ولی سامانه دیگر قابل حسابرسی نیست:

    SeparationOfDutiesTest  — ثبت‌کننده تأییدکننده نیست، حسابرس نمی‌نویسد
    ImmutableLedgerTest     — سند ویرایش و حذف نمی‌شود
    CorrectingEntryTest     — اصلاح فقط با سند اصلاحی
    PeriodClosingTest       — دوره‌ی بسته سند نمی‌پذیرد
    ReminderTest            — یادآوری ساخته می‌شود ولی ارسال نمی‌شود
"""

from __future__ import annotations

import datetime
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import (
    Guardian,
    GuardianLink,
    Student,
    StudentEnrollment,
    User,
)
from apps.finance import services
from apps.finance.gateways import (
    PaymentGateway,
    StartResult,
    VerifyResult,
    get_gateway,
)
from apps.finance.models import (
    BankTransaction,
    Department,
    Discount,
    Expense,
    FeeKind,
    FinanceAuditLog,
    FiscalPeriod,
    ImmutableError,
    LedgerAccount,
    LedgerEntry,
    Payment,
    Reminder,
    ReminderChannelChoice,
    ReminderStage,
    ReminderTemplate,
    SalaryRecord,
    StudentAccount,
)
from apps.finance.money import format_money, format_rial, to_money
from apps.schools.models import (
    AcademicYear,
    Classroom,
    Grade,
    Major,
    Province,
    School,
    SchoolMajorOffering,
)
from apps.teachers.models import StaffRole, Teacher

TOMAN = Decimal("1")


def valid_national_id(seed: int) -> str:
    base = f"{seed:09d}"
    total = sum(int(base[i]) * (10 - i) for i in range(9))
    r = total % 11
    return base + str(r if r < 2 else 11 - r)


class FinanceFixture(TestCase):
    """
    یک مدرسه با دوره‌ی مالی باز، دو دانش‌آموز، یک ولی و کاربران نقش‌های مالی.

    ⚠ بازه‌ی سال تحصیلی و دوره‌ی مالی نسبت به «امروز» ساخته می‌شود و نه با
    تاریخ ثابت. با تاریخ ثابت، تست‌ها یک سال بعد بی‌صدا می‌شکستند چون
    سند خارج از بازه‌ی دوره رد می‌شود.
    """

    @classmethod
    def setUpTestData(cls):
        cls.today = timezone.localdate()
        cls.year_start = cls.today - datetime.timedelta(days=90)
        cls.year_end = cls.today + datetime.timedelta(days=180)

        cls.province = Province.objects.create(name="خراسان رضوی", code="09")
        cls.year = AcademicYear.objects.create(
            label="۱۴۰۴-۱۴۰۵", start_date=cls.year_start,
            end_date=cls.year_end, is_current=True,
        )
        cls.school = School.objects.create(
            name="هنرستان سمپاد سعدی", code="1001",
            province=cls.province, city="مشهد",
        )
        cls.grade = Grade.objects.create(level=10, name="دهم")
        cls.major = Major.objects.create(name="گرافیک", slug="گرافیک",
                                         cluster=Major.Cluster.ART)
        SchoolMajorOffering.objects.create(
            school=cls.school, academic_year=cls.year,
            grade=cls.grade, major=cls.major,
        )
        cls.classroom = Classroom.objects.create(
            school=cls.school, academic_year=cls.year, grade=cls.grade,
            major=cls.major, label="دهم گرافیک ۱",
        )

        cls.period = FiscalPeriod.objects.create(
            school=cls.school, academic_year=cls.year,
            title="سال مالی جاری",
            start_date=cls.year_start, end_date=cls.year_end,
        )

        # ── کاربران ─────────────────────────────────────────────────────────
        cls.finance = cls._user("mali", User.Role.FINANCE_OFFICER, "زهرا", "مالکی")
        cls.finance2 = cls._user("mali2", User.Role.FINANCE_OFFICER, "نگار", "صدری")
        cls.principal = cls._user("modir", User.Role.PRINCIPAL, "رضا", "سعیدی")
        cls.deputy = cls._user("moaven", User.Role.DEPUTY_EXECUTIVE, "علی", "نوری")
        cls.auditor = cls._user("hesabres", User.Role.AUDITOR, "مینا", "فرهادی")
        cls.teacher_user = cls._user("ostad", User.Role.TEACHER, "مرجان", "شرفی")
        cls.teacher = Teacher.objects.create(
            school=cls.school, first_name="مرجان", last_name="شرفی",
            primary_role=StaffRole.ACADEMIC_TEACHER, user=cls.teacher_user,
        )

        # ── دانش‌آموزان ─────────────────────────────────────────────────────
        cls.amin = cls._student(1, "امین", "رضایی")
        cls.sara = cls._student(2, "سارا", "کریمی")

        # ── ولی ─────────────────────────────────────────────────────────────
        cls.guardian_user = cls._user("vali", User.Role.GUARDIAN, "حسن", "رضایی",
                                      school=None)
        cls.guardian = Guardian.objects.create(
            user=cls.guardian_user, national_id=valid_national_id(77),
            first_name="حسن", last_name="رضایی", mobile="09150001122",
        )
        cls.link = GuardianLink.objects.create(
            guardian=cls.guardian, student=cls.amin,
            relation=GuardianLink.Relation.FATHER,
            is_verified=True, is_primary=True, can_view_finance=True,
        )

        cls.department = Department.objects.create(
            school=cls.school, name="کارگاه گرافیک", code="GR",
        )

    @classmethod
    def _user(cls, username, role, first, last, school="default"):
        return User.objects.create_user(
            username=username, password="pw-test-12345", role=role,
            first_name=first, last_name=last,
            school=cls.school if school == "default" else school,
        )

    @classmethod
    def _student(cls, seed, first, last):
        student = Student.objects.create(
            national_id=valid_national_id(seed), first_name=first,
            last_name=last, school=cls.school,
        )
        StudentEnrollment.objects.create(
            student=student, academic_year=cls.year, school=cls.school,
            grade=cls.grade, major=cls.major, classroom=cls.classroom,
            is_verified=True,
        )
        return student

    # ── کمک‌کننده‌ها ─────────────────────────────────────────────────────────

    def account_for(self, student=None, *, tuition=12_000_000):
        account = services.ensure_account(student or self.amin, self.year)
        if tuition:
            services.add_fee_item(
                account, kind=FeeKind.TUITION, title="شهریه سال تحصیلی",
                amount=tuition, user=self.finance,
            )
        return account

    def a_payment(self, account=None, *, amount=3_000_000, recorder=None):
        account = account or self.account_for()
        return services.record_payment(
            account, amount=amount, method=Payment.Method.RECEIPT,
            reference="۱۲۳۴۵۶", user=recorder or self.finance,
        )

    def an_expense(self, *, amount=500_000, submitter=None):
        return services.submit_expense(
            school=self.school, period=self.period, department=self.department,
            title="خرید کاغذ A3", amount=amount,
            user=submitter or self.finance,
        )


# ═══════════════════════════════════════════════════════════════════════════
# نمایش مبلغ
# ═══════════════════════════════════════════════════════════════════════════

class MoneyTest(TestCase):
    """جداکننده‌ی هزارگان باید فارسی باشد، نه کامای لاتین."""

    def test_thousands_separator_is_persian(self):
        self.assertEqual(format_money(1_250_000), "۱٬۲۵۰٬۰۰۰")
        self.assertNotIn(",", format_money(1_250_000))

    def test_rial_adds_unit(self):
        self.assertTrue(format_rial(5000).endswith("ریال"))

    def test_empty_is_dash(self):
        self.assertEqual(format_money(None), "—")

    def test_parses_persian_digits_and_separators(self):
        self.assertEqual(to_money("۱٬۲۵۰٬۰۰۰"), Decimal("1250000"))
        self.assertEqual(to_money("1,250,000"), Decimal("1250000"))

    def test_garbage_becomes_zero_and_not_an_exception(self):
        """
        ورودی نامعتبر نباید ۵۰۰ بدهد؛ مبلغ صفر در فرم با پیام «مبلغ باید
        بزرگ‌تر از صفر باشد» برمی‌گردد که برای کاربر قابل فهم است.
        """
        self.assertEqual(to_money("abc"), Decimal("0"))


# ═══════════════════════════════════════════════════════════════════════════
# پرونده‌ی مالی
# ═══════════════════════════════════════════════════════════════════════════

class StudentAccountTest(FinanceFixture):

    def test_balance_is_charges_minus_discount_minus_confirmed_payments(self):
        account = self.account_for(tuition=10_000_000)
        services.grant_discount(account, kind=Discount.Kind.SCHOLARSHIP,
                                amount=2_000_000, reason="بورسیه استعداد",
                                user=self.principal)
        self.assertEqual(account.payable_total, Decimal("8000000"))
        self.assertEqual(account.balance, Decimal("8000000"))

    def test_pending_payment_does_not_reduce_balance(self):
        """
        فیشِ تأییدنشده هنوز پول نیست. اگر در مانده اثر می‌گذاشت، یک فیش
        جعلی می‌توانست بدهی خانواده‌ای را صفر نشان بدهد.
        """
        account = self.account_for(tuition=10_000_000)
        self.a_payment(account, amount=4_000_000)
        self.assertEqual(account.paid_total, Decimal("0"))
        self.assertEqual(account.balance, Decimal("10000000"))

    def test_percent_discount_is_stored_as_amount(self):
        account = self.account_for(tuition=10_000_000)
        discount = services.grant_discount(
            account, kind=Discount.Kind.SIBLING, percent=20,
            reason="تخفیف خواهر و برادر", user=self.principal)
        self.assertEqual(discount.amount, Decimal("2000000"))
        self.assertEqual(discount.percent, 20)

    def test_discount_amount_does_not_grow_when_new_fee_added(self):
        """
        دلیل ذخیره‌ی مبلغ به‌جای درصد: افزودن ردیف تازه نباید تخفیف
        توافق‌شده را بی‌صدا بزرگ کند.
        """
        account = self.account_for(tuition=10_000_000)
        discount = services.grant_discount(
            account, kind=Discount.Kind.DISCOUNT, percent=10,
            reason="تخفیف", user=self.principal)
        services.add_fee_item(account, kind=FeeKind.TRIP, title="اردو",
                              amount=5_000_000, user=self.finance)
        discount.refresh_from_db()
        self.assertEqual(discount.amount, Decimal("1000000"))

    def test_fee_items_are_separated_by_kind(self):
        account = self.account_for(tuition=10_000_000)
        for kind, amount in ((FeeKind.EXTRA, 1_000_000),
                             (FeeKind.WORKSHOP, 2_000_000),
                             (FeeKind.TRIP, 500_000),
                             (FeeKind.TRANSPORT, 3_000_000)):
            services.add_fee_item(account, kind=kind, title="ردیف",
                                  amount=amount, user=self.finance)
        kinds = set(account.fee_items.values_list("kind", flat=True))
        self.assertEqual(
            kinds,
            {FeeKind.TUITION, FeeKind.EXTRA, FeeKind.WORKSHOP,
             FeeKind.TRIP, FeeKind.TRANSPORT},
        )

    def test_zero_amount_fee_is_rejected(self):
        account = self.account_for(tuition=0)
        with self.assertRaises(ValidationError):
            services.add_fee_item(account, kind=FeeKind.TUITION, title="x",
                                  amount=0, user=self.finance)


class InstallmentTest(FinanceFixture):

    def test_remainder_goes_to_first_installment(self):
        """
        باقی‌مانده‌ی تقسیم به قسط اول می‌رود و نه آخر، تا خانواده در پایان
        سال یک مبلغ کوچکِ غیرمنتظره نبیند.
        """
        account = self.account_for(tuition=10_000_003)
        rows = services.build_installments(
            account, count=3, first_due=self.today, user=self.finance)
        amounts = [r.amount for r in rows]
        self.assertEqual(sum(amounts), Decimal("10000003"))
        self.assertGreater(amounts[0], amounts[1])
        self.assertEqual(amounts[1], amounts[2])

    def test_due_dates_follow_interval(self):
        account = self.account_for()
        rows = services.build_installments(
            account, count=3, first_due=self.today, interval_days=30,
            user=self.finance)
        self.assertEqual(rows[2].due_date,
                         self.today + datetime.timedelta(days=60))

    def test_rebuilding_installments_is_refused(self):
        account = self.account_for()
        services.build_installments(account, count=2, first_due=self.today,
                                    user=self.finance)
        with self.assertRaises(ValidationError):
            services.build_installments(account, count=4, first_due=self.today,
                                        user=self.finance)

    def test_settled_state_comes_from_confirmed_payments(self):
        account = self.account_for(tuition=4_000_000)
        rows = services.build_installments(account, count=2,
                                           first_due=self.today,
                                           user=self.finance)
        first = rows[0]
        payment = services.record_payment(
            account, amount=first.amount, method=Payment.Method.CASH,
            installment=first, user=self.finance)
        self.assertFalse(first.is_settled)

        services.confirm_payment(payment, self.principal)
        self.assertTrue(first.is_settled)


# ═══════════════════════════════════════════════════════════════════════════
# ⚠ تفکیک وظایف — قلب این فاز
# ═══════════════════════════════════════════════════════════════════════════

class SeparationOfDutiesTest(FinanceFixture):
    """
    قاعده‌های تفکیک وظایف باید در کد اجرا شوند و نه فقط در رابط کاربری.

    رابط کاربری دکمه را پنهان می‌کند، ولی ویو را می‌شود با درخواست دستی
    دور زد. این تست‌ها سرویس را مستقیم صدا می‌زنند تا ثابت شود لایه‌ی
    واقعی محافظت، سرویس است.
    """

    # ── حسابرس هیچ چیز نمی‌نویسد ────────────────────────────────────────────

    def test_auditor_cannot_add_fee(self):
        account = self.account_for()
        with self.assertRaises(PermissionDenied):
            services.add_fee_item(account, kind=FeeKind.TUITION, title="x",
                                  amount=1000, user=self.auditor)

    def test_auditor_cannot_confirm_payment(self):
        payment = self.a_payment()
        with self.assertRaises(PermissionDenied):
            services.confirm_payment(payment, self.auditor)

    def test_auditor_cannot_post_ledger_entry(self):
        with self.assertRaises(PermissionDenied):
            services.post_entry(
                school=self.school, period=self.period,
                kind=LedgerEntry.Kind.RECEIPT, amount=1000,
                occurred_on=self.today,
                debit_account=LedgerAccount.BANK,
                credit_account=LedgerAccount.TUITION_INCOME,
                description="دستی", user=self.auditor,
            )

    def test_auditor_cannot_close_period(self):
        with self.assertRaises(PermissionDenied):
            services.close_period(self.period, self.auditor)

    def test_auditor_cannot_queue_reminders(self):
        with self.assertRaises(PermissionDenied):
            services.queue_reminders(self.school, user=self.auditor)

    def test_superuser_flag_does_not_rescue_the_auditor_role(self):
        """
        خاصیت «فقط خواندنی» به نقش گره خورده و نه به پرچم superuser —
        چون در عمل پیش می‌آید که به حساب حسابرس پرچم داده شود.
        """
        self.auditor.is_superuser = True
        self.auditor.save(update_fields=["is_superuser"])
        with self.assertRaises(PermissionDenied):
            services.assert_writable(self.auditor)

    def test_auditor_can_read_the_ledger(self):
        payment = self.a_payment()
        services.confirm_payment(payment, self.principal)
        self.client.force_login(self.auditor)
        response = self.client.get(reverse("finance:ledger"))
        self.assertEqual(response.status_code, 200)

    def test_auditor_is_refused_by_every_write_view(self):
        """
        دکوراتورهای ویو هم باید ببندند، نه فقط سرویس. اگر روزی سرویسی
        بدون assert_writable نوشته شود، این تست همچنان نگه می‌دارد.
        """
        account = self.account_for()
        self.client.force_login(self.auditor)
        write_urls = [
            reverse("finance:fee_add", args=[account.pk]),
            reverse("finance:discount_add", args=[account.pk]),
            reverse("finance:installments_build", args=[account.pk]),
            reverse("finance:payment_add", args=[account.pk]),
            reverse("finance:reminders_run"),
            reverse("finance:expense_create"),
            reverse("finance:period_create"),
            reverse("finance:budget_save"),
            reverse("finance:salary_add"),
        ]
        for url in write_urls:
            with self.subTest(url=url):
                self.assertEqual(self.client.post(url, {}).status_code, 403)

    # ── ثبت‌کننده‌ی پرداخت، تأییدکننده نیست ──────────────────────────────────

    def test_recorder_cannot_confirm_own_payment(self):
        payment = self.a_payment(recorder=self.finance)
        with self.assertRaises(PermissionDenied):
            services.confirm_payment(payment, self.finance)
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.Status.PENDING)

    def test_another_person_can_confirm(self):
        payment = self.a_payment(recorder=self.finance)
        entry = services.confirm_payment(payment, self.finance2)
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.Status.CONFIRMED)
        self.assertEqual(payment.confirmed_by, self.finance2)
        self.assertEqual(entry.kind, LedgerEntry.Kind.RECEIPT)

    def test_recorder_cannot_confirm_through_the_view_either(self):
        payment = self.a_payment(recorder=self.finance)
        self.client.force_login(self.finance)
        self.client.post(reverse("finance:payment_confirm", args=[payment.pk]))
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.Status.PENDING)

    # ── هزینه: سه امضای متفاوت ──────────────────────────────────────────────

    def test_submitter_cannot_give_first_approval(self):
        expense = self.an_expense(submitter=self.principal)
        with self.assertRaises(PermissionDenied):
            services.approve_expense_first(expense, self.principal)

    def test_first_approver_cannot_give_final_approval(self):
        expense = self.an_expense(submitter=self.finance)
        services.approve_expense_first(expense, self.deputy)
        with self.assertRaises(PermissionDenied):
            services.approve_expense_final(expense, self.deputy)

    def test_three_different_people_complete_the_expense(self):
        expense = self.an_expense(submitter=self.finance)
        services.approve_expense_first(expense, self.deputy)
        entry = services.approve_expense_final(expense, self.principal)
        expense.refresh_from_db()
        self.assertEqual(expense.status, Expense.Status.APPROVED)
        self.assertEqual(entry.kind, LedgerEntry.Kind.PAYMENT)
        self.assertEqual(entry.debit_account, LedgerAccount.EXPENSE)

    def test_final_approval_needs_first_approval(self):
        expense = self.an_expense(submitter=self.finance)
        with self.assertRaises(ValidationError):
            services.approve_expense_final(expense, self.principal)

    def test_finance_officer_cannot_approve_expense_in_the_view(self):
        """
        بخش finance_approve عمداً مسئول مالی را شامل نمی‌شود: کسی که هزینه
        ثبت می‌کند نباید همان کسی باشد که تأییدش می‌کند.
        """
        expense = self.an_expense(submitter=self.finance)
        self.client.force_login(self.finance)
        response = self.client.post(
            reverse("finance:expense_decide", args=[expense.pk]),
            {"action": "first"},
        )
        self.assertEqual(response.status_code, 403)
        expense.refresh_from_db()
        self.assertEqual(expense.status, Expense.Status.SUBMITTED)

    def test_submitter_cannot_reject_own_expense(self):
        expense = self.an_expense(submitter=self.principal)
        with self.assertRaises(PermissionDenied):
            services.reject_expense(expense, self.principal, "پشیمان شدم")


# ═══════════════════════════════════════════════════════════════════════════
# ⚠ سند غیرقابل تغییر
# ═══════════════════════════════════════════════════════════════════════════

class ImmutableLedgerTest(FinanceFixture):
    """
    دفتری که ردیف‌هایش قابل ویرایش باشد هیچ ارزش اثباتی ندارد.

    این محافظت در خود مدل است و نه در ویو، چون ویو را می‌شود دور زد:
    شل جنگو، اسکریپت مدیریتی، پنل ادمین.
    """

    def _entry(self):
        payment = self.a_payment()
        return services.confirm_payment(payment, self.principal)

    def test_saving_an_existing_entry_raises(self):
        entry = self._entry()
        entry.description = "دست‌کاری‌شده"
        with self.assertRaises(ImmutableError):
            entry.save()

    def test_deleting_an_entry_raises(self):
        entry = self._entry()
        with self.assertRaises(ImmutableError):
            entry.delete()

    def test_bulk_delete_raises_too(self):
        """
        `Model.objects.filter(...).delete()` متد مدل را صدا نمی‌زند، پس
        باید جداگانه بسته شود.
        """
        self._entry()
        with self.assertRaises(ImmutableError):
            LedgerEntry.objects.all().delete()

    def test_audit_log_is_immutable(self):
        log = FinanceAuditLog.record(
            FinanceAuditLog.Action.LEDGER_POSTED, user=self.finance,
            school=self.school, description="آزمایشی")
        log.description = "عوض‌شده"
        with self.assertRaises(ImmutableError):
            log.save()
        with self.assertRaises(ImmutableError):
            log.delete()

    def test_document_numbers_are_sequential_per_period(self):
        first = self._entry()
        second = services.confirm_payment(
            self.a_payment(self.account_for(self.sara)), self.principal)
        self.assertEqual(second.number, first.number + 1)

    def test_debit_and_credit_must_differ(self):
        with self.assertRaises(ValidationError):
            services.post_entry(
                school=self.school, period=self.period,
                kind=LedgerEntry.Kind.RECEIPT, amount=1000,
                occurred_on=self.today,
                debit_account=LedgerAccount.BANK,
                credit_account=LedgerAccount.BANK,
                description="سند ناتراز", user=self.finance,
            )


class CorrectingEntryTest(FinanceFixture):
    """
    ⚠ اصلاح سند فقط با سند اصلاحی. این قلب حسابرسی این فاز است.
    """

    def _entry(self, amount=3_000_000):
        payment = self.a_payment(amount=amount)
        return services.confirm_payment(payment, self.principal)

    def test_correction_reverses_kind_and_accounts(self):
        entry = self._entry()
        correction = services.issue_correction(
            entry, self.finance, "مبلغ فیش اشتباه وارد شده بود")

        self.assertTrue(correction.is_correction)
        self.assertEqual(correction.corrects_id, entry.pk)
        self.assertEqual(correction.amount, entry.amount)
        self.assertEqual(correction.kind, LedgerEntry.Kind.PAYMENT)
        self.assertEqual(correction.debit_account, entry.credit_account)
        self.assertEqual(correction.credit_account, entry.debit_account)

    def test_both_entries_stay_in_the_ledger(self):
        entry = self._entry()
        services.issue_correction(entry, self.finance, "اشتباه")
        self.assertEqual(LedgerEntry.objects.count(), 2)
        self.assertTrue(LedgerEntry.objects.filter(pk=entry.pk).exists())

    def test_corrected_entry_is_excluded_from_reports(self):
        """
        جمع دو سند صفر است، پس گزارش نباید هیچ‌کدام را بشمارد — ولی هر دو
        در دفتر می‌مانند.
        """
        entry = self._entry(amount=3_000_000)
        services.issue_correction(entry, self.finance, "اشتباه")
        rows = services.ledger_report(
            self.school, since=self.year_start, until=self.year_end,
            group="year")
        totals = services.report_totals(rows)
        self.assertEqual(totals.receipts, Decimal("0"))
        self.assertEqual(totals.payments, Decimal("0"))

    def test_correction_needs_a_reason(self):
        entry = self._entry()
        with self.assertRaises(ValidationError):
            services.issue_correction(entry, self.finance, "   ")

    def test_an_entry_is_corrected_only_once(self):
        entry = self._entry()
        services.issue_correction(entry, self.finance, "اشتباه")
        with self.assertRaises(ValidationError):
            services.issue_correction(entry, self.finance, "باز هم اشتباه")

    def test_a_correction_cannot_itself_be_corrected(self):
        entry = self._entry()
        correction = services.issue_correction(entry, self.finance, "اشتباه")
        with self.assertRaises(ValidationError):
            services.issue_correction(correction, self.finance, "اشتباه دوم")

    def test_correction_is_logged(self):
        entry = self._entry()
        services.issue_correction(entry, self.finance, "اشتباه تایپی")
        self.assertTrue(FinanceAuditLog.objects.filter(
            action=FinanceAuditLog.Action.LEDGER_CORRECTED).exists())

    def test_correction_is_the_only_path_the_view_offers(self):
        entry = self._entry()
        self.client.force_login(self.finance)
        self.client.post(reverse("finance:ledger_correct", args=[entry.pk]),
                         {"reason": "اشتباه در مبلغ"})
        entry.refresh_from_db()
        self.assertTrue(entry.is_corrected)


# ═══════════════════════════════════════════════════════════════════════════
# بستن دوره‌ی مالی
# ═══════════════════════════════════════════════════════════════════════════

class PeriodClosingTest(FinanceFixture):

    def test_closing_refuses_while_documents_are_open(self):
        self.a_payment()
        with self.assertRaises(ValidationError):
            services.close_period(self.period, self.principal)

    def test_closed_period_accepts_no_new_entry(self):
        services.close_period(self.period, self.principal)
        with self.assertRaises(ValidationError):
            services.post_entry(
                school=self.school, period=self.period,
                kind=LedgerEntry.Kind.RECEIPT, amount=1000,
                occurred_on=self.today,
                debit_account=LedgerAccount.BANK,
                credit_account=LedgerAccount.TUITION_INCOME,
                description="سند بعد از بستن", user=self.finance,
            )

    def test_closed_period_accepts_no_payment_confirmation(self):
        payment = self.a_payment()
        services.reject_payment(payment, self.principal, "آزمایش")
        services.close_period(self.period, self.principal)

        other = self.a_payment(amount=1_000_000)
        with self.assertRaises(ValidationError):
            services.confirm_payment(other, self.principal)

    def test_closing_twice_is_refused(self):
        services.close_period(self.period, self.principal)
        with self.assertRaises(ValidationError):
            services.close_period(self.period, self.principal)

    def test_closing_records_who_and_when(self):
        services.close_period(self.period, self.principal, note="پایان سال")
        self.period.refresh_from_db()
        self.assertTrue(self.period.is_closed)
        self.assertEqual(self.period.closed_by, self.principal)
        self.assertIsNotNone(self.period.closed_at)

    def test_only_management_can_close_through_the_view(self):
        self.client.force_login(self.finance)
        response = self.client.post(
            reverse("finance:period_close", args=[self.period.pk]))
        self.assertEqual(response.status_code, 403)
        self.period.refresh_from_db()
        self.assertFalse(self.period.is_closed)

    def test_correction_of_a_closed_period_goes_to_the_open_one(self):
        """
        اصلاحِ دوره‌ی بسته در دوره‌ی باز بعدی ثبت می‌شود — همان کاری که با
        دفتر کاغذی می‌کنند.
        """
        payment = self.a_payment()
        entry = services.confirm_payment(payment, self.principal)
        services.close_period(self.period, self.principal)

        nxt = FiscalPeriod.objects.create(
            school=self.school, academic_year=self.year, title="دوره‌ی بعد",
            start_date=self.today, end_date=self.year_end,
        )
        correction = services.issue_correction(entry, self.finance, "اصلاح")
        self.assertEqual(correction.period_id, nxt.pk)
        self.assertEqual(correction.number, 1)


# ═══════════════════════════════════════════════════════════════════════════
# ⚠ یادآوری — ساخته می‌شود، ارسال نمی‌شود
# ═══════════════════════════════════════════════════════════════════════════

class ReminderTest(FinanceFixture):
    """
    یادآوری اقساط فقط در صف قرار می‌گیرد.

    ارسال واقعی کار فاز اطلاع‌رسانی است. دلیل این تفکیک در
    apps/finance/reminders.py نوشته شده: یادآوری مالی حساس‌ترین پیام
    سامانه است و اشتباهش برگشت‌پذیر نیست.
    """

    def setUp(self):
        self.account = self.account_for(tuition=6_000_000)
        self.rows = services.build_installments(
            self.account, count=2,
            first_due=self.today + datetime.timedelta(days=5),
            user=self.finance)
        services.ensure_default_templates(self.school)

    def test_default_templates_are_respectful(self):
        """
        لحن پیش‌فرض نباید تهدیدآمیز باشد. خانواده‌ای که قسط عقب افتاده
        معمولاً خودش می‌داند؛ لحن مطالبه‌گر رابطه‌ی مدرسه و خانواده را
        خراب می‌کند.
        """
        harsh = ["اخطار", "جریمه", "محروم", "عواقب", "مسدود", "اقدام قانونی"]
        for template in ReminderTemplate.objects.all():
            for word in harsh:
                self.assertNotIn(word, template.body,
                                 f"واژه‌ی «{word}» در قالب «{template.title}»")
            self.assertIn("گرامی", template.body)

    def test_three_stages_exist_and_are_configurable(self):
        stages = set(ReminderTemplate.objects.values_list("stage", flat=True))
        self.assertEqual(
            stages,
            {ReminderStage.BEFORE, ReminderStage.ON_DUE, ReminderStage.AFTER})

    def test_queue_creates_reminder_without_sending(self):
        batch = services.queue_reminders(self.school, user=self.finance)
        self.assertEqual(batch.count, 1)
        reminder = batch.queued[0]
        self.assertEqual(reminder.status, Reminder.Status.QUEUED)
        self.assertIsNone(reminder.sent_at)
        self.assertEqual(reminder.provider_ref, "")

    def test_nothing_is_marked_sent_anywhere(self):
        services.queue_reminders(self.school, user=self.finance)
        self.assertFalse(
            Reminder.objects.exclude(status=Reminder.Status.QUEUED).exists(),
            "هیچ یادآوری‌ای نباید در این فاز وضعیت «ارسال‌شده» بگیرد.",
        )

    def test_finance_app_never_calls_a_delivery_tool(self):
        """
        بررسی متنی: هیچ‌جای اپ مالی نباید ابزار ارسال را صدا بزند.

        هدف این است که وقتی فاز اطلاع‌رسانی ساخته شد، کسی مستقیم از دل
        محاسبه‌ی قسط پیامک نفرستد؛ مسیر درست، واسط reminders.py است.
        """
        import pathlib

        from django.conf import settings

        banned = ("send_mail", "EmailMessage", "send_sms", "requests.post")
        root = pathlib.Path(settings.BASE_DIR) / "apps" / "finance"
        offenders = []
        for path in root.rglob("*.py"):
            code = "\n".join(
                line for line in path.read_text(encoding="utf-8").splitlines()
                if not line.strip().startswith("#")
            )
            for word in banned:
                if word in code:
                    offenders.append(f"{path.name}: {word}")
        self.assertFalse(offenders, f"ابزار ارسال در اپ مالی: {offenders}")

    def test_queue_is_idempotent_for_the_same_day(self):
        """
        دو بار اجرای صف‌ساز نباید دو پیام یکسان برای خانواده بسازد.
        """
        services.queue_reminders(self.school, user=self.finance)
        second = services.queue_reminders(self.school, user=self.finance)
        self.assertEqual(second.count, 0)
        self.assertEqual(second.duplicate, 1)
        self.assertEqual(Reminder.objects.count(), 1)

    def test_body_is_rendered_with_real_values(self):
        batch = services.queue_reminders(self.school, user=self.finance)
        body = batch.queued[0].body
        self.assertIn(self.guardian.full_name, body)
        self.assertIn(self.amin.full_name, body)
        self.assertIn(self.school.name, body)
        self.assertNotIn("{", body, "جای‌گذاری قالب کامل انجام نشده است.")

    def test_body_snapshot_survives_template_edits(self):
        """
        متن در لحظه‌ی صف ذخیره می‌شود؛ ویرایش بعدیِ قالب نباید سابقه را
        عوض کند.
        """
        batch = services.queue_reminders(self.school, user=self.finance)
        reminder = batch.queued[0]
        original = reminder.body

        template = reminder.template
        template.body = "متن کاملاً تازه"
        template.save(update_fields=["body"])

        reminder.refresh_from_db()
        self.assertEqual(reminder.body, original)

    def test_timing_is_configurable(self):
        """
        فاصله‌ی روز قابل تنظیم است: با تغییر آن، قسطِ هدف هم عوض می‌شود.
        """
        ReminderTemplate.objects.filter(stage=ReminderStage.BEFORE).update(
            days_offset=99)
        batch = services.queue_reminders(self.school, user=self.finance)
        self.assertEqual(batch.count, 0)

    def test_settled_installment_gets_no_reminder(self):
        first = self.rows[0]
        payment = services.record_payment(
            self.account, amount=first.amount, method=Payment.Method.CASH,
            installment=first, user=self.finance)
        services.confirm_payment(payment, self.principal)

        batch = services.queue_reminders(self.school, user=self.finance)
        self.assertEqual(batch.count, 0)
        self.assertEqual(batch.settled, 1)

    def test_guardian_without_finance_access_gets_nothing(self):
        """
        ⚠ این فیلتر امنیتی است و نه نمایشی: متن یادآوری مبلغ بدهی خانواده
        را فاش می‌کند.
        """
        self.link.can_view_finance = False
        self.link.save(update_fields=["can_view_finance"])
        batch = services.queue_reminders(self.school, user=self.finance)
        self.assertEqual(batch.count, 0)
        self.assertEqual(batch.no_guardian, 1)

    def test_unverified_guardian_gets_nothing(self):
        self.link.is_verified = False
        self.link.save(update_fields=["is_verified"])
        batch = services.queue_reminders(self.school, user=self.finance)
        self.assertEqual(batch.count, 0)

    def test_log_records_who_when_which_installment_and_channel(self):
        batch = services.queue_reminders(self.school, user=self.finance)
        reminder = batch.queued[0]
        self.assertEqual(reminder.guardian, self.guardian)
        self.assertEqual(reminder.installment, self.rows[0])
        self.assertEqual(reminder.channel, ReminderChannelChoice.SMS)
        self.assertEqual(reminder.recipient, self.guardian.mobile)
        self.assertEqual(reminder.queued_by, self.finance)
        self.assertIsNotNone(reminder.created_at)

    def test_queueing_is_audited(self):
        services.queue_reminders(self.school, user=self.finance)
        self.assertTrue(FinanceAuditLog.objects.filter(
            action=FinanceAuditLog.Action.REMINDERS_QUEUED).exists())


# ═══════════════════════════════════════════════════════════════════════════
# درگاه پرداخت
# ═══════════════════════════════════════════════════════════════════════════

class AlwaysFailGateway(PaymentGateway):
    """درگاه ساختگی برای تست قابل‌تعویض بودن — هیچ شبکه‌ای نمی‌زند."""

    name = "fake"

    def start(self, *, amount, order_id, callback_url, description="", mobile=""):
        return StartResult(authority="FAKE-1", redirect_url=callback_url,
                           gateway=self.name)

    def verify(self, *, authority, amount):
        return VerifyResult(ok=False, message="درگاه ساختگی همیشه رد می‌کند.")


class GatewayTest(FinanceFixture):

    def setUp(self):
        self.account = self.account_for(tuition=5_000_000)
        self.installment = services.build_installments(
            self.account, count=1, first_due=self.today, user=self.finance)[0]
        get_gateway(force_reload=True)

    def test_dev_gateway_round_trip_creates_a_confirmed_payment(self):
        start = services.start_online_payment(
            self.account, amount=self.installment.amount,
            installment=self.installment, callback_url="https://example/cb")
        payment = services.complete_online_payment(
            self.account, authority=start.authority,
            amount=self.installment.amount, installment=self.installment)

        self.assertEqual(payment.status, Payment.Status.CONFIRMED)
        self.assertEqual(payment.method, Payment.Method.ONLINE)
        self.assertEqual(payment.gateway_name, "dev")
        self.assertTrue(payment.ledger_entry)

    def test_tampered_amount_is_refused(self):
        """
        مبلغ باید در گام تأیید دوباره بررسی شود، وگرنه می‌شد قسط ده
        میلیونی را با هزار ریال بست.
        """
        from apps.finance.gateways import GatewayError

        start = services.start_online_payment(
            self.account, amount=self.installment.amount,
            installment=self.installment, callback_url="https://example/cb")
        with self.assertRaises(GatewayError):
            services.complete_online_payment(
                self.account, authority=start.authority, amount=1000,
                installment=self.installment)

    def test_replayed_callback_does_not_create_a_second_payment(self):
        start = services.start_online_payment(
            self.account, amount=self.installment.amount,
            installment=self.installment, callback_url="https://example/cb")
        first = services.complete_online_payment(
            self.account, authority=start.authority,
            amount=self.installment.amount, installment=self.installment)
        second = services.complete_online_payment(
            self.account, authority=start.authority,
            amount=self.installment.amount, installment=self.installment)

        self.assertEqual(first.pk, second.pk)
        self.assertEqual(Payment.objects.count(), 1)

    @override_settings(
        FINANCE_PAYMENT_GATEWAY="tests.test_finance.AlwaysFailGateway")
    def test_gateway_is_swappable_by_a_setting(self):
        """
        هیچ نام شرکتی در کد نیست؛ تعویض درگاه فقط یک تنظیم است.
        """
        from apps.finance.gateways import GatewayError

        gateway = get_gateway(force_reload=True)
        self.assertIsInstance(gateway, AlwaysFailGateway)
        with self.assertRaises(GatewayError):
            services.complete_online_payment(
                self.account, authority="FAKE-1", amount=1000)

    def tearDown(self):
        get_gateway(force_reload=True)


# ═══════════════════════════════════════════════════════════════════════════
# بدهکاران و حریم خصوصی
# ═══════════════════════════════════════════════════════════════════════════

class DebtorPrivacyTest(FinanceFixture):
    """
    ⚠ وضعیت مالی خانواده اطلاعات خصوصی است و نشتش در محیط مدرسه مستقیماً
    به دانش‌آموز آسیب می‌زند.
    """

    def setUp(self):
        self.account = self.account_for(tuition=8_000_000)

    def test_finance_officer_sees_the_list(self):
        self.client.force_login(self.finance)
        response = self.client.get(reverse("finance:debtors"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.amin.last_name)

    def test_teacher_is_refused(self):
        self.client.force_login(self.teacher_user)
        self.assertEqual(
            self.client.get(reverse("finance:debtors")).status_code, 403)

    def test_student_is_refused(self):
        student_user = User.objects.create_user(
            username="s1", password="pw-test-12345", role=User.Role.STUDENT,
            school=self.school)
        self.amin.user = student_user
        self.amin.save(update_fields=["user"])
        self.client.force_login(student_user)
        self.assertEqual(
            self.client.get(reverse("finance:debtors")).status_code, 403)

    def test_guardian_is_refused(self):
        self.client.force_login(self.guardian_user)
        self.assertEqual(
            self.client.get(reverse("finance:debtors")).status_code, 403)

    def test_auditor_is_refused_from_the_debtor_list(self):
        """
        حسابرس دفتر و گزارش را می‌بیند ولی فهرست بدهکاران کار او نیست؛
        دسترسی کمتر، نشت کمتر.
        """
        self.client.force_login(self.auditor)
        self.assertEqual(
            self.client.get(reverse("finance:debtors")).status_code, 403)

    def test_debtor_query_ranks_the_largest_balance_first(self):
        other = self.account_for(self.sara, tuition=20_000_000)
        rows = list(services.debtors(self.school, self.year))
        self.assertEqual(rows[0].pk, other.pk)
        self.assertEqual(rows[0].balance_due, Decimal("20000000"))


# ═══════════════════════════════════════════════════════════════════════════
# پنل خانواده
# ═══════════════════════════════════════════════════════════════════════════

class FamilyPortalTest(FinanceFixture):

    def setUp(self):
        self.account = self.account_for(tuition=6_000_000)
        self.installment = services.build_installments(
            self.account, count=1, first_due=self.today, user=self.finance)[0]

    def test_guardian_sees_own_child_account(self):
        self.client.force_login(self.guardian_user)
        response = self.client.get(reverse("finance:my_account"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.amin.full_name)

    def test_guardian_without_finance_access_is_refused(self):
        self.link.can_view_finance = False
        self.link.save(update_fields=["can_view_finance"])
        self.client.force_login(self.guardian_user)
        self.assertEqual(
            self.client.get(reverse("finance:my_account")).status_code, 403)

    def test_guardian_cannot_see_another_family_receipt(self):
        other = self.account_for(self.sara, tuition=1_000_000)
        payment = self.a_payment(other, amount=1_000_000)
        self.client.force_login(self.guardian_user)
        response = self.client.get(reverse("finance:receipt", args=[payment.pk]))
        self.assertEqual(response.status_code, 403)

    def test_guardian_can_see_own_receipt(self):
        payment = self.a_payment(self.account, amount=1_000_000)
        services.confirm_payment(payment, self.principal)
        self.client.force_login(self.guardian_user)
        response = self.client.get(reverse("finance:receipt", args=[payment.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "رسید")

    def test_staff_cannot_reach_family_pages_with_wrong_role(self):
        """
        صفحه‌ی پرونده‌ی من مخصوص دانش‌آموز و ولی است؛ کادر از صفحه‌ی
        پرونده‌ی مالی استفاده می‌کند.
        """
        self.client.force_login(self.teacher_user)
        self.assertEqual(
            self.client.get(reverse("finance:my_account")).status_code, 403)


# ═══════════════════════════════════════════════════════════════════════════
# تطبیق بانکی
# ═══════════════════════════════════════════════════════════════════════════

class ReconciliationTest(FinanceFixture):

    def setUp(self):
        payment = self.a_payment(amount=3_000_000)
        self.entry = services.confirm_payment(payment, self.principal)
        self.txn = BankTransaction.objects.create(
            school=self.school, period=self.period,
            source=BankTransaction.Source.BANK, reference="BK-1",
            amount=Decimal("3000000"), occurred_on=self.today,
            imported_by=self.finance,
        )

    def test_matching_requires_equal_amounts(self):
        self.txn.amount = Decimal("2999999")
        self.txn.save(update_fields=["amount"])
        with self.assertRaises(ValidationError):
            services.reconcile(self.txn, self.entry, self.finance)

    def test_matching_records_who_and_when(self):
        services.reconcile(self.txn, self.entry, self.finance)
        self.txn.refresh_from_db()
        self.assertEqual(self.txn.matched_entry, self.entry)
        self.assertEqual(self.txn.matched_by, self.finance)
        self.assertIsNotNone(self.txn.matched_at)

    def test_a_transaction_is_matched_only_once(self):
        services.reconcile(self.txn, self.entry, self.finance)
        with self.assertRaises(ValidationError):
            services.reconcile(self.txn, self.entry, self.finance)

    def test_gaps_show_both_sides(self):
        gaps = services.reconciliation_gaps(self.school, self.period)
        self.assertEqual(gaps["transactions"].count(), 1)
        self.assertEqual(gaps["entries"].count(), 1)

        services.reconcile(self.txn, self.entry, self.finance)
        gaps = services.reconciliation_gaps(self.school, self.period)
        self.assertEqual(gaps["transactions"].count(), 0)
        self.assertEqual(gaps["entries"].count(), 0)

    def test_auditor_cannot_reconcile(self):
        with self.assertRaises(PermissionDenied):
            services.reconcile(self.txn, self.entry, self.auditor)


# ═══════════════════════════════════════════════════════════════════════════
# هزینه، بودجه، تنخواه و حقوق
# ═══════════════════════════════════════════════════════════════════════════

class ExpenseAndPayrollTest(FinanceFixture):

    def test_budget_counts_only_approved_expenses(self):
        from apps.finance.models import Budget

        budget = Budget.objects.create(department=self.department,
                                        period=self.period,
                                        amount=Decimal("1000000"))
        expense = self.an_expense(amount=400_000)
        self.assertEqual(budget.spent, Decimal("0"),
                         "هزینه‌ی تأییدنشده هنوز تعهد است، نه مصرف.")

        services.approve_expense_first(expense, self.deputy)
        services.approve_expense_final(expense, self.principal)
        self.assertEqual(budget.spent, Decimal("400000"))
        self.assertEqual(budget.remaining, Decimal("600000"))

    def test_petty_cash_balance_is_computed(self):
        from apps.finance.models import PettyCashFund

        fund = PettyCashFund.objects.create(
            school=self.school, period=self.period, holder=self.finance,
            title="تنخواه دفتر", amount=Decimal("2000000"))
        expense = services.submit_expense(
            school=self.school, period=self.period, department=self.department,
            fund=fund, title="خرید نوشت‌افزار", amount=300_000,
            user=self.finance)
        services.approve_expense_first(expense, self.deputy)
        entry = services.approve_expense_final(expense, self.principal)

        self.assertEqual(fund.remaining, Decimal("1700000"))
        self.assertEqual(entry.credit_account, LedgerAccount.PETTY_CASH)

    def test_expense_outside_period_is_refused(self):
        with self.assertRaises(ValidationError):
            services.submit_expense(
                school=self.school, period=self.period,
                department=self.department, title="خرید قدیمی",
                amount=100_000,
                spent_on=self.year_start - datetime.timedelta(days=10),
                user=self.finance)

    def test_unpaid_salary_creates_no_ledger_entry(self):
        services.record_salary(
            school=self.school, period=self.period, teacher=self.teacher,
            kind=SalaryRecord.Kind.TEACHING_FEE, month_label="مهر ۱۴۰۴",
            hours=Decimal("20"), hourly_rate=500_000, user=self.finance)
        self.assertEqual(LedgerEntry.objects.count(), 0)

    def test_paid_salary_creates_a_payment_entry(self):
        record = services.record_salary(
            school=self.school, period=self.period, teacher=self.teacher,
            kind=SalaryRecord.Kind.TEACHING_FEE, month_label="آبان ۱۴۰۴",
            hours=Decimal("20"), hourly_rate=500_000, deductions=1_000_000,
            paid=True, paid_on=self.today, user=self.finance)

        self.assertEqual(record.gross, Decimal("10000000"))
        self.assertEqual(record.net, Decimal("9000000"))
        entry = LedgerEntry.objects.get()
        self.assertEqual(entry.kind, LedgerEntry.Kind.PAYMENT)
        self.assertEqual(entry.debit_account, LedgerAccount.PAYROLL)
        self.assertEqual(entry.amount, Decimal("9000000"))

    def test_auditor_cannot_record_salary(self):
        with self.assertRaises(PermissionDenied):
            services.record_salary(
                school=self.school, period=self.period, teacher=self.teacher,
                kind=SalaryRecord.Kind.SALARY, month_label="آذر ۱۴۰۴",
                gross=1_000_000, user=self.auditor)


# ═══════════════════════════════════════════════════════════════════════════
# گزارش و خروجی
# ═══════════════════════════════════════════════════════════════════════════

class ReportTest(FinanceFixture):

    def setUp(self):
        payment = self.a_payment(amount=3_000_000)
        services.confirm_payment(payment, self.principal)
        expense = self.an_expense(amount=1_000_000)
        services.approve_expense_first(expense, self.deputy)
        services.approve_expense_final(expense, self.principal)

    def test_totals_match_the_ledger(self):
        rows = services.ledger_report(self.school, since=self.year_start,
                                      until=self.year_end, group="month")
        totals = services.report_totals(rows)
        self.assertEqual(totals.receipts, Decimal("3000000"))
        self.assertEqual(totals.payments, Decimal("1000000"))
        self.assertEqual(totals.net, Decimal("2000000"))

    def test_grouping_modes_all_work(self):
        for group in ("day", "month", "year"):
            with self.subTest(group=group):
                rows = services.ledger_report(
                    self.school, since=self.year_start, until=self.year_end,
                    group=group)
                self.assertTrue(rows)

    def test_csv_export_has_bom_and_persian_headers(self):
        self.client.force_login(self.finance)
        response = self.client.get(reverse("finance:report_export"))
        self.assertEqual(response.status_code, 200)
        body = response.content.decode("utf-8-sig")
        self.assertTrue(response.content.startswith("﻿".encode()))
        self.assertIn("دریافت", body)
        self.assertIn("جمع کل", body)

    def test_export_is_itself_audited(self):
        """
        بیرون‌بردن داده‌ی مالی از سامانه خودش یک رویداد حسابرسی است.
        """
        self.client.force_login(self.finance)
        self.client.get(reverse("finance:report_export"))
        self.assertTrue(FinanceAuditLog.objects.filter(
            action=FinanceAuditLog.Action.REPORT_EXPORTED).exists())

    def test_auditor_can_export(self):
        self.client.force_login(self.auditor)
        response = self.client.get(reverse("finance:report_export"))
        self.assertEqual(response.status_code, 200)


# ═══════════════════════════════════════════════════════════════════════════
# دسترسی صفحه‌ها
# ═══════════════════════════════════════════════════════════════════════════

class FinanceAccessTest(FinanceFixture):

    def setUp(self):
        self.account = self.account_for()

    def test_read_pages_open_for_finance_officer(self):
        self.client.force_login(self.finance)
        for name in ("dashboard", "account_list", "debtors", "reminders",
                     "expense_list", "budgets", "salaries", "ledger",
                     "reconciliation", "periods", "reports"):
            with self.subTest(page=name):
                response = self.client.get(reverse(f"finance:{name}"))
                self.assertEqual(response.status_code, 200)

    def test_teacher_is_refused_everywhere_in_finance(self):
        self.client.force_login(self.teacher_user)
        for name in ("dashboard", "account_list", "debtors", "reminders",
                     "expense_list", "budgets", "salaries", "ledger",
                     "reconciliation", "periods", "reports"):
            with self.subTest(page=name):
                response = self.client.get(reverse(f"finance:{name}"))
                self.assertEqual(response.status_code, 403)

    def test_anonymous_is_sent_to_staff_login(self):
        """
        کاربر واردنشده باید به ورود **کارکنان** برود و نه ورود دانش‌آموز.

        مسیرهای سامانه فارسی‌اند و هم هدر Location و هم خروجی reverse
        درصد-کدگذاری می‌شوند، پس هر دو طرف پیش از مقایسه رمزگشایی
        می‌شوند؛ مقایسه‌ی مستقیم همیشه رد می‌شد.
        """
        from urllib.parse import unquote

        response = self.client.get(reverse("finance:ledger"))
        self.assertEqual(response.status_code, 302)
        location = unquote(response.headers["Location"])
        expected = unquote(reverse("accounts:staff_login"))
        self.assertTrue(location.startswith(expected),
                        f"به ورود کارکنان نرفت: {location}")

    def test_account_detail_is_scoped_to_visible_schools(self):
        """
        مدیر یک مدرسه نباید بتواند با دست‌کاری آدرس، پرونده‌ی مدرسه‌ی
        دیگری را ببیند.
        """
        other_school = School.objects.create(
            name="هنرستان دیگر", code="2002", province=self.province,
            city="نیشابور")
        other_student = Student.objects.create(
            national_id=valid_national_id(500), first_name="نیما",
            last_name="اسدی", school=other_school)
        other_account = StudentAccount.objects.create(
            school=other_school, academic_year=self.year,
            student=other_student)

        self.client.force_login(self.finance)
        response = self.client.get(
            reverse("finance:account_detail", args=[other_account.pk]))
        self.assertEqual(response.status_code, 404)
