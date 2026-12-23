"""
تست‌های دستیار هوش مصنوعی.

سه چیز اینجا محافظت می‌شود و هر سه، قاعده‌ی صریح مدرسه‌اند:

  ۱. **قفل آزمون در کد است، نه در پرامپت.** تست می‌سنجد که درخواست اصلاً
     به مدل فرستاده نمی‌شود — نه اینکه مدل «قول داده» پاسخ ندهد.
  ۲. **زمینه فقط داده‌ی خودِ کاربر است.** اگر روزی کسی کوئری‌ای اضافه کند
     که داده‌ی هم‌کلاسی را هم بیاورد، تست می‌شکند.
  ۳. **نمره‌ی منتشرنشده به دستیار نمی‌رسد.** همان نشتی که یک‌بار از راه
     میانگین صفحه‌ی نمرات بیرون زد، از راه گفت‌وگو هم نباید بیرون بزند.
"""

from __future__ import annotations

import datetime

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import Student, StudentEnrollment, User
from apps.assistant.backends import DisabledBackend, EchoBackend, get_backend
from apps.assistant.models import Conversation, Turn
from apps.assistant.prompts import build_context
from apps.assistant.services import active_exam_of, ask
from apps.exams.models import Attempt, Exam
from apps.grades.models import AssessmentKind, GradeColumn, Term
from apps.grades.services import set_score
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

ECHO = "apps.assistant.backends.EchoBackend"


def valid_national_id(seed: int) -> str:
    base = f"{seed:09d}"
    total = sum(int(base[i]) * (10 - i) for i in range(9))
    r = total % 11
    return base + str(r if r < 2 else 11 - r)


class AssistantFixture(TestCase):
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

        # هم‌کلاسی — برای اثبات اینکه داده‌اش هرگز وارد زمینه نمی‌شود
        cls.other_user = User.objects.create_user(
            username="s2", password="pw-test-12345",
            role=User.Role.STUDENT, school=cls.school)
        cls.other = Student.objects.create(
            national_id=valid_national_id(2), first_name="سارا",
            last_name="کاظمی", school=cls.school, user=cls.other_user)
        StudentEnrollment.objects.create(
            student=cls.other, academic_year=cls.year, school=cls.school,
            grade=cls.grade, major=cls.major, classroom=cls.classroom,
            is_verified=True)

    def make_exam(self, *, kind=Exam.Kind.FINAL, title="آزمون پایان‌ترم"):
        now = timezone.now()
        exam = Exam.objects.create(
            school=self.school, academic_year=self.year, created_by=self.teacher,
            title=title, kind=kind, status=Exam.Status.PUBLISHED,
            course=self.course,
            start_at=now - datetime.timedelta(minutes=10),
            end_at=now + datetime.timedelta(hours=2),
            duration_minutes=60)
        exam.classrooms.add(self.classroom)
        return exam

    def start_attempt(self, exam, *, student=None, minutes=30):
        return Attempt.objects.create(
            exam=exam, student=student or self.student,
            expires_at=timezone.now() + datetime.timedelta(minutes=minutes))

    def make_column(self, *, published):
        return GradeColumn.objects.create(
            school=self.school, academic_year=self.year,
            assignment=self.assignment, classroom=self.classroom,
            term=Term.FIRST, kind=AssessmentKind.CONTINUOUS,
            weight=1, max_score=20, is_published=published)


# ═══════════════════════════════════════════════════════════════════════════
# قفل آزمون — مهم‌ترین تضمین این فاز
# ═══════════════════════════════════════════════════════════════════════════

