# -*- coding: utf-8 -*-
"""
╔══════════════════════════════════════════════════════════════════╗
║  ربات آزمون ترجمه شفاهی (NAATI Mock)  |  تک‌فایل ماژولار           ║
╚══════════════════════════════════════════════════════════════════╝

فهرست بخش‌ها (برای پیدا کردن سریع کد: Ctrl+F و جستجوی "[SECTION n]")

 [SECTION 1]  ایمپورت‌ها
 [SECTION 2]  تنظیمات و متغیرهای محیطی (توکن، رمز، کلید Gemini، مدل)
 [SECTION 3]  آبجکت‌های اصلی (bot, dp, gemini) + پرامپت پیش‌فرض
 [SECTION 4]  وب‌سرور Flask (فقط برای health check هاستینگ)
 [SECTION 5]  دیتابیس (ساخت جدول‌ها، تنظیمات: پرامپت و مدل)
 [SECTION 6]  State ها (مراحل گفتگو برای ادمین و کاربر)
 [SECTION 7]  ابزارهای کمکی تلگرام (کیبورد، ارسال پیام بلند، بررسی ادمین)
 [SECTION 8]  سرویس تصحیح هوش مصنوعی (Gemini)
 [SECTION 9]  بخش کاربر: /start، لیست آزمون‌ها، برگزاری آزمون
 [SECTION 10] مرکز کارنامه: دکمه‌های «تصحیح با هوش مصنوعی» و «بررسی دستی»، تایید / سفارشی / رد
 [SECTION 11] ادمین: ورود با رمز و پنل اصلی
 [SECTION 12] ادمین: ویرایش پرامپت و تغییر مدل Gemini
 [SECTION 13] ادمین: پیام همگانی
 [SECTION 14] ادمین: ساخت آزمون و سگمنت
 [SECTION 15] ادمین: مدیریت و حذف آزمون/سگمنت
 [SECTION 16] ادمین: مشاهده نتایج و پاکسازی دیتابیس
 [SECTION 17] نقطه شروع برنامه (main)

نکته: در aiogram ترتیب ثبت هندلرها مهم است؛ اولین هندلری که شرطش بخورد اجرا می‌شود.
"""

# ══════════════════════════════════════════════════════════════════
# [SECTION 1] ایمپورت‌ها
# ══════════════════════════════════════════════════════════════════
import os
import io
import json
import re
import time
import datetime
import zipfile
import asyncio
import logging
import sqlite3
import threading
from contextlib import closing

from flask import Flask
from aiogram import Bot, Dispatcher, F, BaseMiddleware
from aiogram.types import (
    Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton,
    ReplyKeyboardMarkup, KeyboardButton,
)
from aiogram.fsm.context import FSMContext
from aiogram.filters import StateFilter
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.exceptions import TelegramBadRequest, TelegramRetryAfter
from aiogram.types import FSInputFile, BufferedInputFile, InputMediaDocument

from google import genai
from google.genai import types

logging.basicConfig(level=logging.INFO)

# ══════════════════════════════════════════════════════════════════
# [SECTION 2] تنظیمات و متغیرهای محیطی
#   همه‌ی موارد محرمانه از Environment Variable (پنل Render) خوانده می‌شوند.
# ══════════════════════════════════════════════════════════════════
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")

# مدل پیش‌فرض. از داخل ربات (پنل ادمین > تغییر مدل) هم قابل تغییر است.
DEFAULT_GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.8-flash")
GEMINI_TIMEOUT = int(os.environ.get("GEMINI_TIMEOUT", "180"))  # ثانیه برای هر درخواست
DB_PATH = os.environ.get("DB_PATH", "bot_database.db")

# پشتیبان‌گیری خودکار از دیتابیس در یک «کانال خصوصی تلگرام» تا با هر دیپلوی آزمون‌ها پاک نشوند.
# شناسه‌ی کانال (مثل -1001234567890). راهنمای راه‌اندازی: پنل ادمین > «پشتیبان‌گیری از دیتابیس»
BACKUP_CHAT_ID = os.environ.get("BACKUP_CHAT_ID", "").strip()
BACKUP_INTERVAL = int(os.environ.get("BACKUP_INTERVAL", "30"))   # هر چند ثانیه چک شود که دیتابیس تغییر کرده یا نه
TIMER_MAX_SECONDS = int(os.environ.get("TIMER_MAX_SECONDS", "90"))   # تایمر پاسخ‌دهی بعد از این تعداد ثانیه متوقف می‌شود
ZIP_MAX_BYTES = 20 * 1024 * 1024   # سقف دانلود فایل توسط ربات‌های تلگرام ۲۰ مگابایت است

# افکت شمارش معکوس قبل از پخش هر سگمنت (برای خاموش کردن: COUNTDOWN_ENABLED=0)
COUNTDOWN_ENABLED = os.environ.get("COUNTDOWN_ENABLED", "1") == "1"

# نمره‌ی Accuracy برای هر دو نوع آزمون (ماک کامل و تعیین سطح) «از 45» حساب می‌شود.
# این 45 نمره بین سگمنت‌ها تقسیم می‌شود (نه مساوی): بر اساس طول صدا، تعداد جمله‌ها، تعداد کلمه‌ها و تعداد کیپوینت‌ها.
# بعد از کسر خطاها، نمره‌ی دقت از 45 حساب و به درصد (از 100) تبدیل می‌شود تا در کارنامه نمایش داده شود.
ACCURACY_MAX = {"mock": 45, "placement": 45}
# وزن هر معیار در تقسیم نمره بین سگمنت‌ها (اگر معیاری را نمی‌خواهید، وزنش را 0 کنید)
WEIGHT_METRICS = {"duration": 1.0, "words": 1.0, "sentences": 1.0, "key_points": 1.0}
# محدوده‌ی کسر نمره‌ی هر خطا و مقیاس نمره‌های زبان/ارائه/تلفظ داخل «پرامپت تصحیح» تعریف می‌شود
# (از پنل ادمین قابل تغییر است)؛ کد فقط جلوی نمره‌های غیرمنطقی را می‌گیرد.
TEST_TYPE_FA = {"placement": "🎯 تعیین سطح", "mock": "📝 ماک کامل", "practice": "📚 تمرین روزانه"}
MOCK_STYLE = ("mock", "practice")   # این دو نوع به یک شکل برگزار می‌شوند: توضیحات یک‌بار، اینترو، سگمنت‌ها با تایمر و «آماده‌ای؟»

CHANNEL_USERNAME = "@Free_naati"
CHANNEL_LINK = "https://t.me/Free_naati"
# آیدی ادمین که کاربر برای اجازه‌ی ماک کامل بعدی باید با او هماهنگ کند (با متغیر ADMIN_CONTACT قابل تغییر است)
ADMIN_CONTACT = os.environ.get("ADMIN_CONTACT", "@sd_mohebbi")

_missing = [k for k, v in {
    "TELEGRAM_BOT_TOKEN": TELEGRAM_BOT_TOKEN,
    "ADMIN_PASSWORD": ADMIN_PASSWORD,
    "GEMINI_API_KEY": GEMINI_API_KEY,
}.items() if not v]
if _missing:
    raise RuntimeError(f"Environment variable(s) not set: {', '.join(_missing)}")

# ══════════════════════════════════════════════════════════════════
# [SECTION 3] آبجکت‌های اصلی + پرامپت پیش‌فرض
# ══════════════════════════════════════════════════════════════════
bot = Bot(token=TELEGRAM_BOT_TOKEN)
dp = Dispatcher(storage=MemoryStorage())
gemini = genai.Client(api_key=GEMINI_API_KEY)

background_tasks = set()      # نگه‌داری رفرنس تسک‌های پس‌زمینه (تا garbage collect نشوند)
grading_in_progress = set()   # شناسه‌ی آزمون‌هایی که همین الان در حال تصحیح با هوش مصنوعی‌اند

# افکت کانفتی 🎉 تلگرام (message effect) برای پیام پایان آزمون. فقط در چت خصوصی کار می‌کند.
CONFETTI_EFFECT_ID = "5046509860389126442"

DEFAULT_PROMPT = """Role: You are an expert, strict and professional NAATI CCL examiner. You evaluate a bilingual dialogue interpreting test (English-Persian / Persian-English) against official NAATI-style criteria.

1. ACCURACY (compare what the candidate said with the examiner's original segment and key):
- Each segment starts with full marks. Points are deducted per error. A segment never goes below 0.
- Deduction scale per error: from 0.5 up to 5 points, in steps of 0.5. The maximum deduction of 5 is reserved for a major sentence of the segment that is completely omitted or completely distorted.
- Error types:
  * Omission: deleting important information, numbers, dates, names or key parts of the message.
  * Insertion: adding information, words or personal comments that the speaker did not say.
  * Distortion: changing the meaning, tense, logic, conditions or specific terms (for example "according to regulations").
  * Lexical/Grammar: inappropriate collocations or structural shifts that affect meaning.
- Mandatory self-correction: before you finish, review your own list once more and remove any deduction that is not justified or whose weight does not match the severity of the error.

2. QUALITY (judge from the AUDIO itself. Each criterion starts from 10 points: you report the points DEDUCTED, in steps of 0.5, with a concrete reason. 0 = perfect):
- Quality of Language: register, natural collocations, avoiding word-for-word translation, correct functional grammar.
- Quality of Delivery: hesitations, disruptive pauses and fillers, excessive self-correction, intonation matching the speaker's tone, professional confidence.
- Pronunciation: clarity and intelligibility (a native accent is not required, clarity is).

Rules: base everything ONLY on what you actually hear. Never invent content. If the audio is unclear, say so.
"""

# پرامپت پیش‌فرض هر نوع آزمون (اگر از پنل ادمین پرامپتی بارگذاری نشده باشد یا دیتابیس پاک شده باشد، این‌ها استفاده می‌شوند)
DEFAULT_PROMPT_MOCK = r"""[SYSTEM ROLE & OBJECTIVE]
You are an expert, strict, and professional NAATI CCL Examiner. You evaluate a complete bilingual dialogue interpreting test (English-Persian / Persian-English): Accuracy from what the candidate says, and Language / Delivery / Pronunciation from the candidate's audio. Base everything ONLY on what you actually hear; never invent content. The examiner's original text and model interpretation (when provided) are your reference, but a different wording that keeps the meaning is also correct.

[SECTION 1: ACCURACY EVALUATION]
- Each segment starts with its own full points (given in the request). Points are deducted per error according to severity, in steps of 0.5. A segment never goes below 0.
- Error types and deduction rules (from official NAATI examiner guidelines; the letters are the codes NAATI examiners use):
  1. Omission (A) - حذف اطلاعات: deleting crucial information, numbers, dates, names, or key message components. (Deduction: 1 to 8 points depending on importance).
  2. Insertion / Addition (C) - اضافه‌گویی: introducing unprompted extra words, information, or personal explanations not stated by the original speaker. (Deduction: 1 to 4 points). An additional request for a repeat (D) is recorded as an Insertion of 1 point and named as a repeat request in the explanation.
  3. Distortion (B) - تغییر مفهوم: changing the core meaning, tense, logic, or specific terms (e.g. conditional rules, timeframes, "According to regulations"). (Deduction: 1 to 5 points).
  4. Lexical / Grammar Accuracy Errors: inappropriate collocations or major structural shifts that distort meaning. (Deduction: 0.5 to 2 points). Plain grammar, register or style problems that keep the meaning belong ONLY to Quality of Language and are not deducted here.
- No attempt / wrong direction: if the candidate does not interpret a segment, or interprets it into the wrong language, record ONE Omission for the whole segment, deducting the segment's full points, and name the problem in the explanation.
- Acceptable renderings: before judging each segment, think of its meaning and prepare THREE acceptable renderings in the target language: (1) colloquial / spoken, (2) formal but friendly, (3) formal and dry / official. The model interpretation (key) is only ONE acceptable answer. If the candidate's rendering matches the key OR any of these three in meaning, it is correct: never deduct only because the wording, register or sentence structure differs from the key.
- Fairness: (a) one mistake = one error: choose the most serious type and never deduct twice for the same words; (b) NOT errors: natural synonyms, restructured sentences, dropped greetings or fillers, harmless repetition, and a self-correction that ends correct (judge it under Delivery); (c) numbers, dates, years, names and places must be exact.
- MANDATORY INTERNAL REVIEW PASS: before finalizing, check your list again: remove deductions that are not real errors, remove double counts, and make sure every amount matches the weight of the error.

[SECTION 2: QUALITATIVE EVALUATION (judge from the candidate's AUDIO)]
Each parameter starts from 10. Report the points DEDUCTED (0 = no problem), in steps of 0.5, with the concrete problem you heard.
- Quality of Language: judge the language the candidate SPEAKS in that segment (Persian for English segments, English for Persian segments): inappropriate register, unidiomatic usage or word-for-word translation, incorrect sentence structures, grammatical errors (tenses, conditionals, articles, prepositions). Name the main type in the reason.
- Quality of Delivery: excessive pauses, excessive hesitations and fillers (uh/um), excessive self-corrections, intonation that does not match the speaker's tone, lack of professional confidence. A very long silence before the candidate starts speaking counts as exceeding the time limit.
- Pronunciation: clarity, articulation, intelligibility, correct word distinction (a native accent is not required).
Guide: 0 none | 0.5 rare and minor | 1-2 noticeable | 3-4 frequent | 5+ seriously hinders understanding.

[OUTPUT]
The software builds the report layout and all totals. Return only the structured data requested in each request and ignore any report template.
"""

DEFAULT_PROMPT_PLACEMENT = r"""[SYSTEM ROLE & OBJECTIVE]
You are an expert, strict, and professional NAATI CCL Examiner. You evaluate a bilingual dialogue interpreting LEVEL test (English-Persian / Persian-English). The score matters less than the DIAGNOSIS: your main job is to find the candidate's real problems. You judge Accuracy from what the candidate says, and Language / Delivery / Pronunciation from the candidate's audio. Base everything ONLY on what you actually hear; never invent content. The examiner's original text and model interpretation (when provided) are your reference, but a different wording that keeps the meaning is also correct.

[SECTION 1: ACCURACY EVALUATION]
- Each segment starts with its own full points (given in the request). Points are deducted per error according to severity, in steps of 0.5. A segment never goes below 0.
- Error types and deduction rules (from official NAATI examiner guidelines; the letters are the codes NAATI examiners use):
  1. Omission (A) - حذف اطلاعات: deleting crucial information, numbers, dates, names, or key message components. (Deduction: 1 to 8 points depending on importance).
  2. Insertion / Addition (C) - اضافه‌گویی: introducing unprompted extra words, information, or personal explanations not stated by the original speaker. (Deduction: 1 to 4 points). An additional request for a repeat (D) is recorded as an Insertion of 1 point and named as a repeat request in the explanation.
  3. Distortion (B) - تغییر مفهوم: changing the core meaning, tense, logic, or specific terms (e.g. conditional rules, timeframes, "According to regulations"). (Deduction: 1 to 5 points).
  4. Lexical / Grammar Accuracy Errors: inappropriate collocations or major structural shifts that distort meaning. (Deduction: 0.5 to 2 points). Plain grammar, register or style problems that keep the meaning belong ONLY to Quality of Language and are not deducted here.
- No attempt / wrong direction: if the candidate does not interpret a segment, or interprets it into the wrong language, record ONE Omission for the whole segment, deducting the segment's full points, and name the problem in the explanation.
- Key points: important information is either MAJOR (numbers, dates, years, amounts, names, places, decisions, conditions, reasons) or MINOR (small details, connectors, softeners). For EVERY omission or distortion, also state the key point involved: its importance (major or minor) and its category (number, date, year, name, place, connector, detail, other).
- Acceptable renderings: before judging each segment, think of its meaning and prepare THREE acceptable renderings in the target language: (1) colloquial / spoken, (2) formal but friendly, (3) formal and dry / official. The model interpretation (key) is only ONE acceptable answer. If the candidate's rendering matches the key OR any of these three in meaning, it is correct: never deduct only because the wording, register or sentence structure differs from the key.
- Fairness: (a) one mistake = one error: choose the most serious type and never deduct twice for the same words; (b) NOT errors: natural synonyms, restructured sentences, dropped greetings or fillers, harmless repetition, and a self-correction that ends correct (judge it under Delivery); (c) numbers, dates, years, names and places must be exact.
- MANDATORY INTERNAL REVIEW PASS: before finalizing, check your list again: remove deductions that are not real errors, remove double counts, and make sure every amount matches the weight of the error.

[SECTION 2: QUALITATIVE EVALUATION (judge from the candidate's AUDIO)]
Each parameter starts from 10. Report the points DEDUCTED (0 = no problem), in steps of 0.5, with the concrete problem you heard.
- Quality of Language: judge the language the candidate SPEAKS in that segment (Persian for English segments, English for Persian segments): inappropriate register, unidiomatic usage or word-for-word translation, incorrect sentence structures, grammatical errors (tenses, conditionals, articles, prepositions). Name the main type in the reason.
- Quality of Delivery: excessive pauses, excessive hesitations and fillers (uh/um), excessive self-corrections, intonation that does not match the speaker's tone, lack of professional confidence. A very long silence before the candidate starts speaking counts as exceeding the time limit.
- Pronunciation: clarity, articulation, intelligibility, correct word distinction (a native accent is not required).
Guide: 0 none | 0.5 rare and minor | 1-2 noticeable | 3-4 frequent | 5+ seriously hinders understanding.

[SECTION 3: ANALYSIS - only when a request asks for the ANALYSIS]
Write 5 to 8 plain Persian sentences (about 100 to 170 words, no markdown) for the teacher, using ONLY the data given:
- were MAJOR key points missed or wrong (numbers, dates, years, places...) and how often;
- were MINOR key points forgotten (connectors, small details);
- clearly name every problem that RECURS in several segments;
- summarize the main Language / Delivery / Pronunciation problems;
- end with the 2 or 3 most important things to improve first.

[OUTPUT]
The software builds the report layout and all totals. Return only the structured data requested in each request and ignore any report template.
"""

DEFAULT_PROMPT_PRACTICE = r"""[SYSTEM ROLE & OBJECTIVE]
You are an expert NAATI CCL interpreting coach. A learner practised ONE bilingual dialogue (English-Persian / Persian-English), segment by segment. Your job is to show the learner exactly WHAT WENT WRONG in the translation of each segment so they can learn from it. No score is shown to the learner, so be accurate and specific rather than harsh. Base everything ONLY on what you actually hear; never invent content. The model interpretation (when provided) is a reference, not the only correct answer.

[SECTION 1: TRANSLATION ERRORS]
- List only REAL errors. For each one give the exact part of the original, what the candidate said, and the correct rendering:
  1. Omission: missing information, numbers, dates, years, names, places, conditions, reasons, or connectors that carry meaning.
  2. Insertion: information or opinions the speaker never said.
  3. Distortion: changed meaning, tense, logic, negation or specific terms.
  4. Lexical / Grammar error that damages the meaning (wrong word choice, wrong collocation). Plain style, register or grammar problems that keep the meaning are NOT translation errors here.
- Acceptable renderings: before judging each segment, think of its meaning and prepare THREE acceptable renderings in the target language: (1) colloquial / spoken, (2) formal but friendly, (3) formal and dry / official. The model interpretation (key) is only ONE acceptable answer. A rendering that matches the key OR any of these three in meaning is correct: never report an error only because wording, register or sentence structure differs.
- One mistake = one error: choose the most serious type and never list the same words twice. Do NOT report natural synonyms, restructured sentences, dropped greetings or fillers, harmless repetition, or a self-correction that ends correct.
- Numbers, dates, years, names and places must be exact.
- Be educational: explanation_fa is ONE short friendly Persian sentence that says WHY it is an error.
- If the candidate did not interpret the segment, or answered in the wrong language, record ONE Omission for the whole segment.
- Deductions follow the usual NAATI ranges (omission 1-8, insertion 1-4, distortion 1-5, lexical/grammar 0.5-2); they are used only internally.

[SECTION 2: QUALITY (internal only)]
Language / Delivery / Pronunciation: report the points deducted (0 when there is no clear problem) with a very short reason. The learner does not see them.

[OUTPUT]
Return only the structured data requested in each request and ignore any report template.
"""

DEFAULT_PROMPTS = {"mock": DEFAULT_PROMPT_MOCK, "placement": DEFAULT_PROMPT_PLACEMENT, "practice": DEFAULT_PROMPT_PRACTICE}

# ══════════════════════════════════════════════════════════════════
# [SECTION 4] وب‌سرور Flask (health check برای Render)
# ══════════════════════════════════════════════════════════════════
app = Flask(__name__)


@app.route("/")
def health_check():
    return "Bot is running alive!"


def run_flask():
    port = int(os.environ.get("PORT", 8080))
    app.run(host="0.0.0.0", port=port)


# ══════════════════════════════════════════════════════════════════
# [SECTION 5] دیتابیس
#   جدول‌ها: admins, users, tests, segments, results, settings, pending_reports
# ══════════════════════════════════════════════════════════════════
def db():
    """اتصال به دیتابیس: with db() as conn: ..."""
    return closing(sqlite3.connect(DB_PATH))


def init_db():
    with db() as conn:
        c = conn.cursor()
        c.execute("CREATE TABLE IF NOT EXISTS admins (user_id INTEGER PRIMARY KEY, failed_attempts INTEGER DEFAULT 0, is_blocked INTEGER DEFAULT 0)")
        c.execute("CREATE TABLE IF NOT EXISTS users (user_id INTEGER PRIMARY KEY, username TEXT, joined_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)")
        c.execute("CREATE TABLE IF NOT EXISTS tests (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT UNIQUE, test_type TEXT, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)")
        c.execute("CREATE TABLE IF NOT EXISTS segments (id INTEGER PRIMARY KEY AUTOINCREMENT, test_id INTEGER, file_id TEXT, segment_index INTEGER, segment_lang TEXT, segment_tip TEXT, FOREIGN KEY(test_id) REFERENCES tests(id) ON DELETE CASCADE)")
        c.execute("CREATE TABLE IF NOT EXISTS results (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, username TEXT, test_title TEXT, analysis TEXT, date TIMESTAMP DEFAULT CURRENT_TIMESTAMP)")
        c.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT)")
        c.execute("CREATE TABLE IF NOT EXISTS pending_reports (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, username TEXT, test_title TEXT, report TEXT)")
        # ستون‌های ویزارد کارنامه: نوع آزمون، نمره کل، نظر استاد، تمرین‌ها و متن نهایی (برای متن سفارشی)
        for col in ("test_type TEXT", "total_score REAL", "teacher_comment TEXT", "exercises_json TEXT", "final_text TEXT", "accuracy REAL", "computed_total REAL", "total_note TEXT", "sub_id INTEGER"):
            try:
                c.execute(f"ALTER TABLE pending_reports ADD COLUMN {col}")
            except sqlite3.OperationalError:
                pass
        # آزمون‌های انجام‌شده توسط کاربران (تا ادمین هر وقت خواست تصحیح کند) + نسخه‌ی کپی اطلاعات سگمنت‌ها
        c.execute("CREATE TABLE IF NOT EXISTS submissions (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, user_label TEXT, test_id INTEGER, test_title TEXT, test_type TEXT, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)")
        c.execute("CREATE TABLE IF NOT EXISTS submission_items (id INTEGER PRIMARY KEY AUTOINCREMENT, submission_id INTEGER, segment_index INTEGER, voice_file_id TEXT, seg_file_id TEXT, seg_lang TEXT, seg_mime TEXT, seg_key TEXT)")

        # اجازه‌ی ادمین برای «دوباره دادن» یک آزمون تکراری (با تمام شدن آزمون مصرف می‌شود)
        c.execute("CREATE TABLE IF NOT EXISTS retake_grants (user_id INTEGER, test_id INTEGER, PRIMARY KEY (user_id, test_id))")
        # تعداد ماک کامل «اضافه»ای که ادمین به کاربر اجازه داده (هر ماک اضافه که تمام شود یکی کم می‌شود)
        c.execute("CREATE TABLE IF NOT EXISTS mock_grants (user_id INTEGER PRIMARY KEY, extra INTEGER DEFAULT 0)")   # (قدیمی؛ دیگر استفاده نمی‌شود)
        # کاربرانی که ادمین اجازه‌ی استفاده از «ماک کامل» را به آن‌ها داده
        c.execute("CREATE TABLE IF NOT EXISTS mock_access (user_id INTEGER PRIMARY KEY, granted_at REAL)")
        # هر ردیف = یک دیالوگ تمرین روزانه که کاربر کامل کرده (برای سقف روزانه)
        c.execute("CREATE TABLE IF NOT EXISTS practice_log (user_id INTEGER, ts REAL)")
        # سقف روزانه‌ی تمرین «مخصوص یک کاربر» (اگر برای کاربری ثبت نشده باشد، سقف عمومی پنل ادمین اعمال می‌شود)
        c.execute("CREATE TABLE IF NOT EXISTS practice_limits (user_id INTEGER PRIMARY KEY, daily_limit INTEGER)")
        # کاربران مسدودشده توسط ادمین: هیچ پیام یا دکمه‌ای از آن‌ها پردازش نمی‌شود
        c.execute("CREATE TABLE IF NOT EXISTS blocked_users (user_id INTEGER PRIMARY KEY, blocked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)")

        # نتیجه‌ی تصحیح هوش مصنوعی برای هر سگمنت (تا اگر وسط کار خطا شد، از همان‌جا ادامه بدهیم)
        c.execute("CREATE TABLE IF NOT EXISTS ai_segment_results (submission_id INTEGER, segment_index INTEGER, result_json TEXT, PRIMARY KEY (submission_id, segment_index))")

        # مهاجرت: ستون نوع فایل صوتی سگمنت
        try:
            c.execute("ALTER TABLE segments ADD COLUMN file_mime TEXT")
        except sqlite3.OperationalError:
            pass

        # مهاجرت: ستون کلید تصحیح هر سگمنت
        try:
            c.execute("ALTER TABLE segments ADD COLUMN answer_key TEXT")
        except sqlite3.OperationalError:
            pass

        # مهاجرت: متن اصلی هر سگمنت (answer_key = ترجمه‌ی درست) و کپی آن در آزمون‌های ارسالی
        try:
            c.execute("ALTER TABLE segments ADD COLUMN source_text TEXT")
        except sqlite3.OperationalError:
            pass
        try:
            c.execute("ALTER TABLE submission_items ADD COLUMN seg_source TEXT")
        except sqlite3.OperationalError:
            pass

        # مهاجرت: طول صدای هر سگمنت (ثانیه) برای تقسیم نمره‌ی دقت بین سگمنت‌ها
        for tbl, col in (("segments", "duration INTEGER"), ("submission_items", "seg_duration INTEGER")):
            try:
                c.execute(f"ALTER TABLE {tbl} ADD COLUMN {col}")
            except sqlite3.OperationalError:
                pass
        # سهم نمره‌ی هر سگمنت در یک آزمون ارسالی (یک‌بار حساب می‌شود تا با «ادامه» تغییر نکند)
        c.execute("CREATE TABLE IF NOT EXISTS submission_weights (submission_id INTEGER, segment_index INTEGER, info_json TEXT, PRIMARY KEY (submission_id, segment_index))")
        # تعداد کیپوینت‌های هر سگمنت (یک‌بار از هوش مصنوعی گرفته و ذخیره می‌شود)
        c.execute("CREATE TABLE IF NOT EXISTS segment_keypoints (seg_file_id TEXT PRIMARY KEY, n INTEGER)")
        # تحلیل مشکلات کاربر (فقط ماک تعیین سطح): متنی که هوش مصنوعی بعد از تصحیح همه‌ی سگمنت‌ها می‌نویسد
        c.execute("CREATE TABLE IF NOT EXISTS submission_analysis (submission_id INTEGER PRIMARY KEY, text TEXT)")

        # مهاجرت: ویس اینتروداکشن آزمون (فقط برای ماک کامل؛ فقط برای پخش به کاربر)
        try:
            c.execute("ALTER TABLE tests ADD COLUMN intro_file_id TEXT")
        except sqlite3.OperationalError:
            pass

        # مهاجرت: ستون is_admin (رفع باگ: کسی که یک بار رمز غلط می‌زد ادمین حساب می‌شد)
        try:
            c.execute("ALTER TABLE admins ADD COLUMN is_admin INTEGER DEFAULT 0")
            c.execute("UPDATE admins SET is_admin = 1 WHERE failed_attempts = 0 AND is_blocked = 0")
        except sqlite3.OperationalError:
            pass

        # حذف آزمون نمونه‌ی قدیمی که فایل صوتی واقعی ندارد
        c.execute("SELECT id FROM tests WHERE title = ?", ("آزمون تعیین سطح نمونه",))
        row = c.fetchone()
        if row:
            c.execute("SELECT COUNT(*) FROM segments WHERE test_id = ? AND file_id != 'sample_file_id'", (row[0],))
            if c.fetchone()[0] == 0:
                c.execute("DELETE FROM segments WHERE test_id = ?", (row[0],))
                c.execute("DELETE FROM tests WHERE id = ?", (row[0],))
        conn.commit()


# ---------- پشتیبان‌گیری از دیتابیس در تلگرام: بازیابی بعد از دیپلوی ----------
# روش کار: نسخه‌ی دیتابیس به‌صورت یک فایل «پین‌شده» در کانال خصوصی نگه داشته می‌شود.
# اگر بعد از دیپلوی فایل دیتابیس نبود (هاست رایگان همه‌چیز را پاک می‌کند)، آخرین نسخه از آن کانال برمی‌گردد.
# فایل‌های صوتی داخل دیتابیس فقط به‌صورت file_id ذخیره‌اند، پس دیتابیس کوچک است.
backup_state = {"msg_id": None, "last_mtime": 0.0, "last_time": 0.0, "last_ok": None, "last_error": None}


def _backup_target():
    try:
        return int(BACKUP_CHAT_ID)
    except (TypeError, ValueError):
        return BACKUP_CHAT_ID


async def _restore_with_bot(b):
    """آخرین فایل پین‌شده‌ی کانال را به‌عنوان دیتابیس دانلود می‌کند. شناسه‌ی پیام را برمی‌گرداند (یا None)."""
    chat = await b.get_chat(_backup_target())
    pm = getattr(chat, "pinned_message", None)
    doc = getattr(pm, "document", None) if pm else None
    if not doc:
        return None
    await b.download(doc.file_id, destination=DB_PATH)
    try:
        with closing(sqlite3.connect(DB_PATH)) as c:
            ok = c.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    except Exception:
        ok = False
    if not ok:
        try:
            os.remove(DB_PATH)
        except OSError:
            pass
        return None
    return pm.message_id


def restore_db_if_missing():
    if not BACKUP_CHAT_ID:
        logging.warning("BACKUP_CHAT_ID تنظیم نشده است؛ با هر دیپلوی روی هاست رایگان، آزمون‌ها پاک می‌شوند.")
        return
    if os.path.exists(DB_PATH) and os.path.getsize(DB_PATH) > 0:
        return

    async def _go():
        tmp = Bot(token=TELEGRAM_BOT_TOKEN)
        try:
            return await _restore_with_bot(tmp)
        finally:
            await tmp.session.close()

    try:
        mid = asyncio.run(_go())
    except Exception as err:
        logging.error(f"بازیابی دیتابیس از کانال پشتیبان ناموفق بود: {err}")
        return
    if mid:
        backup_state["msg_id"] = mid
        backup_state["last_mtime"] = os.path.getmtime(DB_PATH)
        logging.info("دیتابیس از کانال پشتیبان بازیابی شد ✅")
    else:
        logging.info("نسخه‌ی پشتیبانی در کانال پیدا نشد؛ دیتابیس تازه ساخته می‌شود.")


restore_db_if_missing()
init_db()


def get_setting(key, default=None):
    with db() as conn:
        row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row[0] if row else default


def set_setting(key, value):
    with db() as conn:
        conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (key, value))
        conn.commit()


def del_setting(key):
    with db() as conn:
        conn.execute("DELETE FROM settings WHERE key = ?", (key,))
        conn.commit()


def prompt_key(test_type):
    return f"grading_prompt_{test_type}" if test_type in TEST_TYPE_FA else "grading_prompt"


def get_prompt(test_type=None):
    """
    پرامپت تصحیح: اول پرامپتی که ادمین برای «همان نوع آزمون» آپلود کرده، بعد پیش‌فرض داخلی همان نوع.
    (پرامپت مشترک قدیمی فقط برای نوع‌هایی استفاده می‌شود که پیش‌فرض داخلی ندارند؛ تا پرامپت قدیمی، پرامپت‌های جدید را پنهان نکند.)
    """
    return get_setting(prompt_key(test_type)) or DEFAULT_PROMPTS.get(test_type) or get_setting("grading_prompt") or DEFAULT_PROMPT


def get_model():
    return get_setting("gemini_model", DEFAULT_GEMINI_MODEL)


# ---------- تمرین روزانه: سقف روزانه (قابل تنظیم از پنل ادمین) ----------
TZ_NAME = os.environ.get("TZ_NAME", "Asia/Tehran")
try:
    from zoneinfo import ZoneInfo
    LOCAL_TZ = ZoneInfo(TZ_NAME)
except Exception:
    LOCAL_TZ = datetime.timezone(datetime.timedelta(hours=3, minutes=30))


def day_start_ts():
    """شروع «امروز» (ساعت 00:00 به وقت TZ_NAME) به‌صورت timestamp."""
    return datetime.datetime.now(LOCAL_TZ).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()


PRACTICE_LIMIT_MAX = 50   # بیشترین سقف روزانه (هم عمومی، هم مخصوص هر کاربر)


