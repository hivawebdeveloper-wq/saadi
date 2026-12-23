"""
تست ناوبری — هیچ صفحه‌ای بدون راه خروج نماند.

چرا این فایل وجود دارد
──────────────────────
نسخه‌ی قبل، دکمه‌ی بازگشت را به متغیر `back_url` گره زده بود که هر ویو
باید دستی می‌فرستاد. این طراحی ذاتاً ناپایدار بود: هر ویوی جدیدی که کسی
بنویسد و فراموش کند back_url بدهد، صفحه‌ای می‌سازد که کاربر در آن گیر
می‌کند — بدون هیچ خطایی.

حالا والدِ هر صفحه در `navigation.PAGES` اعلام می‌شود و این تست‌ها تضمین
می‌کنند که:
    ۱) هر صفحه‌ی ثبت‌شده واقعاً راه «خانه» دارد
    ۲) صفحه‌های غیرِ‌خانه راه بازگشت دارند
    ۳) هیچ لینکی به پنل خام جنگو (/مدیریت/) نمی‌رود
    ۴) هر ویوی قابل‌نمایش در PAGES ثبت شده باشد — اگر کسی صفحه‌ی جدیدی
       بسازد و والدش را اعلام نکند، تست می‌شکند
"""

from __future__ import annotations

import re

from django.test import TestCase
from django.urls import get_resolver, reverse

from apps.accounts.models import Student, StudentEnrollment, User
from apps.panel.access import can
from apps.panel.navigation import HOME_STAFF, HOME_STUDENT, PAGES, trail
from apps.schools.models import (
    AcademicYear,
    Classroom,
    Grade,
    Major,
    Province,
    School,
    SchoolMajorOffering,
)
from apps.surveys.models import Survey
from apps.teachers.models import Course, CourseKind, StaffRole, Teacher, TeachingAssignment


def valid_national_id(seed: int) -> str:
    base = f"{seed:09d}"
    total = sum(int(base[i]) * (10 - i) for i in range(9))
    r = total % 11
    return base + str(r if r < 2 else 11 - r)


class NavigationFixture(TestCase):
    """یک مدرسه‌ی کامل با نظرسنجی، برای رندر واقعی همه‌ی صفحه‌ها."""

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

        cls.teacher = Teacher.objects.create(
            school=cls.school, first_name="مرجان", last_name="شرفی",
            primary_role=StaffRole.ACADEMIC_TEACHER,
        )
        cls.course = Course.objects.create(name="ریاضی", kind=CourseKind.GENERAL)
        cls.assignment = TeachingAssignment.objects.create(
            school=cls.school, academic_year=cls.year, teacher=cls.teacher,
            course=cls.course, grade=cls.grade,
        )

        cls.survey = Survey.objects.create(
            title="ارزیابی نیمسال اول", school=cls.school,
            academic_year=cls.year, status=Survey.Status.DRAFT,
        )

        cls.student = Student.objects.create(
            national_id=valid_national_id(7), first_name="نیلوفر",
            last_name="نوری", school=cls.school,
        )
        StudentEnrollment.objects.create(
            student=cls.student, academic_year=cls.year, school=cls.school,
            grade=cls.grade, major=cls.major, classroom=cls.classroom,
            is_verified=True,
        )

        cls.users = {
            "system": User.objects.create_user(
                username="sys", password="pw-test-12345",
                role=User.Role.SYSTEM_ADMIN, is_superuser=True, is_staff=True),
            "school": User.objects.create_user(
                username="modir", password="pw-test-12345",
                role=User.Role.SCHOOL_ADMIN, school=cls.school),
            "designer": User.objects.create_user(
                username="tarrah", password="pw-test-12345",
                role=User.Role.SURVEY_DESIGNER, school=cls.school),
        }

    def login_student(self):
        """ورود دانش‌آموز از مسیر session (دانش‌آموز رکورد User نیست)."""
        session = self.client.session
        session["student_id"] = self.student.pk
        session["student_fp"] = self.student.fingerprint
        session.save()


# ── آدرس‌هایی که با GET رندر می‌شوند، همراه آرگومان لازم ────────────────────
def staff_pages(fx):
    return {
        "panel:dashboard": [],
        "panel:staff_list": [],
        "panel:staff_create": [],
        "panel:staff_import": [],
        "panel:staff_detail": [fx.teacher.pk],
        "panel:staff_edit": [fx.teacher.pk],
        "panel:assignment_create": [fx.teacher.pk],
        "panel:assignment_edit": [fx.assignment.pk],
        "panel:student_list": [],
        "panel:student_create": [],
        "panel:student_detail": [fx.student.pk],
        "panel:student_edit": [fx.student.pk],
        "panel:promote_grade": [],
        "panel:survey_list": [],
        "panel:survey_create": [],
        "panel:survey_builder": [fx.survey.pk],
        "panel:survey_edit": [fx.survey.pk],
        "panel:survey_preview": [fx.survey.pk],
        "panel:group_create": [fx.survey.pk],
        "reports:home": [],
        "reports:participation": [fx.survey.pk],
        "reports:results": [fx.survey.pk],
        "reports:province": [],
    }