@override_settings(ASSISTANT_BACKEND=ECHO)
class ExamLockTest(AssistantFixture):

    def test_official_exam_blocks_the_request(self):
        """
        ⚠ نه «مدل پاسخ ندهد» بلکه «درخواست اصلاً فرستاده نشود».

        اگر روزی کسی قفل را فقط به پرامپت بسپارد، این تست می‌شکند:
        EchoBackend هر پرسشی را پاسخ می‌دهد، پس پاسخ‌دار بودنِ نوبت یعنی
        درخواست رفته است.
        """
        self.start_attempt(self.make_exam())
        turn = ask(self.student_user, "جواب سؤال سه چیست؟")

        self.assertEqual(turn.outcome, Turn.Outcome.BLOCKED_EXAM)
        self.assertNotIn("پاسخ آزمایشی", turn.answer)
        self.assertEqual(turn.tokens_in, 0)

    def test_practice_exam_does_not_block(self):
        """آزمون تمرینی برای یادگیری است؛ کمک گرفتن در آن منعی ندارد."""
        self.start_attempt(self.make_exam(kind=Exam.Kind.PRACTICE,
                                          title="تمرین فصل دو"))
        turn = ask(self.student_user, "این فصل را چطور بخوانم؟")
        self.assertEqual(turn.outcome, Turn.Outcome.ANSWERED)

    def test_expired_attempt_does_not_block(self):
        """
        تلاشی که زمانش تمام شده ولی هنوز status نخورده، نباید دستیار را
        برای همیشه قفل کند — وگرنه یک قطعی اینترنت، دانش‌آموز را تا
        اجرای بعدیِ sweep_expired از دستیار محروم می‌کرد.
        """
        attempt = self.start_attempt(self.make_exam())
        Attempt.objects.filter(pk=attempt.pk).update(
            expires_at=timezone.now() - datetime.timedelta(minutes=1))

        self.assertIsNone(active_exam_of(self.student_user))
        turn = ask(self.student_user, "سلام")
        self.assertEqual(turn.outcome, Turn.Outcome.ANSWERED)

    def test_submitted_attempt_does_not_block(self):
        attempt = self.start_attempt(self.make_exam())
        attempt.status = Attempt.Status.SUBMITTED
        attempt.save(update_fields=["status"])
        self.assertIsNone(active_exam_of(self.student_user))

    def test_classmate_exam_does_not_block_me(self):
        """آزمونِ باز بودنِ هم‌کلاسی ربطی به من ندارد."""
        self.start_attempt(self.make_exam(), student=self.other)
        self.assertIsNone(active_exam_of(self.student_user))

    def test_blocked_turn_is_still_recorded(self):
        """
        نوبت مسدود هم ثبت می‌شود: مدرسه باید بتواند ببیند دانش‌آموز وسط
        آزمون سراغ دستیار رفته است.
        """
        self.start_attempt(self.make_exam())
        ask(self.student_user, "کمکم کن")
        self.assertEqual(
            Turn.objects.filter(outcome=Turn.Outcome.BLOCKED_EXAM).count(), 1)


# ═══════════════════════════════════════════════════════════════════════════
# زمینه — فقط داده‌ی خودِ کاربر
# ═══════════════════════════════════════════════════════════════════════════

class ContextTest(AssistantFixture):

    def test_context_names_only_this_student(self):
        context = build_context(self.student_user)
        self.assertIn("امین", context)
        self.assertNotIn("سارا", context)
        self.assertNotIn("کاظمی", context)

    def test_unpublished_grade_never_reaches_the_model(self):
        """
        ⚠ همان نشتی که یک‌بار از راه میانگینِ صفحه‌ی نمرات بیرون زد.

        نمره‌ی ثبت‌شده ولی منتشرنشده هنوز در حال بررسی است؛ اگر دستیار
        آن را بگوید، پنهان‌سازیِ عمدیِ صفحه‌ی نمرات بی‌معنی می‌شود.
        """
        hidden = self.make_column(published=False)
        set_score(hidden, self.student, score=7, user=self.teacher_user)

        context = build_context(self.student_user)
        self.assertNotIn("7", context)
        self.assertNotIn("نمرات منتشرشده", context)

    def test_published_grade_does_reach_the_model(self):
        shown = self.make_column(published=True)
        set_score(shown, self.student, score=18, user=self.teacher_user)

        context = build_context(self.student_user)
        self.assertIn("نمرات منتشرشده", context)
        self.assertIn("18", context)

    def test_teacher_context_lists_own_courses(self):
        context = build_context(self.teacher_user)
        self.assertIn("مرجان", context)
        self.assertIn("ریاضی", context)

    def test_staff_without_profile_gets_a_minimal_context(self):
        principal = User.objects.create_user(
            username="modir", password="pw-test-12345",
            role=User.Role.PRINCIPAL, school=self.school)
        self.assertIn("کادر", build_context(principal))


# ═══════════════════════════════════════════════════════════════════════════
# بک‌اند و پیکربندی
# ═══════════════════════════════════════════════════════════════════════════

class BackendTest(TestCase):

    @override_settings(ASSISTANT_BACKEND="apps.assistant.backends.DisabledBackend")
    def test_disabled_backend_is_explicit_about_configuration(self):
        result = get_backend().chat(system="", messages=[])
        self.assertFalse(result.ok)
        self.assertIn("پیکربندی", result.error)

    @override_settings(ASSISTANT_BACKEND="apps.assistant.backends.NoSuchBackend")
    def test_missing_backend_falls_back_to_disabled(self):
        """
        پیکربندی غلط نباید صفحه را ۵۰۰ کند؛ باید به حالت خاموشِ صریح
        بیفتد تا مدرسه بفهمد چه چیزی اشتباه است.
        """
        self.assertIsInstance(get_backend(), DisabledBackend)

    @override_settings(ASSISTANT_BACKEND=ECHO)
    def test_echo_backend_is_selected_by_settings(self):
        self.assertIsInstance(get_backend(), EchoBackend)

    @override_settings(ASSISTANT_API_KEY="")
    def test_anthropic_backend_without_key_does_not_call_network(self):
        from apps.assistant.backends import AnthropicBackend
        result = AnthropicBackend().chat(system="س", messages=[])
        self.assertFalse(result.ok)
        self.assertIn("پیکربندی", result.error)