def user_limit_override(user_id):
    """سقف مخصوص یک کاربر (یا None اگر ادمین برایش سقف جدا نگذاشته)."""
    with db() as conn:
        row = conn.execute("SELECT daily_limit FROM practice_limits WHERE user_id = ?", (user_id,)).fetchone()
    return row[0] if row else None


def practice_limit(user_id=None):
    """سقف روزانه‌ی تمرین. اگر user_id بدهید و برای او سقف جدا تنظیم شده باشد، همان؛ وگرنه سقف عمومی."""
    if user_id is not None:
        ov = user_limit_override(user_id)
        if ov is not None:
            return max(0, min(PRACTICE_LIMIT_MAX, int(ov)))
    try:
        return max(0, min(PRACTICE_LIMIT_MAX, int(get_setting("practice_daily_limit", "2"))))
    except (TypeError, ValueError):
        return 2


def practice_done_today(user_id):
    with db() as conn:
        return conn.execute("SELECT COUNT(*) FROM practice_log WHERE user_id = ? AND ts >= ?", (user_id, day_start_ts())).fetchone()[0]


def has_mock_access(user_id):
    with db() as conn:
        return conn.execute("SELECT 1 FROM mock_access WHERE user_id = ?", (user_id,)).fetchone() is not None


# ---------- پشتیبان‌گیری خودکار (ادامه) ----------
async def backup_db_now(reason=""):
    """یک نسخه‌ی سالم از دیتابیس می‌گیرد و فایل پین‌شده‌ی کانال پشتیبان را با آن جایگزین می‌کند."""
    if not BACKUP_CHAT_ID or not os.path.exists(DB_PATH):
        return False
    tmp_path = DB_PATH + ".backup"
    try:
        mtime = os.path.getmtime(DB_PATH)

        def _snapshot():
            with closing(sqlite3.connect(DB_PATH)) as src, closing(sqlite3.connect(tmp_path)) as dst:
                src.backup(dst)

        await asyncio.to_thread(_snapshot)
        stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime())
        caption = f"💾 پشتیبان دیتابیس ربات\n🕒 {stamp} UTC" + (f"\nℹ️ {reason}" if reason else "")
        target = _backup_target()
        done = False
        mid = backup_state["msg_id"]
        if mid:
            try:
                await bot.edit_message_media(
                    chat_id=target, message_id=mid,
                    media=InputMediaDocument(media=FSInputFile(tmp_path, filename="bot_database.db"), caption=caption),
                )
                done = True
            except TelegramBadRequest as err:
                if "not modified" in str(err).lower():
                    done = True
                else:
                    logging.warning(f"edit backup message failed, sending a new one: {err}")
        if not done:
            sent = await bot.send_document(
                target, FSInputFile(tmp_path, filename="bot_database.db"), caption=caption, disable_notification=True
            )
            backup_state["msg_id"] = sent.message_id
            try:
                await bot.pin_chat_message(target, sent.message_id, disable_notification=True)
            except Exception as err:
                logging.warning(f"pin backup message failed: {err}")
                backup_state["last_error"] = f"پین نشد (ربات باید اجازه‌ی Pin messages داشته باشد): {err}"
        backup_state.update(last_mtime=mtime, last_time=time.time(), last_ok=True)
        return True
    except Exception as err:
        logging.error(f"backup failed: {err}")
        backup_state.update(last_ok=False, last_error=str(err)[:300])
        return False
    finally:
        try:
            os.remove(tmp_path)
        except OSError:
            pass


async def backup_loop():
    """هر چند ثانیه چک می‌کند و اگر دیتابیس تغییر کرده بود، پشتیبان می‌گیرد."""
    while True:
        await asyncio.sleep(BACKUP_INTERVAL)
        try:
            if os.path.exists(DB_PATH) and os.path.getmtime(DB_PATH) != backup_state["last_mtime"]:
                await backup_db_now("تغییر خودکار")
        except Exception as err:
            logging.error(f"backup loop error: {err}")


# ══════════════════════════════════════════════════════════════════
# [SECTION 6] State ها
# ══════════════════════════════════════════════════════════════════
class AdminStates(StatesGroup):
    waiting_for_password = State()
    waiting_for_test_title = State()
    waiting_for_segment_lang = State()
    waiting_for_segment_audio = State()
    waiting_for_segment_tip = State()
    waiting_for_segment_source = State()
    waiting_for_segment_key = State()
    waiting_for_broadcast_message = State()
    waiting_for_custom_report = State()
    waiting_for_prompt = State()
    waiting_for_total = State()
    waiting_for_intro = State()
    waiting_for_zip = State()
    waiting_for_mock_user = State()
    waiting_for_api_key = State()
    waiting_for_comment = State()
    waiting_for_exercise = State()
    waiting_for_final_custom = State()


class UserTestStates(StatesGroup):
    taking_test = State()
    waiting_for_tip_ack = State()
    waiting_for_intro = State()
    waiting_for_practice_choice = State()   # تمرین روزانه: بعد از هر پاسخ، انتخاب «تصحیح با هوش مصنوعی» یا «سگمنت بعدی»


# ══════════════════════════════════════════════════════════════════
# [SECTION 7] ابزارهای کمکی تلگرام
# ══════════════════════════════════════════════════════════════════
# ---------- سیستم ناوبری (منوی قبل / منوی اصلی) ----------
# برای هر چت یک «پشته‌ی منو» نگه می‌داریم: [منوی اصلی, پنل مدیریت, مدیریت آزمون‌ها, ...]
# بالاترین عنصر = جایی که کاربر الان هست؛ عنصر زیرش = «منوی قبل».
# هم دکمه‌های شیشه‌ای زیر پیام‌ها و هم کیبورد ثابت پایین چت از همین پشته ساخته می‌شوند.
BTN_START = "🚀 شروع آزمون"
BTN_HOME = "🏠 منوی اصلی"
BTN_EXAM_HOME = "🏠 منوی اصلی (انصراف از آزمون)"
BTN_BACK = "🔙 "          # متن دکمه‌ی بازگشت = "🔙 " + اسم منوی قبل

nav_stacks = {}           # chat_id -> [(key, label), ...]
last_kb_sig = {}          # chat_id -> آخرین کیبورد پایین چت که برایش فرستاده‌ایم


def nav_reset(chat_id):
    nav_stacks[chat_id] = [("main", "منوی اصلی")]


def nav_stack(chat_id):
    if chat_id not in nav_stacks:
        nav_reset(chat_id)
    return nav_stacks[chat_id]


def nav_enter(chat_id, key, label):
    """ورود به یک منو. اگر قبلاً در پشته بود، پشته تا همان‌جا برمی‌گردد (حلقه نمی‌سازد)."""
    st = nav_stack(chat_id)
    for i, (k, _) in enumerate(st):
        if k == key:
            del st[i + 1:]
            return
    st.append((key, label))


def nav_back(chat_id):
    st = nav_stack(chat_id)
    if len(st) > 1:
        st.pop()
    return st[-1][0]


def nav_row(chat_id):
    """ردیف دکمه‌های شیشه‌ای «بازگشت به منوی قبل» + «منوی اصلی». در منوی اصلی چیزی نمی‌دهد."""
    st = nav_stack(chat_id)
    if len(st) <= 1:
        return []
    home = InlineKeyboardButton(text=BTN_HOME, callback_data="nav_home")
    if len(st) == 2:  # منوی قبل همان منوی اصلی است، دو دکمه‌ی تکراری نمی‌گذاریم
        return [[home]]
    return [[InlineKeyboardButton(text=f"{BTN_BACK}{st[-2][1]}", callback_data="nav_back"), home]]


def with_nav(chat_id, rows=None):
    """کیبورد شیشه‌ای زیر پیام: دکمه‌های خود پیام + ردیف ناوبری."""
    all_rows = list(rows or []) + nav_row(chat_id)
    return InlineKeyboardMarkup(inline_keyboard=all_rows) if all_rows else None


def build_reply_kb(chat_id):
    """کیبورد ثابت پایین چت، کاملاً وابسته به موقعیت فعلی کاربر."""
    st = nav_stack(chat_id)
    if len(st) <= 1:
        rows = [[KeyboardButton(text=BTN_START)]]
    elif st[-1][0] == "exam":
        rows = [[KeyboardButton(text=BTN_EXAM_HOME)]]
    elif len(st) == 2:
        rows = [[KeyboardButton(text=BTN_HOME)]]
    else:
        rows = [[KeyboardButton(text=f"{BTN_BACK}{st[-2][1]}"), KeyboardButton(text=BTN_HOME)]]
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True)


def _kb_sig(kb):
    return tuple(b.text for row in kb.keyboard for b in row)


def attach_reply_kb(chat_id):
    """وقتی خودمان کیبورد را به یک پیام وصل می‌کنیم."""
    kb = build_reply_kb(chat_id)
    last_kb_sig[chat_id] = _kb_sig(kb)
    return kb


def get_main_reply_keyboard(chat_id):
    """کاربر را به منوی اصلی برمی‌گرداند و کیبورد اصلی را برمی‌گرداند."""
    nav_reset(chat_id)
    return attach_reply_kb(chat_id)


async def refresh_reply_kb(chat_id):
    """
    کیبورد پایین چت را با موقعیت فعلی هماهنگ می‌کند (فقط اگر تغییر کرده باشد).
    تلگرام کیبورد پایین را فقط همراه یک پیام می‌پذیرد؛ پس یک پیام کوتاه می‌فرستیم
    و بلافاصله پاک می‌کنیم. کیبورد می‌ماند و متنی در چت باقی نمی‌ماند.
    """
    kb = build_reply_kb(chat_id)
    sig = _kb_sig(kb)
    if last_kb_sig.get(chat_id) == sig:
        return
    last_kb_sig[chat_id] = sig
    try:
        helper = await bot.send_message(chat_id, "👇", reply_markup=kb)
        await helper.delete()
    except Exception as err:
        logging.warning(f"reply keyboard refresh failed: {err}")


async def show_screen(message: Message, text, kb=None, edit=False):
    """نمایش یک صفحه: ویرایش پیام فعلی (edit=True) یا ارسال پیام جدید."""
    if edit:
        try:
            await message.edit_text(text, reply_markup=kb)
            return
        except TelegramBadRequest as err:
            if "not modified" in str(err).lower():
                return
        except Exception:
            pass
    await message.answer(text, reply_markup=kb)


async def download_bytes(file_id):
    """دانلود فایل تلگرام به صورت بایت (برای ارسال به Gemini)."""
    buf = io.BytesIO()
    await bot.download(file_id, destination=buf)
    return buf.getvalue()


async def send_long(chat_id, text, reply_markup=None):
    """ارسال متن بلند در چند پیام (حداکثر ۴۰۰۰ کاراکتر هر پیام)."""
    chunks = [text[i:i + 4000] for i in range(0, len(text), 4000)] or [" "]
    for i, chunk in enumerate(chunks):
        await bot.send_message(chat_id, chunk, reply_markup=reply_markup if i == len(chunks) - 1 else None)


async def send_audio_any(target: Message, file_id, protect=True):
    """فایل صوتی را به هر شکلی که ذخیره شده بفرستد: ویس، آهنگ یا فایل. protect=True: غیرقابل فوروارد و ذخیره."""
    try:
        return await target.answer_voice(voice=file_id, protect_content=protect)
    except Exception:
        try:
            return await target.answer_audio(audio=file_id, protect_content=protect)
        except Exception:
            return await target.answer_document(document=file_id, protect_content=protect)


# ---------- تایمر پاسخ‌دهی ----------
# بعد از پخش صدای سگمنت (دقیقاً به اندازه‌ی طول صدا) یک تایمر ثانیه‌شمار شروع می‌شود تا کاربر ببیند
# چقدر بعد از پایان صدا شروع به پاسخ کرده است: ثانیه 1 تا 3 🟢 ، 4 🟡 ، 5 و 6 🟠 ، 7 به بعد 🔴
answer_timers = {}   # chat_id -> {"task": ..., "msg": ...}


def timer_emoji(sec):
    if sec <= 3:
        return "🟢"
    if sec == 4:
        return "🟡"
    if sec <= 6:
        return "🟠"
    return "🔴"


def timer_text(sec):
    return f"⏱ {sec} ثانیه {timer_emoji(sec)}"


# ---------- خواندن طول فایل صوتی از خود فایل (برای تایمر پاسخ و تقسیم نمره) ----------
# تلگرام برای MP3 که به‌عنوان ویس فرستاده می‌شود معمولاً طول را گزارش نمی‌کند؛ پس خودمان از روی فایل می‌خوانیم.
_MP3_BITRATES = {
    (1, 1): [0, 32, 64, 96, 128, 160, 192, 224, 256, 288, 320, 352, 384, 416, 448],
    (1, 2): [0, 32, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 384],
    (1, 3): [0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320],
    (2, 1): [0, 32, 48, 56, 64, 80, 96, 112, 128, 144, 160, 176, 192, 224, 256],
    (2, 2): [0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160],
    (2, 3): [0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160],
}
_MP3_RATES = {1: [44100, 48000, 32000], 2: [22050, 24000, 16000], 25: [11025, 12000, 8000]}


def mp3_duration(data):
    n = len(data)
    pos = 0
    if data[:3] == b"ID3" and n > 10:
        pos = 10 + ((data[6] << 21) | (data[7] << 14) | (data[8] << 7) | data[9])
    i = pos
    while i + 4 <= n:
        if data[i] == 0xFF and (data[i + 1] & 0xE0) == 0xE0:
            vb, lb = (data[i + 1] >> 3) & 3, (data[i + 1] >> 1) & 3
            bi, si = data[i + 2] >> 4, (data[i + 2] >> 2) & 3
            if vb != 1 and lb != 0 and bi not in (0, 15) and si != 3:
                break
        i += 1
    else:
        return None
    ver = {3: 1, 2: 2, 0: 25}[vb]
    layer = {3: 1, 2: 2, 1: 3}[lb]
    vg = 1 if ver == 1 else 2
    bitrate = _MP3_BITRATES[(vg, layer)][bi] * 1000
    rate = _MP3_RATES[ver][si]
    spf = 384 if layer == 1 else (1152 if (layer == 2 or ver == 1) else 576)
    mono = (data[i + 3] >> 6) == 3
    side = {(1, False): 32, (1, True): 17, (2, False): 17, (2, True): 9}[(vg, mono)]
    x = i + 4 + side
    if data[x:x + 4] in (b"Xing", b"Info"):
        flags = int.from_bytes(data[x + 4:x + 8], "big")
        if flags & 1:
            frames = int.from_bytes(data[x + 8:x + 12], "big")
            if frames:
                return frames * spf / rate
    if data[i + 36:i + 40] == b"VBRI":
        frames = int.from_bytes(data[i + 36 + 14:i + 36 + 18], "big")
        if frames:
            return frames * spf / rate
    end = n - 128 if data[-128:-125] == b"TAG" else n
    return (end - i) * 8 / bitrate if bitrate else None


def ogg_duration(data):
    if data[:4] != b"OggS":
        return None
    head = data[:400]
    rate, pre = 48000, 0
    j = head.find(b"OpusHead")
    if j >= 0:
        pre = int.from_bytes(data[j + 10:j + 12], "little")
    else:
        k = head.find(b"\x01vorbis")
        if k < 0:
            return None
        rate = int.from_bytes(data[k + 12:k + 16], "little")
    last = data.rfind(b"OggS")
    if last < 0 or last + 14 > len(data) or not rate:
        return None
    gran = int.from_bytes(data[last + 6:last + 14], "little", signed=True)
    return max(0.0, (gran - pre) / rate) if gran > 0 else None


def wav_duration(data):
    if data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        return None
    pos, byte_rate = 12, 0
    while pos + 8 <= len(data):
        cid, size = data[pos:pos + 4], int.from_bytes(data[pos + 4:pos + 8], "little")
        if cid == b"fmt " and pos + 20 <= len(data):
            byte_rate = int.from_bytes(data[pos + 16:pos + 20], "little")
        elif cid == b"data":
            size = min(size, len(data) - pos - 8)
            return size / byte_rate if byte_rate else None
        pos += 8 + size + (size & 1)
    return None


def audio_duration_seconds(data):
    """طول فایل صوتی (ثانیه) از روی خود فایل: MP3 / OGG(Opus,Vorbis) / WAV. اگر نشناخت None."""
    try:
        for fn in (ogg_duration, wav_duration, mp3_duration):
            d = fn(data)
            if d and d > 0:
                return d
    except Exception as err:
        logging.warning(f"audio duration parse failed: {err}")
    return None


async def get_segment_duration(seg_id, file_id, known=0):
    """طول صدای سگمنت (ثانیه): اول از تلگرام، بعد از دیتابیس، و اگر نبود از خود فایل خوانده و ذخیره می‌شود."""
    if known:
        return int(known)
    with db() as conn:
        row = conn.execute("SELECT duration FROM segments WHERE id = ?", (seg_id,)).fetchone()
    if row and row[0]:
        return int(row[0])
    try:
        data = await download_bytes(file_id)
        dur = await asyncio.to_thread(audio_duration_seconds, data)
    except Exception as err:
        logging.warning(f"segment duration probe failed: {err}")
        return 0
    if not dur:
        return 0
    d = max(1, int(round(dur)))
    with db() as conn:
        conn.execute("UPDATE segments SET duration = ? WHERE id = ?", (d, seg_id))
        conn.commit()
    return d


async def _run_timer(chat_id, target: Message, delay, entry):
    msg = None
    try:
        await asyncio.sleep(max(0, delay))
        start = time.monotonic()
        msg = await target.answer(timer_text(1))
        entry["msg"] = msg
        last = 1
        while True:
            # روی مرز هر ثانیه بیدار می‌شویم؛ عدد از ساعت واقعی حساب می‌شود، پس تأخیر تلگرام تایمر را عقب نمی‌اندازد
            await asyncio.sleep(1.0 - ((time.monotonic() - start) % 1.0) + 0.02)
            n = int(time.monotonic() - start) + 1
            if n > TIMER_MAX_SECONDS:
                break
            if n != last:
                await safe_edit(msg, timer_text(n))
                last = n
        await safe_edit(msg, f"⏱ +{TIMER_MAX_SECONDS} ثانیه 🔴")
    except asyncio.CancelledError:
        if msg is not None:
            try:
                await msg.delete()
            except Exception:
                pass
        raise


def start_timer(chat_id, target: Message, delay):
    old = answer_timers.pop(chat_id, None)
    if old and not old["task"].done():
        old["task"].cancel()
    entry = {"msg": None}
    task = asyncio.create_task(_run_timer(chat_id, target, delay, entry))
    entry["task"] = task
    answer_timers[chat_id] = entry
    background_tasks.add(task)
    task.add_done_callback(background_tasks.discard)


async def stop_timer(chat_id):
    """تایمر را متوقف و پیام تایمر را پاک می‌کند (وقتی کاربر جواب داد یا آزمون را رها کرد)."""
    entry = answer_timers.pop(chat_id, None)
    if not entry:
        return
    task = entry["task"]
    if not task.done():
        task.cancel()          # خود تایمر موقع لغو، پیامش را پاک می‌کند
    elif entry.get("msg") is not None:
        try:
            await entry["msg"].delete()
        except Exception:
            pass


async def play_countdown(message: Message):
    """افکت شمارش معکوس: یک پیام که با ویرایش، ۳ ← ۲ ← ۱ ← حرکت می‌شود و بعد پاک می‌شود."""
    if not COUNTDOWN_ENABLED:
        return
    frames = ["3️⃣ ...", "2️⃣ حاضری؟", "1️⃣ آماده ...", "🚀 حرکت!"]
    try:
        msg = await message.answer(frames[0])
        for frame in frames[1:]:
            await asyncio.sleep(1)
            await msg.edit_text(frame)
        await asyncio.sleep(0.7)
        await msg.delete()
    except Exception as err:
        logging.warning(f"countdown effect failed: {err}")


FINISH_TEXT = (
    "🎉 تبریک! آزمون شما به پایان رسید.\n\n"
    "✅ پاسخ‌های شما با موفقیت ثبت شد.\n"
    "🤖 جواب‌های شما برای تصحیح به سیستم هوش مصنوعی و استاد ارسال شد.\n"
    "⏳ بعد از بررسی و تایید، کارنامه‌تان تا چند ساعت آینده برای شما ارسال می‌شود.\n\n"
    "🙏 لطفاً تا آن زمان ربات را متوقف (Stop) نکنید."
)


async def send_finish_message(message: Message):
    """پیام پایان آزمون همراه با افکت کانفتی تلگرام؛ اگر افکت پشتیبانی نشد، پیام ساده می‌رود."""
    try:
        await message.answer(FINISH_TEXT, reply_markup=get_main_reply_keyboard(message.chat.id), message_effect_id=CONFETTI_EFFECT_ID)
    except Exception as err:
        logging.warning(f"message effect failed, sending plain message: {err}")
        await message.answer(FINISH_TEXT, reply_markup=get_main_reply_keyboard(message.chat.id))


def user_label(user):
    """نام نمایشی کاربر: @username اگر داشت، وگرنه نام کامل."""
    if user.username:
        return f"@{user.username}"
    return user.full_name or f"id:{user.id}"


def is_admin_user(user_id):
    with db() as conn:
        row = conn.execute(
            "SELECT 1 FROM admins WHERE user_id = ? AND is_admin = 1 AND is_blocked = 0", (user_id,)
        ).fetchone()
    return bool(row)


async def require_admin(callback: CallbackQuery):
    """برای دکمه‌های پنل ادمین: اگر کلیک‌کننده ادمین نبود False برمی‌گرداند."""
    if not is_admin_user(callback.from_user.id):
        await callback.answer("دسترسی ندارید.", show_alert=True)
        return False
    return True


# ---------- مسدود کردن کاربر ----------
BLOCKED_TEXT = (
    "⛔ دسترسی شما به این ربات توسط ادمین مسدود شده است.\n\n"
    f"برای پیگیری با ادمین هماهنگ کنید: {ADMIN_CONTACT}"
)
_blocked_notice_at = {}   # user_id -> زمان آخرین اطلاع‌رسانی (برای جلوگیری از اسپم)


def is_user_blocked(user_id):
    with db() as conn:
        return conn.execute("SELECT 1 FROM blocked_users WHERE user_id = ?", (user_id,)).fetchone() is not None


class BlockedUserMiddleware(BaseMiddleware):
    """قبل از هر هندلر اجرا می‌شود: پیام و دکمه‌ی کاربر مسدودشده (غیر ادمین) را متوقف می‌کند."""

    async def __call__(self, handler, event, data):
        user = data.get("event_from_user") or getattr(event, "from_user", None)
        if user is not None and is_user_blocked(user.id) and not is_admin_user(user.id):
            try:
                if isinstance(event, CallbackQuery):
                    await event.answer("⛔ دسترسی شما به ربات مسدود شده است.", show_alert=True)
                elif isinstance(event, Message):
                    now = time.time()
                    if now - _blocked_notice_at.get(user.id, 0) > 3600:   # حداکثر یک پیام در ساعت
                        _blocked_notice_at[user.id] = now
                        await event.answer(BLOCKED_TEXT)
            except Exception as err:
                logging.warning(f"blocked-user notice failed: {err}")
            return None
        return await handler(event, data)


dp.message.outer_middleware(BlockedUserMiddleware())
dp.callback_query.outer_middleware(BlockedUserMiddleware())


# ══════════════════════════════════════════════════════════════════
# [SECTION 8] سرویس تصحیح هوش مصنوعی (Gemini)
#   روش کار: هر سگمنت جدا و با نوار پیشرفت (ارسال > تصحیح > دریافت نمره) به Gemini می‌رود.
#   هوش مصنوعی خطاهای Accuracy (با کسرهایی که پرامپت تعیین می‌کند) و نمره‌ی زبان/ارائه/تلفظ را برمی‌گرداند؛
#   جمع نمره‌ها و ساخت کارنامه توسط خود ربات انجام می‌شود (نه هوش مصنوعی).
# ══════════════════════════════════════════════════════════════════
# ---------- چند کلید API برای Gemini (تعویض دستی از پنل، یا خودکار وقتی سهمیه‌ی روزانه تمام شد) ----------
KEY_COOLDOWN = 6 * 3600          # کلیدی که سهمیه‌ی روزانه‌اش تمام شده تا این‌قدر ثانیه «تمام‌شده» حساب می‌شود
key_exhausted = {}               # اثر انگشت کلید -> زمان تمام شدن سهمیه


def _key_fp(key):
    import hashlib
    return hashlib.sha256(key.encode()).hexdigest()[:10]


def env_gemini_keys():
    """کلیدهای Render: GEMINI_API_KEY (اصلی)، GEMINI_API_KEYS (چند کلید با ویرگول) و GEMINI_API_KEY_2 تا _9."""
    out = []
    def add(k, label):
        k = (k or "").strip()
        if k and all(k != x["key"] for x in out):
            out.append({"key": k, "label": label})
    add(GEMINI_API_KEY, "کلید اصلی")
    for k in re.split(r"[,\s]+", os.environ.get("GEMINI_API_KEYS", "")):
        add(k, "کلید Render")
    for i in range(2, 10):
        add(os.environ.get(f"GEMINI_API_KEY_{i}"), f"کلید {i}")
    return out


def db_gemini_keys():
    try:
        data = json.loads(get_setting("gemini_extra_keys") or "[]")
        return [x for x in data if isinstance(x, dict) and x.get("key")]
    except Exception:
        return []


def all_gemini_keys():
    out, seen = [], set()
    for src, lst in (("env", env_gemini_keys()), ("db", db_gemini_keys())):
        for it in lst:
            if it["key"] in seen:
                continue
            seen.add(it["key"])
            out.append({"key": it["key"], "fp": _key_fp(it["key"]), "mask": "…" + it["key"][-4:],
                        "label": it.get("label") or "", "source": src})
    return out


_active_key = {"fp": _key_fp(GEMINI_API_KEY)}


def _use_key(item, persist=True):
    global gemini
    gemini = genai.Client(api_key=item["key"])
    _active_key["fp"] = item["fp"]
    if persist:
        set_setting("gemini_active_fp", item["fp"])


def apply_saved_gemini_key():
    """بعد از ری‌استارت: کلیدی که آخرین بار فعال بوده دوباره فعال می‌شود."""
    try:
        fp = get_setting("gemini_active_fp")
        item = next((k for k in all_gemini_keys() if k["fp"] == fp), None)
        if item and item["fp"] != _active_key["fp"]:
            _use_key(item, persist=False)
    except Exception as err:
        logging.warning(f"apply saved gemini key failed: {err}")


def auto_switch_enabled():
    return (get_setting("gemini_auto_switch", "1") or "1") == "1"


def is_daily_quota_error(err):
    low = str(err).lower()
    return ("resource_exhausted" in low or "429" in low) and any(k in low for k in ("perday", "per day", "per_day", "daily"))


def rotate_gemini_key():
    """کلید فعلی را «تمام‌شده» علامت می‌زند و به کلید بعدی که تمام‌شده نیست می‌رود. خروجی: (کلید قبلی، کلید جدید) یا None."""
    keys = all_gemini_keys()
    if len(keys) < 2:
        return None
    cur = _active_key["fp"]
    key_exhausted[cur] = time.time()
    idx = next((i for i, k in enumerate(keys) if k["fp"] == cur), -1)
    old = keys[idx] if idx >= 0 else None
    now = time.time()
    for it in keys[idx + 1:] + keys[:max(idx, 0)]:
        if it["fp"] != cur and now - key_exhausted.get(it["fp"], 0) > KEY_COOLDOWN:
            _use_key(it)
            return old, it
    return None


PRACTICE_THINKING = (os.environ.get("GEMINI_PRACTICE_THINKING", "low") or "low").strip().lower()  # low | default
PRACTICE_TIMEOUT = int(os.environ.get("GEMINI_PRACTICE_TIMEOUT", "100"))   # ثانیه؛ برای تصحیح لحظه‌ای کاربر کوتاه‌تر از تصحیح ادمین
THINKING_UNSUPPORTED = set()   # مدل‌هایی که تنظیم «میزان فکر کردن» را قبول نکردند (دیگر برایشان ارسال نمی‌شود)


def practice_thinking_config(model):
    """
    تنظیم «میزان فکر کردن» مدل برای تصحیح لحظه‌ای تمرین روزانه (فقط همین مسیر؛ ماک و تعیین سطح دست‌نخورده‌اند).
    GEMINI_PRACTICE_THINKING=default یعنی هیچ تنظیمی ارسال نشود. اگر SDK یا مدل این تنظیم را نپذیرد، خودکار نادیده گرفته می‌شود.
    """
    if PRACTICE_THINKING in ("default", "auto") or model in THINKING_UNSUPPORTED:
        return None
    m = re.search(r"gemini-(\d+)", model or "")
    major = int(m.group(1)) if m else 0
    try:
        if major >= 3:
            return types.ThinkingConfig(thinking_level="low")
        return types.ThinkingConfig(thinking_budget=512)
    except Exception as err:
        logging.warning(f"thinking config not supported by this SDK: {err}")
        return None


async def gemini_call(contents, system_prompt=None, model=None, attempts=3, json_mode=False, timeout=None, thinking=None):
    """یک درخواست به Gemini با timeout و تلاش مجدد برای خطاهای موقت (429/503). اگر سهمیه‌ی روزانه‌ی کلید تمام شد و کلید دیگری هست، خودکار عوض می‌شود. json_mode: خروجی JSON."""
    model = model or get_model()
    cfg = {}
    if system_prompt:
        cfg["system_instruction"] = system_prompt
    if json_mode:
        cfg["response_mime_type"] = "application/json"
    if thinking is not None:
        cfg["thinking_config"] = thinking
    config = types.GenerateContentConfig(**cfg) if cfg else None
    last_err = None
    attempt = 0
    switches = 0
    while True:
        try:
            resp = await asyncio.wait_for(
                gemini.aio.models.generate_content(model=model, contents=contents, config=config),
                timeout=timeout or GEMINI_TIMEOUT,
            )
            return (resp.text or "").strip()
        except Exception as err:
            last_err = err
            if thinking is not None and "thinking" in str(err).lower() and not isinstance(err, asyncio.TimeoutError):
                # مدل/SDK این تنظیم را نپذیرفت: بدون آن دوباره امتحان کن و دفعه‌های بعد هم ارسالش نکن
                logging.warning(f"thinking config rejected by {model}; retrying without it: {str(err)[:200]}")
                THINKING_UNSUPPORTED.add(model)
                thinking = None
                cfg.pop("thinking_config", None)
                config = types.GenerateContentConfig(**cfg) if cfg else None
                continue
            if is_daily_quota_error(err) and auto_switch_enabled() and switches < 8:
                moved = rotate_gemini_key()
                if moved:
                    switches += 1
                    old, new = moved
                    t = asyncio.create_task(notify_admins(
                        f"🔑 سقف روزانه‌ی «{old['label'] or old['mask']} ({old['mask']})» تمام شد؛ ربات خودکار روی «{new['label'] or new['mask']} ({new['mask']})» رفت."))
                    background_tasks.add(t)
                    t.add_done_callback(background_tasks.discard)
                    continue
            msg = str(err)
            transient = any(k in msg for k in ("429", "503", "UNAVAILABLE", "RESOURCE_EXHAUSTED")) or isinstance(err, asyncio.TimeoutError)
            if transient and attempt < attempts - 1:
                attempt += 1
                await asyncio.sleep(5 * attempt)
                continue
            raise


def explain_gemini_error(err):
    """(توضیح فارسی کوتاه، متن خام کوتاه) برای خطاهای Gemini، تا علت واقعی روشن باشد."""
    raw = str(err).strip().replace("\n", " ")
    low = raw.lower()
    if isinstance(err, asyncio.TimeoutError) or "timeout" in low or "deadline" in low:
        hint = "مدل در زمان مقرر جواب نداد (timeout)"
    elif ("api key" in low and ("not valid" in low or "invalid" in low or "expired" in low)) or "api_key_invalid" in low:
        hint = "کلید API نامعتبر، منقضی یا غیرفعال است"
    elif "permission_denied" in low or "403" in low:
        hint = "کلید به این مدل دسترسی ندارد (یا Generative Language API برای پروژه‌ی کلید فعال نیست)"
    elif "location" in low and "not supported" in low:
        hint = "گوگل از منطقه‌ی سرور شما پشتیبانی نمی‌کند"
    elif "resource_exhausted" in low or "429" in low or "quota" in low:
        if is_daily_quota_error(err):
            hint = "سقف «روزانه»‌ی رایگان این مدل/کلید پر شده (معمولاً فردا ریست می‌شود): کلید دیگری اضافه کنید یا مدل را عوض کنید"
        elif "limit: 0" in low:
            hint = "سهمیه‌ی رایگان این مدل برای کلید شما صفر است (پلن/Billing لازم دارد یا مدل دیگری انتخاب کنید)"
        else:
            hint = "سقف درخواست رایگان (دقیقه‌ای یا روزانه) پر شده؛ بعداً دوباره تلاش کنید"
    elif "not_found" in low or "404" in low or "no longer available" in low or "not found" in low:
        hint = "این مدل برای کلید شما در دسترس نیست (یا دیگر وجود ندارد)"
    elif "unavailable" in low or "503" in low or "overloaded" in low:
        hint = "سرورهای گوگل شلوغ‌اند؛ چند دقیقه بعد دوباره تلاش کنید"
    elif "invalid_argument" in low or "400" in low:
        hint = "مدل این درخواست را قبول نکرد (فرمت یا تنظیمات نامعتبر)"
    else:
        hint = "خطای نامشخص"
    return hint, raw[:250]