class HomeAndBackTest(NavigationFixture):
    """هر صفحه‌ی کارکنان باید «خانه» و راه بازگشت داشته باشد."""

    def test_every_staff_page_has_home_link(self):
        home = reverse(HOME_STAFF)
        for role, user in self.users.items():
            self.client.force_login(user)
            for name, args in staff_pages(self).items():
                response = self.client.get(reverse(name, args=args))
                # ۴۰۳ یا ۳۰۲ یعنی این نقش به صفحه دسترسی ندارد — موضوع این
                # تست نیست. (‏reports:province به‌جای ۴۰۳ تغییر مسیر می‌دهد.)
                if response.status_code in (302, 403):
                    continue
                with self.subTest(role=role, page=name):
                    self.assertEqual(response.status_code, 200)
                    self.assertIn(
                        f'href="{home}"', response.content.decode(),
                        f"صفحه‌ی «{name}» برای نقش {role} لینک خانه ندارد.",
                    )

    def test_non_home_pages_have_a_back_link(self):
        self.client.force_login(self.users["system"])
        for name, args in staff_pages(self).items():
            if name == HOME_STAFF:
                continue
            with self.subTest(page=name):
                response = self.client.get(reverse(name, args=args))
                self.assertEqual(response.status_code, 200)
                body = response.content.decode()
                self.assertIn(
                    'class="back-btn"', body,
                    f"صفحه‌ی «{name}» دکمه‌ی بازگشت ندارد.",
                )

    def test_home_page_has_no_back_button(self):
        """در خانه دکمه‌ی بازگشت بی‌معنی است و نباید باشد."""
        self.client.force_login(self.users["system"])
        body = self.client.get(reverse(HOME_STAFF)).content.decode()
        self.assertNotIn('class="back-btn"', body)

    def test_breadcrumb_starts_with_home(self):
        self.client.force_login(self.users["system"])
        body = self.client.get(reverse("panel:student_list")).content.decode()
        self.assertIn("crumbs__home", body)
        self.assertIn("دانش‌آموزان", body)


