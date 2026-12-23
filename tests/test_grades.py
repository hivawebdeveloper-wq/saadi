"""
تست‌های نمرات و کارنامه.

مهم‌ترین قاعده‌ای که اینجا محافظت می‌شود: **هیچ نمره‌ای بدون ثبت
تاریخچه عوض نمی‌شود.** نمره حساس‌ترین داده‌ی سامانه است و در زمان
اعتراض باید بتوان گفت چه کسی، کِی، از چه به چه، و چرا.
"""

from __future__ import annotations

from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import (
    Guardian,
    GuardianLink,
    Student,
    StudentEnrollment,
    User,
)
from apps.grades.models import (
    AssessmentKind,
    GradeChange,
    GradeColumn,
    GradeEntry,
    ReportCard,
    Term,
)
from apps.grades.services import (
    build_report_card,
    course_average,
    set_score,
    term_average,
)
from apps.schools.models import (
    AcademicYear,
    Classroom,
    Grade,
    Major,
    Province,
    School,
    SchoolMajorOffering,
)
from apps.teachers.models import (
    Course,
    CourseKind,
    StaffRole,
    Teacher,
    TeachingAssignment,
)


def valid_national_id(seed: int) -> str:
    base = f"{seed:09d}"
    total = sum(int(base[i]) * (10 - i) for i in range(9))
    r = total % 11
    return base + str(r if r < 2 else 11 - r)


