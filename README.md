# ربات تلگرام آپلود خودکار در اینستاگرام و یوتیوب

این ربات به شما اجازه می‌دهد هر عکس یا ویدیویی را به ربات تلگرام بفرستید، **کپشن** و **عنوان یوتیوب** را تنظیم کنید، مقصد (**اینستاگرام**، **یوتیوب** یا **هر دو**) را انتخاب کنید و با یک کلیک منتشر کنید.

---

## چرا Railway به جای InfinityFree؟

- **InfinityFree** فقط هاست اشتراکی **PHP / MySQL** است؛ اجرای دائمی ربات پایتون (Polling/Worker)، پردازش و آپلود ویدیو به یوتیوب و اینستاگرام در آن به دلیل محدودیت تایم‌اوت PHP و نبود Python پشتیبانی نمی‌شود.
- **Railway** بهترین گزینه است؛ هم ربات پایتون را به‌صورت دائمی اجرا می‌کند و هم یک دامنه HTTPS عمومی (`RAILWAY_PUBLIC_DOMAIN`) به شما می‌دهد که اینستاگرام Graph API برای دانلود موقت فایل‌های ارسالی از آن استفاده می‌کند.

---

## پیش‌نیازها و دریافت کلیدها

### ۱. تلگرام
1. از [@BotFather](https://t.me/BotFather) یک ربات بسازید و `TELEGRAM_BOT_TOKEN` را بگیرید.
2. آیدی عددی تلگرام خود را از ربات‌هایی مثل `@userinfobot` بگیرید و در `ALLOWED_USER_IDS` قرار دهید تا فقط خودتان به ربات دسترسی داشته باشید.

### ۲. اینستاگرام (Instagram Graph API رسمی)
> اکانت اینستاگرام باید **Business** یا **Creator** باشد و به یک **Facebook Page** متصل شده باشد.
1. در [Meta for Developers](https://developers.facebook.com/) یک App بسازید و محصول **Instagram Graph API** را اضافه کنید.
2. یک Long-Lived Access Token با دسترسی‌های زیر بگیرید:
   - `instagram_basic`
   - `instagram_content_publish`
   - `pages_show_list`
   - `pages_read_engagement`
3. مقدار `IG_USER_ID` (آیدی عددی اکانت بیزینس اینستاگرام) و `IG_ACCESS_TOKEN` را در متغیرهای محیطی قرار دهید.

### ۳. یوتیوب (YouTube Data API v3)
1. در [Google Cloud Console](https://console.cloud.google.com/) یک پروژه بسازید و **YouTube Data API v3** را Enable کنید.
2. از بخش **Credentials** یک **OAuth 2.0 Client ID** (نوع Desktop App) بسازید و `YOUTUBE_CLIENT_ID` و `YOUTUBE_CLIENT_SECRET` را بردارید.
3. یک‌بار روی سیستم خود اسکریپت زیر را اجرا کنید تا `YOUTUBE_REFRESH_TOKEN` تولید شود:
   ```bash
   pip install google-auth-oauthlib
   python scripts/get_youtube_token.py
   ```

---

## استقرار روی Railway

1. این پوشه را در یک ریپازیتوری خصوصی در GitHub آپلود کنید.
2. در **Railway** روی **New Project → Deploy from GitHub repo** کلیک کنید.
3. از بخش **Settings → Networking** گزینه **Generate Domain** را بزنید تا دامنه عمومی HTTPS ساخته شود (ربات به‌صورت خودکار متغیر `RAILWAY_PUBLIC_DOMAIN` را می‌خواند).
4. در بخش **Variables** متغیرهای زیر را تنظیم کنید:
   - `TELEGRAM_BOT_TOKEN`
   - `ALLOWED_USER_IDS`
   - `IG_ACCESS_TOKEN`
   - `IG_USER_ID`
   - `YOUTUBE_CLIENT_ID`
   - `YOUTUBE_CLIENT_SECRET`
   - `YOUTUBE_REFRESH_TOKEN`
   - `YOUTUBE_DEFAULT_PRIVACY` (`public` یا `unlisted` یا `private`)
5. Railway به‌صورت خودکار با `Dockerfile` و `railway.toml` پروژه را بیلد و اجرا می‌کند.

---

## محدودیت‌ها
- حداکثر حجم فایل در Bot API استاندارد تلگرام **۲۰ مگابایت** است.
- در اینستاگرام، فقط **عکس** و **ویدیو (Reels)** پشتیبانی می‌شود؛ در یوتیوب فقط **ویدیو** قابل آپلود است.
