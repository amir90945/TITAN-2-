# NOVA VPN Bot — آماده GitHub و Railway

ربات فروش سرویس VPN با Python، aiogram 3، SQLAlchemy Async و PostgreSQL. پروژه برای استقرار مستقیم روی Railway آماده است؛ کافی است محتویات ZIP را در ریشه یک Repository گیت‌هاب قرار دهید، Repository را به Railway وصل کنید و Variables را وارد کنید.

## امکانات کاربر

- رابط فارسی حرفه‌ای و مناسب موبایل
- دکمه بازگشت مرحله‌ای در خرید، کیف پول، شارژ، تیکت و فرم‌ها
- بسته‌های پیش‌فرض ۱۰، ۲۰، ۳۰، ۵۰، ۱۰۰ و ۲۰۰ گیگ
- امکان افزودن بسته، حجم و قیمت دلخواه توسط ادمین
- نمایش موجود یا ناموجود بودن هر بسته
- کد تخفیف ۵ تا ۲۵ درصد با اعتبار ۳۰ روز
- دو روش پرداخت هنگام خرید:
  - پرداخت فوری از کیف پول و تحویل خودکار لینک
  - کارت‌به‌کارت، ارسال فیش و تأیید ادمین
- کیف پول با مبلغ شارژ دلخواه
- ارسال فیش شارژ کیف پول و افزایش موجودی پس از تأیید ادمین
- گردش حساب کیف پول و نمایش مانده بعد از هر تراکنش
- نگهداری لینک خریداری‌شده در «سفارش‌های من»
- سیستم کامل تیکتینگ و ادامه گفت‌وگوی تیکت باز
- لینک رفرال اختصاصی
- کد تخفیف ۱۰٪ خودکار به‌ازای هر ۵ دعوت
- سرویس ۱۰ گیگ به‌ازای هر ۳ دعوت دارای خرید موفق

## امکانات مدیریت

- داشبورد آماری کاربران، فروش، موجودی، تیکت و کیف پول
- تأیید یا رد فیش خرید
- تأیید یا رد فیش شارژ کیف پول
- شارژ تراکنشی کیف پول و جلوگیری از تأیید دوباره فیش
- مدیریت بسته‌ها، قیمت‌ها، فعال‌سازی و موجودی لینک‌ها
- مصرف تراکنشی یک لینک برای هر خرید موفق
- جست‌وجوی کاربر با آیدی عددی یا `@username`
- نمایش تعداد خرید، حجم خرید، مبلغ خرید و موجودی کیف پول هر کاربر
- ارسال پیام خصوصی به کاربر با پشتیبانی از متن، عکس و فایل
- ساخت و ارسال کد تخفیف برای کاربر مشخص یا تصادفی
- مشاهده کدهای تخفیف هر کاربر
- پاسخ و بستن تیکت‌ها

## امنیت تراکنش‌ها

خرید با کیف پول در یک تراکنش انجام می‌شود. موجودی کیف پول، موجودی لینک، قیمت نهایی و کد تخفیف دوباره بررسی می‌شوند؛ سپس اعتبار کم، سفارش ثبت و یک لینک مصرف می‌شود. اگر هر مرحله ناموفق باشد، هیچ مبلغی کم و هیچ لینکی مصرف نمی‌شود.

شارژ کیف پول نیز دارای دفترکل مالی است. هر شارژ و هر خرید یک رکورد مستقل دارد و یک فیش دوبار قابل تأیید نیست.

---

# استقرار مستقیم روی Railway

## ۱. آپلود در GitHub

فایل ZIP را استخراج کنید و **محتویات داخل پوشه** را مستقیماً در ریشه Repository آپلود کنید. ساختار Repository باید شبیه این باشد:

```text
repository/
├── bot/
├── scripts/
├── .github/
├── Dockerfile
├── railway.toml
├── requirements.txt
└── README.md
```

در GitHub می‌توانید از مسیر **Add file → Upload files** استفاده کنید.

## ۲. ساخت پروژه Railway

1. در Railway گزینه **New Project** را بزنید.
2. **Deploy from GitHub repo** را انتخاب کنید.
3. Repository ربات را انتخاب کنید.
4. از داخل همان پروژه Railway یک سرویس PostgreSQL اضافه کنید.

## ۳. Variables

در Variables سرویس ربات این موارد را وارد کنید:

```env
BOT_TOKEN=توکن ربات از BotFather
ADMIN_IDS=آیدی عددی ادمین
STORE_NAME=نام فروشگاه شما
DATABASE_URL=${{Postgres.DATABASE_URL}}
```

