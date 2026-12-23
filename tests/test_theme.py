"""
تست‌های تم و دارایی‌های ظاهری.

این تست‌ها چیزهایی را نگه می‌دارند که شکستن‌شان بی‌صدا است: فونت نصب‌نشده،
توکن بازنویسی‌نشده در حالت تاریک، یا دو بلوک پالت که با هم ناهمگام شده‌اند.
هیچ‌کدام خطای زمان اجرا تولید نمی‌کنند — فقط ظاهر خراب می‌شود و تا وقتی
کسی با چشم نبیند، معلوم نمی‌شود. پس باید تست داشته باشند.
"""

from __future__ import annotations

import re
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

STATIC = Path(settings.BASE_DIR) / "static"
THEME_CSS = (STATIC / "css" / "theme.css").read_text(encoding="utf-8")
APP_CSS = (STATIC / "css" / "app.css").read_text(encoding="utf-8")


def _declarations(block: str) -> dict[str, str]:
    """توکن‌های --x: y را از یک بلوک CSS بیرون می‌کشد (کامنت‌ها نادیده)."""
    no_comments = re.sub(r"/\*.*?\*/", "", block, flags=re.S)
    return {
        name: value.strip()
        for name, value in re.findall(r"(--[\w-]+)\s*:\s*([^;]+);", no_comments)
    }


def _block(selector_pattern: str) -> str:
    """بدنه‌ی اولین قاعده‌ای که سلکتورش با الگو می‌خورد."""
    match = re.search(selector_pattern + r"\s*\{(.*?)\n\s*\}", THEME_CSS, re.S)
    assert match, f"بلوک پیدا نشد: {selector_pattern}"
    return match.group(1)


class FontAssetTest(SimpleTestCase):
    """
    فونت‌ها واقعاً روی دیسک باشند.

    این تست به‌خاطر یک اشکال واقعی نوشته شد: @font-face‌ها در theme.css
    نوشته شده بودند ولی پوشه‌ی static/fonts/ هیچ‌وقت ساخته نشده بود، پس
    کل سامانه با Tahoma رندر می‌شد و هیچ خطایی هم نمی‌داد.
    """

    def test_declared_font_files_exist(self):
        declared = re.findall(r'url\("\.\./fonts/([^"]+)"\)', THEME_CSS)
        self.assertTrue(declared, "هیچ @font-face‌ای در theme.css اعلام نشده.")

        for filename in declared:
            path = STATIC / "fonts" / filename
            self.assertTrue(
                path.exists(),
                f"فونت «{filename}» در CSS اعلام شده ولی فایلش موجود نیست "
                f"({path}). سامانه بی‌صدا به Tahoma برمی‌گردد.",
            )
            self.assertGreater(path.stat().st_size, 10_000,
                               f"فونت «{filename}» ناقص یا خالی است.")

    def test_font_licence_is_shipped(self):
        """وزیرمتن با پروانه‌ی SIL OFL منتشر شده؛ متن پروانه باید همراهش باشد."""
        self.assertTrue((STATIC / "fonts" / "Vazirmatn-OFL.txt").exists())

    def test_preloaded_font_is_one_that_exists(self):
        base = Path(settings.BASE_DIR) / "templates" / "base.html"
        html = base.read_text(encoding="utf-8")
        for name in re.findall(r"rel=\"preload\".*?fonts/([\w.-]+)' ", html, re.S):
            self.assertTrue((STATIC / "fonts" / name).exists(),
                            f"فونت preload‌شده «{name}» وجود ندارد.")


