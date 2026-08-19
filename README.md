# FilmBuff ASR — سرویس صوت به متن روی Railway

سرویس سبک با **faster-whisper** برای تبدیل صدا به زیرنویس زمان‌دار (SRT).

---

## مرحله ۱ — ساخت اکانت Railway

1. برو به: https://railway.app
2. با GitHub لاگین کن (پیشنهادی).
3. اگر پلن رایگان/Hobby داری، کافی است.

---

## مرحله ۲ — ساخت پروژه جدید

1. در داشبورد Railway روی **New Project** بزن.
2. گزینه **Deploy from GitHub repo** را انتخاب کن  
   **یا** اگر هنوز ریپو نساختی: **Empty Project** بساز و بعد فایل‌ها را آپلود کن.

### روش سریع (بدون Git — با CLI)

اگر Railway CLI داری:

```bash
cd railway-asr
railway login
railway init
railway up
```

### روش پیشنهادی (با GitHub)

1. یک ریپو جدید در GitHub بساز (مثلاً `filmbuff-asr`).
2. محتویات پوشه `railway-asr` را داخلش push کن.
3. در Railway → New Project → Deploy from GitHub repo → همان ریپو را انتخاب کن.
4. Railway خودش Dockerfile را تشخیص می‌دهد و بیلد می‌کند.

---

## مرحله ۳ — متغیرهای محیطی (Variables)

در صفحه سرویس → **Variables** این‌ها را اضافه کن:

| Key | مقدار پیشنهادی | توضیح |
|-----|----------------|--------|
| `WHISPER_MODEL` | `small` | tiny / base / small / medium |
| `WHISPER_DEVICE` | `cpu` | روی Railway رایگان فقط cpu |
| `WHISPER_COMPUTE` | `int8` | برای cpu بهینه است |
| `ASR_API_KEY` | یک رشته تصادفی بلند | اختیاری ولی توصیه‌شده |
| `MAX_AUDIO_MB` | `80` | سقف حجم صدا |

> مدل `small` تعادل خوبی بین دقت و سرعت دارد.  
> اگر حافظه کم آمد، بگذار `base` یا `tiny`.

---

## مرحله ۴ — دامنه عمومی (Public Domain)

1. در سرویس → **Settings** → **Networking**
2. روی **Generate Domain** بزن.
3. آدرس چیزی شبیه این می‌شود:
   ```
   https://filmbuff-asr-production-xxxx.up.railway.app
   ```
4. این آدرس را یادداشت کن — بعداً در Cloudflare Worker استفاده می‌کنیم.

---

## مرحله ۵ — تست سرویس

### سلامت
```bash
curl https://YOUR-DOMAIN.up.railway.app/health
```

### تست با لینک صوتی
```bash
curl -X POST https://YOUR-DOMAIN.up.railway.app/transcribe-json \
  -H "Content-Type: application/json" \
  -d '{
    "audio_url": "https://example.com/sample.mp3",
    "language": "fa",
    "format": "srt"
  }'
```

اگر `ASR_API_KEY` گذاشتی:
```bash
curl -X POST "https://YOUR-DOMAIN.up.railway.app/transcribe-json?key=YOUR_KEY" \
  -H "Content-Type: application/json" \
  -d '{"audio_url":"...","language":"fa"}'
```

اولین درخواست ممکن است ۱–۳ دقیقه طول بکشد (دانلود مدل). درخواست‌های بعدی سریع‌ترند.

---

## مرحله ۶ — اتصال به Cloudflare Worker (بعداً)

بعد از اینکه سرویس بالا آمد، در Worker این متغیرها را اضافه می‌کنیم:

```
ASR_SERVICE_URL = https://YOUR-DOMAIN.up.railway.app
ASR_API_KEY     = همان کلیدی که در Railway گذاشتی
```

و یک endpoint جدید مثل `/api/subtitle-from-audio` می‌سازیم که:
1. لینک صدا را به Railway می‌فرستد
2. SRT خام را می‌گیرد
3. آن را به `/api/subtitle-refine` فعلی می‌دهد (پالایش + ترجمه)

---

## نکات مهم

- **حافظه**: مدل `small` حدود ۱–۱.۵ گیگ رم می‌خواهد. اگر سرویس کرش کرد، مدل را به `base` تغییر بده.
- **زمان اجرا**: Railway روی پلن رایگان بعد از مدتی idle ممکن است بخوابد. اولین درخواست بعد از خواب کمی طول می‌کشد.
- **هزینه**: برای استفاده سبک، Hobby plan کافی است. اگر ترافیک زیاد شد، پلن بالاتر بگیر.
- **GPU**: Railway GPU جداگانه و گران‌تر است. فعلاً با CPU (`int8`) کار کن.

---

## ساختار فایل‌ها

```
railway-asr/
├── main.py           # FastAPI + faster-whisper
├── requirements.txt
├── Dockerfile
├── .env.example
└── README.md
```
