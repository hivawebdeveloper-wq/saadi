"""
تست‌های آزمون آنلاین.

تمرکز روی قواعدی است که عمدی‌اند و شکستنشان بی‌صدا به نمره‌ی اشتباه
منجر می‌شود:

  • سؤال بی‌پاسخ نمره‌ی منفی نمی‌گیرد
  • نمره‌ی کل هرگز منفی نمی‌شود
  • زمان آزمون با ورود دوباره تمدید نمی‌شود
  • خروج از صفحه باعث رد خودکار نمی‌شود
  • تا پایان بازه، کلید پاسخ به دانش‌آموز نشان داده نمی‌شود
"""

from __future__ import annotations

import datetime
from decimal import Decimal

from django.core.exceptions import PermissionDenied
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import Student, StudentEnrollment, User
from apps.exams.grading import (
    grade_answer,
    grade_attempt,
    question_analysis,
    recalculate_score,
)
from apps.exams.sandbox import DisabledRunner, get_runner
from apps.exams.models import (
    Answer,
    Attempt,
    Exam,
    ExamExtension,
    ExamQuestion,
    Question,
    QuestionKind,
    QuestionOption,
    ScoreAppeal,
)
from apps.exams.services import eligibility, start_or_resume, submit, sweep_expired
from apps.schools.models import (
    AcademicYear,
    Classroom,
    Grade,
    Major,
    Province,
    School,
    SchoolMajorOffering,
)
from apps.teachers.models import Course, CourseKind, StaffRole, Teacher


def valid_national_id(seed: int) -> str:
    base = f"{seed:09d}"
    total = sum(int(base[i]) * (10 - i) for i in range(9))
    r = total % 11
    return base + str(r if r < 2 else 11 - r)


