#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gfw_ai.py — کلاینت sync سرویس‌های gfwdev (Edit 69 part C).

فقط stdlib (urllib)؛ هیچ وابستگی خارجی لازم نیست.

لایسنس‌ها فقط از متغیرهای محیطی خونده می‌شن و فقط توی هدر ``X-API-Key``
ارسال می‌شن. هیچ مقدار لایسنسی توی کد نیست و هیچ‌جا لاگ نمی‌شه
(حتی اگه سرور توی متن خطا برش گردونه، قبل از نمایش پاک می‌شه):

    GFWDEV_TTS_LICENSE     تبدیل متن به گفتار
    GFWDEV_STT_LICENSE     تبدیل گفتار به متن
    GFWDEV_IMAGE_LICENSE   افزایش کیفیت عکس
    GFWDEV_BG_LICENSE      حذف پس‌زمینه
    GFWDEV_SHORT_LICENSE   کوتاه‌کننده لینک

API (همه sync هستن و در صورت خطا ``GfwError`` با پیام فارسی می‌دن):

    tts(text, out_path)                    -> مسیر فایل صوتی (mp3)
    stt(file_path)                         -> {"text", "language", "duration"}
    enhance_image(in_path, out_path)       -> مسیر فایل خروجی
    remove_background(in_path, out_path)   -> مسیر فایل خروجی
    shorten(url, alias=None)               -> لینک کوتاه (str)

