<?php
/*
====================
TEROR HELPER BOT WEBHOOK (Edit 38)
====================

Standalone webhook endpoint for the HELPER bot (command 20,
ست هلپر [توکن]). The Python side validates the token via getMe,
stores it per-user in self_helper (one row per Telegram user id)
and points the helper bot's webhook here (RAILWAY_PUBLIC_DOMAIN
+ "/helper.php?uid=<user_id>").

The uid comes from the webhook URL's query string: this endpoint
answers ONLY through that user's own helper token. An unknown uid,
a missing uid or a user with no helper set exits silently — it
never falls back to Ali's helper for another user.

Authentication is the webhook itself: only Telegram delivers
updates to this URL, and every Bot API call below uses the stored
helper token via botWithToken() — the main bot's TOKEN is never
used here. The token is never echoed, logged or returned.

Handled updates:
  (a) inline_query  -> answerInlineQuery with ONE article holding
      the panel, so "@helperbot پنل" anywhere shows the panel.
  (b) callback_query "hp:<n>" (n = 1..21) -> editMessageText to
      that command's guide text, with a back button ("hp:menu").
  (c) callback_query "hp:menu" -> edit back to the panel + the
      full command keyboard.
  Every callback is answered (answerCallbackQuery) so the button
  stops spinning. All other updates are ignored.

DUPLICATION NOTE: HELPER_PANEL_TEXT / HELPER_GUIDE mirror
selfbot/main.py COMMANDS_TEXT / GUIDE_TEXT (single source of
truth is the Python panel). If the commands change, this map
must be updated too — the two texts must stay in the same order
(21 commands, ست هلپر is 20, تبدیل ویدیو به لینک is 21).
*/

error_reporting(E_ALL);
ini_set("display_errors", 0);
ini_set("log_errors", 1);

require_once __DIR__ . "/config.php";
require_once __DIR__ . "/database.php";
require_once __DIR__ . "/security.php";
require_once __DIR__ . "/functions.php";

$update = json_decode(file_get_contents("php://input"), true);
if (!is_array($update)) {
    http_response_code(200);
    echo "OK";
    exit;
}

// Acknowledge Telegram before running the (short) bot logic.
http_response_code(200);
header("Content-Type: text/plain; charset=utf-8");
echo "OK";
if (function_exists("fastcgi_finish_request")) {
    fastcgi_finish_request();
} else {
    if (function_exists("ob_get_level") && ob_get_level() > 0) {
        @ob_end_flush();
    }
    @flush();
}

$helperUid = 0;
if (isset($_GET["uid"]) && preg_match("/^\d+$/", (string)$_GET["uid"])) {
    $helperUid = (int)$_GET["uid"];
}
$helperToken = $helperUid > 0 ? selfHelperToken($helperUid) : null;
if ($helperToken === null) {
    // Unknown uid, no uid, or no helper set for this user —
    // nothing to answer with (and never Ali's helper for
    // another user).
    exit;
}