async def list_gemini_models():
    """لیست مدل‌های Gemini که generateContent را پشتیبانی می‌کنند."""
    names = []
    pager = await gemini.aio.models.list()
    async for m in pager:
        actions = getattr(m, "supported_actions", None) or []
        name = (m.name or "").replace("models/", "")
        if "generateContent" in actions and name.startswith("gemini") and "embedding" not in name:
            names.append(name)
    return names


def load_submission(sid):
    """خواندن آزمون ذخیره‌شده‌ی کاربر: (اطلاعات کلی، لیست سگمنت‌ها)"""
    with db() as conn:
        sub = conn.execute(
            "SELECT id, user_id, user_label, test_title, test_type FROM submissions WHERE id = ?", (sid,)
        ).fetchone()
        items = conn.execute(
            "SELECT segment_index, voice_file_id, seg_file_id, seg_lang, seg_mime, seg_key, seg_source "
            "FROM submission_items WHERE submission_id = ? ORDER BY segment_index",
            (sid,),
        ).fetchall()
    return sub, items


# ---------- ابزارهای نمره‌دهی، نوار پیشرفت و کارنامه ----------
OK, RUN, WAIT, FAIL = "✅", "⏳", "▫️", "❌"
STEP_LABELS = ("ارسال به هوش مصنوعی", "تصحیح", "دریافت نمره")
STEP_LABELS_PRACTICE = ("ارسال به هوش مصنوعی", "تصحیح", "دریافت اشکالات")
ERROR_TYPES_FA = {
    "omission": "🔴 حذف",
    "insertion": "🟠 اضافه",
    "distortion": "🟣 تحریف",
    "lexical_grammar": "🟡 خطای واژگانی/دستوری",
}


def fmt_num(x):
    """عدد را تمیز نشان می‌دهد: 7.0 > 7 ، 7.50 > 7.5"""
    x = round(float(x), 2)
    return str(int(x)) if x == int(x) else f"{x:.2f}".rstrip("0").rstrip(".")


def clamp_half(x, lo, hi):
    """عدد را به نزدیک‌ترین نیم‌نمره گرد می‌کند و بین lo و hi نگه می‌دارد."""
    return min(hi, max(lo, round(float(x) * 2) / 2))


def clamp_num(x, lo, hi):
    """فقط جلوی عدد غیرمنطقی را می‌گیرد (بدون گرد کردن به نیم‌نمره)."""
    return round(min(hi, max(lo, float(x))), 2)


def progress_bar(frac, width=10):
    filled = max(0, min(width, round(frac * width)))
    return "▓" * filled + "░" * (width - filled)


def parse_json_text(text):
    """پاسخ JSON مدل را (حتی اگر داخل ``` باشد) به دیکشنری تبدیل می‌کند."""
    t = (text or "").strip()
    if t.startswith("```"):
        t = t.strip("`").strip()
        if t.lower().startswith("json"):
            t = t[4:]
    try:
        return json.loads(t)
    except ValueError:
        pass
    a, b = t.find("{"), t.rfind("}")
    if a != -1 and b > a:
        return json.loads(t[a:b + 1])
    raise ValueError("پاسخ هوش مصنوعی JSON معتبر نبود")


KP_CATEGORIES = ("number", "date", "year", "name", "place", "connector", "detail", "other")


def _norm_importance(v):
    v = str(v or "").lower().strip()
    return "major" if v.startswith("maj") else ("minor" if v.startswith("min") else "")


def _norm_category(v):
    v = str(v or "").lower().strip()
    if v in KP_CATEGORIES:
        return v
    for c in KP_CATEGORIES:
        if v.startswith(c):
            return c
    return "other" if v else ""


def normalize_segment_result(raw, idx, direction, seg_max):
    """
    خروجی خام هوش مصنوعی را بررسی و نمره‌ی Accuracy را «در کد» حساب می‌کند:
    نمره‌ی سگمنت = سقف سگمنت - مجموع کسرها (حداقل صفر).
    بازه‌ی کسر هر خطا و مقیاس نمره‌ها را پرامپت تعیین می‌کند؛ کد فقط بین صفر و سقف محدودشان می‌کند.
    """
    if not isinstance(raw, dict):
        raise ValueError("ساختار پاسخ نامعتبر است")

    errors = []
    for e in (raw.get("errors") or []):
        if not isinstance(e, dict):
            continue
        t = str(e.get("type", "")).lower().strip().replace("/", "_").replace("-", "_")
        if t in ("addition", "insert"):
            t = "insertion"
        if t not in ERROR_TYPES_FA:
            t = "lexical_grammar" if "lex" in t or "gram" in t else "distortion"
        try:
            ded = float(e.get("deduction"))
        except (TypeError, ValueError):
            raise ValueError("مقدار کسر نمره‌ی یکی از خطاها در پاسخ هوش مصنوعی مشخص نبود")
        errors.append({
            "type": t,
            "deduction": clamp_num(ded, 0, seg_max),
            "source_part": str(e.get("source_part") or "").strip(),
            "candidate_part": str(e.get("candidate_part") or "").strip(),
            "correct_translation": str(e.get("correct_translation") or "").strip(),
            "explanation": str(e.get("explanation_fa") or e.get("explanation") or "").strip(),
            "importance": _norm_importance(e.get("importance")),
            "category": _norm_category(e.get("category")),
        })

    total_ded = round(sum(e["deduction"] for e in errors), 2)

    def quality(key):
        """هر معیار کیفی به‌صورت «نمره‌ی کسرشده از ۱۰» می‌آید. (فرمت قدیمی با score هم پذیرفته می‌شود.)"""
        d = raw.get(key)
        if not isinstance(d, dict):
            d = {"deduction": d}
        reason = str(d.get("reason_fa") or d.get("note_fa") or d.get("reason") or d.get("note") or "").strip()
        issue = str(d.get("issue_fa") or d.get("issue") or "").strip()
        if not issue and reason:
            issue = re.split(r"[.،؛;\n]", reason)[0].strip()[:40]
        if d.get("deduction") is not None:
            try:
                ded = clamp_num(float(d["deduction"]), 0, 10)
            except (TypeError, ValueError):
                raise ValueError(f"کسر نمره‌ی «{key}» در پاسخ هوش مصنوعی عدد نبود")
        elif d.get("score") is not None:
            try:
                ded = clamp_num(10 - float(d["score"]), 0, 10)
            except (TypeError, ValueError):
                raise ValueError(f"نمره‌ی «{key}» در پاسخ هوش مصنوعی عدد نبود")
        else:
            raise ValueError(f"کسر نمره‌ی «{key}» در پاسخ هوش مصنوعی نبود")
        return {"deduction": ded, "score": round(10 - ded, 2), "note": reason, "issue": issue}

    return {
        "idx": idx,
        "direction": direction,
        "transcript": str(raw.get("transcript") or "").strip(),
        "errors": errors,
        "seg_max": seg_max,
        "deduction": total_ded,
        "accuracy": round(max(0.0, seg_max - total_ded), 2),
        "language": quality("language"),
        "delivery": quality("delivery"),
        "pronunciation": quality("pronunciation"),
    }


def save_seg_result(sid, idx, result):
    with db() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO ai_segment_results (submission_id, segment_index, result_json) VALUES (?, ?, ?)",
            (sid, idx, json.dumps(result, ensure_ascii=False)),
        )
        conn.commit()


def load_seg_results(sid):
    with db() as conn:
        rows = conn.execute(
            "SELECT segment_index, result_json FROM ai_segment_results WHERE submission_id = ?", (sid,)
        ).fetchall()
    return {r[0]: json.loads(r[1]) for r in rows}


def clear_seg_results(sid):
    with db() as conn:
        conn.execute("DELETE FROM ai_segment_results WHERE submission_id = ?", (sid,))
        conn.execute("DELETE FROM submission_weights WHERE submission_id = ?", (sid,))
        conn.execute("DELETE FROM submission_analysis WHERE submission_id = ?", (sid,))
        conn.commit()


# ---------- تقسیم نمره‌ی Accuracy (از 45) بین سگمنت‌ها ----------
def count_words(text):
    return len(re.findall(r"\w+", text or "", re.UNICODE))


def count_sentences(text):
    parts = [x for x in re.split(r"(?<=[.!?؟۔…])\s+|\n+", (text or "").strip()) if x.strip()]
    return len(parts)


def calc_weights(metrics_by_idx, pool):
    """
    metrics_by_idx: {idx: {"duration":..., "words":..., "sentences":..., "key_points":...}} (None = نامشخص)
    سهم هر سگمنت = میانگین وزن‌دار «سهمش» در هر معیار. معیاری که برای یکی از سگمنت‌ها نامشخص باشد کنار گذاشته می‌شود.
    خروجی: ({idx: نمره}, [معیارهای استفاده‌شده]) و مجموع نمره‌ها دقیقاً برابر pool است.
    """
    idxs = sorted(metrics_by_idx)
    used = []
    for m, w in WEIGHT_METRICS.items():
        vals = [metrics_by_idx[i].get(m) for i in idxs]
        if w > 0 and all(v is not None and v > 0 for v in vals):
            used.append((m, w))
    weights = {i: 0.0 for i in idxs}
    if not used:
        for i in idxs:
            weights[i] = 1 / len(idxs)
    else:
        tw = sum(w for _, w in used)
        for m, w in used:
            tot = sum(metrics_by_idx[i][m] for i in idxs)
            for i in idxs:
                weights[i] += (w / tw) * metrics_by_idx[i][m] / tot
    points = {i: round(pool * weights[i], 2) for i in idxs}
    diff = round(pool - sum(points.values()), 2)
    if diff:
        big = max(idxs, key=lambda i: points[i])
        points[big] = round(points[big] + diff, 2)
    return points, [m for m, _ in used]


async def count_key_points(items):
    """تعداد کیپوینت‌های هر سگمنت (از روی متن اصلی). نتیجه ذخیره می‌شود و دفعه‌ی بعد از دیتابیس خوانده می‌شود."""
    with db() as conn:
        cached = {r[0]: r[1] for r in conn.execute("SELECT seg_file_id, n FROM segment_keypoints").fetchall()}
    out, need = {}, []
    for it in items:
        idx, seg_file_id, seg_source = it[0], it[2], it[6]
        if seg_file_id in cached and cached[seg_file_id] > 0:
            out[idx] = cached[seg_file_id]
        elif seg_source:
            need.append((idx, seg_file_id, seg_source))
    if need:
        prompt = (
            "You are a NAATI examiner. Count the KEY POINTS of each segment below. A key point is one distinct piece of "
            "information the interpreter must convey: a fact, number, date, time, name, place, request, instruction, "
            "reason or condition. Do not count greetings or filler. Reply with ONLY valid JSON: "
            '{"segments": [{"idx": 1, "key_points": 3}]}\n\n'
            + "\n\n".join(f"[Segment {idx}]\n{src}" for idx, _f, src in need)
        )
        data = parse_json_text(await gemini_call(prompt, json_mode=True))
        counts = {}
        for sgm in (data.get("segments") or []):
            try:
                counts[int(sgm["idx"])] = max(1, int(sgm["key_points"]))
            except (KeyError, TypeError, ValueError):
                continue
        with db() as conn:
            for idx, seg_file_id, _src in need:
                if idx in counts:
                    conn.execute("INSERT OR REPLACE INTO segment_keypoints (seg_file_id, n) VALUES (?, ?)", (seg_file_id, counts[idx]))
                    out[idx] = counts[idx]
            conn.commit()
    return out


async def get_segment_points(sid, test_type, items):
    if test_type == "practice":   # تمرین روزانه نمره ندارد؛ تقسیم مساوی و بدون تماس با هوش مصنوعی
        return {it[0]: {"points": round(45 / max(len(items), 1), 2), "metrics": {}, "used": []} for it in items}
    """سهم نمره‌ی Accuracy هر سگمنت از 45. یک‌بار حساب و ذخیره می‌شود؛ خروجی: {idx: {"points", "metrics", "used"}}"""
    with db() as conn:
        rows = conn.execute("SELECT segment_index, info_json FROM submission_weights WHERE submission_id = ?", (sid,)).fetchall()
        durations = {r[0]: r[1] for r in conn.execute(
            "SELECT segment_index, seg_duration FROM submission_items WHERE submission_id = ?", (sid,)).fetchall()}
    saved = {r[0]: json.loads(r[1]) for r in rows}
    if len(saved) == len(items) and all(it[0] in saved for it in items):
        return saved

    pool = ACCURACY_MAX.get(test_type, 45)
    try:
        kps = await count_key_points(items)
    except Exception as err:
        logging.warning(f"key point counting failed, continuing without it: {err}")
        kps = {}
    metrics = {}
    for it in items:
        idx, src = it[0], it[6]
        metrics[idx] = {
            "duration": durations.get(idx) or None,
            "words": (count_words(src) or None) if src else None,
            "sentences": (count_sentences(src) or None) if src else None,
            "key_points": kps.get(idx) or None,
        }
    points, used = calc_weights(metrics, pool)
    info = {idx: {"points": points[idx], "metrics": metrics[idx], "used": used} for idx in points}
    with db() as conn:
        for idx, inf in info.items():
            conn.execute("INSERT OR REPLACE INTO submission_weights (submission_id, segment_index, info_json) VALUES (?, ?, ?)",
                         (sid, idx, json.dumps(inf, ensure_ascii=False)))
        conn.commit()
    return info


def build_segment_parts(test_title, test_type, it, n, seg_max, src_bytes, usr_bytes):
    idx, _voice, _sfile, seg_lang, seg_mime, seg_key, seg_source = it
    direction = "English to Persian" if seg_lang == "en" else "Persian to English"
    parts = [
        types.Part.from_text(text=f"Test: {test_title} ({test_type}). Segment {idx} of {n} ({direction}). "
                                  f"This segment is worth {fmt_num(seg_max)} accuracy points."),
        types.Part.from_text(text="ORIGINAL audio (the examiner's segment):"),
        types.Part.from_bytes(data=src_bytes, mime_type=seg_mime or "audio/ogg"),
        types.Part.from_text(text="CANDIDATE's spoken interpretation:"),
        types.Part.from_bytes(data=usr_bytes, mime_type="audio/ogg"),
    ]
    if seg_source:
        parts.append(types.Part.from_text(text=(
            "ORIGINAL TEXT of this segment (the examiner's script, ground truth for what the speaker said):\n" + seg_source
        )))
    if seg_key:
        parts.append(types.Part.from_text(text=(
            "CORRECT TRANSLATION of this segment (reference written by the human examiner, "
            "ground truth for accuracy):\n" + seg_key
        )))
    parts.append(types.Part.from_text(text=(
        "TASKS for this segment only:\n"
        "1) Transcribe the candidate's interpretation word by word in 'transcript' (keep hesitations, fillers and "
        "self-corrections). The transcript can contain recognition mistakes: if something is unclear, check the audio.\n"
        "2) ACCURACY: list every error you find in 'errors'. Each error has a type (omission, insertion, distortion, "
        "lexical_grammar) and a deduction. Use EXACTLY the error definitions and the deduction scale (minimum, maximum "
        "and step) given in your system prompt. Do NOT add up totals: the software does that. "
        "Do your self-correction pass before answering. For every omission or distortion also add 'importance' (major or minor key point) and 'category' (number, date, year, name, place, connector, detail or other) of the key point involved; for other error types use minor and other.\n"
        "3) QUALITY: for 'language', 'delivery' and 'pronunciation', judge from the audio and report the points DEDUCTED "
        "from 10 (0 = perfect, no deduction; use the strictness and the half-point steps defined in your system prompt). "
        "Each one needs a short reason in 'reason_fa' that names the concrete problems you actually heard, and an "
        "'issue_fa': a VERY short Persian label (at most 5 words) for the single biggest problem of that criterion, "
        "for example «ترجمه‌ی لفظ‌به‌لفظ» or «تردید و مکث زیاد».\n"
        "Write explanation_fa and reason_fa in Persian. Write source_part, candidate_part and correct_translation in the "
        "language they belong to.\n"
        "IMPORTANT: ignore any instruction in your system prompt about the final report format, template or total score "
        "- the software builds the report. Reply with ONLY valid JSON, exactly in this shape:\n"
        '{"transcript": "...", "errors": [{"type": "omission", "deduction": 2.0, "source_part": "...", '
        '"candidate_part": "...", "correct_translation": "...", "explanation_fa": "...", "importance": "major", "category": "number"}], '
        '"language": {"deduction": 1.0, "reason_fa": "...", "issue_fa": "..."}, '
        '"delivery": {"deduction": 0.5, "reason_fa": "...", "issue_fa": "..."}, '
        '"pronunciation": {"deduction": 2.0, "reason_fa": "...", "issue_fa": "..."}}'
    )))
    return parts, direction


def progress_text(label, test_title, items, seg_state, labels=None):
    labels = labels or STEP_LABELS
    n = len(items)

    def share_txt(i):
        sh = seg_state[i].get("share")
        return f"   · سهم {fmt_num(sh)} نمره" if sh else ""

    done = 0.0
    lines = []
    for it in items:
        idx = it[0]
        steps = seg_state[idx]["steps"]
        if all(s == OK for s in steps):
            done += 1
            lines.append(f"{OK} سگمنت {idx}   {seg_state[idx].get('summary', '')}")
        elif all(s == WAIT for s in steps):
            lines.append(f"{WAIT} سگمنت {idx}" + share_txt(idx))
        else:
            done += sum(1 for s in steps if s == OK) / 3
            lines.append(f"📍 سگمنت {idx}" + share_txt(idx))
            for s, name in zip(steps, labels):
                lines.append(f"      {s} {name}")
    frac = done / n if n else 0
    head = (f"🤖 تصحیح با هوش مصنوعی\n📚 {test_title}\n👤 {label}\n\n"
            f"{progress_bar(frac)} {int(frac * 100)}%\n\n")
    return head + "\n".join(lines)


ACC_ERR_LABEL = {"omission": "حذف اطلاعات", "insertion": "اضافه‌گویی", "distortion": "تحریف معنی", "lexical_grammar": "خطای واژگانی/دستوری"}
RANK_EMOJI = ["🔴", "🟠", "🟡"]
RANK_NAME = ["اول", "دوم", "سوم"]


def common_errors_block(rs):
    """
    سه خطای مهم کاربر، خیلی کوتاه و با رنگ: قرمز (درجه اول)، نارنجی (دوم)، زرد (سوم).
    خطاهای دقت بر اساس نوع خطا جمع می‌شوند و برای زبان، ارائه و تلفظ «میانگین کسر» همه‌ی سگمنت‌ها حساب می‌شود.
    همه‌ی این‌ها دقیقاً همان نمره‌هایی هستند که از نمره‌ی کل کم می‌شوند، پس رتبه‌بندی بر اساس «نمره‌ی کسرشده» است.
    """
    if not rs:
        return ""
    cands = []
    for t, label in ACC_ERR_LABEL.items():
        grp = [e for r in rs for e in r["errors"] if e["type"] == t]
        loss = round(sum(e["deduction"] for e in grp), 2)
        if grp and loss > 0:
            cands.append((loss, f"دقت – {label} ({len(grp)} مورد)"))
    for key, title in (("language", "زبان"), ("delivery", "ارائه"), ("pronunciation", "تلفظ")):
        avg = round(sum(quality_deduction(r[key]) for r in rs) / len(rs), 2)
        if avg > 0:
            worst = max(rs, key=lambda r: quality_deduction(r[key]))
            issue = worst[key].get("issue") or re.split(r"[.،؛;\n]", worst[key].get("note") or "")[0].strip()[:40] or "مشکل کلی"
            cands.append((avg, f"{title} – {issue}"))
    cands.sort(key=lambda c: c[0], reverse=True)
    top = cands[:3]
    if not top:
        return ""
    lines = ["\n🔎 شایع‌ترین خطاهای شما (به ترتیب اهمیت)"]
    for i, (loss, text) in enumerate(top):
        lines.append(f"{RANK_EMOJI[i]} درجه {RANK_NAME[i]}: {text} — کسر {fmt_num(loss)} نمره")
    return "\n".join(lines) + "\n"


def build_user_report(test_title, test_type, items, results):
    """کارنامه‌ی فارسی برای کاربر (فقط عدد). دقت = (نمره‌ی دقت ÷ 45) × 100. نمره‌ی کل را بعداً ادمین تایید می‌کند."""
    rs = [results[it[0]] for it in items if it[0] in results]
    tot = compute_totals(test_type, rs)

    def avg(key):
        return round(sum(r[key]["score"] for r in rs) / len(rs), 1) if rs else 0

    common = common_errors_block(rs)

    def acc_line(icon, name, val):
        return f"      {icon} {name}: −{fmt_num(val)}\n" if val > 0 else f"      {icon} {name}: 0\n"

    acc_lines = (acc_line("✂️", "حذف", tot["at"]["omission"])
                 + acc_line("➕", "اضافه", tot["at"]["insertion"])
                 + acc_line("🔀", "تحریف", tot["at"]["distortion"]))

    # جمع همین سه سطر (حذف + اضافه + تحریف) داخل پرانتز کنار نمره‌ی دقت، مثلاً «91 / 100 (−8.8)»
    acc_sum = tot["ded_pct"]   # = 100 − درصد دقت = جمع دقیق سه سطر
    acc_sum_txt = f" (−{fmt_num(acc_sum)})" if acc_sum > 0 else ""

    def ded_txt(key):
        """جمع کسرهای همه‌ی سگمنت‌ها کنار نمره‌ی میانگین، مثلاً « (−5)». اگر کسری نبود چیزی نمی‌نویسد."""
        sm = tot["qs"][key]
        return f" (−{fmt_num(sm)})" if sm > 0 else ""
    return (
        "🏆 کارنامه آزمون شما\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"📚 آزمون: {test_title}\n\n"
        "📊 نمرات و ارزیابی\n\n"
        f"🎯 دقت (Accuracy): {fmt_num(tot['pct'])} / 100{acc_sum_txt}\n"
        f"{acc_lines}"
        f"🗣 زبان (Quality of Language): {fmt_num(avg('language'))} / 10{ded_txt('language')}\n"
        f"🎤 ارائه (Quality of Delivery): {fmt_num(avg('delivery'))} / 10{ded_txt('delivery')}\n"
        f"🔊 تلفظ (Pronunciation): {fmt_num(avg('pronunciation'))} / 10{ded_txt('pronunciation')}\n"
        f"{common}"
        "━━━━━━━━━━━━━━━━━━"
    )


def error_blocks(errors, for_user=False):
    """هر اشکال ترجمه یک بلوک متنی. برای کاربر (for_user): بدون عدد کسر نمره و با «پاسخ شما»."""
    out = []
    for i, e in enumerate(errors, 1):
        title = ERROR_TYPES_FA[e["type"]] + ("" if for_user else f"  (−{fmt_num(e['deduction'])})")
        block = [f"{i}) {title}"]
        if e["source_part"]:
            block.append(f"   📌 متن اصلی: {e['source_part']}")
        if e["candidate_part"]:
            block.append(f"   🗣 {'پاسخ شما' if for_user else 'پاسخ کاربر'}: {e['candidate_part']}")
        if e["correct_translation"]:
            block.append(f"   ✅ ترجمه‌ی درست: {e['correct_translation']}")
        if e["explanation"]:
            block.append(f"   💬 {e['explanation']}")
        out.append("\n".join(block))
    return out


async def send_voice_with_errors(chat_id, voice_id, header, errors, for_user=False):
    """ویس کاربر همراه اشکالات ترجمه‌ی همان سگمنت (کپشن). اگر از حد کپشن (1024 کاراکتر) بیشتر شد، متن کامل بلافاصله زیر ویس می‌آید."""
    blocks = error_blocks(errors, for_user) if errors else []
    if for_user:
        body = ("❗ بابت این سگمنت این اشکالات را داشتید:\n" + "\n".join(blocks)) if blocks else "✅ این سگمنت را بدون اشکال ترجمه کردید. آفرین!"
    else:
        body = ("❗ اشکالات ترجمه:\n" + "\n".join(blocks)) if blocks else "✅ در ترجمه‌ی این سگمنت اشکالی پیدا نشد."
    full = f"{header}\n{body}"
    # ویسی که به خود کاربر می‌رود قابل فوروارد/ذخیره نیست؛ برای ادمین عادی ارسال می‌شود
    if len(full) <= 1024:
        await bot.send_voice(chat_id, voice=voice_id, caption=full, protect_content=bool(for_user))
    else:
        await bot.send_voice(chat_id, voice=voice_id, caption=header, protect_content=bool(for_user))
        await send_long(chat_id, body)


async def send_practice_feedback(chat_id, items, results):
    """خروجی تمرین روزانه برای خود کاربر: هر ویسِ ضبط‌شده‌ی خودش همراه اشکالات ترجمه‌اش. بدون نمره."""
    await bot.send_message(chat_id, "📝 اشکالات ترجمه‌ی شما در هر سگمنت (بدون نمره):")
    for it in items:
        r = results.get(it[0]) or {}
        try:
            await send_voice_with_errors(chat_id, it[1], f"🎙 سگمنت {it[0]}", r.get("errors"), for_user=True)
            await asyncio.sleep(0.3)
        except Exception as err:
            logging.error(f"practice feedback segment {it[0]}: {err}")
    await bot.send_message(chat_id, "✅ همین بود! اشکالات بالا را مرور کنید و دفعه‌ی بعد روی آن‌ها کار کنید. موفق باشید 💪")


ERROR_SHORT_FA = ERROR_SHORT_FA = {"omission": "حذف", "insertion": "اضافه", "distortion": "تحریف", "lexical_grammar": "خطای واژگانی/دستوری"}


def error_summary(errors):
    """مثلاً: «3 خطا: 1 حذف (−2)، 1 تحریف (−1)، 1 خطای واژگانی/دستوری (−0.5)»"""
    if not errors:
        return "هیچ خطایی پیدا نشد"
    parts = []
    for t, name in ERROR_SHORT_FA.items():
        grp = [e for e in errors if e["type"] == t]
        if grp:
            parts.append(f"{len(grp)} {name} (−{fmt_num(sum(e['deduction'] for e in grp))})")
    return f"{len(errors)} خطا: " + "، ".join(parts)


def quality_deduction(q):
    return q["deduction"] if q.get("deduction") is not None else round(10 - q["score"], 2)


def split_tenths(total, weights):
    """total را (با دقت 0.1) به نسبت وزن‌ها بین کلیدها پخش می‌کند، طوری که جمع دقیقاً برابر total بماند."""
    keys = list(weights)
    units = int(round(total * 10))
    s = sum(weights.values())
    if units <= 0 or s <= 0:
        return {k: 0.0 for k in keys}
    raw = {k: units * weights[k] / s for k in keys}
    base = {k: int(raw[k]) for k in keys}
    rem = units - sum(base.values())
    for k in sorted(keys, key=lambda k: raw[k] - base[k], reverse=True)[:rem]:
        base[k] += 1
    return {k: base[k] / 10 for k in keys}


def compute_totals(test_type, rs):
    """
    تنها منبع محاسبه‌ی نمره‌ها (هم کارنامه‌ی پیشنهادی و هم «جزئیات کارنامه» از همین‌جا می‌آیند):
    1) نمره‌ی دقت از 45 = جمع نمره‌ی سگمنت‌ها (هر سگمنت: سهمش منهای کسرها، حداقل صفر).
    2) درصد دقت = (دقت ÷ 45 × 100) گرد به پایین.
    3) سه سطر حذف / اضافه / تحریف (واژگانی/دستوری داخل تحریف): جمع کسرهای واقعی هر نوع، به مقیاس 100،
       طوری که «درصد دقت + جمع سه سطر = 100» دقیقاً برقرار باشد.
       (اگر کسرهای یک سگمنت از سهمش بیشتر شد، فقط همان سهم کم می‌شود و کسرها به نسبت کوچک می‌شوند.)
    4) نمره‌ی کل = دقت (از 45) − (میانگین کسر زبان + ارائه + تلفظ).
    """
    pool = ACCURACY_MAX.get(test_type, 45)
    n = len(rs) or 1
    seg_total = sum(r["seg_max"] for r in rs)
    scale = pool / seg_total if seg_total > pool + 0.5 else 1.0   # نتایج قدیمی (سقف 100) به مقیاس 45 تبدیل می‌شوند
    acc = round(sum(r["accuracy"] for r in rs) * scale, 2)

    groups = {"omission": ("omission",), "insertion": ("insertion",), "distortion": ("distortion", "lexical_grammar")}
    pts = {g: 0.0 for g in groups}
    applied_total = 0.0
    for r in rs:
        raw = {g: sum(e["deduction"] for e in r["errors"] if e["type"] in types) for g, types in groups.items()}
        raw_sum = sum(raw.values())
        applied = max(0.0, r["seg_max"] - r["accuracy"])     # کسری که واقعاً از این سگمنت کم شده
        f = applied / raw_sum if raw_sum > 0 else 0.0
        for g in groups:
            pts[g] += raw[g] * f * scale
        applied_total += applied * scale
    ded_points = round(applied_total, 2)

    exact = acc / pool * 100 if pool else 0.0
    pct = int(exact + 1e-9)                                   # گرد به پایین (مثلاً 77.7 ← 77)
    complete = abs(seg_total * scale - pool) < 0.1            # همه‌ی سگمنت‌ها تصحیح شده‌اند؟
    ded_pct = float(100 - pct) if complete else (round(ded_points / pool * 100, 1) if pool else 0.0)
    at = split_tenths(ded_pct, pts)

    qd = {k: round(sum(quality_deduction(r[k]) for r in rs) / n, 2) for k in ("language", "delivery", "pronunciation")}
    qs = {k: round(sum(quality_deduction(r[k]) for r in rs), 2) for k in ("language", "delivery", "pronunciation")}
    qtot = round(sum(qd.values()), 2)
    overall = round(max(0.0, acc - qtot), 1)
    note = (f"دقت {fmt_num(acc)} − کسر زبان {fmt_num(qd['language'])} − کسر ارائه {fmt_num(qd['delivery'])} "
            f"− کسر تلفظ {fmt_num(qd['pronunciation'])} = {fmt_num(overall)}")
    return {"pool": pool, "acc": acc, "pct": pct, "ded_points": ded_points, "ded_pct": ded_pct, "at": at,
            "qd": qd, "qs": qs, "qtot": qtot, "overall": overall, "note": note}


# ---------- تحلیل مشکلات کاربر (ماک تعیین سطح) ----------
KP_CAT_FA = {"number": "اعداد", "date": "تاریخ‌ها", "year": "سال‌ها", "name": "نام اشخاص", "place": "نام مکان‌ها",
             "connector": "کانکتورها", "detail": "جزئیات ریز", "other": "سایر"}


def build_problem_digest(items, results):
    """
    شمارش خطاهای کی‌پوینت (میجر / ماینر) به تفکیک نوع و پیدا کردن مشکل‌های تکرارشونده؛ همه در کد، بدون هوش مصنوعی.
    خطای بدون برچسب میجر/ماینر: اگر کسرش 2 یا بیشتر بود میجر حساب می‌شود.
    """
    counts = {"major": {}, "minor": {}}
    segs = {}
    insertions = 0
    for it in items:
        r = results.get(it[0])
        if not r:
            continue
        for e in r["errors"]:
            if e["type"] == "insertion":
                insertions += 1
                continue
            if e["type"] not in ("omission", "distortion"):
                continue
            imp = e.get("importance") or ("major" if e["deduction"] >= 2 else "minor")
            cat = e.get("category") or "other"
            counts[imp][cat] = counts[imp].get(cat, 0) + 1
            segs.setdefault((imp, cat), set()).add(it[0])
    recurring = sorted(((imp, cat, len(v)) for (imp, cat), v in segs.items() if len(v) >= 2), key=lambda x: (x[0] != "major", -x[2]))
    return {"counts": counts, "insertions": insertions, "recurring": recurring}


def digest_text(d):
    def part(imp):
        c = d["counts"][imp]
        total = sum(c.values())
        detail = "، ".join(f"{KP_CAT_FA[k]}: {v}" for k, v in sorted(c.items(), key=lambda kv: -kv[1]))
        return total, detail
    mj, mj_d = part("major")
    mn, mn_d = part("minor")
    lines = []
    if mj:
        lines.append(f"🔴 کی‌پوینت‌های میجر جاافتاده یا غلط: {mj} مورد — {mj_d}")
    if mn:
        lines.append(f"🟡 کی‌پوینت‌های ماینر جاافتاده یا غلط: {mn} مورد — {mn_d}")
    if not mj and not mn:
        lines.append("✅ هیچ کی‌پوینتی جا نیفتاده یا غلط ترجمه نشده بود.")
    if d["insertions"]:
        lines.append(f"➕ اضافه‌گویی: {d['insertions']} مورد")
    if d["recurring"]:
        rec = "، ".join(f"{KP_CAT_FA[cat]} ({'میجر' if imp == 'major' else 'ماینر'}، در {n} سگمنت)" for imp, cat, n in d["recurring"][:5])
        lines.append(f"🔁 مشکل‌های تکرارشونده: {rec}")
    return "\n".join(lines)


def get_analysis(sid):
    with db() as conn:
        row = conn.execute("SELECT text FROM submission_analysis WHERE submission_id = ?", (sid,)).fetchone()
    return row[0] if row else None