نکته TTS (Edit 70): بخش TTS مستندات (api.gfwdev.ir/docs) فقط
پارامترها رو میده (input ‏۱ تا ۵۰۰، language ‏fa/en/auto، voice،
speed ‏۰٫۵ تا ۲٫۰، response_format ‏mp3/wav) و URL اندپوینت توی
متن صفحه نیست؛ POST به ``/v1/tts/synthesize`` هم روی گوشی علی
405 ‏nginx برگردوند (مسیر به بک‌اند پروکسی نمی‌شه). پس چند مسیر
هم‌سبک بقیه سرویس‌های /v1 به ترتیب امتحان می‌شن و فقط روی
404/405 (یعنی «این مسیر نیست») میریم سراغ بعدی؛ روی 401/400/429
همون‌جا وایمیستیم. آخرین چاره GET روی همون مسیر با api_key
کوئریه (سبک قدیمی خود gfwdev، مثل /youtube). بدنه HTML خطا
(صفحه nginx) هیچ‌وقت به کاربر نشون داده نمی‌شه.
"""

import base64
import binascii
import json
import mimetypes
import os
import re
import urllib.error
import urllib.parse
import urllib.request
import uuid

__all__ = [
    "GfwError",
    "tts",
    "stt",
    "enhance_image",
    "remove_background",
    "shorten",
    "BASE_URL",
    "ENV_TTS",
    "ENV_STT",
    "ENV_IMAGE",
    "ENV_BG",
    "ENV_SHORT",
]

BASE_URL = "https://api.gfwdev.ir"

ENV_TTS = "GFWDEV_TTS_LICENSE"
ENV_STT = "GFWDEV_STT_LICENSE"
ENV_IMAGE = "GFWDEV_IMAGE_LICENSE"
ENV_BG = "GFWDEV_BG_LICENSE"
ENV_SHORT = "GFWDEV_SHORT_LICENSE"

# مسیرها — مستندات 2026-12-18: STT ‏POST /v1/stt/transcribe،
# enhance ‏POST /v1/image-enhancement/enhance، حذف پس‌زمینه
# POST /v1/background-remover/remove، کوتاه‌کننده
# POST /v1/shortener/create (همه multipart/JSON + هدر X-API-Key).
# TTS: URL توی متن داک نیست و /v1/tts/synthesize ‏405 nginx داد؛
# کاندیداها به ترتیب امتحان می‌شن (فقط fallback روی 404/405).
_TTS_PATHS = (
    "/v1/tts/generate",
    "/tts",
    "/v1/text-to-speech/synthesize",
    "/v1/tts/synthesize",
)
_TTS_GET_PATH = "/v1/tts/synthesize"
_STT_PATH = "/v1/stt/transcribe"
_ENHANCE_PATH = "/v1/image-enhancement/enhance"
_BG_PATH = "/v1/background-remover/remove"
_SHORT_PATH = "/v1/shortener/create"

_TIMEOUT_TTS = 60
_TIMEOUT_STT = 120
_TIMEOUT_IMAGE = 120
_TIMEOUT_BG = 120
_TIMEOUT_SHORT = 60

_USER_AGENT = "Teror-gfw-ai/1.0"
_MAX_ERROR_DETAIL = 300


class GfwError(Exception):
    """خطای سرویس gfwdev با پیام فارسی آماده نمایش به کاربر."""


# ---------------------------------------------------------------------------
# لایسنس / ورودی‌ها
# ---------------------------------------------------------------------------

def _license(env_name, service_fa):
    """لایسنس رو از env می‌خونه؛ اگه نبود خطای فارسی واضح می‌ده.

    Edit 70 integration: fall back to the single GFWDEV_LICENSE
    the service already carries (downloader + Railway transfer
    copy only that name) when the per-service variable is unset,
    so the AI features work on the existing setup instead of
    erroring «تنظیم نشده» until five new variables are added.
    A per-service variable, when set, still wins."""
    value = (os.environ.get(env_name) or "").strip()
    if not value:
        value = (os.environ.get("GFWDEV_LICENSE") or "").strip()
    if not value:
        raise GfwError(
            "لایسنس %s تنظیم نشده؛ متغیر محیطی %s رو ست کن." % (service_fa, env_name)
        )
    return value


def _read_input_file(path, what_fa="فایل"):
    """فایل ورودی رو کامل می‌خونه؛ خطاها فارسی‌ان."""
    try:
        with open(path, "rb") as fh:
            data = fh.read()
    except FileNotFoundError:
        raise GfwError("%s پیدا نشد: %s" % (what_fa, path))
    except IsADirectoryError:
        raise GfwError("%s یه پوشه‌ست، فایل نیست: %s" % (what_fa, path))
    except OSError as exc:
        raise GfwError("%s خونده نشد (%s)." % (what_fa, exc.strerror or exc))
    if not data:
        raise GfwError("%s خالیه." % what_fa)
    return data


def _write_output_file(path, data, what_fa="فایل خروجی"):
    """بایت‌ها رو توی مسیر خروجی می‌نویسه (پوشه مقصد اگه نباشه ساخته می‌شه)."""
    if not data:
        raise GfwError("پاسخ سرویس خالی بود؛ چیزی نوشته نشد.")
    parent = os.path.dirname(os.path.abspath(path))
    try:
        os.makedirs(parent, exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(data)
    except OSError as exc:
        raise GfwError("%s نوشته نشد (%s)." % (what_fa, exc.strerror or exc))
    return str(path)


# ---------------------------------------------------------------------------
# لایه HTTP (urllib) — لایسنس فقط توی هدره و هیچ‌جا لاگ نمی‌شه
# ---------------------------------------------------------------------------

def _scrub(text, license_value):
    """اگه سرور لایسنس رو توی متن خطا برگردونده باشه، پاکش می‌کنه."""
    if text and license_value:
        text = text.replace(license_value, "***")
    return text


def _looks_html(headers, body):
    """بدنه صفحه HTML ـه (مثل صفحه خطای nginx)، نه پاسخ واقعی API."""
    ctype = ((headers or {}).get("content-type") or "").lower()
    if "text/html" in ctype:
        return True
    head = (body or b"").lstrip()[:64].lower()
    return head.startswith((b"<!doctype", b"<html", b"<head"))


def _server_detail(body, license_value):
    """پیام خطای سرور رو از بدنه (JSON یا متن) درمیاره، کوتاه و تمیزشده.

    Edit 70: صفحه HTML ‏nginx (405 و امثالهم) هیچ‌وقت خام به کاربر
    نمی‌رسه — علی همون HTML رو توی چت دید. HTML یعنی detail خالی.
    """
    if not body or _looks_html({}, body):
        return ""
    detail = ""
    try:
        payload = json.loads(body.decode("utf-8", "replace"))
    except (ValueError, UnicodeDecodeError):
        payload = None
    if isinstance(payload, dict):
        for key in ("message", "detail", "error", "msg"):
            val = payload.get(key)
            if isinstance(val, str) and val.strip():
                detail = val.strip()
                break
            if isinstance(val, dict):
                inner = val.get("message") or val.get("detail")
                if isinstance(inner, str) and inner.strip():
                    detail = inner.strip()
                    break
        if not detail:
            data = payload.get("data")
            if isinstance(data, dict):
                for key in ("message", "detail", "error"):
                    val = data.get(key)
                    if isinstance(val, str) and val.strip():
                        detail = val.strip()
                        break
    if not detail:
        # متن ساده؛ فقط اگه شبیه متن خوانا بود نشونش بده، نه باینری/HTML
        text = body.decode("utf-8", "replace").strip()
        text = re.sub(r"<[^>]+>", " ", text)
        text = re.sub(r"\s+", " ", text).strip()
        if text and "\ufffd" not in text:
            detail = text
    detail = _scrub(detail, license_value)
    if len(detail) > _MAX_ERROR_DETAIL:
        detail = detail[:_MAX_ERROR_DETAIL] + "…"
    return detail


def _http_error_fa(status, body, license_value, service_fa):
    detail = _server_detail(body, license_value)
    suffix = (" — " + detail) if detail else ""
    if status in (401, 403):
        return GfwError(
            "لایسنس %s قبول نشد (کد %d)؛ احتمالاً اشتباهه یا تموم شده.%s"
            % (service_fa, status, suffix)
        )
    if status == 404:
        return GfwError("مسیر سرویس %s پیدا نشد (کد 404).%s" % (service_fa, suffix))
    if status == 405:
        return GfwError(
            "مسیر/متد سرویس %s قبول نشد (کد 405)؛ "
            "احتمالاً اندپوینت سرویس عوض شده.%s" % (service_fa, suffix)
        )
    if status == 429:
        return GfwError(
            "محدودیت درخواست %s پر شده (کد 429)؛ یه کم صبر کن و دوباره بزن.%s"
            % (service_fa, suffix)
        )
    if status in (400, 413, 415, 422):
        return GfwError(
            "درخواست %s قبول نشد (کد %d)؛ ورودی رو چک کن.%s"
            % (service_fa, status, suffix)
        )
    if 500 <= status < 600:
        return GfwError(
            "سرور %s خطا داد (کد %d)؛ بعداً دوباره امتحان کن.%s"
            % (service_fa, status, suffix)
        )
    return GfwError("سرویس %s خطا داد (کد %d).%s" % (service_fa, status, suffix))


def _post(url, body, content_type, license_value, timeout, service_fa):
    """POST می‌زنه و (status, headers_lower, body_bytes) برمی‌گردونه.

    خطای HTTP به‌صورت GfwError فارسی پرتاب می‌شه، مگر اینکه صدا‌زننده
    خودش status خاصی (مثل 404 برای fallback ‏TTS) رو مدیریت کنه — برای
    اون حالت از ``_post_raw`` استفاده می‌شه.
    """
    status, headers, data = _post_raw(
        url, body, content_type, license_value, timeout, service_fa
    )
    if status >= 400:
        raise _http_error_fa(status, data, license_value, service_fa)
    return status, headers, data


def _post_raw(url, body, content_type, license_value, timeout, service_fa):
    """مثل _post ولی خطای HTTP رو پرتاب نمی‌کنه؛ status رو برمی‌گردونه."""
    return _request_raw(
        "POST", url, body, content_type, license_value, timeout, service_fa
    )


def _request_raw(method, url, body, content_type, license_value,
                 timeout, service_fa):
    req = urllib.request.Request(url, data=body, method=method)
    req.add_header("X-API-Key", license_value)
    if content_type:
        req.add_header("Content-Type", content_type)
    req.add_header("Accept", "application/json, audio/*, image/*, */*")
    req.add_header("User-Agent", _USER_AGENT)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = getattr(resp, "status", 200) or 200
            headers = {k.lower(): v for k, v in resp.headers.items()}
            return status, headers, resp.read()
    except urllib.error.HTTPError as exc:
        try:
            data = exc.read()
        except Exception:
            data = b""
        headers = {}
        if exc.headers is not None:
            headers = {k.lower(): v for k, v in exc.headers.items()}
        return exc.code, headers, data
    except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        raise GfwError(
            "ارتباط با سرویس %s برقرار نشد (%s)؛ اینترنت/سرور رو چک کن و دوباره بزن."
            % (service_fa, _scrub(str(reason), license_value))
        )


def _post_json(path, payload, license_value, timeout, service_fa):
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    return _post(
        BASE_URL + path, body, "application/json",
        license_value, timeout, service_fa,
    )


def _multipart_body(fields, file_field, filename, file_bytes, file_content_type):
    """بدنه multipart/form-data رو دستی می‌سازه (بدون وابستگی خارجی).

    fields: لیست (نام, مقدار رشته‌ای)؛ فایل با نام فیلد file_field می‌ره.
    """
    boundary = "----gfwai" + uuid.uuid4().hex
    safe_name = (
        os.path.basename(str(filename)) or "file"
    ).replace('"', "_").replace("\r", "_").replace("\n", "_")
    chunks = []
    for name, value in fields:
        chunks.append(("--" + boundary + "\r\n").encode("utf-8"))
        chunks.append(
            ('Content-Disposition: form-data; name="%s"\r\n\r\n' % name).encode("utf-8")
        )
        chunks.append(str(value).encode("utf-8"))
        chunks.append(b"\r\n")
    chunks.append(("--" + boundary + "\r\n").encode("utf-8"))
    chunks.append(
        (
            'Content-Disposition: form-data; name="%s"; filename="%s"\r\n'
            % (file_field, safe_name)
        ).encode("utf-8")
    )
    chunks.append(
        ("Content-Type: %s\r\n\r\n" % file_content_type).encode("utf-8")
    )
    chunks.append(file_bytes)
    chunks.append(b"\r\n")
    chunks.append(("--" + boundary + "--\r\n").encode("utf-8"))
    return b"".join(chunks), "multipart/form-data; boundary=" + boundary


def _sniff_file(in_path, file_bytes):
    """(filename, content_type) درست برای آپلود multipart.

    Edit 70: فایل دانلودشده از تلگرام گاهی پسوند نداره (tmp بدون
    suffix) و سرور با filename بی‌پسوند + octet-stream فرمت رو
    نمی‌فهمه — برای STT یعنی خروجی درهم. پسوند از روی magic bytes
    تشخیص داده می‌شه و به اسم فایل چسبونده می‌شه.
    """
    name = os.path.basename(str(in_path)) or "file"
    ext = os.path.splitext(name)[1].lower()
    sniffed = None
    head = file_bytes[:16]
    if head.startswith(b"OggS"):
        sniffed = (".ogg", "audio/ogg")
    elif head.startswith(b"ID3") or head[:2] in (b"\xff\xfb", b"\xff\xf3",
                                                 b"\xff\xf2"):
        sniffed = (".mp3", "audio/mpeg")
    elif head.startswith(b"RIFF") and file_bytes[8:12] == b"WAVE":
        sniffed = (".wav", "audio/wav")
    elif head.startswith(b"fLaC"):
        sniffed = (".flac", "audio/flac")
    elif file_bytes[4:8] == b"ftyp":
        sniffed = (".m4a", "audio/mp4")
    elif head.startswith(b"\x89PNG"):
        sniffed = (".png", "image/png")
    elif head.startswith(b"\xff\xd8\xff"):
        sniffed = (".jpg", "image/jpeg")
    elif head.startswith(b"RIFF") and file_bytes[8:12] == b"WEBP":
        sniffed = (".webp", "image/webp")
    if sniffed and ext != sniffed[0]:
        # پسوند اشتباه/نبود: اسم رو با پسوند واقعی بفرست
        # (‏.jpeg با محتوای jpeg درسته، دستش نزن)
        if not (sniffed[0] == ".jpg" and ext == ".jpeg"):
            name = os.path.splitext(name)[0] + sniffed[0]
        return name, sniffed[1]
    return name, (mimetypes.guess_type(name)[0]
                  or "application/octet-stream")


def _post_multipart(path, fields, in_path, file_bytes,
                    license_value, timeout, service_fa):
    filename, content_type = _sniff_file(in_path, file_bytes)
    body, multipart_type = _multipart_body(
        fields, "file", filename, file_bytes, content_type
    )
    return _post(
        BASE_URL + path, body, multipart_type,
        license_value, timeout, service_fa,
    )


# ---------------------------------------------------------------------------
# تفسیر پاسخ‌ها
# ---------------------------------------------------------------------------

def _parse_json(body, license_value, service_fa):
    try:
        payload = json.loads(body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise GfwError("پاسخ سرویس %s قابل خوندن نبود (JSON نیست)." % service_fa)
    if not isinstance(payload, dict):
        raise GfwError("پاسخ سرویس %s شکل درستی نداشت." % service_fa)
    if payload.get("success") is False or payload.get("error"):
        detail = _server_detail(body, license_value)
        raise GfwError(
            "سرویس %s خطا برگردوند%s."
            % (service_fa, (" — " + detail) if detail else "")
        )
    return payload


def _data_of(payload):
    data = payload.get("data")
    return data if isinstance(data, dict) else payload


def _binary_from_response(headers, body, license_value, service_fa):
    """بایت‌های فایل رو از پاسخ درمیاره.

    حالت اصلی: بدنه باینری (mp3/png). اگه سرور به‌جاش JSON برگردونه،
    یا خطاست (GfwError) یا فایل به‌صورت base64 توشه که decode می‌شه.
    """
    if not body:
        raise GfwError("پاسخ سرویس %s خالی بود." % service_fa)
    if _looks_html(headers, body):
        # صفحه HTML (nginx/خطا) فایل صوتی/عکس نیست؛ ذخیره‌اش نکن
        raise GfwError(
            "سرویس %s به‌جای فایل، صفحه خطا برگردوند؛ "
            "احتمالاً اندپوینت سرویس عوض شده." % service_fa
        )
    content_type = (headers.get("content-type") or "").lower()
    looks_json = "json" in content_type or body.lstrip()[:1] in (b"{", b"[")
    if not looks_json:
        return body
    payload = _parse_json(body, license_value, service_fa)
    data = _data_of(payload)
    for key in ("audio_base64", "image_base64", "file_base64", "base64",
                "audio", "image", "file"):
        val = data.get(key)
        if isinstance(val, str) and len(val) > 64:
            raw = val.split(",", 1)[-1] if val.startswith("data:") else val
            try:
                decoded = base64.b64decode(raw, validate=True)
            except (binascii.Error, ValueError):
                continue
            if decoded:
                return decoded
    raise GfwError(
        "سرویس %s فایل برنگردوند؛ پاسخش شکل غیرمنتظره‌ای داشت." % service_fa
    )


# ---------------------------------------------------------------------------
# API عمومی
# ---------------------------------------------------------------------------

def tts(text, out_path, language="auto", voice=None, speed=None,
        response_format="mp3"):
    """متن رو به گفتار تبدیل می‌کنه و فایل صوتی رو توی out_path می‌نویسه.

    text: ‏۱ تا ۵۰۰ کاراکتر. language: ‏fa / en / auto.
    voice و speed اختیاری‌ان (اگه None باشن اصلاً ارسال نمی‌شن).
    response_format: ‏mp3 یا wav. مسیر فایل خروجی برگردونده می‌شه.
    """
    service = "تبدیل متن به گفتار"
    text = (text or "").strip()
    if not text:
        raise GfwError("متنی برای تبدیل به گفتار داده نشده.")
    if len(text) > 500:
        raise GfwError(
            "متن تبدیل به گفتار حداکثر ۵۰۰ کاراکتره؛ این متن %d کاراکتره."
            % len(text)
        )
    if language not in ("fa", "en", "auto"):
        raise GfwError("زبان گفتار باید fa یا en یا auto باشه.")
    if response_format not in ("mp3", "wav"):
        raise GfwError("فرمت خروجی گفتار باید mp3 یا wav باشه.")
    if speed is not None:
        try:
            speed = float(speed)
        except (TypeError, ValueError):
            raise GfwError("سرعت گفتار باید عدد باشه.")
        if not (0.5 <= speed <= 2.0):
            raise GfwError("سرعت گفتار باید بین 0.5 تا 2.0 باشه.")

    license_value = _license(ENV_TTS, service)
    payload = {
        "input": text,
        "language": language,
        "response_format": response_format,
    }
    if voice:
        payload["voice"] = voice
    if speed is not None:
        payload["speed"] = speed
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    # Edit 70: URL دقیق TTS توی متن داک نیست و مسیر قبلی
    # (/v1/tts/synthesize) ‏405 nginx داد. کاندیداهای هم‌سبک بقیه
    # سرویس‌های /v1 به ترتیب امتحان می‌شن؛ فقط 404/405/صفحه HTML
    # یعنی «این مسیر نیست» و میریم بعدی — 401/400/429/5xx همون‌جا
    # خطای نهایی‌ان (لایسنس بی‌خودی روی مسیرهای دیگه پخش نمی‌شه).
    attempts = [
        ("POST", BASE_URL + path, body, "application/json")
        for path in _TTS_PATHS
    ]
    # آخرین چاره: GET سبک قدیمی gfwdev با api_key کوئری (مثل
    # /youtube)؛ فقط وقتی همه POSTها 404/405 دادن بهش می‌رسیم.
    query = dict(payload, api_key=license_value, text=text)
    attempts.append((
        "GET",
        BASE_URL + _TTS_GET_PATH + "?"
        + urllib.parse.urlencode(query),
        None, None,
    ))
    status = headers = data = None
    for index, (method, url, req_body, ctype) in enumerate(attempts):
        status, headers, data = _request_raw(
            method, url, req_body, ctype,
            license_value, _TIMEOUT_TTS, service,
        )
        route_missing = status in (404, 405) or (
            status < 400 and _looks_html(headers, data))
        if not route_missing or index == len(attempts) - 1:
            break
    if status >= 400:
        raise _http_error_fa(status, data, license_value, service)
    audio = _binary_from_response(headers, data, license_value, service)
    return _write_output_file(out_path, audio, "فایل صوتی")


def stt(file_path, language="fa", model="base"):
    """فایل صوتی رو به متن تبدیل می‌کنه.

    Edit 70: پیش‌فرض language="fa" ـه؛ قبلاً ارسال نمی‌شد و
    تشخیص خودکار Whisper روی ویس فارسی خروجی درهم می‌داد.
    model: ‏tiny یا base (داک: tiny پیش‌فرض سرویسی، base دقیق‌تر —
    برای فارسی base می‌فرستیم). temperature=0 صریح ارسال می‌شه
    (داک: بالاترین ثبات، کمترین توهم). language=None یعنی
    تشخیص خودکار سرویس.
    برمی‌گردونه: {"text": str, "language": str, "duration": float|None}
    (duration از duration_seconds پاسخ سرویس میاد، به ثانیه.)
    """
    service = "تبدیل گفتار به متن"
    if model not in ("tiny", "base"):
        raise GfwError("مدل تبدیل گفتار به متن باید tiny یا base باشه.")
    file_bytes = _read_input_file(file_path, "فایل صوتی")
    license_value = _license(ENV_STT, service)

    fields = [("model", model), ("temperature", "0")]
    if language:
        fields.append(("language", language))
    _status, _headers, body = _post_multipart(
        _STT_PATH, fields, file_path, file_bytes,
        license_value, _TIMEOUT_STT, service,
    )
    data = _data_of(_parse_json(body, license_value, service))
    if "text" not in data:
        raise GfwError("پاسخ سرویس %s متن نداشت." % service)
    duration = data.get("duration_seconds", data.get("duration"))
    try:
        duration = float(duration) if duration is not None else None
    except (TypeError, ValueError):
        duration = None
    return {
        "text": data.get("text") or "",
        "language": data.get("language") or (language or ""),
        "duration": duration,
    }


def enhance_image(in_path, out_path, preset="quality", scale=2,
                  output_format="png"):
    """کیفیت عکس رو بالا می‌بره و نتیجه رو توی out_path می‌نویسه.

    داک: POST /v1/image-enhancement/enhance، preset ‏balanced
    (پیش‌فرض سرویسی)/quality/fast/denoise/upscale/restore،
    scale ‏۱/۲/۴، output_format ‏png/webp/jpeg.
    """
    service = "افزایش کیفیت عکس"
    if scale not in (1, 2, 4):
        raise GfwError("ضریب بزرگ‌نمایی عکس باید 1 یا 2 یا 4 باشه.")
    file_bytes = _read_input_file(in_path, "عکس")
    license_value = _license(ENV_IMAGE, service)
    fields = [
        ("preset", preset),
        ("scale", scale),
        ("output_format", output_format),
    ]
    _status, headers, body = _post_multipart(
        _ENHANCE_PATH, fields, in_path, file_bytes,
        license_value, _TIMEOUT_IMAGE, service,
    )
    image = _binary_from_response(headers, body, license_value, service)
    return _write_output_file(out_path, image, "عکس خروجی")


def remove_background(in_path, out_path, format="png",
                      background="transparent", alpha_matting=True):
    """پس‌زمینه عکس رو حذف می‌کنه و نتیجه رو توی out_path می‌نویسه.

    داک: POST /v1/background-remover/remove، format ‏png/webp/jpeg،
    background ‏transparent/white/black/custom، alpha_matting.
    """
    service = "حذف پس‌زمینه"
    file_bytes = _read_input_file(in_path, "عکس")
    license_value = _license(ENV_BG, service)
    fields = [
        ("format", format),
        ("background", background),
        ("alpha_matting", "true" if alpha_matting else "false"),
    ]
    _status, headers, body = _post_multipart(
        _BG_PATH, fields, in_path, file_bytes,
        license_value, _TIMEOUT_BG, service,
    )
    image = _binary_from_response(headers, body, license_value, service)
    return _write_output_file(out_path, image, "عکس خروجی")


def shorten(url, alias=None):
    """لینک رو کوتاه می‌کنه و لینک کوتاه رو برمی‌گردونه.

    داک: POST /v1/shortener/create با JSON ‏{url, custom_alias?}؛
    پاسخ data.short_url. alias نام دلخواه انتهای لینک کوتاهه.
    """
    service = "کوتاه‌کننده لینک"
    url = (url or "").strip()
    if not (url.startswith("http://") or url.startswith("https://")):
        raise GfwError("لینک باید با http:// یا https:// شروع بشه.")
    license_value = _license(ENV_SHORT, service)

    payload = {"url": url}
    alias = (alias or "").strip()
    if alias:
        payload["custom_alias"] = alias
    _status, _headers, body = _post_json(
        _SHORT_PATH, payload, license_value, _TIMEOUT_SHORT, service
    )
    data = _data_of(_parse_json(body, license_value, service))
    short_url = (
        data.get("short_url") or data.get("shortUrl") or data.get("url") or ""
    )
    short_url = str(short_url).strip()
    if not (short_url.startswith("http://") or short_url.startswith("https://")):
        raise GfwError("پاسخ سرویس %s لینک کوتاه نداشت." % service)
    return short_url
