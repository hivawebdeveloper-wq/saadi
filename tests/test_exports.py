"""
تست‌های خروجی اکسل و ورود گروهی سؤال.

دو چیز اینجا محافظت می‌شود:

  ۱. **شماره‌ی دانش‌آموزی در اکسل متن می‌ماند.** اگر عدد شود، صفرِ اولش
     می‌افتد و فایل با هیچ فهرستی نمی‌خواند — خطایی که فقط معاون
     آموزشی موقع تطبیق می‌فهمد، آن هم دیر.
  ۲. **ورود گروهی همه‌یا‌هیچ است.** فایل نیمه‌واردشده بدتر از
     واردنشده است.
"""

from __future__ import annotations

import io

from django.test import TestCase
from django.urls import reverse
from openpyxl import Workbook, load_workbook

from apps.accounts.models import Student, StudentEnrollment, User
from apps.core.exports import Column, Sheet, workbook_response
from apps.exams import importer
from apps.exams.models import Question, QuestionKind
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

PASSWORD = "pw-test-12345"


def valid_national_id(seed: int) -> str:
    base = f"{seed:09d}"
    total = sum(int(base[i]) * (10 - i) for i in range(9))
    r = total % 11
    return base + str(r if r < 2 else 11 - r)


# ═══════════════════════════════════════════════════════════════════════════
# خروجی اکسل
# ═══════════════════════════════════════════════════════════════════════════

class WorkbookTest(TestCase):

    def _read(self, response):
        return load_workbook(io.BytesIO(response.content))

    def test_sheet_is_right_to_left(self):
        """
        جهت روی خودِ برگه تنظیم می‌شود، نه با وارونه‌کردن ستون‌ها —
        وگرنه فرمول و فیلتر هم برعکس می‌شوند.
        """
        sheet = Sheet(title="نمرات", columns=[Column("نام", "name")],
                      rows=[{"name": "امین"}])
        book = self._read(workbook_response([sheet], filename="t"))
        self.assertTrue(book["نمرات"].sheet_view.rightToLeft)

    def test_identifier_columns_stay_text(self):
        """⚠ «۰۰۱۲۳» نباید «۱۲۳» شود."""
        sheet = Sheet(
            title="فهرست",
            columns=[Column("کد", "code", as_text=True)],
            rows=[{"code": "00123"}])
        ws = self._read(workbook_response([sheet], filename="t"))["فهرست"]

        cell = ws.cell(row=2, column=1)
        self.assertEqual(cell.value, "00123")
        self.assertEqual(cell.number_format, "@")

    def test_notes_appear_above_the_table(self):
        """خروجی بدون زمینه، خوانده‌ی اشتباه تولید می‌کند."""
        sheet = Sheet(title="برگه", notes=["نمرات منتشرنشده در این فایل هست."],
                      columns=[Column("نام", "name")], rows=[{"name": "ا"}])
        ws = self._read(workbook_response([sheet], filename="t"))["برگه"]

        self.assertIn("منتشرنشده", ws.cell(row=1, column=1).value)
        self.assertEqual(ws.cell(row=3, column=1).value, "نام")

    def test_long_title_is_trimmed_for_excel(self):
        sheet = Sheet(title="ب" * 60, columns=[Column("نام", "name")])
        book = self._read(workbook_response([sheet], filename="t"))
        self.assertLessEqual(len(book.sheetnames[0]), 31)

    def test_filename_carries_a_jalali_date(self):
        sheet = Sheet(title="برگه", columns=[Column("نام", "name")])
        response = workbook_response([sheet], filename="grades")
        self.assertIn("grades-1", response["Content-Disposition"])


# ═══════════════════════════════════════════════════════════════════════════
# ورود گروهی سؤال
# ═══════════════════════════════════════════════════════════════════════════

def workbook_bytes(rows) -> io.BytesIO:
    book = Workbook()
    sheet = book.active
    for row in rows:
        sheet.append(row)
    buffer = io.BytesIO()
    book.save(buffer)
    buffer.seek(0)
    return buffer


HEADER = ["متن سؤال", "نوع", "گزینه ۱", "گزینه ۲", "گزینه ۳", "گزینه ۴",
          "پاسخ درست", "سختی", "فصل", "بارم", "توضیح"]