class DarkPaletteTest(SimpleTestCase):
    """
    حالت تاریک کامل و همگام باشد.

    پالت تاریک دو بار در theme.css نوشته شده (یک‌بار برای @media و یک‌بار
    برای data-theme) چون CSS راهی برای ادغام‌شان ندارد. این تست‌ها جلوی
    ناهمگام‌شدن و جا‌افتادن توکن را می‌گیرند.
    """

    def test_dark_palette_blocks_match(self):
        """دو بلوک پالت تاریک باید مقادیر یکسانی داشته باشند."""
        auto = _declarations(_block(r':root:not\(\[data-theme="light"\]\)'))
        manual = _declarations(_block(r':root\[data-theme="dark"\]'))

        self.assertTrue(auto, "بلوک @media خالی است.")
        self.assertEqual(
            set(auto), set(manual),
            "فهرست توکن‌های دو بلوک حالت تاریک یکی نیست:\n"
            f"  فقط در @media: {sorted(set(auto) - set(manual))}\n"
            f"  فقط در data-theme: {sorted(set(manual) - set(auto))}",
        )
        differing = {k: (auto[k], manual[k]) for k in auto if auto[k] != manual[k]}
        self.assertFalse(
            differing,
            "مقدار این توکن‌ها بین دو بلوک حالت تاریک فرق دارد "
            f"(هر تغییری باید در هر دو اعمال شود): {differing}",
        )

    def test_every_colour_token_app_css_uses_is_overridden_for_dark(self):
        """
        هر توکن رنگی که app.css مستقیم استفاده می‌کند باید نسخه‌ی تاریک داشته باشد.

        این تست به‌خاطر یک اشکال واقعی نوشته شد: ‏--gray-150 بازنویسی نشده
        بود، پس .badge--todo در حالت تاریک پس‌زمینه‌ی روشن با متن روشن
        می‌گرفت و کاملاً نامرئی می‌شد. همین برای --ok-700 و --err-700 هم
        صادق بود (متن تیره روی کادر تیره).
        """
        used = set(re.findall(r"var\((--[\w-]+)\)", APP_CSS))
        # فقط رمپ‌های رنگی خام؛ نقش‌های معنایی مثل --text خودشان بازنویسی شده‌اند
        ramps = ("--gray-", "--teal-", "--ok-", "--warn-", "--err-",
                 "--accent-", "--brand-")
        colour_tokens = {t for t in used if t.startswith(ramps)}

        dark = set(_declarations(_block(r':root\[data-theme="dark"\]')))
        missing = sorted(colour_tokens - dark)

        self.assertFalse(
            missing,
            "این توکن‌های رنگی در app.css استفاده می‌شوند ولی در حالت تاریک "
            f"بازنویسی نشده‌اند و مقدار حالت روشن را نگه می‌دارند: {missing}",
        )

    def test_dark_background_is_not_near_black(self):
        """
        پس‌زمینه‌ی تاریک نباید به سیاه نزدیک باشد.

        بازخورد مدرسه: «همه‌چیز خیلی تاریک می‌شود». روی پس‌زمینه‌ی تقریباً
        سیاه متن سفید هاله می‌دهد و خواندن متن طولانی سخت می‌شود.
        """
        dark = _declarations(_block(r':root\[data-theme="dark"\]'))
        bg = dark["--bg"].lstrip("#")
        channels = [int(bg[i:i + 2], 16) for i in (0, 2, 4)]
        self.assertGreater(
            min(channels), 0x14,
            f"پس‌زمینه‌ی حالت تاریک (#{bg}) بیش از حد تیره است.",
        )

    def test_solid_button_fills_are_separate_tokens(self):
        """
        دکمه‌های توپر باید از --*-fill استفاده کنند نه --*-600.

        دلیل: ‏--ok-600 و --err-600 در حالت تاریک «متن روشن روی کادر تیره»
        هستند. اگر همان‌ها پس‌زمینه‌ی دکمه شوند، دکمه‌ی حذف صورتیِ روشن با
        متن سفید می‌شود (۲.۷:۱) و خوانا نیست.
        """
        for cls, token in [("btn--danger", "--err-fill"),
                           ("btn--success", "--ok-fill")]:
            rule = re.search(rf"\.{re.escape(cls)}\s*\{{([^}}]*)\}}", APP_CSS)
            self.assertIsNotNone(rule, f".{cls} پیدا نشد.")
            self.assertIn(token, rule.group(1),
                          f".{cls} باید از var({token}) استفاده کند.")