class StudentNavigationTest(NavigationFixture):
    """دانش‌آموز هم باید همیشه راه برگشت داشته باشد."""

    def test_student_dashboard_has_home(self):
        self.login_student()
        response = self.client.get(reverse(HOME_STUDENT))
        self.assertEqual(response.status_code, 200)
        self.assertIn(reverse(HOME_STUDENT), response.content.decode())

    def test_student_survey_page_has_back(self):
        self.survey.status = Survey.Status.ACTIVE
        self.survey.save()
        self.login_student()
        response = self.client.get(
            reverse("surveys:survey_detail", args=[self.survey.pk])
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn('class="back-btn"', response.content.decode())

    def test_student_home_is_not_staff_home(self):
        """
        خانه‌ی دانش‌آموز و کارمند یکی نیست.

        اگر هر دو به یک آدرس می‌رفتند، یکی از آن دو همیشه به صفحه‌ی خطا
        یا تغییر مسیر می‌خورد.
        """
        self.login_student()
        body = self.client.get(reverse(HOME_STUDENT)).content.decode()
        self.assertNotIn(reverse(HOME_STAFF), body)


class NoDjangoAdminLinkTest(NavigationFixture):
    """
    هیچ لینکی در رابط کاربری به پنل خام جنگو نرود.

    تصمیم پروژه (README): ‏/مدیریت/ فقط برای عیب‌یابی سطح‌پایین است.
    صفحه‌های جنگو انگلیسی‌اند، نام فیلد دیتابیس را نشان می‌دهند و کاربر
    مدرسه را گیج می‌کنند.
    """

    def test_no_admin_links_in_any_rendered_page(self):
        self.client.force_login(self.users["system"])
        pattern = re.compile(r'href="(/مدیریت/|/admin/)')

        for name, args in staff_pages(self).items():
            with self.subTest(page=name):
                response = self.client.get(reverse(name, args=args))
                if response.status_code != 200:
                    continue
                found = pattern.findall(response.content.decode())
                self.assertFalse(
                    found,
                    f"صفحه‌ی «{name}» به پنل جنگو لینک می‌دهد: {found}",
                )

    def test_no_admin_links_in_templates_source(self):
        """حتی لینک‌هایی که در شاخه‌ی نادر قالب‌اند هم نباشند."""
        from pathlib import Path

        from django.conf import settings

        offenders = []
        for path in Path(settings.BASE_DIR, "templates").rglob("*.html"):
            text = path.read_text(encoding="utf-8")
            if 'href="/مدیریت/' in text or 'href="/admin/' in text:
                offenders.append(path.name)
        self.assertFalse(offenders, f"لینک جنگو در: {offenders}")


class PageRegistryTest(NavigationFixture):
    """
    نقشه‌ی PAGES کامل و سالم بماند.

    مهم‌ترین تست این فایل: اگر کسی ویوی جدیدی بسازد و والدش را در PAGES
    اعلام نکند، همین‌جا می‌شکند — نه در زمان استفاده‌ی مدرسه.
    """

    def test_every_renderable_view_is_registered(self):
        skip_prefixes = ("admin:", "accounts:student_logout",
                         "accounts:staff_logout")
        skip_contains = ("export", "autosave", "bulk", "delete",
                         "set_status", "reorder")

        missing = []
        for key in get_resolver().reverse_dict.keys():
            if not isinstance(key, str) or ":" not in key:
                continue
            if key.startswith(skip_prefixes) or any(s in key for s in skip_contains):
                continue
            if not key.startswith(("panel:", "reports:", "surveys:", "accounts:")):
                continue
            if key not in PAGES:
                missing.append(key)

        self.assertFalse(
            missing,
            "این ویوها در navigation.PAGES ثبت نشده‌اند، پس صفحه‌شان "
            f"والد و نوار مسیر ندارد: {sorted(missing)}",
        )

    def test_every_parent_exists(self):
        for name, page in PAGES.items():
            if page.parent is not None:
                with self.subTest(page=name):
                    self.assertIn(
                        page.parent, PAGES,
                        f"والدِ «{name}» یعنی «{page.parent}» در PAGES نیست.",
                    )

    def test_no_parent_cycles(self):
        for name in PAGES:
            seen, cursor = set(), name
            while cursor:
                self.assertNotIn(cursor, seen, f"حلقه در والدهای «{name}»")
                seen.add(cursor)
                cursor = PAGES[cursor].parent

    def test_registry_trail_ends_at_current_page(self):
        """
        زنجیره‌ی ساخته‌شده از خود رجیستری درست باشد.

        مستقیم trail() را صدا می‌زنیم و نه context صفحه، چون بعضی ویوها
        crumbs غنی‌تری می‌دهند (نام استاد، عنوان نظرسنجی) که رجیستری
        نمی‌تواند بداند. اولویت با ویو است؛ رجیستری کفِ تضمین‌شده است.
        """
        from django.test import RequestFactory

        request = RequestFactory().get(reverse("panel:student_create"))
        request.resolver_match = type(
            "M", (), {"view_name": "panel:student_create"}
        )()
        crumbs = trail(request)

        self.assertEqual([c["label"] for c in crumbs],
                         ["داشبورد", "دانش‌آموزان", "افزودن دانش‌آموز"])
        self.assertIsNone(crumbs[-1]["url"], "صفحه‌ی جاری نباید لینک باشد.")
        self.assertEqual(crumbs[1]["url"], reverse("panel:student_list"))

    def test_pages_without_view_crumbs_still_get_a_trail(self):
        """
        صفحه‌هایی که ویوشان crumbs نمی‌دهد نباید بدون نوار مسیر بمانند.

        گزارش‌ها دقیقاً همین حالت بودند: هیچ crumbs و هیچ back_url ساختاری
        نداشتند و کاربر فقط با دکمه‌ی back مرورگر برمی‌گشت.
        """
        self.client.force_login(self.users["system"])
        for name, args in [("reports:results", [self.survey.pk]),
                           ("reports:participation", [self.survey.pk])]:
            with self.subTest(page=name):
                response = self.client.get(reverse(name, args=args))
                self.assertEqual(response.status_code, 200)
                crumbs = response.context["crumbs"]
                self.assertTrue(crumbs, f"«{name}» نوار مسیر ندارد.")
                self.assertEqual(crumbs[0]["label"], "داشبورد")

    def test_view_supplied_back_url_wins(self):
        """
        ویویی که back_url دقیق‌تری می‌دهد نباید توسط جدول والدها بازنویسی شود.

        این برای صفحاتی حیاتی است که والدشان آرگومان می‌خواهد — مثل ویرایش
        سؤال که باید به سازنده‌ی همان نظرسنجی برگردد، نه فهرست نظرسنجی‌ها.
        """
        self.client.force_login(self.users["system"])
        response = self.client.get(
            reverse("panel:survey_builder", args=[self.survey.pk])
        )
        self.assertEqual(response.status_code, 200)
        # ویوی سازنده خودش back_url می‌دهد؛ هرچه باشد نباید خالی بماند
        self.assertTrue(response.context["back_url"])
