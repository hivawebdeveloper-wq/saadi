"""
تست‌های هسته‌ی آموزشی: برنامه، حضور و غیاب، تقویم و مرخصی.

مهم‌ترین تست این فایل test_attendance_sends_no_notification است. خواسته‌ی
صریح مدرسه «حضور و غیاب بدون هیچ اعلان و پیامک» است و این یک تصمیم
طراحی است، نه یک تنظیم — پس باید در کد محافظت شود تا کسی در فازهای
بعدی سهواً سیگنال اطلاع‌رسانی به آن وصل نکند.
"""

from __future__ import annotations

import datetime

import jdatetime
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.academics.models import (
    AttendanceRecord,
    AttendanceSession,
    CalendarEvent,
    LeaveRequest,
    Period,
    ScheduleEntry,
    Weekday,
    is_school_closed,
    weekday_of,
)
from apps.academics.services import (
    apply_schedule,
    attendance_summary,
    day_schedule,
    eligible_assignments,
    ensure_session,
    week_grid,
)
from apps.accounts.models import Student, StudentEnrollment, User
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


def next_weekday(target: int, *, before=None) -> datetime.date:
    """
    آخرین تاریخِ گذشته که روز هفته‌اش target است.

    گذشته و نه آینده، چون ثبت حضور و غیاب برای تاریخ آینده مجاز نیست.
    """
    d = before or timezone.localdate()
    for _ in range(14):
        if weekday_of(d) == target:
            return d
        d -= datetime.timedelta(days=1)
    raise AssertionError("تاریخ مناسب پیدا نشد")


