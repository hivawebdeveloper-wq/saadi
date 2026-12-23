"""
تست‌های سایت عمومی (فاز G).

سه چیزی که این فایل نگه می‌دارد و شکستن‌شان بی‌صدا است:

    ۱) صفحه‌های عمومی برای کاربر ناشناس باز بمانند — و کارتابل کارکنان
       نماند. یک دکوراتور @needs جا‌افتاده یا اضافه، هیچ خطایی تولید
       نمی‌کند؛ فقط یا سایت را می‌بندد یا داده‌ی داخلی را باز می‌گذارد.

    ۲) اثر بدون تأیید یا بدون رضایت، عمومی نشود. این الزام حریم خصوصی
       است و تنها جایی که تضمینش می‌شود Work.objects.public() است.

    ۳) صفحه‌ی پیگیری با کد رهگیری، داده‌ی داوطلبِ دیگری یا داده‌ی حساسِ
       همان داوطلب را لو ندهد.
"""

from __future__ import annotations

from urllib.parse import unquote

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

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
from apps.teachers.models import StaffRole, Teacher
from apps.website.models import (
    ContactMessage,
    FaqGroup,
    FaqItem,
    MajorProfile,
    NewsPost,
    AdmissionStep,
    SiteProfile,
    Work,
    WorkCategory,
    WorkConsent,
    WorkDomain,
)


def valid_national_id(seed: int) -> str:
    base = f"{seed:09d}"
    total = sum(int(base[i]) * (10 - i) for i in range(9))
    r = total % 11
    return base + str(r if r < 2 else 11 - r)


