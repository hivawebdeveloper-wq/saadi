"""
تست انتها به انتها — سناریوی کامل واقعی.

این تست همان مسیری را طی می‌کند که در روز اجرا طی می‌شود:
    دانش‌آموز در سه گام وارد می‌شود
  → فهرست اساتید خودش را می‌بیند
  → فرم یک هنرآموز کارگاهی را پر می‌کند (با منطق شرطی)
  → ارسال می‌کند
  → مدیر گزارش مشارکت و نتایج را می‌بیند

و مهم‌تر از همه، ضمانت محرمانگی را در سطح دیتابیس بررسی می‌کند.
"""

from __future__ import annotations

from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import Student, StudentEnrollment, User
from apps.responses.models import Answer, Participation, ParticipationItem, ResponseSet
from apps.schools.models import (
    AcademicYear,
    Classroom,
    Grade,
    Major,
    Province,
    School,
    SchoolMajorOffering,
)
from apps.surveys.engine import build_form
from apps.surveys.models import Survey
from apps.surveys.question_bank import build_question_bank
from apps.teachers.models import Course, CourseKind, StaffRole, Teacher, TeachingAssignment


def valid_national_id(seed: int) -> str:
    base = f"{seed:09d}"
    total = sum(int(base[i]) * (10 - i) for i in range(9))
    r = total % 11
    return base + str(r if r < 2 else 11 - r)


