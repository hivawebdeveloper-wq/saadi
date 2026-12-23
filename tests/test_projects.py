"""
تست‌های تمرین، پروژه، تیم، کارگاه، کارآموزی و نمونه‌کار.

قاعده‌هایی که اینجا محافظت می‌شوند — هر کدام به‌خاطر یک راه شکست واقعی:

۱. دانش‌آموز نباید تمرین یا تحویل دانش‌آموز دیگر را ببیند یا رویش تحویل
   بگذارد. این ساده‌ترین حمله است: عوض کردن یک عدد در آدرس.
۲. فایل و گفت‌وگوی تیم فقط برای عضو **فعال**. دعوت‌شده‌ی بی‌پاسخ هنوز
   عضو نیست.
۳. تاریخچه‌ی نسخه‌های تحویل هرگز بازنویسی نمی‌شود — بازخورد معلم به نسخه
   گره خورده و رفتن نسخه یعنی رفتن معنای بازخورد.
۴. تحویل با تأخیر نشان‌دار می‌شود و تمدید بعدیِ مهلت نشان را پاک نمی‌کند.
۵. فایل آپلودی داده‌ی غیرقابل‌اعتماد است: پسوند، حجم و امضای محتوا بررسی
   می‌شود و نام کلاینت هرگز نام فایل روی دیسک نمی‌شود.
"""

from __future__ import annotations