define("HELPER_SEP", "--------------------");
define("HELPER_PANEL_TEXT",
    "<b>دستورات سلف اتکر:</b>\n\n"
    . HELPER_SEP . "\n<b>دستور اول =</b> <code>پنل</code>\n"
    . HELPER_SEP . "\n<b>دستور دوم =</b> <code>راهنما</code>\n"
    . HELPER_SEP . "\n<b>دستور سوم =</b> <code>پینگ</code>\n"
    . HELPER_SEP . "\n<b>دستور چهارم =</b> <code>نصب اتکرها</code> <b>[N]</b>\n"
    . HELPER_SEP . "\n<b>دستور پنجم =</b> <code>ساعت روشن</code> <b>/</b> <code>ساعت خاموش</code>\n"
    . "<b>بخش دوم =</b> <code>فونت ساعت روشن</code> <b>/</b> <code>فونت ساعت خاموش</code>\n"
    . HELPER_SEP . "\n<b>دستور ششم =</b> <code>ساعت بیو روشن</code> <b>/</b> <code>ساعت بیو خاموش</code>\n"
    . "<b>بخش دوم =</b> <code>فونت ساعت بیو روشن</code> <b>/</b> <code>فونت ساعت بیو خاموش</code>\n"
    . HELPER_SEP . "\n<b>دستور هفتم =</b> <code>ریسنت روشن</code> <b>/</b> <code>ریسنت خاموش</code>\n"
    . HELPER_SEP . "\n<b>دستور هشتم =</b> <code>دانلود</code> <b>[لینک]</b>\n"
    . HELPER_SEP . "\n<b>دستور نهم =</b> <code>اسپم</code> <b>[سرعتی] [N] [متن]</b>\n"
    . HELPER_SEP . "\n<b>دستور دهم =</b> <code>تنظیم دشمن</code> <b>/</b> <code>حذف دشمن</code>\n"
    . "<b>بخش دوم =</b> <code>لیست دشمنان</code> <b>/</b> <code>پاکسازی دشمنان</code>\n"
    . HELPER_SEP . "\n<b>دستور یازدهم =</b> <code>آپدیت</code> <b>[@یوزرنیم]</b>\n"
    . HELPER_SEP . "\n<b>دستور دوازدهم =</b> <code>ساخت استیکر</code>\n"
    . HELPER_SEP . "\n<b>دستور سیزدهم =</b> <code>تبدیل به گیف</code>\n"
    . HELPER_SEP . "\n<b>دستور چهاردهم =</b> <code>تنظیم مدیر</code> <b>/</b> <code>حذف مدیر</code>\n"
    . "<b>بخش دوم =</b> <code>لیست مدیران</code> <b>/</b> <code>پاکسازی مدیران</code>\n"
    . HELPER_SEP . "\n<b>دستور پانزدهم =</b> <code>دانلودر روشن</code> <b>/</b> <code>دانلودر خاموش</code>\n"
    . HELPER_SEP . "\n<b>دستور شانزدهم =</b> <code>مشخصات</code>\n"
    . HELPER_SEP . "\n<b>دستور هفدهم =</b> <code>آیدی</code>\n"
    . HELPER_SEP . "\n<b>دستور هجدهم =</b> <code>تبدیل به ویدیو مسیج</code>\n"
    . HELPER_SEP . "\n<b>دستور نوزدهم =</b> <code>سیو</code> <b>[آیدی]</b>\n"
    . HELPER_SEP . "\n<b>دستور بیستم =</b> <code>ست هلپر</code> <b>[توکن]</b> <b>/</b> <code>ست هلپر حذف</code>\n"
    . HELPER_SEP . "\n<b>دستور بیست و یکم =</b> <code>تبدیل ویدیو به لینک</code>\n"
    . HELPER_SEP
);

