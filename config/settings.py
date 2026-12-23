"""
تنظیمات پروژه «سامانه نظرسنجی سمپاد»

ساختار چندمدرسه‌ای/چنداستانی از ابتدا در نظر گرفته شده است؛ فاز اول روی
هنرستان سمپاد سعدی اجرا می‌شود ولی هیچ فرضی به «تک‌مدرسه بودن» در مدل‌ها نیست.
"""

import os
import sys
from pathlib import Path

import environ

BASE_DIR = Path(__file__).resolve().parent.parent

env = environ.Env(
    DEBUG=(bool, False),
    ALLOWED_HOSTS=(list, ["localhost", "127.0.0.1"]),
    CSRF_TRUSTED_ORIGINS=(list, []),
    DATABASE_URL=(str, f"sqlite:///{BASE_DIR / 'db.sqlite3'}"),
    SECRET_KEY=(str, "django-insecure-dev-only-change-me-in-production"),
)
environ.Env.read_env(BASE_DIR / ".env")

SECRET_KEY = env("SECRET_KEY")
DEBUG = env("DEBUG")
ALLOWED_HOSTS = env("ALLOWED_HOSTS")
CSRF_TRUSTED_ORIGINS = env("CSRF_TRUSTED_ORIGINS")

# کلید مستقل برای هش‌کردن کد ملی (جدا از SECRET_KEY تا چرخش SECRET_KEY
# باعث از کار افتادن ورود دانش‌آموزان نشود)
NATIONAL_ID_HMAC_KEY = env("NATIONAL_ID_HMAC_KEY", default=SECRET_KEY)

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
    # third-party
    "rest_framework",
    "django_jalali",
    # local
    "apps.core",
    "apps.accounts",
    "apps.schools",
    "apps.teachers",
    "apps.surveys",
    "apps.responses",
    "apps.reports",
    "apps.panel",
    "apps.portal",
    "apps.academics",
    "apps.exams",
    "apps.grades",
    "apps.projects",
    "apps.comms",
    "apps.assistant",
    "apps.finance",
    "apps.website",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.locale.LocaleMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "apps.core.context_processors.branding",
                # منوی کشویی در base.html است، پس در هر صفحه لازم می‌شود
                "apps.panel.navigation.navigation",
                # خانه، بازگشت و نوار مسیر را خودکار می‌سازد تا هیچ صفحه‌ای
                # بدون راه خروج نماند — حتی اگر ویو چیزی نفرستد.
                "apps.panel.navigation.chrome",
            ],
            "builtins": [
                "apps.core.templatetags.fa",
                "apps.core.templatetags.icons",
                "apps.panel.templatetags.panel_tags",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

DATABASES = {"default": env.db("DATABASE_URL")}
DATABASES["default"].setdefault("ATOMIC_REQUESTS", False)

AUTH_USER_MODEL = "accounts.User"

# فقط ModelBackend.
#
# ⚠ اینجا قبلاً یک StudentNationalIdBackend هم بود که در صدر فهرست می‌نشست
# و هر دو متدش (authenticate و get_user) همیشه None برمی‌گرداندند — یعنی
# کاملاً بی‌کار بود. حذف شد، چون نه‌فقط بی‌فایده بود بلکه تله می‌ساخت:
#
#   • django.test.Client.force_login بدون آرگومان backend، اولین عضو همین
#     فهرست را در نشست ذخیره می‌کند. چون get_user آن None برمی‌گرداند،
#     نشست هیچ‌وقت بازیابی نمی‌شد و هر درخواستِ تست به صفحه‌ی ورود تغییر
#     مسیر می‌داد — با پیام مبهم «302 != 200».
#   • در بهره‌برداری پنهان می‌ماند، چون authenticate() زنجیره را ادامه
#     می‌دهد و ModelBackend کار را انجام می‌دهد.
#
# ورود دانش‌آموز هیچ ربطی به auth جنگو ندارد: شناسه‌اش مستقیم در session
# ذخیره می‌شود (apps/accounts/session.py) چون دانش‌آموز رکورد User نیست.
AUTHENTICATION_BACKENDS = [
    "django.contrib.auth.backends.ModelBackend",
]

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
     "OPTIONS": {"min_length": 8}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# ── بومی‌سازی ─────────────────────────────────────────────────────────────────
LANGUAGE_CODE = "fa-ir"
TIME_ZONE = "Asia/Tehran"
USE_I18N = True
USE_TZ = True
USE_THOUSAND_SEPARATOR = True
LOCALE_PATHS = [BASE_DIR / "locale"]

# ── فایل‌های استاتیک و رسانه ─────────────────────────────────────────────────
STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]
MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "media"