import datetime
import tempfile
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import Student, StudentEnrollment, User
from apps.projects import services
from apps.projects.models import (
    Assignment,
    Equipment,
    EquipmentLoan,
    FaultReport,
    Internship,
    InternshipAttendance,
    InternshipPlacement,
    PortfolioItem,
    Submission,
    SubmissionNote,
    Team,
    TeamFile,
    TeamMembership,
    TeamTask,
    Track,
    Workshop,
)
from apps.projects.uploads import (
    clean_original_name,
    extension_of,
    storage_name,
    validate_upload,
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

MEDIA_FOR_TESTS = tempfile.mkdtemp(prefix="projects-tests-")

# کوچک‌ترین PNG معتبر از نظر امضا — برای تست اعتبارسنجی محتوا کافی است
PNG_BYTES = (b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR"
             + b"\x00" * 32)
ZIP_BYTES = b"PK\x03\x04" + b"\x00" * 64


def valid_national_id(seed: int) -> str:
    base = f"{seed:09d}"
    total = sum(int(base[i]) * (10 - i) for i in range(9))
    r = total % 11
    return base + str(r if r < 2 else 11 - r)


def png_upload(name="work.png"):
    return SimpleUploadedFile(name, PNG_BYTES, content_type="image/png")


def zip_upload(name="project.zip"):
    return SimpleUploadedFile(name, ZIP_BYTES, content_type="application/zip")


@override_settings(MEDIA_ROOT=MEDIA_FOR_TESTS)
class ProjectsFixture(TestCase):
    """
    دو کلاس، دو دانش‌آموز و دو معلم.

    وجود کلاس دوم عمدی است: بدون آن، «دانش‌آموز کلاس دیگر» قابل تست نیست
    و همان مهم‌ترین تست دسترسی این اپ است.
    """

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
        cls.major_graphic = Major.objects.create(
            name="گرافیک", slug="گرافیک", cluster=Major.Cluster.ART)
        cls.major_network = Major.objects.create(
            name="شبکه و نرم‌افزار", slug="شبکه-و-نرم‌افزار",
            cluster=Major.Cluster.COMPUTER)
        for major in (cls.major_graphic, cls.major_network):
            SchoolMajorOffering.objects.create(
                school=cls.school, academic_year=cls.year,
                grade=cls.grade, major=major)

        cls.class_graphic = Classroom.objects.create(
            school=cls.school, academic_year=cls.year, grade=cls.grade,
            major=cls.major_graphic, label="دهم گرافیک ۱")
        cls.class_network = Classroom.objects.create(
            school=cls.school, academic_year=cls.year, grade=cls.grade,
            major=cls.major_network, label="دهم شبکه ۱")

        # ── معلم‌ها ─────────────────────────────────────────────────────────
        cls.teacher_user = User.objects.create_user(
            username="honaramooz", password="pw-test-12345",
            role=User.Role.TEACHER, school=cls.school)
        cls.teacher = Teacher.objects.create(
            school=cls.school, first_name="مرجان", last_name="شرفی",
            primary_role=StaffRole.ACADEMIC_TEACHER, user=cls.teacher_user)
        cls.other_teacher_user = User.objects.create_user(
            username="honaramooz2", password="pw-test-12345",
            role=User.Role.TEACHER, school=cls.school)
        cls.other_teacher = Teacher.objects.create(
            school=cls.school, first_name="رضا", last_name="کاظمی",
            primary_role=StaffRole.ACADEMIC_TEACHER, user=cls.other_teacher_user)

        cls.course = Course.objects.create(name="طراحی گرافیکی",
                                           kind=CourseKind.WORKSHOP)
        cls.assignment_graphic = TeachingAssignment.objects.create(
            school=cls.school, academic_year=cls.year, teacher=cls.teacher,
            course=cls.course, grade=cls.grade, major=cls.major_graphic,
            classroom=cls.class_graphic)
        cls.assignment_network = TeachingAssignment.objects.create(
            school=cls.school, academic_year=cls.year,
            teacher=cls.other_teacher, course=cls.course, grade=cls.grade,
            major=cls.major_network, classroom=cls.class_network)

        # ── دانش‌آموزها ────────────────────────────────────────────────────
        cls.student_a, cls.user_a = cls._make_student(
            1, "امین", "رضایی", cls.class_graphic, cls.major_graphic)
        cls.student_b, cls.user_b = cls._make_student(
            2, "سارا", "محمدی", cls.class_graphic, cls.major_graphic)
        cls.student_other, cls.user_other = cls._make_student(
            3, "حسین", "قاسمی", cls.class_network, cls.major_network)

        cls.principal = User.objects.create_user(
            username="modir", password="pw-test-12345",
            role=User.Role.PRINCIPAL, school=cls.school)

    @classmethod
    def _make_student(cls, seed, first, last, classroom, major):
        user = User.objects.create_user(
            username=f"student{seed}", password="pw-test-12345",
            role=User.Role.STUDENT, school=cls.school)
        student = Student.objects.create(
            national_id=valid_national_id(seed), first_name=first,
            last_name=last, school=cls.school, user=user)
        StudentEnrollment.objects.create(
            student=student, academic_year=cls.year, school=cls.school,
            grade=cls.grade, major=major, classroom=classroom,
            is_verified=True)
        return student, user

    # ── کمک‌کننده‌ها ────────────────────────────────────────────────────────
    def make_assignment(self, *, classroom=None, team=None, due_at=None,
                        published=True, accepts_late=True,
                        track=Track.GRAPHIC, teaching=None):
        return Assignment.objects.create(
            school=self.school, academic_year=self.year,
            teaching_assignment=teaching or self.assignment_graphic,
            classroom=classroom if team is None else None,
            team=team,
            track=track, title="پوستر نمایشگاه",
            due_at=due_at or (timezone.now() + datetime.timedelta(days=3)),
            accepts_late=accepts_late, is_published=published,
            created_by=self.teacher_user,
        )

    def make_team(self, *, students=(), classroom=None):
        team = Team.objects.create(
            school=self.school, academic_year=self.year,
            classroom=classroom or self.class_graphic,
            teaching_assignment=self.assignment_graphic,
            name="تیم الف", topic="بازی آموزشی")
        for index, student in enumerate(students):
            TeamMembership.objects.create(
                team=team, student=student, is_leader=(index == 0),
                status=TeamMembership.Status.ACTIVE,
                responded_at=timezone.now())
        return team


# ═══════════════════════════════════════════════════════════════════════════
# تاریخچه‌ی نسخه‌ها — مهم‌ترین تضمین تحویل
# ═══════════════════════════════════════════════════════════════════════════

class SubmissionVersionTest(ProjectsFixture):

    def test_second_upload_creates_new_version_and_keeps_the_first(self):
        """
        آپلود دوم نباید نسخه‌ی اول را بازنویسی کند.

        بازخورد معلم به نسخه گره خورده؛ اگر فایل نسخه‌ی اول برود، معنی
        «این قسمت را اصلاح کن» هم می‌رود.
        """
        assignment = self.make_assignment(classroom=self.class_graphic)

        first = services.submit_version(
            assignment, self.student_a, upload=png_upload("v1.png"),
            note="نسخه‌ی اول", user=self.user_a)
        second = services.submit_version(
            assignment, self.student_a, upload=png_upload("v2.png"),
            note="پس از بازخورد", user=self.user_a)

        submission = Submission.objects.get(assignment=assignment,
                                            student=self.student_a)
        self.assertEqual(submission.versions.count(), 2)
        self.assertEqual([first.number, second.number], [1, 2])

        first.refresh_from_db()
        self.assertEqual(first.original_name, "v1.png")
        self.assertEqual(first.note, "نسخه‌ی اول")
        self.assertTrue(first.file.name, "فایل نسخه‌ی اول حذف شده است.")
        self.assertNotEqual(first.file.name, second.file.name)

    def test_revision_puts_submission_back_in_the_review_queue(self):
        """نسخه‌ی دوم یعنی «اصلاح پس از بازخورد» و باید دوباره بررسی شود."""
        assignment = self.make_assignment(classroom=self.class_graphic)
        version = services.submit_version(
            assignment, self.student_a, upload=png_upload(), user=self.user_a)
        services.add_note(version, author=self.teacher_user,
                          body="رنگ پس‌زمینه را عوض کن")

        submission = version.submission
        submission.refresh_from_db()
        self.assertEqual(submission.status, Submission.Status.FEEDBACK)

        services.submit_version(assignment, self.student_a,
                                upload=png_upload("v2.png"), user=self.user_a)
        submission.refresh_from_db()
        self.assertEqual(submission.status, Submission.Status.REVISED)

    def test_feedback_stays_attached_to_its_own_version(self):
        assignment = self.make_assignment(classroom=self.class_graphic)
        v1 = services.submit_version(assignment, self.student_a,
                                     upload=png_upload(), user=self.user_a)
        services.add_note(v1, author=self.teacher_user, body="بازخورد نسخه ۱")
        v2 = services.submit_version(assignment, self.student_a,
                                     upload=png_upload("b.png"), user=self.user_a)

        self.assertEqual(v1.notes.count(), 1)
        self.assertEqual(v2.notes.count(), 0)


# ═══════════════════════════════════════════════════════════════════════════
# تأخیر — نه پذیرش خاموش، نه رد خاموش
# ═══════════════════════════════════════════════════════════════════════════

class LateSubmissionTest(ProjectsFixture):

    def _overdue_assignment(self, **kwargs):
        return self.make_assignment(
            classroom=self.class_graphic,
            due_at=timezone.now() - datetime.timedelta(days=1), **kwargs)

    def test_late_version_is_flagged(self):
        assignment = self._overdue_assignment()
        version = services.submit_version(
            assignment, self.student_a, upload=png_upload(), user=self.user_a)

        self.assertTrue(version.is_late)
        self.assertTrue(version.submission.is_late)
        self.assertTrue(version.submission.needs_late_decision,
                        "تصمیم تأخیر باید پیش‌فرض «بررسی‌نشده» باشد.")

    def test_late_decision_defaults_to_pending_not_accepted(self):
        """پذیرش خاموشِ تأخیر همان چیزی است که مدرسه صریحاً نخواست."""
        assignment = self._overdue_assignment()
        services.submit_version(assignment, self.student_a,
                                upload=png_upload(), user=self.user_a)
        submission = Submission.objects.get(assignment=assignment,
                                            student=self.student_a)
        self.assertEqual(submission.late_decision,
                         Submission.LateDecision.PENDING)

    def test_extending_the_deadline_does_not_erase_the_late_flag(self):
        """
        تأخیر در لحظه‌ی آپلود ذخیره می‌شود و نه هنگام نمایش.

        اگر محاسبه‌ی زنده بود، تمدید مهلت نشانِ تأخیر نسخه‌های گذشته را
        بی‌صدا پاک می‌کرد.
        """
        assignment = self._overdue_assignment()
        version = services.submit_version(assignment, self.student_a,
                                          upload=png_upload(), user=self.user_a)

        assignment.due_at = timezone.now() + datetime.timedelta(days=5)
        assignment.save(update_fields=["due_at"])

        version.refresh_from_db()
        self.assertTrue(version.is_late)
        self.assertTrue(Submission.objects.get(pk=version.submission_id).is_late)

    def test_closed_assignment_rejects_submission(self):
        """وقتی معلم تحویل با تأخیر را بسته باشد، فرم هم بسته است."""
        assignment = self._overdue_assignment(accepts_late=False)
        with self.assertRaises(ValidationError):
            services.submit_version(assignment, self.student_a,
                                    upload=png_upload(), user=self.user_a)
        self.assertFalse(Submission.objects.filter(assignment=assignment).exists())

    def test_teacher_decision_is_recorded_separately_from_score(self):
        assignment = self._overdue_assignment()
        version = services.submit_version(assignment, self.student_a,
                                          upload=png_upload(), user=self.user_a)
        submission = services.grade_submission(
            version.submission, score="17.5", user=self.teacher_user,
            late_decision=Submission.LateDecision.PENALIZED)

        self.assertEqual(submission.score, Decimal("17.50"))
        self.assertEqual(submission.late_decision,
                         Submission.LateDecision.PENALIZED)
        self.assertFalse(submission.needs_late_decision)


# ═══════════════════════════════════════════════════════════════════════════
# دسترسی دانش‌آموز — مهم‌ترین تست امنیتی این اپ
# ═══════════════════════════════════════════════════════════════════════════

@override_settings(MEDIA_ROOT=MEDIA_FOR_TESTS)
class StudentIsolationTest(ProjectsFixture):

    def test_student_does_not_see_another_classroom_assignment(self):
        mine = self.make_assignment(classroom=self.class_graphic)
        theirs = self.make_assignment(
            classroom=self.class_network, teaching=self.assignment_network)

        visible = services.student_assignments(self.student_a,
                                               academic_year=self.year)
        self.assertIn(mine, visible)
        self.assertNotIn(theirs, visible)

    def test_unpublished_assignment_is_invisible_to_students(self):
        draft = self.make_assignment(classroom=self.class_graphic,
                                     published=False)
        self.assertNotIn(draft, services.student_assignments(self.student_a))

    def test_submitting_to_another_classroom_assignment_is_denied(self):
        theirs = self.make_assignment(
            classroom=self.class_network, teaching=self.assignment_network)
        with self.assertRaises(PermissionDenied):
            services.student_assignment_or_denied(self.student_a, theirs.pk)

    def test_submit_page_of_another_classroom_returns_403(self):
        theirs = self.make_assignment(
            classroom=self.class_network, teaching=self.assignment_network)
        self.client.force_login(self.user_a)

        url = reverse("projects:submit", args=[theirs.pk])
        self.assertEqual(self.client.get(url).status_code, 403)

        response = self.client.post(url, {"summary": "تلاش برای تحویل"})
        self.assertEqual(response.status_code, 403)
        self.assertFalse(
            Submission.objects.filter(assignment=theirs).exists(),
            "تحویل روی تمرین کلاس دیگر ثبت شد — نشت دسترسی.",
        )

    def test_student_cannot_open_another_students_submission(self):
        assignment = self.make_assignment(classroom=self.class_graphic)
        version = services.submit_version(assignment, self.student_b,
                                          upload=png_upload(), user=self.user_b)

        with self.assertRaises(PermissionDenied):
            services.submission_for_viewer(self.user_a, version.submission_id)

        # و از مسیر آدرس هم بسته است (این صفحه اصلاً بخش دانش‌آموز نیست)
        self.client.force_login(self.user_a)
        response = self.client.get(
            reverse("projects:submission_review", args=[version.submission_id]))
        self.assertEqual(response.status_code, 403)

    def test_teacher_of_another_course_cannot_open_the_submission(self):
        """معلم فقط تحویل درس‌های خودش را می‌بیند، نه هر کلاسی را."""
        assignment = self.make_assignment(classroom=self.class_graphic)
        version = services.submit_version(assignment, self.student_a,
                                          upload=png_upload(), user=self.user_a)
        with self.assertRaises(PermissionDenied):
            services.submission_for_viewer(self.other_teacher_user,
                                           version.submission_id)

    def test_owning_teacher_can_open_the_submission(self):
        assignment = self.make_assignment(classroom=self.class_graphic)
        version = services.submit_version(assignment, self.student_a,
                                          upload=png_upload(), user=self.user_a)
        found = services.submission_for_viewer(self.teacher_user,
                                               version.submission_id)
        self.assertEqual(found.pk, version.submission_id)


# ═══════════════════════════════════════════════════════════════════════════
# تخته‌ی وضعیت
# ═══════════════════════════════════════════════════════════════════════════

class AssignmentBoardTest(ProjectsFixture):

    def test_missing_submission_has_no_row_but_shows_on_the_board(self):
        """
        «تحویل‌نداده» رکورد ندارد ولی باید روی تخته دیده شود.

        نبودِ ردیف با «ساخته نشد» اشتباه نمی‌شود چون تخته از فهرست
        مخاطبان ساخته می‌شود، نه از جدول تحویل‌ها.
        """
        assignment = self.make_assignment(classroom=self.class_graphic)
        services.submit_version(assignment, self.student_a,
                                upload=png_upload(), user=self.user_a)

        rows = services.assignment_board(assignment)
        states = {row["student"].pk: row["state"] for row in rows}

        self.assertEqual(states[self.student_a.pk], services.STATE_SUBMITTED)
        self.assertEqual(states[self.student_b.pk], services.STATE_MISSING)
        self.assertNotIn(self.student_other.pk, states,
                         "دانش‌آموز کلاس دیگر نباید روی تخته باشد.")

    def test_board_filter_by_state(self):
        assignment = self.make_assignment(classroom=self.class_graphic)
        services.submit_version(assignment, self.student_a,
                                upload=png_upload(), user=self.user_a)
        rows = services.assignment_board(assignment,
                                         status=services.STATE_MISSING)
        self.assertEqual([r["student"].pk for r in rows], [self.student_b.pk])

    def test_state_becomes_feedback_after_a_note(self):
        assignment = self.make_assignment(classroom=self.class_graphic)
        version = services.submit_version(assignment, self.student_a,
                                          upload=png_upload(), user=self.user_a)
        services.add_note(version, author=self.teacher_user, body="خوب بود")

        rows = services.assignment_board(assignment,
                                         status=services.STATE_FEEDBACK)
        self.assertEqual([r["student"].pk for r in rows], [self.student_a.pk])


# ═══════════════════════════════════════════════════════════════════════════
# بازخورد لنگرخورده — نقطه‌ای و زمانی
# ═══════════════════════════════════════════════════════════════════════════

class AnchoredFeedbackTest(ProjectsFixture):

    def test_point_feedback_stores_fractional_coordinates(self):
        """
        مختصات کسری ذخیره می‌شود نه پیکسلی: همان تصویر روی موبایل و
        دسکتاپ اندازه‌های متفاوتی دارد.
        """
        assignment = self.make_assignment(classroom=self.class_graphic)
        version = services.submit_version(assignment, self.student_a,
                                          upload=png_upload(), user=self.user_a)
        note = services.add_note(
            version, author=self.teacher_user, body="این گوشه خالی است",
            anchor_kind=SubmissionNote.Anchor.POINT,
            point_x="0.4312", point_y="0.7781")

        self.assertEqual(note.anchor_kind, SubmissionNote.Anchor.POINT)
        self.assertEqual(note.point_x, Decimal("0.4312"))
        self.assertEqual(note.point_y, Decimal("0.7781"))

    def test_point_coordinates_are_clamped_to_the_image(self):
        """مقدار دست‌کاری‌شده‌ی فرم نباید باعث خطای ۵۰۰ شود."""
        assignment = self.make_assignment(classroom=self.class_graphic)
        version = services.submit_version(assignment, self.student_a,
                                          upload=png_upload(), user=self.user_a)
        note = services.add_note(
            version, author=self.teacher_user, body="بیرون از کادر",
            anchor_kind=SubmissionNote.Anchor.POINT,
            point_x="19.5", point_y="-3")
        self.assertEqual(note.point_x, Decimal("1.0000"))
        self.assertEqual(note.point_y, Decimal("0.0000"))

    def test_timestamp_feedback_stores_seconds(self):
        assignment = self.make_assignment(classroom=self.class_graphic,
                                          track=Track.ANIMATION)
        version = services.submit_version(assignment, self.student_a,
                                          summary="ایده و استوری‌بورد",
                                          user=self.user_a)
        note = services.add_note(
            version, author=self.teacher_user, body="پرش این صحنه زیاد است",
            anchor_kind=SubmissionNote.Anchor.TIMESTAMP, at_seconds="95")

        self.assertEqual(note.at_seconds, 95)
        self.assertEqual(note.timecode, "1:35")

    def test_track_decides_the_anchor_kind(self):
        self.assertEqual(Track.anchor_kind(Track.GRAPHIC),
                         SubmissionNote.Anchor.POINT)
        self.assertEqual(Track.anchor_kind(Track.ANIMATION),
                         SubmissionNote.Anchor.TIMESTAMP)
        self.assertEqual(Track.anchor_kind(Track.SOFTWARE),
                         SubmissionNote.Anchor.NONE)

    def test_software_track_accepts_a_running_link(self):
        assignment = self.make_assignment(classroom=self.class_network,
                                          teaching=self.assignment_network,
                                          track=Track.SOFTWARE)
        version = services.submit_version(
            assignment, self.student_other, upload=zip_upload(),
            link_url="https://example.test/app", user=self.user_other)
        self.assertEqual(version.link_url, "https://example.test/app")
        self.assertEqual(version.original_name, "project.zip")


# ═══════════════════════════════════════════════════════════════════════════
# تیم‌ها
# ═══════════════════════════════════════════════════════════════════════════

@override_settings(MEDIA_ROOT=MEDIA_FOR_TESTS)
class TeamAccessTest(ProjectsFixture):

    def test_non_member_cannot_see_team_files(self):
        """
        ⚠ مهم‌ترین تست تیم: فایل‌های تیم فقط برای عضو فعال.

        بدون این، هر دانش‌آموزی با عوض کردن عدد آدرس به فایل‌های تیم
        دیگری می‌رسید.
        """
        team = self.make_team(students=[self.student_a])
        TeamFile.objects.create(team=team, file="projects/teams/x.zip",
                                original_name="code.zip", size_bytes=10)

        self.assertFalse(services.can_view_team(self.user_b, team))
        self.client.force_login(self.user_b)
        response = self.client.get(reverse("projects:team_detail", args=[team.pk]))
        self.assertEqual(response.status_code, 403)

    def test_member_sees_team_files(self):
        team = self.make_team(students=[self.student_a])
        TeamFile.objects.create(team=team, file="projects/teams/x.zip",
                                original_name="code.zip", size_bytes=10)
        self.assertTrue(services.can_view_team(self.user_a, team))

        self.client.force_login(self.user_a)
        response = self.client.get(reverse("projects:team_detail", args=[team.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "code.zip")

    def test_invited_but_unanswered_member_is_not_yet_a_member(self):
        """دعوت‌شده‌ی بی‌پاسخ هنوز عضو نیست و فایل‌ها را نمی‌بیند."""
        team = self.make_team(students=[self.student_a])
        services.invite_member(team, self.student_b, invited_by=self.student_a)

        self.assertFalse(team.has_member(self.student_b))
        self.assertFalse(services.can_view_team(self.user_b, team))

    def test_accepting_an_invitation_grants_access(self):
        team = self.make_team(students=[self.student_a])
        membership = services.invite_member(team, self.student_b,
                                            invited_by=self.student_a)
        services.respond_invitation(membership, accept=True)

        self.assertTrue(team.has_member(self.student_b))
        self.assertTrue(services.can_view_team(self.user_b, team))

    def test_declining_keeps_the_team_closed(self):
        team = self.make_team(students=[self.student_a])
        membership = services.invite_member(team, self.student_b,
                                            invited_by=self.student_a)
        services.respond_invitation(membership, accept=False)

        self.assertFalse(services.can_view_team(self.user_b, team))
        with self.assertRaises(ValidationError):
            services.respond_invitation(membership, accept=True)

    def test_non_member_cannot_post_to_team_discussion(self):
        team = self.make_team(students=[self.student_a])
        self.client.force_login(self.user_b)
        response = self.client.post(
            reverse("projects:team_post_message", args=[team.pk]),
            {"body": "سلام"})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(team.messages.count(), 0)

    def test_guiding_teacher_can_read_the_team(self):
        team = self.make_team(students=[self.student_a])
        self.assertTrue(services.can_view_team(self.teacher_user, team))


class TeamWorkflowTest(ProjectsFixture):

    def test_creator_becomes_the_leader(self):
        team = services.create_team(name="تیم ب", student=self.student_a,
                                    academic_year=self.year, user=self.user_a)
        self.assertEqual(team.leader, self.student_a)

    def test_only_one_leader_at_a_time(self):
        team = self.make_team(students=[self.student_a, self.student_b])
        second = team.memberships.get(student=self.student_b)
        services.set_leader(team, second)

        self.assertEqual(team.leader, self.student_b)
        self.assertEqual(team.memberships.filter(is_leader=True).count(), 1)

    def test_capacity_is_enforced_on_invitation(self):
        team = self.make_team(students=[self.student_a])
        team.max_members = 1
        team.save(update_fields=["max_members"])
        with self.assertRaises(ValidationError):
            services.invite_member(team, self.student_b,
                                   invited_by=self.student_a)

    def test_classmate_search_is_limited_to_the_classroom(self):
        """
        جست‌وجوی آزاد در روستر مدرسه یعنی هر دانش‌آموز فهرست نام همه را
        بیرون می‌کشد؛ پس دامنه فقط هم‌کلاسی است.
        """
        found = services.searchable_classmates(self.student_a,
                                               academic_year=self.year)
        self.assertIn(self.student_b, found)
        self.assertNotIn(self.student_other, found)
        self.assertNotIn(self.student_a, found)

    def test_task_board_progress(self):
        team = self.make_team(students=[self.student_a])
        TeamTask.objects.create(team=team, title="طراحی صفحه‌ی ورود")
        done = TeamTask.objects.create(team=team, title="نصب پایگاه داده")
        services.move_task(done, TeamTask.State.DONE)

        progress = team.progress()
        self.assertEqual(progress["total"], 2)
        self.assertEqual(progress["done"], 1)
        self.assertEqual(progress["percent"], 50)
        self.assertIsNotNone(TeamTask.objects.get(pk=done.pk).done_at)

    def test_code_revisions_are_append_only(self):
        """تاریخچه‌ی کد فقط افزودنی است — نسخه‌ی قبلی بازنویسی نمی‌شود."""
        team = self.make_team(students=[self.student_a])
        first = services.record_code_revision(
            team, path="src/login.py", content="print(1)",
            message="نسخه‌ی اول", user=self.user_a)
        second = services.record_code_revision(
            team, path="src/login.py", content="print(2)",
            message="اصلاح خطا", user=self.user_a)

        self.assertEqual([first.number, second.number], [1, 2])
        first.refresh_from_db()
        self.assertEqual(first.content, "print(1)")
        self.assertEqual(first.author, self.user_a)
        self.assertEqual(team.revisions.count(), 2)

    def test_topic_needs_teacher_approval(self):
        team = self.make_team(students=[self.student_a])
        self.assertFalse(team.is_approved)
        services.decide_topic(team, user=self.teacher_user, approved=True,
                              note="موضوع خوبی است")
        team.refresh_from_db()
        self.assertTrue(team.is_approved)
        self.assertEqual(team.approved_by, self.teacher_user)

    def test_group_and_individual_scores_are_stored_separately(self):
        """«کار گروه ۱۸ بود و سهم این عضو ۱۴» باید قابل بیان باشد."""
        team = self.make_team(students=[self.student_a, self.student_b])
        members = list(team.memberships.order_by("pk"))
        services.score_team(team, group_score="18",
                            individual={members[0].pk: "14",
                                        members[1].pk: "19"})
        team.refresh_from_db()
        members = list(team.memberships.order_by("pk"))

        self.assertEqual(team.group_score, Decimal("18.00"))
        self.assertEqual(members[0].individual_score, Decimal("14.00"))
        self.assertEqual(members[1].individual_score, Decimal("19.00"))

    def test_contribution_report_counts_activity_only(self):
        team = self.make_team(students=[self.student_a])
        services.record_code_revision(team, path="a.py", content="x",
                                      message="تغییر", user=self.user_a)
        rows = services.contribution_report(team)
        self.assertEqual(rows[0]["revisions"], 1)


# ═══════════════════════════════════════════════════════════════════════════
# کارگاه
# ═══════════════════════════════════════════════════════════════════════════

@override_settings(MEDIA_ROOT=MEDIA_FOR_TESTS)
class WorkshopTest(ProjectsFixture):

    def setUp(self):
        self.workshop = Workshop.objects.create(
            school=self.school, name="کارگاه شبکه ۱",
            major=self.major_network, location="طبقه دوم")
        self.machine = Equipment.objects.create(
            workshop=self.workshop, machine_number="N-12",
            name="سوئیچ سیسکو", category="شبکه")

    def test_overlapping_reservation_is_rejected(self):
        start = timezone.now() + datetime.timedelta(days=1)
        end = start + datetime.timedelta(hours=2)
        services.reserve_equipment(self.machine, student=self.student_other,
                                   start=start, end=end, user=self.user_other)

        with self.assertRaises(ValidationError):
            services.reserve_equipment(
                self.machine, student=self.student_a,
                start=start + datetime.timedelta(minutes=30),
                end=end + datetime.timedelta(hours=1), user=self.user_a)

    def test_hand_out_and_return_update_equipment_status(self):
        start = timezone.now()
        loan = services.reserve_equipment(
            self.machine, student=self.student_other, start=start,
            end=start + datetime.timedelta(hours=3), user=self.user_other)

        services.hand_out_loan(loan, user=self.principal)
        self.machine.refresh_from_db()
        self.assertEqual(self.machine.status, Equipment.Status.LOANED)

        services.return_loan(loan, user=self.principal)
        self.machine.refresh_from_db()
        self.assertEqual(self.machine.status, Equipment.Status.AVAILABLE)
        self.assertEqual(EquipmentLoan.objects.get(pk=loan.pk).status,
                         EquipmentLoan.Status.RETURNED)

    def test_fault_cannot_skip_the_review_step(self):
        """
        گزارشی که بدون مرحله‌ی بررسی بسته شود یعنی کسی نگاهش نکرده.
        چرخه: جدید → در حال بررسی → رفع‌شده.
        """
        fault = services.report_fault(self.machine, user=self.user_other,
                                      description="پورت ۳ چراغ نمی‌دهد",
                                      photo=png_upload("fault.png"))
        self.assertEqual(fault.status, FaultReport.Status.NEW)

        with self.assertRaises(ValidationError):
            services.advance_fault(fault, to_status=FaultReport.Status.RESOLVED,
                                   user=self.principal)

        services.advance_fault(fault, to_status=FaultReport.Status.IN_REVIEW,
                               user=self.principal)
        services.advance_fault(fault, to_status=FaultReport.Status.RESOLVED,
                               user=self.principal, note="پورت عوض شد")

        fault.refresh_from_db()
        self.assertEqual(fault.status, FaultReport.Status.RESOLVED)
        self.assertIsNotNone(fault.resolved_at)

    def test_reported_fault_marks_the_machine_broken_and_resolution_frees_it(self):
        fault = services.report_fault(self.machine, user=self.user_other,
                                      description="روشن نمی‌شود")
        self.machine.refresh_from_db()
        self.assertEqual(self.machine.status, Equipment.Status.BROKEN)

        services.advance_fault(fault, to_status=FaultReport.Status.IN_REVIEW,
                               user=self.principal)
        services.advance_fault(fault, to_status=FaultReport.Status.RESOLVED,
                               user=self.principal)
        self.machine.refresh_from_db()
        self.assertEqual(self.machine.status, Equipment.Status.AVAILABLE)

    def test_machine_with_another_open_fault_stays_broken(self):
        first = services.report_fault(self.machine, user=self.user_other,
                                      description="خرابی یک")
        services.report_fault(self.machine, user=self.user_other,
                              description="خرابی دو")
        services.advance_fault(first, to_status=FaultReport.Status.IN_REVIEW,
                               user=self.principal)
        services.advance_fault(first, to_status=FaultReport.Status.RESOLVED,
                               user=self.principal)

        self.machine.refresh_from_db()
        self.assertEqual(self.machine.status, Equipment.Status.BROKEN)

    def test_per_machine_history_merges_faults_and_loans(self):
        # ترتیب عمدی: رزرو پیش از گزارش خرابی. گزارش خرابی دستگاه را
        # «خراب» می‌کند و دستگاه خراب دیگر رزرو نمی‌پذیرد.
        start = timezone.now()
        services.reserve_equipment(self.machine, student=self.student_other,
                                   start=start,
                                   end=start + datetime.timedelta(hours=1),
                                   user=self.user_other)
        services.report_fault(self.machine, user=self.user_other,
                              description="خرابی")
        history = services.equipment_history(self.machine)
        kinds = {event["kind"] for event in history}
        self.assertEqual(kinds, {"fault", "loan"})

    def test_fault_description_is_required(self):
        with self.assertRaises(ValidationError):
            services.report_fault(self.machine, user=self.user_other,
                                  description="   ")


# ═══════════════════════════════════════════════════════════════════════════
# کارآموزی
# ═══════════════════════════════════════════════════════════════════════════

@override_settings(MEDIA_ROOT=MEDIA_FOR_TESTS)
class InternshipTest(ProjectsFixture):

    def setUp(self):
        self.placement = InternshipPlacement.objects.create(
            school=self.school, name="شرکت داده‌پردازی شرق",
            major=self.major_network, capacity=2,
            supervisor_name="مهندس احمدی")
        self.internship = Internship.objects.create(
            student=self.student_other, placement=self.placement,
            academic_year=self.year, mentor=self.other_teacher,
            start_date=datetime.date(2025, 10, 1),
            end_date=datetime.date(2025, 12, 1),
            required_hours=100, status=Internship.Status.ACTIVE)

    def test_hours_are_summed_from_present_days_only(self):
        services.log_internship_attendance(
            self.internship, date=datetime.date(2025, 10, 2), hours=8,
            status=InternshipAttendance.Status.PRESENT, user=self.principal)
        services.log_internship_attendance(
            self.internship, date=datetime.date(2025, 10, 3), hours=8,
            status=InternshipAttendance.Status.ABSENT, user=self.principal)

        self.assertEqual(self.internship.logged_hours, 8)
        self.assertEqual(self.internship.hours_percent, 8)

    def test_logging_the_same_day_twice_updates_instead_of_duplicating(self):
        """وگرنه ساعت‌ها دوبار شمرده می‌شدند."""
        for hours in (4, 6):
            services.log_internship_attendance(
                self.internship, date=datetime.date(2025, 10, 2), hours=hours,
                status=InternshipAttendance.Status.PRESENT, user=self.principal)

        self.assertEqual(self.internship.attendance.count(), 1)
        self.assertEqual(self.internship.logged_hours, 6)

    def test_reports_are_versioned_not_overwritten(self):
        first = services.submit_internship_report(
            self.internship, body="گزارش هفته‌ی اول", user=self.user_other)
        second = services.submit_internship_report(
            self.internship, body="گزارش اصلاح‌شده", user=self.user_other)

        self.assertEqual([first.number, second.number], [1, 2])
        first.refresh_from_db()
        self.assertEqual(first.body, "گزارش هفته‌ی اول")

    def test_empty_report_is_rejected(self):
        with self.assertRaises(ValidationError):
            services.submit_internship_report(self.internship, body="  ")

    def test_grading_closes_the_internship(self):
        services.grade_internship(self.internship, score="18.5",
                                  user=self.principal, note="گزارش کامل")
        self.internship.refresh_from_db()
        self.assertEqual(self.internship.score, Decimal("18.50"))
        self.assertEqual(self.internship.status, Internship.Status.COMPLETED)

    def test_internship_scope_follows_visible_students(self):
        """هنرآموز فقط کارآموزی دانش‌آموزان کلاس‌های خودش را می‌بیند."""
        visible = services.visible_internships(self.other_teacher_user,
                                               academic_year=self.year)
        self.assertIn(self.internship, visible)

        other = services.visible_internships(self.teacher_user,
                                             academic_year=self.year)
        self.assertNotIn(self.internship, other)


# ═══════════════════════════════════════════════════════════════════════════
# نمونه‌کار
# ═══════════════════════════════════════════════════════════════════════════

@override_settings(MEDIA_ROOT=MEDIA_FOR_TESTS)
class PortfolioTest(ProjectsFixture):

    def test_item_needs_a_file_or_a_link(self):
        with self.assertRaises(ValidationError):
            services.add_portfolio_item(self.student_a, title="کار بدون فایل")

    def test_item_can_reference_its_source_submission(self):
        assignment = self.make_assignment(classroom=self.class_graphic)
        version = services.submit_version(assignment, self.student_a,
                                          upload=png_upload(), user=self.user_a)
        services.grade_submission(version.submission, score="19",
                                  user=self.teacher_user, accept=True)

        candidates = services.portfolio_candidates(self.student_a)
        self.assertIn(version.submission, candidates)

        item = services.add_portfolio_item(
            self.student_a, title="پوستر نمایشگاه", track=Track.GRAPHIC,
            upload=png_upload("final.png"),
            source_submission=version.submission)
        self.assertEqual(item.source_submission, version.submission)
        self.assertEqual(item.original_name, "final.png")

    def test_removing_an_item_deactivates_it_instead_of_deleting(self):
        item = services.add_portfolio_item(
            self.student_a, title="لوگو", upload=png_upload())
        self.client.force_login(self.user_a)
        self.client.post(reverse("projects:portfolio_remove", args=[item.pk]))

        item.refresh_from_db()
        self.assertFalse(item.is_active)
        self.assertTrue(PortfolioItem.objects.filter(pk=item.pk).exists())

    def test_student_cannot_remove_someone_elses_work(self):
        item = services.add_portfolio_item(
            self.student_b, title="کار سارا", upload=png_upload())
        self.client.force_login(self.user_a)
        response = self.client.post(
            reverse("projects:portfolio_remove", args=[item.pk]))

        self.assertEqual(response.status_code, 404)
        item.refresh_from_db()
        self.assertTrue(item.is_active)


# ═══════════════════════════════════════════════════════════════════════════
# آپلود — فایل کاربر داده‌ی غیرقابل‌اعتماد است
# ═══════════════════════════════════════════════════════════════════════════

class UploadValidationTest(SimpleTestCase):

    def test_disallowed_extension_is_rejected(self):
        with self.assertRaises(ValidationError):
            validate_upload(SimpleUploadedFile("shell.php", b"<?php ?>"),
                            "graphic")

    def test_content_must_match_the_extension(self):
        """«shell.php که shell.png نام گرفته» باید رد شود."""
        fake = SimpleUploadedFile("evil.png", b"<?php system($_GET[0]); ?>",
                                  content_type="image/png")
        with self.assertRaises(ValidationError):
            validate_upload(fake, "image")

    def test_client_content_type_is_not_trusted(self):
        """Content-Type کاملاً دست کلاینت است و نباید تصمیم بگیرد."""
        lying = SimpleUploadedFile("note.txt", b"just text",
                                   content_type="image/png")
        with self.assertRaises(ValidationError):
            validate_upload(lying, "image")

    def test_oversized_file_is_rejected(self):
        big = SimpleUploadedFile("big.png", PNG_BYTES, content_type="image/png")
        big.size = 999 * 1024 * 1024
        with self.assertRaises(ValidationError):
            validate_upload(big, "image")

    def test_empty_file_is_rejected(self):
        with self.assertRaises(ValidationError):
            validate_upload(SimpleUploadedFile("empty.png", b""), "image")

    def test_valid_png_passes(self):
        validate_upload(SimpleUploadedFile("ok.png", PNG_BYTES), "image")

    def test_simulator_files_are_allowed_for_the_software_track(self):
        """
        خروجی Packet Tracer باید پذیرفته شود؛ وگرنه دانش‌آموز پسوند را
        دست‌کاری می‌کند که بدترین حالت است.
        """
        validate_upload(SimpleUploadedFile("lab.pkt", b"\x00" * 64), "code")

    def test_path_traversal_in_the_filename_is_neutralised(self):
        """نام کلاینت می‌تواند «../../» باشد؛ نباید به مسیر برسد."""
        self.assertEqual(extension_of("../../etc/passwd.png"), ".png")
        cleaned = clean_original_name("../../etc/passwd.png")
        self.assertNotIn("/", cleaned)
        self.assertNotIn("..", cleaned)

    def test_stored_name_is_random_not_the_client_name(self):
        name = storage_name("پروژه نهایی.zip")
        self.assertTrue(name.endswith(".zip"))
        self.assertNotIn("پروژه", name)
        self.assertNotEqual(name, storage_name("پروژه نهایی.zip"))


# ═══════════════════════════════════════════════════════════════════════════
# تشخیص مسیر تحویل از روی رشته
# ═══════════════════════════════════════════════════════════════════════════

@override_settings(MEDIA_ROOT=MEDIA_FOR_TESTS)
class PageSmokeTest(ProjectsFixture):
    """
    هر صفحه دست‌کم یک‌بار رندر شود.

    این تست‌ها منطق را نمی‌سنجند؛ کاری که می‌کنند گرفتن خطاهای بی‌صدای
    قالب است: فیلتر جا‌افتاده، نام آدرسِ غلط یا متغیری که ویو نفرستاده.
    هیچ‌کدام خطای زمان توسعه تولید نمی‌کنند و تا وقتی کسی صفحه را باز
    نکند معلوم نمی‌شوند.
    """

    def setUp(self):
        self.assignment = self.make_assignment(classroom=self.class_graphic)
        self.version = services.submit_version(
            self.assignment, self.student_a, upload=png_upload(),
            user=self.user_a)
        self.team = self.make_team(students=[self.student_a, self.student_b])
        services.record_code_revision(self.team, path="a.py", content="x=1",
                                      message="شروع", user=self.user_a)
        self.workshop = Workshop.objects.create(
            school=self.school, name="سایت گرافیک", major=self.major_graphic)
        self.machine = Equipment.objects.create(
            workshop=self.workshop, machine_number="G-01",
            name="تبلت طراحی", category="گرافیک")
        self.placement = InternshipPlacement.objects.create(
            school=self.school, name="استودیو نقش", capacity=1)
        self.internship = Internship.objects.create(
            student=self.student_a, placement=self.placement,
            academic_year=self.year,
            start_date=datetime.date(2025, 10, 1),
            end_date=datetime.date(2025, 11, 1),
            status=Internship.Status.ACTIVE)
        services.add_portfolio_item(self.student_a, title="لوگو",
                                    upload=png_upload())

    def _assert_renders(self, user, name, *args):
        self.client.force_login(user)
        response = self.client.get(reverse(name, args=args))
        self.assertEqual(response.status_code, 200, f"{name} → {response.status_code}")

    def test_staff_pages_render(self):
        for name, args in [
            ("projects:assignment_list", ()),
            ("projects:assignment_create", ()),
            ("projects:assignment_detail", (self.assignment.pk,)),
            ("projects:assignment_edit", (self.assignment.pk,)),
            ("projects:submission_review", (self.version.submission_id,)),
            ("projects:team_list", ()),
            ("projects:team_review", (self.team.pk,)),
            ("projects:team_score", (self.team.pk,)),
            ("projects:student_portfolio", (self.student_a.pk,)),
        ]:
            with self.subTest(page=name):
                self._assert_renders(self.teacher_user, name, *args)

    def test_workshop_and_internship_pages_render(self):
        for name, args in [
            ("projects:workshop_list", ()),
            ("projects:workshop_create", ()),
            ("projects:equipment_list", ()),
            ("projects:equipment_create", ()),
            ("projects:equipment_detail", (self.machine.pk,)),
            ("projects:fault_create", (self.machine.pk,)),
            ("projects:fault_list", ()),
            ("projects:internship_list", ()),
            ("projects:internship_create", ()),
            ("projects:placement_create", ()),
            ("projects:internship_detail", (self.internship.pk,)),
        ]:
            with self.subTest(page=name):
                self._assert_renders(self.principal, name, *args)

    def test_student_pages_render(self):
        for name, args in [
            ("projects:my_assignments", ()),
            ("projects:submit", (self.assignment.pk,)),
            ("projects:my_teams", ()),
            ("projects:team_create", ()),
            ("projects:team_detail", (self.team.pk,)),
            ("projects:team_invite", (self.team.pk,)),
            ("projects:team_code_revision", (self.team.pk, 1)),
            ("projects:my_internship", ()),
            ("projects:my_portfolio", ()),
        ]:
            with self.subTest(page=name):
                self._assert_renders(self.user_a, name, *args)


class TrackDetectionTest(TestCase):

    def test_major_name_maps_to_a_track(self):
        """
        مدل Major فیلدی ندارد که مسیر را صریح بگوید (گرافیک و انیمیشن هر
        دو cluster=art)، پس تشخیص از روی نام است و فقط **پیشنهاد**.
        """
        cases = {
            "شبکه و نرم‌افزار": Track.SOFTWARE,
            "گرافیک": Track.GRAPHIC,
            "انیمیشن": Track.ANIMATION,
            "حسابداری": Track.GENERAL,
        }
        for index, (name, expected) in enumerate(cases.items()):
            major = Major.objects.create(name=name, slug=f"m{index}")
            self.assertEqual(services.track_for_major(major), expected, name)

    def test_arabic_spelling_still_matches(self):
        """داده‌ی واقعی مدرسه «گرافيك» با ی/ك عربی هم دارد."""
        major = Major.objects.create(name="گرافيك", slug="arabic-graphic")
        self.assertEqual(services.track_for_major(major), Track.GRAPHIC)

    def test_missing_major_falls_back_to_general(self):
        self.assertEqual(services.track_for_major(None), Track.GENERAL)