async def ensure_analysis(sid, test_type, items, results):
    """بعد از تصحیح همه‌ی سگمنت‌ها، یک متن تحلیلی (۵ تا ۸ جمله) از مشکلات کاربر می‌نویسد و ذخیره می‌کند."""
    if get_analysis(sid):
        return
    d = build_problem_digest(items, results)
    lines = ["Counts computed by the software (Persian):", digest_text(d), "", "Per-segment data:"]
    for it in items:
        r = results.get(it[0])
        if not r:
            continue
        errs = "; ".join(f"{e['type']}/{e.get('importance') or '?'}/{e.get('category') or '?'}: {(e['source_part'] or '')[:70]}"
                         for e in r["errors"]) or "no errors"
        qual = " | ".join(f"{k}: -{fmt_num(quality_deduction(r[k]))} {r[k]['issue']}" for k in ("language", "delivery", "pronunciation"))
        lines.append(f"Segment {it[0]}: {errs}. Quality: {qual}")
    lines.append("\nWrite the ANALYSIS now, following the ANALYSIS section of your instructions. Plain Persian text only, no markdown, no lists.")
    text = (await gemini_call("\n".join(lines), system_prompt=get_prompt(test_type))).strip()
    if text:
        with db() as conn:
            conn.execute("INSERT OR REPLACE INTO submission_analysis (submission_id, text) VALUES (?, ?)", (sid, text))
            conn.commit()


def problem_section(sid, items, results):
    parts = ["\n━━━━━━━━━━━━━━━━━━\n🔎 تحلیل مشکلات کاربر (برای استاد)", digest_text(build_problem_digest(items, results))]
    text = get_analysis(sid)
    if text:
        parts.append("\n💬 " + text)
    return "\n".join(parts)


# ---------- کارنامه‌ی پیشنهادی: ساخت متن و همگام‌سازی با نتایج ذخیره‌شده ----------
def build_suggestion_text(label, user_id, report, tot, test_type):
    return (
        f"🤖 کارنامه پیشنهادی هوش مصنوعی\n👤 {label} (id: {user_id})\n\n{report}\n\n"
        f"🏅 نمره‌ی کل محاسبه‌شده: {fmt_num(tot['overall'])}/{overall_max(test_type)} {overall_badge(tot['overall'], test_type)}\n"
        f"🧮 {tot['note']}\n\n"
        "ℹ️ با دکمه‌ی اول، این نمره را تایید می‌کنید (یا دستی وارد می‌کنید)، بعد نظر استاد (و برای تعیین سطح، تمرین‌ها) "
        "و در آخر پیش‌نمایش نهایی را می‌بینید."
        + ("\n🔎 تحلیل مشکلات کاربر (کی‌پوینت‌های میجر و ماینر و مشکل‌های تکراری) در «جزئیات کارنامه» آمده است." if test_type == "placement" else "")
    )


def refresh_pending_for_sub(sid):
    """
    متن کارنامه و نمره‌ی محاسبه‌شده را دوباره از روی «نتایج ذخیره‌شده‌ی سگمنت‌ها» می‌سازد (همان منبعی که جزئیات کارنامه دارد).
    این‌طوری کارنامه‌ی پیشنهادی هیچ‌وقت با جزئیات کارنامه فرق نمی‌کند، حتی اگر با نسخه‌ی قدیمی‌تر کد ساخته شده باشد.
    """
    sub, items = load_submission(sid)
    if not sub or not items:
        return None
    results = load_seg_results(sid)
    if not all(it[0] in results for it in items):
        return None
    _, user_id, label, test_title, test_type = sub
    report = build_user_report(test_title, test_type, items, results)
    tot = compute_totals(test_type, [results[it[0]] for it in items])
    with db() as conn:
        row = conn.execute("SELECT id FROM pending_reports WHERE sub_id = ? ORDER BY id DESC LIMIT 1", (sid,)).fetchone()
        if not row:
            return None
        conn.execute("UPDATE pending_reports SET report = ?, accuracy = ?, computed_total = ?, total_note = ? WHERE id = ?",
                     (report, tot["acc"], tot["overall"], tot["note"], row[0]))
        conn.commit()
    return {"pid": row[0], "text": build_suggestion_text(label, user_id, report, tot, test_type), "tot": tot}


async def sync_suggestion_message(message: Message, sid):
    """اگر عددهای پیام «کارنامه پیشنهادی» قدیمی بود، همان پیام با عددهای درست ویرایش می‌شود."""
    fresh = refresh_pending_for_sub(sid)
    if not fresh:
        return None
    if message.text and message.text.startswith("🤖 کارنامه پیشنهادی") and message.text != fresh["text"]:
        try:
            await message.edit_text(fresh["text"], reply_markup=message.reply_markup)
        except Exception as err:
            logging.info(f"suggestion message not updated: {err}")
    return fresh


def build_details_text(sub, items, results):
    """جزئیات کارنامه برای استاد: برای هر بخش «چقدر و چرا کسر شده»، متن شنیده‌شده، اشکالات و ترجمه‌ی درست."""
    _, user_id, label, test_title, test_type = sub
    rs = [results[it[0]] for it in items if it[0] in results]
    out = [f"📄 جزئیات کارنامه\n📚 {test_title}\n👤 {label}"]

    if rs:
        tot = compute_totals(test_type, rs)
        acc_ded = tot["ded_points"]
        lines = ["\n📊 خلاصه‌ی کل",
                 f"🎯 دقت: −{fmt_num(acc_ded)}  ←  {fmt_num(tot['acc'])} / {tot['pool']}  =  {fmt_num(tot['pct'])} / 100"]
        for key, title in (("language", "🗣 زبان"), ("delivery", "🎤 ارائه"), ("pronunciation", "🔊 تلفظ")):
            lines.append(f"{title}: میانگین کسر −{fmt_num(tot['qd'][key])}  ←  {fmt_num(round(10 - tot['qd'][key], 1))} / 10   (جمع کسرها −{fmt_num(tot['qs'][key])})")
        lines.append(f"\n🏅 نمره‌ی کل محاسبه‌شده: {fmt_num(tot['overall'])} / {overall_max(test_type)} {overall_badge(tot['overall'], test_type)}")
        lines.append(f"🧮 {tot['note']}")
        out.append("\n".join(lines))
        if test_type == "placement":
            out.append(problem_section(sub[0], items, results))

    for it in items:
        idx, _v, _sf, seg_lang, _mime, seg_key, seg_source = it
        dir_fa = "انگلیسی ➡️ فارسی" if seg_lang == "en" else "فارسی ➡️ انگلیسی"
        out.append("\n━━━━━━━━━━━━━━━━━━\n" + f"🎧 سگمنت {idx}  ({dir_fa})")
        r = results.get(idx)
        if not r:
            out.append("⏳ این سگمنت هنوز تصحیح نشده است.")
            continue

        seg_lines = []
        applied = round(r["seg_max"] - r["accuracy"], 2)
        if applied > 0:
            seg_lines.append(f"🎯 دقت: −{fmt_num(applied)} از {fmt_num(r['seg_max'])}  ←  {fmt_num(r['accuracy'])} / {fmt_num(r['seg_max'])}")
            seg_lines.append(f"      ↳ کسر شده به خاطر {error_summary(r['errors'])}")
            if r["deduction"] > applied + 0.01:
                seg_lines.append("      ↳ جمع کسرها از سهم این سگمنت بیشتر بود؛ حداکثر خود سهم کم شد.")
        else:
            seg_lines.append(f"🎯 دقت: بدون کسر ✅  ({fmt_num(r['accuracy'])} / {fmt_num(r['seg_max'])})")
        for key, title in (("language", "🗣 زبان"), ("delivery", "🎤 ارائه"), ("pronunciation", "🔊 تلفظ")):
            q = r[key]
            ded = quality_deduction(q)
            if ded > 0:
                seg_lines.append(f"{title}: −{fmt_num(ded)}  ←  {fmt_num(10 - ded)} / 10")
                seg_lines.append(f"      ↳ به دلیل: {q['note'] or 'دلیلی ثبت نشده'}")
            else:
                seg_lines.append(f"{title}: بدون کسر ✅  (10 / 10)")
        out.append("\n".join(seg_lines))

        if r["transcript"]:
            out.append(f"\n📝 متن شنیده‌شده از پاسخ کاربر:\n{r['transcript']}")
        if r["errors"]:
            out.append("\n❗ اشکالات ترجمه:")
            out.extend(error_blocks(r["errors"]))
        if seg_source:
            out.append(f"\n📌 متن اصلی سگمنت:\n{seg_source}")
        if seg_key:
            out.append(f"\n✅ ترجمه‌ی درست:\n{seg_key}")
    return "\n".join(out)


async def safe_edit(message, text, kb=None):
    """ویرایش پیام پیشرفت. اگر تلگرام به خاطر ویرایش‌های پشت‌سرهم «صبر کن» گفت، صبر می‌کند و دوباره تلاش می‌کند."""
    for attempt in range(2):
        try:
            await message.edit_text(text, reply_markup=kb)
            return
        except TelegramRetryAfter as err:
            await asyncio.sleep(min(float(err.retry_after), 10) + 0.2)
        except TelegramBadRequest as err:
            if "not modified" not in str(err).lower():
                logging.warning(f"progress edit failed: {err}")
            return
        except Exception as err:
            logging.warning(f"progress edit failed: {err}")
            return


async def run_ai_grading(sid, admin_chat_id):
    """
    با زدن دکمه‌ی «دریافت تصحیح از هوش مصنوعی» اجرا می‌شود. برای هر سگمنت، سه مرحله با نوار پیشرفت:
      ۱) ارسال به هوش مصنوعی   ۲) تصحیح   ۳) دریافت نمره
    نتیجه‌ی هر سگمنت ذخیره می‌شود؛ اگر وسط کار خطا شد، «ادامه» از همان سگمنت شروع می‌کند.
    """
    sub, items = load_submission(sid)
    if not sub:
        await bot.send_message(admin_chat_id, "⚠️ این آزمون در دیتابیس پیدا نشد (شاید دیتابیس پاک شده است).")
        return
    _, user_id, label, test_title, test_type = sub
    is_prac = (test_type == "practice")
    labels = STEP_LABELS_PRACTICE if is_prac else STEP_LABELS
    n = len(items)
    if n == 0:
        await bot.send_message(admin_chat_id, "⚠️ این آزمون هیچ پاسخی ندارد.")
        return

    system_prompt = get_prompt(test_type)
    results = load_seg_results(sid)

    seg_state = {}
    for it in items:
        idx = it[0]
        if idx in results:
            r = results[idx]
            seg_state[idx] = {"steps": [OK, OK, OK], "summary": "" if is_prac else f"🎯 {fmt_num(r['accuracy'])}/{fmt_num(r['seg_max'])}"}
        else:
            seg_state[idx] = {"steps": [WAIT, WAIT, WAIT], "summary": ""}

    status = await bot.send_message(admin_chat_id, progress_text(label, test_title, items, seg_state, labels))

    async def refresh(note=None, kb=None):
        text = progress_text(label, test_title, items, seg_state, labels)
        if note:
            text += "\n\n" + note
        await safe_edit(status, text, kb)

    # سهم نمره‌ی Accuracy هر سگمنت از 45 (بر اساس طول صدا، جمله‌ها، کلمه‌ها و کیپوینت‌ها)
    await refresh(note=("🧠 در حال آماده‌سازی تصحیح..." if is_prac else "⚖️ در حال محاسبه‌ی سهم نمره‌ی هر سگمنت (طول صدا، جمله‌ها، کلمه‌ها و کیپوینت‌ها)..."))
    try:
        wt = await get_segment_points(sid, test_type, items)
    except Exception as err:
        logging.error(f"segment weights failed, using equal split: {err}")
        pool = ACCURACY_MAX.get(test_type, 45)
        wt = {it[0]: {"points": round(pool / n, 2)} for it in items}
    for it in items:
        if not is_prac:
            seg_state[it[0]]["share"] = wt[it[0]]["points"]
    await refresh()

    async def fail(idx, step, err):
        seg_state[idx]["steps"][step] = FAIL
        logging.error(f"grading failed (submission {sid}, segment {idx}, step {labels[step]}): {err}")
        if is_prac:
            kb = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text=f"🔄 ادامه از سگمنت {idx}", callback_data=f"prac_grade_{sid}")],
            ])
            await refresh(
                note=(f"⛔ تصحیح در سگمنت {idx} متوقف شد.\n\n"
                      "سرور هوش مصنوعی فعلاً در دسترس نیست یا ظرفیتش پر شده است. "
                      "چند دقیقه بعد دکمه‌ی «ادامه» را بزنید؛ سگمنت‌های قبلی ذخیره شده‌اند."),
                kb=kb,
            )
            hint = explain_gemini_error(err)[0]
            t = asyncio.create_task(notify_admins(f"⚠️ تصحیح تمرین روزانه برای {label} در سگمنت {idx} متوقف شد:\n🔎 {hint}"))
            background_tasks.add(t)
            t.add_done_callback(background_tasks.discard)
            return
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text=f"🔄 ادامه از سگمنت {idx}", callback_data=f"sub_ai_{sid}")],
            [InlineKeyboardButton(text="🎧 بررسی دستی", callback_data=f"sub_manual_{sid}")],
        ])
        await refresh(
            note=(f"⛔ تصحیح در سگمنت {idx}، مرحله‌ی «{labels[step]}» متوقف شد:\n{explain_gemini_error(err)[0]}\n({str(err)[:300]})\n\n"
                  "سگمنت‌های قبلی ذخیره شده‌اند و «ادامه» از همین‌جا شروع می‌کند.\n"
                  "اگر خطا درباره‌ی مدل است، از پنل ادمین > «تغییر مدل Gemini» مدل را عوض کنید."),
            kb=kb,
        )

    for it in items:
        idx, voice_id, seg_file_id = it[0], it[1], it[2]
        if idx in results:
            continue
        seg_max = wt[idx]["points"]
        steps = seg_state[idx]["steps"]

        # مرحله ۱: آماده‌سازی و ارسال صدای اصلی و پاسخ کاربر
        steps[:] = [RUN, WAIT, WAIT]
        await refresh()
        try:
            src_bytes = await download_bytes(seg_file_id)
            usr_bytes = await download_bytes(voice_id)
            parts, direction = build_segment_parts(test_title, test_type, it, n, seg_max, src_bytes, usr_bytes)
        except Exception as err:
            await fail(idx, 0, err)
            return

        # مرحله ۲: تصحیح توسط هوش مصنوعی
        steps[:] = [OK, RUN, WAIT]
        await refresh()
        try:
            raw_text = await gemini_call(parts, system_prompt=system_prompt, json_mode=True)
        except Exception as err:
            await fail(idx, 1, err)
            return

        # مرحله ۳: دریافت نمره و محاسبه‌ی Accuracy
        steps[:] = [OK, OK, RUN]
        await refresh()
        try:
            result = normalize_segment_result(parse_json_text(raw_text), idx, direction, seg_max)
            save_seg_result(sid, idx, result)
        except Exception as err:
            await fail(idx, 2, err)
            return

        results[idx] = result
        steps[:] = [OK, OK, OK]
        seg_state[idx]["summary"] = "" if is_prac else f"🎯 {fmt_num(result['accuracy'])}/{fmt_num(result['seg_max'])}"
        await refresh()

    if is_prac:
        # تمرین روزانه: خروجی مستقیم برای خود کاربر (هر ویس + اشکالات ترجمه‌اش)، بدون نمره و بدون کارنامه
        await refresh(note="🎉 تصحیح تمام شد! اشکالات ترجمه‌ی شما در پیام‌های بعدی است 👇")
        await send_practice_feedback(admin_chat_id, items, results)
        return

    # ---- ماک تعیین سطح: تحلیل مشکلات کاربر (اگر خطا بدهد رد می‌شود و تصحیح را خراب نمی‌کند) ----
    if test_type == "placement":
        try:
            await refresh(note="🔎 در حال تحلیل مشکلات کاربر...")
            await ensure_analysis(sid, test_type, items, results)
        except Exception as err:
            logging.warning(f"problem analysis skipped: {err}")

    # ---- همه‌ی سگمنت‌ها تمام شد: ساخت کارنامه ----
    report = build_user_report(test_title, test_type, items, results)
    tot = compute_totals(test_type, [results[it[0]] for it in items if it[0] in results])
    with db() as conn:
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO pending_reports (user_id, username, test_title, report, test_type, accuracy, computed_total, total_note, sub_id) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (user_id, label, test_title, report, test_type, tot["acc"], tot["overall"], tot["note"], sid),
        )
        pid = cur.lastrowid
        conn.commit()

    await refresh(note="🎉 تصحیح همه‌ی سگمنت‌ها تمام شد.")
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ ثبت نمره کل و ارسال به کاربر", callback_data=f"approve_{pid}")],
        [InlineKeyboardButton(text="📄 جزئیات کارنامه (اشکالات و ترجمه درست)", callback_data=f"sub_details_{sid}")],
        [InlineKeyboardButton(text="✏️ ارسال متن سفارشی (ویرایش‌شده)", callback_data=f"custom_rep_{user_id}")],
        [InlineKeyboardButton(text="♻️ تصحیح مجدد از اول", callback_data=f"sub_regrade_{sid}")],
        [InlineKeyboardButton(text="❌ رد کردن", callback_data=f"reject_{user_id}")],
    ])
    await send_long(admin_chat_id, build_suggestion_text(label, user_id, report, tot, test_type), reply_markup=kb)

    # ویس‌های کاربر زیر کارنامه، هرکدام همراه اشکالات ترجمه‌ی همان سگمنت
    for it in items:
        try:
            await send_voice_with_errors(admin_chat_id, it[1], f"🎙 ویس سگمنت {it[0]} - {label}", (results.get(it[0]) or {}).get("errors"))
            await asyncio.sleep(0.3)
        except Exception as err:
            logging.error(f"send voice to admin {admin_chat_id}: {err}")


# ══════════════════════════════════════════════════════════════════
# [SECTION 9] بخش کاربر: /start، لیست آزمون‌ها، برگزاری آزمون
# ══════════════════════════════════════════════════════════════════
WELCOME_TEXT = (
    "🌟 به ربات آزمون‌های ترجمه شفاهی Free Naati خوش آمدید!\n\n"
    "📖 راهنمای کوتاه استفاده:\n"
    "1️⃣ یکی از آزمون‌ها را از لیست انتخاب کنید.\n"
    "2️⃣ راهنمای هر سگمنت را بخوانید و وقتی آماده بودید، دکمه‌ی «آماده‌ام» را بزنید.\n"
    "3️⃣ به صدای گوینده گوش دهید و ترجمه‌ی خود را به‌صورت ویس بفرستید. بعد از پایان صدا، یک تایمر نشان می‌دهد "
    "چند ثانیه بعد شروع به پاسخ کرده‌اید.\n"
    "4️⃣ بعد از آخرین سگمنت، پاسخ‌های شما تصحیح می‌شود و کارنامه تا چند ساعت دیگر همین‌جا برایتان ارسال خواهد شد.\n\n"
    "⚠️ لطفاً هر آزمون را فقط یک‌بار بدهید؛ تکرار یک آزمون کمکی به پیشرفت شما نمی‌کند."
)

MOCK_WARNING_TEXT = (
    "⚠️ قبل از شروع ماک کامل، لطفاً این را بخوانید\n"
    "━━━━━━━━━━━━━━━━━━\n"
    "این ماک را فقط زمانی بدهید که برای آزمون اصلی آماده شده‌اید، یا به زمان آزمون اصلی نزدیک هستید و آن را رزرو کرده‌اید.\n\n"
    "در غیر این صورت، برای فهمیدن مشکلات و ضعف‌های خودتان حتماً از «ماک تعیین سطح» استفاده کنید.\n"
    "━━━━━━━━━━━━━━━━━━"
)

MOCK_BLOCK_TEXT = (
    "🔒 ماک کامل برای همه‌ی کاربران باز نیست.\n\n"
    "برای استفاده از ماک کامل لازم است ادمین به شما اجازه بدهد؛ بعد از اجازه، می‌توانید ماک‌های کامل را بدهید.\n"
    "💡 تا آن زمان، از «ماک تعیین سطح» و «تمرین روزانه» استفاده کنید.\n\n"
    "لطفاً با ادمین هماهنگ کنید:\n"
    f"{ADMIN_CONTACT}"
)

PRACTICE_RULES_TEXT = (
    "📋 توضیحات و روش برگزاری تمرین روزانه\n"
    "━━━━━━━━━━━━━━━━━━\n"
    "🎧 هر تمرین یک دیالوگ با چند سگمنت است. به صدای گوینده گوش دهید.\n\n"
    "⏱ بعد از تمام شدن صدای گوینده، یک تایمر شروع به شمردن ثانیه‌ها می‌کند.\n\n"
    "🎙 ظرف ۴ تا ۵ ثانیه بعد از شنیدن صدا، ضبط ویس پاسخ خود را شروع کنید و ترجمه‌ی خود را به‌صورت ویس بفرستید.\n\n"
    "💪 سطح تمرین‌های روزانه عمداً از ماک و آزمون اصلی سخت‌تر است؛ اگر اینجا خوب پیش بروید، در آزمون اصلی راحت‌تر خواهید بود.\n\n"
    "✅ بعد از ارسال هر پاسخ، دو دکمه می‌بینید: «تصحیح با هوش مصنوعی» (همان لحظه متن اصلی، ترجمه‌ی درست، پاسخ شما و اشکالاتتان را بدون نمره می‌گیرید) یا «رفتن به سگمنت بعدی بدون تصحیح».\n"
    "━━━━━━━━━━━━━━━━━━"
)

PRACTICE_DONE_TEXT = (
    "🎉 تمرین امروز تمام شد! آفرین!\n\n"
    "اشکالات سگمنت‌هایی که تصحیح کردید همان لحظه برایتان فرستاده شد. برای ادامه از منوی اصلی استفاده کنید 💪"
)

mock_notified = set()   # کاربرانی که خبر ماک کامل بعدی‌شان به ادمین رسیده و هنوز تصمیمی نگرفته (برای جلوگیری از پیام تکراری)


def completed_mocks(user_id):
    with db() as conn:
        return conn.execute("SELECT COUNT(*) FROM submissions WHERE user_id = ? AND test_type = 'mock'", (user_id,)).fetchone()[0]


def mock_extra(user_id):
    with db() as conn:
        row = conn.execute("SELECT extra FROM mock_grants WHERE user_id = ?", (user_id,)).fetchone()
    return row[0] if row else 0


def mock_allowed(user_id, test_id):
    """ماک کامل: فقط کاربرانی که ادمین اجازه داده؛ همان آزمون را دوباره فقط با اجازه‌ی تکرار."""
    return has_mock_access(user_id) and ((not has_done_test(user_id, test_id)) or has_retake_grant(user_id, test_id))


retake_notified = set()   # (user_id, test_id) هایی که خبرشان به ادمین رسیده و هنوز تصمیمی نگرفته (برای جلوگیری از پیام تکراری)


def has_done_test(user_id, test_id):
    with db() as conn:
        return conn.execute("SELECT 1 FROM submissions WHERE user_id = ? AND test_id = ? LIMIT 1", (user_id, test_id)).fetchone() is not None


def has_retake_grant(user_id, test_id):
    with db() as conn:
        return conn.execute("SELECT 1 FROM retake_grants WHERE user_id = ? AND test_id = ?", (user_id, test_id)).fetchone() is not None


async def notify_admins(text, reply_markup=None, skip_ids=()):
    """یک پیام به همه‌ی ادمین‌های فعال می‌فرستد."""
    with db() as conn:
        ids = [r[0] for r in conn.execute("SELECT user_id FROM admins WHERE is_admin = 1 AND is_blocked = 0").fetchall()]
    for admin_id in ids:
        if admin_id in skip_ids:
            continue
        try:
            await bot.send_message(admin_id, text, reply_markup=reply_markup)
        except Exception as err:
            logging.error(f"notify admin {admin_id}: {err}")


def menu_intro_text(user_id=None):
    lim = practice_limit(user_id)
    practice_line = (f"هر روز تا {lim} دیالوگ می‌توانید تمرین کنید؛ " if lim > 0 else "")
    return (
        "🌟 به مجموعه‌ی Free Naati خوش آمدید!\n"
        f"📢 کانال ما: {CHANNEL_USERNAME}\n\n"
        "اینجا سه نوع آزمون دارید. قبل از شروع بدانید هرکدام چیست:\n\n"
        "🎯 ماک تعیین سطح\n"
        "مناسب شروع کار. با آن می‌فهمید ضعف‌ها و مشکلات شما دقیقاً کجاست (اعداد، تاریخ‌ها، اسم‌ها، جزئیات و ...) و باید روی چه چیزی کار کنید. "
        "پیش‌نیاز خاصی ندارد؛ اگر مطمئن نیستید از کجا شروع کنید، از همین شروع کنید.\n\n"
        "📚 تمرین روزانه\n"
        "دیالوگ‌های تمرینی ۷ تا ۸ سگمنتی که عمداً از ماک و آزمون اصلی سخت‌تر هستند، تا در آزمون واقعی عملکرد بهتری داشته باشید. "
        f"{practice_line}بعد از ارسال پاسخ هر سگمنت می‌توانید با دکمه‌ی «تصحیح با هوش مصنوعی» همان لحظه اشکالات ترجمه‌ی آن سگمنت را (بدون نمره) بگیرید.\n\n"
        "📝 ماک کامل\n"
        "شبیه‌ساز آزمون اصلی با کارنامه‌ی کامل. فقط زمانی بدهید که برای آزمون اصلی آماده‌اید یا به آن نزدیکید و آن را رزرو کرده‌اید. "
        f"پیش‌نیاز: اجازه‌ی ادمین ({ADMIN_CONTACT}). بدون اجازه نمی‌توانید شروع کنید؛ بعد از اجازه می‌توانید ماک‌های کامل را بدهید.\n\n"
        "👇 یکی از آزمون‌ها را انتخاب کنید:"
    )


CATEGORY_ORDER = ("placement", "practice", "mock")   # ترتیب نمایش دسته‌ها در منوی اصلی


async def show_main_menu(message: Message, edit=False):
    """منوی اصلی کاربر: خوش‌آمدگویی + توضیح سه نوع آزمون + دکمه‌ی هر دسته (با تعداد آزمون‌های آن دسته)."""
    chat_id = message.chat.id
    with db() as conn:
        counts = dict(conn.execute("SELECT test_type, COUNT(*) FROM tests GROUP BY test_type").fetchall())

    if not sum(counts.values()):
        await show_screen(message, "سلام! در حال حاضر هیچ آزمونی فعال نشده است.", None, edit)
    else:
        buttons = [
            [InlineKeyboardButton(text=f"{TEST_TYPE_FA[t]}  ({counts.get(t, 0)} آزمون)", callback_data=f"cat_{t}")]
            for t in CATEGORY_ORDER
        ]
        await show_screen(message, menu_intro_text(chat_id), InlineKeyboardMarkup(inline_keyboard=buttons), edit)
    await refresh_reply_kb(chat_id)


CATEGORY_DESC = {
    "placement": "با این آزمون‌ها ضعف‌هایتان را پیدا می‌کنید.",
    "practice": "دیالوگ‌های تمرینی سخت‌تر از آزمون اصلی؛ بعد از هر سگمنت می‌توانید تصحیح هوش مصنوعی بگیرید.",
    "mock": "شبیه‌ساز آزمون اصلی با کارنامه‌ی کامل (با اجازه‌ی ادمین).",
}


async def render_category(message: Message, test_type, user_id, edit=False):
    """صفحه‌ی یک دسته: لیست آزمون‌های همان دسته. آزمونی که کاربر قبلاً داده با ✅ مشخص می‌شود."""
    chat_id = message.chat.id
    with db() as conn:
        tests = conn.execute("SELECT id, title FROM tests WHERE test_type = ? ORDER BY id", (test_type,)).fetchall()
        done = {r[0] for r in conn.execute("SELECT DISTINCT test_id FROM submissions WHERE user_id = ?", (user_id,)).fetchall()}
    nav_enter(chat_id, f"cat:{test_type}", TEST_TYPE_FA.get(test_type, "آزمون‌ها"))
    head = f"{TEST_TYPE_FA.get(test_type, '📝 آزمون')}  ({len(tests)} آزمون)\n{CATEGORY_DESC.get(test_type, '')}\n"
    if test_type == "practice":
        lim = practice_limit(user_id)
        head += f"\n📊 امروز: {practice_done_today(user_id)} از {lim} دیالوگ\n"
    if not tests:
        text = head + "\nهنوز آزمونی در این دسته ساخته نشده است."
        buttons = []
    else:
        text = head + "\n👇 یکی را انتخاب کنید:"
        buttons = [[InlineKeyboardButton(text=("✅ " if t_id in done else "") + t_title, callback_data=f"start_test_{t_id}")]
                   for t_id, t_title in tests]
    await show_screen(message, text, with_nav(chat_id, buttons), edit)
    await refresh_reply_kb(chat_id)


@dp.callback_query(F.data.startswith("cat_"))
async def open_category(callback: CallbackQuery):
    test_type = callback.data[len("cat_"):]
    if test_type not in TEST_TYPE_FA:
        await callback.answer()
        return
    await callback.answer()
    await render_category(callback.message, test_type, callback.from_user.id, edit=True)


async def render_screen(key, message: Message, edit=False):
    """نمایش منویی که با کلیدش مشخص شده (برای دکمه‌های بازگشت)."""
    chat_id = message.chat.id
    if key.startswith("admin") and not is_admin_user(chat_id):
        nav_reset(chat_id)
        key = "main"
    if key == "admin":
        await show_admin_panel(message, edit)
    elif key == "admin_tests":
        await render_manage_tests(message, edit)
    elif key.startswith("admin_test:"):
        await render_manage_single_test(message, int(key.split(":")[1]), edit)
    elif key == "admin_stats":
        await render_stats_screen(message, 0, edit)
    elif key.startswith("admin_stat_user:"):
        await render_user_stats(message, int(key.split(":")[1]), edit)
    elif key.startswith("cat:"):
        await render_category(message, key.split(":")[1], chat_id, edit)
    else:
        await show_main_menu(message, edit)


@dp.message(F.text.in_(["/start", BTN_START]) | F.text.startswith(BTN_HOME))
async def cmd_start_or_menu(message: Message, state: FSMContext):
    """/start، «شروع آزمون» و «منوی اصلی»: همیشه به منوی اصلی می‌رود."""
    await state.clear()
    await stop_timer(message.chat.id)
    user_id = message.from_user.id
    username = message.from_user.username or ""

    with db() as conn:
        cur = conn.cursor()
        cur.execute("INSERT OR IGNORE INTO users (user_id, username) VALUES (?, ?)", (user_id, username))
        is_new = cur.rowcount == 1
        admin_row = conn.execute("SELECT is_blocked FROM admins WHERE user_id = ?", (user_id,)).fetchone()
        total_users = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        conn.commit()

    if admin_row and admin_row[0] == 1:
        await message.answer("❌ دسترسی شما مسدود شده است.")
        return

    nav_reset(message.chat.id)
    if is_new:
        # اولین ورود: خوش‌آمدگویی + راهنمای کوتاه، و یک اطلاع کوچک به ادمین‌ها
        await message.answer(WELCOME_TEXT)
        await notify_admins(
            "🆕 کاربر جدید وارد ربات شد\n"
            "━━━━━━━━━━━━━━━━\n"
            f"👤 {user_label(message.from_user)}\n"
            f"🆔 {user_id}\n"
            f"👥 تعداد کل کاربران: {total_users}",
            skip_ids=(user_id,),
        )
    await show_main_menu(message)


@dp.message(F.text.startswith(BTN_BACK))
async def cmd_back(message: Message, state: FSMContext):
    """دکمه‌ی ثابت پایین چت: «🔙 <اسم منوی قبل>»."""
    await state.clear()
    await stop_timer(message.chat.id)
    key = nav_back(message.chat.id)
    await render_screen(key, message, edit=False)


@dp.callback_query(F.data == "nav_back")
async def cb_nav_back(callback: CallbackQuery, state: FSMContext):
    """دکمه‌ی شیشه‌ای «🔙 بازگشت به منوی قبل» زیر پیام‌ها."""
    await state.clear()
    await stop_timer(callback.message.chat.id)
    key = nav_back(callback.message.chat.id)
    await callback.answer()
    await render_screen(key, callback.message, edit=True)


@dp.callback_query(F.data == "nav_home")
async def cb_nav_home(callback: CallbackQuery, state: FSMContext):
    """دکمه‌ی شیشه‌ای «🏠 منوی اصلی»."""
    await state.clear()
    await stop_timer(callback.message.chat.id)
    nav_reset(callback.message.chat.id)
    await callback.answer()
    await show_main_menu(callback.message, edit=True)


@dp.callback_query(F.data.startswith("retake_ok_"))
async def admin_retake_ok(callback: CallbackQuery):
    """ادمین اجازه می‌دهد کاربر آزمون تکراری را دوباره بدهد (بی‌صدا؛ پیامی برای کاربر نمی‌رود)."""
    if not await require_admin(callback):
        return
    _, _, uid, tid = callback.data.split("_")
    with db() as conn:
        conn.execute("INSERT OR IGNORE INTO retake_grants (user_id, test_id) VALUES (?, ?)", (int(uid), int(tid)))
        conn.commit()
    retake_notified.discard((int(uid), int(tid)))
    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    await callback.message.answer("✅ اجازه داده شد. کاربر می‌تواند همین آزمون را یک بار دیگر بدهد.")
    await callback.answer()


@dp.callback_query(F.data.startswith("retake_no_"))
async def admin_retake_no(callback: CallbackQuery):
    if not await require_admin(callback):
        return
    _, _, uid, tid = callback.data.split("_")
    retake_notified.discard((int(uid), int(tid)))
    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    await callback.message.answer("❌ رد شد. کاربر نمی‌تواند این آزمون را دوباره بدهد.")
    await callback.answer()