# ═══════════════════════════════════════════════════════════════════════════
# سرویس
# ═══════════════════════════════════════════════════════════════════════════

@override_settings(ASSISTANT_BACKEND=ECHO)
class AskServiceTest(AssistantFixture):

    def test_ask_creates_conversation_and_turn(self):
        turn = ask(self.student_user, "برنامه‌ی امروزم چیست؟")
        self.assertEqual(turn.outcome, Turn.Outcome.ANSWERED)
        self.assertEqual(Conversation.objects.count(), 1)
        self.assertEqual(turn.conversation.user, self.student_user)

    def test_empty_question_is_rejected_without_calling_the_model(self):
        turn = ask(self.student_user, "   ")
        self.assertEqual(turn.outcome, Turn.Outcome.ERROR)
        self.assertEqual(turn.tokens_in, 0)

    def test_rate_limit_blocks_after_the_cap(self):
        from apps.assistant import services

        convo = Conversation.objects.create(user=self.student_user)
        Turn.objects.bulk_create([
            Turn(conversation=convo, question=f"س{i}", answer="ج",
                 outcome=Turn.Outcome.ANSWERED)
            for i in range(services.MAX_TURNS_PER_HOUR)
        ])
        turn = ask(self.student_user, "یکی دیگر")
        self.assertEqual(turn.outcome, Turn.Outcome.RATE_LIMITED)

    def test_history_excludes_blocked_turns(self):
        """
        فرستادن «در زمان آزمون نمی‌توانم کمک کنم» به‌عنوان تاریخچه، مدل
        را گیج می‌کند و ممکن است همان جمله را تکرار کند.
        """
        from apps.assistant.services import _history

        convo = Conversation.objects.create(user=self.student_user)
        Turn.objects.create(conversation=convo, question="قدیمی", answer="پاسخ",
                            outcome=Turn.Outcome.ANSWERED)
        Turn.objects.create(conversation=convo, question="وسط آزمون",
                            answer="نمی‌توانم", outcome=Turn.Outcome.BLOCKED_EXAM)

        messages = _history(convo, "تازه")
        texts = [m["content"] for m in messages]
        self.assertIn("قدیمی", texts)
        self.assertNotIn("وسط آزمون", texts)
        self.assertEqual(texts[-1], "تازه")


# ═══════════════════════════════════════════════════════════════════════════
# دسترسی و صفحه
# ═══════════════════════════════════════════════════════════════════════════

@override_settings(ASSISTANT_BACKEND=ECHO)
class AssistantViewTest(AssistantFixture):

    def test_anonymous_is_sent_to_login(self):
        response = self.client.get(reverse("assistant:home"))
        self.assertEqual(response.status_code, 302)

    def test_student_sees_the_chat_page(self):
        self.client.force_login(self.student_user)
        response = self.client.get(reverse("assistant:home"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "assistant/chat.html")

    def test_asking_through_the_page_records_a_turn(self):
        self.client.force_login(self.student_user)
        convo = Conversation.objects.create(user=self.student_user)
        response = self.client.post(
            reverse("assistant:conversation", args=[convo.pk]),
            {"question": "کارنامه‌ام کجاست؟"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(convo.turns.count(), 1)

    def test_cannot_open_someone_elses_conversation(self):
        """⚠ گفت‌وگو داده‌ی شخصی است؛ pk حدس‌زدنی نباید کافی باشد."""
        convo = Conversation.objects.create(user=self.other_user)
        self.client.force_login(self.student_user)
        response = self.client.get(
            reverse("assistant:conversation", args=[convo.pk]))
        self.assertEqual(response.status_code, 404)

    def test_new_conversation_requires_post(self):
        """با GET، پیش‌واکشی مرورگر ده‌ها گفت‌وگوی خالی می‌ساخت."""
        self.client.force_login(self.student_user)
        self.client.get(reverse("assistant:new"))
        self.assertEqual(Conversation.objects.count(), 0)

    def test_archive_hides_but_does_not_delete(self):
        self.client.force_login(self.student_user)
        convo = Conversation.objects.create(user=self.student_user)
        self.client.post(reverse("assistant:archive", args=[convo.pk]))
        convo.refresh_from_db()
        self.assertTrue(convo.is_archived)
        self.assertEqual(Conversation.objects.count(), 1)
