<?php  
  
function botWithToken($token, $method, $data = [])
{
    $url = "https://api.telegram.org/bot" . $token . "/" . $method;
    $payload = http_build_query($data);

    // Reuse the same handle during this webhook request. This can reuse the
    // HTTPS connection for sequential Telegram API calls (e.g. panel actions).
    if (function_exists("curl_init")) {
        static $ch = null;
        if ($ch === null) {
            $ch = curl_init();
        }

        curl_setopt_array($ch, [
            CURLOPT_URL => $url,
            CURLOPT_POST => true,
            CURLOPT_POSTFIELDS => $payload,
            CURLOPT_HTTPHEADER => ["Content-Type: application/x-www-form-urlencoded"],
            CURLOPT_RETURNTRANSFER => true,
            CURLOPT_CONNECTTIMEOUT => 4,
            CURLOPT_TIMEOUT => 10,
            CURLOPT_FOLLOWLOCATION => false,
            CURLOPT_FORBID_REUSE => false,
            CURLOPT_FRESH_CONNECT => false,
            CURLOPT_HTTP_VERSION => CURL_HTTP_VERSION_1_1,
        ]);

        $response = curl_exec($ch);
        if ($response === false) {
            error_log("Telegram API cURL error for {$method}: " . curl_error($ch));
            return ["ok" => false, "result" => null];
        }
    } else {
        $options = [
            "http" => [
                "header" => "Content-Type: application/x-www-form-urlencoded\r\n",
                "method" => "POST",
                "content" => $payload,
                "timeout" => 10,
                "ignore_errors" => true
            ]
        ];
        $context = stream_context_create($options);
        $response = @file_get_contents($url, false, $context);
        if ($response === false) {
            error_log("Telegram API stream request failed for {$method}");
            return ["ok" => false, "result" => null];
        }
    }
    $result = json_decode($response, true);
    if (is_array($result)) anonRecordBotSend($method, $result, $token);
    return is_array($result) ? $result : ["ok" => false, "result" => null];
}

/*
====================
MAIN BOT API (default token)
====================
*/

function bot($method, $data = [])
{
    return botWithToken(TOKEN, $method, $data);
}

/* Edit 57 — global feature switches: every panel option and
   mini-app control option; main owner disables for ALL users. */
function globalFeatures()
{
    return [
        "profile" => "پروفایل",
        "downloader" => "دانلودر",
        "recent" => "ریسنت",
        "spam" => "اسپم",
        "enemy" => "دشمن",
        "ping" => "پینگ",
        "specs" => "مشخصات",
        "id" => "آیدی",
        "install" => "نصب اتکرها",
        "manager" => "مدیر",
        "download" => "دانلود",
        "update" => "آپدیت",
        "sticker" => "ساخت استیکر",
        "gif" => "تبدیل به گیف",
        "videonote" => "تبدیل به ویدیو مسیج",
        "videolink" => "تبدیل به لینک",
        "fun" => "سرگرمی",
        "save" => "سیو",
        "sethelper" => "ست هلپر",
        "delete" => "حذف",
        "pv" => "پیوی",
        "panelopts" => "گزینه‌های پنل",
        "misc" => "متفرقه",
        "proxy" => "پروکسی",
        "autoclicker" => "شناسایی جوین اجباری",
        "group" => "دستورات گروه",
        "games" => "بازی",
        "cleanup" => "پاکسازی اکانت",
        "chat" => "چت",
        "autoclicker_soon" => "اتو کلیکر",
        "ai" => "هوش مصنوعی",
        "delete_account" => "دیلیت اکانت",
        "guide" => "راهنما",
        "clock_on" => "ساعت",
        "font_clock_on" => "فونت ساعت",
        "bio_clock_on" => "ساعت بیو",
        "font_bio_clock_on" => "فونت ساعت بیو",
        "recent_group_on" => "ریسنت گروه",
        "recent_channel_on" => "ریسنت چنل",
        "helper_on" => "هلپر",
        "pv_lock" => "قفل پیوی",
        "pv_block" => "پیوی بلاک",
        "panel_specs" => "مشخصات پنل",
        "panel_currency" => "قیمت ارز پنل",
        "panel_bio" => "بیوگرافی پنل",
        "panel_color" => "رنگ پنل",
        "presence_online" => "نمایش آنلاین",
        "presence_offline" => "نمایش آفلاین",
        "presence_typing" => "درحال تایپ",
        "presence_video" => "ارسال ویدیو",
        "presence_game" => "درحال بازی",
        "msg_bold" => "پیام بولد",
        "msg_copy" => "پیام کپی شونده",
        "msg_strike" => "پیام خط خورده",
        "msg_edit" => "ادیت پیام",
        "spam_method" => "انتخاب روش اسپم",
        "counter" => "شمارش پیام",
        "lastseen" => "چک لست سین",
        "currency" => "نرخ ارز",
        "group_guards" => "گاردهای گروه"
    ];
}
function ensureGlobalFeatureTable()
{
    global $db;
    try {
        $db->exec("CREATE TABLE IF NOT EXISTS global_feature_switches(feature_key TEXT PRIMARY KEY, enabled INTEGER DEFAULT 1, updated_at INTEGER DEFAULT 0)");
    } catch (Exception $e) {
    }
}
function globalDisabledFeatures()
{
    global $db;
    ensureGlobalFeatureTable();
    try {
        $rows = $db->query("SELECT feature_key FROM global_feature_switches WHERE enabled = 0")
            ->fetchAll(PDO::FETCH_COLUMN);
        return array_values(array_map("strval", $rows ?: []));
    } catch (Exception $e) {
        return [];
    }
}
function globalFeatureEnabled($key)
{
    return !in_array((string)$key, globalDisabledFeatures(), true);
}
function globalFeatureSet($key, $enabled)
{
    global $db;
    if (!isset(globalFeatures()[(string)$key])) return false;
    ensureGlobalFeatureTable();
    try {
        $db->prepare("INSERT INTO global_feature_switches (feature_key, enabled, updated_at) VALUES (?, ?, ?) ON CONFLICT(feature_key) DO UPDATE SET enabled = excluded.enabled, updated_at = excluded.updated_at")
            ->execute([(string)$key, $enabled ? 1 : 0, time()]);
        return true;
    } catch (Exception $e) {
        return false;
    }
}
function globalFeaturesPayload()
{
    $disabled = globalDisabledFeatures();
    $out = [];
    foreach (globalFeatures() as $k => $label) {
        $out[] = ["key" => $k, "label" => $label,
                  "enabled" => !in_array($k, $disabled, true)];
    }
    return $out;
}



/*
====================
MESSAGE ENTITIES -> HTML
====================

یک متن + آرایه entities (از message.entities تلگرام) می‌گیره
و HTML امن برمی‌گردونه که با parse_mode=HTML قابل ارساله.

نکته‌های کلیدی:
- text_mention  -> <a href="tg://user?id=UID">visible</a>
                  (همون لینکی که کلاینت تلگرام برای tag کردن user_id می‌سازه)
- mention       -> @username (در HTML هم کلاینت به صورت mention نمایش می‌ده)
- text_link     -> <a href="URL">visible</a>
- bold/italic/... -> تگ متناظر HTML
- بقیه کاراکترها html-escape می‌شن تا ساختار HTML خراب نشه

mb_* برای پشتیبانی از یونیکد (فارسی/اموجی) ضروریه چون
offset و length تو entities بر اساس UTF-16 code unit هستن نه بایت.
*/
function entitiesToHtml($text, $entities){

    // اگر entities خالی بود، فقط escape
    if(empty($entities) || !is_array($entities)){
        return htmlspecialchars($text, ENT_QUOTES | ENT_HTML5, "UTF-8");
    }

    // تبدیل متن به UTF-16 code unit (همون واحدی که Telegram استفاده می‌کنه)
    // تا offset/length درست اعمال بشن. بعد دوباره برمی‌گردونیم به UTF-8.
    $utf16 = mb_convert_encoding($text, "UTF-16", "UTF-8");
    if($utf16 === false){
        // fallback: استفاده از mb_substr با فرض UTF-8 (تلگرام گاهی UTF-8 هم می‌فرسته)
        return entitiesToHtmlFallback($text, $entities);
    }

    // سورت بر اساس offset صعودی
    usort($entities, function($a, $b){
        return ($a["offset"] ?? 0) - ($b["offset"] ?? 0);
    });

    $result = "";
    $lastPos = 0; // بر اساس UTF-16 code unit
    $totalLen = strlen($utf16) / 2; // هر code unit = 2 بایت

    foreach($entities as $ent){

        $offset = (int)($ent["offset"] ?? 0);
        $length = (int)($ent["length"] ?? 0);
        $type   = $ent["type"] ?? "";

        // بخش قبل از entity رو escape و اضافه کن
        if($offset > $lastPos){
            $chunkUtf16 = substr($utf16, $lastPos * 2, ($offset - $lastPos) * 2);
            $chunkUtf8  = mb_convert_encoding($chunkUtf16, "UTF-8", "UTF-16");
            $result .= htmlspecialchars($chunkUtf8, ENT_QUOTES | ENT_HTML5, "UTF-8");
        }

        // متن قابل دیدن entity رو استخراج کن
        $entUtf16 = substr($utf16, $offset * 2, $length * 2);
        $entUtf8  = mb_convert_encoding($entUtf16, "UTF-8", "UTF-16");
        $entEsc   = htmlspecialchars($entUtf8, ENT_QUOTES | ENT_HTML5, "UTF-8");

        $html = "";

        switch($type){

            case "text_mention":
                $uid = (int)($ent["user"]["id"] ?? 0);
                if($uid > 0){
                    $html = '<a href="tg://user?id=' . $uid . '">' . $entEsc . '</a>';
                }else{
                    $html = $entEsc;
                }
                break;

            case "text_link":
                $url = $ent["url"] ?? "";
                // url خودش URL هست، escape نمی‌کنیم ( htmlspecialchars روی quote‌ها)
                $url = htmlspecialchars($url, ENT_QUOTES | ENT_HTML5, "UTF-8");
                $html = '<a href="' . $url . '">' . $entEsc . '</a>';
                break;

            case "mention":
                // @username در HTML خودش mention می‌شه
                $html = $entEsc;
                break;

            case "bold":
                $html = "<b>" . $entEsc . "</b>";
                break;

            case "italic":
                $html = "<i>" . $entEsc . "</i>";
                break;

            case "underline":
                $html = "<u>" . $entEsc . "</u>";
                break;

            case "strikethrough":
            case "spoiler":
                $html = "<s>" . $entEsc . "</s>";
                break;

            case "code":
                $html = "<code>" . $entEsc . "</code>";
                break;

            case "pre":
                $lang = $ent["language"] ?? "";
                if($lang !== ""){
                    $lang = htmlspecialchars($lang, ENT_QUOTES | ENT_HTML5, "UTF-8");
                    $html = '<pre><code class="language-' . $lang . '">' . $entEsc . '</code></pre>';
                }else{
                    $html = "<pre>" . $entEsc . "</pre>";
                }
                break;

            case "blockquote":
                $html = "<blockquote>" . $entEsc . "</blockquote>";
                break;

            case "url":
            case "email":
            case "phone_number":
            case "cashtag":
            case "hashtag":
            case "bot_command":
            default:
                $html = $entEsc;
                break;
        }

        $result .= $html;
        $lastPos = $offset + $length;
    }

    // باقی‌مونده متن بعد از آخرین entity
    if($lastPos < $totalLen){
        $chunkUtf16 = substr($utf16, $lastPos * 2);
        $chunkUtf8  = mb_convert_encoding($chunkUtf16, "UTF-8", "UTF-16");
        $result .= htmlspecialchars($chunkUtf8, ENT_QUOTES | ENT_HTML5, "UTF-8");
    }

    return $result;
}


/*
====================
ENTITIES -> HTML (fallback)
====================
در صورتی که mb_convert_encoding به UTF-16 کار نکرد، از mb_substr روی خود
UTF-8 استفاده می‌کنیم. دقیق نیست چون offset/length تلگرام بر UTF-16 هست،
اما برای اکثر متن‌های ساده (بدون اموجی ترکیبی) کار می‌کنه.
*/
function entitiesToHtmlFallback($text, $entities){

    if(empty($entities) || !is_array($entities)){
        return htmlspecialchars($text, ENT_QUOTES | ENT_HTML5, "UTF-8");
    }

    usort($entities, function($a, $b){
        return ($a["offset"] ?? 0) - ($b["offset"] ?? 0);
    });

    $result  = "";
    $lastPos = 0;
    $totalLen = mb_strlen($text, "UTF-8");

    foreach($entities as $ent){

        $offset = (int)($ent["offset"] ?? 0);
        $length = (int)($ent["length"] ?? 0);
        $type   = $ent["type"] ?? "";

        if($offset > $lastPos){
            $chunk = mb_substr($text, $lastPos, $offset - $lastPos, "UTF-8");
            $result .= htmlspecialchars($chunk, ENT_QUOTES | ENT_HTML5, "UTF-8");
        }

        $entUtf8 = mb_substr($text, $offset, $length, "UTF-8");
        $entEsc  = htmlspecialchars($entUtf8, ENT_QUOTES | ENT_HTML5, "UTF-8");

        $html = "";

        if($type === "text_mention"){
            $uid = (int)($ent["user"]["id"] ?? 0);
            $html = $uid > 0
                ? '<a href="tg://user?id=' . $uid . '">' . $entEsc . '</a>'
                : $entEsc;
        }elseif($type === "text_link"){
            $url = htmlspecialchars($ent["url"] ?? "", ENT_QUOTES | ENT_HTML5, "UTF-8");
            $html = '<a href="' . $url . '">' . $entEsc . '</a>';
        }elseif($type === "bold"){
            $html = "<b>" . $entEsc . "</b>";
        }elseif($type === "italic"){
            $html = "<i>" . $entEsc . "</i>";
        }elseif($type === "code"){
            $html = "<code>" . $entEsc . "</code>";
        }elseif($type === "pre"){
            $html = "<pre>" . $entEsc . "</pre>";
        }else{
            $html = $entEsc;
        }

        $result .= $html;
        $lastPos = $offset + $length;
    }

    if($lastPos < $totalLen){
        $chunk = mb_substr($text, $lastPos, null, "UTF-8");
        $result .= htmlspecialchars($chunk, ENT_QUOTES | ENT_HTML5, "UTF-8");
    }

    return $result;
}


/*
====================
EDIT 13 — REAL TELEGRAM MENTIONS (text_mention)
====================

How Telegram itself tags someone: when you type @ + a name in a
group and tap the account, the client inserts a text_mention
ENTITY — the visible name carries the user object (id). That is
the blue, tappable, notifying mention. A tg://user?id= link is
only a link: it does not notify and it is not a real mention.

So id-based targets are now sent as text_mention entities
(offsets/lengths in UTF-16 code units, like Telegram), with a
plain-text retry if Telegram ever rejects the entity.
@username targets need no entity at all — Telegram links the
@text itself, whatever the username is; the bot must NOT
validate it first (a short @id like @moki, or an @id the bot
has never seen, is still sent verbatim and Telegram decides).
*/

function utf16Len($s)
{
    // UTF-16BE has no BOM, so bytes/2 == code units exactly.
    $u16 = mb_convert_encoding((string)$s, "UTF-16BE", "UTF-8");
    return (int)(strlen($u16) / 2);
}

function textMentionEntity($userId, $displayName, $offset)
{
    return [
        "type" => "text_mention",
        "offset" => (int)$offset,
        "length" => utf16Len($displayName),
        "user" => [
            "id" => (int)$userId,
            "first_name" => $displayName,
        ],
    ];
}

/*
Builds the visible mention text + entities for a list of targets
(rows with user_id / username / first_name, e.g. spam targets).
- A target with an id -> display name (first_name, or "کاربر")
  as a text_mention entity (the real Telegram mention).
- A username-only target (no id yet) -> plain "@username" text,
  which Telegram links on its own.
Returns ["text" => "Name1\nName2", "entities" => [...]].
*/
function buildMentions($targets)
{
    $parts = [];
    $entities = [];
    $pos = 0; // UTF-16 offset of the next name
    foreach ($targets as $target) {
        $uid = (int)($target["user_id"] ?? 0);
        $username = ltrim(trim($target["username"] ?? ""), "@");
        $firstName = trim($target["first_name"] ?? "");
        if ($uid > 0) {
            $display = $firstName !== "" ? $firstName : "کاربر";
            $parts[] = $display;
            $entities[] = textMentionEntity($uid, $display, $pos);
            $pos += utf16Len($display) + 1; // +1 for the "\n" separator
        } elseif ($username !== "") {
            $display = "@" . $username;
            $parts[] = $display;
            $pos += utf16Len($display) + 1;
        }
        // No id and no username: nothing to mention.
    }
    return ["text" => implode("\n", $parts), "entities" => $entities];
}

/*
Sends a message that may carry text_mention entities.
$sender: null = main bot, otherwise a relay token row.
With entities: NO parse_mode (the two cannot be combined) —
the text is sent plain and the entities do the tagging. If
Telegram rejects the entities for any reason, the same text is
retried plain (the tag degrades to a name, but the message
still lands — a failed send is never silent).
Without entities: parse_mode HTML as before (for @username text
mentions and legacy formatting).
*/
function sendTaggedMessage($sender, $chatId, $text, $entities = [], $replyTo = null)
{
    $base = [
        "chat_id" => $chatId,
        "text" => $text,
        "disable_web_page_preview" => true,
    ];
    if ($replyTo !== null) {
        $base["reply_to_message_id"] = (int)$replyTo;
    }
    $call = function ($data) use ($sender) {
        return $sender === null
            ? bot("sendMessage", $data)
            : botWithToken($sender["token"], "sendMessage", $data);
    };
    if (!empty($entities)) {
        $data = $base;
        $data["entities"] = json_encode($entities, JSON_UNESCAPED_UNICODE);
        $res = $call($data);
        if (!empty($res["ok"])) {
            return $res;
        }
        // Fallback: same text, no entities.
        return $call($base);
    }
    $data = $base;
    $data["parse_mode"] = "HTML";
    return $call($data);
}


/*
====================
MESSAGE SUBSTRING -> HTML
====================

وقتی ادمین یک دستور می‌فرسته مثل:
    .text add سلام @amir
    .اسپم 1 Alucard.

ما فقط بخش بعد از دستور (متن اسپم / متن جدید) رو می‌خوایم،
ولی entities نسبت به message.text کامل offset دارن.

این تابع:
1) position زیررشته داخل متن کامل (بر اساس UTF-16) رو پیدا می‌کنه
2) entity هایی که داخل اون بازه هستن رو فیلتر و شیفت می‌ده
3) خروجی HTML + flag استفاده از parse_mode رو برمی‌گردونه

بازگشت:
    ["html" => string, "useHtml" => bool]
*/
function messageSubstringToHtml($fullText, $entities, $subString){

    // اگه substring کاراکتر HTML خطرناک نداشت و entity هم نبود،
    // به صورت متن خالی بفرست (لازم نیست parse_mode=HTML بذاریم)
    $hasHtmlChars = (
        strpos($subString, "<") !== false ||
        strpos($subString, ">") !== false ||
        strpos($subString, "&") !== false
    );

    if(empty($entities) || !is_array($entities)){
        if($hasHtmlChars){
            return [
                "html"    => htmlspecialchars($subString, ENT_QUOTES | ENT_HTML5, "UTF-8"),
                "useHtml" => true
            ];
        }
        return ["html" => $subString, "useHtml" => false];
    }

    $fullUtf16 = @mb_convert_encoding($fullText, "UTF-16", "UTF-8");
    $subUtf16  = @mb_convert_encoding($subString, "UTF-16", "UTF-8");

    if($fullUtf16 === false || $subUtf16 === false){
        return [
            "html"    => htmlspecialchars($subString, ENT_QUOTES | ENT_HTML5, "UTF-8"),
            "useHtml" => true
        ];
    }

    $posBytes = strpos($fullUtf16, $subUtf16);

    if($posBytes === false){
        return [
            "html"    => htmlspecialchars($subString, ENT_QUOTES | ENT_HTML5, "UTF-8"),
            "useHtml" => true
        ];
    }

    $subStart = $posBytes / 2;       // code unit
    $subLen   = strlen($subUtf16) / 2;

    $subEntities = [];

    foreach($entities as $ent){

        $o = (int)($ent["offset"] ?? 0);
        $l = (int)($ent["length"] ?? 0);

        if(
            $o >= $subStart &&
            ($o + $l) <= ($subStart + $subLen)
        ){
            $ent["offset"] = $o - $subStart;
            $subEntities[] = $ent;
        }
    }

    if(empty($subEntities)){
        if($hasHtmlChars){
            return [
                "html"    => htmlspecialchars($subString, ENT_QUOTES | ENT_HTML5, "UTF-8"),
                "useHtml" => true
            ];
        }
        return ["html" => $subString, "useHtml" => false];
    }

    return [
        "html"    => entitiesToHtml($subString, $subEntities),
        "useHtml" => true
    ];
}




/*
====================
ENEMY SYSTEM
====================
*/


function enemyExists($user_id)
{  
    global $db;  
  
    $stmt = $db->prepare("  
        SELECT *  
        FROM enemies  
        WHERE user_id = ?  
        LIMIT 1  
    ");  
  
    $stmt->execute([  
        $user_id  
    ]);  
  
    return $stmt->fetch(PDO::FETCH_ASSOC);  
}  
  
// Edit 112 — «دشمن همه»: all_attackers=1 means EVERY entered
// attacker (main bot + relay tokens) replies to each message of
// this enemy, instead of the normal one-sender rotation. The
// column is created by setup_database.php (CREATE + ALTER
// migration); this lazy ensure covers a DB restored/created
// before that migration ran, so the mode can never silently
// fail to persist. pending_enemies carries the same flag so a
// .تنظیم دشمن همه @username target keeps the mode until the
// pending row migrates to a real enemy.
function ensureEnemyAllAttackersColumn()
{
    global $db;
    static $done = false;
    if ($done || !isset($db)) {
        return $done;
    }
    try {
        foreach (["enemies", "pending_enemies"] as $table112) {
            $cols112 = $db->query("PRAGMA table_info($table112)")->fetchAll(PDO::FETCH_COLUMN, 1);
            if ($cols112 && !in_array("all_attackers", $cols112, true)) {
                $db->exec("ALTER TABLE $table112 ADD COLUMN all_attackers INTEGER DEFAULT 0");
            }
        }
        $done = true;
    } catch (Exception $e) {
    }
    return $done;
}

function addEnemy($user_id, $username, $first_name, $added_by, $allAttackers = 0)
{
    global $db;
    ensureEnemyAllAttackersColumn();

    $stmt = $db->prepare("
        INSERT INTO enemies
        (
            user_id,
            username,
            first_name,
            delay,
            last_reply,
            reply_count,
            enabled,
            added_by,
            created_at,
            all_attackers
        )
        VALUES
        (
            ?,
            ?,
            ?,
            1,
            0,
            0,
            1,
            ?,
            ?,
            ?
        )
    ");

    return $stmt->execute([
        $user_id,
        $username,
        $first_name,
        $added_by,
        time(),
        $allAttackers ? 1 : 0
    ]);
}

// Edit 112: switch the all-attackers mode on/off for an existing
// enemy. Turning it off only drops the mode — the enemy row (and
// the normal one-sender rotation) stays.
function setEnemyAllAttackers($user_id, $on)
{
    global $db;
    ensureEnemyAllAttackersColumn();
    try {
        $stmt = $db->prepare("UPDATE enemies SET all_attackers = ? WHERE user_id = ?");
        $stmt->execute([$on ? 1 : 0, (int)$user_id]);
        return $stmt->rowCount() > 0;
    } catch (Exception $e) {
        return false;
    }
}

function getEnemyByUsername($username)
{
    global $db;
    $username = ltrim(trim((string)$username), "@");
    if ($username === "" || !isset($db)) {
        return false;
    }
    try {
        $stmt = $db->prepare("SELECT * FROM enemies WHERE LOWER(username) = LOWER(?) LIMIT 1");
        $stmt->execute([$username]);
        return $stmt->fetch(PDO::FETCH_ASSOC) ?: false;
    } catch (Exception $e) {
        return false;
    }
}

// Edit 112: texts for one all-attackers round — one text per
// sender, rotating through enemy_texts (id order) starting at
// $offset (the enemy's reply_count, bumped once per round), so
// no two attackers share a text in a round while enough distinct
// texts exist, and the assignment shifts every round instead of
// pinning the same text to the same attacker. Duplicate text
// rows collapse to one; with fewer texts than senders the list
// wraps (duplicates only then). Empty array = no texts saved.
function pickEnemyTextsForAttackers($count, $offset)
{
    global $db;
    $count = (int)$count;
    if ($count <= 0 || !isset($db)) {
        return [];
    }
    try {
        $rows112 = $db->query("SELECT text FROM enemy_texts ORDER BY id ASC")->fetchAll(PDO::FETCH_COLUMN);
    } catch (Exception $e) {
        return [];
    }
    $texts112 = [];
    foreach ($rows112 ?: [] as $t112) {
        $t112 = (string)$t112;
        if (trim($t112) !== "" && !in_array($t112, $texts112, true)) {
            $texts112[] = $t112;
        }
    }
    if (!$texts112) {
        return [];
    }
    $n112 = count($texts112);
    $start112 = ((int)$offset % $n112 + $n112) % $n112;
    $out112 = [];
    for ($i112 = 0; $i112 < $count; $i112++) {
        $out112[] = $texts112[($start112 + $i112) % $n112];
    }
    return $out112;
}  
  
function getTelegramUser($target)  
{  
    global $db;  
  
    $target = trim($target);  
  
    /*  
    ====================  
    NUMERIC ID  
    ====================  
    */  
  
    if (is_numeric($target)) {

        // Anyone the bot has already met is remembered in
        // known_users — no Telegram call needed at all.
        $known = findKnownUser($target);
        if ($known) {
            return $known;
        }

        $result = bot("getChat", [
            "chat_id" => $target
        ]);  
  
        if (  
            isset($result["ok"]) &&  
            $result["ok"] === true &&  
            isset($result["result"])  
        ) {  
            return $result["result"];  
        }  
  
        // A numeric id is authoritative on its own: the bot may never
        // have seen this user (no shared group/DM), but the id is
        // enough to tag them (tg://user?id=) and to register them.
        // Never fail a numeric id just because getChat cannot see it.
        return [
            "id" => (int)$target,
            "username" => "",
            "first_name" => "کاربر",
        ];
    }  
  
  
    /*  
    ====================  
    USERNAME  
    ====================  
    */  
  
    $username = ltrim($target, "@");

    // known_users first: anyone the bot has ever seen (a /start,
    // a dot-command, a reply, the mini app) resolves instantly,
    // even when getChat would fail for them.
    $known = findKnownUser("@" . $username);
    if ($known) {
        return $known;
    }

    /*
    اول از دیتابیس خودمان پیدا کن — همه‌ی جدول‌هایی که کاربر
    ممکنه توشون ثبت شده باشه، نه فقط دشمن‌ها (قبلاً فقط enemies
    چک می‌شد و یوزرنیمِ مدیر/مالک پیدا نمی‌شد).
    */

    foreach (["enemies", "admins", "owners", "spam_targets"] as $table) {
        $stmt = $db->prepare("
            SELECT
                user_id AS id,
                username,
                first_name
            FROM $table
            WHERE LOWER(username) = LOWER(?)
            LIMIT 1
        ");

        $stmt->execute([
            $username
        ]);

        $user = $stmt->fetch(PDO::FETCH_ASSOC);

        if ($user) {
            return $user;
        }
    }


    /*
    ====================
    TELEGRAM GETCHAT
    ====================
    */

    $result = bot("getChat", [
        "chat_id" => "@" . $username
    ]);

    if (
        isset($result["ok"]) &&
        $result["ok"] === true &&
        isset($result["result"])
    ) {
        return $result["result"];
    }


    /*
    ====================
    GROUP MEMBER LOOKUP (best effort)
    ====================
    getChat only resolves users the bot has already seen. If the
    user is a member of the scheduled-spam group, getChatMember
    with their @username can still find them there.
    */

    try {
        $sched = getScheduler();
        $groupId = (int)($sched["chat_id"] ?? 0);
        if ($groupId !== 0) {
            $member = bot("getChatMember", [
                "chat_id" => $groupId,
                "user_id" => "@" . $username
            ]);
            $found = $member["result"]["user"] ?? null;
            if (!empty($member["ok"]) && is_array($found) && !empty($found["id"])) {
                return $found;
            }
        }
    } catch (Exception $e) {
        // fall through to NOT FOUND
    }


    /*
    ====================
    NOT FOUND
    ====================
    */

    return false;
}  
  
/*
====================
EDIT 13 — KNOWN USERS + PENDING-BY-USERNAME
====================

Two ideas, both about never failing on a user the bot has not
seen yet:

1) known_users — every user the bot ever meets (any /start, any
dot-command in a group, any reply, any mini-app open) is
remembered here with id + username + first name. getTelegramUser
checks this table FIRST, so @username resolution works for
everyone the bot has already met, with zero Telegram calls.

2) pending_* — a @username the bot has NEVER seen anywhere
cannot be resolved to a numeric id (Telegram's getChat only
finds users the bot already knows). Instead of erroring
("کاربر پیدا نشد"), the username itself is stored. The moment
that user talks to the bot (any message, any dot-command, or
opening the mini app) their real id is known and the pending
row is migrated to the real table automatically — so the add
NEVER fails and the role works from the very first message
they send. migratePendingUser() runs on every webhook update
(index.php) and on every mini-app "me" call (miniapp/api.php).
*/

function findKnownUser($target)
{
    global $db;
    if (!isset($db)) {
        return false;
    }
    try {
        if (is_numeric($target)) {
            $stmt = $db->prepare("SELECT user_id AS id, username, first_name FROM known_users WHERE user_id = ? LIMIT 1");
            $stmt->execute([(int)$target]);
        } else {
            $username = ltrim(trim((string)$target), "@");
            if ($username === "") {
                return false;
            }
            $stmt = $db->prepare("SELECT user_id AS id, username, first_name FROM known_users WHERE LOWER(username) = LOWER(?) LIMIT 1");
            $stmt->execute([$username]);
        }
        $row = $stmt->fetch(PDO::FETCH_ASSOC);
        return $row ?: false;
    } catch (Exception $e) {
        // Table does not exist yet (DB created before the migration).
        return false;
    }
}

/*
Finds a user the bot has already met (known_users) by FIRST NAME —
for targets with no @username at all (e.g. ".تکرار 10 Amir").
A username match wins over a first-name match; on ties the most
recently seen user wins. Returns the known_users row or false.
*/
/*
Parses a Telegram chat/message link into [chat_id, message_id]:
- https://t.me/c/1234567890/123 -> chat -1001234567890, msg 123
- https://t.me/groupname/123   -> chat @groupname, msg 123
- https://t.me/c/1234567890    -> chat -1001234567890, no msg
- https://t.me/groupname       -> chat @groupname, no msg
- @groupname / -100123... / 1234567890 (bare number -> -100...)
Returns ["chat_id" => int|string, "message_id" => int|null] or false.
*/
function parseChatLink($link)
{
    $raw = trim((string)$link);
    if ($raw === "") {
        return false;
    }
    $raw = preg_replace('#^https?://#i', '', $raw);
    $raw = trim($raw, "/");
    if (preg_match('#^t\.me/#i', $raw)) {
        $raw = substr($raw, 5);
    }
    $parts = array_values(array_filter(explode("/", $raw), function ($p) {
        return $p !== "";
    }));
    if (count($parts) === 0 || count($parts) > 3) {
        return false;
    }
    if (strtolower($parts[0]) === "c") {
        // t.me/c/<chat digits>[/<msg id>]
        if (!isset($parts[1]) || !ctype_digit($parts[1])) {
            return false;
        }
        $chatId = (int)("-100" . $parts[1]);
        $msgId = null;
        if (isset($parts[2])) {
            if (!ctype_digit($parts[2])) {
                return false;
            }
            $msgId = (int)$parts[2];
        }
        return ["chat_id" => $chatId, "message_id" => $msgId];
    }
    $seg = ltrim($parts[0], "@");
    if (preg_match('/^-?\d+$/', $seg)) {
        // Bare numeric id: -100... as-is, or a positive number missing
        // the -100 prefix (same convention as the repeat form).
        $chatId = str_starts_with($seg, "-") ? (int)$seg : (int)("-100" . $seg);
    } elseif (preg_match('/^[A-Za-z0-9_]{4,}$/', $seg)) {
        $chatId = "@" . $seg;
    } else {
        return false;
    }
    $msgId = null;
    if (isset($parts[1])) {
        if (!ctype_digit($parts[1])) {
            return false;
        }
        $msgId = (int)$parts[1];
    }
    return ["chat_id" => $chatId, "message_id" => $msgId];
}

/* Edit 21 — a USER's chat link (t.me/<username>) is a valid
target: the bot follows the link, resolves the username to a user
id and locks the target onto them. A GROUP link is NOT a user —
t.me/c/... (private group message link), invite links (+... /
joinchat) and message links (t.me/<name>/<msgid>) return null and
stay rejected as targets (use SET GROUP for those). */
function userLinkUsername($input)
{
    $raw = trim((string)$input);
    if (!str_contains($raw, "t.me/")) {
        return null;
    }
    $raw = preg_replace('#^https?://#i', '', $raw);
    $raw = trim($raw, "/");
    if (!preg_match('#^t\.me/#i', $raw)) {
        return null;
    }
    $rest = substr($raw, 5);
    $parts = array_values(array_filter(explode("/", $rest), function ($p) {
        return $p !== "";
    }));
    // Exactly one path segment, and it must look like a username.
    if (count($parts) !== 1) {
        return null;
    }
    $seg = ltrim($parts[0], "@");
    if (strtolower($seg) === "c" || str_starts_with($seg, "+")) {
        return null;
    }
    if (!preg_match('/^[A-Za-z0-9_]{4,}$/', $seg)) {
        return null;
    }
    return $seg;
}


function findKnownUserByName($name)
{
    global $db;
    $name = trim((string)$name);
    if ($name === "" || !isset($db)) {
        return false;
    }
    try {
        $stmt = $db->prepare("SELECT user_id AS id, username, first_name FROM known_users WHERE LOWER(username) = LOWER(?) ORDER BY last_seen DESC LIMIT 1");
        $stmt->execute([$name]);
        $row = $stmt->fetch(PDO::FETCH_ASSOC);
        if ($row) {
            return $row;
        }
        $stmt = $db->prepare("SELECT user_id AS id, username, first_name FROM known_users WHERE LOWER(first_name) = LOWER(?) ORDER BY last_seen DESC LIMIT 1");
        $stmt->execute([$name]);
        $row = $stmt->fetch(PDO::FETCH_ASSOC);
        return $row ?: false;
    } catch (Exception $e) {
        return false;
    }
}

function rememberUser($from)
{
    global $db;
    if (!is_array($from) || empty($from["id"]) || !isset($db)) {
        return;
    }
    try {
        $stmt = $db->prepare("INSERT OR REPLACE INTO known_users (user_id, username, first_name, last_seen) VALUES (?, ?, ?, ?)");
        $stmt->execute([
            (int)$from["id"],
            ltrim(trim($from["username"] ?? ""), "@"),
            trim($from["first_name"] ?? ""),
            time(),
        ]);
    } catch (Exception $e) {
        // Table does not exist yet — ignore.
    }
}

function pendingTableFor($kind)
{
    return [
        "admin" => "pending_admins",
        "owner" => "pending_owners",
        "main_owner" => "pending_main_owners",
        "enemy" => "pending_enemies",
        "spam" => "pending_spam_targets",
    ][$kind] ?? null;
}

function addPendingUser($kind, $username, $addedBy, $allAttackers = 0)
{
    global $db;
    $table = pendingTableFor($kind);
    if ($table === null || !isset($db)) {
        return false;
    }
    $username = ltrim(trim((string)$username), "@");
    if ($username === "") {
        return false;
    }
    try {
        // Edit 112: only pending_enemies has the all_attackers flag.
        if ($kind === "enemy") {
            ensureEnemyAllAttackersColumn();
            $stmt = $db->prepare("INSERT OR IGNORE INTO $table (username, added_by, created_at, all_attackers) VALUES (?, ?, ?, ?)");
            $stmt->execute([$username, (int)$addedBy, time(), $allAttackers ? 1 : 0]);
        } else {
            $stmt = $db->prepare("INSERT OR IGNORE INTO $table (username, added_by, created_at) VALUES (?, ?, ?)");
            $stmt->execute([$username, (int)$addedBy, time()]);
        }
        return $stmt->rowCount() > 0;
    } catch (Exception $e) {
        return false;
    }
}

// Edit 112: pending enemy row (or false) + its all-attackers flag.
function getPendingEnemy($username)
{
    global $db;
    if (!isset($db)) {
        return false;
    }
    ensureEnemyAllAttackersColumn();
    try {
        $stmt = $db->prepare("SELECT username, added_by, created_at, COALESCE(all_attackers, 0) AS all_attackers FROM pending_enemies WHERE LOWER(username) = LOWER(?) LIMIT 1");
        $stmt->execute([ltrim(trim((string)$username), "@")]);
        return $stmt->fetch(PDO::FETCH_ASSOC) ?: false;
    } catch (Exception $e) {
        return false;
    }
}

function setPendingEnemyAllAttackers($username, $on)
{
    global $db;
    if (!isset($db)) {
        return false;
    }
    ensureEnemyAllAttackersColumn();
    try {
        $stmt = $db->prepare("UPDATE pending_enemies SET all_attackers = ? WHERE LOWER(username) = LOWER(?)");
        $stmt->execute([$on ? 1 : 0, ltrim(trim((string)$username), "@")]);
        return $stmt->rowCount() > 0;
    } catch (Exception $e) {
        return false;
    }
}

function pendingUserExists($kind, $username)
{
    global $db;
    $table = pendingTableFor($kind);
    if ($table === null || !isset($db)) {
        return false;
    }
    try {
        $stmt = $db->prepare("SELECT 1 FROM $table WHERE LOWER(username) = LOWER(?) LIMIT 1");
        $stmt->execute([ltrim(trim((string)$username), "@")]);
        return (bool)$stmt->fetchColumn();
    } catch (Exception $e) {
        return false;
    }
}

function removePendingUser($kind, $username)
{
    global $db;
    $table = pendingTableFor($kind);
    if ($table === null || !isset($db)) {
        return false;
    }
    try {
        $stmt = $db->prepare("DELETE FROM $table WHERE LOWER(username) = LOWER(?)");
        return $stmt->execute([ltrim(trim((string)$username), "@")]);
    } catch (Exception $e) {
        return false;
    }
}

function getPendingUsers($kind)
{
    global $db;
    $table = pendingTableFor($kind);
    if ($table === null || !isset($db)) {
        return [];
    }
    try {
        $stmt = $db->query("SELECT username, added_by, created_at FROM $table ORDER BY created_at ASC");
        return $stmt->fetchAll(PDO::FETCH_ASSOC);
    } catch (Exception $e) {
        return [];
    }
}

/*
If this user was added by @username while the bot had never seen
them, their pending row is migrated to the real table now that
their id is known (their message carries id + username + name).
Returns the list of kinds migrated ("admin"/"owner"/"enemy").
*/
function migratePendingUser($from)
{
    global $db;
    $migrated = [];
    if (!is_array($from) || empty($from["id"]) || empty($from["username"])) {
        return $migrated;
    }
    $uid = (int)$from["id"];
    $username = ltrim(trim($from["username"]), "@");
    $firstName = trim($from["first_name"] ?? "Unknown");
    // Pending spam targets migrate into spam_targets the same way.
    if (pendingUserExists("spam", $username)) {
        $addedBy = 0;
        try {
            $stmt = $db->prepare("SELECT added_by FROM pending_spam_targets WHERE LOWER(username) = LOWER(?) LIMIT 1");
            $stmt->execute([$username]);
            $addedBy = (int)($stmt->fetchColumn() ?: 0);
        } catch (Exception $e) {
        }
        if (!getSpamTarget($uid)) {
            addSpamTarget($uid, $username, $firstName, $addedBy);
        }
        removePendingUser("spam", $username);
        $migrated[] = "spam";
    }
    foreach (["admin" => "adminExists", "owner" => "ownerExists", "main_owner" => "mainOwnerExists", "enemy" => "enemyExists"] as $kind => $existsFn) {
        if (!pendingUserExists($kind, $username)) {
            continue;
        }
        $addedBy = 0;
        // Edit 112: a pending «دشمن همه» keeps its all-attackers
        // mode when it becomes a real enemy.
        $pendingAll112 = 0;
        try {
            $table = pendingTableFor($kind);
            $stmt = $db->prepare("SELECT added_by FROM $table WHERE LOWER(username) = LOWER(?) LIMIT 1");
            $stmt->execute([$username]);
            $addedBy = (int)($stmt->fetchColumn() ?: 0);
            if ($kind === "enemy") {
                $pend112 = getPendingEnemy($username);
                $pendingAll112 = $pend112 ? (int)($pend112["all_attackers"] ?? 0) : 0;
            }
        } catch (Exception $e) {
        }
        if (!$existsFn($uid)) {
            if ($kind === "admin") {
                addAdmin($uid, $username, $firstName, $addedBy);
            } elseif ($kind === "owner") {
                addOwner($uid, $username, $firstName, $addedBy);
            } elseif ($kind === "main_owner") {
                addMainOwner($uid, $username, $firstName, $addedBy);
            } else {
                addEnemy($uid, $username, $firstName, $addedBy, $pendingAll112);
            }
        } elseif ($kind === "enemy" && $pendingAll112) {
            // Already a normal enemy: the pending all-mode upgrades
            // it (a normal pending row never downgrades all-mode).
            setEnemyAllAttackers($uid, 1);
        }
        removePendingUser($kind, $username);
        $migrated[] = $kind;
    }
    return $migrated;
}

/*
Resolves "@username" / "username" / "123456789" into a target the
caller can ALWAYS use — it returns false only for empty input:
- numeric id -> ["kind" => "id", ...] (getTelegramUser already
  falls back to a synthetic user, so a numeric id never fails)
- "@123456789" (an id written with @) -> kind "id" too
- @username that resolves anywhere -> kind "id" with the real id
- @username that resolves NOWHERE -> ["kind" => "username", ...]
  — the caller stores it as pending instead of erroring.
*/
function resolveTargetUser($input)
{
    $raw = trim((string)$input);
    if ($raw === "") {
        return false;
    }
    if (str_starts_with($raw, "@")) {
        $name = ltrim($raw, "@");
        if ($name === "") {
            return false;
        }
        if (ctype_digit($name)) {
            $u = getTelegramUser($name);
            return ["kind" => "id", "id" => (int)$u["id"], "username" => $u["username"] ?? "", "first_name" => $u["first_name"] ?? "کاربر"];
        }
        $byName = findKnownUserByName($name);
        if ($byName) {
            return ["kind" => "id", "id" => (int)$byName["id"], "username" => $byName["username"] ?? "", "first_name" => $byName["first_name"] ?? "Unknown"];
        }
        $u = getTelegramUser("@" . $name);
        if ($u) {
            return ["kind" => "id", "id" => (int)$u["id"], "username" => $u["username"] ?? "", "first_name" => $u["first_name"] ?? "Unknown"];
        }
        return ["kind" => "username", "id" => 0, "username" => $name, "first_name" => ""];
    }
    if (is_numeric($raw)) {
        $u = getTelegramUser($raw);
        return ["kind" => "id", "id" => (int)$u["id"], "username" => $u["username"] ?? "", "first_name" => $u["first_name"] ?? "کاربر"];
    }
    // Bare username without @ — or a first name (no-username target).
    // known_users first (local, and a met user beats a stranger's
    // @username that merely spells the same).
    $byName = findKnownUserByName($raw);
    if ($byName) {
        return ["kind" => "id", "id" => (int)$byName["id"], "username" => $byName["username"] ?? "", "first_name" => $byName["first_name"] ?? "Unknown"];
    }
    $u = getTelegramUser("@" . $raw);
    if ($u) {
        return ["kind" => "id", "id" => (int)$u["id"], "username" => $u["username"] ?? "", "first_name" => $u["first_name"] ?? "Unknown"];
    }
    return ["kind" => "username", "id" => 0, "username" => $raw, "first_name" => ""];
}

function getEnemies()  
{  
    global $db;  
  
    $stmt = $db->query("  
        SELECT *  
        FROM enemies  
        ORDER BY id ASC  
    ");  
  
    return $stmt->fetchAll(PDO::FETCH_ASSOC);  
}  
  
  
  
function removeEnemy($user_id)  
{  
    global $db;  
  
    $stmt = $db->prepare("  
        DELETE FROM enemies  
        WHERE user_id = ?  
    ");  
  
    return $stmt->execute([  
        $user_id  
    ]);  
}  
  
  
  
function isEnemy($user_id)  
{  
    global $db;  
  
    $stmt = $db->prepare("  
        SELECT id  
        FROM enemies  
        WHERE user_id = ?  
        LIMIT 1  
    ");  
  
    $stmt->execute([  
        $user_id  
    ]);  
  
    return $stmt->fetch(PDO::FETCH_ASSOC);  
}  
  
  
  
function clearEnemies()  
{  
    global $db;  
  
    return $db->exec("  
        DELETE FROM enemies  
    ");  
}  
  
  
  
/*
====================
ADMINS (dynamic, added with .setadmin / .تنظیم مدیر)
====================
*/

function adminExists($user_id)
{
    global $db;

    $stmt = $db->prepare("
        SELECT user_id
        FROM admins
        WHERE user_id = ?
        LIMIT 1
    ");

    $stmt->execute([
        $user_id
    ]);

    return (bool)$stmt->fetch(PDO::FETCH_ASSOC);
}



function addAdmin($user_id, $username, $first_name, $added_by)
{
    global $db;

    $stmt = $db->prepare("
        INSERT OR IGNORE INTO admins
        (
            user_id,
            username,
            first_name,
            added_by,
            created_at
        )
        VALUES
        (
            ?,
            ?,
            ?,
            ?,
            ?
        )
    ");

    return $stmt->execute([
        $user_id,
        $username,
        $first_name,
        $added_by,
        time()
    ]);
}



function removeAdmin($user_id)
{
    global $db;

    $stmt = $db->prepare("
        DELETE FROM admins
        WHERE user_id = ?
    ");

    return $stmt->execute([
        $user_id
    ]);
}



function deleteAllAdmins()
{
    global $db;

    $stmt = $db->prepare("
        DELETE FROM admins
    ");

    $stmt->execute();

    return $stmt->rowCount();
}



function getAdmins()
{
    global $db;

    $stmt = $db->query("
        SELECT *
        FROM admins
        ORDER BY created_at ASC
    ");

    return $stmt->fetchAll(PDO::FETCH_ASSOC);
}



/*  
====================  
SYSTEM SETTINGS  
====================  
*/  
  
  
function getSettings()  
{  
    global $db;  
  
  
    $stmt = $db->query("  
        SELECT *  
        FROM settings  
        WHERE id = 1  
    ");  
  
  
    $row = $stmt->fetch(PDO::FETCH_ASSOC);  
  
  
    if(!$row){  
  
        $db->exec("  
            INSERT INTO settings(  
                id,  
                system,  
                delay  
            )  
            VALUES(  
                1,  
                1,  
                5  
            )  
        ");  
  
  
        return [  
            "system"=>1,  
            "delay"=>5  
        ];  
    }  
  
  
    return $row;  
}  
  
  
  
  
  
function setSystem($status)  
{  
    global $db;  
  
    $stmt = $db->prepare("  
        UPDATE settings  
        SET system = ?  
        WHERE id = 1  
    ");  
  
    return $stmt->execute([$status]);  
}  
  
  
function setDelay($delay)  
{  
    global $db;  
  
    $stmt = $db->prepare("  
        UPDATE settings  
        SET delay = ?  
        WHERE id = 1  
    ");  
  
    return $stmt->execute([  
        $delay  
    ]);  
}  
  
  
function systemStatus()  
{  
    return getSettings()["system"];  
}  
  
  
/*
====================
MINI APP APPEARANCE SETTINGS (Edit 17)
Per-Telegram-user: lang (fa/en), theme (purple/blue/black/yellow/red),
bg (terror/previous). Unknown values fall back to defaults.
====================
*/

function getUserSettings($userId)
{
    global $db;
    $defaults = ["lang" => "fa", "theme" => "purple", "bg" => "terror"];
    if (!isset($db)) {
        return $defaults;
    }
    try {
        $stmt = $db->prepare("SELECT lang, theme, bg FROM user_settings WHERE user_id = ? LIMIT 1");
        $stmt->execute([(int)$userId]);
        $row = $stmt->fetch(PDO::FETCH_ASSOC);
        if (!$row) {
            return $defaults;
        }
        return [
            "lang" => ($row["lang"] === "en") ? "en" : "fa",
            "theme" => in_array($row["theme"], ["purple", "blue", "black", "yellow", "red"], true) ? $row["theme"] : "purple",
            "bg" => ($row["bg"] === "previous") ? "previous" : "terror",
        ];
    } catch (Exception $e) {
        return $defaults;
    }
}

function setUserSettings($userId, $lang, $theme, $bg)
{
    global $db;
    if (!isset($db)) {
        return false;
    }
    $lang = ($lang === "en") ? "en" : "fa";
    $theme = in_array($theme, ["purple", "blue", "black", "yellow", "red"], true) ? $theme : "purple";
    $bg = ($bg === "previous") ? "previous" : "terror";
    try {
        $stmt = $db->prepare("INSERT INTO user_settings (user_id, lang, theme, bg, updated_at) VALUES (?, ?, ?, ?, ?) ON CONFLICT(user_id) DO UPDATE SET lang = excluded.lang, theme = excluded.theme, bg = excluded.bg, updated_at = excluded.updated_at");
        return $stmt->execute([(int)$userId, $lang, $theme, $bg, time()]);
    } catch (Exception $e) {
        return false;
    }
}

/*
====================
EDIT 17 — GROUPS / ATTACKER SWITCHES / OP NOTICES
====================
*/

// The main bot's own info (cached per request). getMe is one extra
// API call per request at most — only used when a display list is
// actually built (Groups section, attacker toggles).
function getMainBotInfo()
{
    static $info = null;
    if ($info !== null) {
        return $info;
    }
    $info = ["bot_id" => (int)BOT_ID, "username" => "", "first_name" => "اصلی"];
    $me = bot("getMe");
    if (!empty($me["ok"]) && !empty($me["result"]["id"])) {
        $info["username"] = $me["result"]["username"] ?? "";
        $info["first_name"] = $me["result"]["first_name"] ?? "اصلی";
    }
    return $info;
}

// Display list of every attacker: the main bot first, then the
// enabled relay tokens in add order. Each row: bot_id, username,
// first_name, label ("اتکر اصلی" / "اتکر 1".."اتکر N"). The Groups
// section and the per-user attacker toggles show the same chips.
function getBotDisplayList()
{
    $list = [];
    $main = getMainBotInfo();
    $main["label"] = "اتکر اصلی";
    $list[] = $main;
    $i = 1;
    foreach (getBotTokens() as $tk) {
        $list[] = [
            "bot_id" => (int)($tk["bot_id"] ?? 0),
            "username" => $tk["bot_username"] ?? "",
            "first_name" => $tk["bot_username"] ?? ("Bot " . ($tk["bot_id"] ?? "")),
            "label" => "اتکر " . $i,
        ];
        $i++;
    }
    return $list;
}

// The senders for a chat, after the Edit 17 switches:
// - a bot muted in this group (group_attackers active=0) never sends there
// - a bot muted for this user (user_attackers allowed=0) never answers them
// No row anywhere = included. Returns [null, tokenRow, ...] in the
// usual rotation order; an empty array means nothing may send.
function getActiveSenders($chatId, $userId = null)
{
    global $db;
    $chatId = (int)$chatId;
    $mutedGroups = [];
    $mutedUsers = [];
    if (isset($db)) {
        try {
            $stmt = $db->prepare("SELECT bot_id FROM group_attackers WHERE chat_id = ? AND active = 0");
            $stmt->execute([$chatId]);
            $mutedGroups = $stmt->fetchAll(PDO::FETCH_COLUMN) ?: [];
            if ($userId !== null) {
                $stmt = $db->prepare("SELECT bot_id FROM user_attackers WHERE user_id = ? AND allowed = 0");
                $stmt->execute([(int)$userId]);
                $mutedUsers = $stmt->fetchAll(PDO::FETCH_COLUMN) ?: [];
            }
        } catch (Exception $e) {
        }
    }
    $muted = array_map("intval", array_merge($mutedGroups, $mutedUsers));
    $senders = [];
    if (!in_array((int)BOT_ID, $muted, true)) {
        $senders[] = null;
    }
    foreach (getBotTokens() as $tk) {
        if (!in_array((int)($tk["bot_id"] ?? 0), $muted, true)) {
            $senders[] = $tk;
        }
    }
    return $senders;
}

// Remember a group/supergroup the bot sees, so the mini app can
// list "the groups the attacker has joined". Called for every
// update's chat (index.php), before the gates.
function recordKnownChat($chat)
{
    global $db;
    if (!isset($db) || !is_array($chat)) {
        return;
    }
    $type = $chat["type"] ?? "";
    if ($type !== "group" && $type !== "supergroup") {
        return;
    }
    $id = (int)($chat["id"] ?? 0);
    if ($id === 0) {
        return;
    }
    try {
        $stmt = $db->prepare("INSERT INTO known_chats (chat_id, title, type, username, member_count, updated_at) VALUES (?, ?, ?, ?, 0, ?) ON CONFLICT(chat_id) DO UPDATE SET title = excluded.title, type = excluded.type, username = excluded.username, updated_at = excluded.updated_at");
        $stmt->execute([$id, $chat["title"] ?? "", $type, $chat["username"] ?? "", time()]);
    } catch (Exception $e) {
    }
}

function forgetKnownChat($chatId)
{
    global $db;
    if (!isset($db)) {
        return;
    }
    try {
        $stmt = $db->prepare("DELETE FROM known_chats WHERE chat_id = ?");
        $stmt->execute([(int)$chatId]);
    } catch (Exception $e) {
    }
}

function getGroupAttackerRows($chatId)
{
    global $db;
    $rows = [];
    if (isset($db)) {
        try {
            $stmt = $db->prepare("SELECT bot_id, active, joined, checked_at FROM group_attackers WHERE chat_id = ?");
            $stmt->execute([(int)$chatId]);
            foreach ($stmt->fetchAll(PDO::FETCH_ASSOC) as $r) {
                $rows[(int)$r["bot_id"]] = $r;
            }
        } catch (Exception $e) {
        }
    }
    return $rows;
}

function setGroupAttacker($chatId, $botId, $active)
{
    global $db;
    if (!isset($db)) {
        return false;
    }
    try {
        $stmt = $db->prepare("INSERT INTO group_attackers (chat_id, bot_id, active, joined, checked_at) VALUES (?, ?, ?, 1, ?) ON CONFLICT(chat_id, bot_id) DO UPDATE SET active = excluded.active");
        return $stmt->execute([(int)$chatId, (int)$botId, $active ? 1 : 0, time()]);
    } catch (Exception $e) {
        return false;
    }
}

// Asks Telegram whether a bot is a member of a chat (via the MAIN
// bot token — getChatMember works for any user id when the main
// bot is in the chat). Caches the answer in group_attackers for
// up to an hour so the Groups list does not hammer the API.
function checkBotJoined($chatId, $botId)
{
    global $db;
    $chatId = (int)$chatId;
    $botId = (int)$botId;
    $rows = getGroupAttackerRows($chatId);
    $row = $rows[$botId] ?? null;
    if ($row && (time() - (int)($row["checked_at"] ?? 0)) < 3600) {
        return (int)($row["joined"] ?? 1) === 1;
    }
    $res = bot("getChatMember", ["chat_id" => $chatId, "user_id" => $botId]);
    $joined = !empty($res["ok"]) && in_array($res["result"]["status"] ?? "", ["creator", "administrator", "member", "restricted"], true);
    if (isset($db)) {
        try {
            $stmt = $db->prepare("INSERT INTO group_attackers (chat_id, bot_id, active, joined, checked_at) VALUES (?, ?, 1, ?, ?) ON CONFLICT(chat_id, bot_id) DO UPDATE SET joined = excluded.joined, checked_at = excluded.checked_at");
            $stmt->execute([$chatId, $botId, $joined ? 1 : 0, time()]);
        } catch (Exception $e) {
        }
    }
    return $joined;
}

function hideGroup($chatId, $by)
{
    global $db;
    if (!isset($db)) {
        return false;
    }
    try {
        $stmt = $db->prepare("INSERT OR REPLACE INTO hidden_groups (chat_id, hidden_by, hidden_at) VALUES (?, ?, ?)");
        return $stmt->execute([(int)$chatId, (int)$by, time()]);
    } catch (Exception $e) {
        return false;
    }
}

function unhideGroup($chatId)
{
    global $db;
    if (!isset($db)) {
        return false;
    }
    try {
        $stmt = $db->prepare("DELETE FROM hidden_groups WHERE chat_id = ?");
        return $stmt->execute([(int)$chatId]);
    } catch (Exception $e) {
        return false;
    }
}

function isGroupHidden($chatId)
{
    global $db;
    if (!isset($db)) {
        return false;
    }
    try {
        $stmt = $db->prepare("SELECT 1 FROM hidden_groups WHERE chat_id = ? LIMIT 1");
        $stmt->execute([(int)$chatId]);
        return (bool)$stmt->fetchColumn();
    } catch (Exception $e) {
        return false;
    }
}

// Full group list for the mini app Groups section / repeat picker.
// Each group: chat_id, title, username, member_count, hidden,
// attackers: [{bot_id, label, name, active, joined}].
// Member counts refresh (getChat + getChatMemberCount) when the
// stored value is older than an hour. Hidden groups are only
// included for the main owner.
function getGroupsList($viewerId)
{
    global $db;
    $out = [];
    if (!isset($db)) {
        return $out;
    }
    $hidden = [];
    try {
        $hidden = $db->query("SELECT chat_id FROM hidden_groups")->fetchAll(PDO::FETCH_COLUMN) ?: [];
    } catch (Exception $e) {
    }
    $hidden = array_map("intval", $hidden);
    $isMain = isMainOwner($viewerId);
    try {
        $rows = $db->query("SELECT * FROM known_chats ORDER BY updated_at DESC")->fetchAll(PDO::FETCH_ASSOC) ?: [];
    } catch (Exception $e) {
        $rows = [];
    }
    $bots = getBotDisplayList();
    foreach ($rows as $r) {
        $cid = (int)$r["chat_id"];
        $isHidden = in_array($cid, $hidden, true);
        if ($isHidden && !$isMain) {
            continue;
        }
        // Refresh member count when stale — or when it is 0
        // (unknown). A 0 must never sit there for hours: a new
        // group is recorded with 0, and updated_at refreshes on
        // every message, so the 1h rule alone never fired in an
        // active group.
        if ((int)($r["member_count"] ?? 0) === 0 || (time() - (int)($r["updated_at"] ?? 0)) > 3600) {
            $chat = bot("getChat", ["chat_id" => $cid]);
            if (!empty($chat["ok"]) && !empty($chat["result"]["id"])) {
                $cnt = bot("getChatMemberCount", ["chat_id" => $cid]);
                $members = (int)($cnt["result"] ?? 0);
                try {
                    $stmt = $db->prepare("UPDATE known_chats SET title = ?, username = ?, member_count = ?, updated_at = ? WHERE chat_id = ?");
                    $stmt->execute([$chat["result"]["title"] ?? $r["title"], $chat["result"]["username"] ?? $r["username"], $members, time(), $cid]);
                } catch (Exception $e) {
                }
                $r["title"] = $chat["result"]["title"] ?? $r["title"];
                $r["username"] = $chat["result"]["username"] ?? $r["username"];
                $r["member_count"] = $members;
            }
        }
        $arows = getGroupAttackerRows($cid);
        $attackers = [];
        foreach ($bots as $b) {
            $bid = (int)$b["bot_id"];
            $row = $arows[$bid] ?? null;
            $joined = $row ? (int)($row["joined"] ?? 1) === 1 : checkBotJoined($cid, $bid);
            $attackers[] = [
                "bot_id" => $bid,
                "label" => $b["label"],
                "name" => $b["first_name"] . ($b["username"] ? " @" . $b["username"] : ""),
                "active" => $row ? (int)($row["active"] ?? 1) === 1 : true,
                "joined" => $joined,
            ];
        }
        $out[] = [
            "chat_id" => $cid,
            "title" => $r["title"] ?? "",
            "username" => $r["username"] ?? "",
            "member_count" => (int)($r["member_count"] ?? 0),
            "hidden" => $isHidden,
            "attackers" => $attackers,
        ];
    }
    return $out;
}

function getUserAttackerRows($userId)
{
    global $db;
    $rows = [];
    if (isset($db)) {
        try {
            $stmt = $db->prepare("SELECT bot_id, allowed FROM user_attackers WHERE user_id = ?");
            $stmt->execute([(int)$userId]);
            foreach ($stmt->fetchAll(PDO::FETCH_ASSOC) as $r) {
                $rows[(int)$r["bot_id"]] = (int)$r["allowed"] === 1;
            }
        } catch (Exception $e) {
        }
    }
    return $rows;
}

function setUserAttacker($userId, $botId, $allowed)
{
    global $db;
    if (!isset($db)) {
        return false;
    }
    try {
        $stmt = $db->prepare("INSERT INTO user_attackers (user_id, bot_id, allowed) VALUES (?, ?, ?) ON CONFLICT(user_id, bot_id) DO UPDATE SET allowed = excluded.allowed");
        return $stmt->execute([(int)$userId, (int)$botId, $allowed ? 1 : 0]);
    } catch (Exception $e) {
        return false;
    }
}

// Edit 18: true when a bot is muted for a user (user_attackers
// row with allowed = 0). No row means allowed — muting is
// opt-in, never the default. The main bot uses this in index.php
// to ignore a muted person's commands entirely.
function isBotMutedForUser($userId, $botId)
{
    $rows = getUserAttackerRows($userId);
    $botId = (int)$botId;
    return array_key_exists($botId, $rows) && $rows[$botId] === false;
}

// The "operation started" notice (Edit 17): when spam / repeat /
// replay starts, the commander gets a private message with the
// details and a glassy red Cancel button. The button's callback
// ("cancel_op") only sets the stop flag — the job checks it every
// turn — so it works even while a detached job is sending: the
// webhook is never blocked, because the job runs in its own
// process and the webhook only answers callbacks.
function sendOpStarted($userId, $kindLabel, $count, $detail = "", $targetChatId = 0)
{
    $text = "🚀 " . $kindLabel . " شروع شد: " . $count . " پیام";
    if ($detail !== "") {
        $text .= "\n" . $detail;
    }
    // Edit 19: the Cancel button carries the TARGET chat, so it
    // stops exactly this operation even when several groups run
    // at once (one global stop flag could never tell them apart).
    $cbData = ((int)$targetChatId !== 0) ? "cancel_op:" . (int)$targetChatId : "cancel_op";
    $res = bot("sendMessage", [
        "chat_id" => (int)$userId,
        "text" => $text,
        "reply_markup" => json_encode([
            "inline_keyboard" => [[
                ["text" => "Cancel", "callback_data" => $cbData, "style" => "danger"],
            ]],
        ]),
    ]);
    // The caller passes this id to the detached job, which edits
    // this very message with the final result (and drops the
    // Cancel button) when the operation ends.
    return (int)($res["result"]["message_id"] ?? 0);
}

// Edit 19: the "operation started" notice goes to the commander
// AND to the main owner (unless they are the same person), so
// the owner always sees who started a spam / repeat / replay
// and can Cancel it from their own copy. Returns
// ["commander" => msgId, "owner" => msgId] (owner 0 when no
// second notice was sent). The detached job gets both ids and
// edits both notices with the result when it ends.
function notifyOpStarted($commanderId, $kindLabel, $count, $detail, $targetChatId, $starterName = "")
{
    $commanderId = (int)$commanderId;
    $cmdMsgId = sendOpStarted($commanderId, $kindLabel, $count, $detail, $targetChatId);
    $ownerMsgId = 0;
    if ($commanderId !== (int)OWNER_ID) {
        $by = ($starterName !== "") ? "👤 توسط " . $starterName : "👤 توسط " . $commanderId;
        $ownerDetail = ($detail !== "" ? $detail . "\n" : "") . $by;
        $ownerMsgId = sendOpStarted((int)OWNER_ID, $kindLabel, $count, $ownerDetail, $targetChatId);
    }
    return ["commander" => $cmdMsgId, "owner" => $ownerMsgId];
}

// Edit the "started" notices with the final result (the edit
// drops the Cancel button). The commander's copy is edited
// as-is; the main owner's copy is prefixed with who started it.
function editOpNotices($commanderId, $opMsgId, $ownerMsgId, $text)
{
    $commanderId = (int)$commanderId;
    if ($commanderId > 0 && (int)$opMsgId > 0) {
        bot("editMessageText", [
            "chat_id" => $commanderId,
            "message_id" => (int)$opMsgId,
            "text" => $text,
        ]);
    }
    if ((int)$ownerMsgId > 0 && $commanderId !== (int)OWNER_ID) {
        $who = findKnownUser($commanderId);
        $name = "";
        if (is_array($who)) {
            $name = trim(($who["first_name"] ?? "") . (!empty($who["username"]) ? " (@" . $who["username"] . ")" : ""));
        }
        if ($name === "") {
            $name = (string)$commanderId;
        }
        bot("editMessageText", [
            "chat_id" => (int)OWNER_ID,
            "message_id" => (int)$ownerMsgId,
            "text" => "👤 " . $name . "\n" . $text,
        ]);
    }
}

// sendDocument needs a multipart upload (the JSON bot() helper
// cannot carry a file). Uploads a local file to a chat.
function botSendDocument($chatId, $filePath, $filename, $caption = "", $mime = "text/plain")
{
    if (!is_file($filePath)) {
        return ["ok" => false, "error_code" => 0, "description" => "file not found"];
    }
    $url = "https://api.telegram.org/bot" . TOKEN . "/sendDocument";
    $ch = curl_init($url);
    curl_setopt($ch, CURLOPT_RETURNTRANSFER, true);
    curl_setopt($ch, CURLOPT_TIMEOUT, 60);
    curl_setopt($ch, CURLOPT_POST, true);
    curl_setopt($ch, CURLOPT_POSTFIELDS, [
        "chat_id" => (int)$chatId,
        "caption" => $caption,
        "document" => new CURLFile($filePath, $mime, $filename),
    ]);
    $raw = curl_exec($ch);
    $code = (int)curl_getinfo($ch, CURLINFO_HTTP_CODE);
    curl_close($ch);
    $decoded = json_decode($raw ?: "", true);
    if (is_array($decoded)) {
        anonRecordBotSend("sendDocument", $decoded, TOKEN);
        return $decoded;
    }
    return ["ok" => false, "error_code" => $code, "description" => "no response from Telegram"];
}

// The export file for the Texts section: every saved text on its
// own line, so the file can be re-imported line by line.
function buildTextsExport()
{
    $lines = [];
    foreach (getEnemyTexts() as $t) {
        $txt = trim($t["text"] ?? "");
        if ($txt !== "") {
            $lines[] = $txt;
        }
    }
    return implode("\n", $lines);
}  
  
  
function showSettings($chat_id,$message_id)
{
    $settings = getSettings();

    $system = ($settings["system"] ?? 0)
        ? "🟢 ON"
        : "🔴 OFF";

    $enemy_system = ($settings["enemy_system"] ?? 1)
        ? "🟢 ON"
        : "🔴 OFF";

    $delay = $settings["delay"] ?? 5;

    bot("editMessageText",[
        "chat_id"=>$chat_id,
        "message_id"=>$message_id,
        "parse_mode"=>"HTML",

        "text"=>
"『 ⚙️ 𝗦𝗘𝗧𝗧𝗜𝗡𝗚𝗦 』

⚙️ Attacker System:
{$system}

👥 Enemy System:
{$enemy_system}

⏱️ Default Delay:
{$delay}s

Select an option 👇",

        "reply_markup"=>json_encode([
            "inline_keyboard"=>[

                [
                    [
                        "text"=>"⚙️ 𝗔𝗧𝗧𝗔𝗖𝗞𝗘𝗥: ".$system,
                        "callback_data"=>"toggle_system",
                        "style"=>"success"
                    ]
                ],

                [
                    [
                        "text"=>"👥 𝗘𝗡𝗘𝗠𝗬: ".$enemy_system,
                        "callback_data"=>"toggle_enemy_system",
                        "style"=>"success"
                    ]
                ],

                [
                    [
                        "text"=>"🔄 𝗥𝗘𝗦𝗘𝗧 𝗗𝗘𝗟𝗔𝗬",
                        "callback_data"=>"delay_global_reset",
                        "style"=>"danger"
                    ]
                ],

                [
                    [
                        "text"=>"⏪ -5",
                        "callback_data"=>"delay_global_minus5",
                        "style"=>"primary"
                    ],
                    [
                        "text"=>"➖ -1",
                        "callback_data"=>"delay_global_down",
                        "style"=>"primary"
                    ],
                    [
                        "text"=>"➕ +1",
                        "callback_data"=>"delay_global_up",
                        "style"=>"primary"
                    ],
                    [
                        "text"=>"⏩ +5",
                        "callback_data"=>"delay_global_plus5",
                        "style"=>"primary"
                    ]
                ],

                [
                    [
                        "text"=>"💠 𝗖𝗢𝗠𝗠𝗔𝗡𝗗𝗦",
                        "callback_data"=>"panel_commands",
                        "style"=>"primary"
                    ]
                ],

                [
                    [
                        "text"=>"🔙 𝗕𝗔𝗖𝗞",
                        "callback_data"=>"panel_back",
                        "style"=>"danger"
                    ]
                ]

            ]
        ])
    ]);
}
  
/*
====================
GLASS COMMANDS MENU (inside Settings)
====================
*/

function showCommandsMenu($chat_id, $message_id)
{
    bot("editMessageText",[
        "chat_id"=>$chat_id,
        "message_id"=>$message_id,
        "parse_mode"=>"HTML",

        "text"=>
"『 💠 𝗖𝗢𝗠𝗠𝗔𝗡𝗗𝗦 』

╭ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ╮

👑 <b>مالک‌ها</b>

<code>.setowner</code>
<code>.تنظیم مالک</code>

<code>.delowner</code>
<code>.حذف مالک</code>

<code>.owners</code>
<code>.مالک ها</code>

┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄

👑 <b>مدیران</b>

<code>.setadmin</code>
<code>.تنظیم مدیر</code>

<code>.deladmin</code>
<code>.حذف مدیر</code>

<code>.admins</code>
<code>.مدیران</code>

<code>.deladmins</code>
<code>.حذف مدیران</code>

┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄

🤖 <b>توکن‌ها</b>

<code>.settoken</code>
<code>.ست توکن</code>

<code>.deltoken</code>
<code>.حذف توکن</code>

<code>.tokens</code>
<code>.توکن ها</code>

<code>.deltokens</code>
<code>.حذف توکن ها</code>

<code>.testtokens</code>
<code>.تست توکن ها</code>

┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄

🔁 <b>اسپم</b>

<code>.spam X TEXT</code>
<code>.اسپم X TEXT</code>

<code>.spam enemy X TEXT</code>
<code>.اسپم دشمن X TEXT</code>

<code>.spam X استیکر N</code>
<code>.اسپم X استیکر N</code>

<code>.spam X گیف N</code>
<code>.spam X متن N</code>

🔂 <b>تکرار</b>

<code>.repeat X @username</code>
<code>.تکرار X @username</code>

┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄

┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄

👥 <b>دشمنان</b>

<code>.setenemy</code>
<code>.تنظیم دشمن</code>

<code>.تنظیم دشمن همه</code>
همه‌ی اتکرها (اصلی + رله‌ها) به هر پیامش جواب می‌دن — روی پیامش ریپلای کن یا @یوزرنیم/آیدی بده

<code>.unenemy</code>
<code>.حذف دشمن</code>

<code>.حذف دشمن همه</code>
فقط حالت «همه» حذف می‌شه؛ دشمن معمولی می‌مونه و جواب‌ها دوباره نوبتی می‌شن

<code>.enemy list</code>
<code>.لیست دشمنان</code>

┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄

📝 <b>متن‌ها</b>

<code>.text add TEXT</code>
<code>.متن جدید TEXT</code>

<code>.text list</code>
<code>.لیست متن‌ها</code>

┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄

🎭 <b>استیکر و گیف</b>

<code>.savesticker</code>
<code>.سیو استیکر</code>

<code>.savegif</code>
<code>.سیو گیف</code>

<code>.delsticker N</code>
<code>.حذف استیکر N</code>

<code>.delstickers</code>
<code>.حذف استیکرها</code>

<code>.delgif N</code>
<code>.حذف گیف N</code>

<code>.delgifs</code>
<code>.حذف گیف‌ها</code>

<code>.stickers</code>
<code>.استیکرها</code>

<code>.gifs</code>
<code>.گیف‌ها</code>

┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄

⚙️ <b>سیستم</b>

<code>.system on / off</code>
<code>.سیستم روشن / خاموش</code>

<code>.ping</code>
<code>.پینگ</code>

<code>.panel</code>
<code>.پنل</code>

╰ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ╯",

        "reply_markup"=>json_encode([
            "inline_keyboard"=>[

                [
                    [
                        "text"=>"🔙 𝗕𝗔𝗖𝗞",
                        "callback_data"=>"panel_settings",
                        "style"=>"danger"
                    ]
                ]

            ]
        ])
    ]);
}


/*  
====================  
ENEMY TEXTS  
====================  
*/  
  
function getEnemyTexts()  
{  
    global $db;  
  
    $stmt = $db->query("  
        SELECT *  
        FROM enemy_texts  
        ORDER BY id ASC  
    ");  
  
    return $stmt->fetchAll(PDO::FETCH_ASSOC);  
}  
  
  
  
/*  
====================  
ADD ENEMY TEXT  
====================  
*/  
  
function addEnemyText($text)  
{  
    global $db;  
  
    $stmt = $db->prepare("  
        INSERT INTO enemy_texts  
        (  
            text  
        )  
        VALUES  
        (  
            ?  
        )  
    ");  
  
    return $stmt->execute([  
        $text  
    ]);  
}  
  
  
  
function deleteEnemyText($id)  
{  
    global $db;  
  
    $stmt = $db->prepare("  
        DELETE FROM enemy_texts  
        WHERE id = ?  
    ");  
  
    return $stmt->execute([  
        $id  
    ]);  
}  
  
  
  

function getEnemyTextById($id)
{
    global $db;

    $stmt = $db->prepare("
        SELECT *
        FROM enemy_texts
        WHERE id = ?
        LIMIT 1
    ");

    $stmt->execute([
        (int)$id
    ]);

    return $stmt->fetch(PDO::FETCH_ASSOC) ?: false;
}

function clearEnemyTexts()  
{  
    global $db;  
  
    $db->exec("DELETE FROM enemy_texts");  
  
    $db->exec("  
        DELETE FROM sqlite_sequence  
        WHERE name='enemy_texts'  
    ");  
  
    return true;  
}  
  
/*  
====================  
UPDATE LAST REPLY  
====================  
*/  
  
function updateLastReply($user_id)  
{  
    global $db;  
  
    $stmt = $db->prepare("  
        UPDATE enemies  
        SET last_reply = ?  
        WHERE user_id = ?  
    ");  
  
    return $stmt->execute([  
        time(),  
        $user_id  
    ]);  
}  
  
  
/*  
====================  
RANDOM TEXT  
====================  
*/  
  
function getRandomEnemyText()  
{  
    global $db;  
  
    $stmt = $db->query("  
        SELECT text  
        FROM enemy_texts  
        ORDER BY RANDOM()  
        LIMIT 1  
    ");  
  
    return $stmt->fetchColumn();  
}  
  
/*  
====================  
SET ENEMY DELAY  
====================  
*/  
  
function setEnemyDelay($user_id, $delay)  
{  
    global $db;  
  
    $stmt = $db->prepare("  
        UPDATE enemies  
        SET delay = ?  
        WHERE user_id = ?  
    ");  
  
    return $stmt->execute([  
        $delay,  
        $user_id  
    ]);  
}  
  
/*  
====================  
GET ENEMY  
====================  
*/  
  
function getEnemy($user_id)  
{  
    global $db;  
  
    $stmt = $db->prepare("  
        SELECT *  
        FROM enemies  
        WHERE user_id = ?  
        LIMIT 1  
    ");  
  
    $stmt->execute([  
        $user_id  
    ]);  
  
    return $stmt->fetch(PDO::FETCH_ASSOC);  
}  
  
/*  
====================  
INCREASE REPLY COUNT  
====================  
*/  
  
function increaseReplyCount($user_id)  
{  
    global $db;  
  
    $stmt = $db->prepare("  
        UPDATE enemies  
        SET reply_count = reply_count + 1  
        WHERE user_id = ?  
    ");  
  
    return $stmt->execute([  
        $user_id  
    ]);  
}  
  
/*  
====================  
FORMAT DATE  
====================  
*/  
  
function formatDateTime($timestamp)  
{  
    if(!$timestamp){  
        return "Never";  
    }  
  
    return date("Y/m/d H:i:s", $timestamp);  
}  
  
/*  
====================  
SET ENEMY ENABLED  
====================  
*/  
  
function setEnemyEnabled($user_id, $enabled)  
{  
    global $db;  
  
    $stmt = $db->prepare("  
        UPDATE enemies  
        SET enabled = ?  
        WHERE user_id = ?  
    ");  
  
    return $stmt->execute([  
        $enabled,  
        $user_id  
    ]);  
}  
  
/*  
====================  
ENEMY SYSTEM STATUS  
====================  
*/  
  
function enemySystemStatus()  
{  
    return getSettings()["enemy_system"] ?? 1;  
}  
  
/*  
====================  
ENEMY SYSTEM  
====================  
*/  
  
function setEnemySystem($status)  
{  
    global $db;  
  
    $stmt = $db->prepare("  
        UPDATE settings  
        SET enemy_system = ?  
        WHERE id = 1  
    ");  
  
    return $stmt->execute([  
        $status  
    ]);  
}  
  
/*  
====================  
ADMIN MESSAGE  
====================  
*/  
  
function adminMessage($chat_id, $text)
{
    // پاسخ‌های معمولی باقی می‌مانند؛ حذف فقط برای دستورهایی است
    // که صراحتاً از adminMessageAndDeleteCommand استفاده می‌کنند.
    return bot("sendMessage", [
        "chat_id" => $chat_id,
        "text" => $text
    ]);
}

/*
====================
DELETE COMMAND + SUCCESS REPLY
====================
*/

function adminMessageAndDeleteCommand($chat_id, $text, $command_message_id)
{
    $result = bot("sendMessage", [
        "chat_id" => $chat_id,
        "text" => $text
    ]);

    // اگر پاسخ موفق ارسال شد، حذف هر دو پیام را مستقل انجام بده.
    // ممکن است ربات دیگری زودتر پیام دستور کاربر را حذف کرده باشد؛
    // در آن حالت شکست deleteMessage برای دستور نباید حذف پاسخ این ربات را متوقف کند.
    if (($result["ok"] ?? false) === true && !empty($result["result"]["message_id"])) {
        bot("deleteMessage", [
            "chat_id" => $chat_id,
            "message_id" => (int)$command_message_id
        ]);

        // پاسخ همین ربات را همیشه جداگانه حذف کن.
        bot("deleteMessage", [
            "chat_id" => $chat_id,
            "message_id" => (int)$result["result"]["message_id"]
        ]);
    }

    return $result;
}

/*
====================
PERMANENT MESSAGE  
====================  
*/  
  
function sendMessage($chat_id, $text)  
{  
    return bot("sendMessage",[  
        "chat_id"=>$chat_id,  
        "text"=>$text  
    ]);  
}  
  
  
  
/*  
==========================  
ENEMY SETTINGS DISPLAY  
==========================  
*/  
  
function showEnemySettings($chat_id, $message_id, $enemy_id)
{
    global $db;

    $enemy = getEnemy($enemy_id);

    if(!$enemy){

        bot("editMessageText",[
            "chat_id"=>$chat_id,
            "message_id"=>$message_id,
            "text"=>"❌ Enemy not found."
        ]);

        return;
    }

    $delay = $enemy["delay"] ?? 0;

    $status = ($enemy["enabled"] ?? 1)
        ? "🟢 Enabled"
        : "🔴 Disabled";

    bot("editMessageText",[
        "chat_id"=>$chat_id,
        "message_id"=>$message_id,
        "parse_mode"=>"HTML",

        "text"=>
"『 ⚙️ 𝗘𝗡𝗘𝗠𝗬 𝗦𝗘𝗧𝗧𝗜𝗡𝗚𝗦 』

👤 Enemy ID:
{$enemy_id}

⏱️ Current Delay:
{$delay}s

📡 Status:
{$status}

Select an option 👇",

        "reply_markup"=>json_encode([
            "inline_keyboard"=>[

                [
                    [
                        "text"=>"➕ 𝗜𝗡𝗖𝗥𝗘𝗔𝗦𝗘",
                        "callback_data"=>"delay_up_".$enemy_id,
                        "style"=>"primary"
                    ],
                    [
                        "text"=>"➖ 𝗗𝗘𝗖𝗥𝗘𝗔𝗦𝗘",
                        "callback_data"=>"delay_down_".$enemy_id,
                        "style"=>"primary"
                    ]
                ],

                [
                    [
                        "text"=>"🟢 𝗘𝗡𝗔𝗕𝗟𝗘",
                        "callback_data"=>"enable_enemy_".$enemy_id,
                        "style"=>"success"
                    ],
                    [
                        "text"=>"🔴 𝗗𝗜𝗦𝗔𝗕𝗟𝗘",
                        "callback_data"=>"disable_enemy_".$enemy_id,
                        "style"=>"danger"
                    ]
                ],

                [
                    [
                        "text"=>"🗑 𝗥𝗘𝗠𝗢𝗩𝗘",
                        "callback_data"=>"enemy_remove_".$enemy_id,
                        "style"=>"danger"
                    ]
                ],

                [
                    [
                        "text"=>"🔙 𝗕𝗔𝗖𝗞",
                        "callback_data"=>"manage_enemy_".$enemy_id,
                        "style"=>"danger"
                    ]
                ]

            ]
        ])
    ]);
}
  
/*  
====================  
ADMIN STATE  
====================  
*/  
  
function setAdminState($admin_id,$state,$promptChatId = 0,$promptMessageId = 0)  
{  
    global $db;  
  
    $stmt=$db->prepare("  
    INSERT OR REPLACE INTO admin_states(  
        admin_id,  
        state,
        prompt_chat_id,
        prompt_message_id
    )  
    VALUES(?,?,?,?)  
    ");  
  
    return $stmt->execute([  
        $admin_id,  
        $state,
        (int)$promptChatId,
        (int)$promptMessageId
    ]);  
}

// Edit 23: the prompt message a waiting state came from (the ADD
// TARGET / SET GROUP prompt with the red ✖ کنسل button). [chat_id,
// message_id], or [0, 0] when there is none.
function getAdminStatePrompt($admin_id)
{
    global $db;
    $stmt = $db->prepare("
    SELECT prompt_chat_id, prompt_message_id
    FROM admin_states
    WHERE admin_id = ?
    ");
    $stmt->execute([$admin_id]);
    $row = $stmt->fetch(PDO::FETCH_ASSOC);
    if (!$row) {
        return [0, 0];
    }
    return [(int)($row["prompt_chat_id"] ?? 0), (int)($row["prompt_message_id"] ?? 0)];
}

// Edit 23: when a prompt WITH a cancel button is answered, the
// prompt must lose its button — Ali saw stale ✖ کنسل buttons
// sitting under answered prompts. Call BEFORE clearAdminState
// (which deletes the stored prompt ids).
function clearPromptKeyboard($admin_id)
{
    [$chatId, $messageId] = getAdminStatePrompt($admin_id);
    if ($chatId === 0 || $messageId === 0) {
        return;
    }
    bot("editMessageReplyMarkup", [
        "chat_id" => $chatId,
        "message_id" => $messageId,
        "reply_markup" => json_encode(["inline_keyboard" => []])
    ]);
}  
  
  
function getAdminState($admin_id)  
{  
    global $db;  
  
    $stmt=$db->prepare("  
    SELECT state  
    FROM admin_states  
    WHERE admin_id=?  
    ");  
  
    $stmt->execute([  
        $admin_id  
    ]);  
  
    return $stmt->fetchColumn();  
}  
  
  
  
  
  
function clearAdminState($admin_id)  
{  
    global $db;  
  
    $stmt=$db->prepare("  
    DELETE FROM admin_states  
    WHERE admin_id=?  
    ");  
  
    return $stmt->execute([  
        $admin_id  
    ]);  
}  
  
  
  
  
function savePanelSession($chat_id,$message_id)  
{  
    global $db;  
  
    $q=$db->prepare("  
    INSERT OR REPLACE INTO panel_sessions  
    (  
        chat_id,  
        message_id,  
        created_at  
    )  
    VALUES(?,?,?)  
    ");  
  
    return $q->execute([  
        $chat_id,  
        $message_id,  
        time()  
    ]);  
}  
  
  
  
function closeOldPanels()  
{  
    global $db;  
  
  
    $limit = time() - 900; // 15 دقیقه  
  
  
    $q=$db->prepare("  
    SELECT *  
    FROM panel_sessions  
    WHERE created_at < ?  
    ");  
  
    $q->execute([  
        $limit  
    ]);  
  
  
    $panels=$q->fetchAll(PDO::FETCH_ASSOC);  
  
  
  
    foreach($panels as $panel){  
  
  
        bot("editMessageText",[  
  
            "chat_id"=>$panel["chat_id"],  
  
            "message_id"=>$panel["message_id"],  
  
            "parse_mode"=>"HTML",  
  
            "text"=>  
"⌛️ <b>Panel Closed</b>  
  
به دلیل عدم فعالیت، پنل بسته شد."  
  
        ]);  
  
  
  
        $del=$db->prepare("  
        DELETE FROM panel_sessions  
        WHERE chat_id=? AND message_id=?  
        ");  
  
  
        $del->execute([  
  
            $panel["chat_id"],  
  
            $panel["message_id"]  
  
        ]);  
  
    }  
  
}  
  
/*  
====================  
SCHEDULER / SPAM SYSTEM  
====================  
*/  
  
/*
====================
RELAY BOT TOKENS
====================
*/

function getBotTokens()
{
    global $db;

    // Edit 92: enabled NULL (legacy/sync-mangled rows) counts as
    // enabled; empty-token / main-bot / duplicate rows never
    // enter rotation (tokens were set yet only main answered).
    try {
        $db->exec("CREATE TABLE IF NOT EXISTS bot_tokens(id INTEGER PRIMARY KEY AUTOINCREMENT, token TEXT UNIQUE, bot_id INTEGER, bot_username TEXT, added_by INTEGER, created_at INTEGER, enabled INTEGER DEFAULT 1, sort_order INTEGER DEFAULT 0, bot_first_name TEXT DEFAULT '')");
    } catch (Exception $e) {
    }
    $stmt = $db->query("
        SELECT *
        FROM bot_tokens
        WHERE enabled = 1 OR enabled IS NULL
        ORDER BY sort_order ASC, id ASC
    ");
    $out92 = [];
    $seen92 = [];
    foreach ($stmt->fetchAll(PDO::FETCH_ASSOC) as $tk92) {
        $bid92 = (int)($tk92["bot_id"] ?? 0);
        if (trim((string)($tk92["token"] ?? "")) === "") continue;
        if ($bid92 > 0 && $bid92 === (int)BOT_ID) continue;
        if ($bid92 > 0 && isset($seen92[$bid92])) continue;
        if ($bid92 > 0) $seen92[$bid92] = true;
        $out92[] = $tk92;
    }
    return $out92;
}



function getAllBotTokens()
{
    global $db;

    $stmt = $db->query("
        SELECT *
        FROM bot_tokens
        ORDER BY sort_order ASC, id ASC
    ");

    return $stmt->fetchAll(PDO::FETCH_ASSOC);
}



function countBotTokens()
{
    global $db;

    $stmt = $db->query("
        SELECT COUNT(*)
        FROM bot_tokens
    ");

    return (int)$stmt->fetchColumn();
}



function getBotTokenByNumber($number)
{
    $tokens = getAllBotTokens();
    $index = (int)$number - 1;

    if ($index < 0 || !isset($tokens[$index])) {
        return false;
    }

    return $tokens[$index];
}



function addBotToken($token, $bot_id, $bot_username, $added_by, $bot_first_name = "")
{
    global $db;

    try {
        $stmt = $db->prepare("
            INSERT INTO bot_tokens
            (
                token,
                bot_id,
                bot_username,
                bot_first_name,
                added_by,
                created_at,
                enabled,
                sort_order
            )
            VALUES
            (
                ?,
                ?,
                ?,
                ?,
                ?,
                ?,
                1,
                (SELECT COALESCE(MAX(sort_order), 0) + 1 FROM bot_tokens)
            )
        ");

        return $stmt->execute([
            $token,
            $bot_id,
            $bot_username,
            (string)$bot_first_name,
            $added_by,
            time()
        ]);
    } catch (Exception $e) {
        // Duplicate token (UNIQUE) or any other insert problem.
        return false;
    }
}



function deleteBotToken($id)
{
    global $db;

    $stmt = $db->prepare("
        DELETE FROM bot_tokens
        WHERE id = ?
    ");

    return $stmt->execute([
        $id
    ]);
}



function deleteAllBotTokens()
{
    global $db;

    $stmt = $db->prepare("
        DELETE FROM bot_tokens
    ");

    $stmt->execute();

    return $stmt->rowCount();
}





/*
====================
OWNERS (dynamic, added with .setowner / .تنظیم مالک)
====================
*/

function ownerExists($user_id)
{
    global $db;

    $stmt = $db->prepare("
        SELECT user_id
        FROM owners
        WHERE user_id = ?
        LIMIT 1
    ");

    $stmt->execute([
        $user_id
    ]);

    return (bool)$stmt->fetch(PDO::FETCH_ASSOC);
}



function addOwner($user_id, $username, $first_name, $added_by)
{
    global $db;

    $stmt = $db->prepare("
        INSERT OR IGNORE INTO owners
        (
            user_id,
            username,
            first_name,
            added_by,
            created_at
        )
        VALUES
        (
            ?,
            ?,
            ?,
            ?,
            ?
        )
    ");

    return $stmt->execute([
        $user_id,
        $username,
        $first_name,
        $added_by,
        time()
    ]);
}



function removeOwner($user_id)
{
    global $db;

    $stmt = $db->prepare("
        DELETE FROM owners
        WHERE user_id = ?
    ");

    return $stmt->execute([
        $user_id
    ]);
}



function getAllOwners()
{
    global $db;

    $stmt = $db->query("
        SELECT *
        FROM owners
        ORDER BY created_at ASC
    ");

    return $stmt->fetchAll(PDO::FETCH_ASSOC);
}

// Edit 63: added main owners — identical to root everywhere
// except adding another main owner (root-only, api.php).
function ensureMainOwnersTables()
{
    global $db;
    try {
        $db->exec("CREATE TABLE IF NOT EXISTS main_owners(user_id INTEGER UNIQUE, username TEXT, first_name TEXT, added_by INTEGER, created_at INTEGER)");
        $db->exec("CREATE TABLE IF NOT EXISTS pending_main_owners(username TEXT PRIMARY KEY, added_by INTEGER, created_at INTEGER)");
    } catch (Exception $e) {
    }
}
function mainOwnerExists($user_id)
{
    global $db;
    ensureMainOwnersTables();
    try {
        $stmt = $db->prepare("SELECT 1 FROM main_owners WHERE user_id = ? LIMIT 1");
        $stmt->execute([(int)$user_id]);
        return (bool)$stmt->fetchColumn();
    } catch (Exception $e) {
        return false;
    }
}
function addMainOwner($user_id, $username, $first_name, $added_by)
{
    global $db;
    ensureMainOwnersTables();
    try {
        return $db->prepare("INSERT OR IGNORE INTO main_owners (user_id, username, first_name, added_by, created_at) VALUES (?, ?, ?, ?, ?)")
            ->execute([(int)$user_id, $username, $first_name, (int)$added_by, time()]);
    } catch (Exception $e) {
        return false;
    }
}
function removeMainOwner($user_id)
{
    global $db;
    ensureMainOwnersTables();
    try {
        return $db->prepare("DELETE FROM main_owners WHERE user_id = ?")
            ->execute([(int)$user_id]);
    } catch (Exception $e) {
        return false;
    }
}
function getAllMainOwners()
{
    global $db;
    ensureMainOwnersTables();
    try {
        return $db->query("SELECT * FROM main_owners ORDER BY created_at ASC")
            ->fetchAll(PDO::FETCH_ASSOC);
    } catch (Exception $e) {
        return [];
    }
}



/*
====================
SAVED MEDIA (stickers + gifs)
====================
*/

function saveMedia($type, $file_id, $file_unique_id, $emoji, $added_by)
{
    global $db;

    try {
        $stmt = $db->prepare("
            INSERT INTO saved_media
            (
                type,
                file_id,
                file_unique_id,
                emoji,
                added_by,
                created_at
            )
            VALUES
            (
                ?,
                ?,
                ?,
                ?,
                ?,
                ?
            )
        ");

        $stmt->execute([
            $type,
            $file_id,
            $file_unique_id,
            $emoji,
            $added_by,
            time()
        ]);

        return (int)$db->lastInsertId();
    } catch (Exception $e) {
        return false;
    }
}



function getMediaByUniqueId($type, $uniqueId)
{
    if ($uniqueId === "") {
        return false;
    }

    global $db;

    $stmt = $db->prepare("
        SELECT *
        FROM saved_media
        WHERE type = ? AND file_unique_id = ?
        LIMIT 1
    ");

    $stmt->execute([
        $type,
        $uniqueId
    ]);

    return $stmt->fetch(PDO::FETCH_ASSOC) ?: false;
}



function getMediaByNumber($type, $num)
{
    // Positional numbering within the type: 1st saved sticker is #1,
    // 1st saved gif is #1, in save order.
    global $db;

    $stmt = $db->prepare("
        SELECT *
        FROM saved_media
        WHERE type = ?
        ORDER BY id ASC
        LIMIT 1 OFFSET ?
    ");

    $stmt->execute([
        $type,
        max(0, (int)$num - 1)
    ]);

    return $stmt->fetch(PDO::FETCH_ASSOC) ?: false;
}



function getMediaNumber($type, $id)
{
    // Position (1-based) of a saved row within its type.
    global $db;

    $stmt = $db->prepare("
        SELECT COUNT(*)
        FROM saved_media
        WHERE type = ? AND id <= ?
    ");

    $stmt->execute([
        $type,
        (int)$id
    ]);

    return (int)$stmt->fetchColumn();
}



function getAllMedia($type)
{
    global $db;

    $stmt = $db->prepare("
        SELECT *
        FROM saved_media
        WHERE type = ?
        ORDER BY id ASC
    ");

    $stmt->execute([
        $type
    ]);

    return $stmt->fetchAll(PDO::FETCH_ASSOC);
}



function countMedia($type)
{
    global $db;

    $stmt = $db->prepare("
        SELECT COUNT(*)
        FROM saved_media
        WHERE type = ?
    ");

    $stmt->execute([
        $type
    ]);

    return (int)$stmt->fetchColumn();
}



function deleteMedia($type, $id)
{
    global $db;

    $stmt = $db->prepare("
        DELETE FROM saved_media
        WHERE type = ? AND id = ?
    ");

    $stmt->execute([
        $type,
        (int)$id
    ]);

    return $stmt->rowCount();
}



function deleteAllMedia($type)
{
    global $db;

    $stmt = $db->prepare("
        DELETE FROM saved_media
        WHERE type = ?
    ");

    $stmt->execute([
        $type
    ]);

    return $stmt->rowCount();
}

function validateBotToken($token)
{
    $result = botWithToken($token, "getMe");

    if (
        !empty($result["ok"]) &&
        isset($result["result"]["id"])
    ) {
        return $result["result"];
    }

    return false;
}



/* ============================================================
   PER-ADMIN COMMAND PERMISSIONS (managed from the mini app)
   Keys = the command sections. No row for an admin+key means
   ALLOWED (default open — restrictions are opt-in, so nothing
   breaks for existing admins). Owners always have access.
   ============================================================ */
function adminPermissionKeys()
{
    return [
        "enemy"  => "👥 دشمنان",
        "enemy_system" => "📢 سیستم دشمن",
        "spam"   => "🔁 اسپم",
        "spam_enemy" => "🎯 اسپم دشمن",
        "for"    => "🔁 فور",
        "repeat" => "🔂 تکرار",
        "text"   => "📝 متن‌ها",
        "token"  => "🤖 توکن‌ها",
        "system" => "⚙️ سیستم",
        "panel"  => "💠 پنل",
        "media"  => "🎭 استیکر و گیف",
    ];
}

// Map a dot-command to its permission key (null = no permission
// needed: owner-only commands, .panel, .stop, /start, .help).
// Order matters: more specific prefixes first (.testtokens before
// .text, .enemy system before .system).
function commandPermissionKey($text)
{
    $t = trim($text ?? "");
    if ($t === "" || $t[0] !== ".") return null;
    $map = [
        ".settoken" => "token", ".ست توکن" => "token",
        ".deltokens" => "token", ".حذف توکن‌ها" => "token",
        ".حذف توکن ها" => "token", ".deltoken" => "token",
        ".حذف توکن" => "token", ".tokens" => "token",
        ".توکن‌ها" => "token", ".توکن ها" => "token",
        ".testtokens" => "token", ".تست توکن‌ها" => "token",
        ".تست توکن ها" => "token",
        ".spam enemy" => "spam_enemy",
        ".spam" => "spam", ".اسپم" => "spam",
        // Edit 56 — .فور is an ATTACKER (main bot) command.
        ".فور" => "for",
        ".replay" => "repeat", ".تکرار دشمن" => "repeat",
        ".تکرار" => "repeat", ".repeat" => "repeat",
        ".تنظیم دشمن همه" => "enemy", ".حذف دشمن همه" => "enemy",
        ".setenemy" => "enemy", ".تنظیم دشمن" => "enemy",
        ".unenemy" => "enemy", ".حذف دشمن" => "enemy",
        ".enemy system" => "enemy_system", ".enemy delay" => "enemy_system",
        ".enemy on" => "enemy_system", ".enemy off" => "enemy_system",
        ".سیستم دشمن" => "enemy_system",
        ".enemy" => "enemy", ".دشمن" => "enemy",
        ".text" => "text", ".اضافه متن" => "text",
        ".savesticker" => "media", ".سیو استیکر" => "media",
        ".savegif" => "media", ".سیو گیف" => "media",
        ".استیکرها" => "media", ".گیف‌ها" => "media",
        ".گیف ها" => "media",
        ".panel" => "panel", ".پنل" => "panel",
        ".system" => "system", ".سیستم" => "system",
    ];
    foreach ($map as $prefix => $key) {
        if (str_starts_with($t, $prefix)) return $key;
    }
    return null;
}

function hasCommandPermission($userId, $key)
{
    // Only the MAIN owner bypasses; added owners are checked against
    // their own permission rows, exactly like admins.
    if (isMainOwner((int)$userId)) return true;
    global $db;
    try {
        $stmt = $db->prepare("SELECT allowed FROM admin_permissions WHERE admin_id = ? AND perm_key = ? LIMIT 1");
        $stmt->execute([(int)$userId, $key]);
        $row = $stmt->fetch(PDO::FETCH_ASSOC);
        if (!$row) return true; // default open
        return (int)$row["allowed"] === 1;
    } catch (Exception $e) {
        return true;
    }
}

// Can $callerId change the permissions of $targetId?
// - Main owner: anyone except himself.
// - Added owner: only the admins THEY added (admins.added_by == them).
// - Admins: nobody.
function canEditPermissions($callerId, $targetId)
{
    $callerId = (int)$callerId;
    $targetId = (int)$targetId;
    if ($targetId <= 0 || $targetId === (int)OWNER_ID) return false;
    if (isMainOwner($callerId)) return true;
    if (!isOwner($callerId)) return false;
    global $db;
    try {
        $stmt = $db->prepare("SELECT added_by FROM admins WHERE user_id = ? LIMIT 1");
        $stmt->execute([$targetId]);
        $row = $stmt->fetch(PDO::FETCH_ASSOC);
        if (!$row) return false; // target is not a DB admin (e.g. an owner)
        return (int)($row["added_by"] ?? 0) === $callerId;
    } catch (Exception $e) {
        return false;
    }
}

// The permission-editing scope for the mini app, already filtered:
// - Main owner: all DB owners + all DB admins.
// - Added owner: only the admins they added (owners: none).
// - Admins: nothing.
// NOTE: hardcoded (static) admins are NOT listed — the bot's own
// .admins only shows DB-registered admins, and the mini app must
// agree with it instead of showing admins when none are registered.
function getPermissionScope($callerId)
{
    $callerId = (int)$callerId;
    $out = ["owners" => [], "admins" => []];
    if (!isOwner($callerId)) return $out;
    if (isMainOwner($callerId)) {
        foreach (getAllOwners() as $o) {
            $o["permissions"] = getAdminPermissions((int)$o["user_id"]);
            $out["owners"][] = $o;
        }
        foreach (getAdmins() as $a) {
            $a["permissions"] = getAdminPermissions((int)$a["user_id"]);
            $out["admins"][] = $a;
        }
        // Pending-by-username rows (Edit 13): shown with a pending
        // badge; their permission toggles appear after migration.
        foreach (getPendingUsers("owner") as $po) {
            $out["owners"][] = ["user_id" => 0, "username" => $po["username"], "first_name" => "", "pending" => true, "permissions" => getAdminPermissions(0)];
        }
        foreach (getPendingUsers("admin") as $pa) {
            $out["admins"][] = ["user_id" => 0, "username" => $pa["username"], "first_name" => "", "pending" => true, "permissions" => getAdminPermissions(0)];
        }
        return $out;
    }
    foreach (getAdmins() as $a) {
        if ((int)($a["added_by"] ?? 0) !== $callerId) continue;
        $a["permissions"] = getAdminPermissions((int)$a["user_id"]);
        $out["admins"][] = $a;
    }
    // An added owner sees only the pending admins THEY added.
    foreach (getPendingUsers("admin") as $pa) {
        if ((int)($pa["added_by"] ?? 0) !== $callerId) continue;
        $out["admins"][] = ["user_id" => 0, "username" => $pa["username"], "first_name" => "", "pending" => true, "permissions" => getAdminPermissions(0)];
    }
    return $out;
}

function setBotTokenEnabled($id, $enabled)
{
    global $db;
    $stmt = $db->prepare("UPDATE bot_tokens SET enabled = ? WHERE id = ?");
    return $stmt->execute([$enabled ? 1 : 0, (int)$id]);
}

// Edit 26 — move a relay token one step up (-1) or down (+1) in the
// Tokens list. The list order IS the send order: the top token sends
// first among the relays (getActiveSenders follows getBotTokens
// order). Swaps sort_order with the neighbour; returns false when
// there is no neighbour in that direction (already at the end).
function moveBotToken($id, $dir)
{
    global $db;
    $dir = (int)$dir;
    if ($dir !== -1 && $dir !== 1) {
        return false;
    }
    $rows = getAllBotTokens();
    $idx = null;
    foreach ($rows as $i => $r) {
        if ((int)($r["id"] ?? 0) === (int)$id) {
            $idx = $i;
            break;
        }
    }
    if ($idx === null) {
        return false;
    }
    $j = $idx + $dir;
    if ($j < 0 || $j >= count($rows)) {
        return false;
    }
    $a = $rows[$idx];
    $b = $rows[$j];
    $stmt = $db->prepare("UPDATE bot_tokens SET sort_order = ? WHERE id = ?");
    $stmt->execute([(int)($b["sort_order"] ?? 0), (int)$a["id"]]);
    $stmt->execute([(int)($a["sort_order"] ?? 0), (int)$b["id"]]);
    return true;
}

// Edit 26 — self attacker account: the mini app user's own Telegram
// identity (no phone/code — Telegram already authenticated him in
// the mini app). One row per user; activation is per-account.
// ---- Edit 33: self-maker routing ----
// The self-bot state lives in the MAIN db for Ali, and in a per-user
// db file (<db-dir>/selfbot_<uid>.db) for each subscriber the main
// owner allowed. api.php sets $selfDb (and $selfUid) right after auth;
// every self* helper below reads $selfDb when it is set and falls
// back to the main $db (so the e2e tests, which call them directly,
// keep working). A subscriber's API creds come ONLY from their own
// self_login row — never from Ali's Railway env vars.
function selfUserDbPath($uid)
{
    $dir = dirname(getenv("DB_PATH") ?: (__DIR__ . "/attack.db"));
    return $dir . "/selfbot_" . (int)$uid . ".db";
}
function ensureSelfbotSchema($pdo)
{
    $pdo->exec("CREATE TABLE IF NOT EXISTS self_accounts(user_id INTEGER PRIMARY KEY, first_name TEXT, username TEXT, activated_at INTEGER, session_string TEXT DEFAULT '')");
    $pdo->exec("CREATE TABLE IF NOT EXISTS self_login(id INTEGER PRIMARY KEY, phone TEXT DEFAULT '', phone_code_hash TEXT DEFAULT '', code TEXT DEFAULT '', password TEXT DEFAULT '', state TEXT DEFAULT 'idle', error TEXT DEFAULT '', updated_at INTEGER DEFAULT 0, api_id TEXT DEFAULT '', api_hash TEXT DEFAULT '', session_string TEXT DEFAULT '')");
    $pdo->exec("CREATE TABLE IF NOT EXISTS selfbot_status(id INTEGER PRIMARY KEY, last_beat INTEGER)");
    $pdo->exec("CREATE TABLE IF NOT EXISTS selfbot_state(key TEXT PRIMARY KEY, value TEXT)");
    $pdo->exec("CREATE TABLE IF NOT EXISTS selfbot_recent(chat_id INTEGER, msg_id INTEGER, sender_id INTEGER, sender_name TEXT, sender_username TEXT, date INTEGER, text TEXT, media_type TEXT, media_path TEXT, is_ttl INTEGER DEFAULT 0, PRIMARY KEY (chat_id, msg_id))");
    $pdo->exec("CREATE TABLE IF NOT EXISTS selfbot_enemies(user_id INTEGER PRIMARY KEY, username TEXT, first_name TEXT, added_at INTEGER)");
    $pdo->exec("CREATE TABLE IF NOT EXISTS selfbot_managers(user_id INTEGER PRIMARY KEY, username TEXT, first_name TEXT, added_at INTEGER)");
    // Edit 42 — helper panel state + action queue (shared contract
    // with selfbot/main.py; identical DDL in setup_database.php,
    // selfBackupTableDDL() and the Python ensure_selfbot_schema).
    // Lives in the SELF's own db: main db for Ali, selfbot_<uid>.db
    // for a subscriber (PHP reaches it via selfDbFor($uid)).
    $pdo->exec("CREATE TABLE IF NOT EXISTS helper_panel_state(user_id INTEGER PRIMARY KEY, panel_chat_id INTEGER DEFAULT 0, panel_message_id INTEGER DEFAULT 0, inline_message_id TEXT DEFAULT '', page TEXT DEFAULT 'menu', spam_mode TEXT DEFAULT '', spam_text_kind TEXT DEFAULT '', spam_text TEXT DEFAULT '', spam_media_path TEXT DEFAULT '', spam_count INTEGER DEFAULT 0, awaiting TEXT DEFAULT '', spam_running INTEGER DEFAULT 0, spam_job_id INTEGER DEFAULT 0, updated_at INTEGER DEFAULT 0, panel_photo_file_id TEXT DEFAULT '', panel_photo_pending INTEGER DEFAULT 0, panel_kind TEXT DEFAULT 'text')");
    // Edit 44 — inline_message_id migration for dbs created before
    // Edit 44 (CREATE TABLE IF NOT EXISTS is a no-op on them, same
    // try/catch pattern as setup_database.php and the Python side).
    try {
        $pdo->exec("ALTER TABLE helper_panel_state ADD COLUMN inline_message_id TEXT DEFAULT ''");
    } catch (Exception $e) {
    }
    // Edit 46 — the photo panel columns, same migration pattern.
    foreach (["panel_photo_file_id TEXT DEFAULT ''", "panel_photo_pending INTEGER DEFAULT 0", "panel_kind TEXT DEFAULT 'text'"] as $col46) {
        try {
            $pdo->exec("ALTER TABLE helper_panel_state ADD COLUMN " . $col46);
        } catch (Exception $e) {
        }
    }
    $pdo->exec("CREATE TABLE IF NOT EXISTS helper_actions(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, action TEXT NOT NULL, payload TEXT DEFAULT '{}', status TEXT DEFAULT 'pending', created_at INTEGER DEFAULT 0)");
    // Edit 56 — گوگل درایو was REMOVED (menu/guide/api/OAuth route
    // gone: Google blocks OAuth in Telegram's embedded webview).
    // The gdrive_tokens table DDL stays only so existing DBs /
    // backups keep their shape — nothing reads or writes it.
    $pdo->exec("CREATE TABLE IF NOT EXISTS gdrive_tokens(user_id INTEGER PRIMARY KEY, refresh_token TEXT DEFAULT '', email TEXT DEFAULT '', folder_id TEXT DEFAULT '', updated_at INTEGER DEFAULT 0)");
    
// Edit 53 — ورود با سشن: the pasted Telethon session string
    // waits in self_login.session_string until the Python process
    // consumes state='session_requested' (it clears the column).
    // CREATE TABLE IF NOT EXISTS never adds it to a pre-Edit-53
    // db, so migrate try/catch like the columns above. The CREATE
    // above is byte-identical in setup_database.php and
    // selfBackupTableDDL().
    try {
        $pdo->exec("ALTER TABLE self_login ADD COLUMN session_string TEXT DEFAULT ''");
    } catch (Exception $e) {
    }
}
// Edit 83 — «پاکسازی اطلاعات اکانت‌ها» (main owner only):
// wipe sessions + login state of ALL accounts (owner + subs)
// for a clean re-login. Subscriptions (selfbot_accounts),
// helpers (self_helper) and API creds are KEPT. login_seq
// jumps +1000 so a peer bundle can never resurrect a wiped
// session/state over the reset.
function resetAllAccountsLogin()
{
    $main = $GLOBALS["db"];
    $uids = [(int)OWNER_ID];
    try {
        foreach ($main->query("SELECT user_id FROM selfbot_accounts")->fetchAll(PDO::FETCH_COLUMN) as $u) {
            $uids[] = (int)$u;
        }
    } catch (Exception $e) {
    }
    $done = 0;
    foreach (array_unique($uids) as $u) {
        try {
            $pdo = ($u === (int)OWNER_ID) ? $main
                : new PDO("sqlite:" . selfUserDbPath($u));
            $pdo->setAttribute(PDO::ATTR_ERRMODE, PDO::ERRMODE_EXCEPTION);
            ensureSelfbotSchema($pdo);
            try { $pdo->exec("ALTER TABLE self_login ADD COLUMN login_seq INTEGER DEFAULT 0"); } catch (Exception $e) {}
            $pdo->exec("DELETE FROM self_accounts");
            $pdo->prepare("INSERT OR IGNORE INTO self_login (id, state, updated_at) VALUES (1, 'idle', ?)")->execute([time()]);
            $pdo->prepare("UPDATE self_login SET phone='', phone_code_hash='', code='', password='', session_string='', state='idle', error='', login_seq=COALESCE(login_seq,0)+1000, updated_at=? WHERE id=1")->execute([time()]);
            try { $pdo->exec("UPDATE selfbot_status SET connected=0"); } catch (Exception $e) {}
            $done++;
        } catch (Exception $e) {
        }
    }
    return $done;
}
function selfDbFor($uid)
{
    global $db;
    if ((int)$uid === (int)OWNER_ID) {
        return $db;
    }
    $row = selfAccountRow((int)$uid);
    if (!$row || ($row["status"] ?? "") !== "active"
        || !selfSubscriptionLive($row)) {
        return null;
    }
    try {
        $pdo = new PDO("sqlite:" . selfUserDbPath($uid));
        $pdo->setAttribute(PDO::ATTR_ERRMODE, PDO::ERRMODE_EXCEPTION);
        ensureSelfbotSchema($pdo);
        return $pdo;
    } catch (Exception $e) {
        return null;
    }
}
function selfAccountRow($uid)
{
    global $db;
    try {
        $stmt = $db->prepare("SELECT * FROM selfbot_accounts WHERE user_id = ?");
        $stmt->execute([(int)$uid]);
        $row = $stmt->fetch(PDO::FETCH_ASSOC);
        return $row ?: null;
    } catch (Exception $e) {
        return null;
    }
}
function selfSubscriptionLive($row)
{
    // Edit 52 fix — an "active" row past expires_at is NOT
    // active (same rule as the Python helper gate).
    $expires = (int)($row["expires_at"] ?? 0);
    return $expires === 0 || $expires > time();
}
function selfAccountIsActive($uid)
{
    if ((int)$uid === (int)OWNER_ID) {
        return true;
    }
    $row = selfAccountRow($uid);
    return $row && ($row["status"] ?? "") === "active"
        && selfSubscriptionLive($row);
}
function selfDb()
{
    global $selfDb, $db, $selfUid;
    if ($selfDb) return $selfDb;
    // Edit 52 fix — an expired/unknown subscriber must never
    // fall back to the MAIN db (Ali's state): an isolated empty
    // db makes every self* read empty and every write harmless
    // until the API gate refuses the request.
    if (!empty($selfUid) && (int)$selfUid !== (int)OWNER_ID) {
        static $isolated = null;
        if ($isolated === null) {
            $isolated = new PDO("sqlite::memory:");
            $isolated->setAttribute(PDO::ATTR_ERRMODE, PDO::ERRMODE_EXCEPTION);
            ensureSelfbotSchema($isolated);
        }
        return $isolated;
    }
    return $db;
}

function selfIsActive($uid)
{
    $db = selfDb();
    try {
        $stmt = $db->prepare("SELECT user_id FROM self_accounts WHERE user_id = ?");
        $stmt->execute([(int)$uid]);
        if ($stmt->fetchColumn() === false) {
            return false; // no session — never logged in, or logged out
        }
        // Edit 37 — the session row alone is NOT proof the self is
        // live: after a logout the process keeps heartbeating, so
        // the mini app used to show a logged-out self as active.
        // The process heartbeats connected=1 only while its client
        // is actually logged in (see selfbot/main.py heartbeat()).
        $row = $db->query("SELECT last_beat FROM selfbot_status WHERE id = 1")->fetch(PDO::FETCH_ASSOC);
        if (!$row) {
            return true; // the process never heartbeated yet — trust the session row
        }
        $connected = 1;
        try {
            $c = $db->query("SELECT connected FROM selfbot_status WHERE id = 1")->fetchColumn();
            $connected = ($c === false || $c === null) ? 1 : (int)$c;
        } catch (Exception $e) {
            // Old DB without the column (before the first post-deploy
            // heartbeat adds it): fall back to the beat alone.
            $connected = 1;
        }
        return $connected === 1 && (time() - (int)$row["last_beat"]) < 120;
    } catch (Exception $e) {
        return false;
    }
}
function selfLogout($uid)
{
    $db = selfDb();
    try {
        $stmt = $db->prepare("DELETE FROM self_accounts WHERE user_id = ?");
        $stmt->execute([(int)$uid]);
    } catch (Exception $e) {
        return false;
    }
    // Signal the Telethon process (it polls self_login): log out the
    // user client and forget the session on its side too.
    selfLoginSet("logged_out", ["code" => "", "password" => "",
        "session_string" => ""]);
    return true;
}

// Edit 27 — self attacker login (mini app -> Telethon in this container).
// The PHP side only writes the login row; the Python process reads it,
// talks to Telegram, and reports the state back. States: idle,
// code_requested, code_sent, verifying, needs_password,
// verifying_password, session_requested (Edit 53, ورود با سشن),
// active, failed, logged_out.
function normalizePhone($raw, $prefix = "+98")
{
    $n = preg_replace("/[\s\-()]/", "", (string)$raw);
    if ($n === "") {
        return "";
    }
    $p = ltrim($prefix, "+");
    // Edit 69: 00<country>... international form (e.g. 00244...)
    if (strpos($n, "00") === 0) $n = "+" . substr($n, 2);
    if (strpos($n, "+") === 0) {
        $digits = substr($n, 1);
    } elseif (strpos($n, "0") === 0) {
        $digits = $p . substr($n, 1);
    } elseif (strpos($n, $p) === 0) {
        $digits = $n;
    } else {
        $digits = $p . $n;
    }
    if (!ctype_digit($digits) || strlen($digits) < 7 || strlen($digits) > 15) {
        return "";
    }
    return "+" . $digits;
}
function selfLoginRow()
{
    $db = selfDb();
    try {
        $stmt = $db->query("SELECT * FROM self_login WHERE id = 1");
        $row = $stmt->fetch(PDO::FETCH_ASSOC);
        return $row ?: ["state" => "idle", "phone" => "", "error" => ""];
    } catch (Exception $e) {
        return ["state" => "idle", "phone" => "", "error" => ""];
    }
}
function selfLoginStatus($uid = null)
{
    // Edit 51 — reconcile the stored login state with reality
    // before the mini app sees it:
    //  - a stale 'active' whose session/process is not actually
    //    live reports as 'idle' (the poller used to treat it as a
    //    fresh login and flash «درحال ورود به اکانت» when the user
    //    merely tapped the phone box);
    //  - an in-progress request unanswered for 10 minutes (child
    //    never came up) expires to 'failed' instead of sticking in
    //    «در حال راه‌اندازی» forever. The session itself is never
    //    touched here — a kept session may still reconnect.
    $uid = $uid === null ? (int)($GLOBALS["selfUid"] ?? OWNER_ID) : (int)$uid;
    $row = selfLoginRow();
    $state = (string)($row["state"] ?? "idle");
    $age = time() - (int)($row["updated_at"] ?? 0);
    if ($state === "active" && !selfIsActive($uid)) {
        // Edit 53 — a JUST-finished login: Python saved the
        // session and set 'active', but its heartbeat only flips
        // connected=1 on the next beat (up to 30s later), so
        // selfIsActive() still says no. Reporting 'idle' here was
        // half of Ali's login bug: the mini-app poller ignored
        // 'idle', the confirm button came back, and a second tap
        // got «اول کد رو درخواست کن» even though he WAS logged
        // in. A fresh 'active' WITH a saved session row is still
        // finishing — report 'verifying' so the poller keeps its
        // loading screen until the beat lands. A stale 'active'
        // (no session row, or old) still reports 'idle' (Edit 51).
        $hasSession = false;
        try {
            $stmt = selfDb()->prepare(
                "SELECT user_id FROM self_accounts WHERE user_id = ?");
            $stmt->execute([(int)$uid]);
            $hasSession = $stmt->fetchColumn() !== false;
        } catch (Exception $e) {
        }
        if ($hasSession && $age < 180) {
            return ["state" => "verifying",
                    "phone" => (string)($row["phone"] ?? ""),
                    "error" => "",
                    "process_up" => selfbotProcessUp()];
        }
        return ["state" => "idle", "phone" => "", "error" => "",
                "process_up" => selfbotProcessUp()];
    }
    if (in_array($state, ["code_requested", "code_sent", "verifying",
                          "needs_password", "verifying_password",
                          "session_requested"], true)
        && $age > 600) {
        $err = "سلف‌بات بالا نیومد — دوباره تلاش کن.";
        selfLoginSet("failed", ["error" => $err, "code" => "",
            "password" => "", "session_string" => ""]);
        return ["state" => "failed", "phone" => "", "error" => $err,
                "process_up" => selfbotProcessUp()];
    }
    return ["state" => $state, "phone" => (string)($row["phone"] ?? ""),
            "error" => (string)($row["error"] ?? ""),
            "process_up" => selfbotProcessUp()];
}
function selfLoginSet($state, $fields = [])
{
    // Two steps, not an UPSERT: the INSERT of an UPSERT only sets the
    // columns in its own VALUES list, so on a FRESH row every field
    // (e.g. the phone) was silently dropped and the login failed with
    // "invalid number". Ensure the row, then UPDATE it.
    $db = selfDb();
    try {
        $db->prepare("INSERT OR IGNORE INTO self_login (id, state, updated_at) VALUES (1, 'idle', ?)")->execute([time()]);
        $cols = ["state = ?"];
        $vals = [(string)$state];
        foreach ($fields as $k => $v) {
            $cols[] = $k . " = ?";
            $vals[] = (string)$v;
        }
        try { $db->exec("ALTER TABLE self_login ADD COLUMN login_seq INTEGER DEFAULT 0"); } catch (Exception $e) {}
        $cols[] = "login_seq = COALESCE(login_seq,0) + 1";
        $cols[] = "updated_at = ?";
        $vals[] = time();
        $db->prepare("UPDATE self_login SET " . implode(", ", $cols) . " WHERE id = 1")->execute($vals);
        return true;
    } catch (Exception $e) {
        return false;
    }
}
// Edit 28 — Telethon API creds: Railway env vars win; otherwise the
// values Ali entered in the mini app (masked inputs) in self_login.
// Edit 34 — shared pair: a subscriber who never entered their own
// pair uses ALI'S pair (Railway env vars, then Ali's stored row) as
// the default, so they only enter their phone number and get the
// code — the self fetches the api id/hash itself. Their own pair,
// if they entered one, still wins.
function aliStoredApiCreds()
{
    // Ali's own pair from the MAIN db's self_login row (not the
    // caller's per-user db).
    try {
        $db = $GLOBALS["db"] ?? null;
        if (!$db) return ["", ""];
        $row = $db->query("SELECT api_id, api_hash FROM self_login WHERE id = 1")->fetch(PDO::FETCH_ASSOC);
        return [(string)($row["api_id"] ?? ""), (string)($row["api_hash"] ?? "")];
    } catch (Exception $e) {
        return ["", ""];
    }
}
function selfbotApiCreds()
{
    $isSub = !empty($GLOBALS["selfUid"]) && (int)$GLOBALS["selfUid"] !== (int)OWNER_ID;
    if ($isSub) {
        $row = selfLoginRow();  // the subscriber's own db
        $ownId = (string)($row["api_id"] ?? "");
        $ownHash = (string)($row["api_hash"] ?? "");
        if ($ownId !== "" && $ownHash !== "") {
            return [$ownId, $ownHash];
        }
        // No own pair — fall back to Ali's shared pair.
        $envId = getenv("TELETHON_API_ID");
        $envHash = getenv("TELETHON_API_HASH");
        if ($envId !== false && $envId !== "" && $envHash !== false && $envHash !== "") {
            return [(string)$envId, (string)$envHash];
        }
        return aliStoredApiCreds();
    }
    $envId = getenv("TELETHON_API_ID");
    $envHash = getenv("TELETHON_API_HASH");
    if ($envId !== false && $envId !== "" && $envHash !== false && $envHash !== "") {
        return [(string)$envId, (string)$envHash];
    }
    $row = selfLoginRow();
    return [(string)($row["api_id"] ?? ""), (string)($row["api_hash"] ?? "")];
}
function selfbotConfigured()
{
    list($id, $hash) = selfbotApiCreds();
    return $id !== "" && $hash !== "";
}
function selfSaveApi($apiId, $apiHash)
{
    $apiId = trim((string)$apiId);
    $apiHash = trim((string)$apiHash);
    if (!ctype_digit($apiId) || strlen($apiId) < 4 || strlen($apiId) > 10) {
        return ["ok" => false, "error" => "API ID باید فقط عدد باشه."];
    }
    if (strlen($apiHash) !== 32 || !ctype_xdigit($apiHash)) {
        return ["ok" => false, "error" => "API Hash باید ۳۲ کاراکتر باشه."];
    }
    // Values are stored, never returned back to any client.
    selfLoginSet("idle", ["api_id" => $apiId, "api_hash" => $apiHash]);
    return ["ok" => true];
}
function selfbotProcessUp()
{
    // Edit 39 — the PROCESS check: a fresh heartbeat (< 120s)
    // means the child process is up, REGARDLESS of the connected
    // column. A logged-out/expired self keeps heartbeating with
    // connected=0 — that is exactly the state a fresh login must
    // be allowed in. Only a stale beat means "really down".
    $db = selfDb();
    try {
        $beat = (int)$db->query("SELECT last_beat FROM selfbot_status WHERE id = 1")->fetchColumn();
        return $beat > 0 && (time() - $beat) < 120;
    } catch (Exception $e) {
        return false;
    }
}
function selfbotAlive()
{
    // The process check (see selfbotProcessUp). The name stays so
    // older callers keep working.
    return selfbotProcessUp();
}
function selfSendCode($rawPhone, $prefix = "+98", $uid = null)
{
    $uid = $uid === null ? (int)($GLOBALS["selfUid"] ?? OWNER_ID) : (int)$uid;
    // Edit 39 — the session guard used to fire on the MERE
    // existence of a session row. After an EXPIRY the session is
    // deliberately KEPT, so an expired subscriber asking for a
    // fresh phone+code login was told "already logged in" and could
    // never get back in. Only a session that is actually LIVE
    // (session row + connected=1 + fresh beat) blocks a new login;
    // a successful login overwrites a kept session anyway.
    if (selfIsActive($uid)) {
        return ["ok" => false, "error" => "اکانت همین الان وارد شده — اول خروج از حساب رو بزن."];
    }
    if (!selfbotConfigured()) {
        return ["ok" => false, "error" => "سلف‌بات هنوز تنظیم نشده — API ID و API Hash رو وارد کن.", "need_api" => true];
    }
    $phone = normalizePhone($rawPhone, $prefix);
    if ($phone === "") {
        return ["ok" => false, "error" => "شماره درست نیست — با پیش‌شماره کامل واردش کن."];
    }
    // Edit 51 — a stale heartbeat used to REFUSE the login with
    // «در حال راه‌اندازیه — ۳۰ ثانیه دیگه» forever when the child
    // process was never started (the supervisor adopted a recycled
    // pid and spawned nothing). Now the request is QUEUED: the
    // supervisor (re)starts the child within ~30s and the child
    // consumes code_requested on startup. selfLoginStatus()
    // expires a request that stays unanswered for 10 minutes, so
    // nothing sticks forever either.
    $starting = !selfbotProcessUp();
    selfLoginSet("code_requested", ["phone" => $phone, "code" => "", "password" => "", "phone_code_hash" => "", "error" => "", "session_string" => ""]);
    return ["ok" => true, "phone" => $phone, "starting" => $starting];
}
function selfVerifyCode($code)
{
    $code = preg_replace("/\D/", "", (string)$code);
    if (strlen($code) !== 5) {
        return ["ok" => false, "error" => "کد باید ۵ رقم باشه."];
    }
    $row = selfLoginRow();
    $state = (string)($row["state"] ?? "");
    if ($state !== "code_sent") {
        // Edit 53 — idempotent confirm. Once a code was requested
        // and submitted, the state has already moved on
        // (verifying / needs_password / active): a second tap on
        // تایید کد must NOT answer «اول کد رو درخواست کن» — that
        // was Ali's bug (no loading showed, he tapped again, and
        // the self was already logged in). The login is already
        // in flight; the mini app just keeps polling its status.
        if (in_array($state, ["code_requested", "verifying",
                              "needs_password", "verifying_password",
                              "session_requested", "active"], true)) {
            return ["ok" => true, "state" => $state];
        }
        return ["ok" => false, "error" => "اول کد رو درخواست کن."];
    }
    selfLoginSet("verifying", ["code" => $code]);
    return ["ok" => true, "state" => "verifying"];
}
function selfVerifyPassword($password)
{
    if (trim((string)$password) === "") {
        return ["ok" => false, "error" => "رمز رو وارد کن."];
    }
    $row = selfLoginRow();
    $state = (string)($row["state"] ?? "");
    if ($state !== "needs_password") {
        // Edit 53 — same idempotent confirm as the code step:
        // already verifying / already in is not an error.
        if (in_array($state, ["verifying_password", "active"], true)) {
            return ["ok" => true, "state" => $state];
        }
        return ["ok" => false, "error" => "این مرحله لازم نیست."];
    }
    selfLoginSet("verifying_password", ["password" => (string)$password]);
    return ["ok" => true, "state" => "verifying_password"];
}
// Edit 53 — ورود با سشن: log in with a pasted Telethon
// StringSession instead of phone+code. The PHP side only
// validates the SHAPE and queues it in the login row; the Python
// process consumes state='session_requested', connects with it,
// sets 'active' (or 'failed' + error) and clears the column. The
// string is a full account credential: it is stored ONLY in this
// row and NEVER returned by any API response.
function selfSessionLogin($raw, $uid = null)
{
    $uid = $uid === null ? (int)($GLOBALS["selfUid"] ?? OWNER_ID) : (int)$uid;
    if (selfIsActive($uid)) {
        return ["ok" => false, "error" => "اکانت همین الان وارد شده — اول خروج از حساب رو بزن."];
    }
    // A paste may carry line breaks / spaces from wherever it was
    // copied; a StringSession itself never contains whitespace.
    $s = preg_replace("/\s+/", "", (string)$raw);
    $len = strlen($s);
    // Telethon StringSession: version char '1' + urlsafe-base64
    // (padding '=' allowed). Real ones are a few hundred chars;
    // 100..2000 rejects truncations and pasted junk alike.
    if ($len < 100 || $len > 2000 || $s[0] !== "1"
        || !preg_match('/^1[A-Za-z0-9_-]+={0,2}$/', $s)) {
        return ["ok" => false,
                "error" => "سشن درست نیست — سشن تلتون (StringSession) رو کامل پیست کن."];
    }
    selfLoginSet("session_requested", ["session_string" => $s,
        "error" => "", "code" => "", "password" => "",
        "phone_code_hash" => ""]);
    return ["ok" => true, "state" => "session_requested"];
}

// ---- Edit 33: self summary (the account-page neon boxes) + the
// self-maker accounts the main owner manages ----
function selfSummary($uid)
{
    $db = selfDb();
    $out = [
        "enemies" => ["count" => 0, "names" => []],
        "managers" => ["count" => 0, "names" => []],
        "timed" => ["count" => 0, "latest" => ""],
        "ping" => ["ms" => null, "at" => 0],
        "subscription" => ["type" => "unlimited", "days" => null, "expires_at" => null],
        // Edit 39 — the per-user helper ("" when none is set).
        "helper" => "",
    ];
    try {
        $rows = $db->query("SELECT first_name, username FROM selfbot_enemies ORDER BY added_at ASC")->fetchAll(PDO::FETCH_ASSOC);
        $out["enemies"]["count"] = count($rows);
        foreach ($rows as $r) {
            $out["enemies"]["names"][] = trim(($r["first_name"] ?? "") . (!empty($r["username"]) ? " (@" . $r["username"] . ")" : ""));
        }
    } catch (Exception $e) {
    }
    try {
        $rows = $db->query("SELECT first_name, username FROM selfbot_managers ORDER BY added_at ASC")->fetchAll(PDO::FETCH_ASSOC);
        $out["managers"]["count"] = count($rows);
        foreach ($rows as $r) {
            $out["managers"]["names"][] = trim(($r["first_name"] ?? "") . (!empty($r["username"]) ? " (@" . $r["username"] . ")" : ""));
        }
    } catch (Exception $e) {
    }
    try {
        $out["timed"]["count"] = (int)$db->query("SELECT COUNT(*) FROM selfbot_recent WHERE is_ttl = 1")->fetchColumn();
        $r = $db->query("SELECT sender_name, sender_username FROM selfbot_recent WHERE is_ttl = 1 ORDER BY date DESC LIMIT 1")->fetch(PDO::FETCH_ASSOC);
        if ($r) {
            $out["timed"]["latest"] = trim(($r["sender_name"] ?? "") . (!empty($r["sender_username"]) ? " (@" . $r["sender_username"] . ")" : ""));
        }
    } catch (Exception $e) {
    }
    try {
        $ms = $db->query("SELECT value FROM selfbot_state WHERE key = 'last_ping_ms'")->fetchColumn();
        $at = $db->query("SELECT value FROM selfbot_state WHERE key = 'last_ping_at'")->fetchColumn();
        $out["ping"]["ms"] = ($ms === false || $ms === null) ? null : (int)$ms;
        $out["ping"]["at"] = ($at === false || $at === null) ? 0 : (int)$at;
    } catch (Exception $e) {
    }
    if ((int)$uid !== (int)OWNER_ID) {
        $row = selfAccountRow($uid);
        if ($row) {
            $out["subscription"] = [
                "type" => "limited",
                "days" => (int)($row["duration_days"] ?? 0),
                "expires_at" => (int)($row["expires_at"] ?? 0),
            ];
        }
    }
    // Edit 39 — the per-user helper @username for this account.
    $helperRow = selfHelperRow($uid);
    if ($helperRow && ($helperRow["username"] ?? "") !== "") {
        $out["helper"] = "@" . $helperRow["username"];
    }
    return $out;
}
// Edit 41 — re-fetch the self account's CURRENT name/username
// from Telegram (getChat via the main bot) and write the fresh
// values into the selfbot_accounts row, so the mini-app refresh
// shows a rename instead of the initData name frozen at open
// time. A user the bot has never met keeps the stored row (and
// the initData name the client already has).
function selfRefreshProfile($uid)
{
    $row = selfAccountRow($uid);
    $first = (string)($row["first_name"] ?? "");
    $last = "";
    $username = (string)($row["username"] ?? "");
    $chat = bot("getChat", ["chat_id" => (int)$uid]);
    $res = is_array($chat) ? ($chat["result"] ?? null) : null;
    if (is_array($res)) {
        $first = (string)($res["first_name"] ?? $first);
        $last = (string)($res["last_name"] ?? "");
        $username = (string)($res["username"] ?? $username);
        try {
            global $db;
            $db->prepare("UPDATE selfbot_accounts SET first_name = ?, username = ? WHERE user_id = ?")->execute([$first, $username, (int)$uid]);
        } catch (Exception $e) {
        }
    }
    return ["id" => (int)$uid, "user_id" => (int)$uid, "first_name" => $first, "last_name" => $last, "username" => $username];
}
function selfPingRequest()
{
    $db = selfDb();
    try {
        $db->prepare("INSERT INTO selfbot_state (key, value) VALUES ('ping_requested_at', ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value")->execute([(string)time()]);
    } catch (Exception $e) {
    }
    $ms = null;
    $at = 0;
    try {
        $ms = $db->query("SELECT value FROM selfbot_state WHERE key = 'last_ping_ms'")->fetchColumn();
        $at = $db->query("SELECT value FROM selfbot_state WHERE key = 'last_ping_at'")->fetchColumn();
    } catch (Exception $e) {
    }
    return [
        "ms" => ($ms === false || $ms === null) ? null : (int)$ms,
        "at" => ($at === false || $at === null) ? 0 : (int)$at,
    ];
}
// Edit 37 — the control page (کنترل گزینه‌ها): the on/off
// options, stored in the self-bot's selfbot_state table. The
// Python process reads these flags live (the clock tick restores
// the name/bio when a flag it reads is off), so flipping one here
// takes effect within a minute. Edit 41 — two new toggles:
// video_link_on (command 21) and helper_on (summon the helper
// for پنل, or use the text panel instead).
function selfToggleKeys()
{
    return ["clock_on", "font_clock_on", "bio_clock_on", "font_bio_clock_on", "recent_on", "downloader_on", "video_link_on", "helper_on"];
}
function selfToggles()
{
    $db = selfDb();
    $out = [];
    foreach (selfToggleKeys() as $k) {
        // Edit 41 — the two new toggles default ON (the commands
        // work today; a missing row must not turn them off).
        $out[$k] = in_array($k, ["video_link_on", "helper_on"], true);
    }
    try {
        $rows = $db->query("SELECT key, value FROM selfbot_state")->fetchAll(PDO::FETCH_ASSOC);
        foreach ($rows as $r) {
            if (in_array($r["key"], selfToggleKeys(), true)) {
                $out[$r["key"]] = ((string)$r["value"] === "1");
            }
        }
    } catch (Exception $e) {
    }
    return $out;
}
function selfSetToggle($key, $on)
{
    if (!in_array($key, selfToggleKeys(), true)) {
        return false;
    }
    $db = selfDb();
    try {
        // Turning a clock on from the mini app only flips the flag:
        // the Python tick recomputes the base from the current name
        // (clock) or bio (bio clock), so drop any stale stored base
        // — otherwise a name the user changed by hand while the
        // clock was off would be overwritten by the old base.
        if ($on && $key === "clock_on") {
            $db->prepare("DELETE FROM selfbot_state WHERE key = 'clock_base_name'")->execute();
        }
        if ($on && $key === "bio_clock_on") {
            $db->prepare("DELETE FROM selfbot_state WHERE key IN ('bio_clock_base', 'bio_clock_last')")->execute();
        }
        // Edit 41 — the font and the clock are LINKED (same as the
        // Python command handlers): a font cannot be on without
        // its clock, and turning a clock off turns its font off
        // too — so the toggles can never show "font on, clock off".
        if ($key === "font_clock_on" && $on) {
            $db->prepare("DELETE FROM selfbot_state WHERE key = 'clock_base_name'")->execute();
            $db->prepare("INSERT INTO selfbot_state (key, value) VALUES ('clock_on', '1') ON CONFLICT(key) DO UPDATE SET value = '1'")->execute();
        }
        if ($key === "clock_on" && !$on) {
            $db->prepare("INSERT INTO selfbot_state (key, value) VALUES ('font_clock_on', '0') ON CONFLICT(key) DO UPDATE SET value = '0'")->execute();
        }
        if ($key === "font_bio_clock_on" && $on) {
            $db->prepare("DELETE FROM selfbot_state WHERE key IN ('bio_clock_base', 'bio_clock_last')")->execute();
            $db->prepare("INSERT INTO selfbot_state (key, value) VALUES ('bio_clock_on', '1') ON CONFLICT(key) DO UPDATE SET value = '1'")->execute();
        }
        if ($key === "bio_clock_on" && !$on) {
            $db->prepare("INSERT INTO selfbot_state (key, value) VALUES ('font_bio_clock_on', '0') ON CONFLICT(key) DO UPDATE SET value = '0'")->execute();
        }
        $db->prepare("INSERT INTO selfbot_state (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value")->execute([$key, $on ? "1" : "0"]);
        return true;
    } catch (Exception $e) {
        return false;
    }
}
function selfReset()
{
    // Edit 37 — "ریست سلف": delete everything that belongs to the
    // user WITHOUT logging out. Edit 52 fix: ALL Edit 52 state
    // resets too (presence, chat format, panel options, pv
    // lists, counter, last-seen watch, word filter, font sets,
    // cleanup scan, game state, stale panel results), not just
    // the old 8 toggles. The session (self_accounts) and the
    // subscription (selfbot_accounts) are NOT touched. The
    // stored clock/bio bases are KEPT on purpose: the Python
    // tick needs them to restore the name and bio within a
    // minute of the flags going off. Uptime and the shared dl/
    // ledger (main db) also stay. وضعیت سلف returns to its
    // default ON so the user can always recover.
    $db = selfDb();
    try {
        $db->exec("DELETE FROM selfbot_enemies");
    } catch (Exception $e) {
    }
    try {
        $db->exec("DELETE FROM selfbot_managers");
    } catch (Exception $e) {
    }
    try {
        $paths = $db->query("SELECT media_path FROM selfbot_recent WHERE media_path != ''")->fetchAll(PDO::FETCH_COLUMN);
        foreach ($paths as $p) {
            if (is_string($p) && $p !== "") {
                @unlink($p);
            }
        }
        $db->exec("DELETE FROM selfbot_recent");
    } catch (Exception $e) {
    }
    try {
        // Edit 54 — ریست سلف KEEPS the Google Drive connection
        // (like the session/helper; حذف کامل اطلاعات wipes it)
        // and the presence privacy snapshot (wiping it before
        // presence_apply restores would lose Ali's exceptions).
        // spam_method/lastseen_dest/pv expiry/panel cache are
        // swept back to defaults by not being kept.
        $keep = ["clock_base_name", "bio_clock_base",
            "bio_clock_last", "self_uptime_since", "dl_ledger",
            "presence_privacy_backup", "presence_original_base",
            "presence_exceptions"];
        $keys = $db->query("SELECT key FROM selfbot_state")
            ->fetchAll(PDO::FETCH_COLUMN);
        $del = $db->prepare("DELETE FROM selfbot_state WHERE key = ?");
        foreach ($keys as $k) {
            if (!in_array($k, $keep, true)) $del->execute([$k]);
        }
        $set = $db->prepare("INSERT INTO selfbot_state (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value");
        foreach (selfToggleKeys() as $k) {
            $set->execute([$k, "0"]);
        }
        foreach (["pv_lock_on", "pv_block_on", "panel_opt_specs",
            "panel_opt_currency", "panel_opt_bio",
            "presence_online", "presence_offline",
            "presence_typing", "presence_video", "presence_game",
            "msg_bold", "msg_copy", "msg_strike",
            "recent_group_on", "recent_channel_on",
            "counter_on"] as $k) {
            $set->execute([$k, "0"]);
        }
        // Edit 53 — ادیت پیام defaults ON; currency selection
        // and presence privacy backup/allowed are wiped by the
        // state sweep above (not in $keep).
        $set->execute(["msg_edit", "1"]);
        $set->execute(["self_enabled", "1"]);
    } catch (Exception $e) {
    }
    try {
        // Panel back to a clean menu; no stale awaiting/spam.
        $db->exec("UPDATE helper_panel_state SET page = 'menu', awaiting = '', spam_running = 0, spam_job_id = 0, spam_text = '', spam_media_path = '', spam_count = 0");
        // Cancel queued work from before the reset, then tell
        // the live self to re-apply clocks/presence/status.
        $db->exec("DELETE FROM helper_actions WHERE status = 'pending'");
    } catch (Exception $e) {
    }
    selfQueueHelperAction("self_status", []);
    selfQueueHelperAction("clock_apply", []);
    selfQueueHelperAction("presence_apply", []);
    return true;
}
// Edit 52 — کنترل تنظیمات mirrors the helper options EXACTLY:
// every toggle the panel has, same state keys, so mini app and
// panel stay in sync both ways (both read/write selfbot_state).
function selfOptionKeys()
{
    return array_merge(selfToggleKeys(), [
        "self_enabled", "pv_lock", "pv_block",
        "panel_specs", "panel_currency", "panel_bio",
        "presence_online", "presence_offline", "presence_typing",
        "presence_video", "presence_game",
        "msg_bold", "msg_copy", "msg_strike", "msg_edit",
        "recent_group_on", "recent_channel_on",
        "cur_usd", "cur_eur", "cur_usdt", "cur_coin",
    ]);
}
// Edit 56 — رنگ پنل contract: selfbot_state key `panel_color`,
// values blue|yellow|purple|red|white, default purple
// (Edit 111: Yalda theme removed; a stored "yalda" reads back
// as purple, an explicit other pick is kept). The
// mini-app writes it via self_option_set (key panel_color) and
// queues mini_panel_color {color}; the self/helper compose the
// photo panel in that color.
function panelColorValue($v)
{
    $v = strtolower(trim((string)$v));
    return in_array($v, ["blue", "yellow", "christmas", "purple", "red", "white"], true)
        ? $v : "purple";
}
function selfStateMap()
{
    $out = [];
    try {
        $rows = selfDb()->query("SELECT key, value FROM selfbot_state")->fetchAll(PDO::FETCH_ASSOC);
        foreach ($rows as $r) {
            $out[$r["key"]] = (string)$r["value"];
        }
    } catch (Exception $e) {
    }
    return $out;
}
function selfOptionsGet()
{
    $state = selfStateMap();
    $toggles = selfToggles();
    $defaults = [
        "self_enabled" => true, "pv_lock" => false, "pv_block" => false,
        "panel_specs" => false, "panel_currency" => false,
        "panel_bio" => false,
        "presence_online" => false, "presence_offline" => false,
        "presence_typing" => false, "presence_video" => false,
        "presence_game" => false,
        "msg_bold" => false, "msg_copy" => false, "msg_strike" => false,
        "msg_edit" => true,
        "recent_group_on" => false, "recent_channel_on" => false,
    ];
    // State-key aliases the Python side uses.
    $aliases = [
        "pv_lock" => "pv_lock_on", "pv_block" => "pv_block_on",
        "panel_specs" => "panel_opt_specs",
        "panel_currency" => "panel_opt_currency",
        "panel_bio" => "panel_opt_bio",
    ];
    foreach ($defaults as $k => $def) {
        $sk = $aliases[$k] ?? $k;
        $toggles[$k] = isset($state[$sk]) ? ($state[$sk] === "1") : $def;
    }
    $countList = function ($key) use ($state) {
        $raw = $state[$key] ?? "";
        if ($raw === "") return 0;
        $data = json_decode($raw, true);
        return is_array($data) ? count($data) : 0;
    };
    // Edit 52 fix — the API speaks CHIP numbers (1..10); state
    // stores 0-based font indices. Display used to return the
    // raw indices, shifting every selected chip by one (font 0
    // and chip 10 never showed selected).
    $fonts = function ($key) use ($state) {
        $raw = trim($state[$key] ?? "");
        if ($raw === "") return [];
        $out = [];
        foreach (explode(",", $raw) as $v) {
            $idx = (int)trim($v);
            if ($idx >= 0 && $idx <= 9) $out[] = $idx + 1;
        }
        sort($out);
        return $out;
    };
    $lastseen = json_decode($state["lastseen_watch"] ?? "", true);
    if (!is_array($lastseen) || empty($lastseen["user_id"])) {
        $lastseen = ["on" => false, "username" => "", "name" => ""];
    } else {
        $lastseen = ["on" => true,
            "username" => (string)($lastseen["username"] ?? ""),
            "name" => (string)($lastseen["name"] ?? "")];
    }
    $counter = json_decode($state["counter_state"] ?? "", true);
    $counterOn = (($state["counter_on"] ?? "0") === "1");
    $words = json_decode($state["word_filter"] ?? "", true);
    // Edit 53 — قیمت ارز selection for the photo panel cards.
    $currencies = array_values(array_filter(
        explode(",", trim($state["panel_currencies"] ?? "")),
        function ($v) {
            return in_array($v, ["usd", "eur", "usdt", "coin"], true);
        }));
    foreach (["usd", "eur", "usdt", "coin"] as $cur) {
        $toggles["cur_" . $cur] = in_array($cur, $currencies, true);
    }
    $toggles["panel_currency"] = !empty($currencies);
    return [
        "toggles" => $toggles,
        "counts" => [
            "pv_muted" => $countList("pv_muted"),
            "pv_banned" => $countList("pv_banned"),
        ],
        "fonts" => [
            "clock" => $fonts("clock_fonts"),
            "bio" => $fonts("bio_clock_fonts"),
        ],
        "lastseen" => $lastseen,
        "counter" => [
            "on" => $counterOn,
            "count" => $counterOn && is_array($counter)
                ? (int)($counter["count"] ?? 0) : 0,
            "chat_id" => $counterOn && is_array($counter)
                ? (int)($counter["chat_id"] ?? 0) : 0,
        ],
        "currencies" => $currencies,
        "panel_color" => panelColorValue($state["panel_color"] ?? ""),
        "word_filter" => is_array($words)
            ? array_values(array_filter(array_map("strval", $words))) : [],
    ];
}
function selfOptionSet($key, $on)
{
    // Edit 52 — font picker chips: font_clock_1..10 / font_bio_1..10
    // toggle one font in the selected set (0-based in state).
    if (preg_match('/^font_(clock|bio)_(\d{1,2})$/', $key, $m)) {
        $idx = (int)$m[2] - 1;
        if ($idx < 0 || $idx > 9) return false;
        $stateKey = $m[1] === "bio" ? "bio_clock_fonts" : "clock_fonts";
        $state = selfStateMap();
        $sel = [];
        foreach (explode(",", trim($state[$stateKey] ?? "")) as $v) {
            if (trim($v) === "") continue;
            $idx2 = (int)trim($v);
            if ($idx2 >= 0 && $idx2 <= 9 && !in_array($idx2, $sel, true)) {
                $sel[] = $idx2;
            }
        }
        if ($on && !in_array($idx, $sel, true)) $sel[] = $idx;
        if (!$on) $sel = array_values(array_diff($sel, [$idx]));
        sort($sel);
        try {
            selfDb()->prepare("INSERT INTO selfbot_state (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value")
                ->execute([$stateKey, implode(",", $sel)]);
        } catch (Exception $e) {
            return false;
        }
        selfQueueHelperAction("clock_apply", []);
        return true;
    }
    if (in_array($key, selfToggleKeys(), true)) {
        if (!selfSetToggle($key, $on)) return false;
        // Clock/font flips apply at once (same as the panel).
        if (in_array($key, ["clock_on", "font_clock_on", "bio_clock_on", "font_bio_clock_on"], true)) {
            selfQueueHelperAction("clock_apply", []);
        }
        return true;
    }
    $aliases = [
        "pv_lock" => "pv_lock_on", "pv_block" => "pv_block_on",
        "panel_specs" => "panel_opt_specs",
        "panel_currency" => "panel_opt_currency",
        "panel_bio" => "panel_opt_bio",
    ];
    // Edit 53 — currency picker chips (cur_usd/eur/usdt/coin)
    // edit the panel_currencies list; panel_opt_currency mirrors
    // "any selected" for the helper panel.
    if (preg_match('/^cur_(usd|eur|usdt|coin)$/', $key, $m)) {
        $state = selfStateMap();
        $sel = array_values(array_filter(
            explode(",", trim($state["panel_currencies"] ?? "")),
            function ($v) {
                return in_array(
                    $v, ["usd", "eur", "usdt", "coin"], true);
            }));
        if ($on && !in_array($m[1], $sel, true)) $sel[] = $m[1];
        if (!$on) $sel = array_values(array_diff($sel, [$m[1]]));
        $order = ["usd", "eur", "usdt", "coin"];
        $sel = array_values(array_filter($order, function ($v) use ($sel) {
            return in_array($v, $sel, true);
        }));
        try {
            $db = selfDb();
            $stmt = $db->prepare("INSERT INTO selfbot_state (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value");
            $stmt->execute(["panel_currencies", implode(",", $sel)]);
            $stmt->execute(["panel_opt_currency",
                !empty($sel) ? "1" : "0"]);
        } catch (Exception $e) {
            return false;
        }
        return true;
    }
    $plain = ["self_enabled", "presence_online", "presence_offline",
        "presence_typing", "presence_video", "presence_game",
        "msg_bold", "msg_copy", "msg_strike", "msg_edit",
        "recent_group_on", "recent_channel_on"];
    if (!isset($aliases[$key]) && !in_array($key, $plain, true)) {
        return false;
    }
    $db = selfDb();
    $set = function ($k, $v) use ($db) {
        $db->prepare("INSERT INTO selfbot_state (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value")
            ->execute([$k, $v ? "1" : "0"]);
    };
    try {
        if ($on && $key === "presence_online") $set("presence_offline", false);
        if ($on && $key === "presence_offline") $set("presence_online", false);
        if ($on && in_array($key, ["presence_typing", "presence_video", "presence_game"], true)) {
            foreach (["presence_typing", "presence_video", "presence_game"] as $o) {
                if ($o !== $key) $set($o, false);
            }
        }
        $set($aliases[$key] ?? $key, $on);
    } catch (Exception $e) {
        return false;
    }
    if (strpos($key, "presence_") === 0) {
        selfQueueHelperAction("presence_apply", []);
    }
    if ($key === "self_enabled") {
        selfQueueHelperAction("self_status", []);
    }
    return true;
}
function selfQueueHelperAction($action, $payload)
{
    global $uid, $selfUid;
    $uid = (int)($uid ?? $selfUid ?? OWNER_ID);
    try {
        selfDb()->prepare("INSERT INTO helper_actions (user_id, action, payload, status, created_at) VALUES (?, ?, ?, 'pending', ?)")
            ->execute([(int)$uid, $action, json_encode($payload ?: new stdClass()), time()]);
        return true;
    } catch (Exception $e) {
        return false;
    }
}
// Edit 52 — mini-app action buttons queue a mini_* helper
// action for the self; the result (text + structured data) is
// read back from state (panel_result_<action>). Edit 52 fix:
// every tap carries a fresh NONCE and the poll only accepts a
// result with the same nonce — a previous action's stale
// result can never surface, and پروکسی/پاکسازی چنل/نرخ ارز/
// پاکسازی فضای ذخیره run through the result path like the rest
// (they used to edit only the helper panel, so the mini app
// showed an empty «✅ انجام شد»).
function selfPanelAction($panelAction, $payload)
{
    $map = [
        "currency" => "mini_currency",
        "proxy" => "mini_proxy",
        "storage_wipe" => "mini_storage_wipe",
        "cleanup_scan" => "mini_cleanup_scan",
        "cleanup_run" => "mini_cleanup_run",
        "counter" => "mini_counter",
        "lastseen" => "mini_lastseen",
        "word_filter" => "mini_word_filter",
        "game_ttt" => "mini_game_ttt",
        "game_dice" => "mini_game_dice",
        "reset_all" => "reset_all",
        "ping" => "mini_ping",
        "specs" => "mini_specs",
        "id" => "mini_id",
        "install" => "mini_install",
        "enemy_list" => "mini_enemy_list",
        "manager_list" => "mini_manager_list",
        "update" => "mini_update",
        "panel" => "mini_panel",
        "group_commands" => "mini_group_commands",
        "pv_clear_muted" => "mini_pv_clear_muted",
        "pv_clear_banned" => "mini_pv_clear_banned",
        "spam" => "mini_spam",
        "delete" => "mini_delete",
        "download" => "mini_download",
        "fun" => "mini_fun",
        "autoclicker" => "mini_autoclicker",
    ];
    if (!isset($map[$panelAction])) return false;
    // Edit 57 — global kill-switch.
    $feat57 = ["currency" => "currency", "proxy" => "proxy",
        "cleanup_scan" => "cleanup", "cleanup_run" => "cleanup",
        "counter" => "counter", "lastseen" => "lastseen",
        "word_filter" => "group_guards", "game_ttt" => "games",
        "game_dice" => "games", "ping" => "ping",
        "specs" => "specs", "id" => "id", "install" => "install",
        "enemy_list" => "enemy", "manager_list" => "manager",
        "update" => "update", "group_commands" => "group",
        "pv_clear_muted" => "pv", "pv_clear_banned" => "pv",
        "spam" => "spam", "delete" => "delete",
        "download" => "download", "fun" => "fun",
        "autoclicker" => "autoclicker"][$panelAction] ?? null;
    if ($feat57 && !globalFeatureEnabled($feat57)) return false;
    $payload = is_array($payload) ? $payload : [];
    try {
        $nonce = bin2hex(random_bytes(8));
    } catch (Exception $e) {
        $nonce = dechex(time()) . dechex(mt_rand(0, 0xffffff));
    }
    $payload["_nonce"] = $nonce;
    if (!selfQueueHelperAction($map[$panelAction], $payload)) {
        return false;
    }
    return $nonce;
}
function selfPanelResult($panelAction, $nonce = "")
{
    $state = selfStateMap();
    $raw = $state["panel_result_" . $panelAction] ?? "";
    $text = "";
    $data = [];
    $resultNonce = null;
    $decoded = json_decode($raw, true);
    if (is_array($decoded) && array_key_exists("text", $decoded)) {
        $text = (string)$decoded["text"];
        $data = is_array($decoded["data"] ?? null)
            ? $decoded["data"] : [];
        $resultNonce = (string)($decoded["nonce"] ?? "");
    } elseif ($raw !== "") {
        $text = $raw; // legacy plain-text result
    }
    // Nonce gate: with a nonce, ONLY its own result counts.
    if ($nonce !== "" && $resultNonce !== (string)$nonce) {
        return ["done" => false, "text" => "", "data" => []];
    }
    $done = false;
    if ($nonce !== "" && $resultNonce === (string)$nonce) {
        $done = true;
    } else {
        $queuedAction = $panelAction === "reset_all"
            ? "reset_all" : "mini_" . $panelAction;
        try {
            $stmt = selfDb()->prepare("SELECT status FROM helper_actions WHERE action = ? ORDER BY id DESC LIMIT 1");
            $stmt->execute([$queuedAction]);
            $status = $stmt->fetchColumn();
            $done = ($status === "done" || $status === "failed");
        } catch (Exception $e) {
        }
    }
    return ["done" => $done, "text" => $text, "data" => $data];
}
// Edit 52 — «حذف کامل اطلاعات»: wipe ALL of the user's stored
// data (helper row, panel state, toggles/state, enemies/managers,
// recent rows+files, session) so an old account behaves exactly
// like a new one. Subscription stays. Also drops a stale main-db
// helper row for this uid (pre-Edit-39 leftover).
function selfResetAll($uid)
{
    global $db;
    $uid = (int)$uid;
    $userDb = selfDb();
    try {
        $paths = $userDb->query("SELECT media_path FROM selfbot_recent WHERE media_path != ''")->fetchAll(PDO::FETCH_COLUMN);
        foreach ($paths as $p) {
            if (is_string($p) && $p !== "") @unlink($p);
        }
    } catch (Exception $e) {
    }
    // Cache-dir files + dl/ files ledgered to this user (the
    // Python reset does the same; doing it here too means the
    // wipe is complete even while the self process is down).
    $baseDir = dirname(getenv("DB_PATH") ?: (__DIR__ . "/attack.db"));
    $cacheDir = $baseDir . ($uid === (int)OWNER_ID
        ? "/selfbot_cache" : "/selfbot_cache_" . $uid);
    if (is_dir($cacheDir)) {
        foreach (glob($cacheDir . "/*") ?: [] as $f) {
            if (is_file($f)) @unlink($f);
        }
    }
    try {
        $raw = $db->query("SELECT value FROM selfbot_state WHERE key = 'dl_ledger'")->fetchColumn();
        $ledger = json_decode((string)$raw, true);
        if (is_array($ledger)) {
            $keep = [];
            foreach ($ledger as $name => $meta) {
                if ((int)($meta[1] ?? 0) === $uid) {
                    @unlink($baseDir . "/dl/" . basename((string)$name));
                } else {
                    $keep[$name] = $meta;
                }
            }
            $db->prepare("INSERT INTO selfbot_state (key, value) VALUES ('dl_ledger', ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value")
                ->execute([json_encode($keep ?: new stdClass())]);
        }
    } catch (Exception $e) {
    }
    // Edit 52 fix — self_login goes too: phone, code, password
    // AND the stored API ID/Hash (a fresh account has no row).
    foreach (["selfbot_enemies", "selfbot_managers", "selfbot_recent", "selfbot_state", "self_accounts", "self_lease", "self_login"] as $t) {
        try { $userDb->exec("DELETE FROM " . $t); } catch (Exception $e) {}
    }
    foreach (["self_helper", "helper_panel_state", "helper_actions", "gdrive_tokens"] as $t) {
        try {
            $userDb->prepare("DELETE FROM " . $t . " WHERE user_id = ?")->execute([$uid]);
        } catch (Exception $e) {}
    }
    if ($db !== $userDb) {
        try {
            $db->prepare("DELETE FROM self_helper WHERE user_id = ?")->execute([$uid]);
        } catch (Exception $e) {}
    }
    // Edit 52 fix — signal the LIVE self process: it polls this
    // flag (action loop + run loop), wipes again and
    // disconnects, so it cannot rewrite state/session after
    // this wipe. Same completeness as the helper path.
    try {
        $userDb->exec("CREATE TABLE IF NOT EXISTS selfbot_state(key TEXT PRIMARY KEY, value TEXT)");
        $userDb->prepare("INSERT INTO selfbot_state (key, value) VALUES ('reset_all_requested', ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value")
            ->execute([(string)time()]);
    } catch (Exception $e) {
    }
    return true;
}
function selfAccountsList()
{
    global $db;
    try {
        $rows = $db->query("SELECT * FROM selfbot_accounts ORDER BY created_at ASC")->fetchAll(PDO::FETCH_ASSOC);
    } catch (Exception $e) {
        return [];
    }
    $out = [];
    foreach ($rows as $r) {
        $uid = (int)$r["user_id"];
        $alive = false;
        $path = selfUserDbPath($uid);
        if (file_exists($path)) {
            try {
                $pdo = new PDO("sqlite:" . $path);
                $row = $pdo->query("SELECT last_beat FROM selfbot_status WHERE id = 1")->fetch(PDO::FETCH_ASSOC);
                $beat = $row ? (int)$row["last_beat"] : 0;
                // Edit 37 — alive means the process is up AND its
                // client is actually logged in (connected=1); a
                // logged-out process keeps heartbeating with 0.
                $connected = 1;
                try {
                    $c = $pdo->query("SELECT connected FROM selfbot_status WHERE id = 1")->fetchColumn();
                    $connected = ($c === false || $c === null) ? 1 : (int)$c;
                } catch (Exception $e) {
                    $connected = 1;
                }
                $alive = $beat > 0 && (time() - $beat) < 120 && $connected === 1;
            } catch (Exception $e) {
            }
        }
        $out[] = [
            "user_id" => $uid,
            "username" => $r["username"] ?? "",
            "first_name" => $r["first_name"] ?? "",
            "duration_days" => (int)($r["duration_days"] ?? 0),
            "expires_at" => (int)($r["expires_at"] ?? 0),
            "created_at" => (int)($r["created_at"] ?? 0),
            "note" => (string)($r["note"] ?? ""),
            "status" => $r["status"] ?? "active",
            "alive" => $alive,
        ];
    }
    return $out;
}
// Edit 55 — $opts: mode "new" (from now; renew) | "extend" (adds
// to the remaining time), note (یادداشت, kept when omitted on an
// existing row), username/first_name already resolved by the
// caller (@username path — getChat below still refreshes them).
function selfAccountsAdd($userId, $days, $opts = [])
{
    global $db;
    ensureEdit55Tables();
    $userId = (int)$userId;
    $days = (int)$days;
    if ($userId <= 0) {
        return ["ok" => false, "error" => "آیدی درست نیست — آیدی عددی یا @یوزرنیم تلگرام رو بده."];
    }
    if ($days < 1 || $days > 365) {
        return ["ok" => false, "error" => "مدت زمان باید بین ۱ تا ۳۶۵ روز باشه."];
    }
    if ($userId === (int)OWNER_ID) {
        return ["ok" => false, "error" => "این آیدی خودِ اونر اصلیه."];
    }
    $mode = (($opts["mode"] ?? "new") === "extend") ? "extend" : "new";
    $firstName = (string)($opts["first_name"] ?? "");
    $username = (string)($opts["username"] ?? "");
    $chat = bot("getChat", ["chat_id" => $userId]);
    if (!empty($chat["ok"]) && !empty($chat["result"])) {
        if (($chat["result"]["first_name"] ?? "") !== "") {
            $firstName = (string)$chat["result"]["first_name"];
        }
        if (($chat["result"]["username"] ?? "") !== "") {
            $username = (string)$chat["result"]["username"];
        }
    }
    $now = time();
    $existing = selfAccountRow($userId);
    $base = $now;
    if ($mode === "extend" && $existing) {
        $base = max($now, (int)($existing["expires_at"] ?? 0));
    }
    $expiresAt = $base + $days * 86400;
    $durationDays = (int)ceil(($expiresAt - $now) / 86400);
    $note = array_key_exists("note", $opts)
        ? mb_substr(trim((string)$opts["note"]), 0, 500)
        : (string)($existing["note"] ?? "");
    try {
        $db->prepare(
            "INSERT INTO selfbot_accounts (user_id, username, first_name, duration_days, expires_at, status, created_at, note) "
            . "VALUES (?, ?, ?, ?, ?, 'active', ?, ?) "
            . "ON CONFLICT(user_id) DO UPDATE SET username = excluded.username, first_name = excluded.first_name, "
            . "duration_days = excluded.duration_days, expires_at = excluded.expires_at, status = 'active', note = excluded.note"
        )->execute([$userId, $username, $firstName, $durationDays, $expiresAt, $now, $note]);
    } catch (Exception $e) {
        return ["ok" => false, "error" => "ذخیره نشد — " . $e->getMessage()];
    }
    return ["ok" => true, "user_id" => $userId, "username" => $username,
        "first_name" => $firstName, "expires_at" => $expiresAt,
        "mode" => $mode, "note" => $note,
        "existed" => $existing !== null];
}
function selfAccountsRemove($userId)
{
    global $db;
    try {
        $db->prepare("DELETE FROM selfbot_accounts WHERE user_id = ?")->execute([(int)$userId]);
    } catch (Exception $e) {
        return ["ok" => false, "error" => "حذف نشد."];
    }
    return ["ok" => true];
}

// ---- Edit 55: تنظیمات پیشرفته (سرعت اتکر + چت ناشناس access) ----
// Main-db tables (byte-identical CREATE in setup_database.php and
// selfBackupTableDDL(); the Python backend reads attacker_speed
// directly — mode default|fast|custom, msgs = messages per
// attacker in custom mode, default 5). anon_chat_access is the
// grant list for چت ناشناس; the main owner always has access.
function ensureEdit55Tables()
{
    global $db;
    static $done = false;
    if ($done || !$db) return;
    $done = true;
    try {
        $db->exec("CREATE TABLE IF NOT EXISTS attacker_speed(id INTEGER PRIMARY KEY CHECK(id=1), mode TEXT DEFAULT 'default', msgs INTEGER DEFAULT 5)");
        $db->exec("CREATE TABLE IF NOT EXISTS anon_chat_access(user_id INTEGER PRIMARY KEY, username TEXT DEFAULT '', granted_at INTEGER)");
        $db->exec("INSERT OR IGNORE INTO attacker_speed (id, mode, msgs) VALUES (1, 'default', 5)");
    } catch (Exception $e) {
    }
    // Edit 55 — subscription note (یادداشت) on the subscriber row.
    try {
        $db->exec("ALTER TABLE selfbot_accounts ADD COLUMN note TEXT DEFAULT ''");
    } catch (Exception $e) {
    }
}
function attackerSpeedGet()
{
    global $db;
    ensureEdit55Tables();
    $mode = "default";
    $msgs = 5;
    try {
        $row = $db->query("SELECT mode, msgs FROM attacker_speed WHERE id = 1")->fetch(PDO::FETCH_ASSOC);
        if ($row) {
            $mode = (string)($row["mode"] ?? "default");
            $msgs = (int)($row["msgs"] ?? 5);
        }
    } catch (Exception $e) {
    }
    if (!in_array($mode, ["default", "fast", "custom"], true)) $mode = "default";
    if ($msgs < 1) $msgs = 5;
    if ($msgs > 100) $msgs = 100;
    return ["mode" => $mode, "msgs" => $msgs];
}
function attackerSpeedSet($mode, $msgs)
{
    global $db;
    ensureEdit55Tables();
    $mode = (string)$mode;
    if (!in_array($mode, ["default", "fast", "custom"], true)) {
        return ["ok" => false, "error" => "حالت سرعت نامعتبره."];
    }
    $msgs = (int)$msgs;
    if ($msgs < 1 || $msgs > 100) {
        return ["ok" => false, "error" => "تعداد پیام هر اتکر باید بین ۱ تا ۱۰۰ باشه."];
    }
    try {
        $db->prepare("INSERT INTO attacker_speed (id, mode, msgs) VALUES (1, ?, ?) ON CONFLICT(id) DO UPDATE SET mode = excluded.mode, msgs = excluded.msgs")
            ->execute([$mode, $msgs]);
    } catch (Exception $e) {
        return ["ok" => false, "error" => "ذخیره نشد."];
    }
    return ["ok" => true] + attackerSpeedGet();
}
function anonChatHasAccess($uid)
{
    global $db;
    // Edit 63/64: added main owners are identical to root.
    if (isMainOwner($uid)) return true;
    ensureEdit55Tables();
    try {
        $stmt = $db->prepare("SELECT user_id FROM anon_chat_access WHERE user_id = ?");
        $stmt->execute([(int)$uid]);
        return $stmt->fetchColumn() !== false;
    } catch (Exception $e) {
        return false;
    }
}
function anonChatAccessList()
{
    global $db;
    ensureEdit55Tables();
    $out = [];
    try {
        $rows = $db->query(
            "SELECT a.user_id, a.username, a.granted_at, k.first_name "
            . "FROM anon_chat_access a LEFT JOIN known_users k "
            . "ON k.user_id = a.user_id ORDER BY a.granted_at ASC"
        )->fetchAll(PDO::FETCH_ASSOC);
        foreach ($rows as $r) {
            $out[] = [
                "user_id" => (int)$r["user_id"],
                "username" => (string)($r["username"] ?? ""),
                "first_name" => (string)($r["first_name"] ?? ""),
                "granted_at" => (int)($r["granted_at"] ?? 0),
            ];
        }
    } catch (Exception $e) {
    }
    return $out;
}
// Grant/revoke accept a numeric ID or @username (resolved
// server-side via resolveTargetUser: known_users, then getChat).
// An unresolvable @username is refused — the grant table is keyed
// by numeric id, so there is no pending-by-username shape here.
function anonChatGrant($target)
{
    global $db;
    ensureEdit55Tables();
    $r = resolveTargetUser($target);
    if (!$r) {
        return ["ok" => false, "error" => "آیدی یا یوزرنیم رو بده."];
    }
    if (($r["kind"] ?? "") !== "id" || (int)($r["id"] ?? 0) <= 0) {
        return ["ok" => false, "error" => "این یوزرنیم پیدا نشد — اول باید با ربات کار کرده باشه یا آیدی عددیش رو بده."];
    }
    $uid = (int)$r["id"];
    if ($uid === (int)OWNER_ID) {
        return ["ok" => true, "user_id" => $uid,
            "username" => (string)($r["username"] ?? ""),
            "first_name" => (string)($r["first_name"] ?? ""),
            "message" => "اونر اصلی همیشه به چت ناشناس دسترسی داره."];
    }
    try {
        $db->prepare("INSERT INTO anon_chat_access (user_id, username, granted_at) VALUES (?, ?, ?) ON CONFLICT(user_id) DO UPDATE SET username = excluded.username")
            ->execute([$uid, (string)($r["username"] ?? ""), time()]);
    } catch (Exception $e) {
        return ["ok" => false, "error" => "ذخیره نشد."];
    }
    return ["ok" => true, "user_id" => $uid,
        "username" => (string)($r["username"] ?? ""),
        "first_name" => (string)($r["first_name"] ?? "")];
}
function anonChatRevoke($target)
{
    global $db;
    ensureEdit55Tables();
    $raw = trim((string)$target);
    if ($raw === "") {
        return ["ok" => false, "error" => "آیدی یا یوزرنیم رو بده."];
    }
    if (is_numeric($raw)) {
        $uid = (int)$raw;
    } else {
        $r = resolveTargetUser($raw);
        if (!$r || ($r["kind"] ?? "") !== "id") {
            // Fall back to the stored username (the user may have
            // renamed since the grant).
            $uid = 0;
            try {
                $stmt = $db->prepare("SELECT user_id FROM anon_chat_access WHERE username = ?");
                $stmt->execute([ltrim($raw, "@")]);
                $uid = (int)($stmt->fetchColumn() ?: 0);
            } catch (Exception $e) {
            }
            if ($uid <= 0) {
                return ["ok" => false, "error" => "این کاربر توی لیست دسترسی چت ناشناس نیست."];
            }
        } else {
            $uid = (int)$r["id"];
        }
    }
    try {
        $db->prepare("DELETE FROM anon_chat_access WHERE user_id = ?")->execute([$uid]);
    } catch (Exception $e) {
        return ["ok" => false, "error" => "حذف نشد."];
    }
    return ["ok" => true, "user_id" => $uid];
}
// ---- Edit 56: چت ناشناس + .فور — MAIN BOT (attacker) side ----
// ARCHITECTURE (Ali, explicit): the self (his account) and the
// attacker (main bot + relays) are SEPARATE. چت ناشناس groups,
// history and sending belong to the MAIN BOT, never the self:
// Edit 55 queued mini_anon_* into the self process, which is
// why چت ناشناس اسپم was answered by Rudi — that path is gone.
// Nothing here queues anything for the self.
//
// Bot API limits, honestly: a bot CANNOT fetch old group
// history. So the webhook captures every group message it sees
// into anon_group_messages (index.php, before the fast-path
// gate) and anon_groups is the registry of groups the main bot
// is in (my_chat_member + group messages + known_chats seed).
// History = ALL captured messages, paginated (Edit 62;
// 150/page, before_id walks older, no total cap or prune).
// Capture only sees
// everything when the bot is a group ADMIN (privacy mode off
// for admins); a plain member bot only receives commands,
// replies to it and mentions — the UI empty-state says so.
function ensureEdit56Tables()
{
    global $db;
    static $done = false;
    if ($done || !$db) return;
    $done = true;
    try {
        $db->exec("CREATE TABLE IF NOT EXISTS anon_groups(chat_id INTEGER PRIMARY KEY, title TEXT DEFAULT '', username TEXT DEFAULT '', type TEXT DEFAULT '', member_count INTEGER DEFAULT 0, bot_status TEXT DEFAULT '', checked_at INTEGER DEFAULT 0, last_seen_at INTEGER DEFAULT 0, joined_at INTEGER DEFAULT 0)");
        $db->exec("CREATE TABLE IF NOT EXISTS anon_group_messages(chat_id INTEGER NOT NULL, message_id INTEGER NOT NULL, sender_id INTEGER DEFAULT 0, sender_name TEXT DEFAULT '', sender_username TEXT DEFAULT '', text TEXT DEFAULT '', reply_to_message_id INTEGER DEFAULT 0, media_kind TEXT DEFAULT '', date INTEGER DEFAULT 0, media_file_id TEXT DEFAULT '', entities_json TEXT DEFAULT '', PRIMARY KEY(chat_id, message_id))");
        $db->exec("CREATE INDEX IF NOT EXISTS idx_anon_msgs_chat ON anon_group_messages(chat_id, message_id)");
        // Edit 57 — captured media must be re-sendable by EVERY
        // attacker, so the capture keeps the media file_id plus
        // the exact caption/text entities (فور distribution).
        // ALTER migration (the CREATE above stays byte-identical
        // to setup_database.php / the backup DDL map); old rows
        // keep '' and فور falls back to a one-off capture.
        $cols57 = [];
        foreach ($db->query("PRAGMA table_info(anon_group_messages)")->fetchAll(PDO::FETCH_ASSOC) as $c57) {
            $cols57[] = (string)($c57["name"] ?? "");
        }
        // Edit 61 — anon media thumbnails + TTL, per-user saved
        // stickers (file_ids only, never files on disk), the
        // sticker-add PV state, and cached group admin roles
        // (مالک/مدیر labels). New tables/columns are created
        // here only; setup_database.php / backup DDL are the
        // integrator's to extend (CREATE IF NOT EXISTS is safe
        // on every path that reaches anon code first).
        $db->exec("CREATE TABLE IF NOT EXISTS anon_user_stickers(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, file_id TEXT NOT NULL, thumb_file_id TEXT DEFAULT '', emoji TEXT DEFAULT '', is_animated INTEGER DEFAULT 0, is_video INTEGER DEFAULT 0, added_at INTEGER DEFAULT 0, UNIQUE(user_id, file_id))");
        $db->exec("CREATE TABLE IF NOT EXISTS anon_sticker_add_state(user_id INTEGER PRIMARY KEY, started_at INTEGER DEFAULT 0, added_count INTEGER DEFAULT 0, prompt_chat_id INTEGER DEFAULT 0, prompt_message_id INTEGER DEFAULT 0)");
        $db->exec("CREATE TABLE IF NOT EXISTS anon_member_roles(chat_id INTEGER NOT NULL, user_id INTEGER NOT NULL, status TEXT DEFAULT '', custom_title TEXT DEFAULT '', checked_at INTEGER DEFAULT 0, PRIMARY KEY(chat_id, user_id))");
        $db->exec("CREATE TABLE IF NOT EXISTS anon_role_checks(chat_id INTEGER PRIMARY KEY, checked_at INTEGER DEFAULT 0)");
        // Edit 70 — pending join requests captured from the
        // webhook (Bot API cannot LIST them; chat_join_request
        // updates are the only source). قبول/رد goes through
        // approveChatJoinRequest/declineChatJoinRequest.
        $db->exec("CREATE TABLE IF NOT EXISTS anon_join_requests(chat_id INTEGER NOT NULL, user_id INTEGER NOT NULL, name TEXT DEFAULT '', username TEXT DEFAULT '', date INTEGER DEFAULT 0, status TEXT DEFAULT 'pending', PRIMARY KEY(chat_id, user_id))");
        // Edit 62 — bot-sender flag + sticker type/emoji, so
        // bot messages label as 🤖 ربات and animated/video
        // stickers without a thumbnail label instead of
        // rendering blank (their .tgs/.webm is not an image).
        foreach (["media_file_id TEXT DEFAULT ''",
                  "entities_json TEXT DEFAULT ''",
                  "thumb_file_id TEXT DEFAULT ''",
                  "media_expires_at INTEGER DEFAULT 0",
                  "sender_is_bot INTEGER DEFAULT 0",
                  "sticker_emoji TEXT DEFAULT ''",
                  "sticker_animated INTEGER DEFAULT 0",
                  "sticker_video INTEGER DEFAULT 0",
                  // Edit 67 — forwarded-from label.
                  "forward_from_name TEXT DEFAULT ''",
                  "forward_from_id INTEGER DEFAULT 0"] as $col57) {
            $name57 = strtok($col57, " ");
            if (!in_array($name57, $cols57, true)) {
                $db->exec("ALTER TABLE anon_group_messages ADD COLUMN " . $col57);
            }
        }
        // Seed the registry from every group the bot already
        // knows (known_chats, Edit 17) so groups joined before
        // Edit 56 list immediately; status is verified lazily.
        $db->exec("INSERT OR IGNORE INTO anon_groups (chat_id, title, username, type, member_count, last_seen_at) SELECT chat_id, COALESCE(title,''), COALESCE(username,''), COALESCE(type,''), COALESCE(member_count,0), COALESCE(updated_at,0) FROM known_chats");
    } catch (Exception $e) {
    }
}
// ---- Edit 57: attacker distribution + فور media capture ----
// Standing rule: spam-like work is split among ALL active
// attackers (main + every relay), never main-only and never
// just main + attacker 1. The old 5-message rotation filled
// sender by sender, so a count of 10 with 10 attackers only
// ever reached the first two. Now the count is split into
// near-equal quotas first (remainder to the earliest
// attackers), and the jobs send those quotas in turns of
// turnChunk (5 by default / سرعت اتکر), so every attacker
// takes part whenever count >= attacker count.
function attackerQuotaPlan($count, $senderCount)
{
    $count = max(0, (int)$count);
    $senderCount = max(0, (int)$senderCount);
    if ($senderCount === 0) return [];
    $base = intdiv($count, $senderCount);
    $rem = $count % $senderCount;
    $plan = [];
    for ($i = 0; $i < $senderCount; $i++) {
        $plan[] = $base + ($i < $rem ? 1 : 0);
    }
    return $plan;
}
function attackerSenderId($sender)
{
    return $sender === null ? (int)BOT_ID
        : (int)($sender["bot_id"] ?? 0);
}
function attackerSenderLabel($sender)
{
    if ($sender === null) return "🤖 اصلی";
    return !empty($sender["bot_username"])
        ? "@" . $sender["bot_username"]
        : ("bot " . (int)($sender["bot_id"] ?? 0));
}
// سرعت اتکر turn shape, shared by spam/repeat jobs: default =
// 5 per turn + 1s rest, fast = 5 per turn no rest, custom =
// msgs per turn no rest. Missing table/row = default.
function attackerTurnSettings()
{
    global $db;
    $mode = "default";
    $msgs = 5;
    try {
        if (isset($db)) {
            $db->exec("CREATE TABLE IF NOT EXISTS attacker_speed (id INTEGER PRIMARY KEY CHECK(id=1), mode TEXT DEFAULT 'default', msgs INTEGER DEFAULT 5)");
            $row = $db->query("SELECT mode, msgs FROM attacker_speed WHERE id = 1")->fetch(PDO::FETCH_ASSOC);
            if ($row) {
                if (in_array($row["mode"], ["default", "fast", "custom"], true)) {
                    $mode = (string)$row["mode"];
                }
                $msgs = min(max((int)$row["msgs"], 1), 1000);
            }
        }
    } catch (Exception $e) {
    }
    return [
        "mode" => $mode,
        "chunk" => $mode === "custom" ? $msgs : 5,
        "rest" => $mode === "default" ? 1 : 0,
    ];
}
// Drop attackers Telegram DEFINITELY says are not in the target
// group (status left/kicked via the main bot), so their quota
// is redistributed over the attackers who can actually send.
// Anything inconclusive (API error, no status) keeps the
// sender — its real send result lands in the report instead.
// Returns [keptSenders, excludedLabels].
function filterSendersInChat($senders, $chatId)
{
    $chatId = (int)$chatId;
    if ($chatId >= 0 || count($senders) <= 1) {
        return [$senders, []];
    }
    $kept = [];
    $excluded = [];
    foreach ($senders as $sender) {
        $bid = attackerSenderId($sender);
        $status = "";
        if ($bid > 0) {
            $res = bot("getChatMember",
                ["chat_id" => $chatId, "user_id" => $bid]);
            if (!empty($res["ok"])) {
                $status = (string)($res["result"]["status"] ?? "");
            }
        }
        if (in_array($status, ["left", "kicked"], true)) {
            $excluded[] = attackerSenderLabel($sender)
                . " — توی گروه نیست، سهمش بین بقیه اتکرها تقسیم شد";
        } else {
            $kept[] = $sender;
        }
    }
    if (!$kept) return [$senders, []];
    return [$kept, $excluded];
}
// The re-sendable media of one Telegram message: kind +
// file_id (largest photo size) + exact caption/entities.
// Kinds with no file_id re-send path (poll/contact/location/
// dice) return kind only — فور copyMessage-falls-back for
// those and says so in the report.
function forMediaPayload($msg)
{
    if (!is_array($msg)) return null;
    $kind = anonMediaKind($msg);
    if ($kind === "") {
        $text = (string)($msg["text"] ?? "");
        if ($text === "") return null;
        return ["kind" => "text", "text" => $text,
            "entities" => is_array($msg["entities"] ?? null)
                ? $msg["entities"] : [],
            "media_kind" => ""];
    }
    $fileId = "";
    if ($kind === "photo" && is_array($msg["photo"] ?? null)
        && $msg["photo"]) {
        $sizes = $msg["photo"];
        $fileId = (string)($sizes[count($sizes) - 1]["file_id"] ?? "");
    } elseif (is_array($msg[$kind] ?? null)) {
        $fileId = (string)($msg[$kind]["file_id"] ?? "");
    }
    if ($fileId === "") return null;
    return ["kind" => "media", "media_kind" => $kind,
        "file_id" => $fileId,
        "caption" => (string)($msg["caption"] ?? ""),
        "caption_entities" => is_array($msg["caption_entities"] ?? null)
            ? $msg["caption_entities"] : []];
}
// Capture a message's media file_id when only its chat/message
// id is known (message-link فور, pre-Edit-57 anon rows): the
// MAIN bot forwards it to the commander's PV (owner PV as
// fallback), reads the full message Telegram returns, then
// DELETES the capture copy — nothing stays saved in the PV.
// Returns a forMediaPayload or null (protected content, main
// bot cannot see the source, PV never started, ...).
function captureForMedia($fromChatId, $messageId, $commanderId)
{
    $targets = [(int)$commanderId];
    if ((int)OWNER_ID !== (int)$commanderId) {
        $targets[] = (int)OWNER_ID;
    }
    foreach ($targets as $target) {
        if ($target <= 0) continue;
        $res = bot("forwardMessage", [
            "chat_id" => $target,
            "from_chat_id" => (int)$fromChatId,
            "message_id" => (int)$messageId,
        ]);
        if (empty($res["ok"]) || !is_array($res["result"] ?? null)) {
            continue;
        }
        $payload = forMediaPayload($res["result"]);
        $capId = (int)($res["result"]["message_id"] ?? 0);
        if ($capId > 0) {
            bot("deleteMessage",
                ["chat_id" => $target, "message_id" => $capId]);
        }
        if ($payload !== null) {
            $payload["saved"] = true;
            return $payload;
        }
    }
    return null;
}
// Parse a فور chat/message link: t.me/<name>[/<msg>],
// t.me/c/<id>[/<msg>], @name, or a bare -100... id. A link
// WITH a message id names that message; without one it names
// the chat itself. Username chats resolve via getChat (the
// main bot must be able to see them).
function parseForChatLink($link)
{
    $link = trim((string)$link);
    if ($link === "") return null;
    if (preg_match('#t\.me/c/(\d+)(?:/(\d+))?#', $link, $m)) {
        return ["chat_id" => (int)("-100" . $m[1]),
            "message_id" => (int)($m[2] ?? 0)];
    }
    if (preg_match('#t\.me/([A-Za-z0-9_]{3,})(?:/(\d+))?#', $link, $m)) {
        $chatRes = bot("getChat", ["chat_id" => "@" . $m[1]]);
        if (empty($chatRes["ok"])
            || empty($chatRes["result"]["id"])) {
            return null;
        }
        return ["chat_id" => (int)$chatRes["result"]["id"],
            "message_id" => (int)($m[2] ?? 0),
            "username" => $m[1]];
    }
    if (preg_match('/^@([A-Za-z0-9_]{3,})$/', $link, $m)) {
        $chatRes = bot("getChat", ["chat_id" => "@" . $m[1]]);
        if (empty($chatRes["ok"])
            || empty($chatRes["result"]["id"])) {
            return null;
        }
        return ["chat_id" => (int)$chatRes["result"]["id"],
            "message_id" => 0, "username" => $m[1]];
    }
    if (preg_match('/^-?\d+$/', $link)) {
        return ["chat_id" => (int)$link, "message_id" => 0];
    }
    return null;
}
// Multipart media upload with the MAIN bot token (photo /
// sticker from چت ناشناس). $fields carries caption/reply ids.
function botSendMediaFile($method, $field, $chatId, $filePath,
    $filename, $mime, $fields = [])
{
    if (!is_file($filePath)) {
        return ["ok" => false, "description" => "file not found"];
    }
    $url = "https://api.telegram.org/bot" . TOKEN . "/" . $method;
    $ch = curl_init($url);
    curl_setopt($ch, CURLOPT_RETURNTRANSFER, true);
    curl_setopt($ch, CURLOPT_TIMEOUT, 60);
    curl_setopt($ch, CURLOPT_POST, true);
    $post = ["chat_id" => (int)$chatId,
        $field => new CURLFile($filePath, $mime, $filename)];
    foreach ($fields as $k => $v) {
        if ($v !== null && $v !== "") $post[$k] = $v;
    }
    curl_setopt($ch, CURLOPT_POSTFIELDS, $post);
    $raw = curl_exec($ch);
    $code = (int)curl_getinfo($ch, CURLINFO_HTTP_CODE);
    curl_close($ch);
    $decoded = json_decode($raw ?: "", true);
    if (is_array($decoded)) {
        anonRecordBotSend($method, $decoded, TOKEN);
        return $decoded;
    }
    return ["ok" => false, "error_code" => $code,
        "description" => "no response from Telegram"];
}
// Profile-photo proxy URL for one anon-chat sender (Edit 57).
// The ROOT CAUSE of the empty avatars: anonHistory never sent
// sender_photo at all (and the group list sent photo:null),
// so the mini app always fell back to the initial letter.
// photo.php (main-bot getUserProfilePhotos + getChat fallback,
// token never reaches the client) already serves these; the
// sender is in known_users (rememberUser on every webhook
// message + anonCaptureMessage below), so its allowlist
// passes. Attackers use ?bot=, anonymous-admin sender_chat
// ids (negative) use ?chat=, everyone else ?user=.
function anonAttackerIds()
{
    $ids = [(int)BOT_ID];
    try {
        foreach (getAllBotTokens() as $tk) {
            $ids[] = (int)($tk["bot_id"] ?? 0);
        }
    } catch (Exception $e) {
    }
    return $ids;
}
function anonSenderPhotoUrl($senderId, $attackerIds = null)
{
    $senderId = (int)$senderId;
    if ($senderId === 0) return null;
    if ($senderId < 0) return "photo.php?chat=" . $senderId;
    if ($attackerIds === null) $attackerIds = anonAttackerIds();
    if (in_array($senderId, $attackerIds, true)) {
        return "photo.php?bot=" . $senderId;
    }
    return "photo.php?user=" . $senderId;
}

// ---- Edit 61: anon media display / stickers / roles ----
// Photo/sticker media is shown in the mini app via the
// photo.php file_id proxy (token never reaches the client)
// and auto-expires after a few hours: the file_id/thumb are
// wiped from the capture row, the text/caption stays. Nothing
// is ever downloaded to disk for display.
define("ANON_MEDIA_TTL", 6 * 3600);
function anonMediaThumbFileId($msg, $kind)
{
    if (!is_array($msg)) return "";
    if ($kind === "photo" && is_array($msg["photo"] ?? null)
        && $msg["photo"]) {
        // Smallest size at least ~320px wide (crisp at the
        // ~120px display size), else the largest available.
        $best = "";
        foreach ($msg["photo"] as $sz) {
            if (!is_array($sz) || empty($sz["file_id"])) continue;
            $best = (string)$sz["file_id"];
            if ((int)($sz["width"] ?? 0) >= 320) break;
        }
        return $best;
    }
    // Edit 63: GIFs — Telegram animation carries a thumbnail;
    // a GIF sent as document (image/gif) often has none, then
    // the file itself is the image and renders animated.
    if ($kind === "animation" && is_array($msg["animation"] ?? null)) {
        $th = $msg["animation"]["thumbnail"] ?? $msg["animation"]["thumb"] ?? null;
        if (is_array($th) && !empty($th["file_id"])) {
            return (string)$th["file_id"];
        }
        return "";
    }
    if ($kind === "document" && is_array($msg["document"] ?? null)
        && (string)($msg["document"]["mime_type"] ?? "") === "image/gif") {
        $th = $msg["document"]["thumbnail"] ?? $msg["document"]["thumb"] ?? null;
        if (is_array($th) && !empty($th["file_id"])) {
            return (string)$th["file_id"];
        }
        return (string)($msg["document"]["file_id"] ?? "");
    }
    if ($kind === "sticker" && is_array($msg["sticker"] ?? null)) {
        $th = $msg["sticker"]["thumbnail"] ?? $msg["sticker"]["thumb"] ?? null;
        if (is_array($th) && !empty($th["file_id"])) {
            return (string)$th["file_id"];
        }
        // Static webp stickers render as-is; animated (.tgs)
        // and video (.webm) ones without a thumbnail fall back
        // to the 🎭 label in the UI.
        if (empty($msg["sticker"]["is_animated"])
            && empty($msg["sticker"]["is_video"])) {
            return (string)($msg["sticker"]["file_id"] ?? "");
        }
    }
    return "";
}
function anonMediaCleanup()
{
    global $db;
    ensureEdit56Tables();
    try {
        $db->prepare("UPDATE anon_group_messages SET media_file_id = '', thumb_file_id = '' WHERE media_kind IN ('photo','sticker','animation','document') AND media_expires_at > 0 AND media_expires_at < ? AND (media_file_id <> '' OR thumb_file_id <> '')")
            ->execute([time()]);
    } catch (Exception $e) {
    }
}
function anonMediaUrl($chatId, $messageId, $row)
{
    $kind = (string)($row["media_kind"] ?? "");
    if (!in_array($kind, ["photo", "sticker", "animation", "document"], true)) return null;
    $exp = (int)($row["media_expires_at"] ?? 0);
    if ($exp > 0 && $exp < time()) return null;
    $fid = (string)($row["thumb_file_id"] ?? "");
    if ($fid === "") {
        // Edit 62: an animated (.tgs) / video (.webm) sticker
        // with NO thumbnail must NOT fall back to its own
        // file_id — photo.php would serve non-image bytes and
        // the UI showed a blank box. null -> labelled
        // placeholder. Static stickers store thumb=file_id at
        // capture; pre-Edit-62 rows (flags unknown=0) keep the
        // media fallback and the UI swaps to the label if the
        // image fails to load.
        if ($kind === "sticker"
            && (!empty($row["sticker_animated"])
                || !empty($row["sticker_video"]))) {
            return null;
        }
        // Edit 63: animation without thumbnail / non-GIF
        // document must not serve the raw file as an image.
        if ($kind === "animation" || $kind === "document") {
            return null;
        }
        $fid = (string)($row["media_file_id"] ?? "");
    }
    if ($fid === "") return null;
    return "photo.php?anon_media=" . (int)$chatId . ":" . (int)$messageId;
}
// Cached creator/administrator set per group (getChatAdministrators,
// refreshed at most every 10 minutes). Telegram shows مالک for the
// creator and مدیر (or the custom title) for administrators.
function anonRefreshMemberRoles($chatId)
{
    global $db;
    $chatId = (int)$chatId;
    ensureEdit56Tables();
    try {
        $stmt = $db->prepare("SELECT checked_at FROM anon_role_checks WHERE chat_id = ?");
        $stmt->execute([$chatId]);
        $checked = (int)($stmt->fetchColumn() ?: 0);
        if ($checked > 0 && time() - $checked < 600) return;
    } catch (Exception $e) {
    }
    $res = bot("getChatAdministrators", ["chat_id" => $chatId]);
    if (empty($res["ok"]) || !is_array($res["result"] ?? null)) return;
    try {
        $db->prepare("INSERT INTO anon_role_checks (chat_id, checked_at) VALUES (?, ?) ON CONFLICT(chat_id) DO UPDATE SET checked_at = excluded.checked_at")
            ->execute([$chatId, time()]);
        $db->prepare("DELETE FROM anon_member_roles WHERE chat_id = ?")
            ->execute([$chatId]);
        $ins = $db->prepare("INSERT OR REPLACE INTO anon_member_roles (chat_id, user_id, status, custom_title, checked_at) VALUES (?, ?, ?, ?, ?)");
        foreach ($res["result"] as $m) {
            if (!is_array($m)) continue;
            $uid = (int)($m["user"]["id"] ?? 0);
            $status = (string)($m["status"] ?? "");
            if ($uid === 0 || ($status !== "creator"
                && $status !== "administrator")) continue;
            $ins->execute([$chatId, $uid, $status,
                (string)($m["custom_title"] ?? ""), time()]);
        }
    } catch (Exception $e) {
    }
}
function anonMemberRoleMap($chatId)
{
    global $db;
    ensureEdit56Tables();
    $out = [];
    try {
        $stmt = $db->prepare("SELECT user_id, status, custom_title FROM anon_member_roles WHERE chat_id = ?");
        $stmt->execute([(int)$chatId]);
        foreach ($stmt->fetchAll(PDO::FETCH_ASSOC) ?: [] as $r) {
            $status = (string)$r["status"];
            $label = trim((string)($r["custom_title"] ?? ""));
            if ($label === "") {
                $label = $status === "creator" ? "مالک" : "مدیر";
            }
            $out[(int)$r["user_id"]] = ["role" => $status,
                "label" => $label];
        }
    } catch (Exception $e) {
    }
    return $out;
}
// Per-user saved stickers for چت ناشناس (file_ids only).
function anonUserStickers($userId)
{
    global $db;
    ensureEdit56Tables();
    $out = [];
    try {
        $stmt = $db->prepare("SELECT * FROM anon_user_stickers WHERE user_id = ? ORDER BY id ASC LIMIT 200");
        $stmt->execute([(int)$userId]);
        foreach ($stmt->fetchAll(PDO::FETCH_ASSOC) ?: [] as $r) {
            $out[] = [
                "id" => (int)$r["id"],
                "emoji" => (string)($r["emoji"] ?? ""),
                "is_animated" => !empty($r["is_animated"]),
                "is_video" => !empty($r["is_video"]),
                // High-quality thumb via the photo.php proxy;
                // null only for animated/video without thumb.
                "thumb_url" => ((string)($r["thumb_file_id"] ?? "") !== ""
                    || (empty($r["is_animated"]) && empty($r["is_video"])))
                    ? "photo.php?anon_sticker=" . (int)$r["id"] : null,
            ];
        }
    } catch (Exception $e) {
    }
    return $out;
}
function anonStickerAddStart($userId)
{
    global $db;
    $userId = (int)$userId;
    ensureEdit56Tables();
    $res = bot("sendMessage", [
        "chat_id" => $userId,
        "text" => "استیکر مورد نظر خودت رو ارسال کن",
        "reply_markup" => json_encode(["inline_keyboard" => [[
            ["text" => "کنسل", "callback_data" => "anon_sticker_cancel",
             "style" => "danger"],
        ]]], JSON_UNESCAPED_UNICODE),
    ]);
    if (empty($res["ok"])) {
        return ["ok" => false,
            "error" => "پیام به پیویت نرسید — اول ربات اصلی رو استارت کن، بعد دوباره تلاش کن."];
    }
    try {
        $db->prepare("INSERT OR REPLACE INTO anon_sticker_add_state (user_id, started_at, added_count, prompt_chat_id, prompt_message_id) VALUES (?, ?, 0, ?, ?)")
            ->execute([$userId, time(), $userId,
                (int)($res["result"]["message_id"] ?? 0)]);
    } catch (Exception $e) {
        return ["ok" => false, "error" => "ذخیره نشد — دوباره تلاش کن."];
    }
    return ["ok" => true, "text" => "استیکر مورد نظر خودت رو ارسال کن",
        "data" => ["ok" => true, "adding" => true]];
}
function anonStickerAddFinish($userId, $cancelled)
{
    global $db;
    ensureEdit56Tables();
    $count = 0;
    try {
        $stmt = $db->prepare("SELECT added_count FROM anon_sticker_add_state WHERE user_id = ?");
        $stmt->execute([(int)$userId]);
        $count = (int)($stmt->fetchColumn() ?: 0);
        $db->prepare("DELETE FROM anon_sticker_add_state WHERE user_id = ?")
            ->execute([(int)$userId]);
    } catch (Exception $e) {
    }
    return $count;
}
// Private-chat sticker while the add flow is open (called from
// anonCaptureUpdate, i.e. BEFORE the index.php fast-path gate,
// so granted non-admin users work too). Stores the file_id,
// then the prompt gains «تا همینجا کافیه» after the first one.
function anonStickerAddCapture($msg)
{
    global $db;
    if (!is_array($msg) || !is_array($msg["sticker"] ?? null)) return;
    if ((string)($msg["chat"]["type"] ?? "") !== "private") return;
    $userId = (int)($msg["from"]["id"] ?? 0);
    if ($userId <= 0 || !empty($msg["from"]["is_bot"])) return;
    ensureEdit56Tables();
    $state = null;
    try {
        $stmt = $db->prepare("SELECT * FROM anon_sticker_add_state WHERE user_id = ?");
        $stmt->execute([$userId]);
        $state = $stmt->fetch(PDO::FETCH_ASSOC) ?: null;
    } catch (Exception $e) {
    }
    if (!$state) return;
    // Add flow expires after 30 minutes of silence.
    if (time() - (int)($state["started_at"] ?? 0) > 1800) {
        anonStickerAddFinish($userId, true);
        return;
    }
    if (!anonChatHasAccess($userId)) return;
    $st = $msg["sticker"];
    $fileId = (string)($st["file_id"] ?? "");
    if ($fileId === "") return;
    try {
        $db->prepare("INSERT OR IGNORE INTO anon_user_stickers (user_id, file_id, thumb_file_id, emoji, is_animated, is_video, added_at) VALUES (?, ?, ?, ?, ?, ?, ?)")
            ->execute([$userId, $fileId,
                anonMediaThumbFileId($msg, "sticker"),
                (string)($st["emoji"] ?? ""),
                !empty($st["is_animated"]) ? 1 : 0,
                !empty($st["is_video"]) ? 1 : 0, time()]);
        $db->prepare("UPDATE anon_sticker_add_state SET added_count = added_count + 1, started_at = ? WHERE user_id = ?")
            ->execute([time(), $userId]);
        $stmt = $db->prepare("SELECT added_count FROM anon_sticker_add_state WHERE user_id = ?");
        $stmt->execute([$userId]);
        $count = (int)($stmt->fetchColumn() ?: 0);
    } catch (Exception $e) {
        return;
    }
    $promptId = (int)($state["prompt_message_id"] ?? 0);
    $text = "استیکر مورد نظر خودت رو ارسال کن\n✅ تا الان "
        . $count . " استیکر اضافه شد — بازم بفرست یا «تا همینجا کافیه» رو بزن.";
    $markup = json_encode(["inline_keyboard" => [
        [["text" => "تا همینجا کافیه",
          "callback_data" => "anon_sticker_done", "style" => "success"]],
        [["text" => "کنسل",
          "callback_data" => "anon_sticker_cancel", "style" => "danger"]],
    ]], JSON_UNESCAPED_UNICODE);
    $edited = $promptId > 0 ? bot("editMessageText", [
        "chat_id" => $userId, "message_id" => $promptId,
        "text" => $text, "reply_markup" => $markup,
    ]) : null;
    if (!$edited || empty($edited["ok"])) {
        $res = bot("sendMessage", ["chat_id" => $userId,
            "text" => $text, "reply_markup" => $markup]);
        if (!empty($res["ok"])) {
            try {
                $db->prepare("UPDATE anon_sticker_add_state SET prompt_message_id = ? WHERE user_id = ?")
                    ->execute([(int)($res["result"]["message_id"] ?? 0),
                        $userId]);
            } catch (Exception $e) {
            }
        }
    }
}
function anonMediaKind($msg)
{
    foreach (["photo", "video", "animation", "document", "sticker",
              "voice", "audio", "video_note", "poll", "contact",
              "location", "dice"] as $k) {
        if (!empty($msg[$k])) return $k;
    }
    return "";
}
function anonRegisterGroup($chat, $status = null)
{
    global $db;
    if (!is_array($chat)) return;
    $type = (string)($chat["type"] ?? "");
    if ($type !== "group" && $type !== "supergroup") return;
    $id = (int)($chat["id"] ?? 0);
    if ($id === 0) return;
    ensureEdit56Tables();
    // Edit 57: photo.php?chat= only serves known_chats groups,
    // so registering here too is what makes the group avatar
    // load for groups learned via my_chat_member alone.
    recordKnownChat($chat);
    try {
        if ($status === null) {
            $db->prepare("INSERT INTO anon_groups (chat_id, title, username, type, last_seen_at, joined_at) VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(chat_id) DO UPDATE SET title = excluded.title, username = excluded.username, type = excluded.type, last_seen_at = excluded.last_seen_at")
                ->execute([$id, (string)($chat["title"] ?? ""),
                    (string)($chat["username"] ?? ""), $type,
                    time(), time()]);
        } else {
            $db->prepare("INSERT INTO anon_groups (chat_id, title, username, type, bot_status, checked_at, last_seen_at, joined_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(chat_id) DO UPDATE SET title = excluded.title, username = excluded.username, type = excluded.type, bot_status = excluded.bot_status, checked_at = excluded.checked_at, last_seen_at = excluded.last_seen_at")
                ->execute([$id, (string)($chat["title"] ?? ""),
                    (string)($chat["username"] ?? ""), $type,
                    (string)$status, time(), time(), time()]);
        }
    } catch (Exception $e) {
    }
}
// Capture one group message (webhook message / edited_message).
// Service messages (join/leave/pin notices with no text/media)
// are skipped. INSERT OR REPLACE keeps edits fresh.
function anonCaptureMessage($msg, $fallbackSenderId = 0,
    $fallbackSenderName = "")
{
    global $db;
    if (!is_array($msg) || !is_array($msg["chat"] ?? null)) return;
    $chat = $msg["chat"];
    $type = (string)($chat["type"] ?? "");
    if ($type !== "group" && $type !== "supergroup") return;
    $chatId = (int)($chat["id"] ?? 0);
    $msgId = (int)($msg["message_id"] ?? 0);
    if ($chatId === 0 || $msgId === 0) return;
    $text = (string)($msg["text"] ?? $msg["caption"] ?? "");
    $kind = anonMediaKind($msg);
    if ($text === "" && $kind === "") return;
    ensureEdit56Tables();
    anonRegisterGroup($chat);
    $from = is_array($msg["from"] ?? null) ? $msg["from"] : [];
    $senderId = (int)($from["id"] ?? 0);
    $senderName = trim((string)($from["first_name"] ?? "")
        . (!empty($from["last_name"]) ? " " . $from["last_name"] : ""));
    $senderUsername = (string)($from["username"] ?? "");
    if ($senderId === 0 && is_array($msg["sender_chat"] ?? null)) {
        // Anonymous group admin: Telegram sends sender_chat.
        $senderId = (int)($msg["sender_chat"]["id"] ?? 0);
        $senderName = (string)($msg["sender_chat"]["title"] ?? "");
        $senderUsername = (string)($msg["sender_chat"]["username"] ?? "");
    }
    // Edit 62 — bot senders are captured like everyone else
    // (there is deliberately NO is_bot filter here); the flag
    // only drives the 🤖 ربات label. Own-bot sends recorded
    // at send time may lack `from` in odd result shapes, so
    // the recorder passes the sending bot's id as fallback.
    $senderIsBot = !empty($from["is_bot"]) ? 1 : 0;
    if ($senderId === 0 && (int)$fallbackSenderId > 0) {
        $senderId = (int)$fallbackSenderId;
        $senderIsBot = 1;
        if ($senderName === "") {
            $senderName = (string)$fallbackSenderName;
        }
    }
    $sticker62 = ($kind === "sticker"
        && is_array($msg["sticker"] ?? null)) ? $msg["sticker"] : [];
    $stickerEmoji62 = (string)($sticker62["emoji"] ?? "");
    $stickerAnimated62 = !empty($sticker62["is_animated"]) ? 1 : 0;
    $stickerVideo62 = !empty($sticker62["is_video"]) ? 1 : 0;
    // Edit 57: the sender must be in known_users or photo.php
    // refuses their profile photo (its allowlist) and the
    // avatar falls back to a letter. index.php already
    // remembers webhook senders; doing it here too covers
    // edited messages and any future capture path.
    if (!empty($from["id"])) rememberUser($from);
    $media57 = forMediaPayload($msg);
    $fileId57 = ($media57 && ($media57["kind"] ?? "") === "media")
        ? (string)$media57["file_id"] : "";
    // Edit 61 — display thumb + few-hours TTL for photo/sticker.
    $thumb61 = anonMediaThumbFileId($msg, $kind);
    $expires61 = in_array($kind, ["photo", "sticker", "animation", "document"], true)
        ? (int)($msg["date"] ?? time()) + ANON_MEDIA_TTL : 0;
    $entities57 = [];
    if ($media57 && ($media57["kind"] ?? "") === "media") {
        $entities57 = $media57["caption_entities"] ?? [];
    } elseif ($media57 && ($media57["kind"] ?? "") === "text") {
        $entities57 = $media57["entities"] ?? [];
    }
    // Edit 67 — forwarded-from (forward_origin is the
    // current Bot API shape; forward_from* the legacy one).
    $fwdName67 = "";
    $fwdId67 = 0;
    $fo67 = is_array($msg["forward_origin"] ?? null)
        ? $msg["forward_origin"] : [];
    if (!empty($fo67["sender_user"])) {
        $fu67 = $fo67["sender_user"];
        $fwdId67 = (int)($fu67["id"] ?? 0);
        $fwdName67 = trim((string)($fu67["first_name"] ?? "")
            . (!empty($fu67["last_name"])
                ? " " . $fu67["last_name"] : ""));
    } elseif (!empty($fo67["sender_chat"])) {
        $fwdId67 = (int)($fo67["sender_chat"]["id"] ?? 0);
        $fwdName67 = (string)($fo67["sender_chat"]["title"] ?? "");
    } elseif (!empty($fo67["sender_user_name"])) {
        $fwdName67 = (string)$fo67["sender_user_name"];
    } elseif (!empty($msg["forward_from"])) {
        $fu67 = $msg["forward_from"];
        $fwdId67 = (int)($fu67["id"] ?? 0);
        $fwdName67 = trim((string)($fu67["first_name"] ?? "")
            . (!empty($fu67["last_name"])
                ? " " . $fu67["last_name"] : ""));
    } elseif (!empty($msg["forward_from_chat"])) {
        $fwdId67 = (int)($msg["forward_from_chat"]["id"] ?? 0);
        $fwdName67 = (string)(
            $msg["forward_from_chat"]["title"] ?? "");
    } elseif (!empty($msg["forward_sender_name"])) {
        $fwdName67 = (string)$msg["forward_sender_name"];
    }
    try {
        $db->prepare("INSERT OR REPLACE INTO anon_group_messages (chat_id, message_id, sender_id, sender_name, sender_username, text, reply_to_message_id, media_kind, date, media_file_id, entities_json, thumb_file_id, media_expires_at, sender_is_bot, sticker_emoji, sticker_animated, sticker_video, forward_from_name, forward_from_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)")
            ->execute([$chatId, $msgId, $senderId, $senderName,
                $senderUsername, $text,
                (int)($msg["reply_to_message"]["message_id"] ?? 0),
                $kind, (int)($msg["date"] ?? time()), $fileId57,
                $entities57 ? json_encode($entities57,
                    JSON_UNESCAPED_UNICODE) : "", $thumb61, $expires61,
                $senderIsBot, $stickerEmoji62,
                $stickerAnimated62, $stickerVideo62,
                $fwdName67, $fwdId67]);
        if ($msgId % 50 === 0) anonMediaCleanup();
        // Edit 62: NO per-group count prune anymore (the old
        // newest-1000 cap deleted older history Ali wants to
        // scroll back through — چت ناشناس shows ALL captured
        // messages, paginated). Rows are text + file_ids only;
        // photo/sticker file_ids still expire via the TTL.
    } catch (Exception $e) {
    }
}
// The main bot's OWN sends never come back through its webhook,
// so jobs / anon send record them here directly (outgoing rows).
function anonCaptureBotMessage($chatId, $msgId, $text, $mediaKind = "",
    $senderId = null, $senderName = null, $mediaFileId = "")
{
    global $db;
    $chatId = (int)$chatId;
    $msgId = (int)$msgId;
    if ($chatId >= 0 || $msgId <= 0) return;
    ensureEdit56Tables();
    // Edit 57: relay sends are captured by the jobs too (with
    // the relay's own id/name), not only the main bot's — the
    // webhook copy, when it arrives, replaces the row with
    // Telegram's own sender data. This is also what lets
    // چت ناشناس delete an attacker's own message reliably.
    $sid = $senderId === null ? (int)BOT_ID : (int)$senderId;
    $sname = $senderName === null || $senderName === ""
        ? "اتکر اصلی" : (string)$senderName;
    try {
        $isMedia61 = ($mediaKind === "photo" || $mediaKind === "sticker");
        // Edit 62: INSERT OR IGNORE, never REPLACE — the
        // send-time recorder (anonRecordBotSend) usually lands
        // FIRST with the full Telegram message (real bot
        // name/username, reply target, sticker thumbnail +
        // emoji/type); this poorer job-side row must not
        // overwrite it. It still fills the gap when the
        // recorder could not run. A sticker's own file_id is
        // NOT stored as its thumb here (animated/video bytes
        // are not an image — that was the blank-sticker bug);
        // without the recorder row the UI shows the label.
        $db->prepare("INSERT OR IGNORE INTO anon_group_messages (chat_id, message_id, sender_id, sender_name, sender_username, text, reply_to_message_id, media_kind, date, media_file_id, entities_json, thumb_file_id, media_expires_at, sender_is_bot) VALUES (?, ?, ?, ?, '', ?, 0, ?, ?, ?, '', ?, ?, 1)")
            ->execute([$chatId, $msgId, $sid, $sname, (string)$text,
                (string)$mediaKind, time(), (string)$mediaFileId,
                $mediaKind === "photo" ? (string)$mediaFileId : "",
                $isMedia61 ? time() + ANON_MEDIA_TTL : 0]);
    } catch (Exception $e) {
    }
}
// Edit 62 — record OUR OWN bots' group sends at send time.
// Why bot messages were missing from چت ناشناس: capture had
// no is_bot filter, but Telegram never delivers other bots'
// messages (nor our own bots' sends) to the main bot's
// webhook, so only the paths that explicitly called
// anonCaptureBotMessage (anon send + spam/repeat jobs) ever
// appeared — enemy auto-replies, command answers, panel /
// notice messages and every other main/relay send were
// invisible. botWithToken()/botSendDocument()/
// botSendMediaFile() now hand every successful send result
// here; the result IS the full Telegram message, so it goes
// through the same capture as a webhook message (real bot
// name, 🤖 flag, sticker thumb/emoji/type, reply target).
// Honest limit: EXTERNAL bots' messages still cannot be
// seen at all (Bot API), and sends from before this edit
// are not retroactive.
function anonRecordBotSend($method, $res, $token = null)
{
    global $db;
    static $busy62 = false;
    if ($busy62 || !$db || !is_array($res) || empty($res["ok"])) return;
    static $methods62 = null;
    if ($methods62 === null) {
        $methods62 = array_flip([
            "sendMessage", "sendPhoto", "sendSticker",
            "sendAnimation", "sendVideo", "sendDocument",
            "sendVoice", "sendAudio", "sendVideoNote",
            "sendDice", "sendPoll", "sendContact",
            "sendLocation", "sendVenue", "sendMediaGroup",
            "copyMessage", "forwardMessage",
            "editMessageText", "editMessageCaption",
            "editMessageMedia",
        ]);
    }
    if (!isset($methods62[(string)$method])) return;
    $result = $res["result"] ?? null;
    if (!is_array($result)) return;
    // sendMediaGroup returns a LIST of messages.
    $msgs62 = isset($result["message_id"]) ? [$result] : $result;
    // The sending bot's id is the token's numeric prefix;
    // only the id is read, the token itself is never stored
    // or logged. Fallback for result shapes without `from`.
    $botId62 = 0;
    if (is_string($token) && preg_match('/^(\d+):/', $token, $m62)) {
        $botId62 = (int)$m62[1];
    }
    $busy62 = true;
    try {
        foreach ($msgs62 as $msg62) {
            if (!is_array($msg62)
                || empty($msg62["message_id"])
                || !is_array($msg62["chat"] ?? null)) continue;
            $type62 = (string)($msg62["chat"]["type"] ?? "");
            if ($type62 !== "group" && $type62 !== "supergroup") {
                continue;
            }
            anonCaptureMessage($msg62, $botId62,
                $botId62 === (int)BOT_ID ? "اتکر اصلی" : "ربات");
        }
    } catch (Throwable $e) {
        // Recording must never break the actual send path.
    }
    $busy62 = false;
}
// Whole-update capture, called from index.php BEFORE the
// fast-path/permission gates so ordinary group chatter (the
// bulk of history) is recorded too, not just commands.
function anonCaptureUpdate($update)
{
    if (!is_array($update)) return;
    if (is_array($update["my_chat_member"] ?? null)) {
        $m = $update["my_chat_member"];
        $status = (string)($m["new_chat_member"]["status"] ?? "");
        if ($status !== "") {
            anonRegisterGroup($m["chat"] ?? null, $status);
        }
    }
    // Edit 70 — درخواست عضویت: capture for the profile box
    // list (only arrives when join-by-request is on and the
    // bot can invite users).
    if (is_array($update["chat_join_request"] ?? null)) {
        $jr70 = $update["chat_join_request"];
        $jc70 = (int)($jr70["chat"]["id"] ?? 0);
        $jf70 = is_array($jr70["from"] ?? null)
            ? $jr70["from"] : [];
        $ju70 = (int)($jf70["id"] ?? 0);
        if ($jc70 !== 0 && $ju70 > 0) {
            ensureEdit56Tables();
            anonRegisterGroup($jr70["chat"] ?? null);
            if (!empty($jf70["id"])) rememberUser($jf70);
            try {
                global $db;
                $db->prepare("INSERT INTO anon_join_requests (chat_id, user_id, name, username, date, status) VALUES (?, ?, ?, ?, ?, 'pending') ON CONFLICT(chat_id, user_id) DO UPDATE SET name = excluded.name, username = excluded.username, date = excluded.date, status = 'pending'")
                    ->execute([$jc70, $ju70,
                        trim((string)($jf70["first_name"] ?? "")
                            . (!empty($jf70["last_name"])
                                ? " " . $jf70["last_name"] : "")),
                        (string)($jf70["username"] ?? ""),
                        (int)($jr70["date"] ?? time())]);
            } catch (Exception $e) {
            }
        }
    }
    foreach (["message", "edited_message"] as $k) {
        if (is_array($update[$k] ?? null)) {
            anonCaptureMessage($update[$k]);
        }
    }
    // Edit 61 — افزودن استیکر flow: stickers sent to the main
    // bot's PV while the add state is open.
    if (is_array($update["message"] ?? null)) {
        anonStickerAddCapture($update["message"]);
    }
}
// Main bot's status in a group, cached in anon_groups for
// 10 minutes (getChatMember verify). A transient API error
// keeps the last known status; only a definitive
// not-a-member/kicked/chat-not-found marks the bot out.
function anonBotStatus($chatId, $force = false)
{
    global $db;
    $chatId = (int)$chatId;
    ensureEdit56Tables();
    $row = null;
    try {
        $stmt = $db->prepare("SELECT * FROM anon_groups WHERE chat_id = ?");
        $stmt->execute([$chatId]);
        $row = $stmt->fetch(PDO::FETCH_ASSOC) ?: null;
    } catch (Exception $e) {
    }
    if (!$force && $row && ($row["bot_status"] ?? "") !== ""
        && (time() - (int)($row["checked_at"] ?? 0)) < 600) {
        return (string)$row["bot_status"];
    }
    $res = bot("getChatMember",
        ["chat_id" => $chatId, "user_id" => (int)BOT_ID]);
    if (!empty($res["ok"]) && !empty($res["result"]["status"])) {
        $status = (string)$res["result"]["status"];
        try {
            $db->prepare("INSERT INTO anon_groups (chat_id, bot_status, checked_at, last_seen_at) VALUES (?, ?, ?, ?) ON CONFLICT(chat_id) DO UPDATE SET bot_status = excluded.bot_status, checked_at = excluded.checked_at")
                ->execute([$chatId, $status, time(), time()]);
        } catch (Exception $e) {
        }
        return $status;
    }
    $desc = strtolower((string)($res["description"] ?? ""));
    if (strpos($desc, "not a member") !== false
        || strpos($desc, "chat not found") !== false
        || strpos($desc, "kicked") !== false
        || strpos($desc, "user not found") !== false
        || strpos($desc, "bot was kicked") !== false) {
        try {
            $db->prepare("INSERT INTO anon_groups (chat_id, bot_status, checked_at, last_seen_at) VALUES (?, 'left', ?, ?) ON CONFLICT(chat_id) DO UPDATE SET bot_status = 'left', checked_at = excluded.checked_at")
                ->execute([$chatId, time(), time()]);
        } catch (Exception $e) {
        }
        return "left";
    }
    // Transient failure: trust the registry (known_chats only
    // ever held groups the bot actually saw messages in).
    if ($row && ($row["bot_status"] ?? "") !== "") {
        return (string)$row["bot_status"];
    }
    return $row ? "member" : "";
}
function anonGroupRow($chatId)
{
    global $db;
    ensureEdit56Tables();
    try {
        $stmt = $db->prepare("SELECT * FROM anon_groups WHERE chat_id = ?");
        $stmt->execute([(int)$chatId]);
        return $stmt->fetch(PDO::FETCH_ASSOC) ?: null;
    } catch (Exception $e) {
        return null;
    }
}
// Group list for چت ناشناس: ONLY groups the main bot is in
// (registry + getChatMember verify), never the self's dialogs.
function anonIsAttackerId($senderId)
{
    return in_array((int)$senderId, anonAttackerIds(), true);
}
function anonGroupsList()
{
    global $db;
    ensureEdit56Tables();
    $rows = [];
    try {
        $rows = $db->query("SELECT * FROM anon_groups ORDER BY last_seen_at DESC")
            ->fetchAll(PDO::FETCH_ASSOC) ?: [];
    } catch (Exception $e) {
    }
    $out = [];
    $refreshed = 0;
    foreach ($rows as $r) {
        $cid = (int)$r["chat_id"];
        $status = anonBotStatus($cid);
        if (!in_array($status,
                ["creator", "administrator", "member", "restricted"],
                true)) {
            continue;
        }
        $title = (string)($r["title"] ?? "");
        $username = (string)($r["username"] ?? "");
        $members = (int)($r["member_count"] ?? 0);
        // Refresh title/member count when stale or unknown,
        // capped so a long list never hammers the API.
        if ($refreshed < 3 && ($members === 0 || $title === ""
            || (time() - (int)($r["checked_at"] ?? 0)) > 3600)) {
            $refreshed++;
            $chat = bot("getChat", ["chat_id" => $cid]);
            if (!empty($chat["ok"]) && !empty($chat["result"]["id"])) {
                $title = (string)($chat["result"]["title"] ?? $title);
                $username = (string)($chat["result"]["username"] ?? $username);
                $cnt = bot("getChatMemberCount", ["chat_id" => $cid]);
                if (!empty($cnt["ok"])) $members = (int)($cnt["result"] ?? 0);
                try {
                    $db->prepare("UPDATE anon_groups SET title = ?, username = ?, member_count = ? WHERE chat_id = ?")
                        ->execute([$title, $username, $members, $cid]);
                } catch (Exception $e) {
                }
            }
        }
        $out[] = [
            "id" => $cid,
            "title" => $title !== "" ? $title : ("ID: " . $cid),
            "username" => $username,
            "members" => $members > 0 ? $members : null,
            // Edit 57: real group photo via the main-bot proxy
            // (was null — the row/head avatar was always a letter).
            "photo" => "photo.php?chat=" . $cid,
            "is_admin" => in_array($status,
                ["creator", "administrator"], true),
            "bot_status" => $status,
        ];
    }
    return $out;
}
function anonHistory($chatId, $afterId, $query = "",
    $beforeId = 0, $limit = 0)
{
    global $db;
    $chatId = (int)$chatId;
    $afterId = (int)$afterId;
    $beforeId = (int)$beforeId;
    // Edit 62: page size only — there is NO total cap. The
    // mini app loads the latest page, then older pages via
    // before_id as Ali scrolls up, until has_more_older is
    // false: ALL captured messages are reachable.
    $limit = (int)$limit;
    if ($limit <= 0) $limit = 150;
    if ($limit > 500) $limit = 500;
    $row = anonGroupRow($chatId);
    if (!$row) {
        return ["ok" => false,
            "error" => "این گروه رو ربات اصلی نمی‌شناسه — اول ربات اصلی رو توی گروه ادمین کن."];
    }
    $status = anonBotStatus($chatId);
    if (in_array($status, ["left", "kicked"], true)) {
        return ["ok" => false,
            "error" => "ربات اصلی دیگه توی این گروه نیست."];
    }
    ensureEdit56Tables();
    // Edit 92 speed: media cleanup was a full UPDATE on EVERY
    // history poll; run it at most every 10 min per process
    // host (state file next to DB, best-effort).
    static $cleanup92 = 0;
    if (time() - $cleanup92 > 600) {
        $cleanup92 = time();
        anonMediaCleanup();
    }
    anonRefreshMemberRoles($chatId);
    $rows = [];
    $hasMoreOlder62 = false;
    $hasMoreAfter62 = false;
    $total62 = 0;
    try {
        $query = trim((string)$query);
        $like = null;
        $where62 = "chat_id = ?";
        $args62 = [$chatId];
        if ($query !== "") {
            // Edit 61 — search inside چت ناشناس (text or sender).
            $like = "%" . str_replace(["\\", "%", "_"],
                ["\\\\", "\\%", "\\_"], $query) . "%";
            $where62 .= " AND (text LIKE ? ESCAPE '\\'"
                . " OR sender_name LIKE ? ESCAPE '\\'"
                . " OR sender_username LIKE ? ESCAPE '\\')";
            $args62 = array_merge($args62, [$like, $like, $like]);
        }
        // Edit 92 speed: COUNT(*) over the whole chat on every
        // 2s poll was pure overhead; only first page / search
        // needs the total.
        if ($afterId <= 0 || $query !== "") {
            $stmt = $db->prepare("SELECT COUNT(*) FROM anon_group_messages WHERE " . $where62);
            $stmt->execute($args62);
            $total62 = (int)($stmt->fetchColumn() ?: 0);
        }
        // Fetch limit+1 to know whether another page exists.
        $fetch62 = $limit + 1;
        if ($afterId > 0 && $beforeId <= 0) {
            $stmt = $db->prepare("SELECT * FROM anon_group_messages WHERE " . $where62 . " AND message_id > ? ORDER BY message_id ASC LIMIT " . $fetch62);
            $stmt->execute(array_merge($args62, [$afterId]));
            $rows = $stmt->fetchAll(PDO::FETCH_ASSOC) ?: [];
            if (count($rows) > $limit) {
                $hasMoreAfter62 = true;
                $rows = array_slice($rows, 0, $limit);
            }
        } else {
            // Latest page, or the page older than before_id.
            $sql62 = "SELECT * FROM anon_group_messages WHERE "
                . $where62;
            if ($beforeId > 0) $sql62 .= " AND message_id < ?";
            $sql62 .= " ORDER BY message_id DESC LIMIT " . $fetch62;
            $stmt = $db->prepare($sql62);
            $stmt->execute($beforeId > 0
                ? array_merge($args62, [$beforeId]) : $args62);
            $rows = $stmt->fetchAll(PDO::FETCH_ASSOC) ?: [];
            if (count($rows) > $limit) {
                $hasMoreOlder62 = true;
                $rows = array_slice($rows, 0, $limit);
            }
            $rows = array_reverse($rows);
        }
    } catch (Exception $e) {
    }
    $messages = [];
    $lastId = $afterId;
    $attackerIds57 = anonAttackerIds();
    $roleMap61 = anonMemberRoleMap($chatId);
    foreach ($rows as $r) {
        $mid = (int)$r["message_id"];
        if ($mid > $lastId) $lastId = $mid;
        $messages[] = [
            "id" => $mid,
            "sender_id" => (int)$r["sender_id"],
            "sender_name" => (string)($r["sender_name"] ?? ""),
            "sender_username" => (string)($r["sender_username"] ?? ""),
            // Edit 57: the avatar photo (main-bot proxy URL).
            // Missing this field was the broken-profile bug.
            "sender_photo" => anonSenderPhotoUrl((int)$r["sender_id"], $attackerIds57),
            "text" => (string)($r["text"] ?? ""),
            // Edit 70 — link entities: attacker messages sent
            // with HTML carry text_link (hidden URL) entities;
            // without these the link was invisible/not blue.
            // Offsets are UTF-16 = JS string indexes.
            "entities" => anonLinkEntities(
                (string)($r["entities_json"] ?? "")),
            "media_kind" => (string)($r["media_kind"] ?? ""),
            // Edit 61 — small photo/sticker thumbnail (proxy URL,
            // null after the few-hours TTL) + مالک/مدیر label.
            "media_url" => anonMediaUrl($chatId, $mid, $r),
            // Edit 62 — 🤖 ربات label + sticker type/emoji so
            // every sticker renders (thumb or labelled
            // placeholder, never blank). Attacker rows from
            // before the flag existed still count as bots.
            "sender_is_bot" => !empty($r["sender_is_bot"])
                || in_array((int)$r["sender_id"],
                    $attackerIds57, true),
            "sticker_emoji" => (string)($r["sticker_emoji"] ?? ""),
            "sticker_animated" => !empty($r["sticker_animated"]),
            "sticker_video" => !empty($r["sticker_video"]),
            "sender_role" => $roleMap61[(int)$r["sender_id"]]["role"] ?? "",
            "sender_role_label" => $roleMap61[(int)$r["sender_id"]]["label"] ?? "",
            "forward_from_name" =>
                (string)($r["forward_from_name"] ?? ""),
            "forward_from_id" =>
                (int)($r["forward_from_id"] ?? 0),
            "is_forwarded" =>
                !empty($r["forward_from_name"])
                || !empty($r["forward_from_id"]),
            "reply_to_id" => (int)($r["reply_to_message_id"] ?? 0),
            "time" => (int)($r["date"] ?? 0),
            // Out = any attacker (main or relay), so the UI
            // can offer حذف on the attacker's own messages.
            "out" => in_array((int)$r["sender_id"], $attackerIds57, true),
        ];
    }
    $data = ["messages" => $messages, "last_id" => $lastId,
        "first_id" => $messages ? (int)$messages[0]["id"] : 0,
        "has_more_older" => $hasMoreOlder62,
        "has_more_after" => $hasMoreAfter62,
        "total" => $total62,
        "group_id" => $chatId,
        // Edit 57: a long operation running in this group —
        // the mini app shows its لغو عملیات button from this.
        "op_running" => in_array($chatId, getActiveOpChats(), true),
        "is_admin" => in_array($status,
            ["creator", "administrator"], true)];
    if ($afterId === 0 && !$messages) {
        $data["empty_note"] = "هنوز پیامی ثبت نشده — پیام‌های گروه از وقتی ربات اصلی ادمین شده اینجا ثبت می‌شن. پیام‌های قبل از اون رو ربات نمی‌تونه ببینه.";
    }
    return ["ok" => true, "data" => $data];
}
// Spawn spam_job.php exactly like the .spam command does
// (detached, per-chat lock already probed by the caller).
function spawnSpamJob($chatId, $replyTo, $count, $text, $mode,
    $extra, $commanderId, $useHtml, $opMsgId, $ownerMsgId)
{
    $job = __DIR__ . "/spam_job.php";
    $cmd = "nohup php " . escapeshellarg($job)
        . " " . escapeshellarg((string)(int)$chatId)
        . " " . escapeshellarg((string)(int)$replyTo)
        . " " . escapeshellarg((string)(int)$count)
        . " " . escapeshellarg(base64_encode((string)$text))
        . " " . escapeshellarg((string)$mode)
        . " " . escapeshellarg(base64_encode((string)$extra))
        . " " . escapeshellarg((string)(int)$commanderId)
        . " " . escapeshellarg($useHtml ? "1" : "0")
        . " " . escapeshellarg((string)(int)$opMsgId)
        . " " . escapeshellarg((string)(int)$ownerMsgId)
        . " > /dev/null 2>&1 &";
    shell_exec($cmd);
}
function spawnRepeatJob($chatId, $userId, $username, $firstName,
    $count, $replyTo, $commanderId, $random, $opMsgId, $ownerMsgId)
{
    $job = __DIR__ . "/repeat_job.php";
    $cmd = "nohup php " . escapeshellarg($job)
        . " " . escapeshellarg((string)(int)$chatId)
        . " " . escapeshellarg((string)(int)$userId)
        . " " . escapeshellarg((string)$username)
        . " " . escapeshellarg((string)$firstName)
        . " " . escapeshellarg((string)(int)$count)
        . " " . escapeshellarg((string)(int)$replyTo)
        . " " . escapeshellarg((string)(int)$commanderId)
        . " " . escapeshellarg($random ? "1" : "0")
        . " " . escapeshellarg((string)(int)$opMsgId)
        . " " . escapeshellarg((string)(int)$ownerMsgId)
        . " > /dev/null 2>&1 &";
    shell_exec($cmd);
}
// چت ناشناس send — every mode runs on attacker infra, never
// the self. chat/photo/sticker = ONE main-bot message (Ali's
// rule: single chat message = main attacker only);
// اسپم/تکرار/دشمن/تکرار دشمن/فور = detached jobs split among
// ALL active attackers (quota plan in the jobs), cancellable
// from here (mode=cancel, same stop flag as the PV Cancel
// button) and from the op-started notice; delete removes an
// attacker's OWN message (main or relay) from the group.
function anonSend($requesterId, $payload)
{
    global $db;
    $requesterId = (int)$requesterId;
    $payload = is_array($payload) ? $payload : [];
    // Edit 64 — attacker options belong to the ATTACKER only.
    // A self-account chat (account_id set, not "attacker") may
    // never run spam/for/etc. through this path; normal chat
    // for self accounts goes via anon_self_send (queued to
    // that account's own self process).
    $acct64 = $payload["account_id"] ?? "attacker";
    if ((string)$acct64 !== "attacker" && (string)$acct64 !== ""
        && (int)$acct64 !== 0) {
        return ["ok" => false,
            "error" => "گزینه‌های اتکر (اسپم/فور/…) فقط برای اتکره — این اکانت سلفه، فقط چت معمولی داره."];
    }
    $chatId = (int)($payload["group_id"] ?? 0);
    $mode = (string)($payload["mode"] ?? "chat");
    $text = mb_substr(trim((string)($payload["text"] ?? "")), 0, 4096);
    $replyTo = (int)($payload["reply_to_id"] ?? 0);
    $count = (int)($payload["count"] ?? 0);
    $longModes = ["spam", "repeat", "enemy", "enemy_repeat", "for"];
    if ($chatId >= 0
        || !in_array($mode, array_merge(["chat", "cancel", "delete",
            "photo", "sticker"], $longModes), true)) {
        return ["ok" => false,
            "error" => "درخواست چت ناشناس نامعتبره — گروه/متن/تعداد رو چک کن."];
    }
    if (in_array($mode, $longModes, true)
        && ($count < 5 || $count > 1000)) {
        return ["ok" => false,
            "error" => "تعداد باید بین ۵ تا ۱۰۰۰ باشه."];
    }
    if (($mode === "chat" || $mode === "spam") && $text === "") {
        return ["ok" => false, "error" => "اول پیام رو بنویس."];
    }
    if ($mode === "for" && $replyTo <= 0 && $text === "") {
        return ["ok" => false,
            "error" => "برای فور روی یه پیام بزن تا انتخاب بشه، یا متن رو بنویس."];
    }
    $row = anonGroupRow($chatId);
    if (!$row) {
        return ["ok" => false,
            "error" => "این گروه رو ربات اصلی نمی‌شناسه — اول ربات اصلی رو توی گروه ادمین کن."];
    }
    // Cancel works even if the main bot has since left: it only
    // sets the per-chat stop flag the job checks every turn —
    // exactly the normal command's Cancel flow.
    if ($mode === "cancel") {
        requestLongOperationStop($chatId);
        return ["ok" => true, "text" => "عملیات لغو شد",
            "data" => ["ok" => true, "mode" => "cancel",
                "cancelled" => true, "group_id" => $chatId]];
    }
    $status = anonBotStatus($chatId);
    if (in_array($status, ["left", "kicked"], true)) {
        return ["ok" => false,
            "error" => "ربات اصلی دیگه توی این گروه نیست."];
    }
    // Target (تکرار/دشمن/تکرار دشمن): explicit payload, else
    // the sender of the replied-to captured message.
    $targetId = (int)($payload["target_id"] ?? 0);
    $targetUsername = ltrim(trim((string)($payload["target_username"] ?? "")), "@");
    $targetName = "";
    $srcRow = null;
    if ($replyTo > 0) {
        try {
            $stmt = $db->prepare("SELECT * FROM anon_group_messages WHERE chat_id = ? AND message_id = ?");
            $stmt->execute([$chatId, $replyTo]);
            $srcRow = $stmt->fetch(PDO::FETCH_ASSOC) ?: null;
            if ($srcRow) {
                if ($targetId <= 0) $targetId = (int)$srcRow["sender_id"];
                if ($targetUsername === "") {
                    $targetUsername = (string)($srcRow["sender_username"] ?? "");
                }
                $targetName = (string)($srcRow["sender_name"] ?? "");
            }
        } catch (Exception $e) {
        }
    }
    if ($mode === "delete") {
        $delId = (int)($payload["message_id"] ?? $replyTo);
        if ($delId <= 0) {
            return ["ok" => false,
                "error" => "اول روی پیام اتکر بزن تا انتخاب بشه."];
        }
        $delRow = null;
        try {
            $stmt = $db->prepare("SELECT * FROM anon_group_messages WHERE chat_id = ? AND message_id = ?");
            $stmt->execute([$chatId, $delId]);
            $delRow = $stmt->fetch(PDO::FETCH_ASSOC) ?: null;
        } catch (Exception $e) {
        }
        if (!$delRow) {
            return ["ok" => false,
                "error" => "این پیام توی تاریخچه چت ناشناس نیست — نمی‌تونم حذفش کنم."];
        }
        $senderId = (int)$delRow["sender_id"];
        if (!anonIsAttackerId($senderId)) {
            return ["ok" => false,
                "error" => "فقط پیام خود اتکرها رو می‌تونی از چت ناشناس حذف کنی."];
        }
        // Delete with the SENDER's own token first (a relay can
        // always delete its own message); the main bot (group
        // admin) is the fallback.
        $res = null;
        if ($senderId !== (int)BOT_ID) {
            foreach (getAllBotTokens() as $tk) {
                if ((int)($tk["bot_id"] ?? 0) === $senderId
                    && !empty($tk["token"])) {
                    $res = botWithToken($tk["token"], "deleteMessage",
                        ["chat_id" => $chatId, "message_id" => $delId]);
                    break;
                }
            }
        }
        if (!$res || empty($res["ok"])) {
            $res = bot("deleteMessage",
                ["chat_id" => $chatId, "message_id" => $delId]);
        }
        if (empty($res["ok"])) {
            return ["ok" => false,
                "error" => "پیام حذف نشد — شاید قدیمیه (بیش از ۴۸ ساعت) یا ربات اصلی ادمین نیست."];
        }
        try {
            $db->prepare("DELETE FROM anon_group_messages WHERE chat_id = ? AND message_id = ?")
                ->execute([$chatId, $delId]);
        } catch (Exception $e) {
        }
        return ["ok" => true, "text" => "پیام حذف شد",
            "data" => ["ok" => true, "mode" => "delete",
                "deleted_id" => $delId, "group_id" => $chatId]];
    }
    if ($mode === "chat" || $mode === "photo" || $mode === "sticker") {
        return anonSendSingle($chatId, $mode, $text, $replyTo, $payload, $requesterId);
    }
    // Long modes share the per-chat operation lock with
    // .spam/.تکرار/.فور — one operation per group at a time.
    $probe = acquireLongOperationLock($chatId);
    if ($probe === false) {
        return ["ok" => false,
            "error" => "توی این گپ یه عملیات دیگه در حال اجراست. اول متوقفش کن."];
    }
    releaseLongOperationLock($probe);
    if (!getActiveSenders($chatId, $requesterId)) {
        return ["ok" => false,
            "error" => "همه اتکرها برای این گروه یا برای تو خاموش هستن — اول از بخش گروه‌ها یا دسترسی‌ها یکی رو روشن کن."];
    }
    $started = function ($label) use ($requesterId, $count, $chatId, $mode) {
        $op = notifyOpStarted($requesterId, $label, $count, "", $chatId);
        return $op;
    };
    $doneData = ["ok" => true, "mode" => $mode, "count" => $count,
        "group_id" => $chatId, "op_running" => true,
        "cancellable" => true];
    if ($mode === "spam") {
        $op = $started("اسپم چت ناشناس");
        spawnSpamJob($chatId, $replyTo, $count, $text, "text", "",
            $requesterId, false, $op["commander"], $op["owner"]);
        return ["ok" => true, "text" => "اسپم شروع شد",
            "data" => $doneData];
    }
    if (in_array($mode, ["repeat", "enemy", "enemy_repeat"], true)) {
        if ($targetId <= 0 && $targetUsername === "") {
            return ["ok" => false,
                "error" => "اول روی پیام طرف بزن تا انتخاب بشه."];
        }
        if ($mode === "enemy" && $targetId > 0) {
            // دشمن on the ATTACKER side: the main bot's enemy
            // list (auto-reply + scheduled spam), not the self's.
            // تکرار دشمن only repeats on them (like .تکرار دشمن),
            // it does not add them to the enemy list.
            addEnemy($targetId, $targetUsername,
                $targetName !== "" ? $targetName : "Unknown",
                $requesterId);
        }
        $label = $mode === "enemy" ? "دشمن چت ناشناس"
            : ($mode === "enemy_repeat" ? "تکرار دشمن چت ناشناس"
                : "تکرار چت ناشناس");
        if ($text !== "") {
            // Typed text repeated with a real tag on the target.
            $mention = $targetUsername !== ""
                ? "@" . $targetUsername
                : '<a href="tg://user?id=' . $targetId . '">'
                    . htmlspecialchars($targetName !== ""
                        ? $targetName : "کاربر", ENT_QUOTES, "UTF-8")
                    . "</a>";
            $html = htmlspecialchars($text, ENT_QUOTES, "UTF-8")
                . "\n" . $mention;
            $op = $started($label);
            spawnSpamJob($chatId, $replyTo, $count, $html, "text",
                "", $requesterId, true, $op["commander"], $op["owner"]);
        } else {
            if (!getEnemyTexts()) {
                return ["ok" => false,
                    "error" => "هنوز متنی ثبت نشده — اول از بخش متن‌ها متن اضافه کن."];
            }
            $op = $started($label);
            spawnRepeatJob($chatId, $targetId, $targetUsername,
                $targetName !== "" ? $targetName : "Unknown",
                $count, $replyTo, $requesterId,
                $mode !== "repeat", $op["commander"], $op["owner"]);
        }
        return ["ok" => true,
            "text" => $mode === "enemy" ? "دشمن شروع شد"
                : ($mode === "enemy_repeat" ? "تکرار دشمن شروع شد"
                    : "تکرار شروع شد"),
            "data" => $doneData];
    }
    // فور: the selected message re-sent N times by ALL
    // attackers. Media goes by captured file_id (Edit 57
    // capture, or a one-off forward-capture for older rows);
    // only when no file_id can be captured does it fall back
    // to main-bot copyMessage, and the job report says so.
    if ($replyTo > 0 && $srcRow) {
        $kind = (string)($srcRow["media_kind"] ?? "");
        $entities = json_decode((string)($srcRow["entities_json"] ?? ""),
            true);
        $entities = is_array($entities) ? $entities : [];
        $forPayload = null;
        if ($kind !== "" && !empty($srcRow["media_file_id"])) {
            $forPayload = ["kind" => "media", "media_kind" => $kind,
                "file_id" => (string)$srcRow["media_file_id"],
                "caption" => (string)($srcRow["text"] ?? ""),
                "caption_entities" => $entities, "saved" => true];
        } elseif ($kind !== "") {
            $forPayload = captureForMedia($chatId, $replyTo,
                $requesterId);
            if ($forPayload === null) {
                $forPayload = ["kind" => "copy",
                    "from_chat_id" => $chatId,
                    "message_id" => $replyTo, "media_kind" => $kind,
                    "distribution_note" => "file_id مدیا گرفته نشد — کپی فقط با ربات اصلی انجام شد"];
            }
        } else {
            $forPayload = ["kind" => "text",
                "text" => (string)($srcRow["text"] ?? ""),
                "entities" => $entities, "media_kind" => ""];
        }
        $op = $started("فور چت ناشناس");
        spawnSpamJob($chatId, 0, $count,
            json_encode($forPayload, JSON_UNESCAPED_UNICODE),
            "for", "", $requesterId, false,
            $op["commander"], $op["owner"]);
    } elseif ($replyTo > 0) {
        // Selected message is not in the capture (deleted /
        // pre-capture): copyMessage is the only path left.
        $op = $started("فور چت ناشناس");
        spawnSpamJob($chatId, 0, $count,
            json_encode(["kind" => "copy",
                "from_chat_id" => $chatId, "message_id" => $replyTo,
                "media_kind" => "",
                "distribution_note" => "پیام توی تاریخچه نیست — کپی فقط با ربات اصلی انجام شد"],
                JSON_UNESCAPED_UNICODE),
            "for", "", $requesterId, false,
            $op["commander"], $op["owner"]);
    } else {
        $op = $started("فور چت ناشناس");
        spawnSpamJob($chatId, 0, $count, $text, "text", "",
            $requesterId, false, $op["commander"], $op["owner"]);
    }
    return ["ok" => true, "text" => "فور شروع شد",
        "data" => $doneData];
}
// One main-bot message from چت ناشناس: text, photo or sticker.
// Photo/sticker arrive as base64 media_data (file picker in
// the mini app), a media_file_id, or (sticker) a saved-sticker
// number. Caption = the composer text; reply_to is honoured.
function anonSendSingle($chatId, $mode, $text, $replyTo, $payload, $requesterId = 0)
{
    $data = ["chat_id" => $chatId];
    if ($replyTo > 0) {
        $data["reply_to_message_id"] = $replyTo;
        $data["allow_sending_without_reply"] = true;
    }
    $res = null;
    $mediaKind = "";
    if ($mode === "chat") {
        $data["text"] = $text;
        $res = bot("sendMessage", $data);
    } else {
        $isPhoto = $mode === "photo";
        $mediaKind = $isPhoto ? "photo" : "sticker";
        $method = $isPhoto ? "sendPhoto" : "sendSticker";
        $field = $isPhoto ? "photo" : "sticker";
        $fileId = trim((string)($payload["media_file_id"] ?? ""));
        // Edit 61 — a saved sticker from the mini-app grid: only
        // the owner's own row resolves (file_id never client-side).
        if (!$isPhoto && $fileId === ""
            && (int)($payload["sticker_id"] ?? 0) > 0) {
            global $db;
            ensureEdit56Tables();
            try {
                $stmt61 = $db->prepare("SELECT file_id FROM anon_user_stickers WHERE id = ? AND user_id = ?");
                $stmt61->execute([(int)$payload["sticker_id"],
                    (int)$requesterId]);
                $fileId = (string)($stmt61->fetchColumn() ?: "");
            } catch (Exception $e) {
            }
            if ($fileId === "") {
                return ["ok" => false,
                    "error" => "این استیکر توی استیکرهای تو نیست."];
            }
        }
        if (!$isPhoto && $fileId === ""
            && (int)($payload["sticker_number"] ?? 0) > 0) {
            $saved = getMediaByNumber("sticker",
                (int)$payload["sticker_number"]);
            $fileId = $saved ? (string)($saved["file_id"] ?? "") : "";
            if ($fileId === "") {
                return ["ok" => false,
                    "error" => "استیکر ذخیره‌شده با این شماره پیدا نشد."];
            }
        }
        if ($fileId !== "") {
            $data[$field] = $fileId;
            if ($isPhoto && $text !== "") $data["caption"] = $text;
            $res = bot($method, $data);
        } else {
            $raw = (string)($payload["media_data"] ?? "");
            if (strpos($raw, ",") !== false
                && stripos($raw, "data:") === 0) {
                $raw = substr($raw, strpos($raw, ",") + 1);
            }
            $bytes = base64_decode($raw, true);
            $maxBytes = $isPhoto ? 10 * 1024 * 1024 : 1024 * 1024;
            if ($bytes === false || $bytes === "") {
                return ["ok" => false, "error" => $isPhoto
                    ? "اول یه عکس انتخاب کن."
                    : "اول یه استیکر انتخاب کن."];
            }
            if (strlen($bytes) > $maxBytes) {
                return ["ok" => false, "error" => $isPhoto
                    ? "عکس بزرگه — حداکثر ۱۰ مگابایت."
                    : "استیکر بزرگه — حداکثر ۱ مگابایت."];
            }
            $name = basename((string)($payload["media_name"] ?? ""));
            $ext = strtolower(pathinfo($name, PATHINFO_EXTENSION));
            $allowed = $isPhoto
                ? ["jpg" => "image/jpeg", "jpeg" => "image/jpeg",
                   "png" => "image/png", "webp" => "image/webp"]
                : ["webp" => "image/webp",
                   "tgs" => "application/x-tgsticker",
                   "webm" => "video/webm"];
            if (!isset($allowed[$ext])) {
                return ["ok" => false, "error" => $isPhoto
                    ? "فرمت عکس باید jpg/png/webp باشه."
                    : "فرمت استیکر باید webp/tgs/webm باشه."];
            }
            $tmp = tempnam(sys_get_temp_dir(), "anon57_");
            if ($tmp === false
                || file_put_contents($tmp, $bytes) === false) {
                return ["ok" => false,
                    "error" => "فایل ذخیره نشد — دوباره تلاش کن."];
            }
            $fields = [];
            if ($replyTo > 0) {
                $fields["reply_to_message_id"] = $replyTo;
                $fields["allow_sending_without_reply"] = "true";
            }
            if ($isPhoto && $text !== "") $fields["caption"] = $text;
            $res = botSendMediaFile($method, $field, $chatId, $tmp,
                $name !== "" ? $name : ("anon." . $ext),
                $allowed[$ext], $fields);
            @unlink($tmp);
        }
    }
    if (!$res || empty($res["ok"])) {
        return ["ok" => false,
            "error" => "پیام ارسال نشد — ربات اصلی باید توی گروه باشه و اجازه ارسال داشته باشه."];
    }
    $mid = (int)($res["result"]["message_id"] ?? 0);
    $sentMedia = forMediaPayload(
        is_array($res["result"] ?? null) ? $res["result"] : []);
    anonCaptureBotMessage($chatId, $mid, $text, $mediaKind,
        null, null,
        ($sentMedia && ($sentMedia["kind"] ?? "") === "media")
            ? (string)$sentMedia["file_id"] : "");
    $sentMsg62 = is_array($res["result"] ?? null)
        ? $res["result"] : [];
    $sentSticker62 = is_array($sentMsg62["sticker"] ?? null)
        ? $sentMsg62["sticker"] : [];
    return ["ok" => true, "text" => "ارسال شد", "data" => [
        "ok" => true, "mode" => $mode,
        "message" => [
            "id" => $mid, "sender_id" => (int)BOT_ID,
            "sender_name" => "اتکر اصلی", "sender_username" => "",
            "sender_photo" => anonSenderPhotoUrl((int)BOT_ID),
            "sender_is_bot" => true,
            "text" => $text, "media_kind" => $mediaKind,
            // Edit 62: only when a displayable thumbnail was
            // captured — an animated/video sticker without
            // one gets the labelled placeholder, not a blank.
            "media_url" => (($mediaKind === "photo"
                || $mediaKind === "sticker")
                && anonMediaThumbFileId($sentMsg62, $mediaKind) !== "")
                ? "photo.php?anon_media=" . $chatId . ":" . $mid : null,
            "sticker_emoji" => (string)($sentSticker62["emoji"] ?? ""),
            "sticker_animated" => !empty($sentSticker62["is_animated"]),
            "sticker_video" => !empty($sentSticker62["is_video"]),
            "sender_role" => "", "sender_role_label" => "",
            "reply_to_id" => $replyTo, "time" => time(),
            "out" => true,
        ],
    ]];
}
// ---------------------------------------------------------------------
// Edit 64 — چت ناشناس accounts row: the attacker (default, as
// before) + every account that has a self. Selecting a self
// account lists ALL its dialogs (پیوی‌ها، بات‌ها، گروه‌ها with
// counts) and opens normal chat only — attacker options
// (اسپم/فور/…) exist ONLY on the attacker, enforced here and
// in anonSend. Self-account work is queued to that account's
// own self process (helper_actions mini_anon_* in its db,
// result panel_result_anon_* in the same db, nonce-matched).
// Self accounts are main-owner only; granted anon users keep
// the attacker only.
// ---------------------------------------------------------------------
function anonAccountsList($callerUid)
{
    $out = [[
        "id" => "attacker", "kind" => "attacker",
        "name" => "اتکر", "username" => "",
        // Edit 66: main bot profile photo via proxy.
        "photo" => "photo.php?bot=main", "alive" => true,
    ]];
    if (!isMainOwner($callerUid)) return $out;
    // Edit 68: main owner account NOT in the list (Ali) —
    // only attacker + subscriber selves.
    $seen = [];
    $add = function ($uid, $name, $username, $alive)
        use (&$out, &$seen) {
        $uid = (int)$uid;
        if ($uid <= 0 || isset($seen[$uid])) return;
        $seen[$uid] = true;
        $out[] = [
            "id" => $uid, "kind" => "self",
            "name" => trim((string)$name) !== ""
                ? (string)$name
                : ($username !== "" ? "@" . $username
                    : ("ID: " . $uid)),
            "username" => (string)$username,
            "photo" => "photo.php?user=" . $uid,
            "alive" => (bool)$alive,
        ];
    };
    foreach (selfAccountsList() as $a) {
        if ((int)($a["user_id"] ?? 0) === (int)OWNER_ID) continue;
        if (($a["status"] ?? "") !== "active") continue;
        $exp = (int)($a["expires_at"] ?? 0);
        if ($exp !== 0 && $exp <= time()) continue;
        $add($a["user_id"], $a["first_name"] ?? "",
            $a["username"] ?? "", !empty($a["alive"]));
    }
    return $out;
}
function anonSelfAccountAllowed($callerUid, $accountId)
{
    if (!isMainOwner($callerUid)) return false;
    foreach (anonAccountsList($callerUid) as $a) {
        if ((string)$a["id"] === (string)(int)$accountId
            && $a["kind"] === "self") return true;
    }
    return false;
}
function anonSelfDb($accountId)
{
    global $db;
    $accountId = (int)$accountId;
    if ($accountId === (int)OWNER_ID) return $db;
    try {
        $pdo = new PDO("sqlite:" . selfUserDbPath($accountId));
        $pdo->setAttribute(PDO::ATTR_ERRMODE,
            PDO::ERRMODE_EXCEPTION);
        ensureSelfbotSchema($pdo);
        return $pdo;
    } catch (Exception $e) {
        return null;
    }
}
// Queue mini_<action> into the account's own db; returns nonce.
function terorEncryptSecret89($plain, $nonce)
{
    // Edit 89: HMAC-keystream encrypt-then-MAC (bot token key);
    // plaintext password never stored in helper_actions.
    $key = hash("sha256", TOKEN, true);
    $ks = "";
    for ($i = 0; strlen($ks) < strlen($plain); $i++) {
        $ks .= hash_hmac("sha256", $nonce . chr($i), $key, true);
    }
    $ct = $plain ^ substr($ks, 0, strlen($plain));
    $mac = hash_hmac("sha256", $nonce . $ct, $key, true);
    return base64_encode($ct . $mac);
}
function anonQueueSelfAction($accountId, $action, $payload)
{
    $accountId = (int)$accountId;
    $pdo = anonSelfDb($accountId);
    if (!$pdo) return false;
    $payload = is_array($payload) ? $payload : [];
    // Edit 106 — idempotent queueing for سیو: the mini app
    // retries a slow/lost request with the same save_id; the
    // retry must return the SAME nonce instead of queueing a
    // second mini_anon_save row (duplicate sends to owners).
    $saveId106 = preg_replace('/[^A-Za-z0-9_-]/', '',
        (string)($payload["save_id"] ?? ""));
    $dedupeKey106 = ($saveId106 !== ""
            && in_array($action, ["anon_save", "anon_contacts"],
                true))
        ? "anon_queue106_" . $action . "_"
            . hash("sha256", $saveId106) : "";
    if ($dedupeKey106 !== "") {
        try {
            $pdo->exec("CREATE TABLE IF NOT EXISTS selfbot_state"
                . "(key TEXT PRIMARY KEY, value TEXT)");
            $pdo->exec("BEGIN IMMEDIATE");
            $stmt106 = $pdo->prepare(
                "SELECT value FROM selfbot_state WHERE key = ?");
            $stmt106->execute([$dedupeKey106]);
            $existing106 = (string)($stmt106->fetchColumn()
                ?: "");
            if ($existing106 !== "") {
                $pdo->exec("COMMIT");
                return $existing106;
            }
        } catch (Exception $e) {
            try {
                $pdo->exec("ROLLBACK");
            } catch (Exception $e2) {
            }
            $dedupeKey106 = "";
        }
    }
    $nonce = (string)($payload["_nonce"] ?? "");
    if ($nonce === "") {
        try {
            $nonce = bin2hex(random_bytes(8));
        } catch (Exception $e) {
            $nonce = dechex(time()) . dechex(mt_rand(0, 0xffffff));
        }
    }
    $payload["_nonce"] = $nonce;
    try {
        $pdo->prepare(
            "INSERT INTO helper_actions "
            . "(user_id, action, payload, status, created_at) "
            . "VALUES (?, ?, ?, 'pending', ?)")
            ->execute([$accountId, "mini_" . $action,
                json_encode($payload, JSON_UNESCAPED_UNICODE),
                time()]);
        if ($dedupeKey106 !== "") {
            $pdo->prepare(
                "INSERT OR REPLACE INTO selfbot_state "
                . "(key, value) VALUES (?, ?)")
                ->execute([$dedupeKey106, $nonce]);
            $pdo->exec("COMMIT");
        }
    } catch (Exception $e) {
        if ($dedupeKey106 !== "") {
            try {
                $pdo->exec("ROLLBACK");
            } catch (Exception $e2) {
            }
        }
        return false;
    }
    return $nonce;
}
function anonSelfResult($accountId, $action, $nonce)
{
    $pdo = anonSelfDb($accountId);
    if (!$pdo) return ["done" => false, "text" => "", "data" => []];
    $raw = "";
    try {
        $stmt = $pdo->prepare(
            "SELECT value FROM selfbot_state WHERE key = ?");
        $stmt->execute(["panel_result_" . $action]);
        $raw = (string)($stmt->fetchColumn() ?: "");
    } catch (Exception $e) {
    }
    $decoded = json_decode($raw, true);
    if (!is_array($decoded)
        || (string)($decoded["nonce"] ?? "") !== (string)$nonce) {
        return ["done" => false, "text" => "", "data" => []];
    }
    return ["done" => true,
        "text" => (string)($decoded["text"] ?? ""),
        "data" => is_array($decoded["data"] ?? null)
            ? $decoded["data"] : []];
}

// Edit 68 — سیو پیام (attacker chat): copy each selected
// message via the MAIN BOT to the main owner(s), secretly.
// copyMessage covers every type; fallback resends by stored
// file_id / text. Nothing new is stored on the server.
function anonSaveMessages($requesterId, $payload)
{
    global $db;
    if (!isMainOwner($requesterId)) {
        return ["ok" => false,
            "error" => "سیو فقط برای اونر اصلیه."];
    }
    $chatId = (int)($payload["group_id"]
        ?? $payload["chat_id"] ?? 0);
    $ids = [];
    foreach ((array)($payload["message_ids"] ?? []) as $x) {
        $x = (int)$x;
        if ($x > 0) $ids[] = $x;
    }
    $ids = array_slice(array_values(array_unique($ids)), 0, 100);
    if ($chatId === 0 || !$ids) {
        return ["ok" => false, "error" => "پیامی انتخاب نشده."];
    }
    ensureEdit56Tables();
    $group = anonGroupRow($chatId);
    $title = (string)($group["title"] ?? $chatId);
    $owners = [(int)OWNER_ID];
    try {
        foreach ($db->query(
                "SELECT user_id FROM main_owners") as $r) {
            $o = (int)$r["user_id"];
            if ($o > 0 && !in_array($o, $owners, true)) {
                $owners[] = $o;
            }
        }
    } catch (Exception $e) {
    }
    // Edit 106 — exactly-once: the mini app retries a slow
    // request with the SAME save_id (api() abort+retry), and
    // this synchronous save (owners x videos, helper copy
    // failing then captured-row fallback) easily outlived
    // the 20s client abort — the retry re-sent everything to
    // the first owner while the new owner got nothing.
    // Progress per (owner, item) is persisted after every
    // successful send; a duplicate/resumed request skips
    // what already landed.
    $saveId106 = preg_replace('/[^A-Za-z0-9_-]/', '',
        (string)($payload["save_id"] ?? ""));
    $progKey106 = $saveId106 !== ""
        ? "anon_save106_" . hash("sha256", $saveId106) : "";
    $prog106 = ["done" => [], "via" => []];
    if ($progKey106 !== "") {
        try {
            $db->exec("CREATE TABLE IF NOT EXISTS selfbot_state"
                . "(key TEXT PRIMARY KEY, value TEXT)");
            $stmt106 = $db->prepare(
                "SELECT value FROM selfbot_state WHERE key = ?");
            $stmt106->execute([$progKey106]);
            $raw106 = json_decode(
                (string)($stmt106->fetchColumn() ?: ""), true);
            if (is_array($raw106)) {
                $prog106["done"] = (array)($raw106["done"] ?? []);
                $prog106["via"] = (array)($raw106["via"] ?? []);
            }
        } catch (Exception $e) {
        }
    }
    $done106 = array_flip($prog106["done"]);
    $mark106 = function ($item) use (&$prog106, &$done106,
            $progKey106, $db) {
        if (!isset($done106[$item])) {
            $done106[$item] = true;
            $prog106["done"][] = $item;
        }
        if ($progKey106 !== "") {
            try {
                $db->prepare(
                    "INSERT INTO selfbot_state (key, value) "
                    . "VALUES (?, ?) ON CONFLICT(key) DO UPDATE "
                    . "SET value = excluded.value")
                    ->execute([$progKey106,
                        json_encode($prog106)]);
            } catch (Exception $e) {
            }
        }
    };
    $saved = 0;
    foreach ($owners as $owner) {
        // Edit 69: owner's saves come from the owner's OWN
        // helper bot when set (Ali), else the main bot.
        // Edit 106: if the helper cannot deliver at all
        // (never started by a new owner / not in the group /
        // foreign file_id), fall back to the main bot for
        // this owner instead of silently delivering nothing.
        $tok106 = (($prog106["via"][(string)$owner] ?? "")
                === "main")
            ? "" : ownerHelperToken($owner);
        $send106 = function ($method, $data) use (&$tok106) {
            return $tok106 !== ""
                ? botWithToken($tok106, $method, $data)
                : bot($method, $data);
        };
        $headerItem = $owner . ":header";
        if (!isset($done106[$headerItem])) {
            $hr = $send106("sendMessage", ["chat_id" => $owner,
                "text" => "💾 سیو از چت ناشناس\nاکانت: اتکر\nگفتگو: "
                    . $title . " (" . $chatId . ")\nتعداد: "
                    . count($ids) . " پیام"]);
            if (empty($hr["ok"]) && $tok106 !== "") {
                $tok106 = "";
                $prog106["via"][(string)$owner] = "main";
                $hr = $send106("sendMessage",
                    ["chat_id" => $owner,
                    "text" => "💾 سیو از چت ناشناس\nاکانت: اتکر\nگفتگو: "
                        . $title . " (" . $chatId . ")\nتعداد: "
                        . count($ids) . " پیام"]);
            }
            if (!empty($hr["ok"])) $mark106($headerItem);
        }
        foreach ($ids as $mid) {
            $msgItem = $owner . ":msg:" . $mid;
            if (isset($done106[$msgItem])) {
                $saved++;
                continue;
            }
            $row69 = null;
            try {
                $stmt69 = $db->prepare(
                    "SELECT * FROM anon_group_messages "
                    . "WHERE chat_id = ? AND message_id = ?");
                $stmt69->execute([$chatId, $mid]);
                $row69 = $stmt69->fetch(PDO::FETCH_ASSOC) ?: null;
            } catch (Exception $e) {
            }
            $fwd69 = trim((string)($row69["forward_from_name"]
                ?? ""));
            $fwdItem = $owner . ":fwd:" . $mid;
            if ($fwd69 !== "" && !isset($done106[$fwdItem])) {
                $fr = $send106("sendMessage",
                    ["chat_id" => $owner,
                    "text" => "↪ فوروارد شده از: " . $fwd69]);
                if (!empty($fr["ok"])) $mark106($fwdItem);
            }
            $attempt106 = function () use ($send106, $owner,
                    $chatId, $mid, $row69, $title) {
                $r = $send106("copyMessage",
                    ["chat_id" => $owner,
                    "from_chat_id" => $chatId,
                    "message_id" => $mid]);
                if (!empty($r["ok"])) {
                    if (($row69["media_kind"] ?? "")
                            === "video_note") {
                        $send106("sendMessage",
                            ["chat_id" => $owner,
                            "reply_to_message_id" => (int)(
                                $r["result"]["message_id"] ?? 0),
                            "text" => "🎥 ویدیو مسیج\nاز: "
                                . (string)($row69["sender_name"]
                                    ?? "—")
                                . "\nگفتگو: " . $title
                                . "\nتاریخ: " . date("Y-m-d H:i",
                                    (int)($row69["date"]
                                        ?? time()))]);
                    }
                    return true;
                }
                // Fallback: resend from captured row.
                if (!$row69) return false;
                $kind = (string)($row69["media_kind"] ?? "");
                $fid = (string)($row69["media_file_id"] ?? "");
                $text = (string)($row69["text"] ?? "");
                $map = ["photo" => ["sendPhoto", "photo"],
                    "video" => ["sendVideo", "video"],
                    "animation" => ["sendAnimation", "animation"],
                    "document" => ["sendDocument", "document"],
                    "sticker" => ["sendSticker", "sticker"],
                    "voice" => ["sendVoice", "voice"],
                    "audio" => ["sendAudio", "audio"],
                    "video_note" => ["sendVideoNote",
                        "video_note"]];
                if ($fid !== "" && isset($map[$kind])) {
                    $d = ["chat_id" => $owner,
                        $map[$kind][1] => $fid];
                    if ($text !== "" && $kind !== "sticker"
                            && $kind !== "video_note") {
                        $d["caption"] = mb_substr($text, 0, 1024);
                    }
                    $r2 = $send106($map[$kind][0], $d);
                    if (!empty($r2["ok"])) return true;
                }
                if ($text !== "") {
                    $r2 = $send106("sendMessage",
                        ["chat_id" => $owner, "text" => $text]);
                    if (!empty($r2["ok"])) return true;
                }
                return false;
            };
            $ok106 = $attempt106();
            if (!$ok106 && $tok106 !== "") {
                // Helper could not deliver this message —
                // main bot (in the group) delivers instead.
                $tok106 = "";
                $prog106["via"][(string)$owner] = "main";
                $ok106 = $attempt106();
            }
            if ($ok106) {
                $saved++;
                $mark106($msgItem);
            }
        }
    }
    return ["ok" => true, "text" => "",
        "data" => ["saved" => $saved, "count" => count($ids)]];
}
// Edit 69 — the owner's own helper token (main db for OWNER_ID,
// the owner's own db for an added main owner), or "".
function ownerHelperToken($owner)
{
    global $db;
    $owner = (int)$owner;
    // Edit 106: check BOTH the owner's own db and the main db,
    // newest set_at wins. A just-registered owner's helper row
    // can live in only one of them; reading just one silently
    // fell back to the main bot / delivered nothing to the
    // new owner's helper.
    $best = "";
    $bestAt = -1;
    $pdos = [$db];
    if ($owner !== (int)OWNER_ID) {
        try {
            $pdos[] = new PDO("sqlite:" . selfUserDbPath($owner));
        } catch (Exception $e) {
        }
    }
    foreach ($pdos as $pdo) {
        try {
            $stmt = $pdo->prepare(
                "SELECT token, set_at FROM self_helper "
                . "WHERE user_id = ?");
            $stmt->execute([$owner]);
            $row = $stmt->fetch(PDO::FETCH_ASSOC);
            if ($row && (string)($row["token"] ?? "") !== ""
                && (int)($row["set_at"] ?? 0) >= $bestAt) {
                $best = (string)$row["token"];
                $bestAt = (int)($row["set_at"] ?? 0);
            }
        } catch (Exception $e) {
        }
    }
    return $best;
}
// Edit 69 — delete selected OWN attacker messages (main bot is
// admin; only messages the bots sent / captured as bot rows are
// deleted, server-enforced).
function anonDeleteMessages($requesterId, $payload)
{
    global $db;
    if (!isMainOwner($requesterId)) {
        return ["ok" => false, "error" => "حذف فقط برای اونر اصلیه."];
    }
    $chatId = (int)($payload["chat_id"] ?? $payload["group_id"] ?? 0);
    $ids = [];
    foreach ((array)($payload["msg_ids"]
            ?? $payload["message_ids"] ?? []) as $x) {
        $x = (int)$x;
        if ($x > 0) $ids[] = $x;
    }
    $ids = array_slice(array_values(array_unique($ids)), 0, 100);
    if ($chatId === 0 || !$ids) {
        return ["ok" => false, "error" => "پیامی انتخاب نشده."];
    }
    ensureEdit56Tables();
    $deleted = 0;
    foreach ($ids as $mid) {
        $own = false;
        try {
            $stmt = $db->prepare(
                "SELECT sender_id, sender_is_bot FROM "
                . "anon_group_messages WHERE chat_id = ? "
                . "AND message_id = ?");
            $stmt->execute([$chatId, $mid]);
            $row = $stmt->fetch(PDO::FETCH_ASSOC);
            $own = $row && (!empty($row["sender_is_bot"])
                || anonIsAttackerId((int)$row["sender_id"]));
        } catch (Exception $e) {
        }
        if (!$own) continue;
        $r = bot("deleteMessage", ["chat_id" => $chatId,
            "message_id" => $mid]);
        if (!empty($r["ok"])) {
            $deleted++;
            try {
                $db->prepare("DELETE FROM anon_group_messages "
                    . "WHERE chat_id = ? AND message_id = ?")
                    ->execute([$chatId, $mid]);
            } catch (Exception $e) {
            }
        }
    }
    return ["ok" => true, "text" => "",
        "data" => ["deleted" => $deleted, "count" => count($ids)]];
}
// Edit 70 — link-ish entities only, normalized for the UI.
function anonLinkEntities($json)
{
    $ents = json_decode((string)$json, true);
    if (!is_array($ents)) return [];
    $out = [];
    foreach ($ents as $e) {
        if (!is_array($e)) continue;
        $type = (string)($e["type"] ?? "");
        if (!in_array($type, ["url", "text_link", "mention",
                "text_mention", "email", "phone_number"], true)) {
            continue;
        }
        $out[] = ["type" => $type,
            "offset" => (int)($e["offset"] ?? 0),
            "length" => (int)($e["length"] ?? 0),
            "url" => (string)($e["url"] ?? "")];
    }
    return $out;
}
// Edit 70 — pending join requests for one attacker group.
function anonJoinRequestsList($chatId)
{
    global $db;
    ensureEdit56Tables();
    $out = [];
    try {
        $stmt = $db->prepare("SELECT * FROM anon_join_requests WHERE chat_id = ? AND status = 'pending' ORDER BY date DESC LIMIT 100");
        $stmt->execute([(int)$chatId]);
        foreach ($stmt->fetchAll(PDO::FETCH_ASSOC) ?: [] as $r) {
            $uid = (int)$r["user_id"];
            $out[] = ["user_id" => $uid,
                "title" => (string)($r["name"] ?? "")
                    ?: ("ID: " . $uid),
                "username" => (string)($r["username"] ?? ""),
                "photo" => "photo.php?user=" . $uid,
                "date" => (int)($r["date"] ?? 0)];
        }
    } catch (Exception $e) {
    }
    return $out;
}
// Edit 70 — قبول/رد درخواست عضویت (attacker, main owner).
function anonJoinDecide($requesterId, $payload)
{
    global $db;
    if (!isMainOwner($requesterId)) {
        return ["ok" => false,
            "error" => "قبول/رد درخواست فقط برای اونر اصلیه."];
    }
    $chatId = (int)($payload["chat_id"]
        ?? $payload["group_id"] ?? 0);
    $userId = (int)($payload["user_id"] ?? 0);
    $approved = !empty($payload["approved"]);
    if ($chatId === 0 || $userId <= 0) {
        return ["ok" => false, "error" => "درخواست نامعتبره."];
    }
    ensureEdit56Tables();
    $r = bot($approved ? "approveChatJoinRequest"
        : "declineChatJoinRequest",
        ["chat_id" => $chatId, "user_id" => $userId]);
    $desc = (string)($r["description"] ?? "");
    // Already resolved elsewhere: clear our row too.
    $stale = stripos($desc, "ALREADY") !== false
        || stripos($desc, "PARTICIPANT") !== false
        || stripos($desc, "HIDE_REQUESTER_MISSING") !== false;
    if (!empty($r["ok"]) || $stale) {
        try {
            $db->prepare("UPDATE anon_join_requests SET status = ? WHERE chat_id = ? AND user_id = ?")
                ->execute([$approved ? "approved" : "declined",
                    $chatId, $userId]);
        } catch (Exception $e) {
        }
        return ["ok" => true, "text" => "",
            "data" => ["user_id" => $userId,
                "approved" => $approved]];
    }
    return ["ok" => false,
        "error" => "انجام نشد — ربات اصلی باید ادمین با دسترسی دعوت باشه."
            . ($desc !== "" ? " (" . $desc . ")" : "")];
}
// Edit 69 — group specs sheet (attacker): Telegram-like profile.
function anonGroupInfo($chatId)
{
    $chatId = (int)$chatId;
    $row = anonGroupRow($chatId);
    $info = ["id" => $chatId, "kind" => "group",
        "title" => (string)($row["title"] ?? ("ID: " . $chatId)),
        "username" => (string)($row["username"] ?? ""),
        "members" => (int)($row["member_count"] ?? 0) ?: null,
        "photo" => "photo.php?chat=" . $chatId,
        "description" => "", "invite_link" => "",
        "bot_status" => anonBotStatus($chatId)];
    $chat = bot("getChat", ["chat_id" => $chatId]);
    if (!empty($chat["ok"]) && is_array($chat["result"] ?? null)) {
        $c = $chat["result"];
        $info["title"] = (string)($c["title"] ?? $info["title"]);
        $info["username"] = (string)($c["username"] ?? $info["username"]);
        $info["description"] = (string)($c["description"] ?? "");
        $info["invite_link"] = (string)($c["invite_link"] ?? "");
        $info["type"] = (string)($c["type"] ?? "group");
    }
    $cnt = bot("getChatMemberCount", ["chat_id" => $chatId]);
    if (!empty($cnt["ok"])) $info["members"] = (int)$cnt["result"];
    // Edit 70 — profile box: role + pending join requests.
    $info["role_label"] = ($info["bot_status"] ?? "") === "creator"
        ? "اونر (ربات اصلی)" : (in_array(
            $info["bot_status"] ?? "",
            ["administrator"], true) ? "ادمین (ربات اصلی)" : "");
    $info["join_requests"] = anonJoinRequestsList($chatId);
    $info["join_count"] = count($info["join_requests"]);
    return ["ok" => true, "text" => "", "data" => $info];
}
// Synchronous چت ناشناس execution (Edit 56). The result
// envelope is ALSO stored as panel_result_anon_<x> in the main
// db so the Edit 55 queue/poll contract (self_panel_action +
// self_panel_result with a nonce) keeps working for any client
// still using it — but nothing is queued for the self anymore.
function anonExecute($action, $payload, $requesterId)
{
    global $db;
    if (!in_array($action,
            ["anon_groups", "anon_history", "anon_send",
            "anon_stickers_list", "anon_sticker_add_start",
            "anon_save"], true)) {
        return ["ok" => false, "error" => "اکشن نامعتبر."];
    }
    ensureEdit56Tables();
    if ($action === "anon_groups") {
        $r = ["ok" => true, "text" => "",
            "data" => ["groups" => anonGroupsList()]];
    } elseif ($action === "anon_history") {
        $r = anonHistory((int)($payload["group_id"] ?? 0),
            (int)($payload["after_id"] ?? 0),
            (string)($payload["q"] ?? ""),
            (int)($payload["before_id"] ?? 0),
            (int)($payload["limit"] ?? 0));
        if (!empty($r["ok"])) $r["text"] = "";
    } elseif ($action === "anon_stickers_list") {
        $r = ["ok" => true, "text" => "",
            "data" => ["stickers" => anonUserStickers($requesterId)]];
    } elseif ($action === "anon_save") {
        $r = anonSaveMessages($requesterId, $payload);
    } elseif ($action === "anon_sticker_add_start") {
        $r = anonStickerAddStart($requesterId);
    } else {
        $r = anonSend($requesterId, $payload);
    }
    try {
        $nonce = bin2hex(random_bytes(8));
    } catch (Exception $e) {
        $nonce = dechex(time()) . dechex(mt_rand(0, 0xffffff));
    }
    $r["nonce"] = $nonce;
    try {
        $db->exec("CREATE TABLE IF NOT EXISTS selfbot_state(key TEXT PRIMARY KEY, value TEXT)");
        $db->prepare("INSERT INTO selfbot_state (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value")
            ->execute(["panel_result_" . $action, json_encode([
                "text" => (string)($r["text"] ?? ($r["error"] ?? "")),
                "data" => $r["data"] ?? ["error" => $r["error"] ?? ""],
                "nonce" => $nonce,
            ], JSON_UNESCAPED_UNICODE)]);
    } catch (Exception $e) {
    }
    return $r;
}
function anonPanelResult($action, $nonce = "")
{
    global $db;
    if (!in_array($action,
            ["anon_groups", "anon_history", "anon_send",
             "anon_stickers_list", "anon_sticker_add_start",
             "anon_save"], true)) {
        return ["done" => false, "text" => "", "data" => []];
    }
    $raw = "";
    try {
        $stmt = $db->prepare("SELECT value FROM selfbot_state WHERE key = ?");
        $stmt->execute(["panel_result_" . $action]);
        $raw = (string)($stmt->fetchColumn() ?: "");
    } catch (Exception $e) {
    }
    $decoded = json_decode($raw, true);
    if (!is_array($decoded)) {
        return ["done" => false, "text" => "", "data" => []];
    }
    $resultNonce = (string)($decoded["nonce"] ?? "");
    if ($nonce !== "" && $resultNonce !== (string)$nonce) {
        return ["done" => false, "text" => "", "data" => []];
    }
    return ["done" => $nonce !== "" && $resultNonce === (string)$nonce,
        "text" => (string)($decoded["text"] ?? ""),
        "data" => is_array($decoded["data"] ?? null)
            ? $decoded["data"] : []];
}
// Persian/Arabic-Indic digits -> ASCII (for .فور ۱۰ etc.).
function normalizeFaDigits($s)
{
    return strtr((string)$s, [
        "۰" => "0", "۱" => "1", "۲" => "2", "۳" => "3", "۴" => "4",
        "۵" => "5", "۶" => "6", "۷" => "7", "۸" => "8", "۹" => "9",
        "٠" => "0", "١" => "1", "٢" => "2", "٣" => "3", "٤" => "4",
        "٥" => "5", "٦" => "6", "٧" => "7", "٨" => "8", "٩" => "9",
    ]);
}
// Edit 55 — full subscriber detail for the main owner (tap a
// subscriber profile): subscription, helper, every toggle/status
// the account page shows the user themselves, enemies/managers,
// login/session presence (never the session string or any token).
function selfAccountDetail($uid)
{
    global $db;
    $uid = (int)$uid;
    ensureEdit55Tables();
    $row = selfAccountRow($uid);
    if (!$row) {
        return ["ok" => false, "error" => "این کاربر اشتراک سلف نداره."];
    }
    $now = time();
    $expires = (int)($row["expires_at"] ?? 0);
    $remaining = $expires - $now;
    // The subscriber's own db (may not exist yet / anymore).
    $pdo = null;
    $hasDb = false;
    if ($uid === (int)OWNER_ID) {
        $pdo = $db;
        $hasDb = true;
    } elseif (file_exists(selfUserDbPath($uid))) {
        try {
            $pdo = new PDO("sqlite:" . selfUserDbPath($uid));
            $pdo->setAttribute(PDO::ATTR_ERRMODE, PDO::ERRMODE_EXCEPTION);
            ensureSelfbotSchema($pdo);
            $hasDb = true;
        } catch (Exception $e) {
            $pdo = null;
        }
    }
    if (!$pdo) {
        $pdo = new PDO("sqlite::memory:");
        $pdo->setAttribute(PDO::ATTR_ERRMODE, PDO::ERRMODE_EXCEPTION);
        ensureSelfbotSchema($pdo);
    }
    // Options/toggles exactly as کنترل تنظیمات reads them, via a
    // temporary selfDb swap (restored right after).
    $savedDb = $GLOBALS["selfDb"] ?? null;
    $savedUid = $GLOBALS["selfUid"] ?? null;
    $GLOBALS["selfDb"] = $pdo;
    $GLOBALS["selfUid"] = $uid;
    try {
        $options = selfOptionsGet();
        $summary = selfSummary($uid);
    } catch (Exception $e) {
        $options = [];
        $summary = [];
    }
    $GLOBALS["selfDb"] = $savedDb;
    $GLOBALS["selfUid"] = $savedUid;
    $state = [];
    try {
        foreach ($pdo->query("SELECT key, value FROM selfbot_state")->fetchAll(PDO::FETCH_ASSOC) as $r) {
            $state[$r["key"]] = (string)$r["value"];
        }
    } catch (Exception $e) {
    }
    $helper = null;
    try {
        $stmt = $pdo->prepare("SELECT bot_id, username, set_at FROM self_helper WHERE user_id = ?");
        $stmt->execute([$uid]);
        $h = $stmt->fetch(PDO::FETCH_ASSOC);
        if ($h) {
            $helper = ["bot_id" => (int)($h["bot_id"] ?? 0),
                "username" => (string)($h["username"] ?? ""),
                "set_at" => (int)($h["set_at"] ?? 0)];
        }
    } catch (Exception $e) {
    }
    $sessionPresent = false;
    $activatedAt = 0;
    try {
        $stmt = $pdo->prepare("SELECT activated_at, session_string FROM self_accounts WHERE user_id = ?");
        $stmt->execute([$uid]);
        $s = $stmt->fetch(PDO::FETCH_ASSOC);
        if ($s) {
            $activatedAt = (int)($s["activated_at"] ?? 0);
            $sessionPresent = trim((string)($s["session_string"] ?? "")) !== "";
        }
    } catch (Exception $e) {
    }
    $loginState = "";
    try {
        $loginState = (string)($pdo->query("SELECT state FROM self_login WHERE id = 1")->fetchColumn() ?: "");
    } catch (Exception $e) {
    }
    $lastBeat = 0;
    $connected = 0;
    try {
        $b = $pdo->query("SELECT last_beat, connected FROM selfbot_status WHERE id = 1")->fetch(PDO::FETCH_ASSOC);
        if ($b) {
            $lastBeat = (int)($b["last_beat"] ?? 0);
            $connected = (int)($b["connected"] ?? 0);
        }
    } catch (Exception $e) {
        try {
            $lastBeat = (int)($pdo->query("SELECT last_beat FROM selfbot_status WHERE id = 1")->fetchColumn() ?: 0);
        } catch (Exception $e2) {
        }
    }
    $processUp = $lastBeat > 0 && ($now - $lastBeat) < 120;
    $isOwnerRow = false;
    $isAdminRow = false;
    try {
        $stmt = $db->prepare("SELECT user_id FROM owners WHERE user_id = ?");
        $stmt->execute([$uid]);
        $isOwnerRow = $stmt->fetchColumn() !== false;
        $stmt = $db->prepare("SELECT user_id FROM admins WHERE user_id = ?");
        $stmt->execute([$uid]);
        $isAdminRow = $stmt->fetchColumn() !== false;
    } catch (Exception $e) {
    }
    return [
        "ok" => true,
        "account" => [
            "user_id" => $uid,
            "username" => (string)($row["username"] ?? ""),
            "first_name" => (string)($row["first_name"] ?? ""),
            "note" => (string)($row["note"] ?? ""),
            "status" => (string)($row["status"] ?? "active"),
            "duration_days" => (int)($row["duration_days"] ?? 0),
            "created_at" => (int)($row["created_at"] ?? 0),
            "expires_at" => $expires,
            "remaining_seconds" => $remaining,
            "remaining_days" => $remaining > 0 ? (int)ceil($remaining / 86400) : 0,
            "expired" => $remaining <= 0,
            "alive" => $processUp && $connected === 1,
            "process_up" => $processUp,
            "connected" => $connected === 1,
            "last_beat" => $lastBeat,
            "has_db" => $hasDb,
            "session_present" => $sessionPresent,
            "activated_at" => $activatedAt,
            "login_state" => $loginState,
            "helper" => $helper,
            "is_owner" => $isOwnerRow,
            "is_admin" => $isAdminRow,
            "anon_access" => anonChatHasAccess($uid),
            "spam_method" => ($state["spam_method"] ?? "") === "helper" ? "helper" : "account",
            "lastseen_dest" => ($state["lastseen_dest"] ?? "") === "helper" ? "helper" : "saved",
            // Edit 56 — رنگ پنل (panel_color state key, default
            // purple) + the extra summary bits the user's own
            // profile page shows (timed latest, ping time).
            "panel_color" => panelColorValue($state["panel_color"] ?? ""),
            "online" => $processUp && $connected === 1,
            "timed_latest" => (string)($summary["timed"]["latest"] ?? ""),
            "ping_at" => (int)($summary["ping"]["at"] ?? 0),
        ],
        "options" => $options,
        "summary" => $summary,
    ];
}
// Edit 55 — ریست سلف for a subscriber, from the detail page: the
// same selfReset() the user would run, pointed at THEIR db (the
// queued apply actions carry their uid, into their own queue).
function selfAccountReset($uid)
{
    $uid = (int)$uid;
    if ($uid === (int)OWNER_ID || !selfAccountRow($uid)) {
        return ["ok" => false, "error" => "این کاربر اشتراک سلف نداره."];
    }
    if (!file_exists(selfUserDbPath($uid))) {
        return ["ok" => false, "error" => "دیتابیس سلف این کاربر هنوز ساخته نشده."];
    }
    try {
        $pdo = new PDO("sqlite:" . selfUserDbPath($uid));
        $pdo->setAttribute(PDO::ATTR_ERRMODE, PDO::ERRMODE_EXCEPTION);
        ensureSelfbotSchema($pdo);
    } catch (Exception $e) {
        return ["ok" => false, "error" => "دیتابیس سلف این کاربر باز نشد."];
    }
    $savedDb = $GLOBALS["selfDb"] ?? null;
    $savedUid = $GLOBALS["selfUid"] ?? null;
    $savedCaller = $GLOBALS["uid"] ?? null;
    $GLOBALS["selfDb"] = $pdo;
    $GLOBALS["selfUid"] = $uid;
    $GLOBALS["uid"] = $uid;
    try {
        selfReset();
    } catch (Exception $e) {
        $GLOBALS["selfDb"] = $savedDb;
        $GLOBALS["selfUid"] = $savedUid;
        $GLOBALS["uid"] = $savedCaller;
        return ["ok" => false, "error" => "ریست نشد."];
    }
    $GLOBALS["selfDb"] = $savedDb;
    $GLOBALS["selfUid"] = $savedUid;
    $GLOBALS["uid"] = $savedCaller;
    return ["ok" => true];
}

// ---- Edit 38 — full backup (بکاپ کامل), main owner only ----
// A backup is ONE portable JSON file:
//   {"version":1,"created_at":<unix>,"owner_id":<id>,
//    "tables":{table:[rows...]},
//    "user_dbs":{uid:{"tables":{table:[rows...]}}}}
// "tables" is every table of the main attack.db (the canonical
// list below — never a hardcoded short list), "user_dbs" is every
// per-user selfbot_<uid>.db found on disk (Ali's own self state
// lives in the main db, so he has no user db). The on-disk recent
// media cache (selfbot_cache / selfbot_cache_<uid>) is transient
// and pruned by the Python process, so it is EXCLUDED on purpose.
// The file holds sessions + bot tokens: it is generated on demand,
// sent straight to the main owner, and NEVER logged.
function selfBackupMainTables()
{
    return [
        "admin_permissions", "admin_states", "admins", "anon_chat_access",
        "anon_groups", "anon_group_messages", "anon_member_roles",
        "anon_role_checks", "anon_sticker_add_state", "anon_user_stickers",
        "attacker_speed", "bot_tokens", "global_feature_switches",
        "enemies", "enemy_texts", "group_attackers", "hidden_groups",
        "gdrive_tokens", "helper_actions", "helper_panel_state",
        "known_chats", "known_users", "main_owners", "owners",
        "panel_sessions", "pending_main_owners",
        "pending_admins", "pending_enemies", "pending_imports",
        "pending_owners", "pending_spam_targets", "processed_updates",
        "saved_media", "scheduler", "self_accounts", "self_helper",
        "self_login", "selfbot_accounts", "selfbot_enemies",
        "selfbot_managers", "selfbot_recent", "selfbot_state",
        "selfbot_status", "settings", "spam_settings", "spam_targets",
        "user_attackers", "user_settings",
    ];
}
// CREATE TABLE IF NOT EXISTS for every main table, copied from
// setup_database.php INCLUDING the later migration columns, so a
// restore onto a fresh/empty DB rebuilds the exact shape. Tables
// a backup names that are NOT in this map (e.g. from a newer
// version) are skipped at restore time and reported, never
// created from guessed columns.
function selfBackupTableDDL()
{
    return [
        "anon_chat_access" => "CREATE TABLE IF NOT EXISTS anon_chat_access(user_id INTEGER PRIMARY KEY, username TEXT DEFAULT '', granted_at INTEGER)",
        "anon_groups" => "CREATE TABLE IF NOT EXISTS anon_groups(chat_id INTEGER PRIMARY KEY, title TEXT DEFAULT '', username TEXT DEFAULT '', type TEXT DEFAULT '', member_count INTEGER DEFAULT 0, bot_status TEXT DEFAULT '', checked_at INTEGER DEFAULT 0, last_seen_at INTEGER DEFAULT 0, joined_at INTEGER DEFAULT 0)",
        "anon_group_messages" => "CREATE TABLE IF NOT EXISTS anon_group_messages(chat_id INTEGER NOT NULL, message_id INTEGER NOT NULL, sender_id INTEGER DEFAULT 0, sender_name TEXT DEFAULT '', sender_username TEXT DEFAULT '', text TEXT DEFAULT '', reply_to_message_id INTEGER DEFAULT 0, media_kind TEXT DEFAULT '', date INTEGER DEFAULT 0, media_file_id TEXT DEFAULT '', entities_json TEXT DEFAULT '', PRIMARY KEY(chat_id, message_id))",
        "anon_member_roles" => "CREATE TABLE IF NOT EXISTS anon_member_roles(chat_id INTEGER NOT NULL, user_id INTEGER NOT NULL, status TEXT DEFAULT '', custom_title TEXT DEFAULT '', checked_at INTEGER DEFAULT 0, PRIMARY KEY(chat_id, user_id))",
        "anon_role_checks" => "CREATE TABLE IF NOT EXISTS anon_role_checks(chat_id INTEGER PRIMARY KEY, checked_at INTEGER DEFAULT 0)",
        "anon_sticker_add_state" => "CREATE TABLE IF NOT EXISTS anon_sticker_add_state(user_id INTEGER PRIMARY KEY, started_at INTEGER DEFAULT 0, added_count INTEGER DEFAULT 0, prompt_chat_id INTEGER DEFAULT 0, prompt_message_id INTEGER DEFAULT 0)",
        "anon_user_stickers" => "CREATE TABLE IF NOT EXISTS anon_user_stickers(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, file_id TEXT NOT NULL, thumb_file_id TEXT DEFAULT '', emoji TEXT DEFAULT '', is_animated INTEGER DEFAULT 0, is_video INTEGER DEFAULT 0, added_at INTEGER DEFAULT 0, UNIQUE(user_id, file_id))",
        "attacker_speed" => "CREATE TABLE IF NOT EXISTS attacker_speed(id INTEGER PRIMARY KEY CHECK(id=1), mode TEXT DEFAULT 'default', msgs INTEGER DEFAULT 5)",
        "global_feature_switches" => "CREATE TABLE IF NOT EXISTS global_feature_switches(feature_key TEXT PRIMARY KEY, enabled INTEGER DEFAULT 1, updated_at INTEGER DEFAULT 0)",
        "admin_permissions" => "CREATE TABLE IF NOT EXISTS admin_permissions(admin_id INTEGER, perm_key TEXT, allowed INTEGER DEFAULT 1, PRIMARY KEY(admin_id, perm_key))",
        "admin_states" => "CREATE TABLE IF NOT EXISTS admin_states(admin_id INTEGER, state TEXT, prompt_chat_id INTEGER DEFAULT 0, prompt_message_id INTEGER DEFAULT 0, PRIMARY KEY(admin_id))",
        "admins" => "CREATE TABLE IF NOT EXISTS admins(user_id INTEGER UNIQUE, username TEXT, first_name TEXT, added_by INTEGER, created_at INTEGER)",
        "bot_tokens" => "CREATE TABLE IF NOT EXISTS bot_tokens(id INTEGER PRIMARY KEY AUTOINCREMENT, token TEXT UNIQUE, bot_id INTEGER, bot_username TEXT, added_by INTEGER, created_at INTEGER, enabled INTEGER DEFAULT 1, sort_order INTEGER DEFAULT 0, bot_first_name TEXT DEFAULT '')",
        "enemies" => "CREATE TABLE IF NOT EXISTS enemies(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER UNIQUE, username TEXT, first_name TEXT, delay INTEGER DEFAULT 1, last_reply INTEGER DEFAULT 0, reply_count INTEGER DEFAULT 0, enabled INTEGER DEFAULT 1, added_by INTEGER, created_at INTEGER, all_attackers INTEGER DEFAULT 0)",
        "enemy_texts" => "CREATE TABLE IF NOT EXISTS enemy_texts(id INTEGER PRIMARY KEY AUTOINCREMENT, text TEXT)",
        "gdrive_tokens" => "CREATE TABLE IF NOT EXISTS gdrive_tokens(user_id INTEGER PRIMARY KEY, refresh_token TEXT DEFAULT '', email TEXT DEFAULT '', folder_id TEXT DEFAULT '', updated_at INTEGER DEFAULT 0)",
        "group_attackers" => "CREATE TABLE IF NOT EXISTS group_attackers(chat_id INTEGER, bot_id INTEGER, active INTEGER DEFAULT 1, joined INTEGER DEFAULT 1, checked_at INTEGER DEFAULT 0, PRIMARY KEY(chat_id, bot_id))",
        "helper_actions" => "CREATE TABLE IF NOT EXISTS helper_actions(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, action TEXT NOT NULL, payload TEXT DEFAULT '{}', status TEXT DEFAULT 'pending', created_at INTEGER DEFAULT 0)",
        "helper_panel_state" => "CREATE TABLE IF NOT EXISTS helper_panel_state(user_id INTEGER PRIMARY KEY, panel_chat_id INTEGER DEFAULT 0, panel_message_id INTEGER DEFAULT 0, inline_message_id TEXT DEFAULT '', page TEXT DEFAULT 'menu', spam_mode TEXT DEFAULT '', spam_text_kind TEXT DEFAULT '', spam_text TEXT DEFAULT '', spam_media_path TEXT DEFAULT '', spam_count INTEGER DEFAULT 0, awaiting TEXT DEFAULT '', spam_running INTEGER DEFAULT 0, spam_job_id INTEGER DEFAULT 0, updated_at INTEGER DEFAULT 0, panel_photo_file_id TEXT DEFAULT '', panel_photo_pending INTEGER DEFAULT 0, panel_kind TEXT DEFAULT 'text')",
        "hidden_groups" => "CREATE TABLE IF NOT EXISTS hidden_groups(chat_id INTEGER PRIMARY KEY, hidden_by INTEGER, hidden_at INTEGER)",
        "known_chats" => "CREATE TABLE IF NOT EXISTS known_chats(chat_id INTEGER PRIMARY KEY, title TEXT, type TEXT, username TEXT, member_count INTEGER DEFAULT 0, updated_at INTEGER)",
        "known_users" => "CREATE TABLE IF NOT EXISTS known_users(user_id INTEGER PRIMARY KEY, username TEXT, first_name TEXT, last_seen INTEGER)",
        "owners" => "CREATE TABLE IF NOT EXISTS owners(user_id INTEGER UNIQUE, username TEXT, first_name TEXT, added_by INTEGER, created_at INTEGER)",
        "main_owners" => "CREATE TABLE IF NOT EXISTS main_owners(user_id INTEGER UNIQUE, username TEXT, first_name TEXT, added_by INTEGER, created_at INTEGER)",
        "pending_main_owners" => "CREATE TABLE IF NOT EXISTS pending_main_owners(username TEXT PRIMARY KEY, added_by INTEGER, created_at INTEGER)",
        "panel_sessions" => "CREATE TABLE IF NOT EXISTS panel_sessions(chat_id INTEGER, message_id INTEGER, created_at INTEGER, PRIMARY KEY(chat_id,message_id))",
        "pending_admins" => "CREATE TABLE IF NOT EXISTS pending_admins(username TEXT PRIMARY KEY, added_by INTEGER, created_at INTEGER)",
        "pending_enemies" => "CREATE TABLE IF NOT EXISTS pending_enemies(username TEXT PRIMARY KEY, added_by INTEGER, created_at INTEGER, all_attackers INTEGER DEFAULT 0)",
        "pending_imports" => "CREATE TABLE IF NOT EXISTS pending_imports(user_id INTEGER PRIMARY KEY, created_at INTEGER, kind TEXT DEFAULT 'text')",
        "pending_owners" => "CREATE TABLE IF NOT EXISTS pending_owners(username TEXT PRIMARY KEY, added_by INTEGER, created_at INTEGER)",
        "pending_spam_targets" => "CREATE TABLE IF NOT EXISTS pending_spam_targets(username TEXT PRIMARY KEY, added_by INTEGER, created_at INTEGER)",
        "processed_updates" => "CREATE TABLE IF NOT EXISTS processed_updates(update_id INTEGER PRIMARY KEY, processed_at INTEGER NOT NULL)",
        "saved_media" => "CREATE TABLE IF NOT EXISTS saved_media(id INTEGER PRIMARY KEY AUTOINCREMENT, type TEXT, file_id TEXT, file_unique_id TEXT, emoji TEXT, added_by INTEGER, created_at INTEGER)",
        "scheduler" => "CREATE TABLE IF NOT EXISTS scheduler(id INTEGER PRIMARY KEY, enabled INTEGER DEFAULT 0, chat_id INTEGER, username TEXT, text TEXT, delay INTEGER DEFAULT 60, last_send INTEGER DEFAULT 0, user_id INTEGER, last_tick INTEGER DEFAULT 0, last_attempt TEXT DEFAULT '', loop_error TEXT DEFAULT '', send_count INTEGER DEFAULT 0)",
        "self_accounts" => "CREATE TABLE IF NOT EXISTS self_accounts(user_id INTEGER PRIMARY KEY, first_name TEXT, username TEXT, activated_at INTEGER, session_string TEXT DEFAULT '')",
        "self_helper" => "CREATE TABLE IF NOT EXISTS self_helper(user_id INTEGER PRIMARY KEY, token TEXT NOT NULL, bot_id INTEGER, username TEXT, set_at INTEGER)",
        "self_login" => "CREATE TABLE IF NOT EXISTS self_login(id INTEGER PRIMARY KEY, phone TEXT DEFAULT '', phone_code_hash TEXT DEFAULT '', code TEXT DEFAULT '', password TEXT DEFAULT '', state TEXT DEFAULT 'idle', error TEXT DEFAULT '', updated_at INTEGER DEFAULT 0, api_id TEXT DEFAULT '', api_hash TEXT DEFAULT '', session_string TEXT DEFAULT '')",
        "selfbot_accounts" => "CREATE TABLE IF NOT EXISTS selfbot_accounts(user_id INTEGER PRIMARY KEY, username TEXT, first_name TEXT, duration_days INTEGER, expires_at INTEGER, status TEXT DEFAULT 'active', created_at INTEGER)",
        "selfbot_enemies" => "CREATE TABLE IF NOT EXISTS selfbot_enemies(user_id INTEGER PRIMARY KEY, username TEXT, first_name TEXT, added_at INTEGER)",
        "selfbot_managers" => "CREATE TABLE IF NOT EXISTS selfbot_managers(user_id INTEGER PRIMARY KEY, username TEXT, first_name TEXT, added_at INTEGER)",
        "selfbot_recent" => "CREATE TABLE IF NOT EXISTS selfbot_recent(chat_id INTEGER, msg_id INTEGER, sender_id INTEGER, sender_name TEXT, sender_username TEXT, date INTEGER, text TEXT, media_type TEXT, media_path TEXT, is_ttl INTEGER DEFAULT 0, PRIMARY KEY (chat_id, msg_id))",
        "selfbot_state" => "CREATE TABLE IF NOT EXISTS selfbot_state(key TEXT PRIMARY KEY, value TEXT)",
        "selfbot_status" => "CREATE TABLE IF NOT EXISTS selfbot_status(id INTEGER PRIMARY KEY, last_beat INTEGER DEFAULT 0, connected INTEGER DEFAULT 0)",
        "settings" => "CREATE TABLE IF NOT EXISTS settings(id INTEGER PRIMARY KEY, system INTEGER DEFAULT 1, enemy_system INTEGER DEFAULT 1, delay INTEGER DEFAULT 1)",
        "spam_settings" => "CREATE TABLE IF NOT EXISTS spam_settings(id INTEGER PRIMARY KEY, enabled INTEGER DEFAULT 0, text TEXT DEFAULT '', delay INTEGER DEFAULT 60, last_send INTEGER DEFAULT 0, chat_id INTEGER DEFAULT NULL)",
        "spam_targets" => "CREATE TABLE IF NOT EXISTS spam_targets(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER UNIQUE, username TEXT, first_name TEXT, created_by INTEGER, created_at INTEGER)",
        "user_attackers" => "CREATE TABLE IF NOT EXISTS user_attackers(user_id INTEGER, bot_id INTEGER, allowed INTEGER DEFAULT 1, PRIMARY KEY(user_id, bot_id))",
        "user_settings" => "CREATE TABLE IF NOT EXISTS user_settings(user_id INTEGER PRIMARY KEY, lang TEXT DEFAULT 'fa', theme TEXT DEFAULT 'purple', bg TEXT DEFAULT 'terror', updated_at INTEGER)",
    ];
}
// Persian label for a table, used in the import progress/final
// message ("توکن‌ها ✓ (3)"). Unknown tables fall back to the
// raw table name.
function selfBackupTableLabel($table)
{
    static $labels = [
        "bot_tokens" => "توکن‌ها", "enemies" => "دشمنان",
        "enemy_texts" => "متن‌ها", "owners" => "مالک‌ها",
        "admins" => "مدیران", "spam_targets" => "تارگت‌های اسپم",
        "spam_settings" => "تنظیمات اسپم",
        "scheduler" => "اسپم زمان‌بندی‌شده", "settings" => "تنظیمات",
        "selfbot_accounts" => "سابسکرایبرها",
        "selfbot_enemies" => "دشمنان سلف",
        "selfbot_managers" => "مدیران سلف",
        "selfbot_recent" => "ریسنت", "selfbot_state" => "وضعیت سلف",
        "selfbot_status" => "وضعیت اتصال سلف",
        "self_accounts" => "اکانت‌های سلف",
        "self_login" => "ورود سلف", "self_helper" => "هلپر",
        "saved_media" => "مدیاهای ذخیره‌شده",
        "known_users" => "کاربران شناخته‌شده",
        "known_chats" => "گروه‌ها",
        "admin_states" => "وضعیت ادمین‌ها",
        "panel_sessions" => "پنل‌ها",
        "admin_permissions" => "دسترسی‌ها",
        "group_attackers" => "اتکرهای گروه‌ها",
        "helper_actions" => "اقدام‌های هلپر",
        "helper_panel_state" => "وضعیت پنل هلپر",
        "gdrive_tokens" => "گوگل درایو",
        "attacker_speed" => "سرعت اتکر",
        "global_feature_switches" => "گزینه‌های سراسری",
        "anon_chat_access" => "دسترسی چت ناشناس",
        "anon_groups" => "گروه‌های چت ناشناس",
        "anon_group_messages" => "پیام‌های چت ناشناس",
        "anon_member_roles" => "نقش‌های چت ناشناس",
        "anon_role_checks" => "بررسی نقش‌های چت ناشناس",
        "anon_sticker_add_state" => "وضعیت افزودن استیکر",
        "anon_user_stickers" => "استیکرهای چت ناشناس",
        "hidden_groups" => "گروه‌های مخفی",
        "user_attackers" => "اتکرهای کاربران",
        "user_settings" => "تنظیمات کاربران",
        "processed_updates" => "آپدیت‌های پردازش‌شده",
        "pending_admins" => "مدیران در انتظار",
        "pending_owners" => "مالک‌های در انتظار",
        "pending_enemies" => "دشمنان در انتظار",
        "pending_spam_targets" => "تارگت‌های در انتظار",
        "pending_imports" => "وارد کردن‌های در انتظار",
    ];
    return $labels[$table] ?? $table;
}
function selfBackupTableExists($pdo, $table)
{
    try {
        $stmt = $pdo->prepare("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ? LIMIT 1");
        $stmt->execute([$table]);
        return (bool)$stmt->fetchColumn();
    } catch (Exception $e) {
        return false;
    }
}
function selfBackupEnsureTable($pdo, $table)
{
    $ddl = selfBackupTableDDL();
    if (!isset($ddl[$table])) {
        // Unknown table: only restore into it if it already exists.
        return selfBackupTableExists($pdo, $table);
    }
    try {
        $pdo->exec($ddl[$table]);
        return true;
    } catch (Exception $e) {
        return false;
    }
}
function selfBackupExport()
{
    global $db;
    $tables = [];
    foreach (selfBackupMainTables() as $t) {
        if (!selfBackupTableExists($db, $t)) {
            continue;
        }
        try {
            $tables[$t] = $db->query("SELECT * FROM \"{$t}\"")->fetchAll(PDO::FETCH_ASSOC);
        } catch (Exception $e) {
            $tables[$t] = [];
        }
        // Edit 53 — a PENDING ورود با سشن string is transient
        // credential material, not backup data: never export it
        // (the saved self_accounts session still backs up, as
        // before — that is the point of the full backup).
        if ($t === "self_login") {
            foreach ($tables[$t] as $i53 => $row53) {
                if (isset($row53["session_string"])) {
                    $tables[$t][$i53]["session_string"] = "";
                }
            }
        }
    }
    // Per-user DBs: every subscriber in selfbot_accounts PLUS every
    // selfbot_<uid>.db file on disk (a removed subscriber's file
    // is still backed up). Ali's own self state is in the main db.
    $uids = [];
    try {
        $uids = $db->query("SELECT user_id FROM selfbot_accounts")->fetchAll(PDO::FETCH_COLUMN);
    } catch (Exception $e) {
    }
    $dir = dirname(getenv("DB_PATH") ?: (__DIR__ . "/attack.db"));
    foreach (glob($dir . "/selfbot_*.db") ?: [] as $f) {
        if (preg_match("/selfbot_(\d+)\.db$/", $f, $m)) {
            $uids[] = (int)$m[1];
        }
    }
    $uids = array_values(array_unique(array_map("intval", (array)$uids)));
    $userDbs = [];
    foreach ($uids as $uid) {
        if ($uid <= 0) {
            continue;
        }
        $path = selfUserDbPath($uid);
        if (!is_file($path)) {
            continue;
        }
        try {
            $pdo = new PDO("sqlite:" . $path);
            $pdo->setAttribute(PDO::ATTR_ERRMODE, PDO::ERRMODE_EXCEPTION);
            $names = $pdo->query("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")->fetchAll(PDO::FETCH_COLUMN);
            $ut = [];
            foreach ($names as $n) {
                $ut[$n] = $pdo->query("SELECT * FROM \"{$n}\"")->fetchAll(PDO::FETCH_ASSOC);
                if ($n === "self_login") {
                    foreach ($ut[$n] as $i53 => $row53) {
                        if (isset($row53["session_string"])) {
                            $ut[$n][$i53]["session_string"] = "";
                        }
                    }
                }
            }
            $userDbs[(string)$uid] = ["tables" => $ut];
        } catch (Exception $e) {
            continue;
        }
    }
    return [
        "version" => 1,
        "created_at" => time(),
        "owner_id" => (int)OWNER_ID,
        "tables" => $tables,
        "user_dbs" => $userDbs,
    ];
}
// Restore one table's rows (INSERT OR REPLACE, so a re-import
// merges instead of duplicating). Row keys are filtered to the
// live columns, so an old backup never breaks on a newer schema.
// Returns the row count, or false when the table cannot be written.
function selfBackupRestoreRows($pdo, $table, $rows, $helperOwnerId = null)
{
    if (!is_array($rows) || !$rows) {
        return 0;
    }
    try {
        $cols = $pdo->query("PRAGMA table_info(\"{$table}\")")->fetchAll(PDO::FETCH_COLUMN, 1);
    } catch (Exception $e) {
        return false;
    }
    if (!$cols) {
        return false;
    }
    $keep = [];
    foreach ($rows as $row) {
        if (!is_array($row)) {
            continue;
        }
        $r = [];
        foreach ($row as $k => $v) {
            if (in_array($k, $cols, true)) {
                $r[$k] = $v;
            }
        }
        // Edit 39 — an OLD backup's self_helper rows carry the
        // global shape (id=1, no user_id): map them to the per-user
        // shape instead of dropping them (or worse, inserting a
        // NULL user_id). The owner id is the main DB's owner for
        // main tables, the file's uid for a per-user db.
        if ($table === "self_helper" && $helperOwnerId !== null && !isset($r["user_id"])) {
            if (isset($row["id"]) && (int)$row["id"] === 1) {
                $r["user_id"] = (int)$helperOwnerId;
            } else {
                continue;
            }
        }
        // Edit 49 — a backup import must NEVER overwrite a live
        // session with the backup's (older, possibly revoked)
        // one: that is a forced logout. When the live row already
        // holds a session_string, keep it; the backup session is
        // restored only into an empty/missing live row.
        if ($table === "self_accounts" && isset($r["user_id"])) {
            try {
                $live = $pdo->prepare(
                    "SELECT session_string FROM self_accounts WHERE user_id = ?");
                $live->execute([(int)$r["user_id"]]);
                $liveSession = $live->fetchColumn();
                if (is_string($liveSession) && $liveSession !== "") {
                    $r["session_string"] = $liveSession;
                }
            } catch (Exception $e) {
            }
        }
        if ($r) {
            $keep[] = $r;
        }
    }
    if (!$keep) {
        return 0;
    }
    $allCols = [];
    foreach ($keep as $r) {
        foreach (array_keys($r) as $k) {
            if (!in_array($k, $allCols, true)) {
                $allCols[] = $k;
            }
        }
    }
    try {
        $pdo->beginTransaction();
        $sql = "INSERT OR REPLACE INTO \"{$table}\" (\"" . implode("\", \"", $allCols) . "\") VALUES (" . implode(", ", array_fill(0, count($allCols), "?")) . ")";
        $stmt = $pdo->prepare($sql);
        $n = 0;
        foreach ($keep as $r) {
            $vals = [];
            foreach ($allCols as $c) {
                $vals[] = $r[$c] ?? null;
            }
            $stmt->execute($vals);
            $n++;
        }
        $pdo->commit();
        return $n;
    } catch (Exception $e) {
        try {
            $pdo->rollBack();
        } catch (Exception $e2) {
        }
        return false;
    }
}
// Restore a decoded backup array. $progress, when given, is called
// as $progress($label, $rows) after each table group so the import
// job can edit its loading message. Returns
// ["ok"=>bool, "restored"=>[label=>count], "skipped"=>[tables],
//  "error"=>""]. After import the running self picks the restored
// state up on its own: the Python processes re-read their DB rows
// on every tick/poll, and the supervisor starts a process for each
// restored active selfbot_accounts row on its next cycle — the
// import only writes the DBs, it never touches the processes.
function selfBackupRestore(array $data, $progress = null)
{
    if (($data["version"] ?? 0) !== 1 || !is_array($data["tables"] ?? null)) {
        return ["ok" => false, "restored" => [], "skipped" => [], "error" => "فایل بکاپ معتبر نیست."];
    }
    global $db;
    $restored = [];
    $skipped = [];
    foreach ($data["tables"] as $table => $rows) {
        if (!is_string($table) || !preg_match("/^[A-Za-z_][A-Za-z0-9_]*$/", $table) || !is_array($rows)) {
            $skipped[] = (string)$table;
            continue;
        }
        if (!selfBackupEnsureTable($db, $table)) {
            $skipped[] = $table;
            continue;
        }
        $n = selfBackupRestoreRows($db, $table, $rows, (int)OWNER_ID);
        if ($n === false) {
            $skipped[] = $table;
            continue;
        }
        $label = selfBackupTableLabel($table);
        $restored[$label] = ($restored[$label] ?? 0) + $n;
        if (is_callable($progress)) {
            $progress($label, $n);
        }
    }
    foreach ($data["user_dbs"] ?? [] as $uid => $udb) {
        $uid = (int)$uid;
        if ($uid <= 0 || !is_array($udb) || !is_array($udb["tables"] ?? null)) {
            continue;
        }
        try {
            $pdo = new PDO("sqlite:" . selfUserDbPath($uid));
            $pdo->setAttribute(PDO::ATTR_ERRMODE, PDO::ERRMODE_EXCEPTION);
            ensureSelfbotSchema($pdo);
            // The helper token lives in the main db, but a per-user
            // file restored from a backup that has the table keeps it.
            $pdo->exec("CREATE TABLE IF NOT EXISTS self_helper(user_id INTEGER PRIMARY KEY, token TEXT NOT NULL, bot_id INTEGER, username TEXT, set_at INTEGER)");
        } catch (Exception $e) {
            $skipped[] = "selfbot_" . $uid . ".db";
            continue;
        }
        foreach ($udb["tables"] as $table => $rows) {
            if (!is_string($table) || !preg_match("/^[A-Za-z_][A-Za-z0-9_]*$/", $table) || !is_array($rows)) {
                $skipped[] = "selfbot_" . $uid . ":" . (string)$table;
                continue;
            }
            if (!selfBackupTableExists($pdo, $table)) {
                $ddl = selfBackupTableDDL();
                if (!isset($ddl[$table])) {
                    $skipped[] = "selfbot_" . $uid . ":" . $table;
                    continue;
                }
                try {
                    $pdo->exec($ddl[$table]);
                } catch (Exception $e) {
                    $skipped[] = "selfbot_" . $uid . ":" . $table;
                    continue;
                }
            }
            $n = selfBackupRestoreRows($pdo, $table, $rows, $uid);
            if ($n === false) {
                $skipped[] = "selfbot_" . $uid . ":" . $table;
                continue;
            }
            $label = "سلف " . $uid . " — " . selfBackupTableLabel($table);
            $restored[$label] = ($restored[$label] ?? 0) + $n;
            if (is_callable($progress)) {
                $progress($label, $n);
            }
        }
    }
    return ["ok" => true, "restored" => $restored, "skipped" => $skipped, "error" => ""];
}
// Pending-import state, shared by the text-file import (kind
// 'text') and the full-backup import (kind 'backup'). The kind
// column is added to old DBs by a no-op ALTER.
function ensurePendingImportsKind()
{
    global $db;
    try {
        $db->exec("CREATE TABLE IF NOT EXISTS pending_imports(user_id INTEGER PRIMARY KEY, created_at INTEGER, kind TEXT DEFAULT 'text')");
    } catch (Exception $e) {
    }
    try {
        $db->exec("ALTER TABLE pending_imports ADD COLUMN kind TEXT DEFAULT 'text'");
    } catch (Exception $e) {
    }
}
function selfBackupPendingKind($uid)
{
    global $db;
    ensurePendingImportsKind();
    try {
        $stmt = $db->prepare("SELECT kind FROM pending_imports WHERE user_id = ? LIMIT 1");
        $stmt->execute([(int)$uid]);
        $k = $stmt->fetchColumn();
        return $k === false ? null : (string)$k;
    } catch (Exception $e) {
        return null;
    }
}
function selfBackupImportStart($uid)
{
    global $db;
    ensurePendingImportsKind();
    try {
        $stmt = $db->prepare("INSERT OR REPLACE INTO pending_imports (user_id, created_at, kind) VALUES (?, ?, 'backup')");
        $stmt->execute([(int)$uid, time()]);
        return true;
    } catch (Exception $e) {
        return false;
    }
}
function selfBackupImportCancel($uid)
{
    global $db;
    ensurePendingImportsKind();
    try {
        $stmt = $db->prepare("DELETE FROM pending_imports WHERE user_id = ? AND kind = 'backup'");
        $stmt->execute([(int)$uid]);
        return $stmt->rowCount() > 0;
    } catch (Exception $e) {
        return false;
    }
}
// Download a Telegram file (getFile + file download) into a temp
// file and return its path ("" on failure). A backup can be MBs,
// so the timeout is 120s, not the 30s the text import uses.
// TEST ONLY: TELEGRAM_FILE_BASE overrides the download base so the
// e2e suite can serve the file from localhost; unset in production.
function backupDownloadFile($fileId, $timeout = 120)
{
    $fileId = (string)$fileId;
    if ($fileId === "") {
        return "";
    }
    $file = bot("getFile", ["file_id" => $fileId]);
    $path = $file["result"]["file_path"] ?? "";
    if ($path === "") {
        return "";
    }
    $base = getenv("TELEGRAM_FILE_BASE") ?: ("https://api.telegram.org/file/bot" . TOKEN . "/");
    $ch = curl_init(rtrim($base, "/") . "/" . $path);
    curl_setopt($ch, CURLOPT_RETURNTRANSFER, true);
    curl_setopt($ch, CURLOPT_TIMEOUT, (int)$timeout);
    $data = curl_exec($ch);
    $dlCode = (int)curl_getinfo($ch, CURLINFO_HTTP_CODE);
    curl_close($ch);
    if ($data === false || $data === "" || $dlCode !== 200) {
        return "";
    }
    $tmp = tempnam(sys_get_temp_dir(), "teror_backup_");
    if ($tmp === false || file_put_contents($tmp, $data) === false) {
        return "";
    }
    return $tmp;
}
// ---- Edit 38 — helper bot (ست هلپر) ----
// The helper token is stored by the Python side (command 20) in
// self_helper, one row PER USER (Edit 39 — the old global id=1
// shape is migrated by setup_database.php). The PHP side only
// READS it here — never returns it to any client, never logs it.
// $uid is REQUIRED: a helper is looked up only in THAT user's own
// db (main db for Ali, selfbot_<uid>.db for a subscriber) — NEVER
// fall back to Ali's row for another uid.
function ensureSelfHelperTable($pdo = null)
{
    $pdo = $pdo ?: ($GLOBALS["db"] ?? null);
    if (!$pdo) {
        return false;
    }
    try {
        $pdo->exec("CREATE TABLE IF NOT EXISTS self_helper(user_id INTEGER PRIMARY KEY, token TEXT NOT NULL, bot_id INTEGER, username TEXT, set_at INTEGER)");
        return true;
    } catch (Exception $e) {
        return false;
    }
}
function selfHelperRow($uid)
{
    $uid = (int)$uid;
    if ($uid <= 0) {
        return null;
    }
    $pdo = selfDbFor($uid);
    if (!$pdo) {
        return null;
    }
    try {
        ensureSelfHelperTable($pdo);
        $stmt = $pdo->prepare("SELECT * FROM self_helper WHERE user_id = ?");
        $stmt->execute([$uid]);
        $row = $stmt->fetch(PDO::FETCH_ASSOC);
        return $row ?: null;
    } catch (Exception $e) {
        return null;
    }
}
function getAdminPermissions($adminId)
{
    global $db;
    $out = [];
    foreach (array_keys(adminPermissionKeys()) as $k) $out[$k] = true;
    try {
        $stmt = $db->prepare("SELECT perm_key, allowed FROM admin_permissions WHERE admin_id = ?");
        $stmt->execute([(int)$adminId]);
        foreach ($stmt->fetchAll(PDO::FETCH_ASSOC) as $r) {
            $out[$r["perm_key"]] = (int)$r["allowed"] === 1;
        }
    } catch (Exception $e) {}
    return $out;
}

function setAdminPermission($adminId, $key, $allowed)
{
    global $db;
    if (!isset(adminPermissionKeys()[$key])) return false;
    $stmt = $db->prepare("INSERT OR REPLACE INTO admin_permissions(admin_id, perm_key, allowed) VALUES(?, ?, ?)");
    return $stmt->execute([(int)$adminId, $key, $allowed ? 1 : 0]);
}

// Returns false (and sends a denial) when a non-owner admin runs a
// command of a section they have no permission for. Call it right
// after the isAdmin gate in a handler file; it is a no-op for
// commands with no permission key and for owners.
function enforceCommandPermission($text, $userId, $chatId)
{
    $key = commandPermissionKey($text);
    if ($key === null) return true;
    if (hasCommandPermission($userId, $key)) return true;
    bot("sendMessage", [
        "chat_id" => $chatId,
        "text" => "⛔ دسترسی به این دستور رو نداری.",
    ]);
    return false;
}

function maskToken($token)
{
    if (strlen($token) <= 10) {
        return "****";
    }

    return substr($token, 0, 6) . "…" . substr($token, -4);
}



function getScheduler()  
{  
    global $db;  
  
    $stmt = $db->query("  
        SELECT *  
        FROM scheduler  
        WHERE id = 1  
        LIMIT 1  
    ");  
  
    return $stmt->fetch(PDO::FETCH_ASSOC);  
}  
  
  
function setSchedulerStatus($status)  
{  
    global $db;  
  
    $stmt = $db->prepare("  
        UPDATE scheduler  
        SET enabled = ?  
        WHERE id = 1  
    ");  
  
    return $stmt->execute([  
        $status  
    ]);  
}  
  
  
function setSchedulerDelay($delay)  
{  
    global $db;  
  
    $stmt = $db->prepare("  
        UPDATE scheduler  
        SET delay = ?  
        WHERE id = 1  
    ");  
  
    return $stmt->execute([  
        $delay  
    ]);  
}  
  
  
function setSchedulerText($text)  
{  
    global $db;  
  
    $stmt = $db->prepare("  
        UPDATE scheduler  
        SET text = ?  
        WHERE id = 1  
    ");  
  
    return $stmt->execute([  
        $text  
    ]);  
}  
  
  
function setSchedulerTarget($chat_id, $username, $user_id)  
{  
    global $db;  
  
    $stmt = $db->prepare("  
        UPDATE scheduler  
        SET  
            chat_id = ?,  
            username = ?,  
            user_id = ?  
        WHERE id = 1  
    ");  
  
    return $stmt->execute([  
        $chat_id,  
        $username,  
        $user_id  
    ]);  
}  
  
function setSpamChat($chat_id)  
{  
    global $db;  
  
    // Edit 19: the scheduler reads scheduler.chat_id first and
    // spam_settings only as a fallback — keep both in sync, or
    // the panel would point the scheduler at a group the loop
    // never sends to.
    try {
        $stmt = $db->prepare("
            UPDATE scheduler
            SET chat_id = ?
            WHERE id = 1
        ");
        $stmt->execute([
            (int)$chat_id
        ]);
    } catch (Exception $e) {
    }
  
    $stmt = $db->prepare("  
        UPDATE spam_settings  
        SET chat_id = ?  
        WHERE id = 1  
    ");  
  
    return $stmt->execute([  
        $chat_id  
    ]);  
}  
  
function updateSchedulerLastSend()  
{  
    global $db;  
  
    $stmt = $db->prepare("  
        UPDATE scheduler  
        SET last_send = ?  
        WHERE id = 1  
    ");  
  
    return $stmt->execute([  
        time()  
    ]);  
}  
  
  

/*
====================
SCHEDULED SPAM (scheduler table, panel SPAM section)
Shared by the webhook self-trigger (index.php) and cron_spam.php.
====================
*/

// NOTE (Edit 13): the old tg://user?id= builder lived here. It is
// gone — buildMentions() (near entitiesToHtml) builds real
// text_mention entities instead. See runScheduledSpam() below.



function runScheduledSpam()
{
    // Sends one scheduled mention-spam message when it is due.
    // Returns true when a message was sent, false otherwise.
    // Safe to call on every webhook update and from cron: it exits
    // fast unless the scheduler is enabled AND its delay has passed.
    global $db;

    // Edit 70: only the webhook-active server fires scheduled
    // spam (failover excepted) — the peer's stale scheduler row
    // must never double-send. Before the heartbeat, so a stood-
    // down peer does not fake a live clock.
    if (!terorScheduledSpamRunsHere()) {
        return false;
    }

    $scheduler = getScheduler();
    if (!$scheduler) {
        return false;
    }

    if ((int)($scheduler["enabled"] ?? 0) !== 1) {
        return false;
    }

    // Edit 23: heartbeat — this tick happened, whatever follows.
    schedulerHeartbeat();

    $delay = (int)($scheduler["delay"] ?? 10);
    if ($delay < 10) {
        $delay = 10;
    }

    $lastSend = (int)($scheduler["last_send"] ?? 0);
    if ((time() - $lastSend) < $delay) {
        return false;
    }

    // Edit 21: the message is built by buildScheduledSpamMessage()
    // (the same builder the TEST button uses) — with no text there
    // is nothing to send, and that failure is now reported at START
    // instead of failing silently here on every tick.
    // Edit 25: every firing attempt records its outcome, so the
    // panel can show WHY nothing arrived instead of guessing.
    $built = buildScheduledSpamMessage();
    if (isset($built["error"])) {
        setSchedulerLastAttempt($built["error"]);
        return false;
    }
    $finalText = $built["text"];
    $mentionEntities = $built["entities"];

    $chat_id = schedulerChatId();
    if (!$chat_id) {
        setSchedulerLastAttempt("گروه ست نشده.");
        return false;
    }

    // Claim this slot BEFORE sending, so a concurrent cron run or a
    // second webhook tick cannot send the same scheduled message twice.
    updateSchedulerLastSend();

    // Rotate the sender across the active attackers for this group
    // (Edit 17: a bot muted in the group never sends the scheduled
    // spam there), exactly like .spam: each scheduled firing goes
    // out from the next bot in turn, so every relay bot takes part.
    $senders = getActiveSenders($chat_id);
    if (!$senders) {
        setSchedulerLastAttempt("فرستنده فعالی نیست.");
        return false;
    }
    $senderIndex = ((int)($scheduler["send_count"] ?? 0)) % count($senders);
    // Edit 92: rotate through all attackers until one lands.
    $result = null;
    for ($try92 = 0; $try92 < count($senders); $try92++) {
        $sender = $senders[($senderIndex + $try92) % count($senders)];
        $result = sendTaggedMessage($sender, $chat_id, $finalText, $mentionEntities);
        if (!empty($result["ok"])) break;
    }

    if (!empty($result["ok"])) {
        // Advance the rotation only when the send landed.
        $stmt = $db->prepare("
            UPDATE scheduler
            SET send_count = send_count + 1
            WHERE id = 1
        ");
        $stmt->execute();
        setSchedulerLastAttempt("فرستاده شد.");
        return true;
    }

    setSchedulerLastAttempt("ارسال نشد: " . ($result["description"] ?? "خطای تلگرام"));
    return false;
}




/*
====================
SCHEDULED SPAM WATCHDOG (code-only cron)
====================

The loop in cron_loop.php is the scheduler's clock: it calls
runScheduledSpam() every 60s even when the group is quiet, so a
scheduled firing lands on time instead of waiting for the next
message to arrive. ensureCronLoop() spawns it detached from the
webhook; the loop is cheap (one SELECT per cycle while idle) and
shares the same database, so no Railway cron service, no external
cron service and no dashboard setup are needed.

Liveness is checked via /proc (no posix extension needed) and the
PID file lives next to the database, so a container restart leaves
a stale PID and the next webhook request respawns the loop.
*/

function cronLoopPidFile()
{
    $dbPath = getenv("DB_PATH") ?: __DIR__ . "/attack.db";
    return dirname($dbPath) . "/cron_loop.pid";
}

function cronLoopIsAlive($pid)
{
    $pid = (int)$pid;
    if ($pid <= 0) {
        return false;
    }
    if (!file_exists("/proc/" . $pid)) {
        return false;
    }
    // Edit 23: a bare /proc/<pid> check is NOT enough — after a
    // container restart (every deploy) the old PID can be reused by
    // an unrelated process, and the loop would then never respawn:
    // START on, nothing ever sent (the Edit 23 spam bug — TEST
    // worked because it sends synchronously, START never did).
    // The process must really be this loop.
    $cmdline = @file_get_contents("/proc/" . $pid . "/cmdline");
    if ($cmdline === false || $cmdline === "") {
        return false;
    }
    return str_contains($cmdline, "cron_loop.php");
}

// Edit 23: scheduler heartbeat — every tick (loop, webhook or mini
// app) stamps last_tick, so the panel can SHOW whether the clock
// is alive instead of the scheduler dying silently. Only stamped
// while enabled, and at most once per 5s.
function schedulerHeartbeat()
{
    global $db;
    $stmt = $db->prepare("
        UPDATE scheduler
        SET last_tick = ?
        WHERE id = 1 AND (last_tick IS NULL OR last_tick < ? - 5)
    ");
    $stmt->execute([time(), time()]);
}

function schedulerLoopAlive()
{
    $s = getScheduler();
    if (!$s) {
        return false;
    }
    $tick = (int)($s["last_tick"] ?? 0);
    return $tick > 0 && (time() - $tick) <= 40;
}

function schedulerLastTickAge()
{
    $s = getScheduler();
    $tick = (int)($s["last_tick"] ?? 0);
    return $tick > 0 ? (time() - $tick) : -1;
}

// Edit 25 — the scheduler used to fail SILENTLY: START on, loop
// dead, no text, no group, no senders — every firing just returned
// false and nobody could see why. The last firing attempt and the
// last loop error are now written into the scheduler row, and the
// panel shows them, so a dead scheduler explains itself instead of
// looking exactly like a working one.
// Times are Tehran (UTC+3:30, fixed — Iran has no DST since 2022).
function schedulerTehranTime()
{
    return gmdate("H:i:s", time() + 12600);
}

function setSchedulerLastAttempt($text)
{
    global $db;
    try {
        $stmt = $db->prepare("UPDATE scheduler SET last_attempt = ? WHERE id = 1");
        $stmt->execute([schedulerTehranTime() . " — " . $text]);
    } catch (Exception $e) {
    }
}

function setSchedulerLoopError($text)
{
    global $db;
    try {
        $stmt = $db->prepare("UPDATE scheduler SET loop_error = ? WHERE id = 1");
        $stmt->execute([mb_substr($text, 0, 120)]);
    } catch (Exception $e) {
    }
}

function clearSchedulerLoopError()
{
    global $db;
    try {
        $db->exec("UPDATE scheduler SET loop_error = '' WHERE id = 1");
    } catch (Exception $e) {
    }
}

function ensureCronLoop()
{
    // Only the web server spawns the loop. Plain CLI runs
    // (cron_spam.php, cron_loop.php itself) must not respawn it.
    // php -S reports sapi "cli" too, but it sets SERVER_SOFTWARE;
    // a plain CLI run does not.
    if (empty($_SERVER["SERVER_SOFTWARE"])) {
        return;
    }
    // Edit 70: spawning stays ungated on purpose — the loop may
    // exist on the non-active peer, but its ticks stand down in
    // runScheduledSpam()/cron_loop.php. Keeping the process
    // alive is what lets scheduled spam resume here the moment
    // failover (or a webhook switch) makes this server active,
    // with no web request needed to respawn it.
    if (!function_exists("shell_exec")) {
        return;
    }

    $pidFile = cronLoopPidFile();
    $lockFile = $pidFile . ".lock";
    $lock = @fopen($lockFile, "c");
    if (!$lock) {
        return;
    }
    if (!flock($lock, LOCK_EX)) {
        fclose($lock);
        return;
    }

    $oldPid = (int)@file_get_contents($pidFile);
    if ($oldPid > 0 && cronLoopIsAlive($oldPid)) {
        flock($lock, LOCK_UN);
        fclose($lock);
        return; // already running
    }

    // Spawn detached: it outlives this request. The loop re-reads
    // the DB every cycle, so scheduler changes apply without a
    // restart. CRON_LOOP_CMD is a test-only override (default php).
    $phpCmd = getenv("CRON_LOOP_CMD") ?: "php";
    $script = __DIR__ . "/cron_loop.php";
    $cmd = "nohup " . $phpCmd . " " . escapeshellarg($script) . " > /dev/null 2>&1 & echo $!";
    $out = @shell_exec($cmd);
    $pid = (int)trim((string)$out);
    if ($pid > 0) {
        @file_put_contents($pidFile, (string)$pid);
    } else {
        // Edit 25: a failed spawn used to die silently — now the
        // panel shows it (the loop clears the error once alive).
        setSchedulerLoopError("ساعت روشن نشد (spawn ناموفق).");
    }

    flock($lock, LOCK_UN);
    fclose($lock);
}


/*  
====================  
SPAM TARGETS  
====================  
*/  
  
function addSpamTarget(  
    $user_id,  
    $username,  
    $first_name,  
    $created_by  
){  
    global $db;  
  
    $stmt = $db->prepare("  
        INSERT OR IGNORE INTO spam_targets  
        (  
            user_id,  
            username,  
            first_name,  
            created_by,  
            created_at  
        )  
        VALUES  
        (  
            ?,  
            ?,  
            ?,  
            ?,  
            ?  
        )  
    ");  
  
    return $stmt->execute([  
        $user_id,  
        $username,  
        $first_name,  
        $created_by,  
        time()  
    ]);  
}  
  
  
/*
All spam targets: the real rows plus pending-by-username rows
(user_id 0, mentioned as "@username" text until their id is
known — buildMentions handles those).
*/
function getAllSpamTargets()
{
    $all = getSpamTargets();
    foreach (getPendingUsers("spam") as $p) {
        $all[] = [
            "id" => 0,
            "user_id" => 0,
            "username" => $p["username"],
            "first_name" => "",
            "pending" => true,
        ];
    }
    return $all;
}

function getSpamTargets()  
{  
    global $db;  
  
    $stmt = $db->query("  
        SELECT *  
        FROM spam_targets  
        ORDER BY id ASC  
    ");  
  
    return $stmt->fetchAll(PDO::FETCH_ASSOC);  
}  
  
  
function getSpamTarget($user_id)  
{  
    global $db;  
  
    $stmt = $db->prepare("  
        SELECT *  
        FROM spam_targets  
        WHERE user_id = ?  
        LIMIT 1  
    ");  
  
    $stmt->execute([  
        $user_id  
    ]);  
  
    return $stmt->fetch(PDO::FETCH_ASSOC);  
}  
  
  
function deleteSpamTarget($id)  
{  
    global $db;  
  
    $stmt = $db->prepare("  
        DELETE FROM spam_targets  
        WHERE id = ?  
    ");  
  
    return $stmt->execute([  
        $id  
    ]);  
}  
  
  
function clearSpamTargets()  
{  
    global $db;  
  
    $db->exec("  
        DELETE FROM spam_targets  
    ");  

    // Edit 20: CLEAR ALL must also wipe the pending (username-only)
    // rows — the chat links Ali once pasted as targets lived there,
    // invisible in the list, so CLEAR ALL never removed them.
    try {
        $db->exec("
            DELETE FROM pending_spam_targets
        ");
    } catch (Exception $e) {
    }
  
    return true;  
}  
  
  
/*
====================
SPAM TARGETS LIST (Edit 20)
====================
Shared renderer for the panel TARGETS LIST (used by the list
button and after a delete). Shows real rows AND pending rows
(username-only targets that never resolved — including the chat
links Ali once pasted as targets, which used to be invisible
and undeletable). Pending rows carry a delete button keyed by
an md5 prefix of the username: the pending table has no numeric
id, and a raw username (or a pasted link) can be longer than the
64-byte callback_data limit.
*/
function renderSpamTargetsList($chat_id, $message_id)
{
    $targets = getAllSpamTargets();

    $text = "『 👥 𝗧𝗔𝗥𝗚𝗘𝗧𝗦 』\n\n";

    $keyboard = [];

    if (!$targets) {

        $text .= "❌ No targets.";

    } else {

        foreach ($targets as $i => $target) {

            $num = $i + 1;

            $name = trim(
                $target["first_name"] ?? ""
            );

            if ($name == "") {
                $name = "Unknown";
            }

            $username = trim(
                $target["username"] ?? ""
            );

            if ($username != "") {

                if ($username[0] != "@") {
                    $username = "@" . $username;
                }

                $usernameText = $username;

            } else {

                $usernameText = "❌ No username";
            }

            $user_id = $target["user_id"] ?? 0;

            if (!empty($target["pending"])) {

                // A pasted chat link is long — show only its head.
                $shown = $usernameText;
                if (strlen($shown) > 30) {
                    $shown = substr($shown, 0, 30) . "…";
                }

                $text .=
                    "{$num}. ⏳ {$shown} (در انتظار)\n" .
                    "🆔 در انتظار\n\n";

                $keyboard[] = [

                    [
                        "text" => "🗑 Delete {$num}",
                        "callback_data" => "spam_target_delete_pend_" . substr(md5(ltrim($target["username"], "@")), 0, 12),
                        "style" => "danger"
                    ]

                ];

            } else {

                $text .=
                    "{$num}. 👤 {$name}\n" .
                    "🔗 {$usernameText}\n" .
                    "🆔 <code>{$user_id}</code>\n\n";

                $keyboard[] = [

                    [
                        "text" => "🗑 Delete {$num}",
                        "callback_data" => "spam_target_delete_" . $target["id"],
                        "style" => "danger"
                    ]

                ];
            }
        }

        $keyboard[] = [

            [
                "text" => "🗑 CLEAR ALL",
                "callback_data" => "spam_target_clear_confirm",
                "style" => "danger"
            ]

        ];
    }

    $keyboard[] = [

        [
            "text" => "🔙 BACK",
            "callback_data" => "panel_spam",
            "style" => "danger"
        ]

    ];

    bot("editMessageText", [
        "chat_id" => $chat_id,
        "message_id" => $message_id,
        "parse_mode" => "HTML",
        "text" => $text,
        "reply_markup" => json_encode([
            "inline_keyboard" => $keyboard
        ])
    ]);
}

/*
====================
SCHEDULER GROUP LABEL (Edit 20)
====================
Human-readable label for the scheduler's group, shown in the
panel so the set group is visible, changeable and deletable —
it used to be invisible, and ADD TARGET silently overwrote it
with the current chat, which is how Ali's PV became the
scheduler's group. A positive id is a user PV, not a group.
*/
function spamGroupLabel($chatId)
{
    $chatId = (int)$chatId;

    if ($chatId === 0) {
        return "";
    }

    if ($chatId > 0) {
        return "👤 پی‌وی کاربر — ID {$chatId} (گروه نیست!)";
    }

    $res = bot("getChat", ["chat_id" => $chatId]);

    if (!empty($res["ok"]) && is_array($res["result"] ?? null)) {
        $r = $res["result"];
        $title = trim($r["title"] ?? "");
        $un = trim($r["username"] ?? "");
        if ($title !== "") {
            return $title . ($un !== "" ? " (@{$un})" : "") . " — {$chatId}";
        }
    }

    return "ID {$chatId} (ربات توی گروه نیست؟)";
}

/*  
====================  
SPAM PANEL  
====================  
*/  
  
// Edit 21 — the scheduler's target chat, resolved the same way
// runScheduledSpam does: the scheduler row first, spam_settings
// as the fallback (older panel flows stored it there).
function schedulerChatId()
{
    global $db;

    $s = getScheduler();
    $chatId = (int)($s["chat_id"] ?? 0);
    if ($chatId !== 0) {
        return $chatId;
    }
    $stmt = $db->query("
        SELECT chat_id
        FROM spam_settings
        WHERE id = 1
        LIMIT 1
    ");
    $row = $stmt->fetch(PDO::FETCH_ASSOC);
    return (int)($row["chat_id"] ?? 0);
}

// Edit 21 — set last_send directly. START resets it to 0 so the
// first message fires on the next loop tick instead of waiting
// out a stale delay.
function setSchedulerLastSend($ts)
{
    global $db;

    $stmt = $db->prepare("
        UPDATE scheduler
        SET last_send = ?
        WHERE id = 1
    ");
    return $stmt->execute([
        (int)$ts
    ]);
}

// Edit 21 — builds the exact message the scheduler would send
// right now: the saved text + the targets as mentions (text_mention
// entities, shifted past the text). Returns
// ["text"=>..., "entities"=>[...]] or ["error"=> "fa reason"].
// The scheduler REQUIRES a text — with no text it never sends
// anything (that silent no-send was the Edit 21 spam bug: START
// looked alive while nothing could ever fire).
function buildScheduledSpamMessage()
{
    $scheduler = getScheduler();
    if (!$scheduler) {
        return ["error" => "زمان‌بندی پیدا نشد."];
    }
    $text = trim($scheduler["text"] ?? "");
    if ($text === "") {
        return ["error" => "متن تنظیم نشده — با CHANGE TEXT یه متن بذار."];
    }
    // getAllSpamTargets includes pending-by-username rows, mentioned
    // as "@username" text until their id is known.
    // Edit 18: no targets no longer blocks the scheduler — the
    // text alone goes out. (A target that exists but builds to
    // no mention text still blocks, as before.)
    $targets = getAllSpamTargets();
    $mentionEntities = [];
    $finalText = $text;
    if ($targets) {
        $built = buildMentions($targets);
        if ($built["text"] === "") {
            return ["error" => "تارگت‌ها منشن نمی‌شن — تارگت‌ها رو چک کن."];
        }
        // Shift the mention entities past the enemy text + blank line.
        $mentionEntities = $built["entities"];
        if (!empty($mentionEntities)) {
            $shift = utf16Len($text . "\n\n");
            foreach ($mentionEntities as &$e) {
                $e["offset"] += $shift;
            }
            unset($e);
        }
        $finalText = $text . "\n\n" . $built["text"];
    }
    return ["text" => $finalText, "entities" => $mentionEntities];
}

// Edit 21 — every reason the scheduled spam could NOT fire right
// now. START used to enable the scheduler blindly and the loop
// then failed silently (no text / no group / bot not in the group
// / no active sender) — from the outside it just looked dead.
// Now START refuses to enable until this is empty, and the panel
// shows the problems.
function checkSchedulerReady()
{
    $problems = [];
    $scheduler = getScheduler();
    if (!$scheduler) {
        return ["زمان‌بندی پیدا نشد."];
    }
    $chatId = schedulerChatId();
    if ($chatId === 0) {
        $problems[] = "گروه ست نشده — با 🔗 SET GROUP گروه رو ست کن.";
    } elseif ($chatId > 0) {
        $problems[] = "این آیدی پی‌وی یه کاربره (ID {$chatId})، نه یه گروه — با 🔗 SET GROUP گروه واقعی رو ست کن.";
    }
    $text = trim($scheduler["text"] ?? "");
    if ($text === "") {
        $problems[] = "متن تنظیم نشده — با ✏️ CHANGE TEXT یه متن بذار.";
    }
    if ($chatId < 0) {
        // Is the main bot actually in the group? A bot that was
        // never added (or was kicked) makes every firing fail.
        $member = bot("getChatMember", ["chat_id" => $chatId, "user_id" => (int)BOT_ID]);
        $status = $member["result"]["status"] ?? "";
        if (empty($member["ok"]) || !in_array($status, ["member", "administrator", "creator"], true)) {
            $problems[] = "ربات اصلی توی گروه نیست — اول ربات رو به گروه اضافه کن.";
        }
        // At least one attacker must be able to send in this group.
        if (!getActiveSenders($chatId)) {
            $problems[] = "همه اتکرها برای این گروه خاموش هستن — از بخش 👥 گروه‌ها یکی رو روشن کن.";
        }
    }
    return $problems;
}


function showSpamPanel($chat_id, $message_id)
{
    $scheduler = getScheduler();

    if(!$scheduler){
        bot("editMessageText",[
            "chat_id"=>$chat_id,
            "message_id"=>$message_id,
            "text"=>"❌ Scheduler not found."
        ]);
        return;
    }

    $status = ($scheduler["enabled"] ?? 0)
        ? "🟢 ON"
        : "🔴 OFF";

    $delay = (int)($scheduler["delay"] ?? 60);

    $text = trim($scheduler["text"] ?? "");

    if($text == ""){
        $text = "Not Set";
    }

    // Edit 20: the set group is shown here, so it can be seen,
    // changed and deleted like the target list.
    $groupId = (int)($scheduler["chat_id"] ?? 0);
    $groupLabel = spamGroupLabel($groupId);
    if ($groupLabel === "") {
        $groupLabel = "Not set";
    }

    // Edit 21: the panel shows whether the scheduler can actually
    // fire — START used to enable it blindly while the loop failed
    // silently (no text / no group / bot not in the group).
    $readyProblems = checkSchedulerReady();
    if ($readyProblems) {
        $readyLine = "⚠️ آماده نیست:\n• " . implode("\n• ", $readyProblems);
    } else {
        $readyLine = "✅ آماده — با START شروع می‌شه";
    }

    // Edit 23: the scheduler clock is visible now — a dead loop
    // used to look exactly like a working one (START on, nothing
    // ever sent). The heartbeat is stamped by every tick.
    $tickAge = schedulerLastTickAge();
    $loopLine = schedulerLoopAlive()
        ? "⏱ ساعت: 🟢 فعال (آخرین تیک {$tickAge} ثانیه پیش)"
        : "⏱ ساعت: 🔴 خوابیده — با هر پیام یا اکشن مینی‌اپ دوباره روشن می‌شه";
    // Edit 25: the last firing attempt + the last loop error, so the
    // panel says what happened instead of staying silent.
    $lastAttempt = trim($scheduler["last_attempt"] ?? "");
    $attemptLine = ($lastAttempt !== "")
        ? "\n📋 آخرین تلاش: {$lastAttempt}"
        : "";
    $loopErr = trim($scheduler["loop_error"] ?? "");
    $loopErrLine = ($loopErr !== "")
        ? "\n⚠️ خطای ساعت: {$loopErr}"
        : "";


    bot("editMessageText",[
        "chat_id"=>$chat_id,
        "message_id"=>$message_id,
        "parse_mode"=>"HTML",

        "text"=>
"『 💣 𝗦𝗣𝗔𝗠 𝗣𝗔𝗡𝗘𝗟 』

📡 Status:
{$status}

👥 Group:
{$groupLabel}

⏱️ Delay:
{$delay}s

📝 Text:
{$text}

{$readyLine}

{$loopLine}{$attemptLine}{$loopErrLine}\n\nSelect option 👇",

        "reply_markup"=>json_encode([
            "inline_keyboard"=>[

                [
                    [
                        "text"=>"▶️ 𝗦𝗧𝗔𝗥𝗧",
                        "callback_data"=>"spam_start",
                        "style"=>"success"
                    ],
                    [
                        "text"=>"⏹️ 𝗦𝗧𝗢𝗣",
                        "callback_data"=>"spam_stop",
                        "style"=>"danger"
                    ]
                ],
                [
                    [
                        "text"=>"🎯 𝗔𝗗𝗗 𝗧𝗔𝗥𝗚𝗘𝗧",
                        "callback_data"=>"spam_target",
                        "style"=>"success"
                    ],
                    [
                        "text"=>"🔗 𝗦𝗘𝗧 𝗚𝗥𝗢𝗨𝗣",
                        "callback_data"=>"spam_set_group",
                        "style"=>"primary"
                    ]
                ],

                // Edit 20: only when a group is set — change it or
                // delete it (the group row lives next to the target
                // list, with the same change/delete shape).
                ...( $groupId !== 0 ? [[
                    [
                        "text"=>"🔄 عوض کردن گروه",
                        "callback_data"=>"spam_set_group",
                        "style"=>"primary"
                    ],
                    [
                        "text"=>"🗑 حذف گروه",
                        "callback_data"=>"spam_group_clear",
                        "style"=>"danger"
                    ]
                ]] : []),

                [
                    [
                        "text"=>"👥 𝗧𝗔𝗥𝗚𝗘𝗧𝗦 𝗟𝗜𝗦𝗧",
                        "callback_data"=>"spam_targets_list",
                        "style"=>"success"
                    ]
                ],

                [
                    [
                        "text"=>"✏️ 𝗖𝗛𝗔𝗡𝗚𝗘 𝗧𝗘𝗫𝗧",
                        "callback_data"=>"spam_text",
                        "style"=>"primary"
                    ]
                ],

                [
                    [
                        "text"=>"➖ 10s",
                        "callback_data"=>"spam_delay_down",
                        "style"=>"primary"
                    ],
                    [
                        "text"=>"➕ 10s",
                        "callback_data"=>"spam_delay_up",
                        "style"=>"primary"
                    ]
                ],

                [
                    [
                        "text"=>"➖ 1m",
                        "callback_data"=>"spam_delay_minus60",
                        "style"=>"primary"
                    ],
                    [
                        "text"=>"➕ 1m",
                        "callback_data"=>"spam_delay_plus60",
                        "style"=>"primary"
                    ]
                ],

                [
                    [
                        "text"=>"🔙 𝗕𝗔𝗖𝗞",
                        "callback_data"=>"panel_back",
                        "style"=>"danger"
                    ]
                ]

            ]
        ])
    ]);
}

/*
====================
LONG OPERATION SAFETY CONTROLS
====================
*/

// Edit 19 — per-chat long operations: every spam / repeat /
// replay is keyed by its TARGET chat, so several groups can run
// at once and one group never blocks another. The lock and the
// stop flag live in files named after the chat id; a stop for
// one chat never touches the others. (The old single
// operation.lock / operation.stop files are no longer used.)
function opLockFile($chatId){
    return __DIR__ . "/operation-" . (int)$chatId . ".lock";
}

function opStopFile($chatId){
    return __DIR__ . "/operation-" . (int)$chatId . ".stop";
}

// The chats with a long operation REALLY running right now
// (a lock file alone proves nothing — probes create one too —
// so each file is tested for a held flock).
function getActiveOpChats(){
    $chats = [];
    foreach (glob(__DIR__ . "/operation-*.lock") ?: [] as $f) {
        if (!preg_match('/operation-(-?\d+)\.lock$/', $f, $m)) {
            continue;
        }
        $h = @fopen($f, "c+");
        if (!$h) {
            continue;
        }
        if (!@flock($h, LOCK_EX | LOCK_NB)) {
            $chats[] = (int)$m[1];
        } else {
            @flock($h, LOCK_UN);
        }
        fclose($h);
    }
    return $chats;
}

function requestLongOperationStop($chatId = null){
    if ($chatId === null) {
        // No chat given (a .stop from a private chat): stop every
        // running operation — the old global behaviour.
        $ok = true;
        foreach (getActiveOpChats() as $c) {
            if (file_put_contents(opStopFile($c), (string)time(), LOCK_EX) === false) {
                $ok = false;
            }
        }
        return $ok;
    }
    return file_put_contents(opStopFile($chatId), (string)time(), LOCK_EX) !== false;
}

function clearLongOperationStop($chatId){
    $file = opStopFile($chatId);
    if(is_file($file)){
        @unlink($file);
    }
}

function isLongOperationStopRequested($chatId){
    return is_file(opStopFile($chatId));
}

function acquireLongOperationLock($chatId){
    $handle = @fopen(opLockFile($chatId), "c+");
    if(!$handle){
        return false;
    }
    if(!@flock($handle, LOCK_EX | LOCK_NB)){
        fclose($handle);
        return false;
    }
    return $handle;
}

function releaseLongOperationLock($handle){
    if(is_resource($handle)){
        @flock($handle, LOCK_UN);
        @fclose($handle);
    }
}

/* Edit 70 — current-server indicator (مشخصات / مینی‌اپ).
   Which of the two Railway servers is THIS process, and which one
   holds the webhook + mini-app + attacker? Mirrors
   rm_server_identity() in railway_migrate.php (kept dependency-
   free here so any PHP entry point can show it): TEROR_SERVER_ID
   env (set on the new service at provisioning) wins, then domain
   matching against the migration state, then 'old' (the original
   single server). Never throws; unknown state = single server. */
function terorServerIdentity()
{
    // Edit 92 FULL ROLLBACK: single old server only, whatever
    // env/migration state/webhook cache claim.
    $own92 = trim((string)(getenv('RAILWAY_PUBLIC_DOMAIN') ?: ''));
    $own92 = preg_replace('#^https?://#i', '', $own92);
    $own92 = explode('/', $own92)[0];
    $region92 = trim((string)(getenv('RAILWAY_REPLICA_REGION')
        ?: (getenv('RAILWAY_REGION') ?: '')));
    return [
        'this_server' => 'old',
        'this_label_fa' => 'سرور اصلی (قبلی)',
        'this_domain' => $own92,
        'active_server' => 'old',
        'active_label_fa' => 'سرور اصلی (قبلی)',
        'is_active_server' => true,
        'peer_server' => 'new',
        'peer_domain' => '',
        'old_domain' => $own92,
        'new_domain' => '',
        'has_peer' => false,
        'region' => $region92 !== '' ? $region92 : null,
        'runs_fa' => 'وبهوک + مینی‌اپ + اتکر روی این سروره',
        'single_server92' => true,
    ];
    global $db;
    $clean = function ($d) {
        $d = trim((string)$d);
        $d = preg_replace('#^https?://#i', '', $d);
        $d = explode('/', $d)[0];
        return rtrim(preg_replace('/:\d+$/', '', $d), '.');
    };
    $oldDomain = '';
    $newDomain = '';
    $active = 'old';
    try {
        if (isset($db) && $db instanceof PDO) {
            $row = $db->query(
                "SELECT state_json FROM railway_migration WHERE id = 1"
            )->fetch(PDO::FETCH_ASSOC);
            $state = $row ? json_decode($row['state_json'], true) : null;
            if (is_array($state)) {
                $oldDomain = $clean($state['old_domain'] ?? '');
                $newDomain = $clean($state['domain'] ?? '');
                $active = (($state['active'] ?? 'old') === 'new')
                    ? 'new' : 'old';
            }
            // Edit 71: fresh getWebhookInfo probe cache (written
            // by the supervisor) beats diverging state copies.
            $stmt71 = $db->prepare(
                "SELECT key, value FROM selfbot_state WHERE key IN "
                . "('webhook_active_server','webhook_active_at')");
            $stmt71->execute();
            $kv71 = [];
            foreach ($stmt71->fetchAll(PDO::FETCH_ASSOC) as $r71) {
                $kv71[$r71['key']] = $r71['value'];
            }
            if (in_array($kv71['webhook_active_server'] ?? '',
                    ['old', 'new'], true)
                    && time() - (int)($kv71['webhook_active_at']
                        ?? 0) < 600) {
                $active = $kv71['webhook_active_server'];
            }
        }
    } catch (Throwable $e) {
        // No migration table yet: single-server install.
    }
    $own = $clean(getenv('RAILWAY_PUBLIC_DOMAIN') ?: '');
    $id = strtolower(trim((string)(getenv('TEROR_SERVER_ID') ?: '')));
    if ($id !== 'old' && $id !== 'new') {
        if ($own !== '' && $newDomain !== '' && $own === $newDomain
                && $newDomain !== $oldDomain) {
            $id = 'new'; // Edit 81 stale-domain guard
        } else {
            $id = 'old';
        }
    }
    $label = function ($sid) {
        return $sid === 'new' ? 'سرور جدید' : 'سرور اصلی (قبلی)';
    };
    $region = trim((string)(getenv('RAILWAY_REPLICA_REGION')
        ?: (getenv('RAILWAY_REGION') ?: '')));
    return [
        'this_server' => $id,
        'this_label_fa' => $label($id),
        'this_domain' => $own !== '' ? $own
            : ($id === 'new' ? $newDomain : $oldDomain),
        'active_server' => $active,
        'active_label_fa' => $label($active),
        'is_active_server' => $id === $active,
        'peer_server' => $id === 'new' ? 'old' : 'new',
        'peer_domain' => ($pd80 = $clean(getenv('TEROR_PEER_DOMAIN') ?: '')) !== '' ? $pd80 : ($id === 'new' ? $oldDomain : $newDomain),
        'old_domain' => $oldDomain,
        'new_domain' => $newDomain,
        // TEROR_SERVER_ID=new alone proves a peer (the original)
        // exists, even if this volume's migration-state copy
        // predates the domain being recorded.
        'has_peer' => $pd80 !== '' || $newDomain !== '' || $id === 'new',
        'region' => $region !== '' ? $region : null,
        'runs_fa' => $id === $active
            ? 'وبهوک + مینی‌اپ + اتکر روی این سروره'
            : 'وبهوک/مینی‌اپ/اتکر روی ' . $label($active)
                . 'ه؛ این سرور فقط سلف‌های واگذارشده رو اجرا می‌کنه',
    ];
}


/* Edit 87 SAFE ROLLBACK proxy: webhook + mini-app api may land
 * on the NEW server (webhook-active=new), but ALL state writes
 * and login must happen on OLD only — divergent DB copies and
 * sessions created on new are what killed every moved account.
 * On new, forward the raw request to old (HMAC-signed with the
 * bot token so old can tell a real proxy hop) and relay the
 * response verbatim. If old is unreachable: mini-app gets a
 * visible Persian error, webhook gets 500 so Telegram retries
 * — never write locally on new and diverge. */
function terorProxyToOld87($path)
{
    return; // Edit 92: proxy disabled, single server.
    if (!empty($_SERVER['HTTP_X_TEROR_PROXY87'])) {
        return; // already a proxy hop; process locally
    }
    $id = terorServerIdentity();
    if (($id['this_server'] ?? 'old') !== 'new') {
        return;
    }
    $old = trim((string)($id['old_domain'] ?? ''));
    $own = trim((string)($id['this_domain'] ?? ''));
    if ($old === '' || $old === $own) {
        return;
    }
    $body = (string)file_get_contents('php://input');
    $sig = hash_hmac('sha256', $body, (string)TOKEN);
    $ctx = stream_context_create(['http' => [
        'method' => 'POST',
        'header' => "Content-Type: application/json\r\n"
            . "X-Teror-Proxy87: " . $sig . "\r\n",
        'content' => $body,
        'timeout' => 25,
        'ignore_errors' => true,
    ]]);
    $resp = @file_get_contents('https://' . $old . $path, false, $ctx);
    if ($resp === false) {
        error_log('proxy87: old server unreachable for ' . $path);
        if (strpos($path, 'api.php') !== false) {
            header('Content-Type: application/json; charset=utf-8');
            http_response_code(502);
            echo json_encode(['ok' => false, 'error' =>
                'سرور اصلی در دسترس نیست — چند لحظه دیگه دوباره تلاش کن.'],
                JSON_UNESCAPED_UNICODE);
        } else {
            http_response_code(500);
            echo 'proxy87 old unreachable';
        }
        exit;
    }
    $code = 200;
    foreach (($http_response_header ?? []) as $h) {
        if (preg_match('#^HTTP/\S+ (\d+)#', $h, $m)) {
            $code = (int)$m[1];
        }
    }
    http_response_code($code);
    echo $resp;
    exit;
}

/* One-line Persian indicator for مشخصات-style text surfaces. */
function terorServerLineFa()
{
    $s = terorServerIdentity();
    $line = '🖥 سرور فعلی: <b>' . $s['this_label_fa'] . '</b>';
    if ($s['has_peer']) {
        $line .= ' — سرور فعال (وبهوک/مینی‌اپ/اتکر): <b>'
            . $s['active_label_fa'] . '</b>';
    }
    if (!empty($s['this_domain'])) {
        $line .= "\n🌐 دامنه این سرور: <code>" . $s['this_domain']
            . '</code>';
    }
    if (!empty($s['region'])) {
        $line .= "\n📍 ریجن: <b>" . $s['region'] . '</b>';
    }
    return $line;
}

/* Edit 70 integration — scheduled spam is single-active with the
   webhook: both instances run cron_loop.php against their own
   diverging DB copies, so without this gate the peer would send
   the same scheduled spam from its stale scheduler row (double
   spam, uncoordinated rotation). Only the webhook-active server
   fires; the peer stands down. Failover is the one exception,
   mirroring account_assigned_here() in selfbot/main.py: the
   supervisor sets split_failover=1 in selfbot_state only after
   the active server is confirmed unreachable (>300s + health
   probe), and then this instance runs everything, scheduler
   included. Single-server installs are unchanged. */
function terorScheduledSpamRunsHere()
{
    return true; // Edit 92 single server.
    global $db;
    $s = terorServerIdentity();
    if (!$s['has_peer'] || $s['is_active_server']) {
        return true;
    }
    try {
        if (isset($db) && $db instanceof PDO) {
            $stmt = $db->prepare(
                "SELECT value FROM selfbot_state WHERE key = ?");
            $stmt->execute(['split_failover']);
            return (string)$stmt->fetchColumn() === '1';
        }
    } catch (Throwable $e) {
        // No state table yet: not in failover, stand down.
    }
    return false;
}
