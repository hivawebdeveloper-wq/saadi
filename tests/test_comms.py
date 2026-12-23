"""
تست‌های ارتباطات و کلاس آنلاین.

دو قاعده‌ی سخت که این فایل محافظت می‌کند:

  ۱. حضور و غیاب — حضوری یا آنلاین — هیچ اعلانی تولید نمی‌کند.
  ۲. دانش‌آموز با دانش‌آموز گفت‌وگوی خصوصی نمی‌سازد.

هر دو خواسته‌ی صریح مدرسه‌اند و اگر در فازهای بعدی کسی سهواً
نقضشان کند، باید تست بشکند — نه اینکه در بهره‌برداری کشف شود.
"""

from __future__ import annotations

import datetime

from django.core.exceptions import PermissionDenied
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
from apps.comms.models import (
    Announcement,
    Audience,
    ClassChannel,
    ConsentForm,
    ConsentResponse,
    Notification,
    NotificationKind,
    OnlineAttendance,
    OnlineSession,
    Thread,
)
from apps.comms.services import (
    can_start_thread,
    join_online_session,
    leave_online_session,
    notify,
    post_message,
    publish_announcement,
    start_thread,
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
from apps.teachers.models import StaffRole, Teacher


def valid_national_id(seed: int) -> str:
    base = f"{seed:09d}"
    total = sum(int(base[i]) * (10 - i) for i in range(9))
    r = total % 11
    return base + str(r if r < 2 else 11 - r)


class CommsFixture(TestCase):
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

        cls.amin, cls.amin_user = cls._student(1, "امین", "رضایی")
        cls.sara, cls.sara_user = cls._student(2, "سارا", "کریمی")

        cls.teacher_user = User.objects.create_user(
            username="t1", password="pw-test-12345",
            role=User.Role.TEACHER, school=cls.school,
            first_name="مرجان", last_name="شرفی")
        Teacher.objects.create(
            school=cls.school, first_name="مرجان", last_name="شرفی",
            primary_role=StaffRole.ACADEMIC_TEACHER, user=cls.teacher_user)

        cls.principal = User.objects.create_user(
            username="modir", password="pw-test-12345",
            role=User.Role.PRINCIPAL, school=cls.school)

        cls.guardian_user = User.objects.create_user(
            username="vali", password="pw-test-12345",
            role=User.Role.GUARDIAN, mobile="09120000000")
        cls.guardian = Guardian.objects.create(
            user=cls.guardian_user, national_id=valid_national_id(500),
            first_name="پدر", last_name="رضایی", mobile="09120000000")
        GuardianLink.objects.create(
            guardian=cls.guardian, student=cls.amin,
            is_verified=True, is_primary=True)

    @classmethod
    def _student(cls, seed, first, last):
        user = User.objects.create_user(
            username=f"s{seed}", password="pw-test-12345",
            role=User.Role.STUDENT, school=cls.school,
            first_name=first, last_name=last)
        student = Student.objects.create(
            national_id=valid_national_id(seed), first_name=first,
            last_name=last, school=cls.school, user=user)
        StudentEnrollment.objects.create(
            student=student, academic_year=cls.year, school=cls.school,
            grade=cls.grade, major=cls.major, classroom=cls.classroom,
            is_verified=True)
        return student, user


# ═══════════════════════════════════════════════════════════════════════════
# قاعده‌ی سخت: حضور و غیاب بی‌صدا
# ═══════════════════════════════════════════════════════════════════════════

class NoAttendanceNotificationTest(CommsFixture):
    """
    ⚠ مهم‌ترین تست این فایل.

    خواسته‌ی صریح مدرسه: «حضور در کلاس آنلاین خودکار ثبت شود، بدون
    ارسال اعلان» و «حضور و غیاب بدون هیچ اعلان یا پیامک».
    """

    def _session(self):
        now = timezone.now()
        return OnlineSession.objects.create(
            school=self.school, classroom=self.classroom,
            title="ریاضی — جلسه‌ی ۱",
            join_url="https://meet.example.org/abc",
            starts_at=now - datetime.timedelta(minutes=5),
            ends_at=now + datetime.timedelta(minutes=55))

    def test_online_attendance_sends_no_notification(self):
        session = self._session()
        before = Notification.objects.count()

        join_online_session(session, self.amin)
        leave_online_session(session, self.amin)

        self.assertEqual(Notification.objects.count(), before,
                         "ثبت حضور آنلاین نباید اعلان بسازد.")

    def test_attendance_is_not_an_allowed_notification_kind(self):
        """
        فهرست NotificationKind عمداً بسته است و حضور و غیاب در آن نیست.

        اگر کسی بعداً نوعی برای حضور و غیاب اضافه کند، این تست می‌شکند
        و تصمیم باید آگاهانه گرفته شود.
        """
        values = set(NotificationKind.values)
        for banned in ("attendance", "absence", "present", "late"):
            self.assertNotIn(banned, values,
                             f"نوع اعلان «{banned}» نباید وجود داشته باشد.")

    def test_academics_attendance_creates_no_notification(self):
        """حضور و غیاب کلاس حضوری هم همین‌طور."""
        from apps.academics.models import Period, ScheduleEntry, Weekday
        from apps.academics.services import ensure_session
        from apps.teachers.models import Course, CourseKind, TeachingAssignment

        period = Period.objects.create(
            school=self.school, academic_year=self.year, order=1,
            start_time=datetime.time(8, 0), end_time=datetime.time(8, 45))
        course = Course.objects.create(name="ریاضی", kind=CourseKind.GENERAL)
        teacher = self.teacher_user.teacher_profile
        assignment = TeachingAssignment.objects.create(
            school=self.school, academic_year=self.year, teacher=teacher,
            course=course, grade=self.grade, major=self.major,
            classroom=self.classroom)

        date = timezone.localdate()
        from apps.academics.models import weekday_of
        entry = ScheduleEntry.objects.create(
            school=self.school, academic_year=self.year,
            classroom=self.classroom, weekday=weekday_of(date),
            period=period, assignment=assignment)

        before = Notification.objects.count()
        ensure_session(entry, date)
        self.assertEqual(Notification.objects.count(), before)

    def test_online_attendance_records_duration(self):
        session = self._session()
        join_online_session(session, self.amin)
        attendance = leave_online_session(session, self.amin)
        self.assertIsNotNone(attendance.left_at)
        self.assertGreaterEqual(attendance.total_minutes, 0)

    def test_joining_twice_does_not_duplicate(self):
        session = self._session()
        join_online_session(session, self.amin)
        join_online_session(session, self.amin)
        self.assertEqual(
            OnlineAttendance.objects.filter(session=session).count(), 1)


# ═══════════════════════════════════════════════════════════════════════════
# قاعده‌ی سخت: پیام‌رسان شبکه‌ی اجتماعی نیست
# ═══════════════════════════════════════════════════════════════════════════

class MessagingBoundaryTest(CommsFixture):

    def test_student_cannot_message_another_student(self):
        """
        ⚠ پیام‌رسان مدرسه ابزار ارتباط با کادر است، نه شبکه‌ی اجتماعی.

        نظارت بر گفت‌وگوی خصوصی دانش‌آموزان با هم نه عملی است نه
        وظیفه‌ی مدرسه؛ فراهم کردن بسترش یعنی پذیرفتن مسئولیتی که مدرسه
        نمی‌تواند ادا کند.
        """
        ok, reason = can_start_thread(self.amin_user, [self.sara_user])
        self.assertFalse(ok)
        self.assertIn("کادر مدرسه", reason)

        with self.assertRaises(PermissionDenied):
            start_thread(self.amin_user, subject="سلام",
                         recipients=[self.sara_user], body="چطوری؟")

    def test_student_can_message_staff(self):
        ok, _ = can_start_thread(self.amin_user, [self.teacher_user])
        self.assertTrue(ok)
        thread = start_thread(self.amin_user, subject="سؤال درسی",
                              recipients=[self.teacher_user], body="سلام")
        self.assertEqual(thread.messages.count(), 1)

    def test_guardian_cannot_message_another_guardian(self):
        other_guardian_user = User.objects.create_user(
            username="vali2", password="pw-test-12345",
            role=User.Role.GUARDIAN)
        ok, _ = can_start_thread(self.guardian_user, [other_guardian_user])
        self.assertFalse(ok)

    def test_staff_can_message_anyone(self):
        ok, _ = can_start_thread(self.teacher_user,
                                 [self.amin_user, self.guardian_user])
        self.assertTrue(ok)

    def test_outsider_cannot_post_to_thread(self):
        thread = start_thread(self.teacher_user, subject="جلسه",
                              recipients=[self.guardian_user], body="سلام")
        with self.assertRaises(PermissionDenied):
            post_message(thread, self.amin_user, "من هم هستم")

    def test_message_notifies_other_participants_only(self):
        thread = start_thread(self.teacher_user, subject="جلسه",
                              recipients=[self.guardian_user], body="سلام")
        # فرستنده نباید اعلان پیام خودش را بگیرد
        self.assertFalse(
            Notification.objects.filter(
                user=self.teacher_user, kind=NotificationKind.MESSAGE).exists())
        self.assertTrue(
            Notification.objects.filter(
                user=self.guardian_user, kind=NotificationKind.MESSAGE).exists())


# ═══════════════════════════════════════════════════════════════════════════
# اطلاعیه
# ═══════════════════════════════════════════════════════════════════════════

@override_settings(SMS_BACKEND="apps.comms.channels.LoggingSmsBackend")
class AnnouncementTest(CommsFixture):

    def _announcement(self, **kwargs):
        defaults = dict(school=self.school, title="تعطیلی فردا",
                        body="به اطلاع می‌رساند…", audience=Audience.ALL)
        defaults.update(kwargs)
        return Announcement.objects.create(**defaults)

    def test_publishing_creates_notifications(self):
        announcement = self._announcement()
        count = publish_announcement(announcement)
        self.assertGreater(count, 0)
        self.assertTrue(Notification.objects.filter(
            kind=NotificationKind.ANNOUNCEMENT).exists())

    def test_only_important_announcement_sends_sms(self):
        """
        ⚠ اگر هر خبر کوچکی پیامک شود، خانواده‌ها اعلان‌ها را خاموش
        می‌کنند و آن وقت اطلاعیه‌ی واقعاً مهم هم دیده نمی‌شود.
        """
        normal = self._announcement(is_important=False)
        publish_announcement(normal)
        self.assertFalse(
            Notification.objects.filter(
                channel=Notification.Channel.SMS).exists())

        important = self._announcement(title="تغییر ساعت امتحان",
                                       is_important=True)
        publish_announcement(important)
        self.assertTrue(
            Notification.objects.filter(
                channel=Notification.Channel.SMS).exists())

    def test_audience_targeting_excludes_others(self):
        """اطلاعیه‌ی مخصوص اولیا نباید به دانش‌آموز برسد."""
        announcement = self._announcement(audience=Audience.GUARDIANS)
        publish_announcement(announcement)

        self.assertTrue(Notification.objects.filter(
            user=self.guardian_user).exists())
        self.assertFalse(Notification.objects.filter(
            user=self.amin_user).exists())

    def test_unpublished_announcement_is_not_visible(self):
        self._announcement(is_published=False)
        visible = Announcement.objects.for_user(self.amin_user)
        self.assertEqual(visible.count(), 0)

    def test_expired_announcement_is_not_visible(self):
        past = timezone.now() - datetime.timedelta(days=2)
        self._announcement(
            is_published=True,
            publish_at=past,
            expires_at=timezone.now() - datetime.timedelta(days=1))
        self.assertEqual(Announcement.objects.for_user(self.amin_user).count(), 0)

    def test_invalid_notification_kind_is_rejected(self):
        result = notify(self.amin_user, kind="attendance_absence",
                        title="غیبت")
        self.assertIsNone(result, "نوع اعلان خارج از فهرست نباید ساخته شود.")


# ═══════════════════════════════════════════════════════════════════════════
# کلاس آنلاین و رضایت‌نامه
# ═══════════════════════════════════════════════════════════════════════════

class OnlineSessionTest(CommsFixture):

    def test_link_is_not_joinable_long_before_start(self):
        """
        زودتر از ۱۰ دقیقه قبل، لینک فعال نیست — وگرنه دانش‌آموز وسط
        کلاس قبلی وارد می‌شود.
        """
        future = timezone.now() + datetime.timedelta(hours=3)
        session = OnlineSession.objects.create(
            school=self.school, classroom=self.classroom, title="جلسه",
            join_url="https://meet.example.org/x",
            starts_at=future, ends_at=future + datetime.timedelta(hours=1))
        self.assertFalse(session.is_joinable)

    def test_cancelled_session_is_never_joinable(self):
        now = timezone.now()
        session = OnlineSession.objects.create(
            school=self.school, classroom=self.classroom, title="جلسه",
            join_url="https://meet.example.org/x",
            starts_at=now, ends_at=now + datetime.timedelta(hours=1),
            status=OnlineSession.Status.CANCELLED)
        self.assertFalse(session.is_joinable)

    def test_student_of_other_class_cannot_join(self):
        other_class = Classroom.objects.create(
            school=self.school, academic_year=self.year, grade=self.grade,
            major=self.major, label="دهم گرافیک ۲")
        now = timezone.now()
        session = OnlineSession.objects.create(
            school=self.school, classroom=other_class, title="جلسه",
            join_url="https://meet.example.org/x",
            starts_at=now, ends_at=now + datetime.timedelta(hours=1))

        self.client.force_login(self.amin_user)
        response = self.client.post(
            reverse("comms:session_join", args=[session.pk]))
        self.assertEqual(response.status_code, 403)


class ConsentTest(CommsFixture):

    def test_only_guardian_can_sign(self):
        """
        ⚠ رضایت‌نامه‌ای که دانش‌آموز از طرف ولی‌اش بزند هیچ ارزش حقوقی
        ندارد و بدتر از نداشتنش است، چون مدرسه را به اشتباه مطمئن می‌کند.
        """
        form = ConsentForm.objects.create(
            school=self.school, title="اردوی علمی", body="…")

        self.client.force_login(self.amin_user)
        response = self.client.post(
            reverse("comms:consent_sign", args=[form.pk]),
            {"student": self.amin.pk, "decision": "agree"})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(ConsentResponse.objects.count(), 0)

    def test_guardian_can_sign_for_own_child(self):
        form = ConsentForm.objects.create(
            school=self.school, title="اردوی علمی", body="…")

        self.client.force_login(self.guardian_user)
        self.client.post(reverse("comms:consent_sign", args=[form.pk]),
                         {"student": self.amin.pk, "decision": "agree"})
        response = ConsentResponse.objects.get()
        self.assertTrue(response.agreed)
        self.assertEqual(response.guardian, self.guardian)

    def test_guardian_cannot_sign_for_unverified_child(self):
        GuardianLink.objects.create(
            guardian=self.guardian, student=self.sara, is_verified=False)
        form = ConsentForm.objects.create(
            school=self.school, title="اردو", body="…")

        self.client.force_login(self.guardian_user)
        response = self.client.post(
            reverse("comms:consent_sign", args=[form.pk]),
            {"student": self.sara.pk, "decision": "agree"})
        self.assertEqual(response.status_code, 404)


class ClassChannelTest(CommsFixture):

    def test_student_sees_only_own_class_channel(self):
        """
        ⚠ لینک گروه خصوصی یک کلاس نباید در دسترس کل مدرسه باشد.
        """
        other_class = Classroom.objects.create(
            school=self.school, academic_year=self.year, grade=self.grade,
            major=self.major, label="دهم گرافیک ۲")
        ClassChannel.objects.create(
            classroom=self.classroom, title="گروه کلاس ما",
            url="https://eitaa.com/ours")
        ClassChannel.objects.create(
            classroom=other_class, title="گروه کلاس دیگر",
            url="https://eitaa.com/theirs")

        self.client.force_login(self.amin_user)
        body = self.client.get(reverse("comms:my_channels")).content.decode()
        self.assertIn("گروه کلاس ما", body)
        self.assertNotIn("گروه کلاس دیگر", body)


class ThreadPageTest(CommsFixture):
    """
    صفحه‌ی گفت‌وگو.

    ⚠ تست رگرسیون یک اشتباه واقعی: ویو متغیر پیام‌ها را «messages»
    می‌نامید — همان نامی که context processor پیام‌های فلشِ جنگو استفاده
    می‌کند. نتیجه این بود که base.html تک‌تک پیام‌های گفت‌وگو را بالای
    صفحه هم به‌شکل هشدار چاپ می‌کرد و پیام خطای واقعی هرگز دیده نمی‌شد.
    """

    def test_conversation_is_not_printed_as_flash_alerts(self):
        thread = start_thread(self.teacher_user, subject="جلسه",
                              recipients=[self.guardian_user],
                              body="متن-یکتای-پیام")
        self.client.force_login(self.guardian_user)
        body = self.client.get(
            reverse("comms:thread_detail", args=[thread.pk])).content.decode()

        self.assertIn("متن-یکتای-پیام", body)
        # متن پیام باید فقط یک‌بار بیاید: در حباب گفت‌وگو، نه در نوار هشدار
        self.assertEqual(body.count("متن-یکتای-پیام"), 1)
        self.assertNotIn('<div class="messages"', body)