class QuestionImportParseTest(TestCase):

    def test_multiple_choice_row(self):
        result = importer.parse_workbook(workbook_bytes([
            HEADER,
            ["پایتخت ایران؟", "چهارگزینه‌ای", "تهران", "مشهد", "شیراز",
             "تبریز", "۱", "آسان", "فصل یک", "۲", "پایتخت تهران است."],
        ]))

        self.assertTrue(result.ok)
        question = result.questions[0]
        self.assertEqual(question.kind, QuestionKind.MULTIPLE_CHOICE)
        self.assertEqual(question.correct_answers, "تهران")
        self.assertEqual(str(question.points), "2")
        self.assertEqual(question.chapter, "فصل یک")

    def test_correct_option_can_be_given_as_text(self):
        """معلم ممکن است به‌جای شماره، خودِ متن گزینه را نوشته باشد."""
        result = importer.parse_workbook(workbook_bytes([
            HEADER,
            ["۲+۲ چند است؟", "", "۳", "۴", "", "", "۴", "", "", "", ""],
        ]))
        self.assertTrue(result.ok)
        self.assertEqual(result.questions[0].correct_answers, "۴")

    def test_kind_is_guessed_from_the_data(self):
        """ستون نوع خالی: گزینه دارد → تستی، ندارد → کوتاه‌پاسخ."""
        result = importer.parse_workbook(workbook_bytes([
            HEADER,
            ["پایتخت؟", "", "تهران", "مشهد", "", "", "۱", "", "", "", ""],
            ["نام مخترع تلفن؟", "", "", "", "", "", "بل", "", "", "", ""],
        ]))
        self.assertTrue(result.ok)
        self.assertEqual(result.questions[0].kind,
                         QuestionKind.MULTIPLE_CHOICE)
        self.assertEqual(result.questions[1].kind, QuestionKind.SHORT_ANSWER)

    def test_short_answer_accepts_several_spellings(self):
        result = importer.parse_workbook(workbook_bytes([
            HEADER,
            ["پایتخت؟", "کوتاه‌پاسخ", "", "", "", "", "تهران / طهران",
             "", "", "", ""],
        ]))
        self.assertEqual(len(result.questions[0].options), 2)

    def test_true_false_row(self):
        result = importer.parse_workbook(workbook_bytes([
            HEADER,
            ["زمین گرد است.", "درست/غلط", "", "", "", "", "درست",
             "", "", "", ""],
        ]))
        question = result.questions[0]
        self.assertEqual(question.kind, QuestionKind.TRUE_FALSE)
        self.assertEqual(question.correct_answers, "درست")

    def test_missing_correct_option_is_an_error_with_row_number(self):
        """
        شماره‌ی سطر در پیام هست، چون بدون آن معلم باید کل فایل را بگردد.
        """
        result = importer.parse_workbook(workbook_bytes([
            HEADER,
            ["پایتخت؟", "چهارگزینه‌ای", "تهران", "مشهد", "", "", "",
             "", "", "", ""],
        ]))
        self.assertFalse(result.ok)
        self.assertIn("سطر 2", result.errors[0])

    def test_empty_rows_in_the_middle_are_skipped(self):
        result = importer.parse_workbook(workbook_bytes([
            HEADER,
            ["پایتخت؟", "", "تهران", "مشهد", "", "", "۱", "", "", "", ""],
            [None, None, None, None, None, None, None, None, None, None, None],
            ["۲+۲؟", "", "۳", "۴", "", "", "۲", "", "", "", ""],
        ]))
        self.assertTrue(result.ok)
        self.assertEqual(len(result.questions), 2)

    def test_missing_header_is_reported_clearly(self):
        result = importer.parse_workbook(workbook_bytes([
            ["چیز", "دیگر"], ["الف", "ب"],
        ]))
        self.assertFalse(result.ok)
        self.assertIn("متن سؤال", result.errors[0])

    def test_a_non_excel_file_fails_politely(self):
        result = importer.parse_workbook(io.BytesIO(b"not an excel file"))
        self.assertFalse(result.ok)
        self.assertIn("اکسل", result.errors[0])

    def test_payload_round_trip_keeps_the_answer(self):
        result = importer.parse_workbook(workbook_bytes([
            HEADER,
            ["پایتخت؟", "", "تهران", "مشهد", "", "", "۱", "", "", "", ""],
        ]))
        back = importer.payload_to_questions(result.payload())
        self.assertEqual(back[0].correct_answers, "تهران")

    def test_payload_rejects_an_unknown_kind(self):
        """⚠ محتوای برگشتی از فرم دوباره اعتبارسنجی می‌شود."""
        forged = '[{"text": "x", "kind": "root_access", "options": []}]'
        self.assertEqual(importer.payload_to_questions(forged), [])