class TemplateCommentTest(SimpleTestCase):
    """
    کامنت چندخطی نباید با {# #} نوشته شود.

    این تست به‌خاطر یک اشکال واقعی و پرهزینه نوشته شد. در جنگو، نشانه‌ی
    {# ... #} فقط **تک‌خطی** است؛ اگر چند خط شود، جنگو آن را کامنت
    نمی‌شناسد و متنش را عیناً در صفحه چاپ می‌کند.

    پیامدش دو چیز بود:
      ۱. کامنت‌های توسعه‌دهنده به کاربر نشان داده می‌شد.
      ۲. همان متن داخل سرصفحه‌ی flex می‌افتاد و عرضش را به ۷۲۶px
         می‌رساند؛ یعنی هر صفحه اسکرول افقی داشت، نشان سامانه به ۸px
         فشرده می‌شد و ارتفاع سرصفحه از ۶۲ به ۲۰۶px می‌رفت.

    هیچ خطایی هم تولید نمی‌شد. برای کامنت چندخطی باید از
    {% comment %}…{% endcomment %} استفاده شود.
    """

    def test_no_multiline_hash_comments(self):
        templates = Path(settings.BASE_DIR) / "templates"
        offenders = []

        for path in sorted(templates.rglob("*.html")):
            text = path.read_text(encoding="utf-8")
            for match in re.finditer(r"\{#(.*?)#\}", text, re.S):
                if "\n" in match.group(1):
                    line = text[:match.start()].count("\n") + 1
                    preview = match.group(1).strip().splitlines()[0][:48]
                    offenders.append(
                        f"{path.relative_to(templates)}:{line} → {preview}…"
                    )

        self.assertFalse(
            offenders,
            "کامنت چندخطی با {# #} پیدا شد؛ جنگو این‌ها را چاپ می‌کند. "
            "از {% comment %} استفاده کنید:\n  " + "\n  ".join(offenders),
        )

    def test_unclosed_hash_comment_is_not_present(self):
        """{# بدون #} یعنی بقیه‌ی قالب به‌عنوان متن چاپ می‌شود."""
        templates = Path(settings.BASE_DIR) / "templates"
        for path in sorted(templates.rglob("*.html")):
            text = path.read_text(encoding="utf-8")
            self.assertEqual(
                text.count("{#"), text.count("#}"),
                f"تعداد {{# و #}} در {path.name} برابر نیست.",
            )


class FooterLogoTest(SimpleTestCase):
    """
    لوگوی پاصفحه باید اندازه‌ی مهارشده داشته باشد.

    اشکال اصلی: ‏.site-footer__logo یک <span> است و روی عنصر display:inline
    هیچ‌کدام از width/height اعمال نمی‌شود. SVG لوگو viewBox ‏۱۷۷۲×۱۷۷۴ دارد
    و بدون مهار، تا عرض کل پاصفحه کشیده می‌شد.
    """

    def test_footer_logo_is_not_inline(self):
        rule = re.search(r"\.site-footer__logo\s*\{([^}]*)\}", APP_CSS)
        self.assertIsNotNone(rule, ".site-footer__logo در CSS نیست.")
        body = rule.group(1)

        self.assertRegex(
            body, r"display:\s*(inline-block|block|flex|inline-flex|grid)",
            "‏.site-footer__logo باید display داشته باشد وگرنه <span> "
            "به‌صورت inline می‌ماند و width/height نادیده گرفته می‌شود.",
        )

        size = re.search(r"width:\s*(\d+)px", body)
        self.assertIsNotNone(size, "عرض لوگوی پاصفحه مشخص نشده.")
        self.assertLessEqual(int(size.group(1)), 32,
                             "لوگوی پاصفحه بیش از حد بزرگ است.")


class OffscreenTrickTest(SimpleTestCase):
    """
    ترفند «بیرون صفحه بردن» با مقدار منفی بزرگ در RTL ممنوع است.

    اشکال واقعی: ‏.skip-link با `inset-inline-start: -9999px` پنهان شده
    بود. در LTR بی‌خطر است (به چپِ صفحه می‌رود) ولی در RTL این ویژگی به
    `right` ترجمه می‌شود، یعنی عنصر ۹۹۹۹ پیکسل به **راست** می‌رفت و
    عرض اسکرول سند را بزرگ می‌کرد — هر صفحه اسکرول افقی می‌گرفت.

    روش درست پنهان‌سازیِ قابل‌فوکوس، clip-path است (مثل .sr-only).
    """

    def test_no_large_negative_inline_offsets(self):
        # کامنت‌ها حذف می‌شوند، وگرنه همین توضیحِ بالا که مقدار قدیمی را
        # نقل می‌کند، خودش تست را رد می‌کرد.
        css = re.sub(r"/\*.*?\*/", "", APP_CSS, flags=re.S)
        bad = re.findall(
            r"(inset-inline(?:-start|-end)?|left|right)\s*:\s*-(\d{3,})px",
            css,
        )
        offenders = [f"{prop}: -{value}px" for prop, value in bad
                     if int(value) >= 100]
        self.assertFalse(
            offenders,
            "جابه‌جایی منفی بزرگ در RTL اسکرول افقی می‌سازد؛ از clip-path "
            f"استفاده کنید: {offenders}",
        )

    def test_skip_link_uses_clip(self):
        rule = re.search(r"\.skip-link\s*\{([^}]*)\}", APP_CSS)
        self.assertIsNotNone(rule, ".skip-link در CSS نیست.")
        self.assertIn("clip-path", rule.group(1),
                      ".skip-link باید با clip-path پنهان شود.")