class SurveyFlowTest(TestCase):
    """سناریوی کامل از ورود تا گزارش."""

    @classmethod
    def setUpTestData(cls):
        cls.province = Province.objects.create(name="خراسان رضوی", code="09")
        cls.year = AcademicYear.objects.create(
            label="۱۴۰۴-۱۴۰۵",
            start_date="2025-09-23", end_date="2026-06-21",
            is_current=True,
        )
        cls.school = School.objects.create(
            name="هنرستان سمپاد سعدی", code="1001",
            province=cls.province, city="مشهد",
            gender=School.Gender.GIRLS,
        )
        cls.grade10 = Grade.objects.create(level=10, name="دهم")
        cls.grade11 = Grade.objects.create(level=11, name="یازدهم")
        cls.graphic = Major.objects.create(name="گرافیک", slug="گرافیک",
                                           cluster=Major.Cluster.ART)
        cls.network = Major.objects.create(name="شبکه و نرم‌افزار", slug="شبکه",
                                           cluster=Major.Cluster.COMPUTER)

        for grade in (cls.grade10, cls.grade11):
            for major in (cls.graphic, cls.network):
                SchoolMajorOffering.objects.create(
                    school=cls.school, academic_year=cls.year,
                    grade=grade, major=major,
                )

        cls.classroom = Classroom.objects.create(
            school=cls.school, academic_year=cls.year,
            grade=cls.grade10, major=cls.graphic, label="دهم گرافیک ۱",
        )

        # ── اساتید: یک هنرآموز کارگاهی، یک دبیر عمومی، یک مشاور ──────────
        cls.workshop_course = Course.objects.create(
            name="کارگاه گرافیک", kind=CourseKind.WORKSHOP, major=cls.graphic,
        )
        cls.general_course = Course.objects.create(
            name="ریاضی", kind=CourseKind.GENERAL,
        )

        cls.trainer = Teacher.objects.create(
            school=cls.school, first_name="زینب", last_name="حاجی محمدزاده",
            primary_role=StaffRole.VOCATIONAL_TRAINER, gender="female",
        )
        cls.academic = Teacher.objects.create(
            school=cls.school, first_name="مرجان", last_name="شرفی",
            primary_role=StaffRole.ACADEMIC_TEACHER, gender="female",
        )
        cls.counselor = Teacher.objects.create(
            school=cls.school, first_name="هدیه", last_name="صفری",
            primary_role=StaffRole.COUNSELOR, gender="female",
        )

        cls.a_workshop = TeachingAssignment.objects.create(
            school=cls.school, academic_year=cls.year, teacher=cls.trainer,
            course=cls.workshop_course, grade=cls.grade10, major=cls.graphic,
        )
        cls.a_general = TeachingAssignment.objects.create(
            school=cls.school, academic_year=cls.year, teacher=cls.academic,
            course=cls.general_course, grade=cls.grade10,
        )
        cls.a_counselor = TeachingAssignment.objects.create(
            school=cls.school, academic_year=cls.year, teacher=cls.counselor,
            course=None, is_school_wide=True,
        )
        # استاد پایه یازدهم — نباید در فهرست دانش‌آموز پایه دهم بیاید
        cls.a_other_grade = TeachingAssignment.objects.create(
            school=cls.school, academic_year=cls.year, teacher=cls.academic,
            course=cls.general_course, grade=cls.grade11,
        )

        # ── نظرسنجی ──────────────────────────────────────────────────────
        cls.survey = Survey.objects.create(
            title="ارزیابی اساتید — تست", school=cls.school,
            academic_year=cls.year, status=Survey.Status.ACTIVE,
            start_at=timezone.now() - timezone.timedelta(days=1),
            end_at=timezone.now() + timezone.timedelta(days=10),
            is_anonymous=True, min_responses_to_reveal=1,
        )
        build_question_bank(cls.survey)

        # ── دانش‌آموز ────────────────────────────────────────────────────
        cls.student = Student.objects.create(
            national_id=valid_national_id(123456789),
            first_name="زهرا", last_name="احمدی", school=cls.school,
        )
        cls.enrollment = StudentEnrollment.objects.create(
            student=cls.student, academic_year=cls.year, school=cls.school,
            grade=cls.grade10, major=cls.graphic, classroom=cls.classroom,
            is_verified=True,
        )

        cls.principal = User.objects.create_user(
            username="modir", password="TestPass@1404",
            role=User.Role.SCHOOL_ADMIN, school=cls.school, is_staff=True,
        )

    # ────────────────────────────────────────────────────────────────────
    def login_student(self, client):
        """سه گام ورود را طی می‌کند."""
        r = client.post(reverse("accounts:student_login"), {
            "last_name": "احمدی",
            "national_id": self.student.national_id,
        })
        self.assertRedirects(r, reverse("accounts:student_grade"))

        r = client.post(reverse("accounts:student_grade"), {"grade": self.grade10.pk})
        self.assertRedirects(r, reverse("accounts:student_major"))

        r = client.post(reverse("accounts:student_major"), {"major": self.graphic.pk})
        self.assertRedirects(r, reverse("surveys:student_dashboard"))

    # ════════════════════════════════════════════════════════════════════
    def test_login_three_steps(self):
        self.login_student(Client())

    def test_login_rejects_wrong_last_name(self):
        r = Client().post(reverse("accounts:student_login"), {
            "last_name": "رضایی",                      # نام خانوادگی غلط
            "national_id": self.student.national_id,
        })
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "با سوابق مدرسه نمی‌خواند")

    def test_login_rejects_invalid_national_id_checksum(self):
        r = Client().post(reverse("accounts:student_login"), {
            "last_name": "احمدی",
            "national_id": "1234567890",               # چک‌سام غلط
        })
        self.assertContains(r, "معتبر نیست")

    def test_login_rejects_wrong_grade(self):
        """گام پایه یک لایه‌ی احراز هویت دوم است، نه فقط یک انتخاب."""
        client = Client()
        client.post(reverse("accounts:student_login"), {
            "last_name": "احمدی", "national_id": self.student.national_id,
        })
        r = client.post(reverse("accounts:student_grade"), {"grade": self.grade11.pk})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "با سوابق شما در مدرسه یکی نیست")

    def test_major_choices_limited_to_grade(self):
        """رشته‌های نمایش‌داده‌شده فقط رشته‌های همان پایه‌اند."""
        anime = Major.objects.create(name="انیمیشن", slug="انیمیشن")
        SchoolMajorOffering.objects.create(
            school=self.school, academic_year=self.year,
            grade=self.grade11, major=anime,      # فقط یازدهم
        )
        client = Client()
        client.post(reverse("accounts:student_login"), {
            "last_name": "احمدی", "national_id": self.student.national_id,
        })
        client.post(reverse("accounts:student_grade"), {"grade": self.grade10.pk})
        r = client.get(reverse("accounts:student_major"))
        self.assertContains(r, "گرافیک")
        self.assertNotContains(r, "انیمیشن")       # در پایه دهم ارائه نمی‌شود

    # ════════════════════════════════════════════════════════════════════
    def test_student_sees_only_own_teachers(self):
        client = Client()
        self.login_student(client)
        r = client.get(reverse("surveys:survey_detail", args=[self.survey.pk]))
        self.assertEqual(r.status_code, 200)

        participation = Participation.objects.get(survey=self.survey,
                                                  student=self.student)
        assignment_ids = set(
            participation.items.values_list("assignment_id", flat=True)
        )
        self.assertIn(self.a_workshop.pk, assignment_ids)
        self.assertIn(self.a_general.pk, assignment_ids)
        # استاد پایه یازدهم نباید باشد
        self.assertNotIn(self.a_other_grade.pk, assignment_ids)
        # مشاور ارزیابی نمی‌شود (تصمیم مدرسه: فقط اساتید)
        self.assertNotIn(self.a_counselor.pk, assignment_ids)

    def test_question_targeting_differs_by_teacher(self):
        """هسته‌ی خواسته: سؤالات هر استاد با توجه به درسش فرق می‌کند."""
        workshop_titles = {g.group.title
                           for g in build_form(self.survey, self.a_workshop).groups}
        general_titles = {g.group.title
                          for g in build_form(self.survey, self.a_general).groups}

        # هنرآموز کارگاهی سؤال تجهیزات می‌گیرد
        self.assertIn("کارگاه و تجهیزات", workshop_titles)
        # دبیر ریاضی نمی‌گیرد — این همان چیزی است که داده را سالم نگه می‌دارد
        self.assertNotIn("کارگاه و تجهیزات", general_titles)
        self.assertIn("دروس عمومی", general_titles)
        self.assertNotIn("دروس عمومی", workshop_titles)
        # هر دو بخش‌های مشترک را دارند
        for titles in (workshop_titles, general_titles):
            self.assertIn("کیفیت تدریس", titles)
            self.assertIn("نظر آزاد", titles)

    def test_administrative_staff_are_not_evaluated(self):
        """
        تصمیم مدرسه: نظرسنجی فقط درباره‌ی اساتید است.

        مدیر، معاونان، سرپرستان و مشاور نباید در فهرست هیچ دانش‌آموزی
        ظاهر شوند — حتی اگر رکورد و تخصیص داشته باشند.
        """
        assignments = TeachingAssignment.objects.for_student(self.enrollment)
        roles = {a.teacher.primary_role for a in assignments}

        self.assertNotIn(StaffRole.COUNSELOR, roles)
        self.assertNotIn(StaffRole.PRINCIPAL, roles)
        self.assertNotIn(StaffRole.DEPUTY_EDUCATION, roles)
        self.assertNotIn(StaffRole.SECTION_SUPERVISOR, roles)
        self.assertNotIn(StaffRole.WORKSHOP_SUPERVISOR, roles)
        # فقط هنرآموز و دبیر
        self.assertTrue(roles)
        self.assertTrue(roles <= {StaffRole.VOCATIONAL_TRAINER,
                                  StaffRole.ACADEMIC_TEACHER})

    def test_question_bank_has_no_administrative_section(self):
        """بانک سؤالات نباید بخشی داشته باشد که کادر اجرایی را هدف بگیرد."""
        for group in self.survey.groups.all():
            overlap = set(group.target_roles or []) & {
                StaffRole.PRINCIPAL, StaffRole.DEPUTY_EDUCATION,
                StaffRole.DEPUTY_CULTURAL, StaffRole.DEPUTY_EXECUTIVE,
                StaffRole.DEPUTY_TECHNICAL, StaffRole.COUNSELOR,
                StaffRole.SECTION_SUPERVISOR, StaffRole.WORKSHOP_SUPERVISOR,
            }
            self.assertFalse(
                overlap,
                f"بخش «{group.title}» کادر اجرایی را هدف گرفته: {overlap}",
            )

    # ════════════════════════════════════════════════════════════════════
    def _answer_payload(self, form, *, workshop_access="true"):
        """
        پاسخ معتبر برای همه‌ی سؤالات قابل‌نمایش می‌سازد.

        سؤالاتی که شرط نمایششان برقرار نیست عمداً پاسخ نمی‌گیرند تا بررسی
        شود که سرور آن‌ها را اجباری نشمارد.
        """
        payload = {}
        gate_pks = set()

        # اول سؤال دروازه‌ای (بله/خیر بدون شرط) را پیدا و پاسخ بده
        for rq in form.all_questions:
            q = rq.question
            if q.type == "yes_no" and not rq.conditions:
                payload[f"q{q.pk}"] = workshop_access
                gate_pks.add(q.pk)

        for rq in form.all_questions:
            q = rq.question
            if q.pk in gate_pks:
                continue
            # شرط را ارزیابی کن: اگر به دروازه وابسته است و مقدار نمی‌خواند، رد کن
            skip = False
            for cond in rq.conditions:
                if cond["src"] in gate_pks and str(cond["val"]) != workshop_access:
                    skip = True
            if skip:
                continue

            if q.type in {"likert", "scale"}:
                payload[f"q{q.pk}"] = str(q.max_value)
            elif q.type == "rating":
                payload[f"q{q.pk}"] = str(q.max_value)
            elif q.type in {"yes_no", "true_false"}:
                payload[f"q{q.pk}"] = "true"
            elif q.type in {"single_choice", "multi_choice", "dropdown"}:
                option = q.options.first()
                if option:
                    payload[f"q{q.pk}"] = option.value
                    if option.requires_detail:
                        payload[f"q{q.pk}_detail"] = "توضیح تستی"
            elif q.type in {"short_text", "long_text"}:
                payload[f"q{q.pk}"] = "متن تستی پاسخ"
        return payload

    def test_submit_evaluation_end_to_end(self):
        client = Client()
        self.login_student(client)
        client.get(reverse("surveys:survey_detail", args=[self.survey.pk]))

        item = ParticipationItem.objects.get(
            participation__student=self.student, assignment=self.a_workshop,
        )
        form = build_form(self.survey, self.a_workshop)
        payload = self._answer_payload(form, workshop_access="true")

        url = reverse("surveys:evaluate", args=[self.survey.pk, item.pk])
        r = client.post(url, payload)
        self.assertRedirects(
            r, reverse("surveys:survey_detail", args=[self.survey.pk])
        )

        item.refresh_from_db()
        self.assertTrue(item.is_submitted)
        self.assertIsNone(item.draft_response_id)   # پیوند قطع شد

        response_set = ResponseSet.objects.get(assignment=self.a_workshop)
        self.assertTrue(response_set.is_complete)
        self.assertGreater(response_set.answers.count(), 0)

        participation = item.participation
        participation.refresh_from_db()
        self.assertEqual(participation.completed_count, 1)

    def test_conditional_questions_not_required_when_hidden(self):
        """
        اگر دانش‌آموز بگوید کارگاه نرفته، سؤالات تجهیزات نباید اجباری باشند.

        بدون این رفتار، فرم غیرقابل ارسال می‌شد و دانش‌آموز گیر می‌کرد.
        """
        client = Client()
        self.login_student(client)
        client.get(reverse("surveys:survey_detail", args=[self.survey.pk]))

        item = ParticipationItem.objects.get(
            participation__student=self.student, assignment=self.a_workshop,
        )
        form = build_form(self.survey, self.a_workshop)
        payload = self._answer_payload(form, workshop_access="false")

        r = client.post(
            reverse("surveys:evaluate", args=[self.survey.pk, item.pk]), payload
        )
        self.assertRedirects(
            r, reverse("surveys:survey_detail", args=[self.survey.pk])
        )
        item.refresh_from_db()
        self.assertTrue(item.is_submitted)

        # سؤال «کیفیت تجهیزات» نباید پاسخی داشته باشد چون نمایش داده نشد
        response_set = ResponseSet.objects.get(assignment=self.a_workshop)
        texts = [a.question.text for a in response_set.answers.select_related("question")]
        self.assertNotIn("تجهیزات کارگاه برای انجام تمرین‌ها کافی بود.", texts)

    def test_missing_required_answer_is_rejected(self):
        client = Client()
        self.login_student(client)
        client.get(reverse("surveys:survey_detail", args=[self.survey.pk]))

        item = ParticipationItem.objects.get(
            participation__student=self.student, assignment=self.a_general,
        )
        r = client.post(
            reverse("surveys:evaluate", args=[self.survey.pk, item.pk]),
            {},                                      # هیچ پاسخی
        )
        self.assertEqual(r.status_code, 200)
        item.refresh_from_db()
        self.assertFalse(item.is_submitted)

    def test_cannot_submit_twice(self):
        client = Client()
        self.login_student(client)
        client.get(reverse("surveys:survey_detail", args=[self.survey.pk]))

        item = ParticipationItem.objects.get(
            participation__student=self.student, assignment=self.a_workshop,
        )
        form = build_form(self.survey, self.a_workshop)
        payload = self._answer_payload(form)
        url = reverse("surveys:evaluate", args=[self.survey.pk, item.pk])

        client.post(url, payload)
        self.assertEqual(ResponseSet.objects.filter(assignment=self.a_workshop).count(), 1)

        client.post(url, payload)     # تلاش دوم
        self.assertEqual(ResponseSet.objects.filter(assignment=self.a_workshop).count(), 1)

    def test_autosave_creates_draft_without_finalizing(self):
        client = Client()
        self.login_student(client)
        client.get(reverse("surveys:survey_detail", args=[self.survey.pk]))

        item = ParticipationItem.objects.get(
            participation__student=self.student, assignment=self.a_workshop,
        )
        form = build_form(self.survey, self.a_workshop)
        first = form.all_questions[0].question

        r = client.post(
            reverse("surveys:autosave", args=[self.survey.pk, item.pk]),
            {f"q{first.pk}": str(first.max_value)},
        )
        self.assertEqual(r.status_code, 200)

        item.refresh_from_db()
        self.assertIsNotNone(item.draft_response_id)   # پیش‌نویس هست
        self.assertFalse(item.is_submitted)            # ولی ارسال نشده
        self.assertFalse(item.draft_response.is_complete)


