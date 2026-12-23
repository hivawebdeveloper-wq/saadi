"""
تست تفکیک دسترسی پنل مخاطبان.

این فایل مهم‌ترین تضمین امنیتی فاز A است. در سامانه‌ای که نمره، پرونده‌ی
انضباطی و اطلاعات مالی دانش‌آموزان را نگه می‌دارد، نشت داده بین کاربران
هیچ خطایی تولید نمی‌کند و فقط با تست عمدی پیدا می‌شود.

سه قاعده‌ای که اینجا اثبات می‌شوند:

  ۱. دانش‌آموز فقط پرونده‌ی خودش را می‌بیند.
  ۲. ولی فقط فرزندانی را می‌بیند که مدرسه پیوندشان را **تأیید کرده**.
  ۳. معلم فقط دانش‌آموزان کلاس‌های خودش را می‌بیند، نه کل مدرسه.
"""

from __future__ import annotations

import datetime

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.panel.navigation import nav_for
from apps.surveys.models import Survey

from apps.accounts.models import (
    Guardian,
    GuardianLink,
    Student,
    StudentEnrollment,
    User,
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


class PortalFixture(TestCase):
    """یک هنرستان با دو کلاس، دو دانش‌آموز، یک ولی و یک معلم."""

    def make_open_survey(self, **overrides):
        """یک نظرسنجی باز برای همین مدرسه و سال."""
        data = {
            "title": "ارزشیابی نیمسال اول",
            "school": self.school, "academic_year": self.year,
            "status": Survey.Status.ACTIVE,
        }
        data.update(overrides)
        return Survey.objects.create(**data)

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
        cls.graphic = Major.objects.create(name="گرافیک", slug="گرافیک",
                                           cluster=Major.Cluster.ART)
        cls.network = Major.objects.create(name="شبکه و نرم‌افزار", slug="شبکه",
                                           cluster=Major.Cluster.COMPUTER)
        for major in (cls.graphic, cls.network):
            SchoolMajorOffering.objects.create(
                school=cls.school, academic_year=cls.year,
                grade=cls.grade, major=major,
            )

        cls.class_graphic = Classroom.objects.create(
            school=cls.school, academic_year=cls.year, grade=cls.grade,
            major=cls.graphic, label="دهم گرافیک ۱",
        )
        cls.class_network = Classroom.objects.create(
            school=cls.school, academic_year=cls.year, grade=cls.grade,
            major=cls.network, label="دهم شبکه ۱",
        )

        # ── دانش‌آموزان ─────────────────────────────────────────────────────
        cls.amin, cls.amin_user = cls._student(
            1, "امین", "گرافیکی", cls.class_graphic, cls.graphic)
        cls.sara, cls.sara_user = cls._student(
            2, "سارا", "شبکه‌ای", cls.class_network, cls.network)

        # ── ولی: فقط امین تأییدشده، سارا تأییدنشده ─────────────────────────
        cls.guardian_user = User.objects.create_user(
            username="guardian1", password="pw-test-12345",
            role=User.Role.GUARDIAN, first_name="پدر", last_name="امین",
        )
        cls.guardian = Guardian.objects.create(
            user=cls.guardian_user, national_id=valid_national_id(900),
            first_name="پدر", last_name="امین", mobile="09120000000",
        )
        GuardianLink.objects.create(
            guardian=cls.guardian, student=cls.amin,
            relation=GuardianLink.Relation.FATHER,
            is_verified=True, is_primary=True,
        )
        # پیوند تأییدنشده — نباید هیچ داده‌ای بدهد
        GuardianLink.objects.create(
            guardian=cls.guardian, student=cls.sara,
            relation=GuardianLink.Relation.OTHER, is_verified=False,
        )

        # ── معلم: فقط کلاس گرافیک ──────────────────────────────────────────
        cls.teacher_user = User.objects.create_user(
            username="teacher1", password="pw-test-12345",
            role=User.Role.TEACHER, school=cls.school,
            first_name="مرجان", last_name="شرفی",
        )
        cls.teacher = Teacher.objects.create(
            school=cls.school, first_name="مرجان", last_name="شرفی",
            primary_role=StaffRole.ACADEMIC_TEACHER, user=cls.teacher_user,
        )
        cls.course = Course.objects.create(name="ریاضی", kind=CourseKind.GENERAL)
        TeachingAssignment.objects.create(
            school=cls.school, academic_year=cls.year, teacher=cls.teacher,
            course=cls.course, grade=cls.grade, major=cls.graphic,
            classroom=cls.class_graphic,
        )

        # ── کادر مدرسه ─────────────────────────────────────────────────────
        cls.principal = User.objects.create_user(
            username="principal", password="pw-test-12345",
            role=User.Role.PRINCIPAL, school=cls.school,
        )

    @classmethod
    def _student(cls, seed, first, last, classroom, major):
        user = User.objects.create_user(
            username=f"s{seed}", password="pw-test-12345",
            role=User.Role.STUDENT, school=cls.school,
            first_name=first, last_name=last,
        )
        student = Student.objects.create(
            national_id=valid_national_id(seed), first_name=first,
            last_name=last, school=cls.school, user=user,
        )
        StudentEnrollment.objects.create(
            student=student, academic_year=cls.year, school=cls.school,
            grade=cls.grade, major=major, classroom=classroom,
            is_verified=True,
        )
        return student, user


# ═══════════════════════════════════════════════════════════════════════════
# visible_students — قلب تفکیک دسترسی
# ═══════════════════════════════════════════════════════════════════════════

class VisibleStudentsTest(PortalFixture):

    def test_student_sees_only_self(self):
        visible = set(self.amin_user.visible_students().values_list("pk", flat=True))
        self.assertEqual(visible, {self.amin.pk})

    def test_guardian_sees_only_verified_children(self):
        """
        ⚠ تست امنیتی اصلی ولی.

        پدرِ امین یک پیوند تأییدنشده با سارا هم دارد. اگر فیلتر
        is_verified کار نکند، پرونده‌ی سارا برایش باز می‌شود.
        """
        visible = set(self.guardian_user.visible_students().values_list("pk", flat=True))
        self.assertEqual(visible, {self.amin.pk})
        self.assertNotIn(self.sara.pk, visible)

    def test_guardian_sees_child_after_school_verifies(self):
        GuardianLink.objects.filter(
            guardian=self.guardian, student=self.sara
        ).update(is_verified=True)
        visible = set(self.guardian_user.visible_students().values_list("pk", flat=True))
        self.assertEqual(visible, {self.amin.pk, self.sara.pk})

    def test_teacher_sees_only_own_classroom(self):
        """معلمِ کلاس گرافیک نباید دانش‌آموز کلاس شبکه را ببیند."""
        visible = set(self.teacher_user.visible_students().values_list("pk", flat=True))
        self.assertIn(self.amin.pk, visible)
        self.assertNotIn(self.sara.pk, visible)

    def test_teacher_sees_students_of_assignment_without_classroom(self):
        """
        تخصیصِ بدون کلاس هم باید دانش‌آموز برگرداند.

        اشکال واقعی: در هنرستان سعدی بیشتر تخصیص‌ها در سطح «پایه + رشته»
        ثبت شده‌اند و کلاسشان خالی است (درس عمومی برای همه‌ی کلاس‌های آن
        پایه). نسخه‌ی اول فقط روی classroom فیلتر می‌کرد و همه‌ی معلم‌ها
        «۰ دانش‌آموز» می‌دیدند.
        """
        course = Course.objects.create(name="ادبیات", kind=CourseKind.GENERAL)
        teacher2_user = User.objects.create_user(
            username="teacher2", password="pw-test-12345",
            role=User.Role.TEACHER, school=self.school,
        )
        teacher2 = Teacher.objects.create(
            school=self.school, first_name="لاله", last_name="عرفانیان",
            primary_role=StaffRole.ACADEMIC_TEACHER, user=teacher2_user,
        )
        # پایه دارد، رشته و کلاس ندارد → همه‌ی دانش‌آموزان آن پایه
        TeachingAssignment.objects.create(
            school=self.school, academic_year=self.year, teacher=teacher2,
            course=course, grade=self.grade, major=None, classroom=None,
        )

        visible = set(teacher2_user.visible_students().values_list("pk", flat=True))
        self.assertEqual(visible, {self.amin.pk, self.sara.pk})

    def test_teacher_does_not_see_other_years(self):
        """
        معلمِ امسال نباید سابقه‌ی سال‌های قبل را ببیند.

        بدون قید سال تحصیلی، فیلترِ «پایه دهم» دانش‌آموزی را که پارسال
        دهم بوده هم برمی‌گرداند.
        """
        last_year = AcademicYear.objects.create(
            label="۱۴۰۳-۱۴۰۴", start_date="2024-09-22", end_date="2025-06-21",
        )
        outsider = Student.objects.create(
            national_id=valid_national_id(55), first_name="رها",
            last_name="پارسالی", school=self.school,
        )
        SchoolMajorOffering.objects.get_or_create(
            school=self.school, academic_year=last_year,
            grade=self.grade, major=self.graphic,
        )
        StudentEnrollment.objects.create(
            student=outsider, academic_year=last_year, school=self.school,
            grade=self.grade, major=self.graphic, classroom=None,
        )

        visible = set(self.teacher_user.visible_students().values_list("pk", flat=True))
        self.assertNotIn(outsider.pk, visible)

    def test_principal_sees_whole_school(self):
        visible = set(self.principal.visible_students().values_list("pk", flat=True))
        self.assertEqual(visible, {self.amin.pk, self.sara.pk})

    def test_user_without_profile_sees_nobody(self):
        """
        حسابی با نقش دانش‌آموز که به پرونده‌ای وصل نیست نباید همه را ببیند.

        حالت شکست امن: اگر این متد به‌جای none() مقدار پیش‌فرض برمی‌گرداند،
        یک حساب ناقص کل مدرسه را می‌دید.
        """
        orphan = User.objects.create_user(
            username="orphan", password="pw-test-12345",
            role=User.Role.STUDENT, school=self.school,
        )
        self.assertEqual(orphan.visible_students().count(), 0)


# ═══════════════════════════════════════════════════════════════════════════
# صفحه‌های پنل
# ═══════════════════════════════════════════════════════════════════════════

class PortalPageTest(PortalFixture):

    def test_student_home_renders(self):
        self.client.force_login(self.amin_user)
        response = self.client.get(reverse("portal:student_home"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "امین")

    def test_guardian_home_hides_unverified_child(self):
        self.client.force_login(self.guardian_user)
        body = self.client.get(reverse("portal:guardian_home")).content.decode()
        self.assertIn("امین", body)
        self.assertNotIn("شبکه‌ای", body)

    def test_guardian_cannot_open_unverified_child_by_url(self):
        """
        دست‌کاری آدرس باید ۴۰۴ بدهد، نه نمایش پرونده.

        ۴۰۴ و نه ۴۰۳ انتخاب شده تا حتی *وجود* آن دانش‌آموز هم فاش نشود.
        """
        self.client.force_login(self.guardian_user)
        response = self.client.get(
            reverse("portal:guardian_child", args=[self.sara.pk])
        )
        self.assertEqual(response.status_code, 404)

    def test_guardian_can_open_verified_child(self):
        self.client.force_login(self.guardian_user)
        response = self.client.get(
            reverse("portal:guardian_child", args=[self.amin.pk])
        )
        self.assertEqual(response.status_code, 200)

    def test_teacher_home_renders(self):
        self.client.force_login(self.teacher_user)
        response = self.client.get(reverse("portal:teacher_home"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "ریاضی")


# ═══════════════════════════════════════════════════════════════════════════
# مرزهای بین نقش‌ها
# ═══════════════════════════════════════════════════════════════════════════

class RoleBoundaryTest(PortalFixture):
    """هیچ نقشی نباید به پنل نقش دیگر برسد."""

    def test_student_cannot_reach_staff_panel(self):
        self.client.force_login(self.amin_user)
        for name in ("panel:dashboard", "panel:student_list", "panel:staff_list"):
            with self.subTest(view=name):
                self.assertEqual(self.client.get(reverse(name)).status_code, 403)

    def test_reports_require_a_role_not_just_login(self):
        """
        ⚠ تست یک نشت واقعی.

        ویوهای اپ گزارش فقط @login_required داشتند و از لایه‌ی دسترسی
        عبور نمی‌کردند. چون Survey.visible_to از visible_schools استفاده
        می‌کند و آن برای دانش‌آموز مدرسه‌ی خودش را برمی‌گرداند، هر
        دانش‌آموزی می‌توانست فهرست نظرسنجی‌ها و آمار مشارکت کل مدرسه را
        ببیند. حالا همه با @needs("reports") محافظت می‌شوند.
        """
        pages = [
            ("reports:home", []),
            ("reports:participation", [1]),
            ("reports:results", [1]),
            ("reports:province", []),
        ]
        for user in (self.amin_user, self.guardian_user, self.teacher_user):
            self.client.force_login(user)
            for name, args in pages:
                with self.subTest(role=user.role, view=name):
                    self.assertIn(
                        self.client.get(reverse(name, args=args)).status_code,
                        (302, 403, 404),
                        f"{user.role} نباید به {name} دسترسی داشته باشد.",
                    )

    def test_student_cannot_reach_guardian_portal(self):
        self.client.force_login(self.amin_user)
        self.assertEqual(
            self.client.get(reverse("portal:guardian_home")).status_code, 403)

    def test_guardian_cannot_reach_student_portal(self):
        self.client.force_login(self.guardian_user)
        self.assertEqual(
            self.client.get(reverse("portal:student_home")).status_code, 403)

    def test_teacher_cannot_reach_management_pages(self):
        """
        معلم به هیچ صفحه‌ی مدیریتی دسترسی ندارد — فقط کلاس‌های خودش.

        داشبورد پنل آمار کل مدرسه را نشان می‌دهد (تعداد دانش‌آموزان،
        وضعیت کادر، پیشرفت نظرسنجی‌ها) که دیدِ مدیریتی است نه کاریِ معلم.
        """
        self.client.force_login(self.teacher_user)
        for name in ("panel:dashboard", "panel:student_list",
                     "panel:staff_list", "reports:home"):
            with self.subTest(view=name):
                self.assertIn(
                    self.client.get(reverse(name)).status_code, (302, 403),
                    f"معلم نباید به {name} دسترسی داشته باشد.",
                )

    def test_principal_cannot_reach_personal_portals(self):
        """
        پنل شخصی برای مدیر معنا ندارد و نباید باز شود.

        مدیر داده‌ی دانش‌آموزان را از پنل کارکنان می‌بیند، نه از پنل
        شخصیِ آن‌ها — وگرنه مرز بین «دیدِ مدیریتی» و «هویت کاربر» محو
        می‌شود.
        """
        self.client.force_login(self.principal)
        for name in ("portal:student_home", "portal:guardian_home",
                     "portal:teacher_home"):
            with self.subTest(view=name):
                self.assertEqual(self.client.get(reverse(name)).status_code, 403)


# ═══════════════════════════════════════════════════════════════════════════
# ورود و مسیردهی بر اساس نقش
# ═══════════════════════════════════════════════════════════════════════════

class LoginRoutingTest(PortalFixture):
    """
    هر نقش بعد از ورود باید به خانه‌ی خودش برود.

    نسخه‌ی قبل همه را به reports:home می‌فرستاد؛ با افزوده‌شدن نقش‌های
    دانش‌آموز و ولی، آن آدرس برایشان ۴۰۳ می‌داد و کاربر تازه‌وارد فکر
    می‌کرد حسابش خراب است.
    """

    def _login(self, username):
        return self.client.post(
            reverse("accounts:staff_login"),
            {"username": username, "password": "pw-test-12345"},
            follow=True,
        )

    def test_each_role_lands_on_its_own_home(self):
        cases = [
            ("s1", "portal:student_home"),
            ("guardian1", "portal:guardian_home"),
            ("teacher1", "portal:teacher_home"),
            ("principal", "panel:dashboard"),
        ]
        for username, expected in cases:
            with self.subTest(user=username):
                self.client.logout()
                response = self._login(username)
                self.assertEqual(response.status_code, 200)
                # از redirect_chain استفاده می‌شود و نه PATH_INFO: آدرس در
                # redirect_chain همان شکل درصدی‌ای است که reverse می‌دهد،
                # ولی PATH_INFO کدگشایی‌شده است و مقایسه‌شان همیشه رد می‌شود.
                self.assertTrue(response.redirect_chain,
                                "ورود باید تغییر مسیر بدهد.")
                self.assertEqual(response.redirect_chain[-1][0], reverse(expected))

    def test_nav_matches_role(self):
        """منو نباید لینکی نشان دهد که کلیک رویش ۴۰۳ بدهد."""
        from apps.panel.access import can
        from apps.panel.navigation import nav_for

        for user in (self.amin_user, self.guardian_user,
                     self.teacher_user, self.principal):
            with self.subTest(role=user.role):
                request = type("R", (), {"user": user, "student": None})()
                for group in nav_for(request):
                    for item in group.items:
                        if not item.section:
                            continue
                        # آیتم می‌تواند چند بخش داشته باشد؛ داشتن
                        # یکی از آن‌ها برای باز شدن صفحه کافی است.
                        sections = (item.section
                                    if isinstance(item.section, tuple)
                                    else (item.section,))
                        self.assertTrue(
                            any(can(user, s) for s in sections),
                            f"منوی {user.role} آیتم «{item.label}» را "
                            f"نشان می‌دهد ولی دسترسی ندارد.",
                        )


class SurveyVisibilityTest(PortalFixture):
    """
    نظرسنجی تا باز نشده، دیده نمی‌شود.

    ⚠ دسترسی و «چیزی برای دیدن هست؟» دو سؤال متفاوت‌اند. دانش‌آموز
    همیشه حق دیدن صفحه‌ی نظرسنجی را دارد، ولی یازده ماه سال آن صفحه
    خالی است؛ لینکی که به صفحه‌ی خالی می‌رود فقط منو را شلوغ می‌کند.
    """

    def _labels(self, user):
        request = type("R", (), {"user": user, "student": None})()
        return {item.label
                for group in nav_for(request) for item in group.items}

    def test_hidden_when_no_survey_is_open(self):
        self.assertNotIn("نظرسنجی‌های من", self._labels(self.amin_user))

    def test_shown_once_a_survey_opens(self):
        self.make_open_survey()
        self.assertIn("نظرسنجی‌های من", self._labels(self.amin_user))

    def test_draft_survey_does_not_reveal_it(self):
        """پیش‌نویسِ منتشرنشده هنوز «باز» نیست."""
        self.make_open_survey(status=Survey.Status.DRAFT)
        self.assertNotIn("نظرسنجی‌های من", self._labels(self.amin_user))

    def test_closed_survey_does_not_reveal_it(self):
        self.make_open_survey(
            end_at=timezone.now() - datetime.timedelta(days=1))
        self.assertNotIn("نظرسنجی‌های من", self._labels(self.amin_user))

    def test_student_home_hides_the_card_when_nothing_is_open(self):
        self.client.force_login(self.amin_user)
        body = self.client.get(reverse("portal:student_home")).content.decode()
        self.assertNotIn("نظرسنجی‌های باز", body)

    def test_login_page_does_not_advertise_the_survey_path(self):
        """
        دکمه‌ای که بقیه‌ی سال به صفحه‌ی خالی می‌رود، دانش‌آموزِ دارنده‌ی
        حساب را از درِ درست دور می‌کند.
        """
        body = self.client.get(reverse("accounts:staff_login")).content.decode()
        self.assertNotIn(reverse("accounts:student_login"), body)


class SurveyFromPanelTest(PortalFixture):
    """
    دانش‌آموزِ دارنده‌ی حساب، نظرسنجی را از پنل خودش باز می‌کند.

    ⚠ ورود سه‌گامی از زمانی مانده که دانش‌آموز اصلاً حساب نداشت. بدون
    این مسیر، لینک نظرسنجی در پنل، کاربرِ همین‌الان‌واردشده را به صفحه‌ی
    ورود برمی‌گرداند و از او نام و کد ملی می‌خواهد.
    """

    def test_signed_in_student_opens_the_survey_without_logging_in_again(self):
        self.make_open_survey()
        self.client.force_login(self.amin_user)

        response = self.client.get(reverse("surveys:student_dashboard"))
        self.assertEqual(response.status_code, 200)

    def test_panel_menu_survives_the_survey_page(self):
        """
        منوی پنل وسط نظرسنجی نباید جمع شود، وگرنه راه بازگشت فقط دکمه‌ی
        back مرورگر می‌ماند.
        """
        self.make_open_survey()
        self.client.force_login(self.amin_user)

        response = self.client.get(reverse("surveys:student_dashboard"))
        labels = {item.label
                  for group in response.context["nav_groups"]
                  for item in group.items}
        self.assertIn("نمرات من", labels)

    def test_guardian_is_still_refused(self):
        """حساب داشتن کافی نیست؛ باید پرونده‌ی دانش‌آموزی داشته باشد."""
        self.client.force_login(self.guardian_user)
        response = self.client.get(reverse("surveys:student_dashboard"))
        self.assertEqual(response.status_code, 302)

    def test_logout_button_ends_the_account_session(self):
        self.make_open_survey()
        self.client.force_login(self.amin_user)

        body = self.client.get(
            reverse("surveys:student_dashboard")).content.decode()
        self.assertIn(reverse("accounts:staff_logout"), body)
        self.assertNotIn(reverse("accounts:student_logout"), body)
