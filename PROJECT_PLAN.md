# 📋 طرح پروژه: سیستم نظرسنجی اساتید سمپاد

## 1️⃣ خلاصه پروژه

**نام پروژه:** سیستم نظرسنجی اساتید سمپاد  
**مدرسه پایلوت:** هنرستان سمپاد سعدی  
**تعداد اساتید:** 79 نفر  
**دیدگاه:** موبایل‌فرست (دانش‌آموزان بیشتر با موبایل وارد می‌شوند)  
**تکنولوژی:** Django (Backend) + React/Vue (Frontend)

---

## 2️⃣ نقش‌های سیستم و دسترسی‌ها

| نقش | شرح | دسترسی |
|------|------|--------|
| **ادمین** | ایجاد و ویرایش نظرسنجی‌ها، تعریف سوالات پویا | همه چیز |
| **مدیر مدرسه** | مشاهده گزارشات شرکت‌کنندگان و آمار | نمایش فقط |
| **مدیر سمپاد** | گزارشات کل استان (بعداً) | نمایش فقط + فیلترها |
| **دانش‌آموز** | پاسخ دادن به نظرسنجی | فقط پاسخ‌دهی |

---

## 3️⃣ ویژگی‌های اصلی

### 3.1 طراحی نظرسنجی (Admin Panel)
- ایجاد نظرسنجی جدید
- افزودن سوالات متنوع:
  - ✅ چندگزینه‌ای
  - ✅ بله/خیر
  - ✅ متن باز
  - ✅ صحیح/غلط (True/False)
  - ✅ امتیاز دهی (Rating)
- تنظیم وضعیت نظرسنجی (Draft, Active, Closed)
- مشاهده پیش‌نمایش

### 3.2 سیستم پاسخ‌دهی (Student Portal)
- صفحه ورود امن
- لیست نظرسنجی‌های فعال
- فرم پاسخ‌دهی کامل
- ذخیره خودکار (Draft)
- ارسال نهایی

### 3.3 سیستم گزارشات
**گزارش مدیر مدرسه:**
- 📊 کل شرکت‌کنندگان
- 📊 روند تکمیل (% پاسخ‌دادن)
- 📊 فهرست کسانی که پاسخ دادند/نداده‌اند
- 📊 آمار خام هر سوال

**گزارش مدیر سمپاد (آینده):**
- 📊 تقایسی بین مدارس
- 📊 آمار استانی

### 3.4 ذخیره‌سازی داده‌های دانش‌آموز
- هنگام تغییر پایه: داده‌های قبلی را حفظ کن
- ایجاد یک نسخه تاریخی (Archive)
- احتمال بازگشت به سال قبل

---

## 4️⃣ مدل داده‌ها (Data Schema)

### Users
```
User:
  - id (PK)
  - username (unique)
  - password (hashed)
  - email
  - first_name
  - last_name
  - role (admin, principal, sampad_admin, student)
  - school_id (FK)
  - created_at
  - updated_at
```

### School
```
School:
  - id (PK)
  - name (نام مدرسه)
  - code (کد مدرسه)
  - province (استان)
  - city (شهر)
  - logo_url
  - principal_id (FK to User)
```

### Survey
```
Survey:
  - id (PK)
  - title (عنوان نظرسنجی)
  - description (توضیح)
  - school_id (FK)
  - created_by (FK to User/Admin)
  - status (draft, active, closed)
  - start_date
  - end_date
  - target_role (student, teacher, both)
  - created_at
  - updated_at
```

### Question
```
Question:
  - id (PK)
  - survey_id (FK)
  - text (متن سوال)
  - type (multiple_choice, yes_no, text, true_false, rating)
  - required (bool)
  - order (ترتیب)
  - options (JSON: برای multiple_choice)
  - created_at
```

### Answer
```
Answer:
  - id (PK)
  - question_id (FK)
  - respondent_id (FK to User)
  - survey_id (FK)
  - answer_text (متن جواب)
  - answer_value (عددی برای rating)
  - submitted_at
```

### StudentGradeHistory
```
StudentGradeHistory:
  - id (PK)
  - student_id (FK)
  - grade (پایه)
  - class_name (کلاس)
  - school_year (سال تحصیلی)
  - started_at
  - ended_at
  - archived_responses (JSON: نظرسنجی‌های قبلی)
```

---

## 5️⃣ معماری سیستم

