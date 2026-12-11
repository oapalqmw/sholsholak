<?php
/*
====================
TEROR HELPER BOT WEBHOOK (Edit 42)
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

Edit 42 — the FULL glass-menu panel. Edit 41 summoned the panel
with ONE button only (راهنما); now the inline article carries
the full main menu (10 rows, every option) and every option
leads to its own page. The panel state lives in
helper_panel_state and the self's work queue in helper_actions
(both in the self's own db — main db for Ali, selfbot_<uid>.db
for a subscriber — see functions.php; the Python side polls the
same two tables). This endpoint answers:
  (a) inline_query  -> answerInlineQuery with ONE article:
      text «پنل باز شد» + the MAIN MENU keyboard. Owner-only:
      anyone else gets an EMPTY results answer (still answered,
      so the query does not spin).
  (b) callback_query -> access control first (a non-owner gets
      an alert «این پنل فقط برای صاحب سلفه» and NO edit), then
      the panel identity (chat + message id) is recorded, the
      callback is answered, and the data is routed:
        hm:<page>   pages (menu, profile, guide, recent,
                    downloader, spam, enemy, manager, ping,
                    install, download, update, sticker, gif,
                    videonote, save, videolink, specs, id,
                    sethelper)
        ht:<key>    flip one of the 8 toggles via selfSetToggle
                    (clock/font linkage enforced there) and
                    re-render the page the toggle belongs to
        hs:mode:… / hs:count:<n> / hs:start / hs:stop / hs:back
                    the spam flow state machine (see below)
        ha:<action> fire-and-forget actions (ping, install,
                    specs, helperdel) — written to
                    helper_actions for the Python side to run
        he:/hg:      enemy / manager set, delete, list, clear
        hi:me       render the owner's numeric id
        hp:guide / hp:menu — LEGACY (Edit 41) aliases for the
                    guide page and the main menu.
      Every editMessageText carries the FULL keyboard of the page
      it renders (never a stale keyboard). The guide edit has
      ONLY the back button; a >4000-char guide is split, the
      first chunk edits the panel message and the rest follow as
      plain messages.
  (c) Every other update (message, my_chat_member, ...) is
      ignored — replies to the panel are captured by the PYTHON
      side (reply capture), not here.

Button styles (Bot API 9.4 inline-button "style"): primary
(blue) = navigation + main actions; success (green) = an ON
toggle; danger (red) = an OFF toggle, بازگشت, سرعتی, delete /
clear buttons, استپ اسپم. Suggested count numbers: primary.
شروع اسپم: primary.

Spam flow: hs:mode:normal|fast -> awaiting='spam_text' (the
Python side captures the reply: text, sticker or gif, and
re-renders the count page); hs:count:<n> (5..1000, else no state
change, no edit) -> the start page; hs:start -> a spam_start
action row (job_id = spam_job_id+1) + the running page;
hs:stop -> a spam_stop action row + back to the start page.
The Python side confirms/completes via its own panel edits.

DUPLICATION NOTE: helperGuideText() mirrors GUIDE_TEXT_1 +
GUIDE_TEXT_2 in selfbot/main.py (single source of truth is the
Python side). If the commands change, this file must be updated
too — the two texts must stay in the same order (21 commands,
ست هلپر is 20, تبدیل ویدیو به لینک is 21). No text ends with a
separator line (Edit 41 — the last line is the last command,
never dashes). HELPER_PANEL_TEXT (the old menu-as-text) is
GONE in Edit 42: the panel text is «پنل باز شد» and the menu is
the buttons.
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

// The panel text: the message says «پنل باز شد» and the menu IS
// the buttons (Edit 42 — the old menu-as-text is gone).
define("HELPER_MENU_TEXT", "<b>⚡ پنل باز شد</b>");

// The full guide (both parts, mirroring GUIDE_TEXT_1 +
// GUIDE_TEXT_2). Shown when the راهنما button is tapped.
function helperGuideText()
{
    return "<b>راهنمای سلف اتکر:</b>\n\n"
        . "<b>۱. پنل</b>\n"
        . "<code>پنل</code> — لیست دستورات رو نشون می‌ده (همین پنل).\n\n"
        . "<b>۲. راهنما</b>\n"
        . "<code>راهنما</code> — همین توضیحات رو نشون می‌ده.\n\n"
        . "<b>۳. پینگ</b>\n"
        . "<code>پینگ</code> — پینگ سلف رو به میلی‌ثانیه نشون می‌ده.\n\n"
        . "<b>۴. نصب اتکرها</b>\n"
        . "<code>نصب اتکرها [N]</code> — اتکرها رو توی همون گروهی که دستور رو توش زدی ادمین می‌کنه؛ اتکر اصلی فول دسترسی، بقیه فقط پیام. اگه عدد بدی (مثلاً <code>نصب اتکر 2</code>) فقط همون تعداد اد می‌شن؛ بدون عدد همه اد می‌شن.\n\n"
        . "<b>۵. ساعت</b>\n"
        . "<code>ساعت روشن</code> / <code>ساعت خاموش</code> — ساعت تهران رو کنار اسمت می‌ذاره و سر هر دقیقه آپدیت می‌کنه.\n"
        . "<b>بخش دوم — فونت ساعت:</b> <code>فونت ساعت روشن</code> / <code>فونت ساعت خاموش</code> — وقتی ساعت روشنه، عددهای ساعت هر دقیقه با یه فونت جدید نوشته می‌شن (۱۰ تا فونت). با خاموش کردنش عددها دوباره عادی می‌شن.\n\n"
        . "<b>۶. ساعت بیو</b>\n"
        . "<code>ساعت بیو روشن</code> / <code>ساعت بیو خاموش</code> — ساعت تهران رو جلوی بیوت می‌ذاره و سر هر دقیقه آپدیت می‌کنه؛ بیوی قبلیت پاک نمی‌شه، فقط ساعت جلوش اضافه می‌شه و با خاموش کردن ساعت بیو، بیوت دقیقاً مثل قبل برمی‌گرده.\n"
        . "<b>بخش دوم — فونت ساعت بیو:</b> <code>فونت ساعت بیو روشن</code> / <code>فونت ساعت بیو خاموش</code> — مثل فونت ساعت، عددهای ساعتِ بیو هر دقیقه با یه فونت جدید نوشته می‌شن (۱۰ تا فونت). با خاموش کردنش عددها دوباره عادی می‌شن.\n\n"
        . "<b>۷. ریسنت</b>\n"
        . "<code>ریسنت روشن</code> / <code>ریسنت خاموش</code> — پیام‌های پاک‌شده پیوی (متن، عکس، ویدیو، فایل، عکس تایم‌دار، ویس، گیف، استیکر) رو با اسم و تایم توی سیو مسیج ذخیره می‌کنه. فقط پیام‌های تایم‌دار موقع رسیدن هم جدا سیو می‌شن (چون زود ناپدید می‌شن)؛ بقیه فقط وقتی حذف بشن سیو می‌شن. اگه ویدیو مسیج سیو شد، مشخصاتش زیرش ریپلای می‌شه. فایل‌های بزرگ‌تر از ۵۰۰ مگابایت موقع رسیدن دانلود نمی‌شن و موقع حذف هم قابل بازیابی نیستن.\n\n"
        . "<b>۸. دانلود</b>\n"
        . "<code>دانلود [لینک]</code> — پیام اون لینک رو دانلود می‌کنه و توی سیو مسیج ذخیره می‌کنه (ویدیو مسیج و عکس تایم‌دار هم سیو می‌شن). اگه آهنگ بود، اسم و اسم خواننده و کاورش مثل اصل حفظ می‌شه. مثال: <code>دانلود https://t.me/chan/123</code>\n\n"
        . "<b>۹. اسپم</b>\n"
        . "<code>اسپم [N] [متن]</code> — متن رو N بار توی همین چت می‌فرسته (هر ۵ پیام ۲ ثانیه استراحت، حداکثر ۱۰۰۰). <code>اسپم سرعتی [N] [متن]</code> همون کار رو بدون استراحت می‌کنه. دستور پاک می‌شه و پیام موفقیت نمیاد — خود اسپم معلومه. اگه روی پیام کسی ریپلای کنی و اسپم بزنی، همه پیام‌های اسپم هم روی پیام اون شخص ریپلای می‌شن.\n\n"
        . "<b>۱۰. دشمن</b>\n"
        . "<code>تنظیم دشمن</code> / <code>حذف دشمن</code> — توی گروه روی پیام طرف ریپلای کن و دستور رو بزن (توی پیوی لازم به ریپلای نیست)؛ دشمن وارد لیست دشمنای سلف می‌شه (نه دشمنان اتکر) و سلف خودش به پیام‌های اون شخص فقط با متن‌های ذخیره‌شده اتکر ریپلای می‌ده. دستور پاک می‌شه و پیام موفقیتش می‌ره توی سیو مسیج. <code>لیست دشمنان</code> لیست رو نشون می‌ده و <code>پاکسازی دشمنان</code> همه رو پاک می‌کنه.\n\n"
        . "<b>۱۱. آپدیت</b>\n"
        . "<code>آپدیت [@یوزرنیم]</code> — پیوی‌ها رو بررسی می‌کنه؛ اگه ویدیو، عکس یا ویس تایم‌داری از دستش در رفته بود، سیوش می‌کنه. بدون آیدی، پیوی همون چت بررسی می‌شه.\n\n"
        . "<b>۱۲. ساخت استیکر</b>\n"
        . "<code>ساخت استیکر</code> — روی یه عکس ریپلای کن؛ عکس تبدیل به استیکر می‌شه.\n\n"
        . "<b>۱۳. تبدیل به گیف</b>\n"
        . "<code>تبدیل به گیف</code> — روی یه عکس یا ویدیو ریپلای کن؛ تبدیل به گیف می‌شه.\n\n"
        . "<b>۱۴. مدیر</b>\n"
        . "<code>تنظیم مدیر</code> / <code>حذف مدیر</code> — فقط صاحب سلف می‌تونه مدیر بذاره (توی گروه روی پیام طرف ریپلای کن؛ توی پیوی لازم نیست). هرکی مدیر شد، دستورها رو باید با نقطه بزنه (مثلاً <code>.پینگ</code>) و فقط به دستورهای ۱ تا ۴، ۸ تا ۱۰، ۱۲ و ۱۳ دسترسی داره. <code>لیست مدیران</code> لیست رو نشون می‌ده و <code>پاکسازی مدیران</code> همه رو پاک می‌کنه.\n\n"
        . "<b>۱۵. دانلودر</b>\n"
        . "<code>دانلودر روشن</code> / <code>دانلودر خاموش</code> — اینستا و تیکتاک و شورت ویدیوهای یوتیوب (فقط شورت، نه ویدیوهای معمولی یوتیوب). وقتی روشنه، هرجا لینک این سه‌تا فرستاده بشه (توی هر چت یا پیوی)، پیام لینک همون لحظه حذف می‌شه و ویدیوش بدون کپشن فرستاده می‌شه.\n\n"
        . "<b>۱۶. مشخصات</b>\n"
        . "<code>مشخصات</code> — مشخصات سلف رو نشون می‌ده: اکانت، وضعیت دستورها، و وضعیت تریال ریلوی (چقدر استفاده شده و چقدر مونده).\n\n"
        . "<b>۱۷. آیدی</b>\n"
        . "<code>آیدی</code> — روی پیام کسی ریپلای کن؛ پروفایلش رو با آیدی و آیدی عددی و بقیه مشخصاتش نشون می‌ده. توی پیوی همون شخص رو نشون می‌ده.\n\n"
        . "<b>۱۸. تبدیل به ویدیو مسیج</b>\n"
        . "<code>تبدیل به ویدیو مسیج</code> — روی یه ویدیو ریپلای کن؛ تبدیل به ویدیو مسیج (گرد) می‌شه.\n\n"
        . "<b>۱۹. سیو</b>\n"
        . "<code>سیو [آیدی]</code> — روی پیام کسی ریپلای کن و فقط بنویس سیو؛ اون پیام می‌ره توی سیو مسیج و پیام «سیو» خودت از چت پاک می‌شه (تو چت طرف هیچی دیده نمی‌شه). اگه جلوش آیدی بدی (مثلاً <code>سیو 123456789</code> یا <code>سیو @user</code>) پیام به همون آیدی فور می‌شه، نه سیو مسیج. بدون ریپلای هیچی نمی‌شه.\n\n"
        . "<b>۲۰. ست هلپر</b>\n"
        . "<code>ست هلپر [توکن]</code> — توکن ربات هلپر رو از BotFather بگیر و بزن؛ هلپر برای پنله: با @یوزرنیم ربات می‌تونی پنل رو هرجا صدا بزنی؛ اینلاین مودش باید توی BotFather روشن باشه (/setinline). /start لازم نیست. خود دستور <code>پنل</code> هلپر رو همون‌جا که می‌زنیش احضار می‌کنه و پنل ربات همونجا میاد (اگه هلپر ست نباشه یا احضار نشه، پنل متنی میاد). برای حذف هلپر (و وب‌هوکش): <code>ست هلپر حذف</code>.\n\n"
        . "<b>۲۱. تبدیل ویدیو به لینک</b>\n"
        . "<code>تبدیل ویدیو به لینک</code> — روی یه ویدیو یا فایل ریپلای کن؛ تبدیل به لینک دانلود می‌شه (قابل استفاده توی AMD). برای سابسکرایبرها تا ۵۰۰ مگابایت، برای اونر اصلی بدون محدودیت. لینک ۷ روز اعتبار داره.";
}
function helperSplitText($text, $limit = 4000)
{
    // Split a long message on newline boundaries into <= $limit
    // char chunks (Edit 40 — the guide must never exceed
    // Telegram's 4,096-char editMessageText limit; the full guide
    // is ~4,300 chars, so it always splits into two).
    if (mb_strlen($text, "UTF-8") <= $limit) {
        return [$text];
    }
    $chunks = [];
    $cur = "";
    foreach (explode("\n", $text) as $line) {
        $piece = $cur === "" ? $line : $cur . "\n" . $line;
        if (mb_strlen($piece, "UTF-8") > $limit && $cur !== "") {
            $chunks[] = $cur;
            $cur = $line;
        } else {
            $cur = $piece;
        }
    }
    if ($cur !== "") {
        $chunks[] = $cur;
    }
    return $chunks ?: [$text];
}

// ---------- buttons / keyboards ----------
// One button. $style is the Bot API 9.4 inline-button style:
// "primary" (blue), "success" (green), "danger" (red).
function helperBtn($text, $data, $style = null)
{
    $b = ["text" => $text, "callback_data" => $data];
    if ($style !== null) {
        $b["style"] = $style;
    }
    return $b;
}
// The MAIN MENU (exact layout — Edit 42 contract):
//  1 [پروفایل]  2 [راهنما]  3 [دانلودر | ریسنت]
//  4 [اسپم | دشمن]  5 [پینگ | مشخصات | آیدی]
//  6 [نصب اتکرها | مدیر]  7 [دانلود | آپدیت]
//  8 [ساخت استیکر | تبدیل به گیف]
//  9 [تبدیل به ویدیو مسیج | سیو]
// 10 [ست هلپر | تبدیل ویدیو به لینک]
function helperMainMenuKeyboard()
{
    return ["inline_keyboard" => [
        [helperBtn("پروفایل", "hm:profile", "primary")],
        [helperBtn("راهنما", "hm:guide", "primary")],
        [helperBtn("دانلودر", "hm:downloader", "primary"), helperBtn("ریسنت", "hm:recent", "primary")],
        [helperBtn("اسپم", "hm:spam", "primary"), helperBtn("دشمن", "hm:enemy", "primary")],
        [helperBtn("پینگ", "hm:ping", "primary"), helperBtn("مشخصات", "hm:specs", "primary"), helperBtn("آیدی", "hm:id", "primary")],
        [helperBtn("نصب اتکرها", "hm:install", "primary"), helperBtn("مدیر", "hm:manager", "primary")],
        [helperBtn("دانلود", "hm:download", "primary"), helperBtn("آپدیت", "hm:update", "primary")],
        [helperBtn("ساخت استیکر", "hm:sticker", "primary"), helperBtn("تبدیل به گیف", "hm:gif", "primary")],
        [helperBtn("تبدیل به ویدیو مسیج", "hm:videonote", "primary"), helperBtn("سیو", "hm:save", "primary")],
        [helperBtn("ست هلپر", "hm:sethelper", "primary"), helperBtn("تبدیل ویدیو به لینک", "hm:videolink", "primary")],
    ]];
}
// بازگشت — back to the main menu (every page's last row, unless
// the contract names another target: spam pages use hs:back /
// the count page, enemy/manager prompts use their parent page).
function helperBackKeyboard()
{
    return ["inline_keyboard" => [[helperBtn("↩️ بازگشت", "hm:menu", "danger")]]];
}
function helperBackKeyboardTo($data)
{
    return ["inline_keyboard" => [[helperBtn("↩️ بازگشت", $data, "danger")]]];
}
// A toggle button: «✓ label» green when on, «✗ label» red when
// off — read LIVE from the db on every render.
function helperToggleButton($label, $key, $toggles)
{
    $on = !empty($toggles[$key]);
    return helperBtn(($on ? "✓ " : "✗ ") . $label, "ht:" . $key, $on ? "success" : "danger");
}

// ---------- Bot API wrappers (all through the helper token) ----------
function helperEdit($token, $chatId, $msgId, $text, $kb)
{
    return botWithToken($token, "editMessageText", [
        "chat_id" => $chatId,
        "message_id" => $msgId,
        "parse_mode" => "HTML",
        "text" => $text,
        "reply_markup" => json_encode($kb, JSON_UNESCAPED_UNICODE),
    ]);
}
function helperSend($token, $chatId, $text)
{
    return botWithToken($token, "sendMessage", [
        "chat_id" => $chatId,
        "parse_mode" => "HTML",
        "text" => $text,
    ]);
}
function helperAnswer($token, $cbId, $text = null, $alert = false)
{
    $d = ["callback_query_id" => $cbId];
    if ($text !== null) {
        $d["text"] = $text;
    }
    if ($alert) {
        $d["show_alert"] = true;
    }
    return botWithToken($token, "answerCallbackQuery", $d);
}

// ---------- page rendering ----------
// Returns [text, keyboard] for a page. $state is the fresh
// helperPanelState row; $extra carries page-specific data
// (e.g. a "stopped" notice for the spam start page, the id
// detail for the id page). Every page's text shows its commands
// as COPYABLE text (<code>…</code>).
function helperPage($uid, $page, $state, $extra = null)
{
    $toggles = helperPanelToggles($uid);
    $back = helperBackKeyboard();
    switch ($page) {
        case "menu":
            return [HELPER_MENU_TEXT, helperMainMenuKeyboard()];
        case "profile":
            $text = "<b>👤 پروفایل — ساعت و فونت:</b>\n\n"
                . "<code>ساعت روشن</code> / <code>ساعت خاموش</code>\n"
                . "<code>فونت ساعت روشن</code> / <code>فونت ساعت خاموش</code>\n"
                . "<code>ساعت بیو روشن</code> / <code>ساعت بیو خاموش</code>\n"
                . "<code>فونت ساعت بیو روشن</code> / <code>فونت ساعت بیو خاموش</code>";
            $kb = ["inline_keyboard" => [
                [helperToggleButton("ساعت", "clock_on", $toggles), helperToggleButton("فونت ساعت", "font_clock_on", $toggles)],
                [helperToggleButton("ساعت بیو", "bio_clock_on", $toggles), helperToggleButton("فونت ساعت بیو", "font_bio_clock_on", $toggles)],
                [helperBtn("↩️ بازگشت", "hm:menu", "danger")],
            ]];
            return [$text, $kb];
        case "recent":
            $text = "<b>⏪ ریسنت:</b>\n\n<code>ریسنت روشن</code> / <code>ریسنت خاموش</code>\n\nپیام‌های پاک‌شده پیوی رو با اسم و تایم توی سیو مسیج ذخیره می‌کنه.";
            $kb = ["inline_keyboard" => [
                [helperToggleButton("ریسنت", "recent_on", $toggles)],
                [helperBtn("↩️ بازگشت", "hm:menu", "danger")],
            ]];
            return [$text, $kb];
        case "downloader":
            $text = "<b>⬇️ دانلودر:</b>\n\n<code>دانلودر روشن</code> / <code>دانلودر خاموش</code>\n\nلینک‌های اینستا، تیکتاک و شورت یوتیوب رو حذف می‌کنه و ویدیوش رو بدون کپشن می‌فرسته.";
            $kb = ["inline_keyboard" => [
                [helperToggleButton("دانلودر", "downloader_on", $toggles)],
                [helperBtn("↩️ بازگشت", "hm:menu", "danger")],
            ]];
            return [$text, $kb];
        case "videolink":
            $text = "<b>🔗 تبدیل ویدیو به لینک:</b>\n\n<code>تبدیل ویدیو به لینک</code>\n\nویدیو یا فایل رو به همین پیام ریپلای کن.";
            $kb = ["inline_keyboard" => [
                [helperToggleButton("تبدیل ویدیو به لینک", "video_link_on", $toggles)],
                [helperBtn("↩️ بازگشت", "hm:menu", "danger")],
            ]];
            return [$text, $kb];
        case "spam":
            $text = "<b>📣 اسپم:</b>\n\n<code>اسپم [N] [متن]</code>\n<code>اسپم سرعتی [N] [متن]</code>\n\nاول حالت رو انتخاب کن، بعد متن رو ریپلای کن (متن، استیکر یا گیف)، بعد تعداد رو بزن.";
            $kb = ["inline_keyboard" => [
                [helperBtn("اسپم معمولی", "hs:mode:normal", "primary"), helperBtn("سرعتی", "hs:mode:fast", "danger")],
                [helperBtn("↩️ بازگشت", "hm:menu", "danger")],
            ]];
            return [$text, $kb];
        case "spam_text":
            $text = "متن اسپم رو به همین پیام ریپلای کن (متن، استیکر یا گیف)";
            return [$text, helperBackKeyboardTo("hs:back")];
        case "spam_count":
            $text = helperSpamSummary($state) . "\n\nتعداد رو انتخاب کن:";
            $kb = ["inline_keyboard" => [
                [helperBtn("50", "hs:count:50", "primary"), helperBtn("100", "hs:count:100", "primary")],
                [helperBtn("150", "hs:count:150", "primary"), helperBtn("200", "hs:count:200", "primary")],
                [helperBtn("↩️ بازگشت", "hs:back", "danger")],
            ]];
            return [$text, $kb];
        case "spam_start":
            $text = ($extra === "stopped" ? "⏸ اسپم متوقف شد\n\n" : "") . helperSpamSummary($state);
            $kb = ["inline_keyboard" => [
                [helperBtn("شروع اسپم", "hs:start", "primary")],
                [helperBtn("↩️ بازگشت", "hs:count", "danger")],
            ]];
            return [$text, $kb];
        case "spam_running":
            $text = "⏳ اسپم در حال اجراست...\n\n" . helperSpamSummary($state);
            $kb = ["inline_keyboard" => [
                [helperBtn("استپ اسپم", "hs:stop", "danger")],
                [helperBtn("↩️ بازگشت", "hm:menu", "danger")],
            ]];
            return [$text, $kb];
        case "enemy":
            $text = "<b>⚔️ دشمن:</b>\n\n<code>تنظیم دشمن</code> / <code>حذف دشمن</code>\n<code>لیست دشمنان</code> / <code>پاکسازی دشمنان</code>";
            $kb = ["inline_keyboard" => [
                [helperBtn("تنظیم دشمن", "he:set", "primary"), helperBtn("حذف دشمن", "he:del", "danger")],
                [helperBtn("لیست دشمنان", "he:list", "primary"), helperBtn("پاکسازی دشمنان", "he:clear", "danger")],
                [helperBtn("↩️ بازگشت", "hm:menu", "danger")],
            ]];
            return [$text, $kb];
        case "enemy_set":
            return ["یوزرنیم یا آیدی رو به همین پیام ریپلای کن", helperBackKeyboardTo("hm:enemy")];
        case "enemy_del":
            return ["یوزرنیم یا آیدی رو به همین پیام ریپلای کن", helperBackKeyboardTo("hm:enemy")];
        case "enemy_list":
            $rows = helperPanelEnemies($uid);
            if (!$rows) {
                $text = "لیست دشمنان خالیه.";
            } else {
                $lines = ["<b>⚔️ لیست دشمنان:</b>"];
                foreach ($rows as $r) {
                    $name = trim((string)($r["first_name"] ?? ""));
                    $un = trim((string)($r["username"] ?? ""));
                    $lines[] = "• " . htmlspecialchars($name !== "" ? $name : ("@" . $un), ENT_QUOTES, "UTF-8")
                        . ($un !== "" ? " (@" . htmlspecialchars($un, ENT_QUOTES, "UTF-8") . ")" : "")
                        . " — <code>" . (int)$r["user_id"] . "</code>";
                }
                $text = implode("\n", $lines);
            }
            return [$text, helperBackKeyboardTo("hm:enemy")];
        case "enemy_cleared":
            return ["لیست دشمنان پاک شد.", helperBackKeyboardTo("hm:enemy")];
        case "manager":
            $text = "<b>👑 مدیر:</b>\n\n<code>تنظیم مدیر</code> / <code>حذف مدیر</code>\n<code>لیست مدیران</code> / <code>پاکسازی مدیران</code>";
            $kb = ["inline_keyboard" => [
                [helperBtn("تنظیم مدیر", "hg:set", "primary"), helperBtn("حذف مدیر", "hg:del", "danger")],
                [helperBtn("لیست مدیران", "hg:list", "primary"), helperBtn("پاکسازی مدیران", "hg:clear", "danger")],
                [helperBtn("↩️ بازگشت", "hm:menu", "danger")],
            ]];
            return [$text, $kb];
        case "manager_set":
            return ["یوزرنیم یا آیدی رو به همین پیام ریپلای کن", helperBackKeyboardTo("hm:manager")];
        case "manager_del":
            return ["یوزرنیم یا آیدی رو به همین پیام ریپلای کن", helperBackKeyboardTo("hm:manager")];
        case "manager_list":
            $rows = helperPanelManagers($uid);
            if (!$rows) {
                $text = "لیست مدیران خالیه.";
            } else {
                $lines = ["<b>👑 لیست مدیران:</b>"];
                foreach ($rows as $r) {
                    $name = trim((string)($r["first_name"] ?? ""));
                    $un = trim((string)($r["username"] ?? ""));
                    $lines[] = "• " . htmlspecialchars($name !== "" ? $name : ("@" . $un), ENT_QUOTES, "UTF-8")
                        . ($un !== "" ? " (@" . htmlspecialchars($un, ENT_QUOTES, "UTF-8") . ")" : "")
                        . " — <code>" . (int)$r["user_id"] . "</code>";
                }
                $text = implode("\n", $lines);
            }
            return [$text, helperBackKeyboardTo("hm:manager")];
        case "manager_cleared":
            return ["لیست مدیران پاک شد.", helperBackKeyboardTo("hm:manager")];
        case "ping":
            $text = "<b>🏓 پینگ:</b>\n\n<code>پینگ</code>";
            $kb = ["inline_keyboard" => [
                [helperBtn("اجرای پینگ", "ha:ping", "primary")],
                [helperBtn("↩️ بازگشت", "hm:menu", "danger")],
            ]];
            return [$text, $kb];
        case "ping_wait":
            return ["⏳ در حال اندازه‌گیری پینگ...", $back];
        case "install":
            $text = "<b>⬇️ نصب اتکرها:</b>\n\n<code>نصب اتکرها [N]</code>\n\nاتکرها رو توی همین گروه ادمین می‌کنه.";
            $kb = ["inline_keyboard" => [
                [helperBtn("نصب در همین گروه", "ha:install", "primary")],
                [helperBtn("↩️ بازگشت", "hm:menu", "danger")],
            ]];
            return [$text, $kb];
        case "install_wait":
            return ["⏳ نصب شروع شد...", $back];
        case "specs":
            $text = "<b>📊 مشخصات:</b>\n\n<code>مشخصات</code>\n\nمشخصات سلف، وضعیت دستورها و تریال ریلوی.";
            $kb = ["inline_keyboard" => [
                [helperBtn("نمایش مشخصات", "ha:specs", "primary")],
                [helperBtn("↩️ بازگشت", "hm:menu", "danger")],
            ]];
            return [$text, $kb];
        case "specs_wait":
            return ["⏳ در حال گرفتن مشخصات...", $back];
        case "download":
            $text = "<b>⬇️ دانلود:</b>\n\n<code>دانلود [لینک]</code>\n\nلینک پیام (t.me/...) رو به همین پیام ریپلای کن";
            return [$text, $back];
        case "update":
            $text = "<b>🔄 آپدیت:</b>\n\n<code>آپدیت [@یوزرنیم]</code>\n\nیوزرنیم رو به همین پیام ریپلای کن (یا خالی بفرست برای همین چت)";
            return [$text, $back];
        case "sticker":
            $text = "<b>🖼️ ساخت استیکر:</b>\n\n<code>ساخت استیکر</code>\n\nعکس رو به همین پیام ریپلای کن";
            return [$text, $back];
        case "gif":
            $text = "<b>🎞️ تبدیل به گیف:</b>\n\n<code>تبدیل به گیف</code>\n\nعکس یا ویدیو رو به همین پیام ریپلای کن";
            return [$text, $back];
        case "videonote":
            $text = "<b>⭕ تبدیل به ویدیو مسیج:</b>\n\n<code>تبدیل به ویدیو مسیج</code>\n\nویدیو رو به همین پیام ریپلای کن";
            return [$text, $back];
        case "save":
            $text = "<b>💾 سیو:</b>\n\n<code>سیو [آیدی]</code>\n\nلینک پیام (t.me/...) رو به همین پیام ریپلای کن";
            return [$text, $back];
        case "id":
            $text = "<b>🪪 آیدی:</b>\n\n<code>آیدی</code>";
            $kb = ["inline_keyboard" => [
                [helperBtn("آیدی من", "hi:me", "primary")],
                [helperBtn("↩️ بازگشت", "hm:menu", "danger")],
            ]];
            return [$text, $kb];
        case "id_me":
            // $extra: [id, first_name, username] of the owner.
            $id = (int)($extra["id"] ?? $uid);
            $name = trim((string)($extra["first_name"] ?? ""));
            $un = trim((string)($extra["username"] ?? ""));
            $text = "<b>🪪 آیدی من:</b>\n\nآیدی عددی: <code>" . $id . "</code>"
                . ($name !== "" ? "\nنام: " . htmlspecialchars($name, ENT_QUOTES, "UTF-8") : "")
                . ($un !== "" ? "\nیوزرنیم: @" . htmlspecialchars($un, ENT_QUOTES, "UTF-8") : "");
            return [$text, $back];
        case "sethelper":
            $row = selfHelperRow($uid);
            $un = trim((string)($row["username"] ?? ""));
            $status = $un !== "" ? "@" . htmlspecialchars($un, ENT_QUOTES, "UTF-8") : "تنظیم نشده";
            $text = "<b>🤖 ست هلپر:</b>\n\n<code>ست هلپر [توکن]</code>\n<code>ست هلپر حذف</code>\n\nهلپر فعلی: " . $status;
            $kb = ["inline_keyboard" => [
                [helperBtn("حذف هلپر", "ha:helperdel", "danger")],
                [helperBtn("↩️ بازگشت", "hm:menu", "danger")],
            ]];
            return [$text, $kb];
        case "helperdel_wait":
            return ["⏳ در حال حذف هلپر...", $back];
        default:
            return [HELPER_MENU_TEXT, helperMainMenuKeyboard()];
    }
}
function helperSpamSummary($state)
{
    $mode = ($state["spam_mode"] ?? "") === "fast" ? "سرعتی" : "معمولی";
    $kind = (string)($state["spam_text_kind"] ?? "");
    $kindFa = $kind === "sticker" ? "استیکر" : ($kind === "gif" ? "گیف" : "متن");
    $text = (string)($state["spam_text"] ?? "");
    $shown = $text !== "" ? htmlspecialchars(mb_substr($text, 0, 200, "UTF-8"), ENT_QUOTES, "UTF-8") : "—";
    return "متن: " . $shown . "\nنوع: " . $kindFa . "\nتعداد: " . (int)($state["spam_count"] ?? 0) . "\nحالت: " . $mode;
}
// Render $page into the panel message (records the page in the
// state first, so the Python reply-capture knows where it is).
function helperShowPage($token, $uid, $chatId, $msgId, $page, $extra = null)
{
    helperPanelSetState($uid, ["page" => $page]);
    $state = helperPanelState($uid);
    list($text, $kb) = helperPage($uid, $page, $state, $extra);
    return helperEdit($token, $chatId, $msgId, $text, $kb);
}
// The owner's display name/username for the آیدی page: the
// selfbot_accounts row (main db) when there is one, else the
// self_accounts row, else just the numeric id.
function helperOwnerIdentity($uid)
{
    $row = selfAccountRow($uid);
    if ($row) {
        return ["id" => (int)$uid, "first_name" => (string)($row["first_name"] ?? ""), "username" => (string)($row["username"] ?? "")];
    }
    try {
        $pdo = selfDbFor((int)$uid);
        if ($pdo) {
            $stmt = $pdo->prepare("SELECT first_name, username FROM self_accounts WHERE user_id = ?");
            $stmt->execute([(int)$uid]);
            $r = $stmt->fetch(PDO::FETCH_ASSOC);
            if ($r) {
                return ["id" => (int)$uid, "first_name" => (string)($r["first_name"] ?? ""), "username" => (string)($r["username"] ?? "")];
            }
        }
    } catch (Exception $e) {
    }
    return ["id" => (int)$uid, "first_name" => "", "username" => ""];
}

// (a) inline_query -> the panel as a single article.
if (is_array($update["inline_query"] ?? null)) {
    $q = $update["inline_query"];
    $fromId = (int)($q["from"]["id"] ?? 0);
    if ($fromId !== $helperUid) {
        // Not the owner: answer with EMPTY results (still an
        // answer, so the query does not spin) — never the panel.
        botWithToken($helperToken, "answerInlineQuery", [
            "inline_query_id" => $q["id"] ?? "",
            "cache_time" => 0,
            "results" => "[]",
        ]);
        exit;
    }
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
                    "message_text" => HELPER_MENU_TEXT,
                    "parse_mode" => "HTML",
                ],
                "reply_markup" => helperMainMenuKeyboard(),
            ],
        ], JSON_UNESCAPED_UNICODE),
    ]);
    exit;
}

// (b) callback_query -> access control, then routing.
if (is_array($update["callback_query"] ?? null)) {
    $cb = $update["callback_query"];
    $data = (string)($cb["data"] ?? "");
    $fromId = (int)($cb["from"]["id"] ?? 0);
    if ($fromId !== $helperUid) {
        // Non-owner: an alert, and NO edit (and no panel-identity
        // record — their tap must not hijack the owner's panel).
        helperAnswer($helperToken, (string)($cb["id"] ?? ""), "این پنل فقط برای صاحب سلفه", true);
        exit;
    }
    helperAnswer($helperToken, (string)($cb["id"] ?? ""));
    $msg = $cb["message"] ?? [];
    $chatId = (int)($msg["chat"]["id"] ?? 0);
    $msgId = (int)($msg["message_id"] ?? 0);
    if (!$chatId || !$msgId) {
        exit;
    }
    // Record the panel identity on EVERY owner callback, so the
    // Python reply-capture knows which message to watch.
    helperPanelSetState($helperUid, ["panel_chat_id" => $chatId, "panel_message_id" => $msgId]);
    // Point selfSetToggle at THIS user's db (linkage reused, not
    // duplicated) — helperPanelSetToggle does the same per call.
    $userDb = selfDbFor($helperUid);
    if ($userDb) {
        $GLOBALS["selfDb"] = $userDb;
    }

    // Legacy (Edit 41) aliases.
    if ($data === "hp:guide" || $data === "hp:menu") {
        if ($data === "hp:menu") {
            helperShowPage($helperToken, $helperUid, $chatId, $msgId, "menu");
        } else {
            helperPanelSetState($helperUid, ["page" => "guide"]);
            $chunks = helperSplitText(helperGuideText());
            helperEdit($helperToken, $chatId, $msgId, $chunks[0], helperBackKeyboard());
            for ($i = 1; $i < count($chunks); $i++) {
                helperSend($helperToken, $chatId, $chunks[$i]);
            }
        }
        exit;
    }

    // Pages.
    if (strpos($data, "hm:") === 0) {
        $page = substr($data, 3);
        if ($page === "guide") {
            helperPanelSetState($helperUid, ["page" => "guide"]);
            $chunks = helperSplitText(helperGuideText());
            helperEdit($helperToken, $chatId, $msgId, $chunks[0], helperBackKeyboard());
            for ($i = 1; $i < count($chunks); $i++) {
                helperSend($helperToken, $chatId, $chunks[$i]);
            }
            exit;
        }
        // Pages that open an "awaiting a reply" prompt: the Python
        // side captures the reply to the panel message.
        $awaiting = [
            "download" => "download_link", "update" => "update_user",
            "sticker" => "media_sticker", "gif" => "media_gif",
            "videonote" => "media_videonote", "videolink" => "media_videolink",
            "save" => "save_link",
        ];
        $knownPages = ["menu", "profile", "recent", "downloader", "spam", "enemy", "manager", "ping", "install", "download", "update", "sticker", "gif", "videonote", "save", "videolink", "specs", "id", "sethelper"];
        if (!in_array($page, $knownPages, true)) {
            exit;
        }
        if (isset($awaiting[$page])) {
            helperPanelSetState($helperUid, ["page" => $page, "awaiting" => $awaiting[$page]]);
        } else {
            helperPanelSetState($helperUid, ["page" => $page, "awaiting" => ""]);
        }
        helperShowPage($helperToken, $helperUid, $chatId, $msgId, $page);
        exit;
    }

    // Toggles: flip via the ONE selfSetToggle path, then re-render
    // the page the toggle belongs to, with the live ✓/✗ + style.
    if (strpos($data, "ht:") === 0) {
        $key = substr($data, 3);
        if (!in_array($key, selfToggleKeys(), true)) {
            exit;
        }
        $toggles = helperPanelToggles($helperUid);
        helperPanelSetToggle($helperUid, $key, empty($toggles[$key]));
        $owningPage = [
            "clock_on" => "profile", "font_clock_on" => "profile",
            "bio_clock_on" => "profile", "font_bio_clock_on" => "profile",
            "recent_on" => "recent", "downloader_on" => "downloader",
            "video_link_on" => "videolink",
        ][$key] ?? "menu";
        helperShowPage($helperToken, $helperUid, $chatId, $msgId, $owningPage);
        exit;
    }

    // Spam flow.
    if (strpos($data, "hs:") === 0) {
        $rest = substr($data, 3);
        $state = helperPanelState($helperUid);
        if ($rest === "back") {
            // Back to the spam mode page (clears the pending reply).
            helperPanelSetState($helperUid, ["page" => "spam", "awaiting" => ""]);
            helperShowPage($helperToken, $helperUid, $chatId, $msgId, "spam");
            exit;
        }
        if ($rest === "count") {
            // Back to the count page from the start page.
            helperPanelSetState($helperUid, ["page" => "spam_count"]);
            helperShowPage($helperToken, $helperUid, $chatId, $msgId, "spam_count");
            exit;
        }
        if (strpos($rest, "mode:") === 0) {
            $mode = substr($rest, 5);
            if ($mode !== "normal" && $mode !== "fast") {
                exit;
            }
            // A fresh spam run: drop any stale text/count.
            helperPanelSetState($helperUid, [
                "spam_mode" => $mode, "awaiting" => "spam_text", "page" => "spam_text",
                "spam_text" => "", "spam_text_kind" => "", "spam_media_path" => "", "spam_count" => 0,
            ]);
            helperShowPage($helperToken, $helperUid, $chatId, $msgId, "spam_text");
            exit;
        }
        if (strpos($rest, "count:") === 0) {
            $n = (int)substr($rest, 6);
            if ($n < 5 || $n > 1000) {
                // Invalid count: NO state change, NO edit.
                exit;
            }
            helperPanelSetState($helperUid, ["spam_count" => $n, "awaiting" => "", "page" => "spam_start"]);
            helperShowPage($helperToken, $helperUid, $chatId, $msgId, "spam_start");
            exit;
        }
        if ($rest === "start") {
            $jobId = (int)($state["spam_job_id"] ?? 0) + 1;
            helperActionAdd($helperUid, "spam_start", [
                "chat_id" => $chatId, "message_id" => $msgId,
                "mode" => (string)($state["spam_mode"] ?? ""),
                "count" => (int)($state["spam_count"] ?? 0),
                "kind" => (string)($state["spam_text_kind"] ?? ""),
                "text" => (string)($state["spam_text"] ?? ""),
                "media_path" => (string)($state["spam_media_path"] ?? ""),
                "job_id" => $jobId,
            ]);
            helperPanelSetState($helperUid, ["spam_job_id" => $jobId, "spam_running" => 1, "awaiting" => "", "page" => "spam_running"]);
            helperShowPage($helperToken, $helperUid, $chatId, $msgId, "spam_running");
            exit;
        }
        if ($rest === "stop") {
            helperActionAdd($helperUid, "spam_stop", [
                "chat_id" => $chatId, "message_id" => $msgId,
                "job_id" => (int)($state["spam_job_id"] ?? 0),
            ]);
            helperPanelSetState($helperUid, ["spam_running" => 0, "page" => "spam_start"]);
            helperShowPage($helperToken, $helperUid, $chatId, $msgId, "spam_start", "stopped");
            exit;
        }
        exit;
    }

    // Fire-and-forget actions (the Python side runs them and edits
    // the final result into the panel itself).
    if (strpos($data, "ha:") === 0) {
        $act = substr($data, 3);
        if ($act === "ping") {
            helperActionAdd($helperUid, "ping", ["chat_id" => $chatId, "message_id" => $msgId]);
            helperPanelSetState($helperUid, ["page" => "ping_wait"]);
            helperShowPage($helperToken, $helperUid, $chatId, $msgId, "ping_wait");
            exit;
        }
        if ($act === "install") {
            helperActionAdd($helperUid, "install", ["chat_id" => $chatId, "message_id" => $msgId]);
            helperPanelSetState($helperUid, ["page" => "install_wait"]);
            helperShowPage($helperToken, $helperUid, $chatId, $msgId, "install_wait");
            exit;
        }
        if ($act === "specs") {
            helperActionAdd($helperUid, "specs", ["chat_id" => $chatId, "message_id" => $msgId]);
            helperPanelSetState($helperUid, ["page" => "specs_wait"]);
            helperShowPage($helperToken, $helperUid, $chatId, $msgId, "specs_wait");
            exit;
        }
        if ($act === "helperdel") {
            helperActionAdd($helperUid, "helper_delete", ["chat_id" => $chatId, "message_id" => $msgId]);
            helperPanelSetState($helperUid, ["page" => "helperdel_wait"]);
            helperShowPage($helperToken, $helperUid, $chatId, $msgId, "helperdel_wait");
            exit;
        }
        exit;
    }

    // Enemy pages (he:set / he:del / he:list / he:clear).
    if (strpos($data, "he:") === 0) {
        $sub = substr($data, 3);
        if ($sub === "set") {
            helperPanelSetState($helperUid, ["page" => "enemy_set", "awaiting" => "enemy_set"]);
            helperShowPage($helperToken, $helperUid, $chatId, $msgId, "enemy_set");
            exit;
        }
        if ($sub === "del") {
            helperPanelSetState($helperUid, ["page" => "enemy_del", "awaiting" => "enemy_del"]);
            helperShowPage($helperToken, $helperUid, $chatId, $msgId, "enemy_del");
            exit;
        }
        if ($sub === "list") {
            helperPanelSetState($helperUid, ["page" => "enemy_list"]);
            helperShowPage($helperToken, $helperUid, $chatId, $msgId, "enemy_list");
            exit;
        }
        if ($sub === "clear") {
            // No confirm step — the existing command clears
            // immediately (same as پاکسازی دشمنان).
            helperPanelClearEnemies($helperUid);
            helperPanelSetState($helperUid, ["page" => "enemy_cleared"]);
            helperShowPage($helperToken, $helperUid, $chatId, $msgId, "enemy_cleared");
            exit;
        }
        exit;
    }

    // Manager pages (hg:set / hg:del / hg:list / hg:clear).
    if (strpos($data, "hg:") === 0) {
        $sub = substr($data, 3);
        if ($sub === "set") {
            helperPanelSetState($helperUid, ["page" => "manager_set", "awaiting" => "manager_set"]);
            helperShowPage($helperToken, $helperUid, $chatId, $msgId, "manager_set");
            exit;
        }
        if ($sub === "del") {
            helperPanelSetState($helperUid, ["page" => "manager_del", "awaiting" => "manager_del"]);
            helperShowPage($helperToken, $helperUid, $chatId, $msgId, "manager_del");
            exit;
        }
        if ($sub === "list") {
            helperPanelSetState($helperUid, ["page" => "manager_list"]);
            helperShowPage($helperToken, $helperUid, $chatId, $msgId, "manager_list");
            exit;
        }
        if ($sub === "clear") {
            // No confirm step — same as پاکسازی مدیران.
            helperPanelClearManagers($helperUid);
            helperPanelSetState($helperUid, ["page" => "manager_cleared"]);
            helperShowPage($helperToken, $helperUid, $chatId, $msgId, "manager_cleared");
            exit;
        }
        exit;
    }

    // آیدی من — render the owner's numeric id (+ name/username).
    if ($data === "hi:me") {
        helperPanelSetState($helperUid, ["page" => "id_me"]);
        helperShowPage($helperToken, $helperUid, $chatId, $msgId, "id_me", helperOwnerIdentity($helperUid));
        exit;
    }

    // Unknown callback data: answered already, nothing edited.
    exit;
}

// Any other update (message, my_chat_member, ...) is ignored.
exit;