class GradesFixture(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.province = Province.objects.create(name="خراسان رضوی", code="09")
        cls.year = AcademicYear.objects.create(
            label="۱۴۰۴-۱۴۰۵", start_date="2025-09-23",
            end_date="2026-06-21", is_current=True)
        cls.school = School.objects.create(
            name="هنرستان سعدی", code="1001",
            province=cls.province, city="مشهد")
        cls.grade = Grade.objects.create(level=10, name="دهم")
        cls.major = Major.objects.create(name="گرافیک", slug="گرافیک",
                                         cluster=Major.Cluster.ART)
        SchoolMajorOffering.objects.create(
            school=cls.school, academic_year=cls.year,
            grade=cls.grade, major=cls.major)
        cls.classroom = Classroom.objects.create(
            school=cls.school, academic_year=cls.year, grade=cls.grade,
            major=cls.major, label="دهم گرافیک ۱")

        cls.teacher_user = User.objects.create_user(
            username="t1", password="pw-test-12345",
            role=User.Role.TEACHER, school=cls.school)
        cls.teacher = Teacher.objects.create(
            school=cls.school, first_name="مرجان", last_name="شرفی",
            primary_role=StaffRole.ACADEMIC_TEACHER, user=cls.teacher_user)
        cls.course = Course.objects.create(name="ریاضی", kind=CourseKind.GENERAL)
        cls.assignment = TeachingAssignment.objects.create(
            school=cls.school, academic_year=cls.year, teacher=cls.teacher,
            course=cls.course, grade=cls.grade, major=cls.major,
            classroom=cls.classroom)

        cls.student_user = User.objects.create_user(
            username="s1", password="pw-test-12345",
            role=User.Role.STUDENT, school=cls.school)
        cls.student = Student.objects.create(
            national_id=valid_national_id(1), first_name="امین",
            last_name="رضایی", school=cls.school, user=cls.student_user)
        StudentEnrollment.objects.create(
            student=cls.student, academic_year=cls.year, school=cls.school,
            grade=cls.grade, major=cls.major, classroom=cls.classroom,
            is_verified=True)

        cls.principal = User.objects.create_user(
            username="modir", password="pw-test-12345",
            role=User.Role.PRINCIPAL, school=cls.school)

    def make_column(self, *, kind=AssessmentKind.CONTINUOUS, weight=1,
                    term=Term.FIRST, max_score=20, published=False):
        return GradeColumn.objects.create(
            school=self.school, academic_year=self.year,
            assignment=self.assignment, classroom=self.classroom,
            term=term, kind=kind, weight=weight, max_score=max_score,
            is_published=published)


# ═══════════════════════════════════════════════════════════════════════════
# تاریخچه‌ی تغییر — مهم‌ترین تضمین این فاز
# ═══════════════════════════════════════════════════════════════════════════

class GradeHistoryTest(GradesFixture):

    def test_first_score_records_a_change(self):
        column = self.make_column()
        set_score(column, self.student, score=15, user=self.teacher_user)

        entry = GradeEntry.objects.get(column=column, student=self.student)
        change = entry.changes.get()
        self.assertIsNone(change.old_score)
        self.assertEqual(change.new_score, Decimal("15.00"))
        self.assertTrue(change.is_creation)
        self.assertEqual(change.changed_by, self.teacher_user)

    def test_editing_score_records_before_and_after(self):
        """
        ⚠ در زمان اعتراض باید بتوان نشان داد نمره از چه به چه عوض شد.
        """
        column = self.make_column()
        set_score(column, self.student, score=12, user=self.teacher_user)
        set_score(column, self.student, score=16, user=self.principal,
                  reason="اصلاح پس از بازبینی برگه")

        entry = GradeEntry.objects.get(column=column, student=self.student)
        self.assertEqual(entry.changes.count(), 2)

        latest = entry.changes.first()
        self.assertEqual(latest.old_score, Decimal("12.00"))
        self.assertEqual(latest.new_score, Decimal("16.00"))
        self.assertEqual(latest.changed_by, self.principal)
        self.assertIn("بازبینی", latest.reason)

    def test_saving_same_value_does_not_pollute_history(self):
        """
        ذخیره‌ی دوباره‌ی فرم بدون تغییر نباید تاریخچه را پر از نویز کند،
        وگرنه تاریخچه‌ی واقعی بین ده‌ها رکورد بی‌معنی گم می‌شود.
        """
        column = self.make_column()
        set_score(column, self.student, score=15, user=self.teacher_user)
        set_score(column, self.student, score=15, user=self.teacher_user)
        set_score(column, self.student, score="15", user=self.teacher_user)

        entry = GradeEntry.objects.get(column=column, student=self.student)
        self.assertEqual(entry.changes.count(), 1)

    def test_score_is_clamped_to_column_max(self):
        column = self.make_column(max_score=20)
        entry = set_score(column, self.student, score=25)
        self.assertEqual(entry.score, Decimal("20.00"))

    def test_persian_decimal_separator_is_accepted(self):
        """
        معلم ممکن است با کیبورد فارسی «۱۷٫۵» تایپ کند. رد کردنش یعنی
        پیام خطای گیج‌کننده برای چیزی که اشتباه کاربر نیست.
        """
        column = self.make_column()
        entry = set_score(column, self.student, score="17٫5")
        self.assertEqual(entry.score, Decimal("17.50"))

    def test_absent_clears_score(self):
        column = self.make_column()
        set_score(column, self.student, score=18)
        entry = set_score(column, self.student, is_absent=True)
        self.assertIsNone(entry.score)
        self.assertTrue(entry.is_absent)


# ═══════════════════════════════════════════════════════════════════════════
# میانگین
# ═══════════════════════════════════════════════════════════════════════════

class AverageTest(GradesFixture):

    def test_weighted_average(self):
        """مستمر وزن ۱ و پایانی وزن ۲ → پایانی دو برابر اثر دارد."""
        c1 = self.make_column(kind=AssessmentKind.CONTINUOUS, weight=1)
        c2 = self.make_column(kind=AssessmentKind.FINAL_EXAM, weight=2)
        set_score(c1, self.student, score=12)
        set_score(c2, self.student, score=18)

        avg = course_average(self.student, self.assignment,
                             term=Term.FIRST, academic_year=self.year)
        # (12*1 + 18*2) / 3 = 16
        self.assertEqual(avg, Decimal("16.00"))

    def test_absence_is_excluded_not_counted_as_zero(self):
        """
        ⚠ غیبت در ارزشیابی با نمره‌ی صفر فرق دارد.

        صفر یعنی «شرکت کرد و نگرفت» — ادعای متفاوتی است و معدل را
        ناعادلانه خراب می‌کند.
        """
        c1 = self.make_column(weight=1)
        c2 = self.make_column(weight=1)
        set_score(c1, self.student, score=18)
        set_score(c2, self.student, is_absent=True)

        avg = course_average(self.student, self.assignment,
                             term=Term.FIRST, academic_year=self.year)
        self.assertEqual(avg, Decimal("18.00"))

    def test_all_absent_returns_none_not_zero(self):
        column = self.make_column()
        set_score(column, self.student, is_absent=True)
        avg = course_average(self.student, self.assignment,
                             term=Term.FIRST, academic_year=self.year)
        self.assertIsNone(avg)

    def test_columns_with_different_max_are_normalised(self):
        """
        ستون با سقف ۱۰۰ و ستون با سقف ۲۰ باید قابل جمع باشند، وگرنه
        آزمون ۱۰۰ نمره‌ای معدل را منفجر می‌کند.
        """
        c1 = self.make_column(max_score=100, weight=1)
        c2 = self.make_column(max_score=20, weight=1)
        set_score(c1, self.student, score=80)   # معادل ۱۶ از ۲۰
        set_score(c2, self.student, score=16)

        avg = course_average(self.student, self.assignment,
                             term=Term.FIRST, academic_year=self.year)
        self.assertEqual(avg, Decimal("16.00"))


# ═══════════════════════════════════════════════════════════════════════════
# کارنامه
# ═══════════════════════════════════════════════════════════════════════════

class ReportCardTest(GradesFixture):

    def test_card_is_a_snapshot_not_a_live_view(self):
        """
        ⚠ کارنامه‌ی صادرشده نباید با تغییر بعدی نمره عوض شود.

        چیزی که تحویل خانواده شده باید همان بماند؛ اصلاح بعدی کارنامه‌ی
        جدید می‌سازد.
        """
        column = self.make_column()
        set_score(column, self.student, score=14)

        card = build_report_card(self.student, term=Term.FIRST,
                                 academic_year=self.year)
        card.issue(self.principal)
        original = card.average

        set_score(column, self.student, score=19, reason="اصلاح")
        card.refresh_from_db()

        self.assertEqual(card.average, original,
                         "کارنامه‌ی صادرشده نباید تغییر کند.")

    def test_card_marks_failing_courses(self):
        column = self.make_column()
        set_score(column, self.student, score=8)

        card = build_report_card(self.student, term=Term.FIRST,
                                 academic_year=self.year)
        self.assertEqual(card.failed_count, 1)
        self.assertEqual(card.passed_count, 0)

    def test_card_includes_attendance_summary(self):
        column = self.make_column()
        set_score(column, self.student, score=15)
        card = build_report_card(self.student, term=Term.FIRST,
                                 academic_year=self.year)
        self.assertIn("absent", card.absence_summary)


# ═══════════════════════════════════════════════════════════════════════════
# دسترسی
# ═══════════════════════════════════════════════════════════════════════════

class GradeAccessTest(GradesFixture):

    def test_unpublished_grades_are_hidden_from_student(self):
        """
        نمره‌ی ثبت‌شده ولی منتشرنشده هنوز در حال بررسی است و نمایشش
        باعث سؤال‌وجواب بی‌مورد می‌شود.
        """
        column = self.make_column(published=False)
        set_score(column, self.student, score=15)

        self.client.force_login(self.student_user)
        response = self.client.get(reverse("grades:my_grades"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.context["rows"]), 0)

    def test_published_grades_are_visible_to_student(self):
        column = self.make_column(published=True)
        set_score(column, self.student, score=15)

        self.client.force_login(self.student_user)
        response = self.client.get(reverse("grades:my_grades"))
        self.assertEqual(len(response.context["rows"]), 1)

    def test_summary_does_not_leak_unpublished_marks(self):
        """
        ⚠ تست یک نشت واقعی.

        صفحه‌ی نمرات، ستون منتشرنشده را پنهان می‌کند — ولی جدول
        «جمع‌بندی درس‌ها» میانگین را از همه‌ی ستون‌ها می‌ساخت، پس همان
        نمره‌ی پنهان از راه میانگین بیرون می‌زد.

        اینجا یک ستون منتشرشده با نمره‌ی ۲۰ و یک ستون منتشرنشده با
        نمره‌ی ۰ می‌گذاریم: اگر میانگینِ نمایش‌داده‌شده ۱۰ باشد یعنی
        نشت هست؛ باید ۲۰ باشد.
        """
        published = self.make_column(published=True, weight=1)
        hidden = self.make_column(published=False, weight=1)
        set_score(published, self.student, score=20)
        set_score(hidden, self.student, score=0)

        self.client.force_login(self.student_user)
        response = self.client.get(reverse("grades:my_grades"))
        summary = response.context["summary"]

        self.assertEqual(len(summary), 1)
        self.assertEqual(
            summary[0]["average"], Decimal("20.00"),
            "میانگین نباید از ستون منتشرنشده ساخته شود.",
        )

    def test_report_card_still_uses_all_marks(self):
        """
        کارنامه برعکس است: مدرسه آن را صادر می‌کند و باید همه‌ی نمرات
        را در نظر بگیرد، نه فقط منتشرشده‌ها. تفکیک «منتشرشده» برای
        نمایش زنده است، نه برای سند رسمی.
        """
        published = self.make_column(published=True, weight=1)
        hidden = self.make_column(published=False, weight=1)
        set_score(published, self.student, score=20)
        set_score(hidden, self.student, score=10)

        card = build_report_card(self.student, term=Term.FIRST,
                                 academic_year=self.year)
        self.assertEqual(card.average, Decimal("15.00"))

    def test_other_teacher_cannot_open_gradebook(self):
        other_user = User.objects.create_user(
            username="t2", password="pw-test-12345",
            role=User.Role.TEACHER, school=self.school)
        Teacher.objects.create(
            school=self.school, first_name="لاله", last_name="عرفانیان",
            primary_role=StaffRole.ACADEMIC_TEACHER, user=other_user)

        column = self.make_column()
        self.client.force_login(other_user)
        self.assertEqual(
            self.client.get(reverse("grades:gradebook", args=[column.pk])).status_code,
            403)

    def test_student_cannot_open_gradebook(self):
        column = self.make_column()
        self.client.force_login(self.student_user)
        self.assertEqual(
            self.client.get(reverse("grades:gradebook", args=[column.pk])).status_code,
            403)

    def test_guardian_sees_only_verified_child_grades(self):
        """
        ⚠ ولی با پیوند تأییدنشده نباید نمره ببیند.
        """
        other = Student.objects.create(
            national_id=valid_national_id(9), first_name="سارا",
            last_name="کریمی", school=self.school)
        StudentEnrollment.objects.create(
            student=other, academic_year=self.year, school=self.school,
            grade=self.grade, major=self.major, classroom=self.classroom,
            is_verified=True)

        guardian_user = User.objects.create_user(
            username="vali", password="pw-test-12345",
            role=User.Role.GUARDIAN)
        guardian = Guardian.objects.create(
            user=guardian_user, national_id=valid_national_id(500),
            first_name="پدر", last_name="رضایی", mobile="09120000000")
        GuardianLink.objects.create(
            guardian=guardian, student=self.student, is_verified=True)
        GuardianLink.objects.create(
            guardian=guardian, student=other, is_verified=False)

        self.client.force_login(guardian_user)
        ok = self.client.get(reverse("grades:child_grades", args=[self.student.pk]))
        self.assertEqual(ok.status_code, 200)

        denied = self.client.get(reverse("grades:child_grades", args=[other.pk]))
        self.assertEqual(denied.status_code, 404)

    def test_unissued_card_is_not_visible_to_student(self):
        column = self.make_column()
        set_score(column, self.student, score=15)
        card = build_report_card(self.student, term=Term.FIRST,
                                 academic_year=self.year)

        self.client.force_login(self.student_user)
        self.assertEqual(
            self.client.get(reverse("grades:my_card", args=[card.pk])).status_code,
            403)