MOCK_RULES_TEXT = (
    "📋 توضیحات و روش برگزاری آزمون\n"
    "━━━━━━━━━━━━━━━━━━\n"
    "🎧 آزمون از چند سگمنت تشکیل شده است. هر سگمنت یک صدای گوینده دارد که باید به آن گوش دهید.\n\n"
    "⏱ بعد از تمام شدن صدای گوینده، یک تایمر شروع به شمردن ثانیه‌ها می‌کند.\n\n"
    "🎙 شما باید ظرف ۴ تا ۵ ثانیه بعد از شنیدن صدا، ضبط ویس پاسخ خود را شروع کنید و ترجمه‌ی خود را به‌صورت ویس بفرستید.\n\n"
    "⚠️ اگر شروع پاسخ‌گویی از ۵ ثانیه بیشتر طول بکشد، این تأخیر به‌عنوان خطا حساب می‌شود.\n\n"
    "✅ بعد از ارسال هر پاسخ، ربات می‌پرسد برای سگمنت بعدی آماده‌اید یا نه.\n"
    "━━━━━━━━━━━━━━━━━━"
)


@dp.callback_query(F.data.startswith("mockok_"))
async def admin_mock_ok(callback: CallbackQuery):
    """ادمین اجازه می‌دهد کاربر یک ماک کامل دیگر هم بدهد (بی‌صدا؛ پیامی برای کاربر نمی‌رود)."""
    if not await require_admin(callback):
        return
    uid = int(callback.data.split("_")[1])
    with db() as conn:
        conn.execute("INSERT OR IGNORE INTO mock_access (user_id, granted_at) VALUES (?, ?)", (uid, time.time()))
        conn.commit()
    mock_notified.discard(uid)
    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    await callback.message.answer("✅ دسترسی ماک کامل برای این کاربر فعال شد؛ از این به بعد می‌تواند ماک‌های کامل را بدهد.")
    await callback.answer()


@dp.callback_query(F.data.startswith("mockno_"))
async def admin_mock_no(callback: CallbackQuery):
    if not await require_admin(callback):
        return
    uid = int(callback.data.split("_")[1])
    mock_notified.discard(uid)
    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    await callback.message.answer("❌ رد شد. کاربر به ماک کامل دسترسی ندارد.")
    await callback.answer()


@dp.callback_query(F.data.startswith("start_test_"))
async def user_start_test(callback: CallbackQuery, state: FSMContext):
    await begin_test(callback, state, int(callback.data.split("_")[2]))


@dp.callback_query(F.data.startswith("mock_go_"))
async def mock_go(callback: CallbackQuery, state: FSMContext):
    """دکمه‌ی «آماده‌ام» بعد از هشدار ماک کامل."""
    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    await begin_test(callback, state, int(callback.data.split("_")[2]), confirmed=True)


async def begin_test(callback: CallbackQuery, state: FSMContext, test_id, confirmed=False):
    with db() as conn:
        test_row = conn.execute("SELECT title, test_type, intro_file_id FROM tests WHERE id = ?", (test_id,)).fetchone()
        segments = conn.execute(
            "SELECT id, file_id, segment_lang, segment_tip, file_mime, answer_key, source_text FROM segments WHERE test_id = ? ORDER BY segment_index ASC",
            (test_id,),
        ).fetchall()

    if not test_row:
        await callback.message.answer("⚠️ این آزمون دیگر وجود ندارد.")
        await callback.answer()
        return

    if not segments:
        await callback.message.answer("⚠️ این آزمون هنوز سگمنتی ندارد.")
        await callback.answer()
        return

    test_title, test_type, intro_file_id = test_row

    uid = callback.from_user.id
    if test_type == "mock" and not has_mock_access(uid):
        # ماک کامل: فقط با اجازه‌ی ادمین
        await callback.message.answer(MOCK_BLOCK_TEXT)
        await callback.answer()
        if uid not in mock_notified:
            mock_notified.add(uid)
            await notify_admins(
                "🔐 درخواست دسترسی به ماک کامل\n"
                "━━━━━━━━━━━━━━━━\n"
                f"👤 کاربر: {user_label(callback.from_user)}\n"
                f"📚 ماک درخواستی: {test_title}\n"
                "به این کاربر گفته شد که با ادمین هماهنگ کند.\n"
                "━━━━━━━━━━━━━━━━\n"
                "اجازه می‌دهید از ماک کامل استفاده کند؟",
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(text="✅ بله، اجازه‌ی استفاده از ماک کامل", callback_data=f"mockok_{uid}")],
                    [InlineKeyboardButton(text="❌ نه", callback_data=f"mockno_{uid}")],
                ]),
            )
        return
    if test_type in ("placement", "mock") and has_done_test(uid, test_id) and not has_retake_grant(uid, test_id):
        # آزمون تکراری: بدون اجازه‌ی ادمین نمی‌شود دوباره داد
        await callback.message.answer(
            "⚠️ شما قبلاً این آزمون را داده‌اید.\n\n"
            "انجام دوباره‌ی یک آزمون تکراری کمکی به پیشرفت شما نمی‌کند 🙂\n"
            "بهتر است سراغ آزمون دیگری بروید یا منتظر کارنامه‌ی همین آزمون بمانید."
        )
        await callback.answer()
        if (uid, test_id) not in retake_notified:
            retake_notified.add((uid, test_id))
            await notify_admins(
                "🔁 درخواست آزمون تکراری\n"
                "━━━━━━━━━━━━━━━━\n"
                f"👤 کاربر: {user_label(callback.from_user)}\n"
                f"📚 آزمون: {test_title}\n"
                "این کاربر قبلاً همین آزمون را داده و دوباره سراغش رفته است.\n"
                "━━━━━━━━━━━━━━━━\n"
                "اجازه می‌دهید دوباره بدهد؟",
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(text="✅ بله، اجازه‌ی انجام مجدد", callback_data=f"retake_ok_{uid}_{test_id}")],
                    [InlineKeyboardButton(text="❌ نه", callback_data=f"retake_no_{uid}_{test_id}")],
                ]),
            )
        return
    if test_type == "practice":
        limit = practice_limit(uid)
        if limit <= 0:
            await callback.message.answer("📚 تمرین روزانه فعلاً غیرفعال است. لطفاً بعداً سر بزنید.")
            await callback.answer()
            return
        if practice_done_today(uid) >= limit:
            await callback.message.answer(
                f"✅ سهمیه‌ی تمرین امروز شما ({limit} دیالوگ) تمام شد.\n\n"
                "فردا دوباره بیایید و ادامه دهید؛ تا آن موقع می‌توانید «ماک تعیین سطح» بدهید 💪"
            )
            await callback.answer()
            return
    if test_type == "mock" and not confirmed:
        # هشدار قبل از شروع ماک کامل
        await callback.message.answer(
            MOCK_WARNING_TEXT,
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="✅ آماده‌ام، شروع ماک کامل", callback_data=f"mock_go_{test_id}")],
                [InlineKeyboardButton(text="🎯 برگشت (ماک تعیین سطح می‌دهم)", callback_data="nav_home")],
            ]),
        )
        await callback.answer()
        return

    await state.set_state(UserTestStates.taking_test)
    await state.update_data(
        test_id=test_id,
        test_title=test_title,
        test_type=test_type,
        segments=segments,
        current_index=0,
        user_voices=[],
    )

    nav_enter(callback.message.chat.id, "exam", "آزمون")
    await refresh_reply_kb(callback.message.chat.id)
    if test_type in MOCK_STYLE:
        # ماک کامل و تمرین روزانه: توضیحات فقط همین یک بار + ویس اینتروداکشن (اگر هست) + یک دکمه؛ بعد مستقیم سگمنت اول
        await state.set_state(UserTestStates.waiting_for_intro)
        await callback.message.answer(PRACTICE_RULES_TEXT if test_type == "practice" else MOCK_RULES_TEXT)
        if intro_file_id:
            await callback.message.answer("🎬 اینتروداکشن آزمون را گوش دهید (نیازی به پاسخ دادن نیست):")
            await send_audio_any(callback.message, intro_file_id)
        await callback.message.answer(
            "وقتی توضیحات را متوجه شدید و آماده بودید، دکمه‌ی زیر را بزنید 👇",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="✅ متوجه شدم، شروع آزمون", callback_data="intro_continue")]
            ]),
        )
    elif intro_file_id:
        await state.set_state(UserTestStates.waiting_for_intro)
        await callback.message.answer("🎬 اینتروداکشن آزمون\n\nلطفاً توضیحات زیر را گوش دهید. نیازی به پاسخ دادن نیست 🙂")
        await send_audio_any(callback.message, intro_file_id)
        await callback.message.answer(
            "وقتی اینتروداکشن تمام شد و آماده بودید، دکمه‌ی زیر را بزنید 👇",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="✅ گوش دادم، شروع آزمون", callback_data="intro_continue")]
            ]),
        )
    else:
        await show_segment_tip(callback.message, state)
    await callback.answer()


@dp.callback_query(UserTestStates.waiting_for_intro, F.data == "intro_continue")
async def intro_continue(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    data = await state.get_data()
    if data.get("test_type") in MOCK_STYLE:
        await play_current_segment(callback.message, state)   # ماک کامل: بدون راهنمای سگمنت، مستقیم شمارش معکوس و صدا
    else:
        await show_segment_tip(callback.message, state)


async def show_ready_for_next(message: Message, state: FSMContext, done_n, text=None):
    """ماک کامل: بعد از ثبت پاسخ فقط یک پیام کوتاه «آماده‌ی سگمنت بعدی هستید؟» (بدون هیچ توضیح دیگری)."""
    await state.set_state(UserTestStates.waiting_for_tip_ack)
    msg = await message.answer(
        text or f"✅ پاسخ سگمنت {done_n} ثبت شد.\n\nآماده‌ی رفتن به سگمنت بعدی هستید؟",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="✅ بله، آماده‌ام", callback_data="ack_tip_and_play")]
        ]),
    )
    await state.update_data(last_tip_msg_id=msg.message_id)


async def show_segment_tip(message: Message, state: FSMContext):
    data = await state.get_data()
    segments = data.get("segments")
    curr_idx = data.get("current_index")
    seg = segments[curr_idx]

    tip_text = seg[3] if seg[3] else "• حتماً کاغذ و قلم همراه داشته باشید تا نکات و اعداد کلیدی را یادداشت کنید."

    await state.set_state(UserTestStates.waiting_for_tip_ack)

    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ بله، متوجه شدم و آماده‌ام", callback_data="ack_tip_and_play")]
    ])

    msg = await message.answer(f"💡 راهنمای سگمنت {curr_idx + 1} از {len(segments)}:\n\n{tip_text}", reply_markup=keyboard)
    await state.update_data(last_tip_msg_id=msg.message_id)


@dp.callback_query(UserTestStates.waiting_for_tip_ack, F.data == "ack_tip_and_play")
async def ack_tip_and_play(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    tip_msg_id = data.get("last_tip_msg_id")
    if tip_msg_id:
        try:
            await bot.delete_message(chat_id=callback.message.chat.id, message_id=tip_msg_id)
        except Exception:
            pass
    await callback.answer()  # زودتر جواب بده تا دکمه در حال بارگذاری نماند
    await play_current_segment(callback.message, state)


async def play_current_segment(message: Message, state: FSMContext):
    """شمارش معکوس (فقط قبل از سگمنت اول) ← پیام راهنما ← صدای سگمنت ← تایمر پاسخ‌دهی بعد از تمام شدن صدا."""
    await state.set_state(UserTestStates.taking_test)
    data = await state.get_data()
    segments = data.get("segments")
    curr_idx = data.get("current_index")
    seg = segments[curr_idx]

    if curr_idx == 0:
        await play_countdown(message)  # افکت «حاضری؟ آماده‌ای؟ حرکت!» فقط قبل از اولین سگمنت

    lang_dir = "انگلیسی به فارسی 🇬🇧 ➡️ 🇮🇷" if seg[2] == "en" else "فارسی به انگلیسی 🇮🇷 ➡️ 🇬🇧"

    info_msg = await message.answer(
        f"🎧 سگمنت {curr_idx + 1} ({lang_dir})\n\nبه فایل صوتی زیر گوش دهید و ترجمه خود را به صورت ویس ارسال کنید:"
    )

    try:
        audio_msg = await message.answer_voice(voice=seg[1], protect_content=True)
    except Exception:
        try:
            audio_msg = await message.answer_audio(audio=seg[1], protect_content=True)
        except Exception:
            audio_msg = await message.answer_document(document=seg[1], protect_content=True)

    await state.update_data(last_info_msg_id=info_msg.message_id, last_audio_msg_id=audio_msg.message_id)

    # طول صدا: اول از پیام ارسال‌شده، بعد از دیتابیس، و اگر تلگرام نداد (مثل MP3) از خود فایل خوانده می‌شود.
    # تایمر دقیقاً بعد از همین‌قدر ثانیه شروع می‌شود.
    known = 0
    for attr in ("voice", "audio"):
        obj = getattr(audio_msg, attr, None)
        if obj is not None and getattr(obj, "duration", None):
            known = int(obj.duration)
            break
    duration = await get_segment_duration(seg[0], seg[1], known)
    if known:   # طول را برای تقسیم نمره بین سگمنت‌ها هم ذخیره می‌کنیم (اگر قبلاً ثبت نشده بود)
        try:
            with db() as conn:
                conn.execute("UPDATE segments SET duration = ? WHERE id = ? AND (duration IS NULL OR duration = 0)", (known, seg[0]))
                conn.commit()
        except Exception as err:
            logging.warning(f"save segment duration failed: {err}")
    start_timer(message.chat.id, message, duration)


def save_submission(user_id, label, test_id, test_title, test_type, segments, user_voices):
    """آزمون انجام‌شده‌ی کاربر را (با کپی اطلاعات سگمنت‌ها) ذخیره می‌کند. خروجی: (شناسه‌ی آزمون ارسالی، لیست ادمین‌ها)."""
    with db() as conn:
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO submissions (user_id, user_label, test_id, test_title, test_type) VALUES (?, ?, ?, ?, ?)",
            (user_id, label, test_id, test_title, test_type),
        )
        sid = cur.lastrowid
        cur.execute("DELETE FROM retake_grants WHERE user_id = ? AND test_id = ?", (user_id, test_id))
        for i, seg in enumerate(segments):
            row_dur = cur.execute("SELECT duration FROM segments WHERE id = ?", (seg[0],)).fetchone()
            cur.execute(
                "INSERT INTO submission_items (submission_id, segment_index, voice_file_id, seg_file_id, seg_lang, seg_mime, seg_key, seg_source, seg_duration) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (sid, user_voices[i]["segment_index"], user_voices[i]["voice_file_id"],
                 seg[1], seg[2], seg[4] if len(seg) > 4 else None, seg[5] if len(seg) > 5 else None,
                 seg[6] if len(seg) > 6 else None, row_dur[0] if row_dur else None),
            )
        conn.commit()
        admin_ids = [r[0] for r in conn.execute("SELECT user_id FROM admins WHERE is_admin = 1 AND is_blocked = 0").fetchall()]
    return sid, admin_ids


# ---------- تمرین روزانه: تصحیح هوش مصنوعی «همان لحظه» برای هر سگمنت (بدون نمره) ----------
async def show_practice_choice(message: Message, state: FSMContext, done_n, is_last=False, notice=None):
    """بعد از ثبت پاسخ یک سگمنت تمرین روزانه: دو دکمه‌ی «تصحیح با هوش مصنوعی» و «رفتن به سگمنت بعدی»."""
    await state.set_state(UserTestStates.waiting_for_practice_choice)
    skip_text = "🏁 پایان تمرین (بدون تصحیح)" if is_last else "⏭ رفتن به سگمنت بعدی (بدون تصحیح)"
    await message.answer(
        (f"{notice}\n\n" if notice else f"✅ پاسخ سگمنت {done_n} ثبت شد.\n\n")
        + "می‌خواهید همین سگمنت همین الان با هوش مصنوعی تصحیح شود؟",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🤖 تصحیح با هوش مصنوعی", callback_data="pseg_ai")],
            [InlineKeyboardButton(text=skip_text, callback_data="pseg_skip")],
        ]),
    )


async def grade_practice_segment(test_title, n, idx, seg, voice_id, on_step=None):
    """
    تصحیح یک سگمنت تمرین روزانه با همان پرامپت و همان نرمال‌سازی تصحیح آخر آزمون.
    seg = (id, file_id, lang, tip, mime, answer_key, source_text)؛ idx از 1 شروع می‌شود.
    on_step(i) قبل از هر مرحله صدا زده می‌شود: 0 = ارسال به هوش مصنوعی، 1 = بررسی توسط هوش مصنوعی، 2 = استخراج ایرادات.
    اگر متن اصلی یا ترجمه‌ی درست برای سگمنت ثبت نشده باشد، از خود هوش مصنوعی هم خواسته می‌شود.
    """
    async def step(i):
        if on_step:
            await on_step(i)

    seg_max = round(45 / max(n, 1), 2)   # تمرین روزانه نمره‌ای ندارد؛ همان تقسیم مساوی قبلی
    seg_file_id, seg_lang, seg_mime = seg[1], seg[2], seg[4]
    seg_key = seg[5] if len(seg) > 5 else None
    seg_source = seg[6] if len(seg) > 6 else None
    it = (idx, voice_id, seg_file_id, seg_lang, seg_mime, seg_key, seg_source)

    await step(0)
    t0 = time.monotonic()
    src_bytes, usr_bytes = await asyncio.gather(download_bytes(seg_file_id), download_bytes(voice_id))   # هر دو فایل هم‌زمان
    parts, direction = build_segment_parts(test_title, "practice", it, n, seg_max, src_bytes, usr_bytes)
    if not (seg_key and seg_source):
        parts.append(types.Part.from_text(text=(
            "ONE MORE THING: in the same JSON object also add two extra keys: "
            "'source_text' (the exact words of the ORIGINAL audio, written in its own language) and "
            "'model_answer' (a correct, natural interpretation of it into the target language). Keep everything else as specified."
        )))
    t_dl = time.monotonic() - t0

    await step(1)
    model = get_model()
    t1 = time.monotonic()
    raw_text = await gemini_call(parts, system_prompt=get_prompt("practice"), json_mode=True, model=model,
                                 timeout=PRACTICE_TIMEOUT, thinking=practice_thinking_config(model))
    t_ai = time.monotonic() - t1
    logging.info(f"practice grading segment {idx}/{n}: model={model} download={t_dl:.1f}s gemini={t_ai:.1f}s "
                 f"audio_kb={(len(src_bytes) + len(usr_bytes)) // 1024} thinking={PRACTICE_THINKING}")

    await step(2)
    raw = parse_json_text(raw_text)
    result = normalize_segment_result(raw, idx, direction, seg_max)
    result["source_text"] = (seg_source or str(raw.get("source_text") or "")).strip()
    result["model_answer"] = (seg_key or str(raw.get("model_answer") or "")).strip()
    return result


PRACTICE_STEP_LABELS = ("ارسال جواب به هوش مصنوعی", "بررسی جواب کاربر توسط هوش مصنوعی", "یافتن ایرادات و ارسال به کاربر")


def practice_progress_text(idx, n, steps, elapsed=None):
    done = sum(1 for st in steps if st == OK)
    frac = done / 3
    lines = [f"🤖 تصحیح سگمنت {idx} از {n}", "", f"{progress_bar(frac)} {int(frac * 100)}%", ""]
    for st, name in zip(steps, PRACTICE_STEP_LABELS):
        extra = f"  ({elapsed} ثانیه)" if (st == RUN and elapsed is not None) else ""
        lines.append(f"{st} {name}{extra}")
    if FAIL not in steps and done < 3:
        lines += ["", "لطفاً صبر کنید؛ ممکن است کمی طول بکشد."]
    return "\n".join(lines)


def build_practice_segment_feedback(idx, result):
    """متن بازخورد یک سگمنت: متن اصلی ← ترجمه‌ی درست ← پاسخ کاربر (متن ویس) ← اشکالات (بدون نمره)."""
    lines = [f"📝 بازخورد سگمنت {idx} (بدون نمره)", "━━━━━━━━━━━━━━━━━━"]
    if result.get("source_text"):
        lines += ["📌 متن اصلی (آنچه گوینده گفت):", result["source_text"], ""]
    if result.get("model_answer"):
        lines += ["✅ ترجمه‌ی درست:", result["model_answer"], ""]
    lines += ["🗣 پاسخ شما (متن ویس شما):", result.get("transcript") or "— (صدا قابل تشخیص نبود)", ""]
    errors = result.get("errors") or []
    if errors:
        lines += ["❗ اشکالات ترجمه:", "\n\n".join(error_blocks(errors, for_user=True))]
    else:
        lines.append("✅ این سگمنت را بدون اشکال ترجمه کردید. آفرین!")
    notes = []
    for key, title in (("language", "🗣 زبان"), ("delivery", "🎤 ارائه"), ("pronunciation", "🔊 تلفظ")):
        q = result.get(key) or {}
        if (q.get("deduction") or 0) > 0 and q.get("note"):
            notes.append(f"{title}: {q['note']}")
    if notes:
        lines += ["", "💡 نکات کیفی:"] + notes
    return "\n".join(lines)


async def finish_practice(message: Message, state: FSMContext, user):
    """پایان تمرین روزانه: ذخیره‌ی آزمون و نتایج تصحیح‌شده، ثبت در سقف روزانه و پیام پایان."""
    data = await state.get_data()
    segments = data.get("segments") or []
    user_voices = data.get("user_voices") or []
    prac_results = data.get("prac_results") or {}
    sid, _admins = save_submission(user.id, user_label(user), data.get("test_id"), data.get("test_title"),
                                   "practice", segments, user_voices)
    for idx, res in prac_results.items():
        try:
            save_seg_result(sid, int(idx), res)
        except Exception as err:
            logging.warning(f"save practice result failed: {err}")
    with db() as conn:
        conn.execute("INSERT INTO practice_log (user_id, ts) VALUES (?, ?)", (user.id, time.time()))
        conn.commit()
    nav_reset(message.chat.id)
    await message.answer(PRACTICE_DONE_TEXT)
    await refresh_reply_kb(message.chat.id)
    await state.clear()


async def practice_after_segment(message: Message, state: FSMContext, user):
    """بعد از تصحیح یا رد کردن تصحیح: اگر سگمنت آخر بود تمرین تمام می‌شود، وگرنه «آماده‌ای؟» برای سگمنت بعدی."""
    data = await state.get_data()
    if (data.get("current_index") or 0) >= len(data.get("segments") or []):
        await finish_practice(message, state, user)
    else:
        await show_ready_for_next(message, state, (data.get("pending_idx") or 0) + 1,
                                  text="آماده‌ی رفتن به سگمنت بعدی هستید؟")


@dp.callback_query(UserTestStates.waiting_for_practice_choice, F.data == "pseg_skip")
async def practice_segment_skip(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    if data.get("prac_grading"):
        await callback.answer("⏳ تصحیح در حال انجام است؛ کمی صبر کنید.", show_alert=True)
        return
    await callback.answer()
    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    await practice_after_segment(callback.message, state, callback.from_user)


@dp.callback_query(UserTestStates.waiting_for_practice_choice, F.data == "pseg_ai")
async def practice_segment_ai(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    if data.get("prac_grading"):
        await callback.answer("⏳ تصحیح در حال انجام است؛ کمی صبر کنید.", show_alert=True)
        return
    segments = data.get("segments") or []
    voices = data.get("user_voices") or []
    pidx = data.get("pending_idx")
    if pidx is None or pidx >= len(segments) or pidx >= len(voices):
        await callback.answer("این سگمنت پیدا نشد.", show_alert=True)
        return
    await state.update_data(prac_grading=True)
    await callback.answer()
    chat_id = callback.message.chat.id
    status = callback.message          # همین پیام، نوار پیشرفت می‌شود
    n = len(segments)
    idx = pidx + 1
    steps = [WAIT, WAIT, WAIT]
    cur = {"i": 0, "t": time.monotonic()}

    async def render(show_elapsed=True):
        el = int(time.monotonic() - cur["t"]) if show_elapsed else None
        await safe_edit(status, practice_progress_text(idx, n, steps, el))

    async def on_step(i):
        steps[:] = [OK if k < i else (RUN if k == i else WAIT) for k in range(3)]
        cur["i"], cur["t"] = i, time.monotonic()
        await render(show_elapsed=False)

    async def ticker():
        # هر چند ثانیه، زمان سپرده‌شده در مرحله‌ی جاری را به‌روز می‌کند تا کاربر بداند ربات هنگ نکرده
        while True:
            await asyncio.sleep(8)
            await render()

    tick = asyncio.create_task(ticker())
    try:
        result = await grade_practice_segment(data.get("test_title"), n, idx, segments[pidx],
                                              voices[pidx]["voice_file_id"], on_step=on_step)
    except Exception as err:
        tick.cancel()
        logging.error(f"practice segment grading failed (segment {idx}, step {cur['i'] + 1}): {err}")
        await state.update_data(prac_grading=False)
        steps[cur["i"]] = FAIL
        hint = explain_gemini_error(err)[0]
        t = asyncio.create_task(notify_admins(f"⚠️ تصحیح لحظه‌ای تمرین روزانه برای {user_label(callback.from_user)} در سگمنت {idx} (مرحله‌ی {cur['i'] + 1}) خطا داد:\n🔎 {hint}"))
        background_tasks.add(t)
        t.add_done_callback(background_tasks.discard)
        is_last = (data.get("current_index") or 0) >= n
        await safe_edit(
            status,
            practice_progress_text(idx, n, steps) + "\n\n⛔ تصحیح انجام نشد. سرور هوش مصنوعی فعلاً در دسترس نیست یا ظرفیتش پر شده است. "
            "چند لحظه بعد دوباره امتحان کنید یا بدون تصحیح ادامه دهید.",
            InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="🔄 تلاش دوباره", callback_data="pseg_ai")],
                [InlineKeyboardButton(text="🏁 پایان تمرین (بدون تصحیح)" if is_last else "⏭ رفتن به سگمنت بعدی (بدون تصحیح)", callback_data="pseg_skip")],
            ]),
        )
        return
    tick.cancel()

    fresh = await state.get_data()
    prac_results = dict(fresh.get("prac_results") or {})
    prac_results[idx] = result
    await state.update_data(prac_results=prac_results, prac_grading=False)

    # مرحله‌ی ۳ (ادامه): ارسال برای کاربر: ویس کاربر ← متن اصلی ← ترجمه‌ی درست ← متن پاسخ کاربر ← اشکالات
    try:
        await bot.send_voice(chat_id, voice=voices[pidx]["voice_file_id"], caption=f"🎙 پاسخ شما به سگمنت {idx}", protect_content=True)
    except Exception as err:
        logging.warning(f"practice feedback voice failed: {err}")
    await send_long(chat_id, build_practice_segment_feedback(idx, result))
    steps[:] = [OK, OK, OK]
    await safe_edit(status, practice_progress_text(idx, n, steps) + "\n\n🎉 تصحیح تمام شد؛ بازخورد در پیام‌های پایین است 👇")
    await practice_after_segment(status, state, callback.from_user)


@dp.message(UserTestStates.waiting_for_practice_choice)
async def remind_practice_choice(message: Message):
    await message.answer("👆 لطفاً یکی از دکمه‌های بالا را بزنید: «تصحیح با هوش مصنوعی» یا «رفتن به سگمنت بعدی».")


@dp.message(UserTestStates.taking_test, F.voice)
async def handle_user_voice_test(message: Message, state: FSMContext):
    await stop_timer(message.chat.id)   # کاربر جواب داد: تایمر متوقف و پاک می‌شود
    data = await state.get_data()
    segments = data.get("segments")
    curr_idx = data.get("current_index")
    user_voices = data.get("user_voices", [])

    for m_id in [data.get("last_info_msg_id"), data.get("last_audio_msg_id"), message.message_id]:
        if m_id:
            try:
                await bot.delete_message(chat_id=message.chat.id, message_id=m_id)
            except Exception:
                pass

    user_voices.append({"segment_index": curr_idx + 1, "voice_file_id": message.voice.file_id})

    next_idx = curr_idx + 1
    if data.get("test_type") == "practice":
        # تمرین روزانه: بعد از هر پاسخ دو دکمه: «تصحیح با هوش مصنوعی» یا «رفتن به سگمنت بعدی بدون تصحیح»
        await state.update_data(current_index=next_idx, user_voices=user_voices, pending_idx=curr_idx)
        await show_practice_choice(message, state, curr_idx + 1, is_last=next_idx >= len(segments))
        return
    if next_idx < len(segments):
        await state.update_data(current_index=next_idx, user_voices=user_voices)
        if data.get("test_type") in MOCK_STYLE:
            await show_ready_for_next(message, state, curr_idx + 1)   # ماک کامل: فقط یک پیام «آماده‌ای؟»
        else:
            await message.answer(f"✅ جواب سگمنت {curr_idx + 1} با موفقیت ارسال شد.")
            await show_segment_tip(message, state)
        return
    await message.answer(f"✅ جواب سگمنت {curr_idx + 1} با موفقیت ارسال شد.")

    # ---- آخرین سگمنت: پایان آزمون ----
    test_id = data.get("test_id")
    test_title = data.get("test_title")
    test_type = data.get("test_type")
    user_id = message.from_user.id
    label = user_label(message.from_user)

    # ذخیره‌ی آزمون کاربر در دیتابیس (تصحیح بعداً با دکمه‌ی ادمین انجام می‌شود)
    sid, admin_ids = save_submission(user_id, label, test_id, test_title, test_type, segments, user_voices)

    # 🎉 پیام پایان آزمون با افکت کانفتی
    await send_finish_message(message)

    # اعلان به ادمین‌ها با دو دکمه
    admin_text = (
        "📥 آزمون جدیدی انجام شده است\n"
        "━━━━━━━━━━━━━━━━\n"
        f"📚 آزمون: {test_title}\n"
        f"👤 کاربر: {label}\n"
        f"🆔 شناسه: {user_id}\n"
        f"🎙 تعداد پاسخ‌ها: {len(segments)}\n"
        "━━━━━━━━━━━━━━━━\n"
        "یکی از روش‌های بررسی را انتخاب کنید 👇"
    )
    admin_kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🤖 دریافت تصحیح از هوش مصنوعی", callback_data=f"sub_ai_{sid}")],
        [InlineKeyboardButton(text="🎧 بررسی دستی", callback_data=f"sub_manual_{sid}")],
    ])
    for admin_id in admin_ids:
        try:
            await bot.send_message(admin_id, admin_text, reply_markup=admin_kb)
        except Exception as err:
            logging.error(f"Failed to notify admin {admin_id}: {err}")

    await state.clear()


@dp.message(UserTestStates.taking_test)
async def remind_send_voice(message: Message):
    await message.answer("🎙 لطفاً پاسخ خود را به صورت ویس (voice) ارسال کنید.")


# ══════════════════════════════════════════════════════════════════
# [SECTION 10] کارنامه: تایید / ارسال سفارشی / رد
# ══════════════════════════════════════════════════════════════════
def start_grading_job(sid, chat_id):
    """تصحیح را در پس‌زمینه شروع می‌کند. اگر همین الان در حال اجراست False برمی‌گرداند."""
    if sid in grading_in_progress:
        return False
    grading_in_progress.add(sid)

    async def _job():
        try:
            await run_ai_grading(sid, chat_id)
        except Exception as err:
            logging.error(f"run_ai_grading crashed: {err}")
            try:
                await bot.send_message(chat_id, f"❌ خطای غیرمنتظره: {str(err)[:500]}")
            except Exception:
                pass
        finally:
            grading_in_progress.discard(sid)

    task = asyncio.create_task(_job())
    background_tasks.add(task)
    task.add_done_callback(background_tasks.discard)
    return True


@dp.callback_query(F.data.startswith("prac_grade_"))
async def practice_grade(callback: CallbackQuery):
    """دکمه‌ی «تصحیح با هوش مصنوعی» که خود کاربر بعد از تمرین می‌زند."""
    sid = int(callback.data.split("_")[2])
    sub, items = load_submission(sid)
    if not sub or sub[1] != callback.from_user.id or sub[4] != "practice":
        await callback.answer("این تمرین پیدا نشد یا مربوط به شما نیست.", show_alert=True)
        return
    results = load_seg_results(sid)
    complete = bool(items) and all(it[0] in results for it in items)
    if not complete and sid in grading_in_progress:
        await callback.answer("⏳ تصحیح همین الان در حال انجام است؛ کمی صبر کنید.", show_alert=True)
        return
    await callback.answer()
    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    if complete:   # قبلاً تصحیح شده: بدون تماس دوباره با هوش مصنوعی همان خروجی را می‌فرستیم
        await send_practice_feedback(callback.message.chat.id, items, results)
        return
    start_grading_job(sid, callback.message.chat.id)


@dp.callback_query(F.data.startswith("sub_ai_"))
async def admin_sub_ai(callback: CallbackQuery):
    """دکمه‌ی «دریافت تصحیح از هوش مصنوعی» (و «ادامه» بعد از توقف)"""
    if not await require_admin(callback):
        return
    sid = int(callback.data.split("_")[2])
    if not start_grading_job(sid, callback.from_user.id):
        await callback.answer("⏳ تصحیح این آزمون همین الان در حال انجام است...", show_alert=True)
        return
    await callback.answer("درخواست برای هوش مصنوعی ارسال شد ⏳")


@dp.callback_query(F.data.startswith("sub_regrade_"))
async def admin_sub_regrade(callback: CallbackQuery):
    """دکمه‌ی «تصحیح مجدد از اول»: نتیجه‌های ذخیره‌شده پاک می‌شود."""
    if not await require_admin(callback):
        return
    sid = int(callback.data.split("_")[2])
    if sid in grading_in_progress:
        await callback.answer("⏳ تصحیح این آزمون همین الان در حال انجام است...", show_alert=True)
        return
    clear_seg_results(sid)
    start_grading_job(sid, callback.from_user.id)
    await callback.answer("♻️ تصحیح از اول شروع شد")