class ExamFixture(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.province = Province.objects.create(name="خراسان رضوی", code="09")
        cls.year = AcademicYear.objects.create(
            label="۱۴۰۴-۱۴۰۵", start_date="2025-09-23",
            end_date="2026-06-21", is_current=True,
        )
        cls.school = School.objects.create(
            name="هنرستان سعدی", code="1001",
            province=cls.province, city="مشهد",
        )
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

    def make_exam(self, **kwargs):
        now = timezone.now()
        defaults = dict(
            school=self.school, academic_year=self.year, created_by=self.teacher,
            title="آزمون ریاضی", course=self.course,
            start_at=now - datetime.timedelta(hours=1),
            end_at=now + datetime.timedelta(hours=3),
            duration_minutes=60, status=Exam.Status.PUBLISHED,
            shuffle_questions=False, shuffle_options=False,
        )
        defaults.update(kwargs)
        exam = Exam.objects.create(**defaults)
        exam.classrooms.add(self.classroom)
        return exam

    def make_mcq(self, exam, *, points=1, correct="الف"):
        q = Question.objects.create(
            school=self.school, created_by=self.teacher,
            kind=QuestionKind.MULTIPLE_CHOICE, text="۲ + ۲ چند است؟",
            course=self.course, grade=self.grade)
        for label in ("الف", "ب", "ج", "د"):
            QuestionOption.objects.create(
                question=q, text=label, is_correct=(label == correct))
        return ExamQuestion.objects.create(exam=exam, question=q, points=points)


# ═══════════════════════════════════════════════════════════════════════════
# تصحیح
# ═══════════════════════════════════════════════════════════════════════════

class GradingTest(ExamFixture):

    def test_correct_answer_gets_full_points(self):
        exam = self.make_exam()
        eq = self.make_mcq(exam, points=2)
        attempt = start_or_resume(exam, self.student)

        answer = attempt.answers.get(exam_question=eq)
        answer.selected_options.set(
            eq.question.options.filter(is_correct=True))
        submit(attempt)

        answer.refresh_from_db()
        self.assertTrue(answer.is_correct)
        self.assertEqual(answer.score, Decimal("2.00"))

    def test_blank_answer_never_gets_negative_marking(self):
        """
        ⚠ نمره‌ی منفی برای «حدس زدن» است، نه «جواب ندادن».

        اگر بی‌پاسخ هم جریمه شود، دانش‌آموز بابت صداقتش مجازات می‌شود.
        """
        exam = self.make_exam(negative_marking=Decimal("0.33"))
        eq = self.make_mcq(exam, points=3)
        attempt = start_or_resume(exam, self.student)
        submit(attempt)

        answer = attempt.answers.get(exam_question=eq)
        self.assertEqual(answer.score, Decimal("0"))
        self.assertFalse(answer.is_correct)

    def test_wrong_answer_gets_negative_marking(self):
        exam = self.make_exam(negative_marking=Decimal("0.5"))
        eq = self.make_mcq(exam, points=2, correct="الف")
        attempt = start_or_resume(exam, self.student)

        wrong = eq.question.options.filter(is_correct=False).first()
        attempt.answers.get(exam_question=eq).selected_options.set([wrong])
        submit(attempt)

        answer = attempt.answers.get(exam_question=eq)
        self.assertFalse(answer.is_correct)
        self.assertEqual(answer.score, Decimal("-1.00"))

    def test_total_score_is_never_negative(self):
        """نمره‌ی منفیِ انباشته نباید نمره‌ی کل را منفی کند."""
        exam = self.make_exam(negative_marking=Decimal("1"))
        eqs = [self.make_mcq(exam, points=2, correct="الف") for _ in range(3)]
        attempt = start_or_resume(exam, self.student)

        for eq in eqs:
            wrong = eq.question.options.filter(is_correct=False).first()
            attempt.answers.get(exam_question=eq).selected_options.set([wrong])
        submit(attempt)

        attempt.refresh_from_db()
        self.assertEqual(attempt.score, Decimal("0"))

    def test_short_answer_matches_despite_arabic_characters(self):
        """
        پاسخ درستی که با کیبورد عربی تایپ شده نباید غلط حساب شود.

        «ی» فارسی و «ي» عربی دو کاراکتر متفاوت‌اند و دانش‌آموز کنترلی
        روی کیبورد گوشی‌اش ندارد.
        """
        exam = self.make_exam()
        q = Question.objects.create(
            school=self.school, kind=QuestionKind.SHORT_ANSWER,
            text="پایتخت ایران؟", accepted_answers=["تهران"])
        eq = ExamQuestion.objects.create(exam=exam, question=q, points=1)

        attempt = start_or_resume(exam, self.student)
        answer = attempt.answers.get(exam_question=eq)
        answer.text_answer = " تهران  "
        answer.save()
        submit(attempt)

        answer.refresh_from_db()
        self.assertTrue(answer.is_correct)

    def test_essay_waits_for_manual_grading(self):
        """
        سؤال تشریحی نمره‌ی صفر نمی‌گیرد، «در انتظار تصحیح» می‌شود.

        صفر گذاشتن با «تصحیح شد و صفر گرفت» اشتباه می‌شود.
        """
        exam = self.make_exam()
        q = Question.objects.create(
            school=self.school, kind=QuestionKind.ESSAY, text="توضیح دهید.")
        eq = ExamQuestion.objects.create(exam=exam, question=q, points=5)

        attempt = start_or_resume(exam, self.student)
        answer = attempt.answers.get(exam_question=eq)
        answer.text_answer = "پاسخ من"
        answer.save()
        submit(attempt)

        answer.refresh_from_db()
        self.assertTrue(answer.needs_manual_grading)
        self.assertIsNone(answer.score)

        attempt.refresh_from_db()
        self.assertNotEqual(attempt.status, Attempt.Status.GRADED,
                            "تا تصحیح دستی، وضعیت نباید «تصحیح‌شده» شود.")

    def test_multi_select_requires_exact_set(self):
        """چندپاسخی: انتخاب ناقص هم غلط است، نه نیم‌نمره."""
        exam = self.make_exam()
        q = Question.objects.create(
            school=self.school, kind=QuestionKind.MULTIPLE_CHOICE,
            text="کدام‌ها اول‌اند؟")
        a = QuestionOption.objects.create(question=q, text="۲", is_correct=True)
        QuestionOption.objects.create(question=q, text="۳", is_correct=True)
        QuestionOption.objects.create(question=q, text="۴", is_correct=False)
        eq = ExamQuestion.objects.create(exam=exam, question=q, points=2)

        attempt = start_or_resume(exam, self.student)
        attempt.answers.get(exam_question=eq).selected_options.set([a])
        submit(attempt)

        self.assertFalse(attempt.answers.get(exam_question=eq).is_correct)


# ═══════════════════════════════════════════════════════════════════════════
# زمان و تاب‌آوری
# ═══════════════════════════════════════════════════════════════════════════

class TimingTest(ExamFixture):

    def test_resume_does_not_extend_time(self):
        """
        ⚠ قطعی اینترنت نباید به ابزار گرفتن وقت اضافه تبدیل شود.

        ورود دوباره همان تلاش قبلی را با همان expires_at برمی‌گرداند.
        """
        exam = self.make_exam()
        self.make_mcq(exam)

        first = start_or_resume(exam, self.student)
        original = first.expires_at

        second = start_or_resume(exam, self.student)
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(second.expires_at, original)

    def test_extension_adds_time_for_one_student(self):
        exam = self.make_exam(duration_minutes=30)
        self.make_mcq(exam)
        ExamExtension.objects.create(
            exam=exam, student=self.student, extra_minutes=15,
            reason="مشکل بینایی")

        attempt = start_or_resume(exam, self.student)
        minutes = round((attempt.expires_at - attempt.started_at).total_seconds() / 60)
        self.assertEqual(minutes, 45)

    def test_extension_cannot_exceed_exam_window(self):
        """وقت اضافه نباید از بازه‌ی خودِ آزمون بیرون بزند."""
        now = timezone.now()
        exam = self.make_exam(duration_minutes=120,
                              end_at=now + datetime.timedelta(minutes=20))
        self.make_mcq(exam)
        attempt = start_or_resume(exam, self.student)
        self.assertLessEqual(attempt.expires_at, exam.end_at)

    def test_expired_attempt_is_auto_submitted_by_sweep(self):
        """
        دانش‌آموزی که مرورگر را بست نباید تا ابد «در حال انجام» بماند.
        """
        exam = self.make_exam()
        eq = self.make_mcq(exam)
        attempt = start_or_resume(exam, self.student)

        attempt.expires_at = timezone.now() - datetime.timedelta(minutes=1)
        attempt.save(update_fields=["expires_at"])

        closed = sweep_expired(exam)
        self.assertEqual(closed, 1)

        attempt.refresh_from_db()
        self.assertNotEqual(attempt.status, Attempt.Status.IN_PROGRESS)
        self.assertIsNotNone(attempt.submitted_at)
        # ⚠ status پس از تصحیح به GRADED می‌رود، پس واقعیتِ «وقت کم
        # آورد» در فیلد جدا نگه داشته می‌شود — معلم باید بتواند این را
        # از «خودش ارسال کرد» تشخیص بدهد.
        self.assertTrue(attempt.was_auto_submitted)

    def test_manual_submit_is_not_marked_auto(self):
        exam = self.make_exam()
        self.make_mcq(exam)
        attempt = start_or_resume(exam, self.student)
        submit(attempt)

        attempt.refresh_from_db()
        self.assertFalse(attempt.was_auto_submitted)

    def test_saving_after_expiry_is_rejected(self):
        """
        اعتبارسنجی زمان سمت سرور است، نه فقط تایمر مرورگر.

        تایمر جاوااسکریپت با ابزار توسعه‌دهنده دست‌کاری‌شدنی است.
        """
        from apps.exams.services import save_answer

        exam = self.make_exam()
        eq = self.make_mcq(exam)
        attempt = start_or_resume(exam, self.student)
        attempt.expires_at = timezone.now() - datetime.timedelta(seconds=1)
        attempt.save(update_fields=["expires_at"])

        with self.assertRaises(PermissionDenied):
            save_answer(attempt, eq.pk, {"text": "دیر"})


class EligibilityTest(ExamFixture):

    def test_closed_exam_is_rejected_with_reason(self):
        now = timezone.now()
        exam = self.make_exam(end_at=now - datetime.timedelta(minutes=1),
                              start_at=now - datetime.timedelta(hours=2))
        ok, reason = eligibility(exam, self.student)
        self.assertFalse(ok)
        self.assertIn("مهلت", reason)

    def test_attempt_limit_is_enforced(self):
        exam = self.make_exam(attempts_allowed=1)
        self.make_mcq(exam)
        attempt = start_or_resume(exam, self.student)
        submit(attempt)

        ok, reason = eligibility(exam, self.student)
        self.assertFalse(ok)
        self.assertIn("شرکت کرده", reason)

    def test_student_of_other_classroom_is_rejected(self):
        other_class = Classroom.objects.create(
            school=self.school, academic_year=self.year, grade=self.grade,
            major=self.major, label="دهم گرافیک ۲")
        exam = self.make_exam()
        exam.classrooms.set([other_class])

        ok, reason = eligibility(exam, self.student)
        self.assertFalse(ok)
        self.assertIn("کلاس شما", reason)


# ═══════════════════════════════════════════════════════════════════════════
# نظارت و محرمانگی
# ═══════════════════════════════════════════════════════════════════════════

class ProctoringTest(ExamFixture):

    def test_focus_loss_is_recorded_but_never_disqualifies(self):
        """
        ⚠ خواسته‌ی صریح مدرسه: ثبت خروج از صفحه، بدون رد خودکار.

        قطعی اینترنت، تماس تلفنی و اعلان سیستم‌عامل همین رویداد را
        تولید می‌کنند؛ مجازات خودکار دانش‌آموز بی‌تقصیر را قربانی
        می‌کند.
        """
        from apps.exams.services import record_focus_loss

        exam = self.make_exam()
        self.make_mcq(exam)
        attempt = start_or_resume(exam, self.student)

        for _ in range(5):
            record_focus_loss(attempt)
        attempt.refresh_from_db()

        self.assertEqual(attempt.focus_lost_count, 5)
        self.assertEqual(attempt.status, Attempt.Status.IN_PROGRESS,
                         "خروج از صفحه نباید آزمون را رد کند.")
        self.assertTrue(attempt.is_active)

    def test_answer_key_hidden_until_window_closes(self):
        """
        تا پایان بازه‌ی آزمون، پاسخ درست نشان داده نمی‌شود.

        وگرنه دانش‌آموزی که زود تمام کرده کلید را به بقیه می‌دهد.
        """
        exam = self.make_exam()
        self.make_mcq(exam)
        attempt = start_or_resume(exam, self.student)
        submit(attempt)

        self.client.force_login(self.student_user)
        response = self.client.get(reverse("exams:my_result", args=[attempt.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context["reveal"])

    def test_answer_key_visible_after_window(self):
        now = timezone.now()
        exam = self.make_exam()
        self.make_mcq(exam)
        attempt = start_or_resume(exam, self.student)
        submit(attempt)

        exam.end_at = now - datetime.timedelta(minutes=1)
        exam.save(update_fields=["end_at"])

        self.client.force_login(self.student_user)
        response = self.client.get(reverse("exams:my_result", args=[attempt.pk]))
        self.assertTrue(response.context["reveal"])

    def test_student_cannot_see_another_students_attempt(self):
        other_user = User.objects.create_user(
            username="s2", password="pw-test-12345",
            role=User.Role.STUDENT, school=self.school)
        other = Student.objects.create(
            national_id=valid_national_id(2), first_name="سارا",
            last_name="کریمی", school=self.school, user=other_user)
        StudentEnrollment.objects.create(
            student=other, academic_year=self.year, school=self.school,
            grade=self.grade, major=self.major, classroom=self.classroom,
            is_verified=True)

        exam = self.make_exam()
        self.make_mcq(exam)
        mine = start_or_resume(exam, self.student)
        submit(mine)

        self.client.force_login(other_user)
        response = self.client.get(reverse("exams:my_result", args=[mine.pk]))
        self.assertEqual(response.status_code, 404)


# ═══════════════════════════════════════════════════════════════════════════
# انتشار و تحلیل
# ═══════════════════════════════════════════════════════════════════════════

class PublishAndAnalysisTest(ExamFixture):

    def test_cannot_publish_exam_without_questions(self):
        exam = self.make_exam(status=Exam.Status.DRAFT)
        self.client.force_login(self.teacher_user)
        self.client.post(reverse("exams:exam_publish", args=[exam.pk]))
        exam.refresh_from_db()
        self.assertEqual(exam.status, Exam.Status.DRAFT)

    def test_analysis_flags_too_easy_question(self):
        """سؤالی که همه درست زده‌اند چیزی نمی‌سنجد و باید علامت بخورد."""
        exam = self.make_exam()
        eq = self.make_mcq(exam)
        attempt = start_or_resume(exam, self.student)
        attempt.answers.get(exam_question=eq).selected_options.set(
            eq.question.options.filter(is_correct=True))
        submit(attempt)

        rows = question_analysis(exam)["rows"]
        self.assertEqual(rows[0]["flag"], "too_easy")

    def test_teacher_cannot_open_another_teachers_exam(self):
        other_user = User.objects.create_user(
            username="t2", password="pw-test-12345",
            role=User.Role.TEACHER, school=self.school)
        Teacher.objects.create(
            school=self.school, first_name="لاله", last_name="عرفانیان",
            primary_role=StaffRole.ACADEMIC_TEACHER, user=other_user)

        exam = self.make_exam()
        self.client.force_login(other_user)
        self.assertEqual(
            self.client.get(reverse("exams:exam_detail", args=[exam.pk])).status_code,
            404)

    def test_student_cannot_reach_staff_exam_pages(self):
        exam = self.make_exam()
        self.client.force_login(self.student_user)
        for name, args in [("exams:exam_list", []), ("exams:bank", []),
                           ("exams:exam_detail", [exam.pk])]:
            with self.subTest(view=name):
                self.assertEqual(
                    self.client.get(reverse(name, args=args)).status_code, 403)


class AppealTest(ExamFixture):

    def test_student_can_appeal_own_attempt(self):
        exam = self.make_exam()
        self.make_mcq(exam)
        attempt = start_or_resume(exam, self.student)
        submit(attempt)

        self.client.force_login(self.student_user)
        self.client.post(reverse("exams:appeal_create", args=[attempt.pk]),
                         {"reason": "پاسخ من درست بود"})
        self.assertEqual(attempt.appeals.count(), 1)

    def test_empty_appeal_reason_is_rejected(self):
        exam = self.make_exam()
        self.make_mcq(exam)
        attempt = start_or_resume(exam, self.student)
        submit(attempt)

        self.client.force_login(self.student_user)
        self.client.post(reverse("exams:appeal_create", args=[attempt.pk]),
                         {"reason": "   "})
        self.assertEqual(attempt.appeals.count(), 0)


# ═══════════════════════════════════════════════════════════════════════════
# اجرای ایزوله‌ی کد
# ═══════════════════════════════════════════════════════════════════════════

class CodeSandboxTest(ExamFixture):
    """
    ⚠ کد دانش‌آموز هرگز در پروسه‌ی جنگو اجرا نمی‌شود.

    این تست‌ها خودِ اجرا را نمی‌سنجند (آن به داکر نیاز دارد)، بلکه
    قراردادِ اطرافش را نگه می‌دارند: پیش‌فرضِ خاموش، تفکیک «اجرا نشد» از
    «رد شد»، و اینکه نبودِ محیط اجرا به نمره‌ی صفر تبدیل نشود.
    """

    def make_code_question(self, *, tests):
        return Question.objects.create(
            school=self.school, created_by=self.teacher,
            kind=QuestionKind.CODE, text="تابع جمع را بنویسید.",
            code_language="python", code_tests=tests)

    def make_code_answer(self, *, tests, code="print(1)"):
        exam = self.make_exam()
        question = self.make_code_question(tests=tests)
        exam_question = ExamQuestion.objects.create(
            exam=exam, question=question, order=99, points=5)
        attempt = Attempt.objects.create(
            exam=exam, student=self.student,
            expires_at=timezone.now() + datetime.timedelta(minutes=30))
        return Answer.objects.create(
            attempt=attempt, exam_question=exam_question, text_answer=code)

    @override_settings(
        EXAM_CODE_RUNNER="apps.exams.sandbox.DisabledRunner")
    def test_disabled_runner_is_the_default_posture(self):
        result = get_runner().run(code="print(1)", language="python",
                                  tests=[{"input": "", "expected": "1"}])
        self.assertFalse(result.ran)
        self.assertIn("دستی", result.error)

    @override_settings(
        EXAM_CODE_RUNNER="apps.exams.sandbox.DisabledRunner")
    def test_without_a_sandbox_the_answer_goes_to_manual_grading(self):
        """⚠ نبودِ محیط اجرا نباید به نمره‌ی صفر ترجمه شود."""
        answer = self.make_code_answer(tests=[{"input": "", "expected": "1"}])
        graded = grade_answer(answer)

        self.assertTrue(graded.needs_manual_grading)
        self.assertIsNone(graded.score)
        self.assertIsNone(graded.is_correct)

    def test_question_without_tests_is_always_manual(self):
        answer = self.make_code_answer(tests=[])
        graded = grade_answer(answer)

        self.assertTrue(graded.needs_manual_grading)
        self.assertIsNone(graded.score)

    @override_settings(EXAM_CODE_RUNNER="apps.exams.sandbox.NoSuchRunner")
    def test_misconfigured_runner_falls_back_to_disabled(self):
        """پیکربندی غلط نباید صفحه را ۵۰۰ کند یا کد را ناامن اجرا کند."""
        self.assertIsInstance(get_runner(), DisabledRunner)

    def test_output_comparison_ignores_trailing_whitespace(self):
        """
        دانش‌آموزی که خط خالی آخر دارد اشتباه برنامه‌نویسی نکرده؛ رد
        کردنش فقط اعتراض به نمره می‌سازد.
        """
        from apps.exams.sandbox import _same

        self.assertTrue(_same("5\n", "5"))
        self.assertTrue(_same("1\n2\n\n", "1\n2"))
        self.assertTrue(_same("5  \n", "5"))
        self.assertFalse(_same("5", "6"))

    def test_run_result_separates_not_run_from_failed(self):
        from apps.exams.sandbox import CaseResult, RunResult

        not_run = RunResult(ran=False, error="خاموش")
        failed = RunResult(ran=True, cases=[CaseResult(index=1, passed=False)])

        self.assertFalse(not_run.ran)
        self.assertFalse(not_run.all_passed)
        self.assertTrue(failed.ran)
        self.assertFalse(failed.all_passed)

    def test_grading_page_does_not_run_code_unless_asked(self):
        """
        ⚠ هر اجرا یک ظرف تازه می‌سازد؛ بازخوانی ساده‌ی صفحه نباید سرور
        را مشغول کند.
        """
        answer = self.make_code_answer(tests=[{"input": "", "expected": "1"}])
        self.client.force_login(self.teacher_user)

        response = self.client.get(
            reverse("exams:grade_attempt", args=[answer.attempt_id]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["runs"], {})
        self.assertTrue(response.context["has_code"])