// Short but complete guide sections, mirroring GUIDE_TEXT.
function helperGuideMap()
{
    return [
        1 => "<b>۱. پنل</b>\n<code>پنل</code> — لیست دستورات رو نشون می‌ده (همین پنل).",
        2 => "<b>۲. راهنما</b>\n<code>راهنما</code> — همین توضیحات رو نشون می‌ده.",
        3 => "<b>۳. پینگ</b>\n<code>پینگ</code> — پینگ سلف رو به میلی‌ثانیه نشون می‌ده.",
        4 => "<b>۴. نصب اتکرها</b>\n<code>نصب اتکرها [N]</code> — اتکرها رو توی همون گروهی که دستور رو توش زدی ادمین می‌کنه؛ اتکر اصلی فول دسترسی، بقیه فقط پیام. اگه عدد بدی (مثلاً <code>نصب اتکر 2</code>) فقط همون تعداد اد می‌شن؛ بدون عدد همه اد می‌شن.",
        5 => "<b>۵. ساعت</b>\n<code>ساعت روشن</code> / <code>ساعت خاموش</code> — ساعت تهران رو کنار اسمت می‌ذاره و سر هر دقیقه آپدیت می‌کنه.\n<b>بخش دوم — فونت ساعت:</b> <code>فونت ساعت روشن</code> / <code>فونت ساعت خاموش</code> — وقتی ساعت روشنه، عددهای ساعت هر دقیقه با یه فونت جدید نوشته می‌شن (۱۰ تا فونت). با خاموش کردنش عددها دوباره عادی می‌شن.",
        6 => "<b>۶. ساعت بیو</b>\n<code>ساعت بیو روشن</code> / <code>ساعت بیو خاموش</code> — ساعت تهران رو جلوی بیوت می‌ذاره و سر هر دقیقه آپدیت می‌کنه؛ بیوی قبلیت پاک نمی‌شه، فقط ساعت جلوش اضافه می‌شه و با خاموش کردن ساعت بیو، بیوت دقیقاً مثل قبل برمی‌گرده.\n<b>بخش دوم — فونت ساعت بیو:</b> <code>فونت ساعت بیو روشن</code> / <code>فونت ساعت بیو خاموش</code> — مثل فونت ساعت، عددهای ساعتِ بیو هر دقیقه با یه فونت جدید نوشته می‌شن (۱۰ تا فونت). با خاموش کردنش عددها دوباره عادی می‌شن.",
        7 => "<b>۷. ریسنت</b>\n<code>ریسنت روشن</code> / <code>ریسنت خاموش</code> — پیام‌های پاک‌شده پیوی (متن، عکس، ویدیو، فایل، عکس تایم‌دار، ویس، گیف، استیکر) رو با اسم و تایم توی سیو مسیج ذخیره می‌کنه. فایل‌های بزرگ‌تر از ۵۰۰ مگابایت موقع رسیدن دانلود نمی‌شن و موقع حذف هم قابل بازیابی نیستن.",
        8 => "<b>۸. دانلود</b>\n<code>دانلود [لینک]</code> — پیام اون لینک رو دانلود می‌کنه و توی سیو مسیج ذخیره می‌کنه (ویدیو مسیج و عکس تایم‌دار هم سیو می‌شن). مثال: <code>دانلود https://t.me/chan/123</code>",
        9 => "<b>۹. اسپم</b>\n<code>اسپم [N] [متن]</code> — متن رو N بار توی همین چت می‌فرسته (هر ۵ پیام ۲ ثانیه استراحت، حداکثر ۱۰۰۰). <code>اسپم سرعتی [N] [متن]</code> همون کار رو بدون استراحت می‌کنه. اگه روی پیام کسی ریپلای کنی و اسپم بزنی، همه پیام‌های اسپم هم روی پیام اون شخص ریپلای می‌شن.",
        10 => "<b>۱۰. دشمن</b>\n<code>تنظیم دشمن</code> / <code>حذف دشمن</code> — توی گروه روی پیام طرف ریپلای کن و دستور رو بزن (توی پیوی لازم به ریپلای نیست)؛ سلف خودش به پیام‌های اون شخص فقط با متن‌های ذخیره‌شده اتکر ریپلای می‌ده. <code>لیست دشمنان</code> لیست رو نشون می‌ده و <code>پاکسازی دشمنان</code> همه رو پاک می‌کنه.",
        11 => "<b>۱۱. آپدیت</b>\n<code>آپدیت [@یوزرنیم]</code> — پیوی‌ها رو بررسی می‌کنه؛ اگه ویدیو، عکس یا ویس تایم‌داری از دستش در رفته بود، سیوش می‌کنه. بدون آیدی، پیوی همون چت بررسی می‌شه.",
        12 => "<b>۱۲. ساخت استیکر</b>\n<code>ساخت استیکر</code> — روی یه عکس ریپلای کن؛ عکس تبدیل به استیکر می‌شه.",
        13 => "<b>۱۳. تبدیل به گیف</b>\n<code>تبدیل به گیف</code> — روی یه عکس یا ویدیو ریپلای کن؛ تبدیل به گیف می‌شه.",
        14 => "<b>۱۴. مدیر</b>\n<code>تنظیم مدیر</code> / <code>حذف مدیر</code> — فقط صاحب سلف می‌تونه مدیر بذاره (توی گروه روی پیام طرف ریپلای کن؛ توی پیوی لازم نیست). هرکی مدیر شد، دستورها رو باید با نقطه بزنه (مثلاً <code>.پینگ</code>) و فقط به دستورهای ۱ تا ۴، ۸ تا ۱۰، ۱۲ و ۱۳ دسترسی داره. <code>لیست مدیران</code> لیست رو نشون می‌ده و <code>پاکسازی مدیران</code> همه رو پاک می‌کنه.",
        15 => "<b>۱۵. دانلودر</b>\n<code>دانلودر روشن</code> / <code>دانلودر خاموش</code> — اینستا و تیکتاک و شورت ویدیوهای یوتیوب (فقط شورت، نه ویدیوهای معمولی یوتیوب). وقتی روشنه، هرجا لینک این سه‌تا فرستاده بشه، پیام لینک همون لحظه حذف می‌شه و ویدیوش بدون کپشن فرستاده می‌شه.",
        16 => "<b>۱۶. مشخصات</b>\n<code>مشخصات</code> — مشخصات سلف رو نشون می‌ده: اکانت، وضعیت دستورها، و وضعیت تریال ریلوی (چقدر استفاده شده و چقدر مونده).",
        17 => "<b>۱۷. آیدی</b>\n<code>آیدی</code> — روی پیام کسی ریپلای کن؛ پروفایلش رو با آیدی و آیدی عددی و بقیه مشخصاتش نشون می‌ده. توی پیوی همون شخص رو نشون می‌ده.",
        18 => "<b>۱۸. تبدیل به ویدیو مسیج</b>\n<code>تبدیل به ویدیو مسیج</code> — روی یه ویدیو ریپلای کن؛ تبدیل به ویدیو مسیج (گرد) می‌شه.",
        19 => "<b>۱۹. سیو</b>\n<code>سیو [آیدی]</code> — روی پیام کسی ریپلای کن و فقط بنویس سیو؛ اون پیام می‌ره توی سیو مسیج و پیام «سیو» خودت از چت پاک می‌شه. اگه جلوش آیدی بدی (مثلاً <code>سیو 123456789</code> یا <code>سیو @user</code>) پیام به همون آیدی فور می‌شه، نه سیو مسیج. بدون ریپلای هیچی نمی‌شه.",
        20 => "<b>۲۰. ست هلپر</b>\n<code>ست هلپر [توکن]</code> — توکن ربات هلپر رو بزن تا پنل از طریق ربات بیاد. اول خود ربات رو /start کن، بعد اینلاین مودش رو توی BotFather روشن کن (/setinline). برای حذف هلپر (و وب‌هوکش): <code>ست هلپر حذف</code> — پنل دوباره متنی میاد.",
        21 => "<b>۲۱. تبدیل ویدیو به لینک</b>\n<code>تبدیل ویدیو به لینک</code> — روی یه ویدیو یا فایل ریپلای کن؛ لینکش رو می‌گیری. تا ۵۰۰ مگابایت برای سابسکرایبر، بدون محدودیت برای اونر.",
    ];
}
function helperCommandNames()
{
    return [
        1 => "پنل", 2 => "راهنما", 3 => "پینگ", 4 => "نصب اتکرها",
        5 => "ساعت", 6 => "ساعت بیو", 7 => "ریسنت", 8 => "دانلود",
        9 => "اسپم", 10 => "دشمن", 11 => "آپدیت", 12 => "ساخت استیکر",
        13 => "تبدیل به گیف", 14 => "مدیر", 15 => "دانلودر",
        16 => "مشخصات", 17 => "آیدی", 18 => "تبدیل به ویدیو مسیج",
        19 => "سیو", 20 => "ست هلپر", 21 => "تبدیل ویدیو به لینک",
    ];
}
function helperFaNum($n)
{
    return str_replace(
        ["0", "1", "2", "3", "4", "5", "6", "7", "8", "9"],
        ["۰", "۱", "۲", "۳", "۴", "۵", "۶", "۷", "۸", "۹"],
        (string)$n
    );
}
function helperMenuKeyboard()
{
    $names = helperCommandNames();
    $rows = [];
    $row = [];
    foreach ($names as $n => $name) {
        $row[] = ["text" => helperFaNum($n) . ". " . $name, "callback_data" => "hp:" . $n];
        if (count($row) === 2) {
            $rows[] = $row;
            $row = [];
        }
    }
    if ($row) {
        $rows[] = $row;
    }
    return ["inline_keyboard" => $rows];
}
function helperBackKeyboard()
{
    return ["inline_keyboard" => [[["text" => "↩️ برگشت به پنل", "callback_data" => "hp:menu"]]]];
}