class QuestionImportCommitTest(TestCase):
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
        cls.major = Major.objects.create(name="شبکه", slug="شبکه",
                                         cluster=Major.Cluster.COMPUTER)
        SchoolMajorOffering.objects.create(
            school=cls.school, academic_year=cls.year,
            grade=cls.grade, major=cls.major)
        cls.classroom = Classroom.objects.create(
            school=cls.school, academic_year=cls.year, grade=cls.grade,
            major=cls.major, label="دهم شبکه ۱")

        cls.teacher_user = User.objects.create_user(
            username="t1", password=PASSWORD,
            role=User.Role.TEACHER, school=cls.school)
        cls.teacher = Teacher.objects.create(
            school=cls.school, first_name="مرجان", last_name="شرفی",
            primary_role=StaffRole.ACADEMIC_TEACHER, user=cls.teacher_user)
        cls.course = Course.objects.create(name="ریاضی", kind=CourseKind.GENERAL)
        TeachingAssignment.objects.create(
            school=cls.school, academic_year=cls.year, teacher=cls.teacher,
            course=cls.course, grade=cls.grade, major=cls.major,
            classroom=cls.classroom)

    def test_commit_creates_questions_with_options(self):
        result = importer.parse_workbook(workbook_bytes([
            HEADER,
            ["پایتخت؟", "", "تهران", "مشهد", "", "", "۱", "", "", "", ""],
        ]))
        created = importer.commit(result.questions, school=self.school,
                                  teacher=self.teacher)

        self.assertEqual(created, 1)
        question = Question.objects.get()
        self.assertEqual(question.options.count(), 2)
        self.assertEqual(question.options.filter(is_correct=True).count(), 1)

    def test_short_answer_keeps_accepted_answers(self):
        result = importer.parse_workbook(workbook_bytes([
            HEADER,
            ["پایتخت؟", "کوتاه‌پاسخ", "", "", "", "", "تهران / طهران",
             "", "", "", ""],
        ]))
        importer.commit(result.questions, school=self.school,
                        teacher=self.teacher)
        self.assertEqual(Question.objects.get().accepted_answers,
                         ["تهران", "طهران"])

    def test_nothing_is_written_during_preview(self):
        """⚠ گام اول فقط می‌خواند."""
        self.client.force_login(self.teacher_user)
        self.client.post(reverse("exams:bank_import"),
                         {"workbook": workbook_bytes([
                             HEADER,
                             ["پایتخت؟", "", "تهران", "مشهد", "", "", "۱",
                              "", "", "", ""],
                         ])})
        self.assertEqual(Question.objects.count(), 0)

    def test_confirm_step_writes_once(self):
        result = importer.parse_workbook(workbook_bytes([
            HEADER,
            ["پایتخت؟", "", "تهران", "مشهد", "", "", "۱", "", "", "", ""],
        ]))
        self.client.force_login(self.teacher_user)
        session = self.client.session
        session["panel_school_id"] = self.school.pk
        session.save()

        response = self.client.post(reverse("exams:bank_import"), {
            "confirm": "1", "payload": result.payload(), "is_shared": "on",
        })
        self.assertRedirects(response, reverse("exams:bank"))
        self.assertEqual(Question.objects.count(), 1)
        self.assertTrue(Question.objects.get().is_shared)


# ═══════════════════════════════════════════════════════════════════════════
# صفحه‌های خروجی
# ═══════════════════════════════════════════════════════════════════════════

class ExportViewTest(QuestionImportCommitTest):

    def setUp(self):
        self.student_user = User.objects.create_user(
            username="s1", password=PASSWORD,
            role=User.Role.STUDENT, school=self.school)
        self.student = Student.objects.create(
            national_id=valid_national_id(1), first_name="امین",
            last_name="رضایی", school=self.school, user=self.student_user,
            student_code="00123")
        StudentEnrollment.objects.create(
            student=self.student, academic_year=self.year, school=self.school,
            grade=self.grade, major=self.major, classroom=self.classroom,
            is_verified=True)
        self.principal = User.objects.create_user(
            username="modir", password=PASSWORD,
            role=User.Role.PRINCIPAL, school=self.school)

    def test_class_export_needs_a_classroom(self):
        self.client.force_login(self.principal)
        response = self.client.get(reverse("grades:class_export"))
        self.assertRedirects(response, reverse("grades:report_cards"))

    def test_class_export_returns_a_workbook(self):
        self.client.force_login(self.principal)
        response = self.client.get(
            f"{reverse('grades:class_export')}?classroom={self.classroom.pk}")

        self.assertEqual(response.status_code, 200)
        self.assertIn("spreadsheetml", response["Content-Type"])
        book = load_workbook(io.BytesIO(response.content))
        ws = book[self.classroom.label]
        # یادداشت محرمانگی باید بالای فایل باشد: فایل اکسل دست‌به‌دست
        # می‌شود و کسی که بازش می‌کند زمینه ندارد.
        self.assertIn("محرمانه", ws.cell(row=2, column=1).value)

    def test_student_cannot_export_the_class(self):
        self.client.force_login(self.student_user)
        response = self.client.get(
            f"{reverse('grades:class_export')}?classroom={self.classroom.pk}")
        self.assertEqual(response.status_code, 403)