# ذخیره‌سازی فایل‌های استاتیک.
#
# نسخه‌ی Manifest نام فایل‌ها را hash می‌کند (cache busting) ولی نیاز دارد
# collectstatic از قبل اجرا شده باشد. جنگو هنگام اجرای تست DEBUG را به‌اجبار
# False می‌کند، پس بدون این تشخیص، هر تستی که قالب رندر کند با خطای
# «Missing staticfiles manifest entry» می‌شکند — چیزی که نگهدارنده‌ی بعدی
# سامانه را بی‌دلیل سردرگم می‌کند.
_RUNNING_TESTS = "test" in sys.argv or "PYTEST_CURRENT_TEST" in os.environ

STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": (
            "django.contrib.staticfiles.storage.StaticFilesStorage"
            if (DEBUG or _RUNNING_TESTS)
            else "whitenoise.storage.CompressedManifestStaticFilesStorage"
        )
    },
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# ── نشست و امنیت ────────────────────────────────────────────────────────────
LOGIN_URL = "accounts:student_login"
LOGIN_REDIRECT_URL = "surveys:student_dashboard"
LOGOUT_REDIRECT_URL = "accounts:student_login"

SESSION_COOKIE_AGE = 60 * 60 * 3          # ۳ ساعت؛ کافی برای تکمیل نظرسنجی
SESSION_EXPIRE_AT_BROWSER_CLOSE = False
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_HTTPONLY = True
CSRF_COOKIE_HTTPONLY = False               # لازم برای ارسال هدر CSRF توسط HTMX

X_FRAME_OPTIONS = "DENY"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"

if not DEBUG:
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_SSL_REDIRECT = env("SECURE_SSL_REDIRECT", default=True)
    SECURE_HSTS_SECONDS = 60 * 60 * 24 * 30
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.SessionAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 50,
}

# ── برندینگ (در صورت نیاز از .env قابل تغییر) ────────────────────────────────
# ⚠ هویت سامانه متعلق به **خودِ هنرستان** است، نه سازمان بالادستی.
#
# نسخه‌ی اول «سازمان ملی پرورش استعدادهای درخشان» را به‌عنوان نام اصلی
# در سرصفحه و پاصفحه می‌گذاشت. این غلط بود: سامانه برای هنرستان سعدی
# ساخته می‌شود و مخاطبش دانش‌آموز، ولی و کادر همین هنرستان است. نام
# سازمان به‌عنوان وابستگی در پاصفحه می‌ماند، نه به‌عنوان صاحب سامانه.
BRANDING = {
    "ORGANIZATION": "هنرستان استعدادهای درخشان سعدی",
    "ORGANIZATION_SHORT": "هنرستان سعدی",
    "SYSTEM_NAME": "سامانه جامع آموزشی",
    "DEFAULT_SCHOOL": "هنرستان استعدادهای درخشان سعدی",
    # وابستگی سازمانی — در پاصفحه، ریزتر از نام هنرستان
    "PARENT_ORGANIZATION": "سازمان ملی پرورش استعدادهای درخشان",
    "SUPPORT_CONTACT": env("SUPPORT_CONTACT", default=""),
}

# ── پیامک ───────────────────────────────────────────────────────────────────
#
# پنل پیامک انتخابِ مدرسه است و ممکن است عوض شود. به‌جای اتصال مستقیم،
# یک بک‌اند از اینجا انتخاب می‌شود (apps/comms/channels.py).
#
# پیش‌فرض در توسعه: فقط در لاگ می‌نویسد و واقعاً چیزی نمی‌فرستد، پس
# همه‌ی منطق (صف، خطا، گزارش) قابل آزمایش است.
# پیش‌فرض در بهره‌برداری: خاموش — تا مدرسه حساب واقعی تنظیم کند. خاموشِ
# صریح بهتر از ارسال‌نشدنِ بی‌صدا است.
SMS_BACKEND = env(
    "SMS_BACKEND",
    default=("apps.comms.channels.LoggingSmsBackend" if DEBUG
             else "apps.comms.channels.DisabledSmsBackend"),
)

# ── دستیار هوش مصنوعی ───────────────────────────────────────────────────────
#
# ⚠ کلید فقط از محیط خوانده می‌شود و هرگز در مخزن نمی‌آید. به قالب،
# جاوااسکریپت یا پاسخ API هم نمی‌رسد؛ مرورگر فقط با endpoint خودِ سامانه
# حرف می‌زند. اگر کلید به کلاینت برود، هر دانش‌آموزی می‌تواند با حساب
# مدرسه هزینه بسازد.
#
# ⚠ مدل قابل تعویض است: انتخاب مدل یک تصمیم مدرسه است، نه یک ثابت کد.
ASSISTANT_API_KEY = env("ASSISTANT_API_KEY", default="")
ASSISTANT_MODEL = env("ASSISTANT_MODEL", default="claude-sonnet-5-5")
ASSISTANT_MAX_TOKENS = env.int("ASSISTANT_MAX_TOKENS", default=900)
ASSISTANT_TIMEOUT = env.int("ASSISTANT_TIMEOUT", default=30)