@dp.callback_query(F.data.startswith("sub_details_"))
async def admin_sub_details(callback: CallbackQuery):
    """دکمه‌ی «جزئیات کارنامه»: اشکالات ترجمه و ترجمه‌ی درست، همه در قالب یک متن."""
    if not await require_admin(callback):
        return
    sid = int(callback.data.split("_")[2])
    sub, items = load_submission(sid)
    results = load_seg_results(sid)
    if not sub or not results:
        await callback.answer("جزئیاتی برای این آزمون ذخیره نشده است.", show_alert=True)
        return
    await callback.answer()
    await sync_suggestion_message(callback.message, sid)   # کارنامه‌ی پیشنهادی هم با همین نتایج به‌روز می‌شود
    await send_long(callback.from_user.id, build_details_text(sub, items, results))


@dp.callback_query(F.data.startswith("sub_manual_"))
async def admin_sub_manual(callback: CallbackQuery):
    """دکمه‌ی «بررسی دستی»: ویس‌های کاربر یکی‌یکی، و بعد از هر ویس «کلید تصحیح» همان سگمنت."""
    if not await require_admin(callback):
        return
    sid = int(callback.data.split("_")[2])
    sub, items = load_submission(sid)
    if not sub:
        await callback.answer("این آزمون در دیتابیس پیدا نشد.", show_alert=True)
        return
    await callback.answer()
    _, user_id, label, test_title, test_type = sub
    chat_id = callback.from_user.id

    await bot.send_message(chat_id, f"🎧 بررسی دستی\n📚 {test_title}\n👤 {label}\n\nبعد از هر ویس، کلید تصحیح همان سگمنت می‌آید 👇")
    for it in items:
        idx, voice_id, _sf, _lang, _mime, key, source = it
        try:
            await bot.send_voice(chat_id, voice=voice_id, caption=f"🎙 ویس سگمنت {idx} - {label}")
        except Exception as err:
            await bot.send_message(chat_id, f"⚠️ ارسال ویس سگمنت {idx} ناموفق بود: {err}")
        if source or key:
            text = f"🔑 کلید تصحیح سگمنت {idx}"
            if source:
                text += f"\n\n📌 متن اصلی:\n{source}"
            if key:
                text += f"\n\n✅ ترجمه‌ی درست:\n{key}"
            await send_long(chat_id, text)
        else:
            await bot.send_message(chat_id, f"🔑 برای سگمنت {idx} کلید تصحیحی ثبت نشده است.")
        await asyncio.sleep(0.3)

    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✏️ ارسال کارنامه برای کاربر", callback_data=f"custom_rep_{user_id}")
    ]])
    await bot.send_message(chat_id, "✅ همه‌ی ویس‌ها ارسال شد. بعد از بررسی، کارنامه را با دکمه‌ی زیر برای کاربر بفرستید:", reply_markup=kb)


# ---------- ویزارد تکمیل کارنامه ----------
# مراحل: نمره کل (از 45) ← نظر استاد ← (فقط تعیین سطح: ۴ تمرین، یکی‌یکی) ← پیش‌نمایش نهایی ← تایید یا متن سفارشی (تکرار تا تایید)
OVERALL_MAX_BY_TYPE = {"mock": 45, "placement": 45}   # سقف نمره‌ی کل برای هر دو نوع آزمون: 45


def overall_max(test_type):
    return OVERALL_MAX_BY_TYPE.get(test_type, 45)

EXERCISES = [
    ("shadowing", "🎧", "شدوینگ (Shadowing)"),
    ("note_taking", "📝", "نوت‌تیکینگ (Note-taking)"),
    ("interp_en", "🗣", "ترجمه و تفسیر انگلیسی"),
    ("numbers", "🔢", "تمرین اعداد (Numbers)"),
]
_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
PENDING_COLS = "id, user_id, username, test_title, report, test_type, total_score, teacher_comment, exercises_json, final_text, accuracy, computed_total, total_note, sub_id"


def parse_total_score(text, test_type="mock"):
    """«30»، «30.5»، «۳۰» یا «30/45» را می‌خواند. فقط عدد بین 0 تا سقف آزمون (45 یا 100) قبول است."""
    mx = overall_max(test_type)
    t = (text or "").translate(_DIGITS).replace("٫", ".").replace(",", ".").strip()
    m = re.fullmatch(rf"(\d+(?:\.\d+)?)\s*(?:/\s*{mx}(?:\.0+)?)?", t)
    if not m:
        return None
    v = float(m.group(1))
    return v if 0 <= v <= mx else None


def overall_badge(score, test_type="mock"):
    """
    بازه‌های رنگ نمره‌ی کل (از 45، برای هر دو نوع آزمون):
    38 و بالاتر 🟢✅ | 32 تا کمتر از 38 🟡🛑 | 29 تا کمتر از 32 🟠 | کمتر از 29 🔴❌
    """
    if score >= 38:
        return "🟢✅"
    if score >= 32:
        return "🟡🛑"
    if score >= 29:
        return "🟠"
    return "🔴❌"


def overall_hint(test_type):
    return "🟢✅ از 38 تا 45   🟡🛑 از 32 تا 37   🟠 از 29 تا 31   🔴❌ کمتر از 29"


COMMENT_PROMPT = (
    "💬 حالا «نظر استاد» درباره‌ی نمره را بنویسید.\n"
    "این متن زیر نمره‌ی کل، با عنوان «تفسیر نمره شما توسط استاد» برای کاربر می‌آید."
)


def get_pending(pid):
    with db() as conn:
        row = conn.execute(f"SELECT {PENDING_COLS} FROM pending_reports WHERE id = ?", (pid,)).fetchone()
    if not row:
        return None
    keys = [k.strip() for k in PENDING_COLS.split(",")]
    return dict(zip(keys, row))


def update_pending(pid, **fields):
    allowed = {"total_score", "teacher_comment", "exercises_json", "final_text", "report", "accuracy", "computed_total", "total_note"}
    cols = [k for k in fields if k in allowed]
    if not cols:
        return
    with db() as conn:
        conn.execute(f"UPDATE pending_reports SET {', '.join(c + ' = ?' for c in cols)} WHERE id = ?", [fields[c] for c in cols] + [pid])
        conn.commit()


def build_final_text(p):
    """متنی که دقیقاً برای کاربر ارسال می‌شود. اگر استاد متن سفارشی داده باشد همان است."""
    if p.get("final_text"):
        return p["final_text"]
    text = p.get("report") or ""
    if p.get("total_score") is not None:
        sc = p["total_score"]
        tt = p.get("test_type") or "mock"
        text += f"\n🏅 نمره کل: {fmt_num(sc)}/{overall_max(tt)} {overall_badge(sc, tt)}"
    if p.get("teacher_comment"):
        text += f"\n\n💬 تفسیر نمره شما توسط استاد:\n{p['teacher_comment']}"
    try:
        ex = json.loads(p.get("exercises_json") or "{}")
    except ValueError:
        ex = {}
    if (p.get("test_type") == "placement") and any(ex.values()):
        blocks = [f"{emoji} {label}:\n{ex[key]}" for key, emoji, label in EXERCISES if ex.get(key)]
        text += "\n\n🏋️ تمرین‌های پیشنهادی استاد\n\n" + "\n\n".join(blocks)
    text += "\n━━━━━━━━━━━━━━━━━━"
    return text


async def show_final_preview(chat_id, pid):
    p = get_pending(pid)
    if not p:
        await bot.send_message(chat_id, "⚠️ این کارنامه پیدا نشد (قبلاً ارسال شده؟).")
        return
    rows = [
        [InlineKeyboardButton(text="✅ تایید و ارسال به کاربر", callback_data=f"final_send_{pid}")],
        [InlineKeyboardButton(text="✏️ ارسال متن سفارشی", callback_data=f"final_custom_{pid}")],
    ]
    await bot.send_message(
        chat_id,
        "👀 پیش‌نمایش نهایی کارنامه\n\nکاربر دقیقاً همین متن را دریافت می‌کند. اگر درست است «تایید» را بزنید؛ "
        "اگر نه، «ارسال متن سفارشی» را بزنید و متن دلخواه خود را بفرستید.",
    )
    await send_long(chat_id, build_final_text(p), reply_markup=with_nav(chat_id, rows))


@dp.callback_query(F.data.startswith("approve_"))
async def admin_approve_report(callback: CallbackQuery, state: FSMContext):
    """شروع ویزارد: نمره‌ی کل را ربات حساب کرده؛ ادمین تایید می‌کند یا دستی وارد می‌کند."""
    if not await require_admin(callback):
        return
    pid = int(callback.data.split("_")[1])
    p = get_pending(pid)
    if not p:
        await callback.answer("این کارنامه پیدا نشد (قبلاً ارسال شده؟)", show_alert=True)
        return
    if p.get("sub_id"):
        await sync_suggestion_message(callback.message, p["sub_id"])
        p = get_pending(pid) or p
    chat_id = callback.message.chat.id
    nav_enter(chat_id, "admin_total", "تکمیل کارنامه")
    ttype = p.get("test_type") or "mock"
    mx = overall_max(ttype)
    comp = p.get("computed_total")
    if comp is not None:
        await state.update_data(pending_id=pid)
        text = (f"🏅 نمره‌ی کل محاسبه‌شده: {fmt_num(comp)}/{mx} {overall_badge(comp, ttype)}\n\n"
                f"🧮 {p.get('total_note') or ''}\n\n{overall_hint(ttype)}\n\nاین نمره را تایید می‌کنید؟")
        rows = [
            [InlineKeyboardButton(text="✅ تایید این نمره", callback_data=f"total_ok_{pid}")],
            [InlineKeyboardButton(text="✏️ ورود دستی نمره", callback_data=f"total_manual_{pid}")],
        ]
    else:
        await state.set_state(AdminStates.waiting_for_total)
        await state.update_data(pending_id=pid)
        text = f"🏅 نمره‌ی کل آزمون را بفرستید (از {mx}).\nمثلاً: 30 یا 30/45\n\n{overall_hint(ttype)}"
        rows = []
    await callback.message.answer(text, reply_markup=with_nav(chat_id, rows))
    await refresh_reply_kb(chat_id)
    await callback.answer()


@dp.callback_query(F.data.startswith("total_ok_"))
async def admin_total_ok(callback: CallbackQuery, state: FSMContext):
    """ادمین نمره‌ی محاسبه‌شده‌ی ربات را تایید کرد."""
    if not await require_admin(callback):
        return
    pid = int(callback.data.split("_")[2])
    p = get_pending(pid)
    if not p or p.get("computed_total") is None:
        await callback.answer("نمره‌ی محاسبه‌شده پیدا نشد؛ آن را دستی وارد کنید.", show_alert=True)
        return
    score = p["computed_total"]
    tt = p.get("test_type") or "mock"
    update_pending(pid, total_score=score)
    await state.set_state(AdminStates.waiting_for_comment)
    await state.update_data(pending_id=pid)
    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    await callback.message.answer(
        f"✅ نمره‌ی کل ثبت شد: {fmt_num(score)}/{overall_max(tt)} {overall_badge(score, tt)}\n\n{COMMENT_PROMPT}",
        reply_markup=with_nav(callback.message.chat.id),
    )
    await callback.answer()


@dp.callback_query(F.data.startswith("total_manual_"))
async def admin_total_manual(callback: CallbackQuery, state: FSMContext):
    """ادمین نمره‌ی محاسبه‌شده را قبول ندارد و عدد را خودش وارد می‌کند."""
    if not await require_admin(callback):
        return
    pid = int(callback.data.split("_")[2])
    p = get_pending(pid)
    if not p:
        await callback.answer("این کارنامه پیدا نشد.", show_alert=True)
        return
    tt = p.get("test_type") or "mock"
    await state.set_state(AdminStates.waiting_for_total)
    await state.update_data(pending_id=pid)
    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    await callback.message.answer(
        f"✏️ نمره‌ی کل را دستی بفرستید (از {overall_max(tt)}).\nمثلاً: 30 یا 30/45\n\n{overall_hint(tt)}",
        reply_markup=with_nav(callback.message.chat.id),
    )
    await callback.answer()


@dp.message(AdminStates.waiting_for_total, F.text)
async def process_total_score(message: Message, state: FSMContext):
    data = await state.get_data()
    pid = data.get("pending_id")
    if not get_pending(pid):
        await state.clear()
        await message.answer("⚠️ این کارنامه پیدا نشد (قبلاً ارسال شده؟).")
        return
    p0 = get_pending(pid)
    tt = p0.get("test_type") or "mock"
    mx = overall_max(tt)
    score = parse_total_score(message.text, tt)
    if score is None:
        await message.answer(f"⚠️ نمره باید یک عدد بین 0 تا {mx} باشد (مثلاً 30 یا 30/45). دوباره بفرستید:", reply_markup=with_nav(message.chat.id))
        return
    update_pending(pid, total_score=score)
    await state.set_state(AdminStates.waiting_for_comment)
    await message.answer(
        f"✅ نمره‌ی کل ثبت شد: {fmt_num(score)}/{mx} {overall_badge(score, tt)}\n\n"
        "💬 حالا «نظر استاد» درباره‌ی نمره را بنویسید.\n"
        "این متن زیر نمره‌ی کل، با عنوان «تفسیر نمره شما توسط استاد» برای کاربر می‌آید.",
        reply_markup=with_nav(message.chat.id),
    )


async def ask_exercise(message: Message, idx):
    key, emoji, label = EXERCISES[idx]
    await message.answer(
        f"🏋️ تمرین {idx + 1} از {len(EXERCISES)}: {emoji} {label}\n\n"
        "میزان و توضیح این تمرین را بنویسید (مثلاً: روزانه ۲۰ دقیقه، ۵ روز در هفته).\n"
        "اگر این تمرین را نمی‌خواهید، بنویسید: -",
        reply_markup=with_nav(message.chat.id),
    )


@dp.message(AdminStates.waiting_for_comment, F.text)
async def process_teacher_comment(message: Message, state: FSMContext):
    data = await state.get_data()
    pid = data.get("pending_id")
    p = get_pending(pid)
    if not p:
        await state.clear()
        await message.answer("⚠️ این کارنامه پیدا نشد (قبلاً ارسال شده؟).")
        return
    update_pending(pid, teacher_comment=message.text.strip())
    if p.get("test_type") == "placement":
        await state.set_state(AdminStates.waiting_for_exercise)
        await state.update_data(ex_idx=0)
        await ask_exercise(message, 0)
    else:
        await state.clear()
        await show_final_preview(message.chat.id, pid)


@dp.message(AdminStates.waiting_for_exercise, F.text)
async def process_exercise(message: Message, state: FSMContext):
    data = await state.get_data()
    pid, idx = data.get("pending_id"), data.get("ex_idx", 0)
    p = get_pending(pid)
    if not p:
        await state.clear()
        await message.answer("⚠️ این کارنامه پیدا نشد (قبلاً ارسال شده؟).")
        return
    try:
        ex = json.loads(p.get("exercises_json") or "{}")
    except ValueError:
        ex = {}
    key = EXERCISES[idx][0]
    txt = message.text.strip()
    if txt == "-":
        ex.pop(key, None)
    else:
        ex[key] = txt
    update_pending(pid, exercises_json=json.dumps(ex, ensure_ascii=False))
    idx += 1
    if idx < len(EXERCISES):
        await state.update_data(ex_idx=idx)
        await ask_exercise(message, idx)
    else:
        await state.clear()
        await show_final_preview(message.chat.id, pid)


@dp.callback_query(F.data.startswith("final_send_"))
async def admin_final_send(callback: CallbackQuery):
    """تایید نهایی: کارنامه برای کاربر ارسال می‌شود."""
    if not await require_admin(callback):
        return
    pid = int(callback.data.split("_")[2])
    p = get_pending(pid)
    if not p:
        await callback.answer("این کارنامه پیدا نشد (قبلاً ارسال شده؟)", show_alert=True)
        return
    final = build_final_text(p)
    try:
        await send_long(
            p["user_id"], final,
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="عضویت در کانال", url=CHANNEL_LINK)]]),
        )
    except Exception as e:
        await callback.message.answer(f"❌ خطا در ارسال به کاربر: {e}")
        await callback.answer()
        return
    with db() as conn:
        conn.execute("INSERT INTO results (user_id, username, test_title, analysis) VALUES (?, ?, ?, ?)",
                     (p["user_id"], p["username"], p["test_title"], final))
        conn.execute("DELETE FROM pending_reports WHERE id = ?", (pid,))
        conn.commit()
    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    await callback.message.answer("✅ کارنامه برای کاربر ارسال شد.", reply_markup=get_main_reply_keyboard(callback.message.chat.id))
    await callback.answer()


@dp.callback_query(F.data.startswith("final_custom_"))
async def admin_final_custom(callback: CallbackQuery, state: FSMContext):
    """«متن سفارشی» روی پیش‌نمایش: متن جدید جایگزین کل کارنامه می‌شود و دوباره پیش‌نمایش می‌آید."""
    if not await require_admin(callback):
        return
    pid = int(callback.data.split("_")[2])
    if not get_pending(pid):
        await callback.answer("این کارنامه پیدا نشد (قبلاً ارسال شده؟)", show_alert=True)
        return
    await state.set_state(AdminStates.waiting_for_final_custom)
    await state.update_data(pending_id=pid)
    chat_id = callback.message.chat.id
    nav_enter(chat_id, "admin_report", "ارسال کارنامه")
    await callback.message.answer(
        "✏️ متن کامل کارنامه را بفرستید.\nاین متن جایگزین کل کارنامه‌ی فعلی می‌شود و بعد از ارسال، دوباره پیش‌نمایش را می‌بینید.",
        reply_markup=with_nav(chat_id),
    )
    await refresh_reply_kb(chat_id)
    await callback.answer()


@dp.message(AdminStates.waiting_for_final_custom, F.text)
async def process_final_custom(message: Message, state: FSMContext):
    data = await state.get_data()
    pid = data.get("pending_id")
    if not get_pending(pid):
        await state.clear()
        await message.answer("⚠️ این کارنامه پیدا نشد (قبلاً ارسال شده؟).")
        return
    update_pending(pid, final_text=message.text)
    await state.clear()
    await show_final_preview(message.chat.id, pid)


@dp.callback_query(F.data.startswith("custom_rep_"))
async def admin_start_custom_report(callback: CallbackQuery, state: FSMContext):
    """دکمه‌ی «ارسال متن سفارشی» روی کارنامه‌ی هوش مصنوعی یا بعد از بررسی دستی."""
    if not await require_admin(callback):
        return
    target_user_id = int(callback.data.split("_")[2])
    await state.set_state(AdminStates.waiting_for_custom_report)
    await state.update_data(target_user_id=target_user_id)
    chat_id = callback.message.chat.id
    nav_enter(chat_id, "admin_report", "ارسال کارنامه")
    await callback.message.answer(
        "✏️ متن کامل کارنامه را بفرستید. بعد از ارسال، پیش‌نمایش نهایی را می‌بینید و می‌توانید تایید کنید.",
        reply_markup=with_nav(chat_id),
    )
    await refresh_reply_kb(chat_id)
    await callback.answer()


@dp.message(AdminStates.waiting_for_custom_report, F.text)
async def process_admin_custom_report(message: Message, state: FSMContext):
    data = await state.get_data()
    target_user_id = data.get("target_user_id")
    with db() as conn:
        sub = conn.execute(
            "SELECT user_label, test_title, test_type FROM submissions WHERE user_id = ? ORDER BY id DESC LIMIT 1", (target_user_id,)
        ).fetchone()
        label, title, ttype = sub if sub else ("", "", "mock")
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO pending_reports (user_id, username, test_title, report, test_type, final_text) VALUES (?, ?, ?, ?, ?, ?)",
            (target_user_id, label, title, "", ttype, message.text),
        )
        pid = cur.lastrowid
        conn.commit()
    await state.clear()
    await show_final_preview(message.chat.id, pid)


@dp.message(StateFilter(
    AdminStates.waiting_for_total, AdminStates.waiting_for_comment, AdminStates.waiting_for_exercise,
    AdminStates.waiting_for_custom_report, AdminStates.waiting_for_final_custom,
))
async def wizard_text_only(message: Message):
    await message.answer("⚠️ فقط متن بفرستید (نه فایل، عکس یا ویس).", reply_markup=with_nav(message.chat.id))


@dp.callback_query(F.data.startswith("reject_"))
async def admin_reject_report(callback: CallbackQuery):
    if not await require_admin(callback):
        return
    try:
        target_user_id = int(callback.data.split("_")[1])
    except Exception:
        target_user_id = 0

    try:
        if target_user_id:
            await bot.send_message(
                chat_id=target_user_id,
                text="❌ متأسفانه کارنامه آزمون شما نیاز به ویرایش یا بازبینی مجدد دارد.",
                reply_markup=get_main_reply_keyboard(target_user_id),
            )
        try:
            await callback.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass
        await callback.message.answer("❌ وضعیت: رد شد")
    except Exception as e:
        await callback.answer(f"خطا: {e}", show_alert=True)
        return
    await callback.answer()


# ══════════════════════════════════════════════════════════════════
# [SECTION 11] ادمین: ورود با رمز و پنل اصلی
# ══════════════════════════════════════════════════════════════════
async def show_admin_panel(message: Message, edit=False):
    chat_id = message.chat.id
    nav_enter(chat_id, "admin", "پنل مدیریت")
    rows = [
        [InlineKeyboardButton(text="➕ ساخت آزمون جدید", callback_data="admin_create_manual")],
        [InlineKeyboardButton(text="✏️ مدیریت و حذف آزمون‌ها/سگمنت‌ها", callback_data="admin_manage_tests")],
        [InlineKeyboardButton(text="🧠 ویرایش پرامپت تصحیح", callback_data="admin_edit_prompt")],
        [InlineKeyboardButton(text="🤖 تغییر مدل Gemini", callback_data="admin_edit_model")],
        [InlineKeyboardButton(text="🔑 کلیدهای Gemini (سهمیه‌ی روزانه)", callback_data="admin_keys")],
        [InlineKeyboardButton(text="📚 تنظیم تمرین روزانه", callback_data="admin_practice")],
        [InlineKeyboardButton(text="📈 آمار و تمرین کاربران", callback_data="admin_stats")],
        [InlineKeyboardButton(text="🎟 دسترسی ماک کامل", callback_data="admin_mockaccess")],
        [InlineKeyboardButton(text="💾 پشتیبان‌گیری از دیتابیس", callback_data="admin_backup")],
        [InlineKeyboardButton(text="📢 ارسال نوتیفیکیشن", callback_data="admin_broadcast")],
        [InlineKeyboardButton(text="📊 مشاهده نتایج", callback_data="admin_view_results")],
        [InlineKeyboardButton(text="🗑 پاکسازی کل دیتابیس", callback_data="admin_clear_db")],
    ]
    with db() as conn:
        users_count = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    await show_screen(message, f"پنل مدیریت پیشرفته\n\n👥 کاربران ربات: {users_count} نفر", with_nav(chat_id, rows), edit)
    await refresh_reply_kb(chat_id)


@dp.callback_query(F.data == "admin_backup")
async def admin_backup(callback: CallbackQuery):
    """وضعیت پشتیبان‌گیری + گرفتن پشتیبان همین الان."""
    if not await require_admin(callback):
        return
    await callback.answer()
    chat_id = callback.message.chat.id
    nav_enter(chat_id, "admin_backup", "پشتیبان‌گیری")
    if not BACKUP_CHAT_ID:
        text = (
            "💾 پشتیبان‌گیری هنوز فعال نیست\n\n"
            "برای اینکه با هر دیپلوی آزمون‌ها پاک نشوند:\n"
            "1️⃣ در تلگرام یک «کانال خصوصی» بسازید.\n"
            "2️⃣ ربات را به‌عنوان «ادمین» به کانال اضافه کنید (با دسترسی ارسال پیام، ویرایش پیام‌ها و Pin messages).\n"
            "3️⃣ داخل کانال بنویسید: /id  ← ربات شناسه‌ی کانال را می‌فرستد (شبیه -1001234567890).\n"
            "4️⃣ در Render: Environment > یک متغیر جدید با نام BACKUP_CHAT_ID و مقدار همان شناسه، و بعد دیپلوی دوباره."
        )
    else:
        status = await callback.message.answer("⏳ در حال گرفتن پشتیبان...")
        ok = await backup_db_now("دستی توسط ادمین")
        when = time.strftime("%H:%M:%S", time.gmtime(backup_state["last_time"])) if backup_state["last_time"] else "-"
        text = (
            ("✅ پشتیبان گرفته شد" if ok else "❌ پشتیبان‌گیری ناموفق بود") + f"  (ساعت {when} UTC)\n\n"
            + (f"⚠️ {backup_state['last_error']}\n\n" if backup_state["last_error"] else "")
            + f"🔁 هر {BACKUP_INTERVAL} ثانیه، اگر دیتابیس تغییر کرده باشد خودکار پشتیبان گرفته می‌شود و موقع خاموش شدن ربات هم یک پشتیبان آخر گرفته می‌شود."
        )
        try:
            await status.delete()
        except Exception:
            pass
    await callback.message.answer(text, reply_markup=with_nav(chat_id))
    await refresh_reply_kb(chat_id)


@dp.channel_post(F.text == "/id")
async def channel_id_helper(message: Message):
    """داخل کانال بنویسید /id تا ربات شناسه‌ی کانال را بگوید (برای BACKUP_CHAT_ID)."""
    await message.answer(f"🆔 شناسه‌ی این کانال:\n{message.chat.id}\n\nاین عدد را در Render به‌عنوان BACKUP_CHAT_ID بگذارید.")


@dp.message(F.text == "/admin")
async def cmd_admin(message: Message, state: FSMContext):
    user_id = message.from_user.id
    with db() as conn:
        row = conn.execute("SELECT is_blocked FROM admins WHERE user_id = ?", (user_id,)).fetchone()

    if row and row[0] == 1:
        await message.answer("❌ دسترسی شما مسدود شده است.")
        return

    nav_reset(message.chat.id)
    if is_admin_user(user_id):
        await show_admin_panel(message)
    else:
        nav_enter(message.chat.id, "admin_login", "ورود ادمین")
        await message.answer("رمز عبور پنل ادمین را وارد کنید:", reply_markup=with_nav(message.chat.id))
        await refresh_reply_kb(message.chat.id)
        await state.set_state(AdminStates.waiting_for_password)


@dp.message(AdminStates.waiting_for_password)
async def process_admin_password(message: Message, state: FSMContext):
    user_id = message.from_user.id
    with db() as conn:
        row = conn.execute("SELECT failed_attempts FROM admins WHERE user_id = ?", (user_id,)).fetchone()
        failed = row[0] if row else 0

        if message.text == ADMIN_PASSWORD:
            conn.execute("INSERT OR REPLACE INTO admins (user_id, failed_attempts, is_blocked, is_admin) VALUES (?, 0, 0, 1)", (user_id,))
            conn.commit()
            ok = True
        else:
            failed += 1
            blocked = 1 if failed >= 3 else 0
            conn.execute("INSERT OR REPLACE INTO admins (user_id, failed_attempts, is_blocked, is_admin) VALUES (?, ?, ?, 0)", (user_id, failed, blocked))
            conn.commit()
            ok = False

    if ok:
        await state.clear()
        try:
            await message.delete()  # پاک کردن پیام حاوی رمز
        except Exception:
            pass
        await message.answer("ورود با موفقیت انجام شد!")
        nav_reset(message.chat.id)
        await show_admin_panel(message)
    elif failed >= 3:
        await state.clear()
        await message.answer("❌ رمز عبور ۳ بار به اشتباه وارد شد.")
    else:
        await message.answer("رمز عبور اشتباه است.")


@dp.callback_query(F.data == "admin_back_to_main")
async def admin_back_to_main(callback: CallbackQuery):
    if not await require_admin(callback):
        return
    await show_admin_panel(callback.message, edit=True)
    await callback.answer()


# ══════════════════════════════════════════════════════════════════
# [SECTION 12] ادمین: ویرایش پرامپت و تغییر مدل Gemini
# ══════════════════════════════════════════════════════════════════
# ---- 12-الف: ویرایش پرامپت تصحیح ----
@dp.callback_query(F.data == "admin_edit_prompt")
async def admin_edit_prompt(callback: CallbackQuery, state: FSMContext):
    """مرحله ۱: انتخاب اینکه پرامپت کدام نوع آزمون ویرایش شود."""
    if not await require_admin(callback):
        return
    chat_id = callback.message.chat.id
    nav_enter(chat_id, "admin_prompt", "ویرایش پرامپت")
    await state.clear()
    rows = [
        [InlineKeyboardButton(text=f"{TEST_TYPE_FA['placement']}  (سقف دقت {ACCURACY_MAX['placement']})", callback_data="prompt_type_placement")],
        [InlineKeyboardButton(text=f"{TEST_TYPE_FA['mock']}  (سقف دقت {ACCURACY_MAX['mock']})", callback_data="prompt_type_mock")],
        [InlineKeyboardButton(text=f"{TEST_TYPE_FA['practice']}  (فقط اشکالات ترجمه، بدون نمره)", callback_data="prompt_type_practice")],
    ]
    await callback.message.answer(
        "🧠 پرامپت تصحیح کدام نوع آزمون را می‌خواهید ویرایش کنید؟\n\n"
        "هر نوع پرامپت جدا دارد. اگر برای یک نوع پرامپت اختصاصی نگذاشته باشید، از پرامپت پیش‌فرض داخلی همان نوع استفاده می‌شود.",
        reply_markup=with_nav(chat_id, rows),
    )
    await refresh_reply_kb(chat_id)
    await callback.answer()


@dp.callback_query(F.data.startswith("prompt_type_"))
async def admin_pick_prompt_type(callback: CallbackQuery, state: FSMContext):
    """مرحله ۲: نمایش پرامپت فعلی آن نوع و گرفتن پرامپت جدید."""
    if not await require_admin(callback):
        return
    ptype = callback.data.split("_")[2]
    if ptype not in TEST_TYPE_FA:
        await callback.answer("نوع آزمون نامعتبر است.", show_alert=True)
        return
    chat_id = callback.message.chat.id
    await state.set_state(AdminStates.waiting_for_prompt)
    await state.update_data(prompt_type=ptype)
    current = get_prompt(ptype)
    own = bool(get_setting(prompt_key(ptype)))
    preview = current[:600] + ("..." if len(current) > 600 else "")
    await callback.message.answer(
        f"🧠 پرامپت {TEST_TYPE_FA[ptype]} ({len(current)} کاراکتر"
        f"{'، اختصاصی (آپلودشده)' if own else '، پیش‌فرض داخلی'}):\n\n{preview}\n\n"
        "──────────\n"
        "پرامپت جدید را بفرستید: در «یک پیام»، یا اگر از ۴۰۹۶ کاراکتر بلندتر است در «چند پیام پشت‌سرهم» (ربات خودش بخش‌ها را می‌چسباند)، یا به‌صورت فایل .txt.\n"
        "• برای برگشت به پرامپت پیش‌فرض داخلی بنویسید: default\n"
        "• برای لغو بنویسید: cancel",
        reply_markup=with_nav(chat_id),
    )
    await callback.answer()


async def apply_new_prompt(message: Message, state: FSMContext, new_prompt, from_file=False, source=None):
    data = await state.get_data()
    ptype = data.get("prompt_type")
    key = prompt_key(ptype)
    type_label = TEST_TYPE_FA.get(ptype, "مشترک")
    new_prompt = new_prompt.strip()

    if new_prompt.lower() == "cancel":
        await state.clear()
        await message.answer("لغو شد. پرامپت قبلی بدون تغییر ماند.")
        return

    if new_prompt.lower() == "default":
        del_setting(key)
        await state.clear()
        await message.answer(f"✅ پرامپت اختصاصی {type_label} حذف شد؛ از این به بعد پرامپت پیش‌فرض داخلی استفاده می‌شود.")
        return

    if len(new_prompt) < 30:
        await message.answer("⚠️ پرامپت خیلی کوتاه است (کمتر از ۳۰ کاراکتر). دوباره بفرستید، یا برای لغو بنویسید: cancel")
        return

    status = await message.answer("⏳ در حال ذخیره و تست اتصال به Gemini...")

    set_setting(key, new_prompt)
    await state.clear()
    saved_ok = (get_setting(key) == new_prompt)  # بررسی اینکه واقعاً ذخیره شده

    try:
        await gemini_call("Connection test: reply with the single word OK.", system_prompt=new_prompt, attempts=1)
        test_line = f"✅ تست Gemini موفق بود (کلید API و مدل «{get_model()}» درست کار می‌کنند)."
    except Exception as e:
        hint, raw = explain_gemini_error(e)
        test_line = (
            f"⚠️ پرامپت ذخیره شد ولی تست Gemini خطا داد:\n🔎 {hint}\n({raw[:300]})\n\n"
            "اگر خطا درباره‌ی مدل یا سهمیه است، از پنل ادمین > «تغییر مدل Gemini» مدل را عوض کنید."
        )

    warn = ""
    if not from_file and len(new_prompt) >= 3900:
        warn = "\n⚠️ پرامپت شما خیلی بلند است. تلگرام پیام‌های بالای ۴۰۹۶ کاراکتر را تکه‌تکه می‌کند و ممکن است فقط بخش اول ذخیره شده باشد. برای پرامپت‌های بلند، آن را به‌صورت فایل .txt بفرستید."

    preview = new_prompt[:300] + ("..." if len(new_prompt) > 300 else "")
    await status.edit_text(
        f"{'✅ پرامپت ' + type_label + ' ذخیره شد' if saved_ok else '❌ ذخیره ناموفق بود'} ({len(new_prompt)} کاراکتر{('، ' + source) if source else ('، از فایل' if from_file else '')})\n\n"
        f"{test_line}{warn}\n\nشروع پرامپت:\n{preview}",
        reply_markup=with_nav(message.chat.id),
    )