class WebsiteFixture(TestCase):
    """یک هنرستان کامل با یک هنرجو و یک هنرآموز."""

    @classmethod
    def setUpTestData(cls):
        cls.province = Province.objects.create(name="خراسان رضوی", code="09")
        cls.year = AcademicYear.objects.create(
            label="۱۴۰۴-۱۴۰۵", start_date="2025-09-23",
            end_date="2026-06-21", is_current=True,
        )
        cls.school = School.objects.create(
            name="هنرستان استعدادهای درخشان سعدی", code="1001",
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
        cls.student = Student.objects.create(
            national_id=valid_national_id(11), first_name="زهرا",
            last_name="محمدی", school=cls.school,
        )
        StudentEnrollment.objects.create(
            student=cls.student, academic_year=cls.year, school=cls.school,
            grade=cls.grade, major=cls.major, classroom=cls.classroom,
            is_verified=True,
        )
        cls.teacher = Teacher.objects.create(
            school=cls.school, first_name="مرجان", last_name="شرفی",
            primary_role=StaffRole.ACADEMIC_TEACHER,
        )
        cls.manager = User.objects.create_user(
            username="modir", password="pw-test-12345",
            role=User.Role.SCHOOL_ADMIN, school=cls.school,
        )
        cls.outsider = User.objects.create_user(
            username="moallem", password="pw-test-12345",
            role=User.Role.TEACHER, school=cls.school,
        )

    # ── کمک‌کننده‌ها ─────────────────────────────────────────────────────────

    def make_work(self, *, title="پوستر روز درختکاری", slug="poster-1",
                  status=Work.Status.APPROVED, nominated=True,
                  student_consent=True, guardian_consent=True):
        work = Work.objects.create(
            title=title, slug=slug,
            domain=WorkDomain.GRAPHIC, category=WorkCategory.POSTER,
            student=self.student, display_name="زهرا م.",
            academic_year=self.year,
            nominated_by=self.teacher if nominated else None,
            nominated_at=timezone.now() if nominated else None,
            status=status,
            approved_at=timezone.now() if status == Work.Status.APPROVED else None,
        )
        if student_consent:
            WorkConsent.objects.create(
                work=work, party=WorkConsent.Party.STUDENT, is_granted=True,
                person_name="زهرا محمدی")
        if guardian_consent:
            WorkConsent.objects.create(
                work=work, party=WorkConsent.Party.GUARDIAN, is_granted=True,
                person_name="علی محمدی")
        return work

# ═══════════════════════════════════════════════════════════════════════════
# ۱) دسترسی ناشناس
# ═══════════════════════════════════════════════════════════════════════════

class AnonymousAccessTest(WebsiteFixture):
    """
    صفحه‌های عمومی بدون ورود باز باشند، کارتابل کارکنان نباشد.

    هر دو سمت مرز اینجا بررسی می‌شود: یک @needs جا‌افتاده روی کارتابل
    یا یک @needs اضافه روی صفحه‌ی عمومی، هیچ خطایی تولید نمی‌کند.
    """

    PUBLIC_PAGES = [
        ("website:home", []),
        ("website:works", []),
        ("website:news", []),
        ("website:faq", []),
        ("website:contact", []),
        ("website:admission", []),
    ]

    STAFF_PAGES = [
        ("website:staff_works", []),
        ("website:staff_work_create", []),
        ("website:staff_messages", []),
    ]

    def test_public_pages_open_for_anonymous(self):
        for name, args in self.PUBLIC_PAGES:
            with self.subTest(page=name):
                response = self.client.get(reverse(name, args=args))
                self.assertEqual(
                    response.status_code, 200,
                    f"صفحه‌ی عمومی «{name}» برای کاربر ناشناس باز نیست.",
                )

    def test_public_pages_do_not_ask_for_login(self):
        """هیچ صفحه‌ی عمومی نباید به صفحه‌ی ورود تغییر مسیر بدهد."""
        login_url = reverse("accounts:staff_login")
        for name, args in self.PUBLIC_PAGES:
            with self.subTest(page=name):
                response = self.client.get(reverse(name, args=args))
                self.assertNotIn(login_url, response.get("Location", "") or "")

    def test_staff_pages_reject_anonymous(self):
        for name, args in self.STAFF_PAGES:
            with self.subTest(page=name):
                response = self.client.get(reverse(name, args=args))
                self.assertEqual(
                    response.status_code, 302,
                    f"صفحه‌ی کارتابل «{name}» برای ناشناس باز است.",
                )
                # آدرس درصد-کدشده است (مسیرهای فارسی)، پس رمزگشایی می‌شود
                self.assertIn("ورود", unquote(response["Location"]))

    def test_staff_pages_reject_wrong_role(self):
        """
        نقشی که به بخش دسترسی ندارد باید ۴۰۳ بگیرد.

        معلم عمداً انتخاب شده: به public_content و admissions دسترسی
        ندارد (apps/panel/access.py).
        """
        self.client.force_login(self.outsider)
        for name, args in self.STAFF_PAGES:
            with self.subTest(page=name):
                response = self.client.get(reverse(name, args=args))
                self.assertEqual(response.status_code, 403)

    def test_manager_sees_staff_pages(self):
        self.client.force_login(self.manager)
        for name, args in self.STAFF_PAGES:
            with self.subTest(page=name):
                response = self.client.get(reverse(name, args=args))
                self.assertEqual(response.status_code, 200)

    def test_public_pages_are_indexable(self):
        """
        سایت عمومی باید ایندکس شود.

        base.html پیش‌فرضِ noindex دارد (سامانه‌ی داخلی است) و قالب سایت
        آن را بازنویسی می‌کند. اگر بازنویسی برداشته شود، سایت بی‌صدا از
        موتورهای جست‌وجو غایب می‌شود.
        """
        body = self.client.get(reverse("website:home")).content.decode()
        self.assertIn('name="robots" content="index, follow"', body)
        self.assertNotIn("noindex", body)

    def test_public_pages_have_site_navigation(self):
        """
        کاربر ناشناس منوی کشویی سامانه را نمی‌گیرد، پس سایت باید ناوبری
        خودش را داشته باشد — وگرنه صفحه بدون راه خروج می‌ماند.
        """
        for name, args in self.PUBLIC_PAGES:
            with self.subTest(page=name):
                body = self.client.get(reverse(name, args=args)).content.decode()
                self.assertIn("site-nav__link", body)
                self.assertIn(reverse("website:home"), body)

    def test_branding_owner_is_the_school(self):
        """
        صاحب سایت هنرستان است، نه سازمان بالادستی.

        نسخه‌ی اولِ سامانه نام سازمان ملی را به‌عنوان مالک در سرصفحه
        می‌گذاشت؛ این غلط بود و نباید برگردد.
        """
        body = self.client.get(reverse("website:home")).content.decode()
        self.assertIn("هنرستان", body)
        # نام سازمان فقط به‌عنوان وابستگی در پاصفحه مجاز است
        self.assertIn("زیر نظر", body)


# ═══════════════════════════════════════════════════════════════════════════
# ۲) دروازه‌ی رضایت
# ═══════════════════════════════════════════════════════════════════════════

class ConsentGateTest(WebsiteFixture):
    """
    ⚠ مهم‌ترین تست این فاز.

    اثر فقط وقتی عمومی می‌شود که هر سه شرط با هم باشند: معرفی هنرآموز،
    تأیید مدیریت، و رضایت ثبت‌شده‌ی دانش‌آموز **و** ولی.
    """

    def test_fully_consented_and_approved_work_is_public(self):
        work = self.make_work()
        self.assertIn(work, Work.objects.public())
        self.assertTrue(work.is_publicly_visible)

        body = self.client.get(reverse("website:works")).content.decode()
        self.assertIn(work.title, body)

        detail = self.client.get(
            reverse("website:work_detail", args=[work.slug]))
        self.assertEqual(detail.status_code, 200)

    def test_unapproved_work_is_not_public(self):
        work = self.make_work(slug="pending", status=Work.Status.NOMINATED)
        self.assertNotIn(work, Work.objects.public())
        body = self.client.get(reverse("website:works")).content.decode()
        self.assertNotIn(work.title, body)
        self.assertEqual(
            self.client.get(reverse("website:work_detail",
                                    args=[work.slug])).status_code, 404)

    def test_work_without_student_consent_is_not_public(self):
        work = self.make_work(slug="no-student", student_consent=False)
        self.assertNotIn(work, Work.objects.public())
        self.assertEqual(
            self.client.get(reverse("website:work_detail",
                                    args=[work.slug])).status_code, 404)

    def test_work_without_guardian_consent_is_not_public(self):
        work = self.make_work(slug="no-guardian", guardian_consent=False)
        self.assertNotIn(work, Work.objects.public())
        self.assertEqual(
            self.client.get(reverse("website:work_detail",
                                    args=[work.slug])).status_code, 404)

    def test_work_without_nomination_is_not_public(self):
        work = self.make_work(slug="no-teacher", nominated=False)
        self.assertNotIn(work, Work.objects.public())

    def test_revoking_consent_removes_work_from_site(self):
        """
        رضایت پس‌گرفتنی است و پس گرفتنش باید همان لحظه اثر را بردارد.

        این سناریوی واقعی است: خانواده‌ای بعداً نظرش عوض می‌شود.
        """
        work = self.make_work(slug="revoked")
        self.assertIn(work, Work.objects.public())

        consent = work.consents.get(party=WorkConsent.Party.GUARDIAN)
        consent.is_granted = False
        consent.save()

        self.assertNotIn(work, Work.objects.public())
        self.assertEqual(
            self.client.get(reverse("website:work_detail",
                                    args=[work.slug])).status_code, 404)
        # سابقه پاک نشده است
        self.assertTrue(work.consents.filter(
            party=WorkConsent.Party.GUARDIAN).exists())

    def test_deactivated_work_is_not_public(self):
        work = self.make_work(slug="archived")
        work.is_active = False
        work.save()
        self.assertNotIn(work, Work.objects.public())

    def test_approve_refuses_without_consent(self):
        """
        دروازه در خود مدل است و نه فقط در ویو.

        اگر فقط در ویو بود، هر اسکریپت یا دستور مدیریتی می‌توانست آن را
        دور بزند.
        """
        from django.core.exceptions import ValidationError

        work = self.make_work(slug="gate", status=Work.Status.NOMINATED,
                              student_consent=False, guardian_consent=False)
        with self.assertRaises(ValidationError):
            work.approve(self.manager)
        work.refresh_from_db()
        self.assertEqual(work.status, Work.Status.NOMINATED)

    def test_staff_cannot_approve_without_consent_through_the_view(self):
        work = self.make_work(slug="gate-view", status=Work.Status.NOMINATED,
                              guardian_consent=False)
        self.client.force_login(self.manager)
        self.client.post(reverse("website:staff_work_decide", args=[work.pk]),
                         {"decision": "approve"})
        work.refresh_from_db()
        self.assertNotEqual(work.status, Work.Status.APPROVED)
        self.assertNotIn(work, Work.objects.public())

    def test_public_work_card_shows_display_name_not_full_name(self):
        """
        نام کامل دانش‌آموز نباید روی سایت چاپ شود مگر آنکه خودِ
        display_name همان باشد.

        خانواده ممکن است رضایت بدهد که اثر منتشر شود ولی نام کامل نه.
        """
        work = self.make_work(slug="name-check")
        body = self.client.get(reverse("website:work_detail",
                                       args=[work.slug])).content.decode()
        self.assertIn(work.display_name, body)
        self.assertNotIn(self.student.full_name, body)
        self.assertNotIn(self.student.national_id, body)

    def test_category_must_match_domain(self):
        """«پوستر» زیر «شبکه و نرم‌افزار» ثبت نمی‌شود."""
        from django.core.exceptions import ValidationError

        work = Work(
            title="اشتباه", slug="mismatch", domain=WorkDomain.SOFTWARE,
            category=WorkCategory.POSTER, student=self.student,
            display_name="ز. م.", academic_year=self.year,
        )
        with self.assertRaises(ValidationError):
            work.full_clean()


# ═══════════════════════════════════════════════════════════════════════════
# ۳) پذیرش
# ═══════════════════════════════════════════════════════════════════════════

class AdmissionPageTest(WebsiteFixture):
    """
    صفحه‌ی شرایط پذیرش.

    ⚠ هنرستان ثبت‌نام مستقیم نمی‌پذیرد. فرمی که چیزی را
    ثبت نمی‌کند، خانواده را به این اشتباه می‌اندازد که کارش تمام
    شده — و این را فقط وقتی می‌فهمد که مهلت آزمون گذشته باشد.
    """

    def test_page_is_public(self):
        response = self.client.get(reverse("website:admission"))
        self.assertEqual(response.status_code, 200)

    def test_page_has_no_form(self):
        """⚠ قلب این تغییر: هیچ فرمی نباید روی این صفحه باشد."""
        body = self.client.get(reverse("website:admission")).content.decode()
        self.assertNotIn("<form", body)
        self.assertNotIn("<input", body)

    def test_page_says_admission_is_through_the_exam(self):
        response = self.client.get(reverse("website:admission"))
        self.assertContains(response, "آزمون")
        self.assertContains(response, "ثبت‌نام مستقیم")

    def test_steps_are_listed_in_order(self):
        AdmissionStep.objects.create(order=2, title="گام دوم")
        AdmissionStep.objects.create(order=1, title="گام اول")

        body = self.client.get(reverse("website:admission")).content.decode()
        self.assertLess(body.index("گام اول"), body.index("گام دوم"))

    def test_inactive_step_is_hidden(self):
        AdmissionStep.objects.create(order=1, title="گام کنارگذاشته",
                                     is_active=False)
        self.assertNotContains(self.client.get(reverse("website:admission")),
                               "گام کنارگذاشته")

    def test_old_preregistration_url_redirects(self):
        """
        نشانی قدیمی روی بروشور و تابلوی مدرسه چاپ شده و
        پس گرفتنی نیست.
        """
        response = self.client.get("/پیش-ثبت-نام/")
        self.assertRedirects(response, reverse("website:admission"),
                             status_code=301)


class PhasedOutMajorTest(WebsiteFixture):
    """
    رشته‌ای که ورودی نمی‌پذیرد.

    ⚠ «ورودی نمی‌پذیرد» با «حذف‌شده» یکی نیست: هنوز ده‌ها
    هنرجو در آن درس می‌خوانند و خانواده‌شان باید صفحه‌ی رشته و
    آثارش را ببینند.
    """

    def setUp(self):
        self.profile = MajorProfile.objects.create(
            major=self.major, headline="رشته‌ی در حال برچیده‌شدن",
            summary="معرفی", accepts_new_students=False)

    def test_page_stays_open(self):
        response = self.client.get(
            reverse("website:major_detail", args=[self.major.slug]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "ورودی جدید نمی‌پذیرد")

    def test_it_is_not_offered_on_the_admission_page(self):
        body = self.client.get(reverse("website:admission")).content.decode()
        self.assertNotIn("رشته‌ی در حال برچیده‌شدن", body)

    def test_accepting_majors_still_appear(self):
        self.profile.accepts_new_students = True
        self.profile.save()
        body = self.client.get(reverse("website:admission")).content.decode()
        self.assertIn(self.major.name, body)


# ═══════════════════════════════════════════════════════════════════════════
# محتوای عمومی
# ═══════════════════════════════════════════════════════════════════════════

class PublicContentTest(WebsiteFixture):
    """خبر، سؤالات پرتکرار، معرفی رشته و فرم تماس."""

    def test_unpublished_news_is_hidden(self):
        draft = NewsPost.objects.create(
            title="پیش‌نویس خبر", slug="draft", is_published=False)
        live = NewsPost.objects.create(
            title="خبر منتشرشده", slug="live", is_published=True)

        body = self.client.get(reverse("website:news")).content.decode()
        self.assertIn(live.title, body)
        self.assertNotIn(draft.title, body)

        self.assertEqual(
            self.client.get(reverse("website:news_detail",
                                    args=[draft.slug])).status_code, 404)
        self.assertEqual(
            self.client.get(reverse("website:news_detail",
                                    args=[live.slug])).status_code, 200)

    def test_future_dated_news_is_not_shown_yet(self):
        """
        خبرِ زمان‌بندی‌شده نباید زودتر دیده شود؛ وگرنه اطلاعیه‌ی آینده
        پیش از موعد منتشر می‌شود.
        """
        future = NewsPost.objects.create(
            title="خبر آینده", slug="future", is_published=True,
            published_at=timezone.now() + timezone.timedelta(days=3))
        body = self.client.get(reverse("website:news")).content.decode()
        self.assertNotIn(future.title, body)

    def test_faq_group_without_items_is_hidden(self):
        empty = FaqGroup.objects.create(title="دسته‌ی خالی")
        filled = FaqGroup.objects.create(title="دسته‌ی پر")
        FaqItem.objects.create(group=filled, question="چرا؟", answer="چون.")

        body = self.client.get(reverse("website:faq")).content.decode()
        self.assertIn(filled.title, body)
        self.assertNotIn(empty.title, body)

    def test_major_detail_page(self):
        MajorProfile.objects.create(
            major=self.major, headline="از ایده تا چاپ",
            summary="معرفی رشته", skills="طراحی پوستر", careers="طراح گرافیک")
        response = self.client.get(
            reverse("website:major_detail", args=[self.major.slug]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "طراح گرافیک")

    def test_unknown_major_is_404(self):
        self.assertEqual(
            self.client.get(reverse("website:major_detail",
                                    args=["رشته-ناموجود"])).status_code, 404)

    def test_contact_form_stores_a_message(self):
        response = self.client.post(reverse("website:contact"), {
            "topic": ContactMessage.Topic.ADMISSION,
            "name": "حسن نوری",
            "mobile": "09150000000",
            "body": "شرایط پذیرش رشته‌ی گرافیک چیست؟",
            "website": "",
        })
        self.assertRedirects(response, reverse("website:contact"))
        self.assertEqual(ContactMessage.objects.count(), 1)

    def test_contact_form_needs_a_way_to_reply(self):
        response = self.client.post(reverse("website:contact"), {
            "topic": ContactMessage.Topic.OTHER,
            "name": "بی‌نام", "body": "سلام", "website": "",
        })
        self.assertEqual(response.status_code, 200)
        self.assertFalse(ContactMessage.objects.exists())

    def test_contact_honeypot_blocks_bots(self):
        self.client.post(reverse("website:contact"), {
            "topic": ContactMessage.Topic.OTHER, "name": "ربات",
            "mobile": "09150000000", "body": "تبلیغات",
            "website": "http://spam",
        })
        self.assertFalse(ContactMessage.objects.exists())

    def test_map_is_a_plain_link_not_a_script(self):
        """
        ⚠ شبکه‌ی مدرسه فیلتر است. هیچ اسکریپت یا iframe نقشه‌ای نباید در
        صفحه باشد، وگرنه کاربر به‌جای نشانی کادر خالی می‌بیند.
        """
        profile = SiteProfile.current()
        profile.address = "مشهد، بلوار سعدی"
        profile.latitude = 36.297
        profile.longitude = 59.606
        profile.save()

        body = self.client.get(reverse("website:contact")).content.decode()
        self.assertIn("36.297", body)
        self.assertIn("59.606", body)
        self.assertNotIn("<iframe", body)
        self.assertNotIn("maps.googleapis", body)
        self.assertNotIn("leaflet", body.lower())


class TemplateHygieneTest(WebsiteFixture):
    """
    قاعده‌های قالب که شکستن‌شان بی‌صدا است.

    هر دو مورد سابقه‌ی اشکال واقعی در همین پروژه دارند.
    """

    def test_no_inline_style_attributes(self):
        from pathlib import Path

        from django.conf import settings

        offenders = []
        root = Path(settings.BASE_DIR) / "templates" / "website"
        for path in sorted(root.rglob("*.html")):
            text = path.read_text(encoding="utf-8")
            if 'style="' in text:
                offenders.append(str(path.relative_to(root)))
        self.assertFalse(offenders,
                         f"ویژگی style درون‌خطی در: {offenders}")

    def test_no_multiline_hash_comments(self):
        """
        ‏{# #} در جنگو فقط تک‌خطی است؛ چندخطی‌اش عیناً چاپ می‌شود.
        """
        import re
        from pathlib import Path

        from django.conf import settings

        offenders = []
        root = Path(settings.BASE_DIR) / "templates" / "website"
        for path in sorted(root.rglob("*.html")):
            text = path.read_text(encoding="utf-8")
            for match in re.finditer(r"\{#(.*?)#\}", text, re.S):
                if "\n" in match.group(1):
                    offenders.append(str(path.relative_to(root)))
        self.assertFalse(offenders,
                         f"کامنت چندخطی با {{# #}} در: {offenders}")

    def test_website_css_uses_only_theme_tokens(self):
        """
        ⚠ هیچ رنگ ثابتی در website.css نباشد.

        رنگ ثابت یعنی آن عنصر در حالت تاریک درست نمی‌شود و با تغییر پالت
        برند، از بقیه‌ی سامانه جا می‌ماند.
        """
        import re
        from pathlib import Path

        from django.conf import settings

        css = (Path(settings.BASE_DIR) / "static" / "css" / "website.css"
               ).read_text(encoding="utf-8")
        css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)

        hard_coded = re.findall(r"#[0-9a-fA-F]{3,8}\b", css)
        hard_coded += re.findall(r"\brgba?\(", css)
        self.assertFalse(
            hard_coded,
            "رنگ ثابت در website.css پیدا شد؛ از توکن‌های theme.css "
            f"استفاده کنید: {hard_coded}",
        )

    def test_no_link_to_django_admin(self):
        """تصمیم پروژه: هیچ لینکی در رابط کاربری به /مدیریت/ نرود."""
        from pathlib import Path

        from django.conf import settings

        root = Path(settings.BASE_DIR) / "templates" / "website"
        for path in sorted(root.rglob("*.html")):
            text = path.read_text(encoding="utf-8")
            self.assertNotIn('href="/مدیریت/', text)
            self.assertNotIn('href="/admin/', text)


class LoginEntryPointTest(WebsiteFixture):
    """
    راه ورود به پنل‌ها.

    ⚠ سایت عمومی مخاطب ناشناس دارد، ولی همان صفحه‌ها را دانش‌آموز، ولی و
    هنرآموز هم باز می‌کنند. تا پیش از این هیچ دکمه‌ی ورودی روی سایت نبود
    و تنها راه، تایپ دستی نشانی بود — که در عمل یعنی تماس با دفتر مدرسه.
    """

    def test_public_pages_show_a_login_link(self):
        for name in ("website:home", "website:admission", "website:contact"):
            with self.subTest(page=name):
                response = self.client.get(reverse(name))
                self.assertContains(response, reverse("accounts:staff_login"))

    def test_login_link_disappears_once_signed_in(self):
        """جایش را منوی کاربر می‌گیرد؛ دو راه خروج گیج‌کننده است."""
        staff = User.objects.create_user(
            username="modir-nav", password="pw-test-12345",
            role=User.Role.PRINCIPAL, school=self.school)
        self.client.force_login(staff)

        body = self.client.get(reverse("website:home")).content.decode()
        self.assertNotIn('class="btn btn--secondary btn--sm site-header__login"',
                         body)

    def test_login_page_is_not_labelled_staff_only(self):
        """
        دانش‌آموز و ولی هم از همین صفحه وارد می‌شوند؛ عنوان «ورود کارکنان»
        آن‌ها را از در درست دور می‌کرد.
        """
        body = self.client.get(reverse("accounts:staff_login")).content.decode()
        self.assertNotIn("ورود کارکنان و مدیران", body)
        self.assertIn("ورود به حساب کاربری", body)

    def test_login_page_links_back_to_the_public_site(self):
        self.assertContains(self.client.get(reverse("accounts:staff_login")),
                            reverse("website:home"))