```
┌─────────────────────────────────────────────────┐
│           Frontend (React/Vue)                   │
├─────────────────────────────────────────────────┤
│  - Admin Dashboard                              │
│  - Student Survey Form                          │
│  - Principal Reports                            │
│  - Auth Pages                                   │
└───────────────┬─────────────────────────────────┘
                │ REST API
┌───────────────▼─────────────────────────────────┐
│           Django Backend                         │
├─────────────────────────────────────────────────┤
│  - User Management (Auth)                       │
│  - Survey Management (CRUD)                     │
│  - Response Handling                            │
│  - Reporting Engine                             │
│  - Grade Change Handler                         │
└───────────────┬─────────────────────────────────┘
                │
┌───────────────▼─────────────────────────────────┐
│      Database (PostgreSQL)                       │
├─────────────────────────────────────────────────┤
│  - Users, Schools, Surveys                      │
│  - Questions, Answers                           │
│  - Student Grade History                        │
│  - Audit Logs                                   │
└─────────────────────────────────────────────────┘
```

---

## 6️⃣ نقشه راه (Roadmap)

### **فاز 1: MVP (Minimum Viable Product)** - 4-6 هفته
- ✅ Setup پروژه Django
- ✅ سیستم Authentication
- ✅ Model داده‌های اساسی
- ✅ Admin Panel ساده (ایجاد نظرسنجی)
- ✅ فرم پاسخ‌دهی (موبایل‌فرست)
- ✅ گزارش اولیه
- ✅ Design (لوگو + رنگ سمپاد)

### **فاز 2: بهبودها** - 2-3 هفته
- ✅ نقش‌های پیشرفته (مدیر مدرسه، مدیر سمپاد)
- ✅ سیستم ذخیره‌سازی تاریخی
- ✅ گزارشات قابل فیلتر
- ✅ تحلیل‌های گرافیکی

### **فاز 3: گسترش** - بعداً
- ✅ پشتیبانی مدارس دیگر
- ✅ سطح استانی
- ✅ نظرسنجی‌های سفارشی‌تر

---

## 7️⃣ معیارهای طراحی UI/UX

### رنگ و تم
- **رنگ اصلی:** به شناخت سمپاد (برای بررسی دقیق سایت)
- **رنگ ثانوی:** متناسب با دولتی‌بودن
- **تم تاریک/روشن:** پشتیبانی برای رفاه دید
- **RTL:** طراحی کامل برای فارسی

### رعایت الزامات موبایل
- ✅ Responsive Design
- ✅ Touch-friendly buttons
- ✅ سریع‌السریع‌بار بر موبایل
- ✅ کم مصرف دیتا

---

## 8️⃣ فایل اطلاعات اساتید

**مدرسه:** هنرستان سمپاد سعدی  
**تعداد اساتید:** 79 نفر  
**ستون‌ها:**
1. نام
2. نام خانوادگی
3. پست خدمتی/رشته تدریس

**مثال اساتید:**
- محبوبه تاجی نصرآبادی - مدیر
- بنت الهدی مرواری - معاون آموزشی
- عذرا رستمی - معاون پرورشی و تربیت بدنی
- ... و 76 نفر دیگر

---

## 9️⃣ تقسیم‌بندی کار

### Backend (Django)
- [ ] Project Setup
- [ ] Database Models
- [ ] Authentication System
- [ ] Survey Management APIs
- [ ] Response APIs
- [ ] Report Generation
- [ ] Testing & Deployment

### Frontend (React/Vue)
- [ ] UI Components Design
- [ ] Admin Dashboard
- [ ] Student Survey Form
- [ ] Reports Dashboard
- [ ] Mobile Responsiveness
- [ ] Testing

### DevOps
- [ ] Server Setup
- [ ] Database Configuration
- [ ] Deployment Pipeline
- [ ] SSL Certificate
- [ ] Backup Strategy

---

## 🔟 نکات اضافی

### نیازهای غیرتکنیکی
1. **لوگو سمپاد:** دانلود و통합
2. **Branding:** رنگ‌های رسمی
3. **دسترسی:** بررسی آدرس IP (سایت سمپاد در دسترس نیست)
4. **مدیریت دانش‌آموزان:** چجوری لیست دانش‌آموزان به سیستم می‌رسد؟
5. **Hosting:** سرور یا Shared Hosting؟

### سوالات برای توضیح
- 🤔 نظرسنجی برای کدام دانش‌آموزان است؟ (یک پایه؟ کل مدرسه؟)
- 🤔 آیا هر معلم یک نظرسنجی جداگانه دارد یا یکی برای همه؟
- 🤔 چجوری دانش‌آموزان وارد سیستم می‌شوند؟ (شماره دانش‌آموزی، رمز عبور؟)
- 🤔 آیا نیاز به تراکنش با سیستم کارنامه دارد؟

---

## ✅ نتیجه‌گیری

یک سیستم **پویا**، **قابل گسترش** و **موبایل‌فرست** که:
- شروع ساده (فقط هنرستان سعدی)
- طراحی برای استان‌گیری
- بدون پیچیدگی غیرضروری
- استفاده آسان برای معلمان و دانش‌آموزان