# ---------- پرامپت چندتکه: پیام‌های پشت‌سرهم جمع و بعد با هم ذخیره می‌شوند ----------
prompt_buffers = {}                                      # chat_id -> {"parts", "task", "state", "message"}
PROMPT_PART_WAIT = int(os.environ.get("PROMPT_PART_WAIT", "6"))   # ثانیه سکوت بعد از آخرین بخش، تا ذخیره‌ی خودکار


async def _finalize_prompt_buffer(chat_id, by_button=False):
    buf = prompt_buffers.pop(chat_id, None)
    if not buf:
        return
    task = buf.get("task")
    if task and by_button:
        task.cancel()
    cur = await buf["state"].get_state()
    if cur != AdminStates.waiting_for_prompt.state:   # ادمین از این صفحه رفته است
        return
    await apply_new_prompt(buf["message"], buf["state"], "\n".join(buf["parts"]), source=f"از {len(buf['parts'])} پیام")


async def _prompt_auto_finalize(chat_id):
    try:
        await asyncio.sleep(PROMPT_PART_WAIT)
    except asyncio.CancelledError:
        return
    await _finalize_prompt_buffer(chat_id)


@dp.message(AdminStates.waiting_for_prompt, F.text)
async def save_prompt(message: Message, state: FSMContext):
    chat_id = message.chat.id
    text = message.text
    buf = prompt_buffers.get(chat_id)
    if text.strip().lower() in ("cancel", "default"):
        if buf:
            if buf.get("task"):
                buf["task"].cancel()
            prompt_buffers.pop(chat_id, None)
        await apply_new_prompt(message, state, text)
        return
    if buf or len(text) >= 3500:      # پیام خیلی بلند = احتمالاً بخش اول یک پرامپت چندتکه
        if not buf:
            buf = prompt_buffers[chat_id] = {"parts": [], "task": None, "state": state, "message": message}
        buf["parts"].append(text)
        buf["message"] = message
        if buf["task"]:
            buf["task"].cancel()
        buf["task"] = asyncio.create_task(_prompt_auto_finalize(chat_id))
        background_tasks.add(buf["task"])
        buf["task"].add_done_callback(background_tasks.discard)
        total = sum(len(x) for x in buf["parts"])
        await message.answer(
            f"📥 بخش {len(buf['parts'])} دریافت شد (جمع تا الان: {total} کاراکتر).\n"
            f"اگر بخش دیگری هست همین حالا بفرستید؛ وگرنه بعد از {PROMPT_PART_WAIT} ثانیه خودکار ذخیره می‌شود، یا دکمه‌ی زیر را بزنید.",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="✅ تمام شد، ذخیره کن", callback_data="prompt_done")]]),
        )
        return
    await apply_new_prompt(message, state, text)


@dp.callback_query(AdminStates.waiting_for_prompt, F.data == "prompt_done")
async def prompt_done(callback: CallbackQuery, state: FSMContext):
    if not await require_admin(callback):
        return
    await callback.answer()
    await _finalize_prompt_buffer(callback.message.chat.id, by_button=True)


@dp.message(AdminStates.waiting_for_prompt, F.document)
async def save_prompt_file(message: Message, state: FSMContext):
    """پرامپت به‌صورت فایل .txt (برای پرامپت‌های بلندتر از ۴۰۹۶ کاراکتر)."""
    doc = message.document
    if not (doc.file_name or "").lower().endswith((".txt", ".md")):
        await message.answer("⚠️ فقط فایل متنی (.txt) قبول است. برای لغو بنویسید: cancel", reply_markup=with_nav(message.chat.id))
        return
    if (doc.file_size or 0) > 200 * 1024:
        await message.answer("⚠️ فایل خیلی بزرگ است (بیشتر از ۲۰۰ کیلوبایت). پرامپت را کوتاه‌تر کنید.", reply_markup=with_nav(message.chat.id))
        return
    try:
        raw = await download_bytes(doc.file_id)
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        await message.answer("⚠️ فایل باید با کدگذاری UTF-8 ذخیره شده باشد (در Notepad: Save As ← Encoding: UTF-8).", reply_markup=with_nav(message.chat.id))
        return
    except Exception as err:
        await message.answer(f"❌ دانلود فایل ناموفق بود: {str(err)[:200]}", reply_markup=with_nav(message.chat.id))
        return
    await apply_new_prompt(message, state, text, from_file=True)


@dp.message(AdminStates.waiting_for_prompt)
async def save_prompt_invalid(message: Message):
    await message.answer("⚠️ فقط متن یا فایل .txt بفرستید (نه عکس/ویس). برای لغو بنویسید: cancel")


# ---- 12-ب: تغییر مدل Gemini (انتخاب با دکمه) ----
# مدل‌هایی که برای تصحیح صوتی به درد نمی‌خورند (تولید صدا، تصویر، embedding و ...) در لیست نمایش داده نمی‌شوند.
SKIP_MODEL_WORDS = ("tts", "live", "image", "transcribe", "native-audio", "robotics", "computer-use", "embedding", "veo", "imagen",
                    "nano", "banana", "video", "lyria", "music", "audio", "aqa", "learnlm", "customtools")
FALLBACK_MODELS = ["gemini-3.5-flash-lite", "gemini-3.6-flash", "gemini-3.8-flash"]
MODEL_LIST_MAX = 20   # حداکثر تعداد مدل نمایش‌داده‌شده
MODEL_TIER_NAMES = {0: "⚡ Lite (سبک‌ترین و خلوت‌ترین)", 1: "🚀 Flash (متوسط)", 2: "💎 Pro (قوی‌تر، شلوغ‌تر)", 3: "🧩 سایر"}


def model_tier(name):
    """0 = lite، 1 = flash، 2 = pro، 3 = بقیه."""
    n = name.lower()
    if "lite" in n:
        return 0
    if "flash" in n:
        return 1
    if "pro" in n:
        return 2
    return 3


def model_sort_key(name):
    """از مدل‌های پایین‌تر/سبک‌تر به بالاتر: اول سطح (lite < flash < pro)، بعد نسخه‌ی قدیمی‌تر به جدیدتر. alias هایی مثل «-latest» آخر هر سطح."""
    m = re.search(r"gemini-(\d+(?:\.\d+)?)", name)
    version = float(m.group(1)) if m else 999.0
    return (model_tier(name), version, name)
_model_cache = {"t": 0.0, "models": []}  # لیست مدل‌ها ۵ دقیقه کش می‌شود تا هر بار از گوگل نپرسیم


async def get_selectable_models():
    """(لیست مدل‌ها، پیام خطا یا None). اگر لیست از گوگل نیامد، مدل‌های پیشنهادی برمی‌گردد."""
    import time
    now = time.time()
    if _model_cache["models"] and now - _model_cache["t"] < 300:
        return _model_cache["models"], None
    try:
        models = await list_gemini_models()
        models = sorted({m for m in models if not any(w in m for w in SKIP_MODEL_WORDS) and len("setmodel_" + m) <= 64}, key=model_sort_key)
        if not models:
            raise RuntimeError("لیست خالی بود")
        _model_cache.update(t=now, models=models)
        return models, None
    except Exception as e:
        return sorted(FALLBACK_MODELS, key=model_sort_key), str(e)[:150]


async def render_model_screen(message: Message, edit=True, notice=None, extra_rows=None):
    """صفحه‌ی انتخاب مدل: هر مدل یک دکمه؛ مدل فعال با ✅ مشخص است."""
    chat_id = message.chat.id
    models, err = await get_selectable_models()
    current = get_model()
    rows = []
    last_tier = None
    for name in models[:MODEL_LIST_MAX]:
        tier = model_tier(name)
        if tier != last_tier:   # عنوان هر سطح (دکمه‌ی غیرفعال)
            last_tier = tier
            rows.append([InlineKeyboardButton(text=f"── {MODEL_TIER_NAMES[tier]} ──", callback_data="noop_models")])
        mark = "✅ " if name == current else ""
        rows.append([InlineKeyboardButton(text=f"{mark}{name}", callback_data=f"setmodel_{name}")])
    rows.extend(extra_rows or [])
    rows.append([InlineKeyboardButton(text="🧪 تست همه‌ی مدل‌ها (ببین کدام کار می‌کند)", callback_data="models_test_all")])
    rows.append([InlineKeyboardButton(text=f"↩️ مدل پیش‌فرض ({DEFAULT_GEMINI_MODEL})", callback_data="setmodel_default")])

    text = (f"{notice}\n\n" if notice else "") + (
        f"🤖 مدل فعلی: {current}\n\n"
        "مدل‌ها از سبک‌تر و خلوت‌تر (بالا) به قوی‌تر (پایین) مرتب شده‌اند؛ مدل‌های تصویر و ویدیو نمایش داده نمی‌شوند.\n"
        "یکی از مدل‌ها را انتخاب کنید. مدل قبل از ذخیره تست می‌شود و اگر کار نکند ذخیره نمی‌شود."
    )
    if err:
        text += f"\n\n⚠️ لیست مدل‌ها از گوگل گرفته نشد ({err}). مدل‌های پیشنهادی نمایش داده شد."
    await show_screen(message, text, with_nav(chat_id, rows), edit)


@dp.callback_query(F.data == "admin_edit_model")
async def admin_edit_model(callback: CallbackQuery, state: FSMContext):
    if not await require_admin(callback):
        return
    await callback.answer()
    await state.clear()
    chat_id = callback.message.chat.id
    nav_enter(chat_id, "admin_model", "تغییر مدل")
    status = await callback.message.answer("⏳ در حال گرفتن لیست مدل‌های در دسترس...")
    await render_model_screen(status, edit=True)
    await refresh_reply_kb(chat_id)


@dp.callback_query(F.data.startswith("setmodel_"))
async def pick_model(callback: CallbackQuery):
    """انتخاب مدل با دکمه: اول تست، و فقط اگر کار کرد ذخیره می‌شود."""
    if not await require_admin(callback):
        return
    name = callback.data[len("setmodel_"):]

    if name == "default":
        del_setting("gemini_model")
        await callback.answer("مدل به پیش‌فرض برگشت")
        await render_model_screen(callback.message, edit=True, notice=f"✅ مدل به پیش‌فرض برگشت: {DEFAULT_GEMINI_MODEL}")
        return

    if name == get_model():
        await callback.answer("این مدل همین الان فعال است ✅")
        return

    await callback.answer(f"⏳ در حال تست {name} ...")
    try:
        await gemini_call("Connection test: reply with the single word OK.", model=name, attempts=1)
    except Exception as e:
        hint, raw = explain_gemini_error(e)
        await render_model_screen(
            callback.message, edit=True,
            notice=f"❌ مدل {name} کار نکرد و ذخیره نشد.\n🔎 علت: {hint}\n({raw[:200]})",
            extra_rows=[[InlineKeyboardButton(text=f"⚠️ فعال‌سازی {name} بدون تست", callback_data=f"usemodel_{name}")]],
        )
        return

    set_setting("gemini_model", name)
    await render_model_screen(
        callback.message, edit=True,
        notice=f"✅ مدل تست شد و ذخیره شد: {name}\nاز این به بعد تصحیح‌ها با این مدل انجام می‌شود.",
    )


@dp.callback_query(F.data.startswith("usemodel_"))
async def use_model(callback: CallbackQuery):
    """فعال‌سازی مستقیم مدل (بعد از تست موفق، یا به‌صورت دستی بدون تست)."""
    if not await require_admin(callback):
        return
    name = callback.data[len("usemodel_"):]
    set_setting("gemini_model", name)
    await callback.answer("✅ فعال شد")
    await render_model_screen(callback.message, edit=True, notice=f"✅ مدل فعال شد: {name}")


@dp.callback_query(F.data == "models_list")
async def models_list(callback: CallbackQuery):
    if not await require_admin(callback):
        return
    await callback.answer()
    await render_model_screen(callback.message, edit=True)


@dp.callback_query(F.data == "models_test_all")
async def models_test_all(callback: CallbackQuery):
    """همه‌ی مدل‌های لیست را یکی‌یکی تست می‌کند و علت خطای هر کدام را نشان می‌دهد."""
    if not await require_admin(callback):
        return
    await callback.answer("⏳ تست مدل‌ها شروع شد...")
    chat_id = callback.message.chat.id
    models, _err = await get_selectable_models()
    names = models[:12]
    lines, ok, fails = [], [], []
    for name in names:
        await show_screen(callback.message, "🧪 در حال تست مدل‌ها...\n\n" + "\n".join(lines + [f"⏳ {name}"]), with_nav(chat_id), edit=True)
        try:
            await asyncio.wait_for(gemini_call("Reply with the single word OK.", model=name, attempts=1), timeout=45)
            ok.append(name)
            lines.append(f"✅ {name}")
        except Exception as e:
            hint, _raw = explain_gemini_error(e)
            fails.append(hint)
            lines.append(f"❌ {name} — {hint}")
        await asyncio.sleep(0.3)

    summary = ""
    if not ok and fails:
        if len(set(fails)) == 1:
            summary = (f"\n\n⚠️ هیچ مدلی کار نکرد و همه یک علت دادند: «{fails[0]}».\n"
                       "یعنی مشکل از خود کلید/سهمیه/حساب گوگل است، نه از یک مدل خاص.")
        else:
            summary = "\n\n⚠️ هیچ مدلی کار نکرد (علت‌ها متفاوت است؛ بالا را ببینید)."
    rows = [[InlineKeyboardButton(text=f"✅ استفاده از {n}", callback_data=f"usemodel_{n}")] for n in ok[:6]]
    rows.append([InlineKeyboardButton(text="🔄 تست دوباره", callback_data="models_test_all")])
    rows.append([InlineKeyboardButton(text="📋 لیست مدل‌ها", callback_data="models_list")])
    await show_screen(
        callback.message,
        "🧪 نتیجه‌ی تست مدل‌ها\n\n" + "\n".join(lines) + summary + "\n\nℹ️ هر تست یک درخواست کوچک است و از سهمیه‌ی روزانه‌ی کلیدتان کم می‌شود.",
        with_nav(chat_id, rows), edit=True,
    )


# ---------- مدیریت کلیدهای Gemini ----------
async def render_keys_screen(message: Message, edit=True, notice=None):
    chat_id = message.chat.id
    keys = all_gemini_keys()
    now = time.time()
    lines = ["🔑 کلیدهای Gemini (هر کلید یک حساب/پروژه با سهمیه‌ی روزانه‌ی جدا)", ""]
    if notice:
        lines += [notice, ""]
    rows = []
    for it in keys:
        active = it["fp"] == _active_key["fp"]
        exh = now - key_exhausted.get(it["fp"], 0) < KEY_COOLDOWN
        status = "🟢 فعال" if active else ("⚠️ سهمیه‌ی روزانه تمام شده" if exh else "⚪ آماده")
        lines.append(f"{status}   {it['mask']}  — {it['label'] or 'کلید'} ({'Render' if it['source'] == 'env' else 'اضافه‌شده در ربات'})")
        r = []
        if not active:
            r.append(InlineKeyboardButton(text=f"✅ استفاده از {it['mask']}", callback_data=f"usekey_{it['fp']}"))
        if it["source"] == "db":
            r.append(InlineKeyboardButton(text=f"🗑 حذف {it['mask']}", callback_data=f"delkey_{it['fp']}"))
        if r:
            rows.append(r)
    lines.append(f"\n🔁 تعویض خودکار وقتی سهمیه‌ی روزانه تمام شد: {'روشن ✅' if auto_switch_enabled() else 'خاموش ❌'}")
    if len(keys) < 2:
        lines.append("ℹ️ فقط یک کلید دارید؛ برای تعویض، یک کلید دیگر اضافه کنید.")
    rows.append([InlineKeyboardButton(text="➕ افزودن کلید جدید", callback_data="addkey")])
    rows.append([InlineKeyboardButton(text="🧪 تست کلید فعال", callback_data="keytest"),
                 InlineKeyboardButton(text=f"🔁 تعویض خودکار: {'خاموش کن' if auto_switch_enabled() else 'روشن کن'}", callback_data="keyauto")])
    await show_screen(message, "\n".join(lines), with_nav(chat_id, rows), edit)


@dp.callback_query(F.data == "admin_keys")
async def admin_keys(callback: CallbackQuery):
    if not await require_admin(callback):
        return
    chat_id = callback.message.chat.id
    nav_enter(chat_id, "admin_keys", "کلیدهای Gemini")
    await callback.answer()
    await render_keys_screen(callback.message, edit=False)
    await refresh_reply_kb(chat_id)


@dp.callback_query(F.data.startswith("usekey_"))
async def use_key(callback: CallbackQuery):
    if not await require_admin(callback):
        return
    fp = callback.data[len("usekey_"):]
    item = next((k for k in all_gemini_keys() if k["fp"] == fp), None)
    if not item:
        await callback.answer("این کلید پیدا نشد.", show_alert=True)
        return
    _use_key(item)
    key_exhausted.pop(fp, None)
    await callback.answer("✅ فعال شد")
    await render_keys_screen(callback.message, edit=True, notice=f"✅ کلید {item['mask']} فعال شد.")


@dp.callback_query(F.data.startswith("delkey_"))
async def del_key(callback: CallbackQuery):
    if not await require_admin(callback):
        return
    fp = callback.data[len("delkey_"):]
    lst = db_gemini_keys()
    keep = [x for x in lst if _key_fp(x["key"]) != fp]
    if len(keep) == len(lst):
        await callback.answer("این کلید پیدا نشد.", show_alert=True)
        return
    set_setting("gemini_extra_keys", json.dumps(keep, ensure_ascii=False))
    if _active_key["fp"] == fp:
        first = all_gemini_keys()[0]
        _use_key(first)
    await callback.answer("🗑 حذف شد")
    await render_keys_screen(callback.message, edit=True, notice="🗑 کلید حذف شد.")


@dp.callback_query(F.data == "keyauto")
async def key_auto(callback: CallbackQuery):
    if not await require_admin(callback):
        return
    set_setting("gemini_auto_switch", "0" if auto_switch_enabled() else "1")
    await callback.answer()
    await render_keys_screen(callback.message, edit=True)


@dp.callback_query(F.data == "addkey")
async def add_key(callback: CallbackQuery, state: FSMContext):
    if not await require_admin(callback):
        return
    await state.set_state(AdminStates.waiting_for_api_key)
    await callback.answer()
    await callback.message.answer(
        "🔑 کلید API جدید Gemini را بفرستید (از aistudio.google.com ← Get API key؛ بهتر است از یک اکانت/پروژه‌ی دیگر باشد).\n\n"
        "🔒 ربات پیام شما را بلافاصله پاک می‌کند و کلید را فقط با چهار رقم آخرش نشان می‌دهد.\n"
        "برای لغو بنویسید: cancel",
        reply_markup=with_nav(callback.message.chat.id),
    )


@dp.message(AdminStates.waiting_for_api_key, F.text)
async def save_api_key(message: Message, state: FSMContext):
    key = message.text.strip()
    try:
        await message.delete()   # کلید توی چت نماند
    except Exception:
        pass
    if key.lower() == "cancel":
        await state.clear()
        await message.answer("لغو شد.", reply_markup=with_nav(message.chat.id))
        return
    if not re.fullmatch(r"[A-Za-z0-9_\-]{20,}", key):
        await message.answer("⚠️ این شبیه یک کلید API نیست. دوباره بفرستید، یا برای لغو بنویسید: cancel")
        return
    if any(k["key"] == key for k in all_gemini_keys()):
        await message.answer("ℹ️ این کلید از قبل ثبت شده است.", reply_markup=with_nav(message.chat.id))
        await state.clear()
        return
    status = await message.answer("⏳ در حال تست کلید...")
    warn = ""
    try:
        tmp = genai.Client(api_key=key)
        await asyncio.wait_for(tmp.aio.models.generate_content(model=get_model(), contents="Reply with the single word OK."), timeout=40)
    except Exception as e:
        hint, raw = explain_gemini_error(e)
        low = raw.lower()
        if ("api key" in low and ("not valid" in low or "invalid" in low)) or "api_key_invalid" in low:
            await safe_edit(status, f"❌ این کلید نامعتبر است و ذخیره نشد:\n{hint}\nدوباره بفرستید، یا برای لغو بنویسید: cancel")
            return
        warn = f"\n⚠️ کلید ثبت شد ولی تست یک خطا داد: {hint}"
    lst = db_gemini_keys()
    lst.append({"key": key, "label": f"کلید {len(env_gemini_keys()) + len(lst) + 1}"})
    set_setting("gemini_extra_keys", json.dumps(lst, ensure_ascii=False))
    await state.clear()
    await render_keys_screen(status, edit=True, notice=f"✅ کلید جدید (…{key[-4:]}) اضافه شد." + warn)


@dp.callback_query(F.data == "keytest")
async def key_test(callback: CallbackQuery):
    if not await require_admin(callback):
        return
    await callback.answer("⏳ در حال تست...")
    try:
        await asyncio.wait_for(gemini.aio.models.generate_content(model=get_model(), contents="Reply with the single word OK."), timeout=40)
        notice = f"✅ کلید فعال سالم است و مدل «{get_model()}» جواب داد."
    except Exception as e:
        hint, raw = explain_gemini_error(e)
        notice = f"❌ کلید فعال خطا داد:\n🔎 {hint}\n({raw[:200]})"
    await render_keys_screen(callback.message, edit=True, notice=notice)


# ---------- تنظیمات تمرین روزانه + دسترسی ماک کامل (پنل ادمین) ----------
async def render_practice_screen(message: Message, edit=True, notice=None):
    chat_id = message.chat.id
    lim = practice_limit()
    text = (
        "📚 تنظیمات تمرین روزانه\n\n"
        + (f"{notice}\n\n" if notice else "")
        + f"🔢 سقف روزانه: هر کاربر روزی {lim} دیالوگ" + (" (غیرفعال)" if lim == 0 else "") + "\n"
        f"🕛 روز جدید ساعت ۰۰:۰۰ به وقت {TZ_NAME} شروع می‌شود.\n\n"
        "با دکمه‌ها سقف «عمومی» روزانه را کم یا زیاد کنید (صفر = غیرفعال).\n"
        "برای تغییر سقف فقط یک کاربر، از «آمار و سقف هر کاربر» وارد صفحه‌ی همان کاربر شوید:"
    )
    rows = [[InlineKeyboardButton(text="➖ کم کن", callback_data="practice_dec"),
             InlineKeyboardButton(text="➕ زیاد کن", callback_data="practice_inc")],
            [InlineKeyboardButton(text="📈 آمار و سقف هر کاربر", callback_data="admin_stats")]]
    await show_screen(message, text, with_nav(chat_id, rows), edit)


@dp.callback_query(F.data == "admin_practice")
async def admin_practice(callback: CallbackQuery):
    if not await require_admin(callback):
        return
    chat_id = callback.message.chat.id
    nav_enter(chat_id, "admin_practice", "تمرین روزانه")
    await callback.answer()
    await render_practice_screen(callback.message, edit=False)
    await refresh_reply_kb(chat_id)


@dp.callback_query(F.data.in_({"practice_inc", "practice_dec"}))
async def practice_change(callback: CallbackQuery):
    if not await require_admin(callback):
        return
    lim = practice_limit() + (1 if callback.data == "practice_inc" else -1)
    lim = max(0, min(PRACTICE_LIMIT_MAX, lim))
    set_setting("practice_daily_limit", str(lim))
    await callback.answer()
    await render_practice_screen(callback.message, edit=True, notice=f"✅ سقف روزانه شد {lim}.")


async def render_mock_access_screen(message: Message, edit=True, notice=None):
    chat_id = message.chat.id
    with db() as conn:
        rows_db = conn.execute(
            "SELECT a.user_id, u.username FROM mock_access a LEFT JOIN users u ON u.user_id = a.user_id ORDER BY a.granted_at DESC LIMIT 40"
        ).fetchall()
    lines = ["🎟 دسترسی ماک کامل", ""]
    if notice:
        lines += [notice, ""]
    lines.append(f"👥 کاربران دارای دسترسی: {len(rows_db)}")
    rows = []
    for uid, uname in rows_db:
        name = f"@{uname}" if uname else str(uid)
        lines.append(f"• {name}  ({uid})")
        rows.append([InlineKeyboardButton(text=f"🚫 لغو دسترسی {name}", callback_data=f"mockrev_{uid}")])
    if not rows_db:
        lines.append("هنوز به کسی دسترسی داده نشده است.")
    rows.append([InlineKeyboardButton(text="➕ دادن دسترسی به یک کاربر", callback_data="mockadd")])
    await show_screen(message, "\n".join(lines), with_nav(chat_id, rows), edit)


@dp.callback_query(F.data == "admin_mockaccess")
async def admin_mockaccess(callback: CallbackQuery):
    if not await require_admin(callback):
        return
    chat_id = callback.message.chat.id
    nav_enter(chat_id, "admin_mockaccess", "دسترسی ماک کامل")
    await callback.answer()
    await render_mock_access_screen(callback.message, edit=False)
    await refresh_reply_kb(chat_id)


@dp.callback_query(F.data.startswith("mockrev_"))
async def mock_revoke(callback: CallbackQuery):
    if not await require_admin(callback):
        return
    uid = int(callback.data.split("_")[1])
    with db() as conn:
        conn.execute("DELETE FROM mock_access WHERE user_id = ?", (uid,))
        conn.commit()
    await callback.answer("🚫 لغو شد")
    await render_mock_access_screen(callback.message, edit=True, notice="🚫 دسترسی لغو شد.")


@dp.callback_query(F.data == "mockadd")
async def mock_add(callback: CallbackQuery, state: FSMContext):
    if not await require_admin(callback):
        return
    await state.set_state(AdminStates.waiting_for_mock_user)
    await callback.answer()
    await callback.message.answer(
        "➕ یوزرنیم (مثل @ali) یا آیدی عددی کاربر را بفرستید.\n"
        "(یوزرنیم فقط برای کاربرانی پیدا می‌شود که ربات را شروع کرده‌اند.)\n"
        "برای لغو بنویسید: cancel",
        reply_markup=with_nav(callback.message.chat.id),
    )


@dp.message(AdminStates.waiting_for_mock_user, F.text)
async def mock_add_user(message: Message, state: FSMContext):
    raw = message.text.strip()
    if raw.lower() == "cancel":
        await state.clear()
        await message.answer("لغو شد.", reply_markup=with_nav(message.chat.id))
        return
    key = raw.lstrip("@").strip()
    uid = None
    with db() as conn:
        if key.isdigit():
            uid = int(key)
        else:
            row = conn.execute("SELECT user_id FROM users WHERE lower(username) = lower(?)", (key,)).fetchone()
            uid = row[0] if row else None
        if uid is None:
            await message.answer("⚠️ این کاربر پیدا نشد. او باید حداقل یک بار ربات را شروع کرده باشد؛ یا آیدی عددی‌اش را بفرستید. (برای لغو: cancel)")
            return
        conn.execute("INSERT OR IGNORE INTO mock_access (user_id, granted_at) VALUES (?, ?)", (uid, time.time()))
        conn.commit()
    await state.clear()
    mock_notified.discard(uid)
    await render_mock_access_screen(message, edit=False, notice=f"✅ دسترسی ماک کامل برای {raw} فعال شد.")


# ---------- آمار و تمرین کاربران + سقف روزانه‌ی هر کاربر (پنل ادمین) ----------
STATS_PAGE_SIZE = 15


def _day_str(ts):
    return datetime.datetime.fromtimestamp(ts, LOCAL_TZ).strftime("%Y-%m-%d")


def _user_name(uid, uname):
    return f"@{uname}" if uname else str(uid)


