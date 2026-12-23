"""
تست‌های کنترل دسترسی و منطق پنل.

مهم‌ترین چیزی که این فایل نگه می‌دارد، **جداسازی مدارس** است. سامانه قرار
است استانی شود؛ از آن لحظه، مدیر هر هنرستان نباید بتواند با دست‌کاری آدرس
داده‌ی هنرستان دیگر را ببیند یا تغییر دهد. این نوع نقص امنیتی هیچ خطایی
تولید نمی‌کند و فقط با تست عمدی پیدا می‌شود.

تست‌های دسته‌ی دوم درباره‌ی ارتقای پایه‌اند — جایی که خواسته‌ی اصلی شما
(«اطلاعاتش ذخیره بماند، پایه به‌روزرسانی شود») باید اثبات شود.
"""

from __future__ import annotations

from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import Student, StudentEnrollment, User
from apps.panel.access import SECTION_ROLES, can
from apps.panel.navigation import nav_for
from apps.schools.models import (
    AcademicYear,
    Classroom,
    Grade,
    Major,
    Province,
    School,
    SchoolMajorOffering,
)
from apps.teachers.models import Course, CourseKind, StaffRole, Teacher, TeachingAssignment


def valid_national_id(seed: int) -> str:
    base = f"{seed:09d}"
    total = sum(int(base[i]) * (10 - i) for i in range(9))
    r = total % 11
    return base + str(r if r < 2 else 11 - r)


class PanelFixture(TestCase):
    """دو مدرسه در یک استان — پایه‌ی همه‌ی تست‌های جداسازی."""

    @classmethod
    def setUpTestData(cls):
        cls.province = Province.objects.create(name="خراسان رضوی", code="09")
        cls.other_province = Province.objects.create(name="تهران", code="23")
        cls.year = AcademicYear.objects.create(
            label="۱۴۰۴-۱۴۰۵", start_date="2025-09-23",
            end_date="2026-06-21", is_current=True,
        )
        cls.next_year = AcademicYear.objects.create(
            label="۱۴۰۵-۱۴۰۶", start_date="2026-09-23", end_date="2027-06-21",
        )

        cls.school_a = School.objects.create(
            name="هنرستان سمپاد سعدی", code="1001",
            province=cls.province, city="مشهد",
        )
        cls.school_b = School.objects.create(
            name="هنرستان سمپاد فردوسی", code="1002",
            province=cls.province, city="مشهد",
        )

        cls.g10 = Grade.objects.create(level=10, name="دهم")
        cls.g11 = Grade.objects.create(level=11, name="یازدهم")
        cls.g12 = Grade.objects.create(level=12, name="دوازدهم")
        cls.graphic = Major.objects.create(name="گرافیک", slug="گرافیک",
                                           cluster=Major.Cluster.ART)

        for school in (cls.school_a, cls.school_b):
            for year in (cls.year, cls.next_year):
                for grade in (cls.g10, cls.g11, cls.g12):
                    SchoolMajorOffering.objects.create(
                        school=school, academic_year=year,
                        grade=grade, major=cls.graphic,
                    )

        cls.class_a = Classroom.objects.create(
            school=cls.school_a, academic_year=cls.year,
            grade=cls.g10, major=cls.graphic, label="دهم گرافیک ۱",
        )

        # ── کاربران ─────────────────────────────────────────────────────────
        cls.admin_a = User.objects.create_user(
            username="admin_a", password="pw-for-test-12345",
            role=User.Role.SCHOOL_ADMIN, school=cls.school_a,
            first_name="مدیر", last_name="سعدی",
        )
        cls.admin_b = User.objects.create_user(
            username="admin_b", password="pw-for-test-12345",
            role=User.Role.SCHOOL_ADMIN, school=cls.school_b,
            first_name="مدیر", last_name="فردوسی",
        )
        cls.sampad = User.objects.create_user(
            username="sampad", password="pw-for-test-12345",
            role=User.Role.SAMPAD_ADMIN, province=cls.province,
            first_name="مدیر", last_name="سمپاد",
        )
        cls.designer = User.objects.create_user(
            username="designer", password="pw-for-test-12345",
            role=User.Role.SURVEY_DESIGNER, school=cls.school_a,
            first_name="طراح", last_name="نظرسنجی",
        )

        # ── دانش‌آموزان ─────────────────────────────────────────────────────
        cls.student_a = cls._make_student(cls.school_a, 1, "سعدی", cls.g10)
        cls.student_b = cls._make_student(cls.school_b, 2, "فردوسی", cls.g10)

    @classmethod
    def _make_student(cls, school, seed, last_name, grade):
        student = Student.objects.create(
            national_id=valid_national_id(seed), first_name="دانش‌آموز",
            last_name=last_name, school=school,
        )
        StudentEnrollment.objects.create(
            student=student, academic_year=cls.year, school=school,
            grade=grade, major=cls.graphic, is_verified=True,
        )
        return student


