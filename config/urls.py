"""
نقشه‌ی آدرس‌ها.

تفکیک مسیرها بر اساس مخاطب:
    /            → دانش‌آموز (نظرسنجی‌ها)
    /ورود/       → احراز هویت
    /پنل/        → پنل کارکنان: کادر مدرسه، دانش‌آموزان، ساخت نظرسنجی
    /گزارش/      → گزارش‌های مدیر مدرسه و اداره کل
    /مدیریت/     → پنل خام جنگو (فقط برای مدیر سامانه)

⚠ /پنل/ در برابر /مدیریت/
   تا پیش از این، کارکنان مدرسه برای مدیریت کادر و ساخت نظرسنجی به پنل
   پیش‌فرض جنگو (/مدیریت/) فرستاده می‌شدند. بازخورد مدرسه این بود که آن
   صفحه‌ها «ترکیبی از وردپرس و SQL» به نظر می‌رسند و کاربر گیج می‌شود —
   که درست است: پنل جنگو ابزار توسعه‌دهنده است، نه رابط کاربر نهایی.
   جدول‌هایش نام فیلدهای دیتابیس را نشان می‌دهند، فرم‌هایش همه‌ی فیلدها را
   یک‌جا می‌ریزند و هیچ مسیر کاری (workflow) ندارند.

   /پنل/ رابط اختصاصی و فارسی همین کارها است. /مدیریت/ دست‌نخورده باقی
   می‌ماند چون برای عیب‌یابی و کارهای نادرِ سطح‌پایین لازم است، ولی هیچ
   لینکی در رابط کاربری به آن اشاره نمی‌کند.

مسیرها فارسی‌اند چون دانش‌آموزان و کارکنان مدرسه آدرس را می‌خوانند و تایپ
می‌کنند؛ جنگو با SlugField(allow_unicode) و مسیرهای یونیکد کار می‌کند.
"""

from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path
from django.views.generic import RedirectView

admin.site.site_header = "سامانه نظرسنجی سمپاد"
admin.site.site_title = "سمپاد"
admin.site.index_title = "مدیریت سامانه"

urlpatterns = [
    path("پنل/", include("apps.panel.urls")),
    # پنل مخاطبان: دانش‌آموز، ولی و معلم — هرکدام فقط داده‌ی خودش
    path("من/", include("apps.portal.urls")),
    # هسته‌ی آموزشی: برنامه، تقویم، حضور و غیاب، مرخصی
    path("آموزش/", include("apps.academics.urls")),
    # آزمون آنلاین: بانک سؤال، برگزاری، تصحیح، تحلیل
    path("آزمون/", include("apps.exams.urls")),
    # نمرات و کارنامه
    path("نمرات/", include("apps.grades.urls")),
    # تمرین، پروژه، تیم، کارگاه، کارآموزی و نمونه‌کار
    path("پروژه/", include("apps.projects.urls")),
    # ارتباطات: اطلاعیه، اعلان، پیام‌رسان، کلاس آنلاین، رضایت‌نامه
    path("ارتباطات/", include("apps.comms.urls")),
    # دستیار آموزشی — پرسش درسی و راهنمای سامانه
    path("دستیار/", include("apps.assistant.urls")),
    # امور مالی و حسابرسی: شهریه و اقساط، پرداخت، هزینه، دفتر و گزارش
    path("مالی/", include("apps.finance.urls")),
    # ⚠ نظرسنجی از ریشه به پیشوند خودش منتقل شد تا سایت عمومی در / بنشیند.
    # آدرس‌های قدیمی با RedirectView پایین‌تر زنده می‌مانند، چون روی
    # کاغذهای توزیع‌شده در مدرسه همان آدرس نوشته شده است.
    path("نظرسنجی/", include("apps.surveys.urls")),
    path("ورود/", include("apps.accounts.urls")),
    path("گزارش/", include("apps.reports.urls")),
    path("مدیریت/", admin.site.urls),
    # میان‌بر لاتین برای کسانی که نمی‌توانند فارسی تایپ کنند
    path("login/", RedirectView.as_view(pattern_name="accounts:student_login")),
    path("panel/", RedirectView.as_view(pattern_name="panel:dashboard")),
    path("admin/", RedirectView.as_view(url="/مدیریت/")),
    path("reports/", RedirectView.as_view(pattern_name="reports:home")),
    path("surveys/", RedirectView.as_view(pattern_name="surveys:student_dashboard")),
    # سایت عمومی — عمداً آخرین include، چون ریشه را می‌گیرد و هر مسیری که
    # بالاتر تطبیق نخورد به آن می‌رسد.
    path("", include("apps.website.urls")),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