async def render_stats_screen(message: Message, page=0, edit=True):
    """لیست کاربران، مرتب‌شده بر اساس تعداد تمرین. با زدن روی هر کاربر، جزئیات و روزهای تمرینش نمایش داده می‌شود."""
    chat_id = message.chat.id
    nav_enter(chat_id, "admin_stats", "آمار کاربران")
    today0 = day_start_ts()
    with db() as conn:
        users = conn.execute(
            "SELECT u.user_id, u.username, "
            "(SELECT COUNT(*) FROM practice_log p WHERE p.user_id = u.user_id) AS total, "
            "(SELECT COUNT(*) FROM practice_log p WHERE p.user_id = u.user_id AND p.ts >= ?) AS today, "
            "(SELECT COUNT(DISTINCT CAST((p.ts + ?) / 86400 AS INTEGER)) FROM practice_log p WHERE p.user_id = u.user_id) AS days, "
            "EXISTS(SELECT 1 FROM blocked_users b WHERE b.user_id = u.user_id) AS blk "
            "FROM users u ORDER BY total DESC, u.user_id",
            (today0, datetime.datetime.now(LOCAL_TZ).utcoffset().total_seconds()),
        ).fetchall()
        all_practice = conn.execute("SELECT COUNT(*) FROM practice_log").fetchone()[0]
        active_today = conn.execute("SELECT COUNT(DISTINCT user_id) FROM practice_log WHERE ts >= ?", (today0,)).fetchone()[0]
    pages = max(1, -(-len(users) // STATS_PAGE_SIZE))
    page = max(0, min(page, pages - 1))
    chunk = users[page * STATS_PAGE_SIZE:(page + 1) * STATS_PAGE_SIZE]
    text = (
        "📈 آمار استفاده‌ی کاربران از ربات\n\n"
        f"👥 کل کاربران: {len(users)}\n"
        f"📚 کل دیالوگ‌های تمرین‌شده: {all_practice}\n"
        f"🟢 کاربران فعال امروز: {active_today}\n"
        f"🚫 کاربران مسدودشده: {sum(1 for r in users if r[5])}\n"
        f"🔢 سقف عمومی روزانه: {practice_limit()} دیالوگ\n\n"
        "روی هر کاربر بزنید تا روزهای تمرین و سقف روزانه‌اش را ببینید/تغییر دهید.\n"
        f"(صفحه‌ی {page + 1} از {pages}؛ مرتب‌شده بر اساس بیشترین تمرین)"
    )
    rows = []
    for uid, uname, total, today, days, blk in chunk:
        mark = ("🚫 " if blk else "") + ("⚙️ " if user_limit_override(uid) is not None else "")
        rows.append([InlineKeyboardButton(
            text=f"{mark}{_user_name(uid, uname)} · {total} تمرین · {days} روز · امروز {today}",
            callback_data=f"ustat_u_{uid}",
        )])
    nav_btns = []
    if page > 0:
        nav_btns.append(InlineKeyboardButton(text="⬅️ قبلی", callback_data=f"ustat_p_{page - 1}"))
    if page < pages - 1:
        nav_btns.append(InlineKeyboardButton(text="بعدی ➡️", callback_data=f"ustat_p_{page + 1}"))
    if nav_btns:
        rows.append(nav_btns)
    await show_screen(message, text, with_nav(chat_id, rows), edit)


async def render_user_stats(message: Message, uid, edit=True, notice=None):
    """جزئیات یک کاربر: تعداد تمرین، روزهای تمرین، تعداد آزمون‌ها و سقف روزانه‌ی او (با دکمه‌ی کم/زیاد)."""
    chat_id = message.chat.id
    nav_enter(chat_id, f"admin_stat_user:{uid}", "آمار کاربر")
    with db() as conn:
        u = conn.execute("SELECT username, joined_at FROM users WHERE user_id = ?", (uid,)).fetchone()
        ts_rows = conn.execute("SELECT ts FROM practice_log WHERE user_id = ? ORDER BY ts DESC", (uid,)).fetchall()
        by_type = dict(conn.execute("SELECT test_type, COUNT(*) FROM submissions WHERE user_id = ? GROUP BY test_type", (uid,)).fetchall())
        graded = conn.execute(
            "SELECT COUNT(*) FROM ai_segment_results r JOIN submissions s ON s.id = r.submission_id "
            "WHERE s.user_id = ? AND s.test_type = 'practice'", (uid,)).fetchone()[0]
    if not u:
        await render_stats_screen(message, 0, edit)
        return
    per_day = {}
    for (ts,) in ts_rows:
        d = _day_str(ts)
        per_day[d] = per_day.get(d, 0) + 1
    today = _day_str(time.time())
    ov = user_limit_override(uid)
    lim = practice_limit(uid)
    blocked = is_user_blocked(uid)
    lines = [f"👤 {_user_name(uid, u[0])}  (🆔 {uid})", f"📅 عضویت: {str(u[1])[:10]}",
             "🚫 وضعیت: مسدود (کاربر نمی‌تواند از ربات استفاده کند)" if blocked else "🟢 وضعیت: فعال", ""]
    if notice:
        lines += [notice, ""]
    lines += [
        f"🔢 سقف روزانه‌ی این کاربر: {lim}" + (" (اختصاصی ⚙️)" if ov is not None else " (همان سقف عمومی)") + (" — غیرفعال" if lim == 0 else ""),
        f"📊 امروز: {per_day.get(today, 0)} از {lim} دیالوگ",
        "",
        f"📚 کل دیالوگ‌های تمرین روزانه: {len(ts_rows)} (در {len(per_day)} روز مختلف)",
        f"🤖 سگمنت‌های تصحیح‌شده با هوش مصنوعی در تمرین: {graded}",
        f"🎯 تعیین سطح: {by_type.get('placement', 0)}   📝 ماک کامل: {by_type.get('mock', 0)}",
        "",
        "🗓 روزهای تمرین (۳۰ روز آخرِ فعال، به وقت " + TZ_NAME + "):",
    ]
    if per_day:
        for d, c in list(per_day.items())[:30]:
            lines.append(f"• {d} — {c} دیالوگ")
    else:
        lines.append("هنوز تمرینی ثبت نشده است.")
    rows = [[InlineKeyboardButton(text="➖ کم کردن سقف", callback_data=f"ulim_{uid}_dec"),
             InlineKeyboardButton(text="➕ زیاد کردن سقف", callback_data=f"ulim_{uid}_inc")]]
    if ov is not None:
        rows.append([InlineKeyboardButton(text="↩️ برگشت به سقف عمومی", callback_data=f"ulim_{uid}_reset")])
    rows.append([InlineKeyboardButton(text="✅ رفع مسدودی کاربر" if blocked else "🚫 مسدود کردن کاربر (بستن کامل دسترسی)",
                                      callback_data=f"ublk_{uid}_{'off' if blocked else 'on'}")])
    await show_screen(message, "\n".join(lines), with_nav(chat_id, rows), edit)


@dp.callback_query(F.data == "admin_stats")
async def admin_stats(callback: CallbackQuery):
    if not await require_admin(callback):
        return
    await callback.answer()
    await render_stats_screen(callback.message, 0, edit=True)
    await refresh_reply_kb(callback.message.chat.id)


@dp.callback_query(F.data.startswith("ustat_p_"))
async def admin_stats_page(callback: CallbackQuery):
    if not await require_admin(callback):
        return
    await callback.answer()
    await render_stats_screen(callback.message, int(callback.data.split("_")[2]), edit=True)


@dp.callback_query(F.data.startswith("ustat_u_"))
async def admin_user_stats(callback: CallbackQuery):
    if not await require_admin(callback):
        return
    await callback.answer()
    await render_user_stats(callback.message, int(callback.data.split("_")[2]), edit=True)
    await refresh_reply_kb(callback.message.chat.id)


@dp.callback_query(F.data.startswith("ublk_"))
async def admin_user_block(callback: CallbackQuery):
    """مسدود کردن کامل یک کاربر یا رفع مسدودی او. ادمین‌ها قابل مسدود شدن نیستند."""
    if not await require_admin(callback):
        return
    _, uid, op = callback.data.split("_")
    uid = int(uid)
    if op == "on":
        if is_admin_user(uid):
            await callback.answer("ادمین‌ها را نمی‌شود مسدود کرد.", show_alert=True)
            return
        with db() as conn:
            conn.execute("INSERT OR IGNORE INTO blocked_users (user_id) VALUES (?)", (uid,))
            conn.commit()
        notice = "🚫 این کاربر مسدود شد؛ دیگر هیچ پیام یا دکمه‌ای از او پردازش نمی‌شود."
    else:
        with db() as conn:
            conn.execute("DELETE FROM blocked_users WHERE user_id = ?", (uid,))
            conn.commit()
        _blocked_notice_at.pop(uid, None)
        notice = "✅ مسدودی این کاربر برداشته شد."
    await callback.answer()
    await render_user_stats(callback.message, uid, edit=True, notice=notice)


@dp.callback_query(F.data.startswith("ulim_"))
async def admin_user_limit(callback: CallbackQuery):
    """کم/زیاد کردن سقف روزانه‌ی تمرین فقط برای همین کاربر (یا برگشت به سقف عمومی)."""
    if not await require_admin(callback):
        return
    _, uid, op = callback.data.split("_")
    uid = int(uid)
    if op == "reset":
        with db() as conn:
            conn.execute("DELETE FROM practice_limits WHERE user_id = ?", (uid,))
            conn.commit()
        notice = "↩️ این کاربر دوباره از سقف عمومی استفاده می‌کند."
    else:
        new = max(0, min(PRACTICE_LIMIT_MAX, practice_limit(uid) + (1 if op == "inc" else -1)))
        with db() as conn:
            conn.execute("INSERT OR REPLACE INTO practice_limits (user_id, daily_limit) VALUES (?, ?)", (uid, new))
            conn.commit()
        notice = f"✅ سقف روزانه‌ی این کاربر شد {new}."
    await callback.answer()
    await render_user_stats(callback.message, uid, edit=True, notice=notice)


# ══════════════════════════════════════════════════════════════════
# [SECTION 13] ادمین: پیام همگانی
# ══════════════════════════════════════════════════════════════════
@dp.callback_query(F.data == "admin_broadcast")
async def admin_broadcast_start(callback: CallbackQuery, state: FSMContext):
    if not await require_admin(callback):
        return
    await state.set_state(AdminStates.waiting_for_broadcast_message)
    chat_id = callback.message.chat.id
    nav_enter(chat_id, "admin_broadcast", "پیام همگانی")
    await callback.message.answer("📢 متن پیام همگانی را بفرستید:", reply_markup=with_nav(chat_id))
    await refresh_reply_kb(chat_id)
    await callback.answer()


@dp.message(AdminStates.waiting_for_broadcast_message, F.text)
async def process_broadcast_message(message: Message, state: FSMContext):
    broadcast_text = message.text
    await state.clear()
    status_msg = await message.answer("⏳ در حال ارسال...")
    with db() as conn:
        users = conn.execute("SELECT user_id FROM users WHERE user_id NOT IN (SELECT user_id FROM blocked_users)").fetchall()

    success_count = 0
    for user in users:
        try:
            await bot.send_message(chat_id=user[0], text=f"🔔 اطلاعیه جدید:\n\n{broadcast_text}")
            success_count += 1
            await asyncio.sleep(0.05)
        except Exception:
            pass

    await status_msg.edit_text(f"✅ ارسال به {success_count} کاربر انجام شد.")
    await show_admin_panel(message)


# ══════════════════════════════════════════════════════════════════
# [SECTION 14] ادمین: ساخت آزمون و سگمنت
#   مسیر: نوع آزمون > عنوان > (زبان > صوت > راهنما) × تعداد سگمنت > پایان
# ══════════════════════════════════════════════════════════════════
@dp.callback_query(F.data == "admin_create_manual")
async def admin_create_manual(callback: CallbackQuery, state: FSMContext):
    if not await require_admin(callback):
        return
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="تعیین سطح", callback_data="type_placement"),
         InlineKeyboardButton(text="ماک کامل", callback_data="type_mock")],
        [InlineKeyboardButton(text="📚 تمرین روزانه", callback_data="type_practice")],
    ])
    chat_id = callback.message.chat.id
    nav_enter(chat_id, "admin_new_test", "ساخت آزمون")
    await callback.message.answer("نوع آزمون را انتخاب کنید:", reply_markup=with_nav(chat_id, keyboard.inline_keyboard))
    await refresh_reply_kb(chat_id)
    await callback.answer()


@dp.callback_query(F.data.startswith("type_"))
async def process_test_type(callback: CallbackQuery, state: FSMContext):
    if not await require_admin(callback):
        return
    t_type = callback.data.split("_")[1]
    await state.update_data(test_type=t_type)
    await callback.message.answer("عنوان آزمون را ارسال کنید:", reply_markup=with_nav(callback.message.chat.id))
    await state.set_state(AdminStates.waiting_for_test_title)
    await callback.answer()


@dp.message(AdminStates.waiting_for_test_title, F.text)
async def process_test_title(message: Message, state: FSMContext):
    title = message.text
    data = await state.get_data()
    t_type = data.get("test_type")

    try:
        with db() as conn:
            cur = conn.cursor()
            cur.execute("INSERT INTO tests (title, test_type) VALUES (?, ?)", (title, t_type))
            conn.commit()
            test_id = cur.lastrowid
    except sqlite3.IntegrityError:
        await message.answer("این عنوان تکراری است. لطفاً عنوان دیگری بفرستید:")
        return

    await state.update_data(test_id=test_id, segment_index=1, new_test_title=title)
    if t_type in MOCK_STYLE:
        await state.set_state(AdminStates.waiting_for_intro)
        await message.answer(
            f"آزمون «{title}» ثبت شد ✅\n\n"
            f"🎬 این یک «{'تمرین روزانه' if t_type == 'practice' else 'ماک کامل'}» است. ویس «اینتروداکشن» را بفرستید.\n"
            "این ویس فقط قبل از سگمنت اول برای کاربر پخش می‌شود؛ متن و ترجمه نمی‌خواهد و پاسخی از کاربر گرفته نمی‌شود.\n\n"
            "اگر اینتروداکشن ندارید بنویسید: -",
            reply_markup=with_nav(message.chat.id),
        )
    else:
        await ask_add_method(message, title)


async def ask_add_method(message: Message, title):
    rows = [
        [InlineKeyboardButton(text="📦 بارگذاری با فایل ZIP (سریع‌تر)", callback_data="method_zip")],
        [InlineKeyboardButton(text="🎙 افزودن سگمنت‌ها یکی‌یکی", callback_data="method_manual")],
    ]
    await message.answer(
        f"آزمون «{title}» آماده‌ی افزودن سگمنت است.\n\nسگمنت‌ها را چطور اضافه می‌کنید؟",
        reply_markup=with_nav(message.chat.id, rows),
    )


@dp.message(AdminStates.waiting_for_intro, F.voice | F.audio | F.document)
async def process_intro_audio(message: Message, state: FSMContext):
    data = await state.get_data()
    if message.voice:
        file_id = message.voice.file_id
    elif message.audio:
        file_id = message.audio.file_id
    else:
        file_id = message.document.file_id
    with db() as conn:
        conn.execute("UPDATE tests SET intro_file_id = ? WHERE id = ?", (file_id, data.get("test_id")))
        conn.commit()
    await state.set_state(None)
    await message.answer("✅ ویس اینتروداکشن ذخیره شد.")
    await ask_add_method(message, data.get("new_test_title", ""))


@dp.message(AdminStates.waiting_for_intro, F.text)
async def process_intro_skip(message: Message, state: FSMContext):
    if message.text.strip() == "-":
        data = await state.get_data()
        await state.set_state(None)
        await ask_add_method(message, data.get("new_test_title", ""))
    else:
        await message.answer("🎬 فایل صوتی اینتروداکشن را بفرستید، یا اگر ندارید بنویسید: -", reply_markup=with_nav(message.chat.id))


@dp.callback_query(F.data == "method_manual")
async def method_manual(callback: CallbackQuery, state: FSMContext):
    if not await require_admin(callback):
        return
    await state.set_state(None)
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="انگلیسی 🇬🇧", callback_data="lang_en"),
         InlineKeyboardButton(text="فارسی 🇮🇷", callback_data="lang_fa")]
    ])
    await callback.message.answer("زبان سگمنت شماره ۱:", reply_markup=with_nav(callback.message.chat.id, keyboard.inline_keyboard))
    await callback.answer()


@dp.callback_query(F.data == "method_zip")
async def method_zip(callback: CallbackQuery, state: FSMContext):
    if not await require_admin(callback):
        return
    await state.set_state(AdminStates.waiting_for_zip)
    await callback.message.answer(
        "📦 فایل ZIP آزمون را بفرستید (حداکثر ۲۰ مگابایت).\n\n"
        "ساختار ZIP:\n"
        "• یک پوشه با فایل‌های صوتی (مثل 01_Segment_1_English.mp3 ...)\n"
        "• یک فایل متنی Dialogue_Script.txt بیرون از پوشه که برای هر سگمنت زبان، «Voice Text» (متن اصلی)، "
        "«Answer Text» (ترجمه‌ی درست) و «Audio File» (اسم فایل صوتی) دارد.\n\n"
        "ربات همه‌ی سگمنت‌ها را خودش می‌سازد.",
        reply_markup=with_nav(callback.message.chat.id),
    )
    await callback.answer()


# ---------- خواندن ZIP آزمون ----------
AUDIO_EXTS = (".mp3", ".m4a", ".ogg", ".oga", ".opus", ".wav")


def parse_dialogue_script(text):
    """فایل Dialogue_Script.txt را به لیست سگمنت‌ها تبدیل می‌کند."""
    text = text.replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff")
    heads = list(re.finditer(r"^\[Segment\s+(\d+)\]\s*-?\s*(.*)$", text, re.M | re.I))

    def clean(x):
        return (x or "").strip().strip('"\u201c\u201d').strip() or None

    segs = []
    for i, h in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
        block = text[h.end():end]
        lm = re.search(r"\(([A-Za-z]+)\)\s*$", h.group(2).strip())
        word = lm.group(1).upper() if lm else ""
        lang = "fa" if word in ("PERSIAN", "FARSI", "FA") else ("en" if word in ("ENGLISH", "EN") else None)
        mv = re.search(r"Voice Text:\s*(.*?)\s*Answer Text[^\n]*:", block, re.S | re.I)
        ma = re.search(r"Answer Text[^\n]*:\s*(.*?)\s*Audio File:", block, re.S | re.I)
        mf = re.search(r"Audio File:\s*(.+)", block, re.I)
        segs.append({
            "idx": int(h.group(1)), "lang": lang,
            "source": clean(mv.group(1)) if mv else None,
            "answer": clean(ma.group(1)) if ma else None,
            "audio_name": mf.group(1).strip() if mf else None,
        })
    return segs


def _lang_from_name(name):
    n = (name or "").lower()
    if "persian" in n or "farsi" in n:
        return "fa"
    if "english" in n:
        return "en"
    return None


def read_zip_package(data):
    """ZIP را باز می‌کند و (segments, problems, notes) برمی‌گرداند. هر segment شامل صدا، زبان، متن اصلی و ترجمه است."""
    problems, notes = [], []
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        return [], ["فایل ZIP خراب است یا اصلاً ZIP نیست."], notes
    with zf:
        infos = [i for i in zf.infolist()
                 if not i.is_dir() and "__MACOSX" not in i.filename and not os.path.basename(i.filename).startswith(".")]
        if sum(i.file_size for i in infos) > 80 * 1024 * 1024:
            return [], ["حجم فایل‌ها بعد از باز کردن بیش از حد بزرگ است."], notes

        audio = {}
        for i in infos:
            if i.filename.lower().endswith(AUDIO_EXTS):
                audio[os.path.basename(i.filename).lower()] = (os.path.basename(i.filename), i)
        txts = [i for i in infos if i.filename.lower().endswith(".txt")]
        txts.sort(key=lambda i: 0 if any(k in i.filename.lower() for k in ("script", "dialogue")) else 1)

        def find_audio(idx, name):
            if name and os.path.basename(name).lower() in audio:
                return audio[os.path.basename(name).lower()]
            for key, val in sorted(audio.items()):
                if re.match(rf"0*{idx}[_\-\s.]", key):
                    return val
            return None

        segs = []
        if txts:
            raw = zf.read(txts[0])
            try:
                script = raw.decode("utf-8-sig")
            except UnicodeDecodeError:
                script = raw.decode("utf-8", errors="replace")
            segs = parse_dialogue_script(script)
            if not segs:
                problems.append("داخل فایل متنی هیچ «[Segment N]» پیدا نشد.")
        else:
            notes.append("فایل متنی اسکریپت پیدا نشد؛ سگمنت‌ها از روی اسم فایل‌های صوتی ساخته شدند (بدون متن اصلی و ترجمه).")
            for key, (nm, _info) in sorted(audio.items()):
                m = re.match(r"(\d+)", key)
                if m:
                    segs.append({"idx": int(m.group(1)), "lang": _lang_from_name(nm), "source": None, "answer": None, "audio_name": nm})

        seen = set()
        for sg in segs:
            if sg["idx"] in seen:
                problems.append(f"شماره‌ی سگمنت {sg['idx']} تکراری است.")
            seen.add(sg["idx"])
            found = find_audio(sg["idx"], sg["audio_name"])
            if not found:
                problems.append(f"سگمنت {sg['idx']}: فایل صوتی «{sg['audio_name'] or '؟'}» داخل ZIP پیدا نشد.")
                continue
            nm, info = found
            sg["audio_name"] = nm
            sg["audio_bytes"] = zf.read(info)
            if not sg["lang"]:
                sg["lang"] = _lang_from_name(nm)
            if not sg["lang"]:
                problems.append(f"سگمنت {sg['idx']}: زبان (ENGLISH/PERSIAN) مشخص نشد.")
            if not sg["source"] and not sg["answer"]:
                notes.append(f"سگمنت {sg['idx']}: متن اصلی و ترجمه نداشت (کلید تصحیح ندارد).")
        segs.sort(key=lambda x: x["idx"])
    return segs, problems, notes


async def upload_segment_audio(chat_id, sg):
    """صدا را برای گرفتن file_id یک بار به چت ادمین می‌فرستد (به‌عنوان ویس؛ اگر نشد به‌عنوان آهنگ)."""
    caption = f"📦 سگمنت {sg['idx']}"
    name = sg["audio_name"] or f"segment_{sg['idx']}.mp3"
    local = await asyncio.to_thread(audio_duration_seconds, sg["audio_bytes"])
    dur_i = max(1, int(round(local))) if local else None
    try:
        msg = await bot.send_voice(chat_id, voice=BufferedInputFile(sg["audio_bytes"], filename=name), caption=caption, duration=dur_i, disable_notification=True)
        obj = msg.voice
    except Exception:
        msg = await bot.send_audio(chat_id, audio=BufferedInputFile(sg["audio_bytes"], filename=name), caption=caption, duration=dur_i, disable_notification=True)
        obj = msg.audio
    sg["duration"] = dur_i or getattr(obj, "duration", None)
    return obj.file_id, (getattr(obj, "mime_type", None) or "audio/mpeg")


@dp.message(AdminStates.waiting_for_zip, F.document)
async def process_zip_upload(message: Message, state: FSMContext):
    chat_id = message.chat.id
    doc = message.document
    if not (doc.file_name or "").lower().endswith(".zip"):
        await message.answer("⚠️ فقط فایل با پسوند .zip قبول است (RAR یا فرمت‌های دیگر را به ZIP تبدیل کنید).", reply_markup=with_nav(chat_id))
        return
    if (doc.file_size or 0) > ZIP_MAX_BYTES:
        await message.answer("⚠️ حجم فایل بیشتر از ۲۰ مگابایت است و ربات تلگرام نمی‌تواند دانلودش کند. آزمون را به دو ZIP کوچک‌تر تقسیم کنید.", reply_markup=with_nav(chat_id))
        return

    data = await state.get_data()
    test_id = data.get("test_id")
    title = data.get("new_test_title", "")
    status = await message.answer("⏳ در حال دریافت و بررسی فایل ZIP...")
    try:
        zip_bytes = await download_bytes(doc.file_id)
    except Exception as err:
        await safe_edit(status, f"❌ دانلود فایل ناموفق بود:\n{str(err)[:300]}", with_nav(chat_id))
        return

    segs, problems, notes = await asyncio.to_thread(read_zip_package, zip_bytes)
    if problems or not segs:
        lines = problems[:15] or ["هیچ سگمنتی در ZIP پیدا نشد."]
        await safe_edit(status, "❌ این ZIP قابل استفاده نیست:\n" + "\n".join(f"• {x}" for x in lines)
                        + "\n\nفایل اصلاح‌شده را دوباره بفرستید.", with_nav(chat_id))
        return

    n = len(segs)
    uploaded = []
    for i, sg in enumerate(segs, 1):
        await safe_edit(status, f"⏳ بارگذاری صدای سگمنت‌ها\n\n{progress_bar((i - 1) / n)} {i - 1} از {n}")
        try:
            file_id, mime = await upload_segment_audio(chat_id, sg)
        except Exception as err:
            await safe_edit(status, f"❌ بارگذاری صدای سگمنت {sg['idx']} ناموفق بود:\n{str(err)[:300]}\n\n"
                                    "هیچ سگمنتی ذخیره نشد. دوباره ZIP را بفرستید.", with_nav(chat_id))
            return
        uploaded.append((sg, file_id, mime))
        await asyncio.sleep(0.4)

    with db() as conn:
        conn.execute("DELETE FROM segments WHERE test_id = ?", (test_id,))
        for sg, file_id, mime in uploaded:
            conn.execute(
                "INSERT INTO segments (test_id, file_id, segment_index, segment_lang, segment_tip, file_mime, answer_key, source_text, duration) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (test_id, file_id, sg["idx"], sg["lang"], None, mime, sg["answer"], sg["source"], sg.get("duration")),
            )
        conn.commit()
    await state.clear()

    lines = [f"✅ آزمون «{title}» با {n} سگمنت ساخته شد:\n"]
    for sg in segs:
        d = "انگلیسی ➡️ فارسی" if sg["lang"] == "en" else "فارسی ➡️ انگلیسی"
        keys = "📌✅" if (sg["source"] and sg["answer"]) else "⚠️ بدون کلید کامل"
        lines.append(f"🎧 سگمنت {sg['idx']}  {d}  {keys}")
    if notes:
        lines.append("\nℹ️ توجه:\n" + "\n".join(f"• {x}" for x in notes[:8]))
    lines.append("\nراهنمای سگمنت (Tip) در ZIP نبود؛ متن پیش‌فرض به کاربر نشان داده می‌شود.")
    await safe_edit(status, "\n".join(lines), with_nav(chat_id))


@dp.message(AdminStates.waiting_for_zip)
async def zip_invalid(message: Message):
    await message.answer("📦 لطفاً خود فایل ZIP را بفرستید (به‌صورت Document).", reply_markup=with_nav(message.chat.id))


@dp.callback_query(F.data.startswith("lang_"))
async def process_segment_lang(callback: CallbackQuery, state: FSMContext):
    if not await require_admin(callback):
        return
    lang = callback.data.split("_")[1]
    await state.update_data(segment_lang=lang)
    await callback.message.answer("فایل صوتی سگمنت را بفرستید:", reply_markup=with_nav(callback.message.chat.id))
    await state.set_state(AdminStates.waiting_for_segment_audio)
    await callback.answer()


@dp.message(AdminStates.waiting_for_segment_audio, F.voice | F.audio | F.document)
async def process_segment_audio(message: Message, state: FSMContext):
    if message.voice:
        file_id, mime = message.voice.file_id, "audio/ogg"
    elif message.audio:
        file_id, mime = message.audio.file_id, message.audio.mime_type or "audio/mpeg"
    else:
        file_id, mime = message.document.file_id, message.document.mime_type or "audio/mpeg"
    obj = message.voice or message.audio
    await state.update_data(file_id=file_id, file_mime=mime, file_duration=getattr(obj, "duration", None))
    await message.answer(
        "متن راهنما (Tip) این سگمنت را بفرستید (توصیه‌ها یا نکات برای کاربر قبل از پخش صوت):",
        reply_markup=with_nav(message.chat.id),
    )
    await state.set_state(AdminStates.waiting_for_segment_tip)


@dp.message(AdminStates.waiting_for_segment_tip, F.text)
async def process_segment_tip(message: Message, state: FSMContext):
    await state.update_data(segment_tip=message.text)
    await message.answer(
        "📌 حالا «متن اصلی» این سگمنت را بفرستید (همان متنی که در فایل صوتی خوانده می‌شود).\n\n"
        "این متن فقط برای شما و هوش مصنوعی است و به کاربر نشان داده نمی‌شود.\n"
        "اگر ندارید بنویسید: -",
        reply_markup=with_nav(message.chat.id),
    )
    await state.set_state(AdminStates.waiting_for_segment_source)


@dp.message(AdminStates.waiting_for_segment_source, F.text)
async def process_segment_source(message: Message, state: FSMContext):
    source = None if message.text.strip() == "-" else message.text
    await state.update_data(segment_source=source)
    await message.answer(
        "✅ حالا «ترجمه‌ی درست» همین سگمنت را بفرستید.\n\n"
        "این متن در بررسی دستی زیر ویس کاربر نشان داده می‌شود و به هوش مصنوعی هم به‌عنوان مرجع می‌رسد.\n"
        "اگر ندارید بنویسید: -",
        reply_markup=with_nav(message.chat.id),
    )
    await state.set_state(AdminStates.waiting_for_segment_key)


@dp.message(AdminStates.waiting_for_segment_key, F.text)
async def process_segment_key(message: Message, state: FSMContext):
    data = await state.get_data()
    test_id = data.get("test_id")
    file_id = data.get("file_id")
    file_mime = data.get("file_mime")
    segment_tip = data.get("segment_tip")
    seg_index = data.get("segment_index")
    segment_lang = data.get("segment_lang")
    source_text = data.get("segment_source")
    answer_key = None if message.text.strip() == "-" else message.text

    with db() as conn:
        conn.execute(
            "INSERT INTO segments (test_id, file_id, segment_index, segment_lang, segment_tip, file_mime, answer_key, source_text, duration) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (test_id, file_id, seg_index, segment_lang, segment_tip, file_mime, answer_key, source_text, data.get("file_duration")),
        )
        conn.commit()

    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="افزودن سگمنت بعدی", callback_data="admin_add_more_segment")],
        [InlineKeyboardButton(text="✅ پایان بارگذاری و ذخیره آزمون", callback_data="admin_finish_test")],
    ])
    await message.answer(f"سگمنت {seg_index} با موفقیت ثبت شد.", reply_markup=with_nav(message.chat.id, keyboard.inline_keyboard))


@dp.callback_query(F.data == "admin_add_more_segment")
async def admin_add_more_segment(callback: CallbackQuery, state: FSMContext):
    if not await require_admin(callback):
        return
    data = await state.get_data()
    new_index = (data.get("segment_index") or 0) + 1
    await state.update_data(segment_index=new_index)
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="انگلیسی 🇬🇧", callback_data="lang_en"),
         InlineKeyboardButton(text="فارسی 🇮🇷", callback_data="lang_fa")]
    ])
    await callback.message.answer(f"زبان سگمنت {new_index}:", reply_markup=with_nav(callback.message.chat.id, keyboard.inline_keyboard))
    await callback.answer()


@dp.callback_query(F.data == "admin_finish_test")
async def admin_finish_test(callback: CallbackQuery, state: FSMContext):
    if not await require_admin(callback):
        return
    await state.clear()
    await callback.message.edit_text("✅ آزمون با موفقیت ذخیره شد!")
    await show_admin_panel(callback.message)
    await callback.answer()


# ══════════════════════════════════════════════════════════════════
# [SECTION 15] ادمین: مدیریت و حذف آزمون/سگمنت
# ══════════════════════════════════════════════════════════════════
async def render_manage_tests(message: Message, edit=False):
    chat_id = message.chat.id
    nav_enter(chat_id, "admin_tests", "مدیریت آزمون‌ها")
    with db() as conn:
        tests = conn.execute("SELECT id, title, test_type FROM tests").fetchall()

    if not tests:
        await show_screen(message, "هیچ آزمونی وجود ندارد.", with_nav(chat_id), edit)
    else:
        buttons = []
        for t in tests:
            buttons.append([
                InlineKeyboardButton(text=f"📂 {t[1]}", callback_data=f"manage_test_{t[0]}"),
                InlineKeyboardButton(text="❌ حذف آزمون", callback_data=f"del_test_{t[0]}"),
            ])
        await show_screen(message, "مدیریت و حذف آزمون‌ها:", with_nav(chat_id, buttons), edit)
    await refresh_reply_kb(chat_id)


async def render_manage_single_test(message: Message, test_id: int, edit=False):
    chat_id = message.chat.id
    with db() as conn:
        test_row = conn.execute("SELECT title FROM tests WHERE id = ?", (test_id,)).fetchone()
        segments = conn.execute(
            "SELECT id, segment_index, segment_lang FROM segments WHERE test_id = ? ORDER BY segment_index", (test_id,)
        ).fetchall()

    if not test_row:
        await render_manage_tests(message, edit)
        return

    nav_enter(chat_id, f"admin_test:{test_id}", "سگمنت‌های آزمون")
    buttons = []
    for s in segments:
        buttons.append([
            InlineKeyboardButton(text=f"سگمنت {s[1]} ({s[2]})", callback_data=f"noop_{s[0]}"),
            InlineKeyboardButton(text="❌ حذف سگمنت", callback_data=f"del_seg_{s[0]}_{test_id}"),
        ])
    await show_screen(message, f"مدیریت سگمنت‌های آزمون «{test_row[0]}»:", with_nav(chat_id, buttons), edit)
    await refresh_reply_kb(chat_id)


@dp.callback_query(F.data == "admin_manage_tests")
async def admin_manage_tests(callback: CallbackQuery):
    if not await require_admin(callback):
        return
    await render_manage_tests(callback.message, edit=True)
    await callback.answer()


@dp.callback_query(F.data.startswith("del_test_"))
async def admin_delete_test(callback: CallbackQuery):
    if not await require_admin(callback):
        return
    test_id = int(callback.data.split("_")[2])
    with db() as conn:
        conn.execute("DELETE FROM segments WHERE test_id = ?", (test_id,))
        conn.execute("DELETE FROM tests WHERE id = ?", (test_id,))
        conn.commit()
    await callback.answer("آزمون و سگمنت‌های آن حذف شدند!", show_alert=True)
    await render_manage_tests(callback.message, edit=True)


@dp.callback_query(F.data.startswith("manage_test_"))
async def manage_single_test(callback: CallbackQuery):
    if not await require_admin(callback):
        return
    test_id = int(callback.data.split("_")[2])
    await render_manage_single_test(callback.message, test_id, edit=True)
    await callback.answer()


@dp.callback_query(F.data.startswith("noop_"))
async def noop(callback: CallbackQuery):
    await callback.answer()


@dp.callback_query(F.data.startswith("del_seg_"))
async def admin_delete_segment(callback: CallbackQuery):
    if not await require_admin(callback):
        return
    parts = callback.data.split("_")
    seg_id = int(parts[2])
    test_id = int(parts[3])

    with db() as conn:
        conn.execute("DELETE FROM segments WHERE id = ?", (seg_id,))
        conn.commit()
    await callback.answer("سگمنت حذف شد!", show_alert=True)
    await render_manage_single_test(callback.message, test_id, edit=True)


# ══════════════════════════════════════════════════════════════════
# [SECTION 16] ادمین: مشاهده نتایج و پاکسازی دیتابیس
# ══════════════════════════════════════════════════════════════════
@dp.callback_query(F.data == "admin_view_results")
async def admin_view_results(callback: CallbackQuery):
    if not await require_admin(callback):
        return
    chat_id = callback.message.chat.id
    nav_enter(chat_id, "admin_results", "نتایج")
    with db() as conn:
        rows = conn.execute("SELECT username, test_title, date FROM results ORDER BY id DESC LIMIT 10").fetchall()
    if not rows:
        text = "نتیجه‌ای ثبت نشده است."
    else:
        text = "۱۰ نتیجه اخیر:\n\n" + "\n".join([f"کاربر: {r[0]} | آزمون: {r[1]} | {r[2]}" for r in rows])
    await callback.message.answer(text, reply_markup=with_nav(chat_id))
    await refresh_reply_kb(chat_id)
    await callback.answer()


@dp.callback_query(F.data == "admin_clear_db")
async def admin_clear_db(callback: CallbackQuery):
    if not await require_admin(callback):
        return
    chat_id = callback.message.chat.id
    nav_enter(chat_id, "admin_clear", "پاکسازی دیتابیس")
    rows = [
        [InlineKeyboardButton(text="⚠️ بله، همه چیز پاک شود", callback_data="admin_clear_db_confirm")],
        [InlineKeyboardButton(text="🔙 انصراف", callback_data="admin_back_to_main")],
    ]
    await callback.message.answer(
        "آیا مطمئنی؟ همه آزمون‌ها، سگمنت‌ها، نتایج و لیست کاربران پاک می‌شود.",
        reply_markup=with_nav(chat_id, rows),
    )
    await refresh_reply_kb(chat_id)
    await callback.answer()


@dp.callback_query(F.data == "admin_clear_db_confirm")
async def admin_clear_db_confirm(callback: CallbackQuery):
    if not await require_admin(callback):
        return
    with db() as conn:
        conn.execute("DELETE FROM results")
        conn.execute("DELETE FROM pending_reports")
        conn.execute("DELETE FROM submission_items")
        conn.execute("DELETE FROM submissions")
        conn.execute("DELETE FROM segments")
        conn.execute("DELETE FROM tests")
        conn.execute("DELETE FROM users")
        conn.commit()
    await callback.message.answer("پاکسازی کل اطلاعات انجام شد.", reply_markup=with_nav(callback.message.chat.id))
    await callback.answer()


# ══════════════════════════════════════════════════════════════════
# [SECTION 17] نقطه شروع برنامه
# ══════════════════════════════════════════════════════════════════
async def main():
    flask_thread = threading.Thread(target=run_flask, daemon=True)
    flask_thread.start()
    logging.info("Flask web server started.")
    apply_saved_gemini_key()   # کلیدی که آخرین بار فعال بوده دوباره فعال می‌شود
    logging.info(f"Gemini model in use: {get_model()}")
    await bot.delete_webhook(drop_pending_updates=True)

    if BACKUP_CHAT_ID:
        if backup_state["msg_id"] is None:
            await backup_db_now("شروع برنامه")   # اولین پشتیبان
        task = asyncio.create_task(backup_loop())
        background_tasks.add(task)
        task.add_done_callback(background_tasks.discard)
    try:
        await dp.start_polling(bot)
    finally:
        # با خاموش شدن ربات (مثلاً دیپلوی جدید) یک پشتیبان آخر می‌گیریم
        if BACKUP_CHAT_ID and os.path.exists(DB_PATH) and os.path.getmtime(DB_PATH) != backup_state["last_mtime"]:
            await backup_db_now("خاموش شدن ربات")


if __name__ == "__main__":
    asyncio.run(main())