class AnonymityGuaranteeTest(TestCase):
    """
    ضمانت محرمانگی در سطح ساختار دیتابیس.

    این تست‌ها عمداً به مدل‌ها نگاه می‌کنند نه به ویوها: اگر روزی کسی
    به‌اشتباه یک ForeignKey به دانش‌آموز اضافه کند، باید همین‌جا شکست بخورد.
    """

    def test_response_set_has_no_link_to_student(self):
        field_names = {f.name for f in ResponseSet._meta.get_fields()}
        forbidden = {"student", "participation", "user", "respondent", "enrollment"}
        leaked = field_names & forbidden
        self.assertFalse(
            leaked,
            f"ResponseSet نباید به هویت پاسخ‌دهنده وصل باشد. فیلد(های) نشت: {leaked}",
        )

    def test_answer_has_no_link_to_student(self):
        field_names = {f.name for f in Answer._meta.get_fields()}
        forbidden = {"student", "participation", "user", "respondent"}
        self.assertFalse(field_names & forbidden)

    def test_no_forward_relation_from_responseset_to_identity(self):
        """
        هیچ رابطه‌ی روبه‌جلویی از ResponseSet به هویت پاسخ‌دهنده نباشد.

        بررسی نام فیلد به‌تنهایی کافی نیست؛ یک ForeignKey با هر نام دیگری هم
        می‌تواند همین پیوند را بسازد. پس نوع مقصد بررسی می‌شود.

        رابطه‌های معکوس (مثل draft_owner که از ParticipationItem می‌آید) از
        این بررسی مستثنا هستند: آن‌ها ستونی روی جدول ResponseSet نمی‌سازند و
        پس از ارسال نهایی NULL می‌شوند.
        """
        forbidden = {Student, Participation, ParticipationItem, User}

        for field in ResponseSet._meta.get_fields():
            if not field.concrete or not field.is_relation:
                continue        # رابطه‌ی معکوس — ستونی روی این جدول ندارد
            self.assertNotIn(
                field.related_model, forbidden,
                f"فیلد «{field.name}» مجموعه‌ی پاسخ را به هویت پاسخ‌دهنده وصل "
                f"می‌کند و ضمانت ناشناس‌بودن را می‌شکند.",
            )

    def test_draft_link_is_cleared_on_finalize(self):
        """
        تنها پیوند موقت بین دو شاخه، لحظه‌ی ارسال نهایی قطع می‌شود.

        این همان نقطه‌ای است که پاسخ ناشناس می‌شود؛ اگر این تست بشکند یعنی
        پاسخ‌های ارسال‌شده همچنان قابل ردیابی به دانش‌آموزند.
        """
        province = Province.objects.create(name="تست۲", code="98")
        year = AcademicYear.objects.create(
            label="۱۴۰۵-۱۴۰۶", start_date="2026-09-23",
            end_date="2027-06-21", is_current=True,
        )
        school = School.objects.create(name="تست۲", code="9002",
                                       province=province, city="تست")
        grade = Grade.objects.create(level=10, name="دهم")
        major = Major.objects.create(name="گرافیک", slug="گرافیک")
        classroom = Classroom.objects.create(
            school=school, academic_year=year, grade=grade,
            major=major, label="دهم گرافیک",
        )
        SchoolMajorOffering.objects.create(
            school=school, academic_year=year, grade=grade, major=major,
        )
        teacher = Teacher.objects.create(school=school, last_name="تست")
        course = Course.objects.create(name="درس تست", kind=CourseKind.GENERAL)
        assignment = TeachingAssignment.objects.create(
            school=school, academic_year=year, teacher=teacher,
            course=course, grade=grade,
        )
        survey = Survey.objects.create(
            title="تست", school=school, academic_year=year,
            status=Survey.Status.ACTIVE,
        )
        student = Student.objects.create(
            national_id=valid_national_id(987654321),
            first_name="تست", last_name="تستی", school=school,
        )
        enrollment = StudentEnrollment.objects.create(
            student=student, academic_year=year, school=school,
            grade=grade, major=major, classroom=classroom,
        )
        participation = Participation.objects.create(
            survey=survey, student=student, enrollment=enrollment,
        )
        response_set = ResponseSet.objects.create(
            survey=survey, assignment=assignment, grade=grade, major=major,
        )
        item = ParticipationItem.objects.create(
            participation=participation, assignment=assignment,
            draft_response=response_set,
        )

        # پیش از ارسال: پیوند برقرار است تا دانش‌آموز بتواند ادامه دهد
        self.assertEqual(item.draft_response_id, response_set.pk)

        response_set.finalize()

        item.refresh_from_db()
        self.assertIsNone(item.draft_response_id)   # ← مرز ناشناس‌شدن
        self.assertTrue(item.is_submitted)
        # و از سمت پاسخ هم راهی به مشارکت نمانده
        self.assertFalse(
            ParticipationItem.objects.filter(draft_response=response_set).exists()
        )

    def test_submitted_at_is_rounded_to_hour(self):
        """زمان ارسال گِرد می‌شود تا با زمان ورود قابل تطبیق نباشد."""
        province = Province.objects.create(name="تست", code="99")
        year = AcademicYear.objects.create(
            label="۱۴۰۴-۱۴۰۵", start_date="2025-09-23",
            end_date="2026-06-21", is_current=True,
        )
        school = School.objects.create(name="تست", code="9001",
                                       province=province, city="تست")
        grade = Grade.objects.create(level=10, name="دهم")
        major = Major.objects.create(name="گرافیک", slug="گرافیک")
        teacher = Teacher.objects.create(school=school, last_name="تست")
        course = Course.objects.create(name="درس تست", kind=CourseKind.GENERAL)
        assignment = TeachingAssignment.objects.create(
            school=school, academic_year=year, teacher=teacher,
            course=course, grade=grade,
        )
        survey = Survey.objects.create(
            title="تست", school=school, academic_year=year,
            status=Survey.Status.ACTIVE,
        )
        response_set = ResponseSet.objects.create(
            survey=survey, assignment=assignment, grade=grade, major=major,
        )
        response_set.finalize()
        response_set.refresh_from_db()

        self.assertEqual(response_set.submitted_at.minute, 0)
        self.assertEqual(response_set.submitted_at.second, 0)
        self.assertEqual(response_set.submitted_at.microsecond, 0)