برای چند ادمین:

```env
ADMIN_IDS=123456789,987654321
```

اگر نام سرویس دیتابیس شما `Postgres` نیست، از گزینه **Add Reference** استفاده کنید و متغیر `DATABASE_URL` همان سرویس را انتخاب کنید.

`PORT` را دستی تعریف نکنید؛ Railway آن را تزریق می‌کند.

## ۴. Deploy

پس از ثبت Variables، Redeploy را بزنید. Railway فایل‌های زیر را خودکار استفاده می‌کند:

- `Dockerfile`
- `railway.toml`
- مسیر سلامت `/health`

پس از Active شدن سرویس، در تلگرام `/start` و سپس `/admin` را اجرا کنید.

## ۵. تنظیم اولیه ادمین

1. وارد «اطلاعات پرداخت» شوید و شماره کارت و نام صاحب کارت را ثبت کنید.
2. قیمت بسته‌ها را تنظیم کنید.
3. در «مدیریت موجودی» لینک‌های هر بسته را هرکدام در یک خط وارد کنید.
4. بعد از این مراحل، خرید کارت‌به‌کارت و شارژ کیف پول فعال است.

دیتابیس نسخه‌های قبلی پروژه نیز قابل استفاده است؛ جداول کیف پول در شروع بعدی به‌صورت خودکار ساخته می‌شوند.

---

# اجرای محلی

```bash
python -m venv .venv
```

Linux/macOS:

```bash
source .venv/bin/activate
```

Windows:

```powershell
.venv\Scripts\activate
```

سپس:

```bash
pip install -r requirements.txt
cp .env.example .env
python -m bot.main
```

نمونه `.env`:

```env
BOT_TOKEN=123456:YOUR_TOKEN
ADMIN_IDS=123456789
STORE_NAME=NOVA VPN
DATABASE_URL=sqlite+aiosqlite:///./vpn_shop.db
```

اجرای تست:

```bash
python -m scripts.smoke_test
```

## نکات تولیدی

- سرویس ربات را روی یک Replica نگه دارید، چون Long Polling با چند Replica تداخل دارد.
- PostgreSQL را حذف نکنید؛ کاربران، موجودی، سفارش‌ها و کیف پول داخل آن نگهداری می‌شوند.
- توکن ربات و آیدی ادمین را داخل GitHub Commit نکنید.
- فایل `.env` در `.gitignore` قرار دارد.
- از Backup دیتابیس Railway برای نسخه تجاری استفاده کنید.

## ساختار پروژه

```text
bot/
├── main.py
├── config.py
├── health.py
├── db.py
├── models.py
├── services.py
├── states.py
├── keyboards.py
├── ui.py
└── routers/
    ├── user.py
    └── admin.py
```

---

# رفع مشکل ماندن روی Deploying

در این نسخه مسیر `/health` فقط زنده‌بودن پردازش و وب‌سرور را بررسی می‌کند و از ابتدای اجرا پاسخ ۲۰۰ می‌دهد. وضعیت واقعی آماده‌بودن ربات از مسیر `/ready` قابل مشاهده است:

- `/health` → سلامت پردازش برای Railway
- `/ready` → آمادگی PostgreSQL و Telegram Bot

ترتیب لاگ موفق باید تقریباً به این شکل باشد:

```text
Health server listening on 0.0.0.0:PORT
Connecting to database and creating missing tables
Database is ready
Bot @USERNAME is ready; starting long polling
```

اگر Deploy شکست خورد، در Railway وارد آخرین Deployment و بخش **Deploy Logs** شوید. خطاهای رایج اکنون پیام واضح دارند:

- `BOT_TOKEN is missing` یا `BOT_TOKEN has an invalid format`
- `ADMIN_IDS is missing`
- `DATABASE_URL is missing`
- `DATABASE_URL contains an unresolved Railway reference`
- `Startup timed out...`
- خطای `Unauthorized` برای توکن اشتباه یا باطل‌شده

برای `DATABASE_URL` مقدار متنی را دستی کپی نکنید. در سرویس ربات از **Variables → Add Reference Variable**، متغیر `DATABASE_URL` سرویس PostgreSQL را انتخاب کنید.

در Settings سرویس، **Root Directory** باید خالی باشد؛ مگر اینکه همین پروژه را عمداً داخل یک زیرپوشه Repository قرار داده باشید. فایل‌های `Dockerfile` و `railway.toml` باید در همان Root انتخاب‌شده قرار داشته باشند.