class SectionAccessTest(PanelFixture):
    """هر نقش فقط به بخش‌های مجازش برسد."""

    def test_anonymous_goes_to_staff_login_not_student_login(self):
        """
        کاربر ناشناس باید به ورود *کارکنان* برود.

        فرستادنش به ورود دانش‌آموز (پیش‌فرض LOGIN_URL) باعث می‌شد مدیر
        مدرسه فرم «نام خانوادگی + کد ملی» ببیند و فکر کند حسابش حذف شده.
        """
        response = self.client.get(reverse("panel:dashboard"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("accounts:staff_login"), response.url)

    def test_school_admin_reaches_students_and_staff(self):
        self.client.force_login(self.admin_a)
        for name in ("panel:dashboard", "panel:student_list", "panel:staff_list"):
            with self.subTest(view=name):
                self.assertEqual(self.client.get(reverse(name)).status_code, 200)

    def test_school_admin_cannot_build_surveys(self):
        """ساخت نظرسنجی کار طراح/سمپاد است، نه مدیر مدرسه."""
        self.client.force_login(self.admin_a)
        self.assertEqual(self.client.get(reverse("panel:survey_list")).status_code, 403)

    def test_designer_cannot_touch_student_roster(self):
        """طراح نظرسنجی به داده‌ی هویتی دانش‌آموزان کاری ندارد."""
        self.client.force_login(self.designer)
        self.assertEqual(self.client.get(reverse("panel:student_list")).status_code, 403)
        self.assertEqual(self.client.get(reverse("panel:staff_list")).status_code, 403)
        self.assertEqual(self.client.get(reverse("panel:survey_list")).status_code, 200)

    def test_only_sampad_sees_province_report(self):
        self.assertTrue(can(self.sampad, "province"))
        self.assertFalse(can(self.admin_a, "province"))
        self.assertFalse(can(self.designer, "province"))

    def test_every_section_has_at_least_one_role(self):
        """
        بخشی که هیچ نقشی به آن دسترسی ندارد یعنی صفحه‌ای که همیشه ۴۰۳
        می‌دهد — خطای تنظیماتی که بی‌صدا رخ می‌دهد.
        """
        for section, roles in SECTION_ROLES.items():
            with self.subTest(section=section):
                self.assertTrue(roles, f"بخش «{section}» هیچ نقش مجازی ندارد.")


class SchoolIsolationTest(PanelFixture):
    """
    مدیر یک مدرسه به داده‌ی مدرسه‌ی دیگر نرسد.

    این تست‌ها حیاتی‌ترین تست‌های امنیتی سامانه‌اند: در اجرای استانی،
    نقض‌شان یعنی افشای داده‌ی هویتی دانش‌آموزان یک هنرستان به هنرستان دیگر.
    """

    def test_student_list_shows_only_own_school(self):
        self.client.force_login(self.admin_a)
        response = self.client.get(reverse("panel:student_list"))
        body = response.content.decode()
        self.assertIn("سعدی", body)
        self.assertNotIn("فردوسی", body)

    def test_cannot_open_other_school_student_by_url(self):
        """
        دست‌کاری مستقیم آدرس باید ۴۰۴ بدهد، نه نمایش رکورد.

        ۴۰۴ (و نه ۴۰۳) انتخاب شده تا حتی *وجود* آن رکورد هم فاش نشود.
        """
        self.client.force_login(self.admin_a)
        response = self.client.get(
            reverse("panel:student_detail", args=[self.student_b.pk])
        )
        self.assertEqual(response.status_code, 404)

    def test_cannot_edit_other_school_student_by_url(self):
        self.client.force_login(self.admin_a)
        response = self.client.get(
            reverse("panel:student_edit", args=[self.student_b.pk])
        )
        self.assertEqual(response.status_code, 404)

    def test_bulk_action_silently_skips_other_school(self):
        """
        عملیات گروهی با شناسه‌ی دستکاری‌شده نباید رکورد مدرسه‌ی دیگر را
        تغییر دهد.
        """
        self.client.force_login(self.admin_a)
        self.client.post(reverse("panel:student_bulk"), {
            "action": "deactivate",
            "ids": f"{self.student_a.pk},{self.student_b.pk}",
        })
        self.student_a.refresh_from_db()
        self.student_b.refresh_from_db()
        self.assertFalse(self.student_a.is_active, "دانش‌آموز خودی باید غیرفعال شود.")
        self.assertTrue(self.student_b.is_active,
                        "دانش‌آموز مدرسه‌ی دیگر نباید تغییر کند.")

    def test_sampad_admin_sees_both_schools_in_province(self):
        self.assertEqual(self.sampad.visible_schools().count(), 2)

    def test_sampad_admin_does_not_see_other_province(self):
        other_school = School.objects.create(
            name="هنرستان تهران", code="2001",
            province=self.other_province, city="تهران",
        )
        self.assertNotIn(other_school, self.sampad.visible_schools())


class IncompleteAssignmentTest(PanelFixture):
    """
    «تخصیص ناقص» فقط یعنی پایه‌ی تعیین‌نشده.

    این تست به‌خاطر یک اشکال واقعی نوشته شد: داشبورد و فیلتر کادر، شرط
    major__isnull را هم «ناقص» می‌شمردند و روی داده‌ی واقعی مدرسه ۳۴
    تخصیص کاملاً سالم را به‌عنوان کارِ نیمه‌تمام نشان می‌دادند.

    major=None مقدار معتبری است: for_student آن را با
    Q(major__isnull=True) به همه‌ی رشته‌ها نشان می‌دهد و دروس عمومی
    (ریاضی، ادبیات، دینی، عربی) عملاً همیشه همین‌طورند.
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.teacher = Teacher.objects.create(
            school=cls.school_a, first_name="مرجان", last_name="شرفی",
            primary_role=StaffRole.ACADEMIC_TEACHER,
        )
        cls.maths = Course.objects.create(name="ریاضی", kind=CourseKind.GENERAL)
        # درس عمومی: پایه دارد، رشته ندارد → سالم است
        cls.general = TeachingAssignment.objects.create(
            school=cls.school_a, academic_year=cls.year, teacher=cls.teacher,
            course=cls.maths, grade=cls.g10, major=None,
        )
        # بدون پایه → واقعاً ناقص
        cls.broken = TeachingAssignment.objects.create(
            school=cls.school_a, academic_year=cls.year, teacher=cls.teacher,
            course=cls.maths, grade=None, major=None,
        )

    def test_major_none_is_not_incomplete(self):
        unassigned = TeachingAssignment.objects.filter(
            school=self.school_a, academic_year=self.year
        ).unassigned()
        self.assertIn(self.broken, unassigned)
        self.assertNotIn(
            self.general, unassigned,
            "درس عمومی با رشته‌ی خالی نباید «ناقص» شمرده شود.",
        )

    def test_general_course_reaches_students_of_every_major(self):
        """اثبات اینکه major=None واقعاً «همه‌ی رشته‌ها» است."""
        enrollment = self.student_a.enrollments.get(academic_year=self.year)
        visible = TeachingAssignment.objects.for_student(enrollment)
        self.assertIn(self.general, visible)
        self.assertNotIn(self.broken, visible,
                         "تخصیص بدون پایه نباید به دانش‌آموز نشان داده شود.")

    def test_dashboard_count_matches_unassigned(self):
        """شمارنده‌ی داشبورد باید دقیقاً با unassigned() یکی باشد."""
        self.client.force_login(self.admin_a)
        response = self.client.get(reverse("panel:dashboard"))
        body = response.content.decode()
        # یک تخصیص ناقص داریم؛ «۱ تخصیص تدریس پایه ندارد»
        self.assertIn("تخصیص تدریس پایه ندارد", body)
        self.assertIn("۱ تخصیص", body)

    def test_staff_filter_incomplete_matches_unassigned(self):
        """فیلتر «تخصیص ناقص» و unassigned() باید یک مجموعه بدهند."""
        from apps.panel.forms.staff import StaffFilterForm

        form = StaffFilterForm({"assignment": "incomplete"},
                               school=self.school_a, academic_year=self.year)
        result = form.filter(
            Teacher.objects.filter(school=self.school_a),
            academic_year=self.year,
        )
        expected = set(
            TeachingAssignment.objects.filter(
                school=self.school_a, academic_year=self.year
            ).unassigned().values_list("teacher", flat=True)
        )
        self.assertEqual(set(result.values_list("pk", flat=True)), expected)

    def test_dashboard_numbers_use_persian_digits(self):
        """
        اعدادی که در پایتون داخل رشته ساخته می‌شوند هم باید فارسی باشند.

        فیلتر fanum فقط روی مقدار تنهای قالب کار می‌کند و رشته‌ی آماده را
        دست نمی‌زند؛ پس در داشبورد «68 تخصیص تدریس» با ارقام لاتین وسط
        متن فارسی ظاهر می‌شد.
        """
        self.client.force_login(self.admin_a)
        body = self.client.get(reverse("panel:dashboard")).content.decode()
        for fragment in ("تخصیص تدریس", "تخصیص تدریس پایه ندارد"):
            start = body.find(fragment)
            if start == -1:
                continue
            window = body[max(0, start - 12):start]
            # [0-9] و نه \d — در پایتون ‏\d ارقام فارسی را هم می‌گیرد
            # چون آن‌ها هم Unicode decimal digit هستند.
            self.assertNotRegex(
                window, r"[0-9]",
                f"عدد لاتین پیش از «{fragment}» دیده شد: {window!r}",
            )


class NavigationTest(PanelFixture):
    """منو هرگز لینکی نشان ندهد که کلیک رویش ۴۰۳ بدهد."""

    def test_nav_matches_actual_permissions(self):
        for user in (self.admin_a, self.sampad, self.designer):
            with self.subTest(role=user.role):
                request = self._request_for(user)
                for group in nav_for(request):
                    for item in group.items:
                        if not item.section:
                            continue
                        # آیتم می‌تواند چند بخش داشته باشد (دفتر مالی برای
                        # مسئول مالی و حسابرس هر دو باز است)؛ داشتن یکی کافی است.
                        sections = (item.section
                                    if isinstance(item.section, tuple)
                                    else (item.section,))
                        self.assertTrue(
                            any(can(user, s) for s in sections),
                            f"منوی {user.role} آیتم «{item.label}» را نشان "
                            f"می‌دهد ولی دسترسی «{item.section}» را ندارد.",
                        )

    def test_school_admin_nav_hides_survey_builder(self):
        request = self._request_for(self.admin_a)
        labels = {item.label
                  for group in nav_for(request) for item in group.items}
        self.assertIn("دانش‌آموزان", labels)
        self.assertNotIn("نظرسنجی‌ها", labels)
        self.assertNotIn("گزارش استانی", labels)

    def test_every_nav_item_resolves_to_a_real_url(self):
        """
        آیتمی که آدرسش resolve نشود بی‌صدا از منو حذف می‌شود؛ این تست
        می‌گیردش تا غلط املایی در url_name پنهان نماند.
        """
        from apps.panel.navigation import STAFF_NAV, STUDENT_NAV

        for groups in (STAFF_NAV, STUDENT_NAV):
            for group in groups:
                for item in group.items:
                    with self.subTest(item=item.label):
                        self.assertIsNotNone(
                            item.href(),
                            f"آدرس «{item.url_name}» برای آیتم "
                            f"«{item.label}» وجود ندارد.",
                        )

    def _request_for(self, user):
        from django.test import RequestFactory

        request = RequestFactory().get("/پنل/")
        request.user = user
        request.student = None
        return request


class PromoteGradeTest(PanelFixture):
    """
    ارتقای پایه — اثبات خواسته‌ی اصلی.

    «وقتی دانش‌آموز پایه بالاتر می‌رود و کلاسش عوض می‌شود، یک بار
    اطلاعاتش را ذخیره کنید؛ پایه به‌روزرسانی می‌شود.»
    """

    def _promote(self, source_grade, target_year, **extra):
        self.client.force_login(self.admin_a)
        payload = {
            "source_grade": source_grade.pk,
            "target_year": target_year.pk,
            "confirm": "on",
            "keep_major": "on",
            "deactivate_graduates": "on",
        }
        payload.update(extra)
        return self.client.post(reverse("panel:promote_grade"), payload)

    def test_promotion_creates_new_enrollment_and_keeps_the_old_one(self):
        self._promote(self.g10, self.next_year)

        enrollments = self.student_a.enrollments.order_by("academic_year__start_date")
        self.assertEqual(enrollments.count(), 2,
                         "باید دو ثبت‌نام باشد: سال قبل و سال جدید.")

        old, new = enrollments[0], enrollments[1]
        # ردیف سال قبل باید *دقیقاً* همان باشد — این همان «ذخیره ماندن» است
        self.assertEqual(old.academic_year, self.year)
        self.assertEqual(old.grade, self.g10)
        self.assertEqual(old.major, self.graphic)
        # ردیف جدید پایه‌ی بالاتر
        self.assertEqual(new.academic_year, self.next_year)
        self.assertEqual(new.grade, self.g11)
        self.assertEqual(new.major, self.graphic)

    def test_promotion_does_not_carry_classroom_forward(self):
        """کلاس سال بعد را مدرسه تعیین می‌کند، نه ارتقای خودکار."""
        self.student_a.enrollments.filter(academic_year=self.year).update(
            classroom=self.class_a
        )
        self._promote(self.g10, self.next_year)
        new = self.student_a.enrollments.get(academic_year=self.next_year)
        self.assertIsNone(new.classroom)

    def test_last_grade_graduates_instead_of_promoting(self):
        """دوازدهم پایه‌ی بعدی ندارد؛ باید فارغ‌التحصیل و غیرفعال شود."""
        self.student_a.enrollments.filter(academic_year=self.year).update(
            grade=self.g12
        )
        self._promote(self.g12, self.next_year)

        self.student_a.refresh_from_db()
        self.assertFalse(self.student_a.is_active)
        self.assertFalse(
            self.student_a.enrollments.filter(academic_year=self.next_year).exists(),
            "فارغ‌التحصیل نباید ثبت‌نام سال بعد بگیرد.",
        )

    def test_promotion_is_idempotent(self):
        """
        اجرای دوباره نباید ثبت‌نام تکراری بسازد.

        مدیر مدرسه ممکن است دکمه را دو بار بزند یا مطمئن نباشد اجرا شده؛
        بار دوم باید بی‌اثر باشد نه خطا یا داده‌ی تکراری.
        """
        self._promote(self.g10, self.next_year)
        self._promote(self.g10, self.next_year)
        self.assertEqual(
            self.student_a.enrollments.filter(academic_year=self.next_year).count(), 1
        )

    def test_promotion_only_touches_own_school(self):
        self._promote(self.g10, self.next_year)
        self.assertFalse(
            self.student_b.enrollments.filter(academic_year=self.next_year).exists(),
            "ارتقای پایه‌ی مدرسه‌ی الف نباید دانش‌آموز مدرسه‌ی ب را جابه‌جا کند.",
        )


class StudentFilterTest(PanelFixture):
    """فیلترهای فهرست دانش‌آموزان — همان «آپشن‌های» خواسته‌شده."""

    def setUp(self):
        self.client.force_login(self.admin_a)

    def test_search_by_last_name(self):
        response = self.client.get(reverse("panel:student_list"), {"q": "سعدی"})
        self.assertContains(response, "سعدی")

    def test_search_by_national_id_requires_exact_match(self):
        """
        جست‌وجوی جزئی روی کد ملی مجاز نیست.

        اگر icontains بود، می‌شد با امتحان کردن پیشوندها کد ملی
        دانش‌آموزان را حدس زد.
        """
        full = self.student_a.national_id
        self.assertContains(self.client.get(
            reverse("panel:student_list"), {"q": full}), "سعدی")

        partial = self.client.get(reverse("panel:student_list"), {"q": full[:5]})
        self.assertNotContains(partial, "دانش‌آموز سعدی")

    def test_filter_by_grade_respects_academic_year(self):
        """
        فیلتر «پایه دهم» نباید دانش‌آموزی را که *امسال* یازدهم است
        برگرداند، فقط به‌خاطر اینکه سابقه‌ی دهم دارد.
        """
        self._promote_student_to_g11()
        response = self.client.get(reverse("panel:student_list"),
                                   {"grade": self.g10.pk})
        self.assertNotContains(response, "دانش‌آموز سعدی")

    def _promote_student_to_g11(self):
        self.student_a.enrollments.filter(academic_year=self.year).update(
            grade=self.g11
        )
        StudentEnrollment.objects.create(
            student=self.student_a, academic_year=self.next_year,
            school=self.school_a, grade=self.g12, major=self.graphic,
        )

    def test_filter_unverified(self):
        self.student_a.enrollments.filter(academic_year=self.year).update(
            is_verified=False
        )
        response = self.client.get(reverse("panel:student_list"),
                                   {"verification": "unverified"})
        self.assertContains(response, "سعدی")

    def test_sort_by_grade_does_not_duplicate_students(self):
        """
        مرتب‌سازی بر اساس پایه نباید رکورد تکراری بسازد.

        اشکال اصلی: ‏order_by("enrollments__grade__level") همراه distinct()
        در جنگو ستون مرتب‌سازی را به SELECT اضافه می‌کند و DISTINCT آن را
        هم حساب می‌کند. دانش‌آموزی با سه سال سابقه، سه بار در فهرست ظاهر
        می‌شد. حالا با Subquery فقط مقدار سال جاری خوانده می‌شود.
        """
        # سه سال سابقه برای یک دانش‌آموز می‌سازیم
        third_year = AcademicYear.objects.create(
            label="۱۴۰۳-۱۴۰۴", start_date="2024-09-22", end_date="2025-06-21",
        )
        for year, grade in ((third_year, self.g10), (self.next_year, self.g12)):
            SchoolMajorOffering.objects.get_or_create(
                school=self.school_a, academic_year=year,
                grade=grade, major=self.graphic,
            )
            StudentEnrollment.objects.get_or_create(
                student=self.student_a, academic_year=year,
                defaults={"school": self.school_a, "grade": grade,
                          "major": self.graphic},
            )
        self.assertEqual(self.student_a.enrollments.count(), 3)

        from apps.panel.forms.students import StudentFilterForm

        form = StudentFilterForm({"sort": "grade"},
                                 school=self.school_a, academic_year=self.year)
        results = list(form.filter(
            Student.objects.filter(school=self.school_a), academic_year=self.year
        ))
        self.assertEqual(
            len(results), len(set(r.pk for r in results)),
            "فهرست رکورد تکراری دارد — مرتب‌سازی روی فیلد رابطه‌ای.",
        )
        self.assertEqual(len(results), 1)

    def test_export_excludes_national_id(self):
        """
        ⚠ تست محرمانگی: فایل خروجی در گروه‌های پیام‌رسان مدرسه دست‌به‌دست
        می‌شود و نباید کد ملی داشته باشد.
        """
        response = self.client.get(reverse("panel:student_export"))
        self.assertEqual(response.status_code, 200)
        body = response.content.decode("utf-8-sig")
        self.assertIn("نام خانوادگی", body)
        self.assertNotIn("کد ملی", body)
        self.assertNotIn(self.student_a.national_id, body)