class AcademicsFixture(TestCase):
    """یک کلاس با دو دانش‌آموز، یک معلم و یک خانه‌ی برنامه."""

    @classmethod
    def setUpTestData(cls):
        cls.province = Province.objects.create(name="خراسان رضوی", code="09")
        cls.year = AcademicYear.objects.create(
            label="۱۴۰۴-۱۴۰۵", start_date="2025-09-23",
            end_date="2026-06-21", is_current=True,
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

        cls.period1 = Period.objects.create(
            school=cls.school, academic_year=cls.year, order=1,
            start_time=datetime.time(7, 30), end_time=datetime.time(8, 15),
        )
        cls.period2 = Period.objects.create(
            school=cls.school, academic_year=cls.year, order=2,
            start_time=datetime.time(8, 20), end_time=datetime.time(9, 5),
        )
        cls.breaktime = Period.objects.create(
            school=cls.school, academic_year=cls.year, order=3,
            start_time=datetime.time(9, 5), end_time=datetime.time(9, 20),
            is_break=True, title="زنگ تفریح",
        )

        cls.teacher_user = User.objects.create_user(
            username="t1", password="pw-test-12345",
            role=User.Role.TEACHER, school=cls.school,
            first_name="مرجان", last_name="شرفی",
        )
        cls.teacher = Teacher.objects.create(
            school=cls.school, first_name="مرجان", last_name="شرفی",
            primary_role=StaffRole.ACADEMIC_TEACHER, user=cls.teacher_user,
        )
        cls.course = Course.objects.create(name="ریاضی", kind=CourseKind.GENERAL)
        cls.assignment = TeachingAssignment.objects.create(
            school=cls.school, academic_year=cls.year, teacher=cls.teacher,
            course=cls.course, grade=cls.grade, major=cls.major,
            classroom=cls.classroom,
        )

        cls.entry = ScheduleEntry.objects.create(
            school=cls.school, academic_year=cls.year, classroom=cls.classroom,
            weekday=Weekday.SATURDAY, period=cls.period1,
            assignment=cls.assignment,
        )

        cls.amin = cls._student(1, "امین", "رضایی")
        cls.sara = cls._student(2, "سارا", "کریمی")

        cls.principal = User.objects.create_user(
            username="modir", password="pw-test-12345",
            role=User.Role.PRINCIPAL, school=cls.school,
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


# ═══════════════════════════════════════════════════════════════════════════
# روز هفته
# ═══════════════════════════════════════════════════════════════════════════

class WeekdayTest(TestCase):
    """قرارداد شنبه = ۰ باید دقیقاً با jdatetime بخواند."""

    def test_saturday_is_zero(self):
        # ۱۴۰۴/۰۷/۰۵ معادل ۲۰۲۵-۰۹-۲۷ و شنبه است
        d = jdatetime.date(1404, 7, 5).togregorian()
        self.assertEqual(weekday_of(d), Weekday.SATURDAY)
        self.assertEqual(Weekday(weekday_of(d)).label, "شنبه")

    def test_friday_is_six(self):
        d = jdatetime.date(1404, 7, 11).togregorian()
        self.assertEqual(weekday_of(d), Weekday.FRIDAY)

    def test_all_seven_days_map_uniquely(self):
        start = jdatetime.date(1404, 7, 5).togregorian()
        seen = {weekday_of(start + datetime.timedelta(days=i)) for i in range(7)}
        self.assertEqual(seen, set(range(7)))


# ═══════════════════════════════════════════════════════════════════════════
# برنامه‌ی هفتگی
# ═══════════════════════════════════════════════════════════════════════════

class ScheduleTest(AcademicsFixture):

    def test_class_cannot_be_double_booked(self):
        """یک کلاس در یک زنگ فقط یک درس دارد."""
        from django.db import IntegrityError, transaction

        other = Course.objects.create(name="فیزیک", kind=CourseKind.GENERAL)
        other_assignment = TeachingAssignment.objects.create(
            school=self.school, academic_year=self.year, teacher=self.teacher,
            course=other, grade=self.grade, major=self.major,
            classroom=self.classroom,
        )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ScheduleEntry.objects.create(
                    school=self.school, academic_year=self.year,
                    classroom=self.classroom, weekday=Weekday.SATURDAY,
                    period=self.period1, assignment=other_assignment,
                )

    def test_teacher_cannot_be_in_two_places(self):
        """
        تداخل معلم در دیتابیس constraint نمی‌شود چون معلم از مسیر
        assignment می‌آید؛ پس clean باید بگیردش.
        """
        other_class = Classroom.objects.create(
            school=self.school, academic_year=self.year, grade=self.grade,
            major=self.major, label="دهم گرافیک ۲",
        )
        other_assignment = TeachingAssignment.objects.create(
            school=self.school, academic_year=self.year, teacher=self.teacher,
            course=self.course, grade=self.grade, major=self.major,
            classroom=other_class,
        )
        entry = ScheduleEntry(
            school=self.school, academic_year=self.year, classroom=other_class,
            weekday=Weekday.SATURDAY, period=self.period1,
            assignment=other_assignment,
        )
        with self.assertRaises(ValidationError) as ctx:
            entry.full_clean()
        self.assertIn("assignment", ctx.exception.error_dict)

    def test_no_lesson_in_break_period(self):
        entry = ScheduleEntry(
            school=self.school, academic_year=self.year, classroom=self.classroom,
            weekday=Weekday.SUNDAY, period=self.breaktime,
            assignment=self.assignment,
        )
        with self.assertRaises(ValidationError) as ctx:
            entry.full_clean()
        self.assertIn("period", ctx.exception.error_dict)

    def test_week_grid_excludes_breaks(self):
        grid = week_grid(classroom=self.classroom, academic_year=self.year)
        orders = [row["period"].order for row in grid["rows"]]
        self.assertIn(1, orders)
        self.assertNotIn(3, orders, "زنگ تفریح نباید در جدول درسی بیاید.")

    def test_week_grid_places_entry_on_right_day(self):
        grid = week_grid(classroom=self.classroom, academic_year=self.year)
        row = next(r for r in grid["rows"] if r["period"].pk == self.period1.pk)
        # هر خانه روزِ خودش را همراه دارد؛ ستون اول = شنبه
        self.assertEqual(row["cells"][0]["day"], Weekday.SATURDAY)
        self.assertIsNotNone(row["cells"][0]["entry"])
        self.assertIsNone(row["cells"][1]["entry"],
                          "یک‌شنبه نباید درسی داشته باشد.")


# ═══════════════════════════════════════════════════════════════════════════
# تقویم
# ═══════════════════════════════════════════════════════════════════════════

class CalendarTest(AcademicsFixture):

    def test_friday_is_always_closed(self):
        friday = next_weekday(Weekday.FRIDAY)
        self.assertIsNotNone(is_school_closed(self.school, self.year, friday))

    def test_registered_holiday_closes_school(self):
        saturday = next_weekday(Weekday.SATURDAY)
        CalendarEvent.objects.create(
            school=self.school, academic_year=self.year,
            kind=CalendarEvent.Kind.HOLIDAY, title="تعطیل رسمی",
            start_date=saturday, end_date=saturday,
        )
        self.assertIsNotNone(is_school_closed(self.school, self.year, saturday))

    def test_non_holiday_event_does_not_close_school(self):
        """جلسه‌ی اولیا مدرسه را تعطیل نمی‌کند."""
        saturday = next_weekday(Weekday.SATURDAY)
        CalendarEvent.objects.create(
            school=self.school, academic_year=self.year,
            kind=CalendarEvent.Kind.PARENT_MEETING, title="جلسه‌ی اولیا",
            start_date=saturday, end_date=saturday,
        )
        self.assertIsNone(is_school_closed(self.school, self.year, saturday))

    def test_day_schedule_is_empty_when_closed(self):
        saturday = next_weekday(Weekday.SATURDAY)
        CalendarEvent.objects.create(
            school=self.school, academic_year=self.year,
            kind=CalendarEvent.Kind.HOLIDAY, title="برف",
            start_date=saturday, end_date=saturday,
        )
        day = day_schedule(date=saturday, classroom=self.classroom,
                           academic_year=self.year)
        self.assertTrue(day.is_closed)
        self.assertEqual(day.entries, [])


# ═══════════════════════════════════════════════════════════════════════════
# حضور و غیاب
# ═══════════════════════════════════════════════════════════════════════════

class AttendanceTest(AcademicsFixture):

    def setUp(self):
        self.saturday = next_weekday(Weekday.SATURDAY)

    def test_session_defaults_everyone_present(self):
        """
        پیش‌فرض «حاضر» است تا معلم فقط استثناها را عوض کند — در کلاس
        ۳۶ نفره این تفاوتِ بین چند ثانیه و چند دقیقه است.
        """
        session, created = ensure_session(self.entry, self.saturday)
        self.assertTrue(created)
        self.assertEqual(session.records.count(), 2)
        self.assertTrue(all(r.status == AttendanceRecord.Status.PRESENT
                            for r in session.records.all()))

    def test_session_is_idempotent(self):
        ensure_session(self.entry, self.saturday)
        session, created = ensure_session(self.entry, self.saturday)
        self.assertFalse(created)
        self.assertEqual(session.records.count(), 2)

    def test_date_must_match_entry_weekday(self):
        sunday = next_weekday(Weekday.SUNDAY)
        session = AttendanceSession(entry=self.entry, date=sunday)
        with self.assertRaises(ValidationError) as ctx:
            session.full_clean()
        self.assertIn("date", ctx.exception.error_dict)

    def test_future_date_is_rejected(self):
        future = timezone.localdate() + datetime.timedelta(days=7)
        while weekday_of(future) != Weekday.SATURDAY:
            future += datetime.timedelta(days=1)
        session = AttendanceSession(entry=self.entry, date=future)
        with self.assertRaises(ValidationError):
            session.full_clean()

    def test_cancelled_session_is_not_counted(self):
        """
        غیبت معلم نباید به پای دانش‌آموز نوشته شود.
        """
        session, _ = ensure_session(self.entry, self.saturday)
        session.records.update(status=AttendanceRecord.Status.ABSENT)

        summary = attendance_summary(self.amin, academic_year=self.year)
        self.assertEqual(summary.absent, 1)

        session.is_cancelled = True
        session.save(update_fields=["is_cancelled"])

        summary = attendance_summary(self.amin, academic_year=self.year)
        self.assertEqual(summary.total, 0,
                         "جلسه‌ی تشکیل‌نشده نباید شمرده شود.")

    def test_summary_counts_late_as_attended(self):
        session, _ = ensure_session(self.entry, self.saturday)
        session.records.filter(student=self.amin).update(
            status=AttendanceRecord.Status.LATE)
        summary = attendance_summary(self.amin, academic_year=self.year)
        self.assertEqual(summary.attendance_percent, 100,
                         "تأخیر یعنی حاضر شده، نه غایب.")

    def test_summary_without_data_returns_none_percent(self):
        summary = attendance_summary(self.amin, academic_year=self.year)
        self.assertFalse(summary.has_data)
        self.assertIsNone(summary.attendance_percent)


class NoNotificationTest(AcademicsFixture):
    """
    ⚠ قاعده‌ی سخت: حضور و غیاب هیچ اعلانی تولید نمی‌کند.

    خواسته‌ی صریح مدرسه. دلیلش این است که پیامکِ خودکارِ غیبت، رابطه‌ی
    خانواده و دانش‌آموز را بدون حضور مدرسه تحت فشار می‌گذارد و معمولاً
    پیش از آنکه مدرسه علت غیبت را بداند فرستاده می‌شود.
    """

    def test_attendance_models_have_no_signal_receivers(self):
        """
        هیچ سیگنالی نباید به مدل‌های حضور و غیاب وصل باشد.

        این تست جلوی فازهای بعدی را می‌گیرد: اگر کسی سیستم اطلاع‌رسانی
        بسازد و سهواً به post_save این مدل‌ها وصلش کند، اینجا می‌شکند.
        """
        from django.db.models.signals import (
            post_delete, post_save, pre_delete, pre_save,
        )

        for model in (AttendanceRecord, AttendanceSession):
            for signal in (pre_save, post_save, pre_delete, post_delete):
                receivers = signal._live_receivers(model)
                # جنگو بسته به نسخه، tuple یا list برمی‌گرداند
                found = receivers[0] if isinstance(receivers, tuple) else receivers
                self.assertFalse(
                    list(found),
                    f"به {model.__name__} سیگنال {signal} وصل شده است. "
                    "حضور و غیاب باید بی‌صدا بماند.",
                )

    def test_academics_app_does_not_import_notification_tools(self):
        """
        اپ academics نباید ابزار پیامک یا ایمیل وارد کند.

        بررسی متنی است و نه رفتاری، چون هنوز سیستم اطلاع‌رسانی ساخته
        نشده؛ هدف این است که وقتی ساخته شد، کسی اینجا صدایش نزند.
        """
        import pathlib

        from django.conf import settings

        banned = ("send_mail", "EmailMessage", "send_sms", "notify")
        root = pathlib.Path(settings.BASE_DIR) / "apps" / "academics"
        offenders = []
        for path in root.rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            # کامنت‌ها مجازند؛ فقط کد بررسی می‌شود
            code = "\n".join(
                line for line in text.splitlines()
                if not line.strip().startswith("#")
            )
            for word in banned:
                if word in code:
                    offenders.append(f"{path.name}: {word}")
        self.assertFalse(offenders, f"ابزار اطلاع‌رسانی در academics: {offenders}")


# ═══════════════════════════════════════════════════════════════════════════
# دسترسی ویوها
# ═══════════════════════════════════════════════════════════════════════════

class AttendanceAccessTest(AcademicsFixture):

    def setUp(self):
        self.saturday = next_weekday(Weekday.SATURDAY)

    def test_teacher_can_take_own_attendance(self):
        self.client.force_login(self.teacher_user)
        url = reverse("academics:take_attendance", args=[self.entry.pk])
        response = self.client.get(f"{url}?date={self.saturday.isoformat()}")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "امین")

    def test_other_teacher_cannot_take_attendance(self):
        """
        معلمِ دیگری نباید بتواند برای کلاس این معلم ثبت کند.

        بدون این بررسی، هر کسی که دسترسی بخش attendance دارد می‌توانست
        برای هر کلاسی ثبت کند.
        """
        other_user = User.objects.create_user(
            username="t2", password="pw-test-12345",
            role=User.Role.TEACHER, school=self.school,
        )
        Teacher.objects.create(
            school=self.school, first_name="لاله", last_name="عرفانیان",
            primary_role=StaffRole.ACADEMIC_TEACHER, user=other_user,
        )
        self.client.force_login(other_user)
        url = reverse("academics:take_attendance", args=[self.entry.pk])
        response = self.client.get(f"{url}?date={self.saturday.isoformat()}")
        self.assertEqual(response.status_code, 403)

    def test_student_cannot_take_attendance(self):
        student_user = User.objects.create_user(
            username="s1", password="pw-test-12345",
            role=User.Role.STUDENT, school=self.school,
        )
        self.amin.user = student_user
        self.amin.save(update_fields=["user"])

        self.client.force_login(student_user)
        url = reverse("academics:take_attendance", args=[self.entry.pk])
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_posting_attendance_saves_statuses(self):
        self.client.force_login(self.teacher_user)
        session, _ = ensure_session(self.entry, self.saturday)
        record = session.records.get(student=self.amin)

        url = reverse("academics:take_attendance", args=[self.entry.pk])
        response = self.client.post(url, {
            "date": self.saturday.isoformat(),
            f"status_{record.pk}": AttendanceRecord.Status.ABSENT,
            f"note_{record.pk}": "بدون اطلاع",
        })
        self.assertEqual(response.status_code, 302)

        record.refresh_from_db()
        self.assertEqual(record.status, AttendanceRecord.Status.ABSENT)
        self.assertEqual(record.note, "بدون اطلاع")

    def test_late_minutes_cleared_when_status_not_late(self):
        """
        دقیقه‌ی تأخیر فقط وقتی معنا دارد که وضعیت «تأخیر» باشد؛ وگرنه
        داده‌ی متناقض می‌ماند و گزارش را خراب می‌کند.
        """
        self.client.force_login(self.teacher_user)
        session, _ = ensure_session(self.entry, self.saturday)
        record = session.records.get(student=self.amin)

        url = reverse("academics:take_attendance", args=[self.entry.pk])
        self.client.post(url, {
            "date": self.saturday.isoformat(),
            f"status_{record.pk}": AttendanceRecord.Status.PRESENT,
            f"late_{record.pk}": "20",
        })
        record.refresh_from_db()
        self.assertEqual(record.minutes_late, 0)


# ═══════════════════════════════════════════════════════════════════════════
# مرخصی
# ═══════════════════════════════════════════════════════════════════════════

class LeaveRequestTest(AcademicsFixture):

    def _leave(self):
        today = timezone.localdate()
        return LeaveRequest.objects.create(
            student=self.amin, academic_year=self.year,
            start_date=today, end_date=today + datetime.timedelta(days=2),
            reason="بیماری",
        )

    def test_days_counts_both_ends(self):
        self.assertEqual(self._leave().days, 3)

    def test_end_before_start_is_rejected(self):
        today = timezone.localdate()
        leave = LeaveRequest(
            student=self.amin, academic_year=self.year,
            start_date=today, end_date=today - datetime.timedelta(days=1),
            reason="x",
        )
        with self.assertRaises(ValidationError):
            leave.full_clean()

    def test_decide_records_who_and_when(self):
        leave = self._leave()
        leave.decide(self.principal, approved=True, note="تأیید شد")
        leave.refresh_from_db()
        self.assertEqual(leave.status, LeaveRequest.Status.APPROVED)
        self.assertEqual(leave.decided_by, self.principal)
        self.assertIsNotNone(leave.decided_at)

    def test_approval_does_not_rewrite_past_attendance(self):
        """
        ⚠ تأیید مرخصی نباید غیبت‌های ثبت‌شده را خودکار «موجه» کند.

        عمدی است: مرخصی ممکن است بعد از ثبت حضور و غیاب تأیید شود و
        بازنویسی خودکارِ رکوردهای گذشته سابقه را مخدوش می‌کند.
        """
        saturday = next_weekday(Weekday.SATURDAY)
        session, _ = ensure_session(self.entry, saturday)
        session.records.filter(student=self.amin).update(
            status=AttendanceRecord.Status.ABSENT)

        leave = LeaveRequest.objects.create(
            student=self.amin, academic_year=self.year,
            start_date=saturday, end_date=saturday, reason="بیماری",
        )
        leave.decide(self.principal, approved=True)

        record = session.records.get(student=self.amin)
        self.assertEqual(record.status, AttendanceRecord.Status.ABSENT)

    def test_decide_requires_permission(self):
        leave = self._leave()
        student_user = User.objects.create_user(
            username="s9", password="pw-test-12345",
            role=User.Role.STUDENT, school=self.school,
        )
        self.client.force_login(student_user)
        response = self.client.post(
            reverse("academics:leave_decide", args=[leave.pk]),
            {"decision": "approve"},
        )
        self.assertEqual(response.status_code, 403)
        leave.refresh_from_db()
        self.assertEqual(leave.status, LeaveRequest.Status.PENDING)


# ═══════════════════════════════════════════════════════════════════════════
# چیدن برنامه‌ی هفتگی
# ═══════════════════════════════════════════════════════════════════════════

class ScheduleEditTest(AcademicsFixture):
    """
    ⚠ برنامه نیمه‌ذخیره نمی‌شود.

    اگر نیمی از جدول ثبت شود، معاون نمی‌داند چه چیزی را دوباره بچیند و
    بررسی تداخل معلم هم فقط نیمی از برنامه را دیده است.
    """

    def test_eligible_assignments_include_general_courses(self):
        """
        ⚠ تخصیصی که پایه یا رشته‌اش خالی است یعنی «همه‌ی پایه‌ها» —
        نه «هیچ‌کدام». همین را یک‌بار در seed_schedule اشتباه گرفتیم و
        معلمان دروس عمومی هیچ زنگی نگرفتند.
        """
        general = TeachingAssignment.objects.create(
            school=self.school, academic_year=self.year,
            teacher=self.teacher, course=self.course,
            grade=None, major=None)

        rows = eligible_assignments(self.classroom, self.year)
        self.assertIn(general, rows)

    def test_apply_schedule_fills_the_grid(self):
        count = apply_schedule(
            classroom=self.classroom, academic_year=self.year,
            slots={(0, self.period2.pk): self.assignment.pk})

        self.assertEqual(count, 1)
        # خانه‌ی فیکسچر کنار رفته و فقط چیدمان تازه مانده
        entry = ScheduleEntry.objects.get()
        self.assertEqual(entry.weekday, 0)
        self.assertEqual(entry.period, self.period2)
        self.assertEqual(entry.assignment, self.assignment)

    def test_apply_schedule_replaces_the_previous_plan(self):
        """چیدن دوباره باید جای برنامه‌ی قبلی بنشیند، نه کنارش."""
        apply_schedule(classroom=self.classroom, academic_year=self.year,
                       slots={(0, self.period2.pk): self.assignment.pk})
        apply_schedule(classroom=self.classroom, academic_year=self.year,
                       slots={(1, self.period2.pk): self.assignment.pk})

        self.assertEqual(ScheduleEntry.objects.count(), 1)
        self.assertEqual(ScheduleEntry.objects.get().weekday, 1)

    def test_teacher_clash_rejects_the_whole_plan(self):
        other_class = Classroom.objects.create(
            school=self.school, academic_year=self.year, grade=self.grade,
            major=self.major, label="کلاس دوم")
        ScheduleEntry.objects.create(
            school=self.school, academic_year=self.year,
            classroom=other_class, weekday=0, period=self.period2,
            assignment=self.assignment)

        with self.assertRaises(ValidationError):
            apply_schedule(classroom=self.classroom, academic_year=self.year,
                           slots={(0, self.period2.pk): self.assignment.pk})

        # برنامه‌ی کلاس دیگر دست‌نخورده مانده و تغییری روی
        # کلاس ما هم ثبت نشده: تراکنش کامل برگشته.
        self.assertTrue(ScheduleEntry.objects.filter(
            classroom=other_class).exists())
        self.assertTrue(ScheduleEntry.objects.filter(
            classroom=self.classroom, period=self.period1).exists())

    def test_assignment_outside_the_class_is_rejected(self):
        """⚠ شناسه‌ی تخصیص از فرم می‌آید و حدس‌زدنی است."""
        other_school = School.objects.create(
            name="هنرستان دیگر", code="2002",
            province=self.province, city="مشهد")
        other_teacher = Teacher.objects.create(
            school=other_school, first_name="رضا", last_name="کریمی",
            primary_role=StaffRole.ACADEMIC_TEACHER)
        foreign = TeachingAssignment.objects.create(
            school=other_school, academic_year=self.year,
            teacher=other_teacher, course=self.course)

        with self.assertRaises(ValidationError):
            apply_schedule(classroom=self.classroom, academic_year=self.year,
                           slots={(0, self.period2.pk): foreign.pk})
        self.assertFalse(ScheduleEntry.objects.filter(
            assignment=foreign).exists())

    def test_editor_page_opens_for_staff(self):
        self.client.force_login(self.principal)
        response = self.client.get(
            reverse("academics:schedule_edit", args=[self.classroom.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "academics/schedule_edit.html")

    def test_teacher_cannot_rearrange_the_timetable(self):
        """چیدن برنامه کار معاون آموزشی است، نه معلم."""
        self.client.force_login(self.teacher_user)
        response = self.client.get(
            reverse("academics:schedule_edit", args=[self.classroom.pk]))
        self.assertEqual(response.status_code, 403)

    def test_posting_the_form_saves_the_grid(self):
        self.client.force_login(self.principal)
        response = self.client.post(
            reverse("academics:schedule_edit", args=[self.classroom.pk]),
            {f"slot_0_{self.period2.pk}": str(self.assignment.pk)})

        self.assertRedirects(response, reverse(
            "academics:classroom_schedule", args=[self.classroom.pk]))
        entry = ScheduleEntry.objects.get(classroom=self.classroom)
        self.assertEqual(entry.period, self.period2)
