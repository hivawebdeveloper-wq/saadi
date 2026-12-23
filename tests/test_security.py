"""
تست‌های امنیت — فاز J.

سه قاعده اینجا محافظت می‌شود:

  ۱. **نقش حساس بدون کد وارد نمی‌شود.** تست می‌سنجد که رمز درست
     به‌تنهایی نشست احرازشده نمی‌سازد.
  ۲. **کد خام هیچ‌جا ذخیره نمی‌شود.** فقط هشش در دیتابیس است.
  ۳. **فایل بارگذاری‌شده از پویشگر عبور می‌کند** و پویشگرِ منفی، فایل
     را واقعاً رد می‌کند — نه اینکه فقط هشدار بدهد.
"""

from __future__ import annotations

import datetime

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts import otp
from apps.accounts.models import LoginChallenge, User
from apps.core.scanning import (
    NoScanBackend,
    RejectAllBackend,
    get_scan_backend,
    scan_or_reject,
)
from apps.schools.models import Province, School

PASSWORD = "pw-test-12345"


class SecurityFixture(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.province = Province.objects.create(name="خراسان رضوی", code="09")
        cls.school = School.objects.create(
            name="هنرستان سعدی", code="1001",
            province=cls.province, city="مشهد")

        cls.principal = User.objects.create_user(
            username="modir", password=PASSWORD,
            role=User.Role.PRINCIPAL, school=cls.school,
            mobile="09120000001")
        cls.teacher = User.objects.create_user(
            username="moalem", password=PASSWORD,
            role=User.Role.TEACHER, school=cls.school,
            mobile="09120000002")
        cls.finance = User.objects.create_user(
            username="mali", password=PASSWORD,
            role=User.Role.FINANCE_OFFICER, school=cls.school,
            mobile="09120000003")


# ═══════════════════════════════════════════════════════════════════════════
# ورود دومرحله‌ای
# ═══════════════════════════════════════════════════════════════════════════

@override_settings(OTP_ENABLED=True,
                   SMS_BACKEND="apps.comms.channels.LoggingSmsBackend")
class TwoStepLoginTest(SecurityFixture):

    def test_sensitive_roles_need_the_second_step(self):
        for user in (self.principal, self.finance):
            with self.subTest(role=user.role):
                self.assertTrue(otp.is_required_for(user))

    def test_teacher_does_not_need_the_second_step(self):
        """
        مرحله‌ی دوم برای همه، سامانه را امن‌تر نمی‌کند — ناکارآمد می‌کند.
        معلمی که روزی چند بار حضور ثبت می‌کند، راه میان‌بر پیدا می‌کند.
        """
        self.assertFalse(otp.is_required_for(self.teacher))

    def test_user_without_mobile_is_not_locked_out(self):
        """
        ⚠ معامله‌ی آگاهانه: بدون شماره، مرحله‌ی دوم اجرا نمی‌شود. اگر
        اجبارش کنیم، مدیری که شماره‌اش ثبت نشده از سامانه‌ی خودش بیرون
        می‌ماند و کسی نیست که بازش کند.
        """
        self.principal.mobile = ""
        self.assertFalse(otp.is_required_for(self.principal))

    def test_correct_password_alone_does_not_log_in(self):
        """⚠ قلب این فاز: رمز درست، نشست احرازشده نمی‌سازد."""
        response = self.client.post(
            reverse("accounts:staff_login"),
            {"username": "modir", "password": PASSWORD})

        self.assertRedirects(response, reverse("accounts:staff_verify"))
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertEqual(LoginChallenge.objects.count(), 1)

    def test_correct_code_completes_the_login(self):
        self.client.post(reverse("accounts:staff_login"),
                         {"username": "modir", "password": PASSWORD})
        code = self._code_for(self.principal)

        response = self.client.post(reverse("accounts:staff_verify"),
                                    {"code": code})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(int(self.client.session["_auth_user_id"]),
                         self.principal.pk)

    def test_wrong_code_does_not_log_in(self):
        self.client.post(reverse("accounts:staff_login"),
                         {"username": "modir", "password": PASSWORD})
        response = self.client.post(reverse("accounts:staff_verify"),
                                    {"code": "000000"})
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_code_burns_after_too_many_attempts(self):
        """
        پس از سقف تلاش، کد می‌سوزد — حتی اگر بعداً کد درست وارد شود.
        وگرنه مهاجم می‌توانست بی‌نهایت بار حدس بزند.
        """
        self.client.post(reverse("accounts:staff_login"),
                         {"username": "modir", "password": PASSWORD})
        code = self._code_for(self.principal)

        for _ in range(LoginChallenge.MAX_ATTEMPTS):
            self.client.post(reverse("accounts:staff_verify"),
                             {"code": "000000"})

        self.client.post(reverse("accounts:staff_verify"), {"code": code})
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_expired_code_is_rejected(self):
        challenge = otp.issue(self.principal)
        LoginChallenge.objects.filter(pk=challenge.pk).update(
            expires_at=timezone.now() - datetime.timedelta(seconds=1))
        challenge.refresh_from_db()
        self.assertFalse(challenge.is_usable)

    def test_raw_code_is_never_stored(self):
        """⚠ اگر نسخه‌ی پشتیبان درز کند، کدهای در جریان بی‌اثرند."""
        challenge = otp.issue(self.principal)
        code = self._code_for(self.principal)

        self.assertNotIn(code, challenge.code_hash)
        self.assertEqual(challenge.code_hash,
                         LoginChallenge.hash_code(code))

    def test_verify_page_masks_the_mobile(self):
        """صفحه‌ی گام دوم پیش از احراز کامل است؛ شماره نباید کامل بیاید."""
        self.client.post(reverse("accounts:staff_login"),
                         {"username": "modir", "password": PASSWORD})
        body = self.client.get(reverse("accounts:staff_verify")).content.decode()

        self.assertNotIn("09120000001", body)
        self.assertNotIn("۰۹۱۲۰۰۰۰۰۰۱", body)
        self.assertIn("***", body)

    def test_verify_without_a_pending_login_goes_back(self):
        """بازدید مستقیم از گام دوم نباید چیزی لو بدهد."""
        response = self.client.get(reverse("accounts:staff_verify"))
        self.assertRedirects(response, reverse("accounts:staff_login"))

    def test_resend_is_rate_limited(self):
        otp.issue(self.principal)
        self.assertFalse(otp.can_resend(self.principal))

    @override_settings(OTP_ENABLED=False)
    def test_disabled_setting_skips_the_second_step(self):
        """برای توسعه و تست؛ در بهره‌برداری روشن می‌ماند."""
        self.assertFalse(otp.is_required_for(self.principal))
        response = self.client.post(
            reverse("accounts:staff_login"),
            {"username": "modir", "password": PASSWORD})
        self.assertEqual(response.status_code, 302)
        self.assertIn("_auth_user_id", self.client.session)

    def _code_for(self, user) -> str:
        """
        کد خام از لاگ خوانده نمی‌شود؛ با همان هش بازسازی می‌شود.

        تست عمداً کد را از سامانه نمی‌گیرد — چون سامانه نگهش نمی‌دارد و
        همین تضمین است. در عوض شش‌رقمی‌ها آزموده می‌شوند، که فقط در
        تست ممکن است و در عمل محدودیت تلاش جلویش را می‌گیرد.
        """
        challenge = user.login_challenges.first()
        for candidate in range(1_000_000):
            code = f"{candidate:06d}"
            if LoginChallenge.hash_code(code) == challenge.code_hash:
                return code
        raise AssertionError("کد بازسازی نشد.")


# ═══════════════════════════════════════════════════════════════════════════
# پویش فایل
# ═══════════════════════════════════════════════════════════════════════════

class UploadScanTest(TestCase):

    def _file(self):
        return SimpleUploadedFile("note.pdf", b"%PDF-1.4 ...",
                                  content_type="application/pdf")

    @override_settings(UPLOAD_SCAN_BACKEND="apps.core.scanning.NoScanBackend")
    def test_default_accepts_but_marks_as_unscanned(self):
        """
        پذیرشِ بی‌صدا بد است: کارمند باید بداند فایلی که باز می‌کند
        پویش نشده.
        """
        result = scan_or_reject(self._file())
        self.assertTrue(result.clean)
        self.assertFalse(result.scanned)

    @override_settings(UPLOAD_SCAN_BACKEND="apps.core.scanning.RejectAllBackend")
    def test_reject_all_backend_actually_rejects(self):
        with self.assertRaises(ValidationError):
            scan_or_reject(self._file())

    @override_settings(UPLOAD_SCAN_BACKEND="apps.core.scanning.NoSuchScanner")
    def test_misconfigured_scanner_fails_closed(self):
        """
        ⚠ پیکربندی غلطِ پویشگر نباید بی‌صدا به «بدون پویش» برگردد.
        مدرسه‌ای که پویشگر تنظیم کرده، انتظار پویش دارد.
        """
        self.assertIsInstance(get_scan_backend(), RejectAllBackend)

    @override_settings(UPLOAD_SCAN_BACKEND="")
    def test_empty_setting_means_no_scanner(self):
        self.assertIsInstance(get_scan_backend(), NoScanBackend)

    def test_none_upload_is_not_an_error(self):
        result = scan_or_reject(None)
        self.assertTrue(result.clean)
        self.assertFalse(result.scanned)

    @override_settings(UPLOAD_SCAN_BACKEND="apps.core.scanning.RejectAllBackend")
    def test_project_upload_path_goes_through_the_scanner(self):
        """⚠ اگر کسی روزی scan_or_reject را از این مسیر بردارد، می‌شکند."""
        from apps.projects.uploads import validate_upload

        upload = SimpleUploadedFile(
            "work.png", b"\x89PNG\r\n\x1a\n" + b"0" * 64,
            content_type="image/png")
        with self.assertRaises(ValidationError):
            validate_upload(upload, family="image")