// (a) inline_query -> the panel as a single article.
if (is_array($update["inline_query"] ?? null)) {
    $q = $update["inline_query"];
    botWithToken($helperToken, "answerInlineQuery", [
        "inline_query_id" => $q["id"] ?? "",
        "cache_time" => 0,
        "results" => json_encode([
            [
                "type" => "article",
                "id" => "panel",
                "title" => "پنل سلف اتکر",
                "description" => "دستورات سلف اتکر — روی پنل بزن تا بیاد",
                "input_message_content" => [
                    "message_text" => HELPER_PANEL_TEXT,
                    "parse_mode" => "HTML",
                ],
                "reply_markup" => helperMenuKeyboard(),
            ],
        ], JSON_UNESCAPED_UNICODE),
    ]);
    exit;
}

// (b/c) callback_query -> a guide section, or back to the menu.
if (is_array($update["callback_query"] ?? null)) {
    $cb = $update["callback_query"];
    $data = (string)($cb["data"] ?? "");
    if ($data === "hp:menu" || preg_match("/^hp:(\d+)$/", $data, $m)) {
        botWithToken($helperToken, "answerCallbackQuery", [
            "callback_query_id" => $cb["id"] ?? "",
        ]);
        $msg = $cb["message"] ?? [];
        $chatId = $msg["chat"]["id"] ?? 0;
        $msgId = $msg["message_id"] ?? 0;
        if ($chatId && $msgId) {
            if ($data === "hp:menu") {
                $text = HELPER_PANEL_TEXT;
                $kb = helperMenuKeyboard();
            } else {
                $n = (int)$m[1];
                $guide = helperGuideMap();
                if (!isset($guide[$n])) {
                    exit;
                }
                $text = $guide[$n];
                $kb = helperBackKeyboard();
            }
            botWithToken($helperToken, "editMessageText", [
                "chat_id" => $chatId,
                "message_id" => $msgId,
                "parse_mode" => "HTML",
                "text" => $text,
                "reply_markup" => json_encode($kb, JSON_UNESCAPED_UNICODE),
            ]);
        }
    }
    exit;
}

// Any other update (message, my_chat_member, ...) is ignored.
exit;