# در نبودِ کلید، بک‌اند خاموش است و صریح می‌گوید «پیکربندی نشده» —
# بهتر از خطای مبهم شبکه که پشتیبانی مدرسه را دنبال نخود سیاه می‌فرستد.
ASSISTANT_BACKEND = env(
    "ASSISTANT_BACKEND",
    default=("apps.assistant.backends.AnthropicBackend" if ASSISTANT_API_KEY
             else "apps.assistant.backends.DisabledBackend"),
)

# ── ورود دومرحله‌ای ────────────────────────────────────────
#
# فقط برای نقش‌های حساس (مدیر، معاونان، مسئول مالی، حسابرس و
# مدیر سامانه) و فقط وقتی شماره‌ی موبایل ثبت شده باشد.
# دلیل تفصیلی در apps/accounts/otp.py آمده است.
#
# ⚠ خاموش کردنش فقط برای توسعه و تست است؛ در بهره‌برداری روشن
# بماند.
OTP_ENABLED = env.bool("OTP_ENABLED", default=not DEBUG)

# ── پویش فایل‌های بارگذاری‌شده ─────────────────────────────────
#
# پیش‌فرض NoScanBackend است: فایل را می‌پذیرد ولی در لاگ می‌نویسد
# که پویشی انجام نشد. اگر مدرسه ClamAV دارد:
#     UPLOAD_SCAN_BACKEND=apps.core.scanning.ClamAvBackend
# و اگر سیاستش «فایل پویش‌نشده پذیرفته نمی‌شود» است:
#     UPLOAD_SCAN_BACKEND=apps.core.scanning.RejectAllBackend
#
# ⚠ اعتبارسنجی پسوند، حجم و امضای بایتی مستقل از این تنظیم است و
# همیشه اجرا می‌شود.
UPLOAD_SCAN_BACKEND = env("UPLOAD_SCAN_BACKEND",
                          default="apps.core.scanning.NoScanBackend")
CLAMSCAN_PATH = env("CLAMSCAN_PATH", default="")
SCAN_TIMEOUT = env.int("SCAN_TIMEOUT", default=60)

# ── اجرای کد سؤالات کدنویسی ──────────────────────────────
#
# ⚠ پیش‌فرض خاموش است و این عمدی است: کدی که دانش‌آموز وسط
# آزمون می‌نویسد باید دشمن فرض شود. تا وقتی محیط جداشده‌ی
# واقعی نباشد، سؤال کدنویسی دستی تصحیح می‌شود. اجرای کد روی
# همان پروسه‌ی جنگو «میان‌بر» نیست، فاجعه است.
#
# برای روشن کردن روی سروری که داکر دارد:
#     EXAM_CODE_RUNNER=apps.exams.sandbox.DockerRunner
EXAM_CODE_RUNNER = env("EXAM_CODE_RUNNER",
                       default="apps.exams.sandbox.DisabledRunner")
EXAM_CODE_IMAGE = env("EXAM_CODE_IMAGE", default="python:3.12-alpine")
EXAM_CODE_TIMEOUT = env.int("EXAM_CODE_TIMEOUT", default=5)
EXAM_CODE_MEMORY = env("EXAM_CODE_MEMORY", default="128m")
EXAM_CODE_CPUS = env("EXAM_CODE_CPUS", default="0.5")
EXAM_CODE_PIDS = env.int("EXAM_CODE_PIDS", default=64)
DOCKER_PATH = env("DOCKER_PATH", default="")

# ── درگاه پرداخت ────────────────────────────────────────────────────────────
#
# هیچ نام شرکتی در کد نیست؛ تعویض درگاه فقط یک تنظیم است. پیش‌فرض، درگاه
# توسعه است که هیچ تماس شبکه‌ای نمی‌گیرد — پس همه‌ی منطق پرداخت (سند،
# تأیید، رسید) بدون حساب تجاری قابل آزمایش است.
FINANCE_PAYMENT_GATEWAY = env(
    "FINANCE_PAYMENT_GATEWAY", default="apps.finance.gateways.DevGateway")

# کانال یادآوری اقساط.
#
# ⚠ یادآوری فقط **صف** می‌شود؛ ارسال واقعی کار این تنظیم است و پیش‌فرضش
# فقط در لاگ می‌نویسد. اتصالش به پیامک، تصمیم آگاهانه‌ی مدرسه است، نه
# پیش‌فرض خاموشِ سامانه: پیام مالی به ولی باید محترمانه و قابل تنظیم بماند.
FINANCE_REMINDER_CHANNEL = env(
    "FINANCE_REMINDER_CHANNEL",
    default="apps.finance.reminders.LoggingChannel")

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "verbose": {"format": "{levelname} {asctime} {name} {message}", "style": "{"},
    },
    "handlers": {
        "console": {"class": "logging.StreamHandler", "formatter": "verbose"},
    },
    "root": {"handlers": ["console"], "level": "INFO"},
    "loggers": {
        # رد پای عملیات حساس (ورود، ارسال پاسخ، تغییر پایه)
        "sampad.audit": {"handlers": ["console"], "level": "INFO", "propagate": False},
    },
}
