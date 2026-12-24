<?php
/*
====================
TEROR MINI APP API
====================

POST JSON: {action, initData, ...params}
initData is the Telegram WebApp initData string. It is validated with
HMAC-SHA256 exactly as Telegram documents (secret = HMAC("WebAppData",
BOT_TOKEN)), so only a real Telegram client session for this bot can
call it. Role checks mirror the dot-commands:
  add_owner / add_token -> main owner only for owners, owner for tokens
  add_admin -> owner (main + DB owners)
  add_enemy / add_text / add_spam_target / repeat / lists / stats -> admin and up
  set_system -> admin and up (same as .system on/off)

initData note: newer Telegram clients (Bot API 8.0+) also send a
`signature` field (Ed25519, for third-party validation). It is NOT
part of the HMAC data-check-string, so it must be excluded from the
hash computation — including it makes every real login fail with 401
(which is exactly what happened in Edit 7: every owner/admin saw
"access denied"). The validator tries the canonical form first
(excluding hash + signature) and falls back to excluding only hash,
so it stays valid either way.
*/

header("Content-Type: application/json; charset=utf-8");
// Edit 81: ALWAYS JSON (mirror server_sync.php). A PHP fatal /
// missing table on the webhook server used to return HTML/500,
// r.json() threw in the mini app and Ali saw only
// «خطا در اتصال به سرور» with nothing in the logs naming it.
ini_set("display_errors", "0");
ini_set("log_errors", "1");
$GLOBALS["api_sent81"] = false;
register_shutdown_function(function () {
    if (!empty($GLOBALS["api_sent81"])) return;
    $err = error_get_last();
    if ($err && in_array($err["type"],
            [E_ERROR, E_PARSE, E_CORE_ERROR, E_COMPILE_ERROR], true)) {
        error_log("miniapp api fatal type=" . (int)$err["type"]
            . " action=" . (string)($GLOBALS["api_action81"] ?? "?"));
        if (!headers_sent()) {
            header("Content-Type: application/json; charset=utf-8");
            http_response_code(500);
        }
        echo json_encode(["ok" => false,
            "error" => "خطای داخلی سرور — دوباره تلاش کن."]);
    }
});

require_once __DIR__ . "/../config.php";
require_once __DIR__ . "/../database.php";
require_once __DIR__ . "/../security.php";
require_once __DIR__ . "/../functions.php";
// Edit 87: state writes/login only on old (proxy from new).
// Edit 92: no proxy, single server.

function apiOut($data, $code = 200)
{
    global $reqLang;
    if (($reqLang ?? "fa") === "en") {
        if (isset($data["error"]) && is_string($data["error"])) {
            $data["error"] = trApi($data["error"]);
        }
        if (isset($data["message"]) && is_string($data["message"])) {
            $data["message"] = trApi($data["message"]);
        }
    }
    $GLOBALS["api_sent81"] = true;
    http_response_code($code);
    echo json_encode($data, JSON_UNESCAPED_UNICODE);
    exit;
}

/*
English rendering of the mini app API's user-facing strings (Edit 17).
The client sends lang=en with every call; apiOut() runs error and
message through this map before responding. Fixed strings match
exactly; messages with a dynamic tail are translated by their fixed
prefix (the name/count stays as-is).
*/
function trApi($s)
{
    static $exact = [
        "احراز هویت ناموفق — مینی اپ رو از داخل تلگرام باز کن." => "Authentication failed — open the mini app from Telegram.",
        "دسترسی نداری." => "No access.",
        "سشن فعالی پیدا نشد — اول وارد سلف شو." => "No active session found — log into the self first.",
        "ارسال فایل سشن ناموفق بود — دوباره تلاش کن." => "Could not send the session file — try again.",
        "اول پنل رو توی یه گروه باز کن." => "Open the panel in a group first.",
        "تایید حذف کامل نشده." => "Account deletion was not confirmed.",
        "سشن درست نیست — سشن تلتون (StringSession) رو کامل پیست کن." => "That session is not valid — paste the full Telethon StringSession.",
        "فقط مالک‌ها." => "Owners only.",
        "فقط مالک اصلی." => "Main owner only.",
        "فقط اونر اصلی می‌تونه مالک تنظیم کنه." => "Only the main owner can set owners.",
        "فقط اونر می‌تونه مدیر تنظیم کنه." => "Only an owner can set admins.",
        "فقط اونر می‌تونه توکن ست کنه." => "Only an owner can set tokens.",
        "فقط ادمین می‌تونه تارگت اسپم اضافه کنه." => "Only an admin can add spam targets.",
        "فقط ادمین می‌تونه تکرار بفرسته." => "Only an admin can send repeats.",
        "فقط ادمین می‌تونه اسپم بفرسته." => "Only an admin can send spam.",
        "فقط ادمین می‌تونه دشمن تنظیم کنه." => "Only an admin can set enemies.",
        "فقط ادمین می‌تونه متن اضافه کنه." => "Only an admin can add texts.",
        "فقط ادمین می‌تونه سیستم رو عوض کنه." => "Only an admin can change the system.",
        "فقط مالک اصلی یا مالکی که این مدیر رو اضافه کرده می‌تونه دسترسی‌هاش رو تغییر بده." => "Only the main owner, or the owner who added this admin, can change their permissions.",
        "یوزرنیم یا آیدی رو بده." => "Give a username or ID.",
        "این یوزرنیم قبلاً به‌عنوان مالک در انتظار ثبت شده." => "This username is already pending as an owner.",
        "این یوزرنیم قبلاً به‌عنوان مدیر در انتظار ثبت شده." => "This username is already pending as an admin.",
        "این یوزرنیم قبلاً به‌عنوان دشمن در انتظار ثبت شده." => "This username is already pending as an enemy.",
        "این یوزرنیم قبلاً به‌عنوان تارگت اسپم در انتظار ثبت شده." => "This username is already pending as a spam target.",
        "این شخص خودش اونر اصلیه." => "This person is the main owner.",
        "این شخص خودش اونره." => "This person is an owner.",
        "این شخص قبلاً مالکه." => "This person is already an owner.",
        "این شخص قبلاً مدیره." => "This person is already an admin.",
        "این شخص قبلاً دشمنه." => "This person is already an enemy.",
        "توکن رو بده." => "Give the token.",
        "حداکثر ۱۰ توکن — اول یکی رو با .deltoken حذف کن." => "Maximum 10 tokens — delete one with .deltoken first.",
        "توکن معتبر نیست — از BotFather بگیر و دوباره بفرست." => "Invalid token — get one from BotFather and send it again.",
        "این توکن خود ربات اصلیه؛ نمی‌تونی همون رو به‌عنوان رله ست کنی." => "This is the main bot's own token; you cannot set it as a relay.",
        "این توکن قبلاً ثبت شده." => "This token is already saved.",
        "تعداد باید بین ۵ تا ۱۰۰۰ باشه." => "Count must be between 5 and 1000.",
        "اول یه متن اضافه کن (بخش 📝 متن‌ها)." => "Add a text first (📝 Texts section).",
        "متن اسپم رو بده یا اول یه متن اضافه کن (بخش 📝 متن‌ها)." => "Give the spam text, or add a text first (📝 Texts section).",
        "گروه پیدا نشد — ربات باید توی گروه باشه." => "Group not found — the bot must be in the group.",
        "گروه رو بده — یا اول از پنل یه اسپم زمان‌بندی‌شده تنظیم کن." => "Give the group — or set up a scheduled spam from the panel first.",
        "لینک چت درست نیست. مثال:\nhttps://t.me/c/1234567890/123\n@groupname" => "The chat link is wrong. Example:\nhttps://t.me/c/1234567890/123\n@groupname",
        "متن رو بنویس." => "Write the text.",
        "وضعیت نامعتبر." => "Invalid status.",
        "کاربر پیدا نشد." => "User not found.",
        "مالک اصلی رو نمی‌شه حذف کرد." => "The main owner cannot be deleted.",
        "آیدی نامعتبر." => "Invalid ID.",
        "مدیر نامعتبر." => "Invalid admin.",
        "اکشن نامعتبر." => "Invalid action.",
        "دستور نامعتبر." => "Invalid command.",
        "متن اضافه شد." => "Text added.",
        "✅ سیستم روشن شد." => "✅ System turned on.",
        "⛔ سیستم خاموش شد." => "⛔ System turned off.",
        "ذخیره تنظیمات ناموفق بود." => "Could not save the settings.",
        "فقط مالک اصلی یا مالکی که این شخص رو اضافه کرده می‌تونه دسترسی‌هاش رو تغییر بده." => "Only the main owner, or the owner who added this person, can change their access.",
        "گروه یا اتکر نامعتبر." => "Invalid group or attacker.",
        "این اتکر توی گروه نیست — اول اددش کن." => "This attacker is not in the group — add it first.",
        "ذخیره نشد." => "Could not save.",
        "گروه نامعتبر." => "Invalid group.",
        "کاربر یا اتکر نامعتبر." => "Invalid user or attacker.",
        "فقط ادمین می‌تونه فایل متن رو بگیره." => "Only admins can export the text file.",
        "هنوز متنی ثبت نشده." => "No texts saved yet.",
        "ارسال فایل ناموفق بود — دوباره تلاش کن." => "Could not send the file — try again.",
        "فقط ادمین می‌تونه فایل متن رو بارگذاری کنه." => "Only admins can import a text file.",
        "ارسال بکاپ ناموفق بود — دوباره تلاش کن." => "Could not send the backup — try again.",
        "فایل بکاپ رو توی چت ربات بفرست." => "Send the backup file in the bot chat.",
        "پیام ارسال نشد — اول ربات رو استارت کن." => "Could not send the message — start the bot first.",
        "همه اتکرها برای این گروه یا برای تو خاموش هستن — اول از بخش گروه‌ها یا دسترسی‌ها یکی رو روشن کن." => "All attackers are muted for this group or for you — turn one on in the Groups or access section first.",
        "توی این گپ یه عملیات دیگه در حال اجراست. اول متوقفش کن." => "Another operation is already running in this group. Stop it first.",
    ];
    if (isset($exact[$s])) {
        return $exact[$s];
    }
    static $prefix = [
        "مالک ثبت شد: " => "Owner added: ",
        "مدیر ثبت شد: " => "Admin added: ",
        "دشمن ثبت شد: " => "Enemy added: ",
        "تارگت اسپم اضافه شد: " => "Spam target added: ",
        "توکن ثبت شد: @" => "Token added: @",
        "تکرار شروع شد: " => "Repeat started: ",
        "اسپم شروع شد: " => "Spam started: ",
    ];
    foreach ($prefix as $fa => $en) {
        if (str_starts_with($s, $fa)) {
            $s = $en . substr($s, strlen($fa));
            break;
        }
    }
    // Fixed middle parts of the dynamic messages.
    $s = str_replace(" بار برای ", " times for ", $s);
    $s = str_replace(" (گروه: ", " (group: ", $s);
    // The specific "(replying to message N)" must come before the
    // generic "N پیام" — otherwise "روی پیام" gets mangled first.
    $s = str_replace(" (ریپلای روی پیام ", " (replying to message ", $s);
    $s = str_replace(" پیام", " messages", $s);
    $s = str_replace("به‌عنوان مالک در انتظار ثبت شد — به محض اینکه کاربر با ربات کار کنه، مالک می‌شه.", "is pending as an owner — they will become an owner once they talk to the bot.", $s);
    $s = str_replace("به‌عنوان مدیر در انتظار ثبت شد — به محض اینکه کاربر با ربات کار کنه، مدیر می‌شه.", "is pending as an admin — they will become an admin once they talk to the bot.", $s);
    $s = str_replace("به‌عنوان دشمن در انتظار ثبت شد — به محض اینکه کاربر با ربات کار کنه، دشمن می‌شه.", "is pending as an enemy — they will become an enemy once they talk to the bot.", $s);
    $s = str_replace("⏳ تارگت اسپم ثبت شد: ", "⏳ Spam target added: ", $s);
    $s = str_replace(" — تا وقتی آیدیش معلوم بشه با یوزرنیم منشن می‌شه.", " — mentioned by username until their ID is known.", $s);
    return $s;
}


function validateInitData($initData)
{
    if (!is_string($initData) || $initData === "") {
        return false;
    }

    parse_str($initData, $data);

    $hash = $data["hash"] ?? null;
    if (!is_string($hash) || $hash === "") {
        return false;
    }
    unset($data["hash"]);

    // Reject stale sessions (Telegram recommends checking auth_date).
    $authDate = (int)($data["auth_date"] ?? 0);
    if ($authDate <= 0 || (time() - $authDate) > 86400) {
        return false;
    }

    // Canonical: exclude `signature` (Ed25519, not part of the HMAC
    // string). Fallback: exclude only `hash`, for clients whose hash
    // was computed over everything else. Either match proves the
    // caller holds a real Telegram session for this bot.
    $variants = [];
    $noSig = $data;
    unset($noSig["signature"]);
    $variants[] = $noSig;
    $variants[] = $data;

    // Telegram's documented order: the literal "WebAppData" is the HMAC
    // KEY and the bot token is the MESSAGE:
    //   secret = HMAC_SHA256(key="WebAppData", message=bot_token)
    // PHP's hash_hmac($algo, $data, $key) takes the message as $data
    // and the key as $key — so data=TOKEN, key="WebAppData".
    // Swapping them produces a digest that never matches a real
    // Telegram initData. (This was the Edit 8 bug: the server used the
    // swapped order, so EVERY real login failed with 401, while the
    // e2e fixture — which duplicated the same swap — still passed.)
    $secret = hash_hmac("sha256", TOKEN, "WebAppData", true);
    $ok = false;
    foreach ($variants as $fields) {
        ksort($fields);
        $pairs = [];
        foreach ($fields as $k => $v) {
            $pairs[] = $k . "=" . $v;
        }
        $checkString = implode("\n", $pairs);
        $calc = hash_hmac("sha256", $checkString, $secret);
        if (hash_equals($calc, $hash)) {
            $ok = true;
            break;
        }
    }
    if (!$ok) {
        return false;
    }

    $user = json_decode($data["user"] ?? "", true);
    if (!is_array($user) || empty($user["id"])) {
        return false;
    }

    return $user;
}

// Edit 13: target resolution lives in functions.php as
// resolveTargetUser() — it NEVER fails on a @username, it returns
// kind "username" for unresolvable ones (stored as pending).
// The old local resolveTarget() returned false and the add flows
// answered 404 "کاربر پیدا نشد" — that is the bug Ali reported.
function resolveTarget($target)
{
    return resolveTargetUser($target);
}

$input = json_decode(file_get_contents("php://input"), true);
if (!is_array($input)) {
    $input = [];
}

$action = $input["action"] ?? "";
$GLOBALS["api_action81"] = $action;
$initData = $input["initData"] ?? "";
// The mini app sends its current language with every call so the
// server can answer in the same language (Edit 17).
$reqLang = ($input["lang"] ?? "fa") === "en" ? "en" : "fa";


/* Edit 70 — server_sync: the PEER instance's supervisor polls the
   webhook-active instance for the authoritative split config +
   assignment and reports its heartbeat in the same call. Volumes
   are not shared between the two Railway services, so this HTTPS
   sync (HMAC-signed with a key derived from the bot token both
   instances hold; the token never travels) is what keeps the
   partition disjoint — a local DB flag alone could not. No
   Telegram initData here: the caller is our own other server. */
if ($action === "server_sync") {
    // Edit 92: sync disabled (single server); never apply/heartbeat.
    apiOut(["ok" => false, "sync_v" => 115,
        "error" => "disabled_single_server",
        "single_server92" => true], 410);
    header("Cache-Control: no-store, no-cache, must-revalidate");
    require_once __DIR__ . "/../railway_migrate.php";
    global $db;
    $ts70 = (int)($input["ts"] ?? 0);
    // Edit 76: accept v2 body-bound sig too (new client fallback
    // was always 401 here, so fallback never worked).
    $ct70 = (string)($input["bundles_enc"]["ct"] ?? "");
    if (!rm_sync_verify_v2(TOKEN, $ts70,
            (string)($input["sig"] ?? ""), $ct70)) {
        apiOut(["ok" => false, "error" => "sync auth failed"], 401);
    }
    try {
        $state70 = rm_db_load($db);
    } catch (Throwable $e) {
        $state70 = null;
    }
    if ($state70 === null) {
        $state70 = rm_new_state(getenv("RAILWAY_PUBLIC_DOMAIN") ?: "");
    }
    $cfg70 = ["old_domain" => getenv("RAILWAY_PUBLIC_DOMAIN") ?: ""];
    // Edit 71: fresh webhook-probe cache wins over diverging
    // state copies (both-peer bug killed پنل everywhere).
    try {
        $wa70 = rm_state_kv_get($db, "webhook_active_server", "");
        $waAt70 = (int)rm_state_kv_get($db, "webhook_active_at", "0");
        if (($wa70 === "old" || $wa70 === "new")
                && time() - $waAt70 < 600) {
            $cfg70["webhook_active"] = $wa70;
        }
    } catch (Throwable $e) {
    }
    $identity70 = rm_server_identity($state70, $cfg70);
    // Record the caller's heartbeat (running/known accounts).
    $peer70 = (($input["server_id"] ?? "") === "new") ? "new" : "old";
    if ($peer70 !== $identity70["this_server"]) {
        try {
            rm_heartbeat_write($db, $peer70, [
                "domain" => (string)($input["domain"] ?? ""),
                "region" => $input["region"] ?? null,
                "running_uids" => array_map("intval",
                    (array)($input["running_uids"] ?? [])),
                // Edit 77: connected proof + caller version, so
                // the assignment list can show effective truth
                // and warn about an old peer.
                "connected_uids" => array_map("intval",
                    (array)($input["connected_uids"] ?? [])),
                "sync_v" => isset($input["sync_v"])
                    ? (int)$input["sync_v"] : null,
                "known_uids" => array_map("intval",
                    (array)($input["known_uids"] ?? [])),
                "failover" => !empty($input["failover"]),
                "epoch_seen" => (int)($input["epoch_seen"] ?? 0),
            ]);
            if (isset($input["sync_v"])) {
                rm_peer_sync_record($db, $peer70,
                    (int)$input["sync_v"]);
            }
        } catch (Throwable $e) {
        }
    }
    $accounts70 = [];
    try {
        $rows70 = $db->query(
            "SELECT user_id, username, first_name, expires_at "
            . "FROM selfbot_accounts")->fetchAll(PDO::FETCH_ASSOC);
        foreach ($rows70 as $r70) {
            $exp70 = (int)($r70["expires_at"] ?? 0);
            if ($exp70 === 0 || $exp70 > time()) {
                $accounts70[] = $r70;
            }
        }
    } catch (Throwable $e) {
    }
    $accounts70[] = ["user_id" => (int)OWNER_ID,
        "first_name" => "اونر اصلی (رودی)", "username" => ""];
    $view70 = rm_split_refresh_assignment($db, $state70, $cfg70,
        $accounts70, (int)OWNER_ID);
    apiOut([
        "ok" => true, "sync_v" => 115, "legacy_route" => true,
        "identity" => $identity70,
        "mode" => $view70["mode"],
        "explicit" => $view70["mode"] === "split",
        "ratio_new" => $view70["ratio_new"],
        "epoch" => $view70["epoch"],
        // Desired partition (sync consumers); display rows
        // with effective truth live in rm_split_view.
        "assignment" => $view70["map"],
        "desired_assignment" => $view70["map"],
        "stranded" => $view70["stranded"],
        "heartbeats" => $view70["heartbeats"],
        "server_time" => time(),
    ]);
}

$user = validateInitData($initData);
if ($user === false) {
    apiOut(["ok" => false, "error" => "احراز هویت ناموفق — مینی اپ رو از داخل تلگرام باز کن."], 401);
}

$uid = (int)$user["id"];
// Edit 33 (self-maker): the self-bot state lives in the caller's own
// db — the main db for Ali, a per-user file for an active subscriber.
// Every self* helper reads $selfDb when it is set.
$GLOBALS["selfUid"] = $uid;
$GLOBALS["selfDb"] = selfDbFor($uid);
// Edit 13: a pending-by-username admin/owner/enemy opening the
// mini app is migrated to the real table right here, so their
// role in THIS request is already the real one. The user is also
// remembered in known_users for future @username resolution.
rememberUser($user);
migratePendingUser($user);
$isMain = isMainOwner($uid);
$isOwn = isOwner($uid);
$isAdm = isAdmin($uid);

// Edit 23: the mini app is how Ali drives the bot, so every
// authenticated mini-app call also ticks the scheduler and makes
// sure the loop is alive — the scheduler must not depend on the
// detached loop alone (it can die silently after a deploy, and
// then START does nothing while TEST still works).
runScheduledSpam();
ensureCronLoop();

/* ---- Edit 54/56 helpers (mini-app mirror of the options) ----
   State contracts (selfbot_state in the caller's OWN self db,
   or the TARGET subscriber's db — see target_user_id below):
     spam_method    "account" (default) | "helper"
     lastseen_dest  "saved"   (default) | "helper"
     panel_color    blue|yellow|purple|red|white (default
       purple; Edit 111 removed Yalda, stored "yalda" reads as
       purple) — Edit 56 رنگ پنل; writing it also queues
       mini_panel_color {color} for the self/helper compose.
     group_guards   existing per-group JSON (Edit 53); the group
       shown is helper_panel_state.panel_chat_id for this user.
   Queued mini_* actions (helper_actions, payload carries _nonce,
   result read from panel_result_<action> like every mini_*):
     mini_delete_account
     mini_spam_method {method} / mini_lastseen_dest {dest} /
     mini_panel_color {color}
       (apply notifications; the state key is the source of truth)
   Edit 56 — گوگل درایو removed entirely (no menu/guide/api/
   OAuth route). چت ناشناس is MAIN-BOT side and synchronous
   (anon_groups/anon_history/anon_send actions below, plus the
   self_panel_action anon_* compat path) — never queued to
   the self.
*/
function apiSelfStateSet($key, $value)
{
    try {
        selfDb()->prepare("INSERT INTO selfbot_state (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value")
            ->execute([$key, (string)$value]);
        return true;
    } catch (Exception $e) {
        return false;
    }
}
function apiQueueMini($panelAction, $payload)
{
    try {
        $nonce = bin2hex(random_bytes(8));
    } catch (Exception $e) {
        $nonce = dechex(time()) . dechex(mt_rand(0, 0xffffff));
    }
    $payload = is_array($payload) ? $payload : [];
    $payload["_nonce"] = $nonce;
    if (!selfQueueHelperAction("mini_" . $panelAction, $payload)) {
        return false;
    }
    return $nonce;
}
function apiGroupCmdsState($uid)
{
    $chatId = 0;
    try {
        $stmt = selfDb()->prepare("SELECT panel_chat_id FROM helper_panel_state WHERE user_id = ?");
        $stmt->execute([(int)$uid]);
        $chatId = (int)($stmt->fetchColumn() ?: 0);
    } catch (Exception $e) {
    }
    $guards = [];
    foreach (["guard_link", "guard_forward", "guard_media",
              "guard_sticker", "guard_welcome"] as $k) {
        $guards[$k] = false;
    }
    if ($chatId < 0) {
        $state = selfStateMap();
        $all = json_decode($state["group_guards"] ?? "", true);
        $row = is_array($all) ? ($all[(string)$chatId] ?? []) : [];
        foreach (array_keys($guards) as $k) {
            $guards[$k] = !empty($row[$k]);
        }
    }
    return ["chat_id" => $chatId < 0 ? $chatId : 0, "guards" => $guards];
}
function apiSelfOptionsPayload($uid)
{
    $opts = selfOptionsGet();
    $state = selfStateMap();
    $spamMethod = ($state["spam_method"] ?? "") === "helper"
        ? "helper" : "account";
    $lastseenDest = ($state["lastseen_dest"] ?? "") === "helper"
        ? "helper" : "saved";
    return [
        "ok" => true,
        "toggles" => $opts["toggles"],
        "counts" => $opts["counts"],
        "fonts" => $opts["fonts"],
        "lastseen" => $opts["lastseen"],
        "counter" => $opts["counter"],
        "word_filter" => $opts["word_filter"],
        "spam_method" => $spamMethod,
        "lastseen_dest" => $lastseenDest,
        "group_cmds" => apiGroupCmdsState($uid),
        "panel_color" => panelColorValue($state["panel_color"] ?? ""),
        "global_disabled" => globalDisabledFeatures(),
    ];
}
/* Edit 54 — دریافت سشن: the caller's OWN Telethon StringSession
   from their own self db (main db for Ali, selfbot_<uid>.db for
   a subscriber). Never logged, never put in an error, and the
   copy response is no-store. */
function apiOwnSession($uid)
{
    try {
        $stmt = selfDb()->prepare("SELECT session_string FROM self_accounts WHERE user_id = ?");
        $stmt->execute([(int)$uid]);
        $sess = $stmt->fetchColumn();
        return is_string($sess) ? trim($sess) : "";
    } catch (Exception $e) {
        return "";
    }
}

/* Edit 56 — subscriber detail mirror: the MAIN OWNER viewing a
   subscriber in بخش سلف اتکر sees EXACTLY the profile/controls
   page the user sees, selectable. The client reuses the whole
   controls UI with target_user_id set; here the self db/uid
   globals swap to THAT subscriber for the whitelisted self
   actions, so toggles/options/panel actions/session/delete
   all route to their db + their helper_actions queue (queued
   actions carry their uid). Main owner only; the subscriber
   row must exist. $callerUid stays the authenticated caller
   (session file is sent to the CALLER's private chat). */
$callerUid = $uid;
$isTarget = false;
$targetUid = (int)($input["target_user_id"] ?? 0);
if ($targetUid > 0 && $targetUid !== $uid && in_array($action, [
        "self_summary", "self_ping", "self_toggles", "self_toggle",
        "self_reset", "self_options_get", "self_option_set",
        "self_panel_action", "self_panel_result",
        "self_session_copy", "self_session_file", "self_reset_all",
        "self_logout", "ai_assistant_get", "ai_assistant_set",
        "ai_assistant_key_set"], true)) {
    if (!$isMain) {
        apiOut(["ok" => false, "error" => "فقط مالک اصلی."], 403);
    }
    if (!selfAccountRow($targetUid)) {
        apiOut(["ok" => false,
            "error" => "این کاربر اشتراک سلف نداره."], 400);
    }
    try {
        $targetPdo = new PDO("sqlite:" . selfUserDbPath($targetUid));
        $targetPdo->setAttribute(PDO::ATTR_ERRMODE,
            PDO::ERRMODE_EXCEPTION);
        ensureSelfbotSchema($targetPdo);
    } catch (Exception $e) {
        apiOut(["ok" => false,
            "error" => "دیتابیس سلف این کاربر باز نشد."], 400);
    }
    $GLOBALS["selfDb"] = $targetPdo;
    $GLOBALS["selfUid"] = $targetUid;
    // Top-level $uid IS the global the queue helpers read.
    $uid = $targetUid;
    $isTarget = true;
}

switch ($action) {

    case "me":
        $role = $isMain ? "main_owner" : ($isOwn ? "owner" : ($isAdm ? "admin" : "user"));
        apiOut([
            "ok" => true,
            "role" => $role,
            "user" => [
                "id" => $uid,
                "first_name" => $user["first_name"] ?? "",
                "last_name" => $user["last_name"] ?? "",
                "username" => $user["username"] ?? "",
                "photo_url" => $user["photo_url"] ?? "",
            ],
            "self_active" => selfIsActive($uid),
            "self_allowed" => selfAccountIsActive($uid),
            // Edit 55 — چت ناشناس section visibility (main owner
            // always; others only with a grant).
            "anon_chat" => anonChatHasAccess($uid),
            // Edit 63: added main owners see everything the
            // root sees; only the add-main-owner box is
            // root-only (server enforces it too).
            "is_root_main_owner" => isRootMainOwner($uid),
            "is_main_owner" => $isMain,
            // Edit 70: current-server indicator (main owner only;
            // infra detail is not shown to other roles).
            "server" => $isMain ? terorServerIdentity() : null,
        ]);

    case "get_settings":
        apiOut(["ok" => true, "settings" => getUserSettings($uid)]);

    case "set_settings":
        $ok = setUserSettings($uid, $input["lang"] ?? "fa", $input["theme"] ?? "purple", $input["bg"] ?? "terror");
        if (!$ok) {
            apiOut(["ok" => false, "error" => "ذخیره تنظیمات ناموفق بود."]);
        }
        apiOut(["ok" => true, "settings" => getUserSettings($uid)]);

    case "stats":
        if (!$isAdm) {
            apiOut(["ok" => false, "error" => "دسترسی نداری."], 403);
        }
        $sched = getScheduler();
        apiOut([
            "ok" => true,
            "stats" => [
                "owners" => count(getAllOwners()),
                "admins" => count(getAdmins()),
                "enemies" => count(getEnemies()),
                "texts" => count(getEnemyTexts()),
                "tokens" => countBotTokens(),
                "spam_targets" => count(getSpamTargets()),
                "stickers" => countMedia("sticker"),
                "gifs" => countMedia("gif"),
                "system" => (int)systemStatus(),
                "scheduler_enabled" => (int)($sched["enabled"] ?? 0),
                "scheduler_delay" => (int)($sched["delay"] ?? 60),
            ],
        ]);

    case "add_owner":
        if (!$isMain) {
            apiOut(["ok" => false, "error" => "فقط اونر اصلی می‌تونه مالک تنظیم کنه."], 403);
        }
        $target = resolveTargetUser($input["target"] ?? "");
        if (!$target) {
            apiOut(["ok" => false, "error" => "یوزرنیم یا آیدی رو بده."], 400);
        }
        if ($target["kind"] === "username") {
            $pendName = $target["username"];
            if (pendingUserExists("owner", $pendName)) {
                apiOut(["ok" => false, "error" => "این یوزرنیم قبلاً به‌عنوان مالک در انتظار ثبت شده."]);
            }
            addPendingUser("owner", $pendName, $uid);
            apiOut(["ok" => true, "pending" => true, "message" => "⏳ @{$pendName} به‌عنوان مالک در انتظار ثبت شد — به محض اینکه کاربر با ربات کار کنه، مالک می‌شه."]);
        }
        if ((int)$target["id"] === (int)OWNER_ID) {
            apiOut(["ok" => false, "error" => "این شخص خودش اونر اصلیه."]);
        }
        if (ownerExists((int)$target["id"])) {
            apiOut(["ok" => false, "error" => "این شخص قبلاً مالکه."]);
        }
        addOwner((int)$target["id"], $target["username"] ?? "", $target["first_name"] ?? "Unknown", $uid);
        apiOut(["ok" => true, "message" => "مالک ثبت شد: " . ($target["first_name"] ?? "")]);

    case "main_owners_list":
        if (!$isMain) apiOut(["ok" => false, "error" => "فقط اونر اصلی."], 403);
        $mos = [["user_id" => (int)OWNER_ID, "username" => "", "first_name" => "اونر اصلی (رودی)", "root" => true]];
        foreach (getAllMainOwners() as $mo) {
            $mos[] = ["user_id" => (int)$mo["user_id"], "username" => $mo["username"] ?? "", "first_name" => $mo["first_name"] ?? "", "root" => false];
        }
        foreach (getPendingUsers("main_owner") as $po) {
            $mos[] = ["user_id" => 0, "username" => $po["username"], "first_name" => "", "pending" => true, "root" => false];
        }
        apiOut(["ok" => true, "main_owners" => $mos,
            "is_root_main_owner" => isRootMainOwner($uid)]);

    case "add_main_owner":
        // Edit 63: ONLY the root main owner (Rudi) can add a
        // main owner. An added main owner is identical in
        // every other setting but hits this 403.
        if (!isRootMainOwner($uid)) {
            apiOut(["ok" => false, "error" => "فقط اونر اصلی اول (رودی) می‌تونه اونر اصلی جدید اضافه کنه."], 403);
        }
        $target = resolveTargetUser($input["target"] ?? "");
        if (!$target) apiOut(["ok" => false, "error" => "یوزرنیم یا آیدی رو بده."], 400);
        if ($target["kind"] === "username") {
            $pendName = $target["username"];
            if (pendingUserExists("main_owner", $pendName)) {
                apiOut(["ok" => false, "error" => "این یوزرنیم قبلاً به‌عنوان اونر اصلی در انتظار ثبت شده."]);
            }
            addPendingUser("main_owner", $pendName, $uid);
            apiOut(["ok" => true, "pending" => true, "message" => "⏳ @{$pendName} به‌عنوان اونر اصلی در انتظار ثبت شد — به محض اینکه با ربات کار کنه، اونر اصلی می‌شه."]);
        }
        if ((int)$target["id"] === (int)OWNER_ID) {
            apiOut(["ok" => false, "error" => "این شخص خودش اونر اصلی اوله."]);
        }
        if (mainOwnerExists((int)$target["id"])) {
            apiOut(["ok" => false, "error" => "این شخص قبلاً اونر اصلیه."]);
        }
        addMainOwner((int)$target["id"], $target["username"] ?? "", $target["first_name"] ?? "Unknown", $uid);
        apiOut(["ok" => true, "message" => "👑 اونر اصلی ثبت شد: " . ($target["first_name"] ?? "")]);

    case "del_main_owner":
        if (!isRootMainOwner($uid)) {
            apiOut(["ok" => false, "error" => "فقط اونر اصلی اول (رودی) می‌تونه اونر اصلی حذف کنه."], 403);
        }
        $target = resolveTargetUser($input["target"] ?? "");
        if (!$target) apiOut(["ok" => false, "error" => "یوزرنیم یا آیدی رو بده."], 400);
        if ($target["kind"] === "username") {
            removePendingUser("main_owner", $target["username"]);
            apiOut(["ok" => true, "message" => "اونر اصلی در انتظار حذف شد."]);
        }
        if ((int)$target["id"] === (int)OWNER_ID) {
            apiOut(["ok" => false, "error" => "اونر اصلی اول رو نمی‌شه حذف کرد."], 400);
        }
        removeMainOwner((int)$target["id"]);
        apiOut(["ok" => true, "message" => "اونر اصلی حذف شد."]);

    case "reset_all_accounts_login":
        if (!$isMain) apiOut(["ok" => false, "error" => "فقط اونر اصلی."], 403);
        if (empty($input["confirm"])) apiOut(["ok" => false, "error" => "اول تأیید کن."], 400);
        $n83 = resetAllAccountsLogin();
        apiOut(["ok" => true, "count" => $n83,
            "message" => "🧹 اطلاعات ورود " . $n83 . " اکانت پاک شد — همه دوباره لاگین بزنن."]);

    case "tokens_backup":
        // Edit 63: backup of ALL bot tokens (توکن‌ها box).
        // Main-owner only; delivered as a file to the
        // caller's bot PV — tokens never appear in the API
        // response or UI text, and are never logged.
        if (!$isMain) apiOut(["ok" => false, "error" => "فقط اونر اصلی."], 403);
        $lines = [];
        foreach (getAllBotTokens() as $tk) {
            $lines[] = [
                "bot_id" => (int)($tk["bot_id"] ?? 0),
                "username" => $tk["bot_username"] ?? "",
                "first_name" => $tk["bot_first_name"] ?? "",
                "enabled" => (int)($tk["enabled"] ?? 1) === 1,
                "token" => (string)($tk["token"] ?? ""),
            ];
        }
        $payload = ["type" => "teror_tokens_backup", "version" => 1,
            "exported_at" => time(), "count" => count($lines),
            "tokens" => $lines];
        $tmp = tempnam(sys_get_temp_dir(), "teror_tokens_");
        file_put_contents($tmp, json_encode($payload, JSON_UNESCAPED_UNICODE | JSON_PRETTY_PRINT));
        $fname = "tokens-backup-" . date("Ymd-His") . ".json";
        $sent = botSendDocument($uid, $tmp, $fname,
            "🔐 بکاپ توکن‌های ربات‌ها — خیلی حساسه، جایی نفرستش و پیش خودت نگهش دار.");
        @unlink($tmp);
        if (empty($sent["ok"])) apiOut(["ok" => false, "error" => "ارسال بکاپ ناموفق بود — اول با ربات یه پیام بده، بعد دوباره تلاش کن."]);
        apiOut(["ok" => true, "count" => count($lines),
            "message" => "🔐 بکاپ " . count($lines) . " توکن به پیوی ربات فرستاده شد."]);

    case "add_admin":
        if (!$isOwn) {
            apiOut(["ok" => false, "error" => "فقط اونر می‌تونه مدیر تنظیم کنه."], 403);
        }
        $target = resolveTargetUser($input["target"] ?? "");
        if (!$target) {
            apiOut(["ok" => false, "error" => "یوزرنیم یا آیدی رو بده."], 400);
        }
        if ($target["kind"] === "username") {
            $pendName = $target["username"];
            if (pendingUserExists("admin", $pendName)) {
                apiOut(["ok" => false, "error" => "این یوزرنیم قبلاً به‌عنوان مدیر در انتظار ثبت شده."]);
            }
            addPendingUser("admin", $pendName, $uid);
            apiOut(["ok" => true, "pending" => true, "message" => "⏳ @{$pendName} به‌عنوان مدیر در انتظار ثبت شد — به محض اینکه کاربر با ربات کار کنه، مدیر می‌شه."]);
        }
        if ((int)$target["id"] === (int)OWNER_ID) {
            apiOut(["ok" => false, "error" => "این شخص خودش اونره."]);
        }
        if (adminExists((int)$target["id"])) {
            apiOut(["ok" => false, "error" => "این شخص قبلاً مدیره."]);
        }
        addAdmin((int)$target["id"], $target["username"] ?? "", $target["first_name"] ?? "Unknown", $uid);
        apiOut(["ok" => true, "message" => "مدیر ثبت شد: " . ($target["first_name"] ?? "")]);

    case "add_token":
        if (!$isOwn) {
            apiOut(["ok" => false, "error" => "فقط اونر می‌تونه توکن ست کنه."], 403);
        }
        $token = preg_replace('/\s+/', '', trim((string)($input["token"] ?? "")));
        if ($token === "") {
            apiOut(["ok" => false, "error" => "توکن رو بده."]);
        }
        if (countBotTokens() >= 10) {
            apiOut(["ok" => false, "error" => "حداکثر ۱۰ توکن — اول یکی رو با .deltoken حذف کن."]);
        }
        $me = validateBotToken($token);
        if (!$me) {
            apiOut(["ok" => false, "error" => "توکن معتبر نیست — از BotFather بگیر و دوباره بفرست."]);
        }
        if ((int)($me["id"] ?? 0) === (int)BOT_ID) {
            apiOut(["ok" => false, "error" => "این توکن خود ربات اصلیه؛ نمی‌تونی همون رو به‌عنوان رله ست کنی."]);
        }
        $added = addBotToken($token, (int)$me["id"], $me["username"] ?? "", $uid, $me["first_name"] ?? "");
        if (!$added) {
            apiOut(["ok" => false, "error" => "این توکن قبلاً ثبت شده."]);
        }
        // Return the new row id + bot info so the frontend can show
        // the bot (name + photo) with a working delete button right away.
        global $db;
        $newId = 0;
        try { $newId = (int)$db->lastInsertId(); } catch (Exception $e) {}
        apiOut(["ok" => true, "message" => "توکن ثبت شد: @" . ($me["username"] ?? $me["id"]), "token_id" => $newId, "bot" => ["id" => (int)$me["id"], "username" => $me["username"] ?? "", "first_name" => $me["first_name"] ?? ""]]);

    case "add_spam_target":
        if (!$isAdm) {
            apiOut(["ok" => false, "error" => "فقط ادمین می‌تونه تارگت اسپم اضافه کنه."], 403);
        }
        // Edit 20/21: a GROUP chat link is NOT a target (same guard
        // as the bot panel — a link used to become an invisible,
        // undeletable pending target). A USER's chat link
        // (t.me/<username>) is converted to @username just above.
        $rawTarget = trim((string)($input["target"] ?? ""));
        // Edit 21: a USER's chat link (t.me/<username>) IS a target —
        // resolve the username and lock onto them. Group links stay
        // rejected below (they are not users).
        $linkUser = userLinkUsername($rawTarget);
        if ($linkUser !== null) {
            $input["target"] = "@" . $linkUser;
            $rawTarget = $input["target"];
        }
        if (str_contains($rawTarget, "t.me/") || str_starts_with($rawTarget, "http") || str_contains($rawTarget, "://")) {
            apiOut(["ok" => false, "error" => "این لینک گروهه، نه تارگت — گروه رو از پنل بات با 🔗 SET GROUP ست کن."], 400);
        }
        $target = resolveTargetUser($input["target"] ?? "");
        if (!$target) {
            apiOut(["ok" => false, "error" => "یوزرنیم یا آیدی رو بده."], 400);
        }
        if ($target["kind"] === "username") {
            $pendName = $target["username"];
            if (pendingUserExists("spam", $pendName)) {
                apiOut(["ok" => false, "error" => "این یوزرنیم قبلاً به‌عنوان تارگت اسپم در انتظار ثبت شده."]);
            }
            addPendingUser("spam", $pendName, $uid);
            apiOut(["ok" => true, "pending" => true, "message" => "⏳ تارگت اسپم ثبت شد: @{$pendName} — تا وقتی آیدیش معلوم بشه با یوزرنیم منشن می‌شه."]);
        }
        addSpamTarget((int)$target["id"], $target["username"] ?? "", $target["first_name"] ?? "Unknown", $uid);
        apiOut(["ok" => true, "message" => "تارگت اسپم اضافه شد: " . ($target["first_name"] ?? "")]);

    case "repeat":
        if (!$isAdm) {
            apiOut(["ok" => false, "error" => "فقط ادمین می‌تونه تکرار بفرسته."], 403);
        }
        $target = resolveTargetUser($input["target"] ?? "");
        if (!$target) {
            apiOut(["ok" => false, "error" => "یوزرنیم یا آیدی رو بده."], 400);
        }
        // kind "username" (unresolvable @id) still works: the job is
        // spawned with user_id 0 and mentions "@username" text.
        $count = (int)($input["count"] ?? 0);
        if ($count < 5 || $count > 1000) {
            apiOut(["ok" => false, "error" => "تعداد باید بین ۵ تا ۱۰۰۰ باشه."]);
        }
        $texts = getEnemyTexts();
        if (!$texts) {
            apiOut(["ok" => false, "error" => "اول یه متن اضافه کن (بخش 📝 متن‌ها)."]);
        }
        // Target chat: explicit group, or the scheduled-spam group.
        $groupRaw = trim((string)($input["group"] ?? ""));
        // A bare positive number is a supergroup id missing its
        // -100 prefix (users type "1234567890" for -1001234567890).
        if ($groupRaw !== "" && ctype_digit($groupRaw)) {
            $groupRaw = "-100" . $groupRaw;
        }
        if ($groupRaw !== "") {
            $chat = bot("getChat", ["chat_id" => $groupRaw]);
            if (empty($chat["ok"]) || empty($chat["result"]["id"])) {
                apiOut(["ok" => false, "error" => "گروه پیدا نشد — ربات باید توی گروه باشه."]);
            }
            $chatId = (int)$chat["result"]["id"];
        } else {
            $sched = getScheduler();
            $chatId = (int)($sched["chat_id"] ?? 0);
            if ($chatId === 0) {
                apiOut(["ok" => false, "error" => "گروه رو بده — یا اول از پنل یه اسپم زمان‌بندی‌شده تنظیم کن."]);
            }
        }
        // Edit 17: the commander must still have an active attacker
        // for this group, or nothing could send.
        if (!getActiveSenders($chatId, $uid)) {
            apiOut(["ok" => false, "error" => "همه اتکرها برای این گروه یا برای تو خاموش هستن — اول از بخش گروه‌ها یا دسترسی‌ها یکی رو روشن کن."]);
        }
        // Detached job: same 5-message rotation as .تکرار, does not
        // block the API response.
        // The commander gets the "started" notice in their private
        // chat with the red Cancel button FIRST — the job needs its
        // message id to edit it with the result when it ends.
        // Edit 19: one operation per TARGET chat — a running
        // repeat in another group never blocks this one.
        $probeLock = acquireLongOperationLock($chatId);
        if ($probeLock === false) {
            apiOut(["ok" => false, "error" => "توی این گپ یه عملیات دیگه در حال اجراست. اول متوقفش کن."], 409);
        }
        releaseLongOperationLock($probeLock);
        $targetLabel = $target["kind"] === "username" ? "@" . $target["username"] : ($target["first_name"] ?? "");
        $starterName = trim(($user["first_name"] ?? "") . (!empty($user["username"]) ? " (@" . $user["username"] . ")" : ""));
        $opIds = notifyOpStarted($uid, "تکرار", $count, "برای " . $targetLabel, $chatId, $starterName);
        $opMsgId = $opIds["commander"];
        $job = __DIR__ . "/../repeat_job.php";
        $cmd = "nohup php " . escapeshellarg($job)
            . " " . escapeshellarg((string)$chatId)
            . " " . escapeshellarg((string)$target["id"])
            . " " . escapeshellarg($target["username"] ?? "")
            . " " . escapeshellarg($target["first_name"] ?? "Unknown")
            . " " . escapeshellarg((string)$count)
            . " " . escapeshellarg("0")
            . " " . escapeshellarg((string)$uid)
            . " " . escapeshellarg("0")
            . " " . escapeshellarg((string)$opMsgId)
            . " " . escapeshellarg((string)$opIds["owner"])
            . " > /dev/null 2>&1 &";
        shell_exec($cmd);
        $msg = "تکرار شروع شد: " . $count . " بار برای " . $targetLabel;
        if ($groupRaw !== "") {
            $msg .= " (گروه: " . $chatId . ")";
        }
        apiOut(["ok" => true, "message" => $msg]);

    case "spam":
        if (!$isAdm) {
            apiOut(["ok" => false, "error" => "فقط ادمین می‌تونه اسپم بفرسته."], 403);
        }
        $parsed = parseChatLink($input["link"] ?? "");
        if (!$parsed) {
            apiOut(["ok" => false, "error" => "لینک چت درست نیست. مثال:\nhttps://t.me/c/1234567890/123\n@groupname"]);
        }
        $count = (int)($input["count"] ?? 0);
        if ($count < 5 || $count > 1000) {
            apiOut(["ok" => false, "error" => "تعداد باید بین ۵ تا ۱۰۰۰ باشه."]);
        }
        $text = trim((string)($input["text"] ?? ""));
        if ($text === "") {
            $texts = getEnemyTexts();
            if (!$texts) {
                apiOut(["ok" => false, "error" => "متن اسپم رو بده یا اول یه متن اضافه کن (بخش 📝 متن‌ها)."]);
            }
        }
        // The bot must actually be in the chat, or nothing can send.
        $chat = bot("getChat", ["chat_id" => $parsed["chat_id"]]);
        if (empty($chat["ok"]) || empty($chat["result"]["id"])) {
            apiOut(["ok" => false, "error" => "گروه پیدا نشد — ربات باید توی گروه باشه."]);
        }
        $chatId = (int)$chat["result"]["id"];
        // Edit 17: the commander must still have an active attacker
        // for this group, or nothing could send.
        if (!getActiveSenders($chatId, $uid)) {
            apiOut(["ok" => false, "error" => "همه اتکرها برای این گروه یا برای تو خاموش هستن — اول از بخش گروه‌ها یا دسترسی‌ها یکی رو روشن کن."]);
        }
        // Detached job: same 5-message rotation as .spam, does not
        // block the API response.
        // The commander gets the "started" notice in their private
        // chat with the red Cancel button FIRST — the job needs its
        // message id to edit it with the result when it ends.
        // Edit 19: one operation per TARGET chat — a running
        // spam in another group never blocks this one.
        $probeLock = acquireLongOperationLock($chatId);
        if ($probeLock === false) {
            apiOut(["ok" => false, "error" => "توی این گپ یه عملیات دیگه در حال اجراست. اول متوقفش کن."], 409);
        }
        releaseLongOperationLock($probeLock);
        $spamDetail = !empty($parsed["message_id"]) ? "ریپلای روی پیام " . $parsed["message_id"] : "";
        $starterName = trim(($user["first_name"] ?? "") . (!empty($user["username"]) ? " (@" . $user["username"] . ")" : ""));
        $opIds = notifyOpStarted($uid, "اسپم", $count, $spamDetail, $chatId, $starterName);
        $opMsgId = $opIds["commander"];
        $job = __DIR__ . "/../spam_job.php";
        $cmd = "nohup php " . escapeshellarg($job)
            . " " . escapeshellarg((string)$chatId)
            . " " . escapeshellarg((string)($parsed["message_id"] ?? 0))
            . " " . escapeshellarg((string)$count)
            . " " . escapeshellarg(base64_encode($text))
            . " " . escapeshellarg("text")
            . " " . escapeshellarg(base64_encode(""))
            . " " . escapeshellarg((string)$uid)
            . " " . escapeshellarg("0")
            . " " . escapeshellarg((string)$opMsgId)
            . " " . escapeshellarg((string)$opIds["owner"])
            . " > /dev/null 2>&1 &";
        shell_exec($cmd);
        $msg = "اسپم شروع شد: " . $count . " پیام";
        if (!empty($parsed["message_id"])) {
            $msg .= " (ریپلای روی پیام " . $parsed["message_id"] . ")";
        }
        apiOut(["ok" => true, "message" => $msg]);

    case "add_enemy":
        if (!$isAdm) {
            apiOut(["ok" => false, "error" => "فقط ادمین می‌تونه دشمن تنظیم کنه."], 403);
        }
        $target = resolveTargetUser($input["target"] ?? "");
        if (!$target) {
            apiOut(["ok" => false, "error" => "یوزرنیم یا آیدی رو بده."], 400);
        }
        if ($target["kind"] === "username") {
            $pendName = $target["username"];
            if (pendingUserExists("enemy", $pendName)) {
                apiOut(["ok" => false, "error" => "این یوزرنیم قبلاً به‌عنوان دشمن در انتظار ثبت شده."]);
            }
            addPendingUser("enemy", $pendName, $uid);
            apiOut(["ok" => true, "pending" => true, "message" => "⏳ @{$pendName} به‌عنوان دشمن در انتظار ثبت شد — به محض اینکه کاربر با ربات کار کنه، دشمن می‌شه."]);
        }
        if (enemyExists((int)$target["id"])) {
            apiOut(["ok" => false, "error" => "این شخص قبلاً دشمنه."]);
        }
        addEnemy((int)$target["id"], $target["username"] ?? "", $target["first_name"] ?? "Unknown", $uid);
        apiOut(["ok" => true, "message" => "دشمن ثبت شد: " . ($target["first_name"] ?? "")]);

    case "add_text":
        if (!$isAdm) {
            apiOut(["ok" => false, "error" => "فقط ادمین می‌تونه متن اضافه کنه."], 403);
        }
        $text = trim((string)($input["text"] ?? ""));
        if ($text === "") {
            apiOut(["ok" => false, "error" => "متن رو بنویس."]);
        }
        // Plain text from the mini app (no entities); escape for HTML parse mode.
        addEnemyText(htmlspecialchars($text, ENT_QUOTES | ENT_HTML5, "UTF-8"));
        apiOut(["ok" => true, "message" => "متن اضافه شد."]);

    case "set_system":
        if (!$isAdm) {
            apiOut(["ok" => false, "error" => "فقط ادمین می‌تونه سیستم رو عوض کنه."], 403);
        }
        $status = (int)($input["status"] ?? -1);
        if ($status !== 0 && $status !== 1) {
            apiOut(["ok" => false, "error" => "وضعیت نامعتبر."]);
        }
        setSystem($status);
        apiOut(["ok" => true, "message" => $status === 1 ? "✅ سیستم روشن شد." : "⛔ سیستم خاموش شد.", "system" => $status]);

    case "del_owner":
        if (!$isMain) apiOut(["ok" => false, "error" => "فقط مالک اصلی."], 403);
        $rawTarget = trim((string)($input["target"] ?? ""));
        if ($rawTarget !== "" && !is_numeric($rawTarget) && pendingUserExists("owner", ltrim($rawTarget, "@"))) {
            removePendingUser("owner", ltrim($rawTarget, "@"));
            apiOut(["ok" => true]);
        }
        $target = resolveTargetUser($rawTarget);
        if (!$target || $target["kind"] !== "id") apiOut(["ok" => false, "error" => "کاربر پیدا نشد."], 400);
        if ((int)$target["id"] === (int)OWNER_ID) apiOut(["ok" => false, "error" => "مالک اصلی رو نمی‌شه حذف کرد."], 400);
        removeOwner((int)$target["id"]);
        apiOut(["ok" => true]);

    case "del_admin":
        if (!$isOwn) apiOut(["ok" => false, "error" => "فقط مالک‌ها."], 403);
        $rawTarget = trim((string)($input["target"] ?? ""));
        if ($rawTarget !== "" && !is_numeric($rawTarget) && pendingUserExists("admin", ltrim($rawTarget, "@"))) {
            removePendingUser("admin", ltrim($rawTarget, "@"));
            apiOut(["ok" => true]);
        }
        $target = resolveTargetUser($rawTarget);
        if (!$target || $target["kind"] !== "id") apiOut(["ok" => false, "error" => "کاربر پیدا نشد."], 400);
        if ((int)$target["id"] === (int)OWNER_ID) apiOut(["ok" => false, "error" => "مالک اصلی رو نمی‌شه حذف کرد."], 400);
        removeAdmin((int)$target["id"]);
        apiOut(["ok" => true]);

    case "del_enemy":
        if (!$isAdm) apiOut(["ok" => false, "error" => "دسترسی نداری."], 403);
        $rawTarget = trim((string)($input["target"] ?? ""));
        if ($rawTarget !== "" && !is_numeric($rawTarget) && pendingUserExists("enemy", ltrim($rawTarget, "@"))) {
            removePendingUser("enemy", ltrim($rawTarget, "@"));
            apiOut(["ok" => true]);
        }
        $target = resolveTargetUser($rawTarget);
        if (!$target || $target["kind"] !== "id") apiOut(["ok" => false, "error" => "کاربر پیدا نشد."], 400);
        removeEnemy((int)$target["id"]);
        apiOut(["ok" => true]);

    case "del_text":
        if (!$isAdm) apiOut(["ok" => false, "error" => "دسترسی نداری."], 403);
        $id = (int)($input["id"] ?? 0);
        if ($id <= 0) apiOut(["ok" => false, "error" => "آیدی نامعتبر."], 400);
        deleteEnemyText($id);
        apiOut(["ok" => true]);

    case "del_token":
        if (!$isOwn) apiOut(["ok" => false, "error" => "فقط مالک‌ها."], 403);
        $id = (int)($input["id"] ?? 0);
        if ($id <= 0) apiOut(["ok" => false, "error" => "آیدی نامعتبر."], 400);
        deleteBotToken($id);
        apiOut(["ok" => true]);

    case "del_spam_target":
        if (!$isAdm) apiOut(["ok" => false, "error" => "دسترسی نداری."], 403);
        $rawUname = trim((string)($input["username"] ?? ""));
        if ($rawUname !== "" && pendingUserExists("spam", ltrim($rawUname, "@"))) {
            removePendingUser("spam", ltrim($rawUname, "@"));
            apiOut(["ok" => true]);
        }
        $id = (int)($input["id"] ?? 0);
        if ($id <= 0) apiOut(["ok" => false, "error" => "آیدی نامعتبر."], 400);
        deleteSpamTarget($id);
        apiOut(["ok" => true]);

    case "set_token_enabled":
        if (!$isOwn) apiOut(["ok" => false, "error" => "فقط مالک‌ها."], 403);
        $id = (int)($input["id"] ?? 0);
        $enabled = !empty($input["enabled"]);
        if ($id <= 0) apiOut(["ok" => false, "error" => "آیدی نامعتبر."], 400);
        setBotTokenEnabled($id, $enabled);
        apiOut(["ok" => true, "enabled" => $enabled]);

    case "move_token":
        // Edit 26 — reorder relay tokens: the list order is the send
        // order (top token sends first among the relays).
        if (!$isOwn) apiOut(["ok" => false, "error" => "فقط مالک‌ها."], 403);
        $id = (int)($input["id"] ?? 0);
        $dir = (int)($input["dir"] ?? 0);
        if ($id <= 0 || ($dir !== -1 && $dir !== 1)) apiOut(["ok" => false, "error" => "درخواست نامعتبر."], 400);
        apiOut(["ok" => moveBotToken($id, $dir)]);

    case "self_logout":
        if (!$isTarget && !selfAccountIsActive($uid)) apiOut(["ok" => false, "error" => "دسترسی نداری."], 403);
        selfLogout($uid);
        apiOut(["ok" => true, "active" => false]);

    case "self_status":
        if (!$isTarget && !selfAccountIsActive($uid)) apiOut(["ok" => false, "error" => "دسترسی نداری."], 403);
        // Edit 39 — two different states: the PROCESS is up (a
        // fresh heartbeat) vs the self is actually LOGGED IN
        // (session + connected + fresh beat). A process that is up
        // but logged out is ready for a fresh login, not "down".
        apiOut(["ok" => true, "active" => selfIsActive($uid), "process_up" => selfbotProcessUp()]);

    case "self_send_code":
        // Edit 27 — start the Telethon login: store the phone, the
        // Python process sends the Telegram code for it.
        if (!$isTarget && !selfAccountIsActive($uid)) apiOut(["ok" => false, "error" => "دسترسی نداری."], 403);
        $prefix = trim((string)($input["prefix"] ?? "+98"));
        if ($prefix === "" || $prefix[0] !== "+") $prefix = "+98";
        $r = selfSendCode((string)($input["phone"] ?? ""), $prefix, $uid);
        if (!($r["ok"] ?? false)) apiOut(["ok" => false, "error" => $r["error"] ?? "خطا.", "need_api" => !empty($r["need_api"])], 400);
        apiOut(["ok" => true, "phone" => $r["phone"], "starting" => !empty($r["starting"])]);

    case "self_save_api":
        // Edit 28 — API ID/Hash entered in the mini app (masked).
        // Stored only; never returned back to any client.
        if (!$isTarget && !selfAccountIsActive($uid)) apiOut(["ok" => false, "error" => "دسترسی نداری."], 403);
        $r = selfSaveApi((string)($input["api_id"] ?? ""), (string)($input["api_hash"] ?? ""));
        if (!($r["ok"] ?? false)) apiOut(["ok" => false, "error" => $r["error"] ?? "خطا."], 400);
        apiOut(["ok" => true]);

    case "self_api_status":
        if (!$isTarget && !selfAccountIsActive($uid)) apiOut(["ok" => false, "error" => "دسترسی نداری."], 403);
        apiOut(["ok" => true, "configured" => selfbotConfigured()]);

    case "self_login_status":
        if (!$isTarget && !selfAccountIsActive($uid)) apiOut(["ok" => false, "error" => "دسترسی نداری."], 403);
        $st = selfLoginStatus($uid);
        apiOut(["ok" => true, "state" => $st["state"], "phone" => $st["phone"], "error" => $st["error"], "process_up" => $st["process_up"]]);

    case "self_verify_code":
        if (!$isTarget && !selfAccountIsActive($uid)) apiOut(["ok" => false, "error" => "دسترسی نداری."], 403);
        $r = selfVerifyCode((string)($input["code"] ?? ""));
        if (!($r["ok"] ?? false)) apiOut(["ok" => false, "error" => $r["error"] ?? "خطا."], 400);
        apiOut(["ok" => true]);

    case "self_session_login":
        // Edit 53 — ورود با سشن: queue a pasted Telethon
        // StringSession for the Python process. The string is
        // stored only in the self_login row and NEVER echoed
        // back (not here, not in self_login_status / me /
        // self_summary — those return fixed field lists).
        if (!$isTarget && !selfAccountIsActive($uid)) apiOut(["ok" => false, "error" => "دسترسی نداری."], 403);
        $r = selfSessionLogin((string)($input["session_string"] ?? ""), $uid);
        if (!($r["ok"] ?? false)) apiOut(["ok" => false, "error" => $r["error"] ?? "خطا."], 400);
        apiOut(["ok" => true, "state" => "session_requested"]);

    case "self_verify_password":
        if (!$isTarget && !selfAccountIsActive($uid)) apiOut(["ok" => false, "error" => "دسترسی نداری."], 403);
        $r = selfVerifyPassword((string)($input["password"] ?? ""));
        if (!($r["ok"] ?? false)) apiOut(["ok" => false, "error" => $r["error"] ?? "خطا."], 400);
        apiOut(["ok" => true]);

    case "self_summary":
        if (!$isTarget && !selfAccountIsActive($uid)) apiOut(["ok" => false, "error" => "دسترسی نداری."], 403);
        apiOut(["ok" => true, "summary" => selfSummary($uid)]);

    case "self_profile":
        // Edit 41 — the self-page refresh: re-fetch the account's
        // CURRENT name/username from Telegram (not the initData
        // name frozen at open time) and return the fresh profile;
        // the photo is re-fetched by photo.php, cache-busted by
        // the client (photo.php sends max-age=86400).
        if (!$isTarget && !selfAccountIsActive($uid)) apiOut(["ok" => false, "error" => "دسترسی نداری."], 403);
        apiOut(["ok" => true, "profile" => selfRefreshProfile($uid)]);

    case "self_ping":
        if (!$isTarget && !selfAccountIsActive($uid)) apiOut(["ok" => false, "error" => "دسترسی نداری."], 403);
        selfPingRequest();
        apiOut(["ok" => true, "ping" => selfPingRequest()]);

    case "self_toggles":
        // Edit 37 — the control page (کنترل گزینه‌ها): the real
        // on/off state of the six toggleable options, read from
        // the self-bot's DB (not from the UI).
        if (!$isTarget && !selfAccountIsActive($uid)) apiOut(["ok" => false, "error" => "دسترسی نداری."], 403);
        apiOut(["ok" => true, "toggles" => selfToggles()]);

    case "self_toggle":
        if (!$isTarget && !selfAccountIsActive($uid)) apiOut(["ok" => false, "error" => "دسترسی نداری."], 403);
        $key = (string)($input["key"] ?? "");
        $feat57 = ["recent_on" => "recent", "downloader_on" => "downloader",
            "video_link_on" => "videolink"][$key] ?? $key;
        if (!globalFeatureEnabled($feat57)) apiOut(["ok" => false, "error" => "این گزینه توسط مالک اصلی غیرفعال شده."], 403);
        $on = !empty($input["on"]);
        if (!selfSetToggle($key, $on)) apiOut(["ok" => false, "error" => "گزینه نامعتبر."], 400);
        apiOut(["ok" => true, "toggles" => selfToggles()]);

    case "self_reset":
        // Edit 37 — "ریست سلف": wipe the user's data (enemies,
        // managers, recent cache, all toggles off) WITHOUT logging
        // out — the session and the subscription stay.
        if (!$isTarget && !selfAccountIsActive($uid)) apiOut(["ok" => false, "error" => "دسترسی نداری."], 403);
        selfReset();
        apiOut(apiSelfOptionsPayload($uid));

    case "self_options_get":
        // Edit 52 — کنترل تنظیمات mirrors the helper options.
        if (!$isTarget && !selfAccountIsActive($uid)) apiOut(["ok" => false, "error" => "دسترسی نداری."], 403);
        apiOut(apiSelfOptionsPayload($uid));

    case "self_option_set":
        if (!$isTarget && !selfAccountIsActive($uid)) apiOut(["ok" => false, "error" => "دسترسی نداری."], 403);
        $key = (string)($input["key"] ?? "");
        $feat57 = ["recent_on" => "recent", "downloader_on" => "downloader",
            "video_link_on" => "videolink",
            "panel_specs" => "panel_specs"][$key] ?? $key;
        if (isset(globalFeatures()[$feat57])
                && !globalFeatureEnabled($feat57)) {
            apiOut(["ok" => false, "error" => "این گزینه توسط مالک اصلی غیرفعال شده."], 403);
        }
        $on = !empty($input["on"]);
        // Edit 54/56 — choices + per-group guard status.
        // panel_color (رنگ پنل): state key is the contract,
        // mini_panel_color {color} notifies the self/helper.
        if ($key === "spam_method" || $key === "lastseen_dest"
                || $key === "panel_color") {
            $value = (string)($input["value"] ?? "");
            $allowed = $key === "spam_method"
                ? ["account", "helper"]
                : ($key === "lastseen_dest"
                    ? ["saved", "helper"]
                    : ["blue", "yellow", "christmas", "purple", "red", "white"]);
            if (!in_array($value, $allowed, true)) {
                apiOut(["ok" => false, "error" => "گزینه نامعتبر."], 400);
            }
            if ($key === "panel_color") {
                apiSelfStateSet("panel_color_christmas112", "1");
            }
            if (!apiSelfStateSet($key, $value)) {
                apiOut(["ok" => false, "error" => "ذخیره نشد."]);
            }
            apiQueueMini($key, $key === "spam_method"
                ? ["method" => $value]
                : ($key === "lastseen_dest"
                    ? ["dest" => $value] : ["color" => $value]));
            apiOut(apiSelfOptionsPayload($uid));
        }
        if (in_array($key, ["guard_link", "guard_forward",
                "guard_media", "guard_sticker", "guard_welcome"], true)) {
            $gc = apiGroupCmdsState($uid);
            if (!$gc["chat_id"]) {
                apiOut(["ok" => false, "error" => "اول پنل رو توی یه گروه باز کن."], 400);
            }
            $state = selfStateMap();
            $all = json_decode($state["group_guards"] ?? "", true);
            if (!is_array($all)) $all = [];
            $row = $all[(string)$gc["chat_id"]] ?? [];
            if (!is_array($row)) $row = [];
            $row[$key] = $on;
            // Keep the row shape group_guards_save() writes: drop
            // an all-off row with no filter words.
            $anyOn = false;
            foreach (["guard_link", "guard_forward", "guard_media",
                      "guard_sticker", "guard_welcome"] as $gk) {
                if (!empty($row[$gk])) $anyOn = true;
            }
            if ($anyOn || !empty($row["words"])) {
                $all[(string)$gc["chat_id"]] = $row;
            } else {
                unset($all[(string)$gc["chat_id"]]);
            }
            if (!apiSelfStateSet("group_guards",
                    json_encode($all, JSON_UNESCAPED_UNICODE))) {
                apiOut(["ok" => false, "error" => "ذخیره نشد."]);
            }
            apiOut(apiSelfOptionsPayload($uid));
        }
        if (!selfOptionSet($key, $on)) apiOut(["ok" => false, "error" => "گزینه نامعتبر."], 400);
        apiOut(apiSelfOptionsPayload($uid));

    case "self_panel_action":
        $panelAction = (string)($input["panel_action"] ?? "");
        $payload = $input["payload"] ?? [];
        // Edit 56 — چت ناشناس runs on the MAIN BOT, synchronously
        // (anonExecute): groups/history/send never touch the
        // self. Gated by the anon grant (main owner always),
        // NOT by a self subscription. The nonce + result
        // envelope keep the Edit 55 poll contract working, and
        // the data rides along so new clients need no poll.
        if (in_array($panelAction, ["anon_groups", "anon_history", "anon_send", "anon_stickers_list", "anon_sticker_add_start", "anon_save"], true)) {
            if (!anonChatHasAccess($callerUid)) apiOut(["ok" => false, "error" => "به چت ناشناس دسترسی نداری."], 403);
            $anonRes = anonExecute($panelAction,
                is_array($payload) ? $payload : [], $callerUid);
            if (empty($anonRes["ok"])) {
                apiOut(["ok" => false,
                    "error" => $anonRes["error"] ?? "درخواست چت ناشناس نامعتبره — گروه/متن/تعداد رو چک کن."], 400);
            }
            apiOut(["ok" => true, "queued" => true, "done" => true,
                "nonce" => $anonRes["nonce"],
                "text" => $anonRes["text"] ?? "",
                "data" => $anonRes["data"] ?? []]);
        }
        if (!$isTarget && !selfAccountIsActive($uid)) apiOut(["ok" => false, "error" => "دسترسی نداری."], 403);
        // Edit 54 — new mini_* actions queue here (selfPanelAction
        // in functions.php has the Edit 52/53 map). Same contract:
        // helper_actions row mini_<action> + _nonce, result in
        // panel_result_<action> for self_panel_result polling.
        if ($panelAction === "delete_account") {
            $pl = is_array($payload) ? $payload : [];
            if ($panelAction === "delete_account"
                    && empty($pl["confirmed"])) {
                apiOut(["ok" => false, "error" => "تایید حذف کامل نشده."], 400);
            }
            $nonce54 = apiQueueMini($panelAction, $pl);
            if (!$nonce54) {
                apiOut(["ok" => false, "error" => "اکشن نامعتبر."], 400);
            }
            apiOut(["ok" => true, "queued" => true, "nonce" => $nonce54]);
        }
        $nonce = selfPanelAction($panelAction, is_array($payload) ? $payload : []);
        if (!$nonce) {
            apiOut(["ok" => false, "error" => "اکشن نامعتبر."], 400);
        }
        apiOut(["ok" => true, "queued" => true, "nonce" => $nonce]);

    case "self_panel_result":
        $panelAction = (string)($input["panel_action"] ?? "");
        if (in_array($panelAction, ["anon_groups", "anon_history", "anon_send", "anon_stickers_list", "anon_sticker_add_start", "anon_save"], true)) {
            if (!anonChatHasAccess($callerUid)) apiOut(["ok" => false, "error" => "به چت ناشناس دسترسی نداری."], 403);
            $r = anonPanelResult($panelAction, (string)($input["nonce"] ?? ""));
            apiOut(["ok" => true, "done" => $r["done"], "text" => $r["text"], "data" => $r["data"]]);
        }
        if (!$isTarget && !selfAccountIsActive($uid)) apiOut(["ok" => false, "error" => "دسترسی نداری."], 403);
        $r = selfPanelResult($panelAction, (string)($input["nonce"] ?? ""));
        apiOut(["ok" => true, "done" => $r["done"], "text" => $r["text"], "data" => $r["data"]]);

    case "self_session_copy":
        // Edit 54 — کپی سشن: own account only (same gate as every
        // self option), no-store, never logged / never in errors.
        header("Cache-Control: no-store, no-cache, must-revalidate");
        header("Pragma: no-cache");
        if (!$isTarget && !selfAccountIsActive($uid)) apiOut(["ok" => false, "error" => "دسترسی نداری."], 403);
        $sess54 = apiOwnSession($uid);
        if ($sess54 === "") apiOut(["ok" => false, "error" => "سشن فعالی پیدا نشد — اول وارد سلف شو."], 400);
        apiOut(["ok" => true, "session_string" => $sess54]);

    case "self_session_file":
        // Edit 54/56 — دانلود فایل سشن: the MAIN bot sends the
        // session file to the CALLER's private chat (the user
        // themselves, or the main owner viewing a subscriber),
        // same helper as export_texts / full backup). Temp file
        // is 0600, sent once, always deleted; the session never
        // appears in the response, caption, or any log line here.
        header("Cache-Control: no-store, no-cache, must-revalidate");
        header("Pragma: no-cache");
        if (!$isTarget && !selfAccountIsActive($uid)) apiOut(["ok" => false, "error" => "دسترسی نداری."], 403);
        $sess54 = apiOwnSession($uid);
        if ($sess54 === "") apiOut(["ok" => false, "error" => "سشن فعالی پیدا نشد — اول وارد سلف شو."], 400);
        $tmp54 = tempnam(sys_get_temp_dir(), "teror_session_");
        if ($tmp54 === false) apiOut(["ok" => false, "error" => "ارسال فایل سشن ناموفق بود — دوباره تلاش کن."]);
        @chmod($tmp54, 0600);
        file_put_contents($tmp54, $sess54 . "\n");
        $sess54 = "";
        $sent54 = botSendDocument($callerUid, $tmp54, "session.txt",
            "🔐 فایل سشن سلف — مثل رمز عبور اکانتته؛ به هیچ‌کس نده و هیچ‌جا نفرستش.");
        @unlink($tmp54);
        if (empty($sent54["ok"])) apiOut(["ok" => false, "error" => "ارسال فایل سشن ناموفق بود — دوباره تلاش کن."]);
        apiOut(["ok" => true]);

    case "self_reset_all":
        // Edit 52 — «حذف کامل اطلاعات»: everything wiped incl.
        // session; the user logs in fresh like a new account.
        if (!$isTarget && !selfAccountIsActive($uid)) apiOut(["ok" => false, "error" => "دسترسی نداری."], 403);
        selfResetAll($uid);
        apiOut(["ok" => true]);

    case "self_accounts_list":
        if (!$isMain) apiOut(["ok" => false, "error" => "فقط مالک اصلی."], 403);
        apiOut(["ok" => true, "accounts" => selfAccountsList()]);

    case "self_accounts_add":
        if (!$isMain) apiOut(["ok" => false, "error" => "فقط مالک اصلی."], 403);
        // Edit 55 — target may be a numeric ID or @username
        // (resolved server-side: known_users, then getChat);
        // mode new|extend + an optional note ride along.
        $targetRaw = trim((string)($input["target"] ?? $input["user_id"] ?? ""));
        if ($targetRaw === "") {
            apiOut(["ok" => false, "error" => "آیدی عددی یا @یوزرنیم رو بده."], 400);
        }
        $resolved = resolveTargetUser($targetRaw);
        if (!$resolved || ($resolved["kind"] ?? "") !== "id"
                || (int)($resolved["id"] ?? 0) <= 0) {
            apiOut(["ok" => false, "error" => "این یوزرنیم پیدا نشد — اول باید با ربات کار کرده باشه یا آیدی عددیش رو بده."], 400);
        }
        $addOpts = [
            "mode" => (string)($input["mode"] ?? "new"),
            "username" => (string)($resolved["username"] ?? ""),
            "first_name" => (string)($resolved["first_name"] ?? ""),
        ];
        if (array_key_exists("note", $input)) {
            $addOpts["note"] = (string)$input["note"];
        }
        $r = selfAccountsAdd((int)$resolved["id"], $input["days"] ?? 0, $addOpts);
        if (!($r["ok"] ?? false)) apiOut(["ok" => false, "error" => $r["error"] ?? "خطا."], 400);
        apiOut(["ok" => true, "account" => $r]);

    case "self_accounts_remove":
        if (!$isMain) apiOut(["ok" => false, "error" => "فقط مالک اصلی."], 403);
        $r = selfAccountsRemove($input["user_id"] ?? 0);
        if (!($r["ok"] ?? false)) apiOut(["ok" => false, "error" => $r["error"] ?? "خطا."], 400);
        apiOut(["ok" => true]);

    case "self_accounts_detail":
        // Edit 55 — tapping a subscriber profile: EVERYTHING the
        // main user sees about them (subscription, helper,
        // toggles/status, enemies/managers), nothing hidden.
        if (!$isMain) apiOut(["ok" => false, "error" => "فقط مالک اصلی."], 403);
        $r = selfAccountDetail($input["user_id"] ?? 0);
        if (!($r["ok"] ?? false)) apiOut(["ok" => false, "error" => $r["error"] ?? "خطا."], 400);
        apiOut($r);

    case "self_accounts_reset":
        // Edit 55 — ریست سلف a subscriber from their detail page.
        if (!$isMain) apiOut(["ok" => false, "error" => "فقط مالک اصلی."], 403);
        $r = selfAccountReset($input["user_id"] ?? 0);
        if (!($r["ok"] ?? false)) apiOut(["ok" => false, "error" => $r["error"] ?? "خطا."], 400);
        apiOut(["ok" => true]);

    case "global_features_get":
        // Edit 57 — global switches page (main owner only).
        if (!$isMain) apiOut(["ok" => false, "error" => "فقط مالک اصلی."], 403);
        apiOut(["ok" => true, "features" => globalFeaturesPayload()]);

    case "global_feature_set":
        if (!$isMain) apiOut(["ok" => false, "error" => "فقط مالک اصلی."], 403);
        if (!globalFeatureSet($input["key"] ?? "", !empty($input["enabled"]))) {
            apiOut(["ok" => false, "error" => "گزینه نامعتبر."], 400);
        }
        apiOut(["ok" => true, "features" => globalFeaturesPayload()]);

    case "attacker_speed_get":
        // Edit 55 — تنظیمات پیشرفته / سرعت اتکر (main owner only;
        // the backend reads the attacker_speed table directly).
        if (!$isMain) apiOut(["ok" => false, "error" => "فقط مالک اصلی."], 403);
        apiOut(["ok" => true] + attackerSpeedGet());

    case "attacker_speed_set":
        if (!$isMain) apiOut(["ok" => false, "error" => "فقط مالک اصلی."], 403);
        $r = attackerSpeedSet($input["mode"] ?? "default", $input["msgs"] ?? 5);
        if (!($r["ok"] ?? false)) apiOut(["ok" => false, "error" => $r["error"] ?? "خطا."], 400);
        apiOut($r);

    case "anon_groups":
    case "anon_history":
    case "anon_send":
    case "anon_stickers_list":
    case "anon_sticker_add_start":
    case "anon_save":
        // Edit 56/57 — چت ناشناس direct actions (main bot side,
        // incl. mode=cancel/delete/photo/sticker/enemy_repeat
        // inside anon_send; photo/sticker media_data is base64
        // in the JSON body, so the mini-app photo cap is 5 MB
        // to stay under PHP's post size limit),
        // synchronous). Same grant gate as the panel-action path.
        if (!anonChatHasAccess($callerUid)) {
            apiOut(["ok" => false,
                "error" => "به چت ناشناس دسترسی نداری."], 403);
        }
        $anonDirect = anonExecute($action, $input, $callerUid);
        if (empty($anonDirect["ok"])) {
            apiOut(["ok" => false,
                "error" => $anonDirect["error"] ?? "خطا."], 400);
        }
        apiOut(["ok" => true, "done" => true,
            "nonce" => $anonDirect["nonce"],
            "text" => $anonDirect["text"] ?? "",
            "data" => $anonDirect["data"] ?? []]);

    case "anon_delete":
        // Edit 69 — selection-mode delete. Self account ->
        // queued to that self; attacker -> main bot deletes
        // its own captured messages only.
        if (!anonChatHasAccess($callerUid)) {
            apiOut(["ok" => false,
                "error" => "به چت ناشناس دسترسی نداری."], 403);
        }
        if (!isMainOwner($callerUid)) {
            apiOut(["ok" => false,
                "error" => "حذف فقط برای اونر اصلیه."], 403);
        }
        $acct69 = (int)($input["account_id"] ?? 0);
        if ($acct69 > 0) {
            if (!anonSelfAccountAllowed($callerUid, $acct69)) {
                apiOut(["ok" => false,
                    "error" => "این اکانت سلف در دسترس نیست."], 403);
            }
            $nonce69 = anonQueueSelfAction($acct69, "anon_delete", [
                "chat_id" => (int)($input["chat_id"]
                    ?? $input["group_id"] ?? 0),
                "message_ids" => array_values(array_filter(
                    array_map("intval", (array)($input["msg_ids"]
                        ?? $input["message_ids"] ?? [])))),
            ]);
            if (!$nonce69) {
                apiOut(["ok" => false,
                    "error" => "سلف این اکانت در دسترس نیست."], 400);
            }
            apiOut(["ok" => true, "queued" => true,
                "done" => false, "nonce" => $nonce69,
                "text" => "", "data" => []]);
        }
        $del69 = anonDeleteMessages($callerUid, $input);
        if (empty($del69["ok"])) {
            apiOut(["ok" => false,
                "error" => $del69["error"] ?? "خطا."], 400);
        }
        apiOut(["ok" => true, "done" => true, "text" => "",
            "data" => $del69["data"] ?? []]);

    case "anon_group_info":
        // Edit 69 — attacker group specs sheet.
        if (!anonChatHasAccess($callerUid)) {
            apiOut(["ok" => false,
                "error" => "به چت ناشناس دسترسی نداری."], 403);
        }
        $gi69 = anonGroupInfo((int)($input["chat_id"]
            ?? $input["group_id"] ?? 0));
        apiOut(["ok" => true, "done" => true, "text" => "",
            "data" => $gi69["data"] ?? []]);

    case "anon_join_decide":
        // Edit 70 — قبول/رد درخواست عضویت (attacker group).
        if (!anonChatHasAccess($callerUid)) {
            apiOut(["ok" => false,
                "error" => "به چت ناشناس دسترسی نداری."], 403);
        }
        $jd70 = anonJoinDecide($callerUid, $input);
        if (empty($jd70["ok"])) {
            apiOut(["ok" => false,
                "error" => $jd70["error"] ?? "خطا."], 400);
        }
        apiOut(["ok" => true, "done" => true, "text" => "",
            "data" => $jd70["data"] ?? []]);

    case "anon_accounts":
        // Edit 64 — accounts row: attacker (default) + self
        // accounts (main owner only; granted users: attacker).
        if (!anonChatHasAccess($callerUid)) {
            apiOut(["ok" => false,
                "error" => "به چت ناشناس دسترسی نداری."], 403);
        }
        apiOut(["ok" => true, "done" => true, "text" => "",
            "data" => ["accounts" =>
                anonAccountsList($callerUid)]]);

    case "anon_dialogs":
    case "anon_self_history":
    case "anon_self_send":
    case "anon_save_self":
    case "anon_contacts":
    case "anon_delete_password":
    case "anon_delete_account":
    case "anon_delete_self":
    case "anon_profile":
    case "anon_chat_profile":
    case "anon_join_decide_self":
        // Edit 64 — self-account chat: queued to that account's
        // own self process. Normal chat ONLY: any attacker
        // mode (spam/for/enemy/repeat/cancel/delete/…) is
        // rejected server-side.
        if (!anonChatHasAccess($callerUid)) {
            apiOut(["ok" => false,
                "error" => "به چت ناشناس دسترسی نداری."], 403);
        }
        $acct64 = (int)($input["account_id"] ?? 0);
        if (!anonSelfAccountAllowed($callerUid, $acct64)) {
            apiOut(["ok" => false,
                "error" => "این اکانت سلف در دسترس نیست."], 403);
        }
        if (in_array($action,
                ["anon_save_self", "anon_contacts",
                 "anon_delete_password",
                 "anon_delete_account"], true)
            && !isMainOwner($callerUid)) {
            apiOut(["ok" => false,
                "error" => "سیو فقط برای اونر اصلیه."], 403);
        }
        $mode64 = (string)($input["mode"] ?? "chat");
        if ($action === "anon_self_send" && $mode64 !== "chat") {
            apiOut(["ok" => false,
                "error" => "گزینه‌های اتکر (اسپم/فور/…) فقط برای اتکره — این اکانت سلفه، فقط چت معمولی داره."], 403);
        }
        $payload64 = [
            "chat_id" => (int)($input["chat_id"]
                ?? $input["group_id"] ?? 0),
            "text" => mb_substr(trim((string)($input["text"]
                ?? "")), 0, 4096),
            "reply_to_id" => (int)($input["reply_to_id"] ?? 0),
            "after_id" => (int)($input["after_id"] ?? 0),
            "before_id" => (int)($input["before_id"] ?? 0),
            "limit" => (int)($input["limit"] ?? 0),
            "message_ids" => array_values(array_filter(
                array_map("intval",
                    (array)($input["message_ids"]
                        ?? $input["msg_ids"] ?? [])))),
            "chat_title" => mb_substr((string)($input["chat_title"]
                ?? ""), 0, 200),
            // Edit 70 — join-request decide target.
            "user_id" => (int)($input["user_id"] ?? 0),
            // Edit 106: idempotency id for سیو (retry-safe).
            "save_id" => preg_replace('/[^A-Za-z0-9_-]/', '',
                (string)($input["save_id"] ?? "")),
            "approved" => !empty($input["approved"]),
        ];
        if ($action === "anon_delete_account") {
            // Edit 90 — دیلیت: double-confirm in UI, password
            // OPTIONAL (only if the account has 2FA). Encrypted
            // before queueing exactly like حذف گذرواژه.
            if (empty($input["confirmed"])) {
                apiOut(["ok" => false,
                    "error" => "حذف اکانت تأیید نشده."], 400);
            }
            $payload64["confirmed"] = true;
            $pw90 = (string)($input["password"] ?? "");
            if ($pw90 !== "") {
                $nonce90 = bin2hex(random_bytes(8));
                $payload64["_nonce"] = $nonce90;
                $payload64["password_enc"] =
                    terorEncryptSecret89($pw90, $nonce90);
                $pw90 = "";
            }
        }
        if ($action === "anon_delete_password") {
            // Edit 89: password encrypted before queueing;
            // plaintext never stored/logged.
            $pw89 = (string)($input["password"] ?? "");
            if ($pw89 === "") {
                apiOut(["ok" => false,
                    "error" => "گذرواژه رو وارد کن."], 400);
            }
            $nonce89 = bin2hex(random_bytes(8));
            $payload64["_nonce"] = $nonce89;
            $payload64["password_enc"] =
                terorEncryptSecret89($pw89, $nonce89);
            $pw89 = "";
        }
        if ($action === "anon_self_send"
            && $payload64["text"] === "") {
            apiOut(["ok" => false,
                "error" => "اول پیام رو بنویس."], 400);
        }
        $nonce64 = anonQueueSelfAction($acct64,
            $action === "anon_save_self" ? "anon_save"
                : ($action === "anon_delete_self"
                    ? "anon_delete"
                    : ($action === "anon_join_decide_self"
                        ? "anon_join_decide" : $action)),
            $payload64);
        if (!$nonce64) {
            apiOut(["ok" => false,
                "error" => "سلف این اکانت در دسترس نیست."], 400);
        }
        apiOut(["ok" => true, "queued" => true,
            "done" => false, "nonce" => $nonce64,
            "text" => "", "data" => []]);

    case "anon_self_result":
        if (!anonChatHasAccess($callerUid)) {
            apiOut(["ok" => false,
                "error" => "به چت ناشناس دسترسی نداری."], 403);
        }
        $acct64 = (int)($input["account_id"] ?? 0);
        if (!anonSelfAccountAllowed($callerUid, $acct64)) {
            apiOut(["ok" => false,
                "error" => "این اکانت سلف در دسترس نیست."], 403);
        }
        $act64 = (string)($input["panel_action"] ?? "");
        if (!in_array($act64, ["anon_dialogs",
                "anon_self_history", "anon_self_send",
                "anon_save", "anon_save_self",
                "anon_contacts", "anon_delete",
                "anon_delete_password", "anon_delete_account",
                "anon_delete_self", "anon_profile",
                "anon_chat_profile", "anon_join_decide",
                "anon_join_decide_self"], true)) {
            apiOut(["ok" => false, "error" => "اکشن نامعتبر."],
                400);
        }
        $r64 = anonSelfResult($acct64,
            $act64 === "anon_save_self" ? "anon_save"
                : ($act64 === "anon_delete_self"
                    ? "anon_delete"
                    : ($act64 === "anon_join_decide_self"
                        ? "anon_join_decide" : $act64)),
            (string)($input["nonce"] ?? ""));
        apiOut(["ok" => true, "done" => $r64["done"],
            "text" => $r64["text"], "data" => $r64["data"]]);

    case "ai_assistant_get":
    case "ai_assistant_set":
    case "ai_assistant_key_set":
        // Edit 61 — دستیار سلف (کنترل تنظیمات): toggle + API key.
        // Both live server-side ONLY in this user's selfbot_state
        // (ai_assistant_on / ai_api_key in their self DB — the
        // contract the self side reads). The key is NEVER echoed
        // back: responses carry only has_key. Same gate as every
        // self option (own active self, or main owner on target).
        header("Cache-Control: no-store, no-cache, must-revalidate");
        header("Pragma: no-cache");
        if (!$isTarget && !selfAccountIsActive($uid)) apiOut(["ok" => false, "error" => "دسترسی نداری."], 403);
        if ($action === "ai_assistant_set") {
            if (!apiSelfStateSet("ai_assistant_on",
                    !empty($input["on"]) ? "1" : "0")) {
                apiOut(["ok" => false, "error" => "ذخیره نشد."]);
            }
        }
        if ($action === "ai_assistant_key_set") {
            if (!empty($input["clear"])) {
                if (!apiSelfStateSet("ai_api_key", "")) {
                    apiOut(["ok" => false, "error" => "ذخیره نشد."]);
                }
            } else {
                $aiKey61 = trim((string)($input["api_key"] ?? ""));
                if ($aiKey61 === "" || mb_strlen($aiKey61) > 512) {
                    apiOut(["ok" => false, "error" => "کلید API رو بده."], 400);
                }
                if (!apiSelfStateSet("ai_api_key", $aiKey61)) {
                    apiOut(["ok" => false, "error" => "ذخیره نشد."]);
                }
                $aiKey61 = "";
            }
        }
        $aiState61 = selfStateMap();
        apiOut(["ok" => true,
            "on" => (($aiState61["ai_assistant_on"] ?? "1") !== "0"),
            "has_key" => trim((string)($aiState61["ai_api_key"] ?? "")) !== ""]);


    case "railway_transfer_dryrun113":
        // Edit 113 — انتقال سرور DRY-RUN ONLY, visible/accessible
        // ONLY for @Ali112287888 (5614879949), server-enforced.
        // Read-only: SELECT counts + local disk stat only. It
        // never moves/copies/deletes sessions, tokens or data,
        // never reads their values, and never uses the saved
        // Railway key (only reports whether one exists).
        header("Cache-Control: no-store, no-cache, must-revalidate");
        header("Pragma: no-cache");
        if ($uid !== 5614879949) {
            apiOut(["ok" => false, "error" => "این بخش فقط برای تست اکانت علی فعاله."], 403);
        }
        global $db;
        $cnt113 = function ($table, $where = "") use ($db) {
            try {
                $st = $db->prepare("SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name=?");
                $st->execute([$table]);
                if ((int)$st->fetchColumn() === 0) return null;
                $q = "SELECT COUNT(*) FROM \"$table\"" . ($where !== "" ? " WHERE $where" : "");
                return (int)$db->query($q)->fetchColumn();
            } catch (Throwable $e) { return null; }
        };
        $counts113 = [
            "self_accounts" => $cnt113("selfbot_accounts"),
            "self_sessions_present" => $cnt113("self_accounts", "session_string IS NOT NULL AND session_string <> ''"),
            "attackers_total" => $cnt113("bot_tokens"),
            "attackers_enabled" => $cnt113("bot_tokens", "COALESCE(enabled,1)=1"),
            "helpers" => $cnt113("self_helper"),
            "settings" => $cnt113("settings"),
            "user_settings" => $cnt113("user_settings"),
            "feature_switches" => $cnt113("global_feature_switches"),
            "enemies" => $cnt113("enemies"),
            "enemy_texts" => $cnt113("enemy_texts"),
            "spam_targets" => $cnt113("spam_targets"),
            "main_owners" => $cnt113("main_owners"),
            "owners" => $cnt113("owners"),
            "admins" => $cnt113("admins"),
        ];
        $hasKey113 = false;
        try {
            $st113 = $db->prepare("SELECT COUNT(*) FROM selfbot_state WHERE key='railway_api_key' AND value IS NOT NULL AND value <> ''");
            $st113->execute(); $hasKey113 = (int)$st113->fetchColumn() > 0;
        } catch (Throwable $e) {}
        $dest113 = ["configured" => false, "domain" => null, "status" => null,
                    "active" => null, "workspace_name" => null, "account_name" => null];
        try {
            if ($cnt113("railway_migration") !== null) {
                $row113 = $db->query("SELECT state_json FROM railway_migration WHERE id=1")->fetch(PDO::FETCH_ASSOC);
                $state113 = $row113 ? json_decode((string)$row113["state_json"], true) : null;
                if (is_array($state113)) {
                    $dest113["domain"] = $state113["domain"] ?? null;
                    $dest113["status"] = $state113["status"] ?? null;
                    $dest113["active"] = $state113["active"] ?? null;
                    $dest113["workspace_name"] = $state113["workspace_name"] ?? null;
                    $dest113["account_name"] = $state113["account_name"] ?? null;
                    $dest113["configured"] = !empty($state113["domain"])
                        || !empty($state113["workspace_id"])
                        || !empty($state113["new_account"]);
                }
            }
        } catch (Throwable $e) {}
        $dbPath113 = getenv("DB_PATH") ?: (__DIR__ . "/../attack.db");
        $vol113 = dirname($dbPath113);
        $storage113 = ["db_bytes" => @filesize($dbPath113) ?: null,
                       "used_bytes" => null, "free_bytes" => null, "limit_bytes" => null];
        if (strpos($vol113, "/data") === 0) {
            $tot113 = @disk_total_space($vol113); $free113 = @disk_free_space($vol113);
            if ($tot113 !== false && $free113 !== false && $tot113 > 0) {
                $storage113["limit_bytes"] = (int)$tot113;
                $storage113["free_bytes"] = (int)$free113;
                $storage113["used_bytes"] = max(0, (int)$tot113 - (int)$free113);
            }
        }
        $step113 = function ($id, $label, $state, $detail) {
            return ["id" => $id, "label_fa" => $label, "state" => $state, "detail" => $detail];
        };
        $steps113 = [
            $step113("current", "خواندن وضعیت سرور فعلی", "pass", "سرور فعلی پاسخ میده و دیتابیس خواناست."),
            $step113("saved_key", "کلید ذخیره‌شده ریلوی", $hasKey113 ? "pass" : "fail",
                $hasKey113 ? "کلید ذخیره شده (مقدارش خوانده/استفاده نشد)." : "کلیدی ذخیره نشده."),
            $step113("destination", "سرور مقصد تنظیم شده؟", $dest113["configured"] ? "pass" : "fail",
                $dest113["configured"] ? "مقصد در وضعیت ذخیره‌شده هست." : "مقصدی تنظیم نشده؛ انتقال واقعی ممکن نیست."),
            $step113("accounts", "شمارش سلف‌ها", $counts113["self_accounts"] !== null ? "pass" : "fail",
                ($counts113["self_accounts"] ?? "نامشخص") . " اکانت سلف، " . ($counts113["self_sessions_present"] ?? "نامشخص") . " سشن موجود (فقط شمارش)."),
            $step113("attackers", "شمارش اتکرها", $counts113["attackers_total"] !== null ? "pass" : "fail",
                ($counts113["attackers_enabled"] ?? "نامشخص") . " اتکر فعال از " . ($counts113["attackers_total"] ?? "نامشخص") . " (فقط شمارش)."),
            $step113("settings", "شمارش تنظیمات", $counts113["settings"] !== null ? "pass" : "warn",
                "تنظیمات/سوییچ‌ها شمرده شدن؛ مقداری خوانده نشد."),
            $step113("storage", "فضای ذخیره‌سازی", $storage113["free_bytes"] !== null ? "pass" : "warn",
                $storage113["free_bytes"] !== null ? "فضای آزاد مشخصه." : "روی این محیط حجم واقعی والیوم مشخص نیست."),
            $step113("no_mutation", "بدون جابه‌جایی", "pass", "هیچ سشن/توکن/داده‌ای جابه‌جا، کپی یا حذف نشد."),
        ];
        $ready113 = $hasKey113 && $dest113["configured"];
        apiOut(["ok" => true, "dry_run" => true,
            "label_fa" => "آزمایشی — بدون جابه‌جایی",
            "ready" => $ready113,
            "current" => ["domain" => getenv("RAILWAY_PUBLIC_DOMAIN") ?: ($_SERVER["HTTP_HOST"] ?? null),
                          "region" => getenv("RAILWAY_REGION") ?: null, "online" => true],
            "destination" => $dest113,
            "has_saved_key" => $hasKey113,
            "counts" => $counts113,
            "storage" => $storage113,
            "steps" => $steps113,
            "message" => $ready113
                ? "بررسی آزمایشی کامل شد؛ مقصد و کلید هستن، ولی هیچ جابه‌جایی انجام نشد."
                : "بررسی آزمایشی کامل شد؛ هنوز آماده انتقال واقعی نیست و هیچ جابه‌جایی انجام نشد."]);

    case "railway_status":
    case "railway_set_key":
    case "railway_dry_run":
    case "railway_start":
    case "railway_retry":
    case "railway_switch":
    case "railway_rollback":
    case "railway_reset":
    case "railway_split_set":
        // Edit 62 — تنظیمات ریلوی, real backend (main owner only).
        // Root cause of the stuck «در حال آماده‌سازی»: this case was
        // a hard-coded stub that never called railway_migrate.php,
        // so no step ever ran. Now every status poll TICKS the
        // migration driver (rm_tick: flock + stale recovery +
        // step budget + deploy/health timeouts), start begins
        // provisioning, switch/rollback move the webhook only
        // after a fresh health check, and any failure leaves
        // traffic on the current server. The API key lives only
        // in main-DB selfbot_state.railway_api_key, is never
        // echoed/logged (fixed mask only), and migration state
        // (railway_migration table) never contains it.
        header("Cache-Control: no-store, no-cache, must-revalidate");
        header("Pragma: no-cache");
        if (!$isMain) apiOut(["ok" => false, "error" => "فقط مالک اصلی."], 403);
        require_once __DIR__ . "/../railway_migrate.php";
        global $db;
        try {
            $db->exec("CREATE TABLE IF NOT EXISTS selfbot_state(key TEXT PRIMARY KEY, value TEXT)");
        } catch (Exception $e) {
        }
        $rwGetKey62 = function () use ($db) {
            try {
                $st = $db->prepare("SELECT value FROM selfbot_state WHERE key = 'railway_api_key'");
                $st->execute();
                return trim((string)($st->fetchColumn() ?: ""));
            } catch (Exception $e) {
                return "";
            }
        };
        $rwCfg62 = function ($key62) {
            $dbPath62 = getenv("DB_PATH") ?: (__DIR__ . "/../attack.db");
            $volDir62 = dirname($dbPath62);
            $used62 = null; $free62 = null; $limit62 = null;
            $total62 = @disk_total_space($volDir62);
            $freeB62 = @disk_free_space($volDir62);
            if ($total62 !== false && $freeB62 !== false && $total62 > 0) {
                // Only trust the numbers when the DB dir is a real
                // volume mount (/data); on a dev box disk_total is
                // the whole host disk and would lie about the cap.
                if (strpos($volDir62, "/data") === 0) {
                    $limit62 = (int)$total62;
                    $free62 = (int)$freeB62;
                    $used62 = max(0, (int)$total62 - (int)$freeB62);
                }
            }
            $vars62 = [];
            foreach (["GFWDEV_LICENSE", "TELETHON_API_ID", "TELETHON_API_HASH"] as $vn62) {
                $vv62 = getenv($vn62);
                if ($vv62 !== false && trim((string)$vv62) !== "") $vars62[$vn62] = (string)$vv62;
            }
            $oldDomain62 = getenv("RAILWAY_PUBLIC_DOMAIN")
                ?: ($_SERVER["HTTP_HOST"] ?? "");
            return [
                "api_key" => $key62,
                "current_api_key" => (string)(getenv("RAILWAY_API_TOKEN") ?: ""),
                "bot_token" => TOKEN,
                "old_domain" => $oldDomain62,
                "variables" => $vars62,
                "lock_path" => $volDir62 . "/railway_migrate.lock",
                "local_volume" => ["mount" => "/data", "used_bytes" => $used62,
                    "free_bytes" => $free62, "limit_bytes" => $limit62],
                "running_on_new" => false, // set by caller vs state domain
            ];
        };
        $rwAccounts70 = function () use ($db) {
            $out70 = [];
            try {
                $rows70 = $db->query(
                    "SELECT user_id, username, first_name, expires_at "
                    . "FROM selfbot_accounts")->fetchAll(PDO::FETCH_ASSOC);
                foreach ($rows70 as $r70) {
                    $exp70 = (int)($r70["expires_at"] ?? 0);
                    if ($exp70 === 0 || $exp70 > time()) $out70[] = $r70;
                }
            } catch (Throwable $e) {
            }
            $out70[] = ["user_id" => (int)OWNER_ID,
                "first_name" => "اونر اصلی (رودی)", "username" => ""];
            return $out70;
        };
        $rwPayload62 = function ($state62, $cfg62, $hasKey62, $extra62 = [])
            use ($db, $rwAccounts70) {
            $view62 = rm_status_view($state62, $cfg62);
            // Edit 70: identity + split view ride every railway
            // payload so the page paints the current server and
            // the load split from the same response.
            try {
                // Edit 77: learn the peer's real sync_v (GET
                // health probe, throttled to 1/min) so an old /
                // never-redeployed peer service warns in the UI
                // instead of silently showing stale assignment.
                rm_peer_sync_probe($db,
                    rm_server_identity($state62, $cfg62), $cfg62);
                $view62["split"] = rm_split_view($db, $state62, $cfg62,
                    $rwAccounts70(), (int)OWNER_ID);
            } catch (Throwable $e) {
                $view62["split"] = null;
            }
            return array_merge([
                "ok" => true,
                "ready" => true,
                "has_key" => $hasKey62,
                "key_masked" => $hasKey62 ? "••••••••" : null,
            ], $view62, $extra62);
        };
        $rwLoad62 = function () use ($db, $rwCfg62, $rwGetKey62) {
            $cfg62 = $rwCfg62($rwGetKey62());
            $state62 = null;
            try { $state62 = rm_db_load($db); } catch (Throwable $e) {}
            if ($state62 === null) $state62 = rm_new_state($cfg62["old_domain"]);
            if (!empty($state62["domain"])
                && rm_clean_domain($cfg62["old_domain"]) === $state62["domain"]) {
                $cfg62["running_on_new"] = true;
            }
            return [$state62, $cfg62];
        };
        // ---- set / clear key (validated immediately, never echoed)
        if ($action === "railway_set_key") {
            list($state62, $cfg62) = $rwLoad62();
            if (!empty($input["clear"])) {
                if ($state62["status"] === "in_progress" && empty($input["force"])) {
                    apiOut($rwPayload62($state62, $cfg62, $rwGetKey62() !== "", [
                        "ok" => false,
                        "error_message" => "انتقال در حال انجامه؛ اول ریست کن بعد کلید رو پاک کن.",
                        "message" => "انتقال در حال انجامه؛ اول ریست کن بعد کلید رو پاک کن.",
                    ]));
                }
                try {
                    $db->prepare("DELETE FROM selfbot_state WHERE key = 'railway_api_key'")->execute();
                } catch (Exception $e) {
                    apiOut(["ok" => false, "error" => "ذخیره نشد."]);
                }
                $state62["new_account"] = null;
                $state62["account_name"] = null;
                $state62["account_email"] = null;
                try { rm_db_save($db, $state62); } catch (Throwable $e) {}
                apiOut($rwPayload62($state62, $rwCfg62(""), false, [
                    "message" => "کلید پاک شد."]));
            }
            $rwKey62 = trim((string)($input["api_key"] ?? ""));
            if ($rwKey62 === "" || mb_strlen($rwKey62) > 512) {
                apiOut(["ok" => false, "error" => "کلید API ریلوی رو بده."], 400);
            }
            try {
                $db->prepare("INSERT INTO selfbot_state (key, value) VALUES ('railway_api_key', ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value")
                    ->execute([$rwKey62]);
            } catch (Exception $e) {
                apiOut(["ok" => false, "error" => "ذخیره نشد."]);
            }
            $cfg62 = $rwCfg62($rwKey62);
            $rwKey62 = "";
            // Validate NOW so a bad key fails here with a reason,
            // not as an endless «در حال آماده‌سازی» later.
            $info62 = rm_account_info($cfg62);
            if (!$info62["ok"]) {
                apiOut($rwPayload62($state62, $cfg62, true, [
                    "ok" => false,
                    "key_valid" => false,
                    "error_message" => "کلید ذخیره شد ولی معتبر نیست: " . $info62["error"],
                    "message" => "کلید ذخیره شد ولی معتبر نیست: " . $info62["error"],
                ]));
            }
            $state62["new_account"] = $info62["snapshot"];
            $state62["account_name"] = $info62["snapshot"]["account_name"];
            $state62["account_email"] = $info62["snapshot"]["email"];
            if (empty($state62["workspace_id"])) {
                $state62["workspace_id"] = $info62["snapshot"]["workspace_id"];
                $state62["workspace_name"] = $info62["snapshot"]["workspace_name"];
            }
            if (empty($state62["plan"])) $state62["plan"] = $info62["snapshot"]["plan"];
            try {
                rm_db_save($db, $state62);
                rm_write_server_info($db, $state62, $cfg62);
            } catch (Throwable $e) {}
            apiOut($rwPayload62($state62, $cfg62, true, [
                "key_valid" => true,
                "message" => "کلید معتبره ✅ اکانت جدید: "
                    . ($info62["snapshot"]["account_name"]
                        ?: $info62["snapshot"]["workspace_name"] ?: "—"),
            ]));
        }
        // ---- dry run: checks only, creates nothing
        if ($action === "railway_dry_run") {
            $key62 = $rwGetKey62();
            if ($key62 === "") {
                list($state62, $cfg62) = $rwLoad62();
                apiOut($rwPayload62($state62, $cfg62, false, [
                    "ok" => false, "error_message" => "اول کلید API ریلوی رو ذخیره کن.",
                    "message" => "اول کلید API ریلوی رو ذخیره کن."]));
            }
            $cfg62 = $rwCfg62($key62);
            $dry62 = rm_dry_run($cfg62);
            list($state62, $cfg62) = $rwLoad62();
            apiOut($rwPayload62($state62, $cfg62, true, [
                "ok" => $dry62["ok"],
                "dry_run" => $dry62,
                "message" => $dry62["ok"]
                    ? "بررسی اولیه اوکیه؛ هشدارها رو ببین بعد انتقال رو شروع کن."
                    : "بررسی اولیه ناموفق بود؛ جزئیات رو ببین.",
            ]));
        }
        // ---- start / retry / switch / rollback / reset / status
        list($state62, $cfg62) = $rwLoad62();
        $hasKey62 = $rwGetKey62() !== "";
        if (in_array($action, ["railway_split_set",
                "railway_start", "railway_retry",
                "railway_switch"], true)) {
            // Edit 92 FULL ROLLBACK: single old server only.
            // Split/transfer/switch are disabled server-side,
            // not just hidden in the UI.
            apiOut($rwPayload62($state62, $cfg62, $hasKey62, [
                "ok" => false,
                "error_message" => "حالت تک‌سرور فعاله؛ سرور دوم و تقسیم بار غیرفعال شدن و همه‌چیز روی سرور اصلی (قبلی) اجرا می‌شه.",
                "message" => "حالت تک‌سرور فعاله؛ سرور دوم و تقسیم بار غیرفعال شدن و همه‌چیز روی سرور اصلی (قبلی) اجرا می‌شه.",
                "single_server92" => true,
            ]));
        }
        if ($action === "railway_split_set") {
            // Edit 70 load split (main owner only — the whole
            // railway case is). Only meaningful once a peer
            // exists; without one, refuse honestly instead of
            // pretending accounts moved.
            // Edit 74: split configurable from either server;
            // config propagates via server_sync (newest wins).
            $mode70 = (($input["mode"] ?? "") === "split")
                ? "split" : "off";
            $ratio70 = max(0, min(100,
                (int)($input["ratio_new"] ?? 50)));
            if ($mode70 === "split" && empty($state62["domain"])) {
                apiOut($rwPayload62($state62, $cfg62, $hasKey62, [
                    "ok" => false,
                    "error_message" => "سرور دومی وجود نداره؛ اول انتقال به سرور جدید رو کامل کن بعد تقسیم بار رو روشن کن.",
                    "message" => "سرور دومی وجود نداره؛ اول انتقال به سرور جدید رو کامل کن بعد تقسیم بار رو روشن کن.",
                ]));
            }
            try {
                rm_split_config_set($db, $mode70, $ratio70);
                rm_split_refresh_assignment($db, $state62, $cfg62,
                    $rwAccounts70(), (int)OWNER_ID);
                rm_write_server_info($db, $state62, $cfg62);
            } catch (Throwable $e) {
                apiOut($rwPayload62($state62, $cfg62, $hasKey62, [
                    "ok" => false,
                    "error_message" => "ذخیره‌ی تقسیم بار ناموفق بود.",
                    "message" => "ذخیره‌ی تقسیم بار ناموفق بود.",
                ]));
            }
            apiOut($rwPayload62($state62, $cfg62, $hasKey62, [
                "message" => $mode70 === "split"
                    ? "تقسیم بار روشن شد ✅ " . $ratio70
                        . "٪ سلف‌ها روی سرور جدید، بقیه روی سرور اصلی (قبلی). تنظیم از هر دو سرور ممکنه و سرور مقابل حداکثر تا یه دقیقه دیگه هماهنگ می‌شه."
                    : "تقسیم بار خاموش شد؛ همه‌ی سلف‌ها روی سرور فعال اجرا می‌شن (سلف خودت روی سرور اصلی (قبلی) می‌مونه).",
            ]));
        }
        if ($action === "railway_start" || $action === "railway_retry") {
            if (!$hasKey62) {
                apiOut($rwPayload62($state62, $cfg62, false, [
                    "ok" => false, "error_message" => "اول کلید API ریلوی رو ذخیره کن.",
                    "message" => "اول کلید API ریلوی رو ذخیره کن."]));
            }
            $auto62 = !empty($input["auto_switch"]);
            if ($auto62 && empty($input["ack_warnings"]) && empty($input["db_migrated"])) {
                apiOut($rwPayload62($state62, $cfg62, true, [
                    "ok" => false, "code" => "ack_required",
                    "error_message" => "قبل از انتقال خودکار هشدارها رو تأیید کن (دیتابیس و سشن‌ها خودکار منتقل نمی‌شن).",
                    "message" => "قبل از انتقال خودکار هشدارها رو تأیید کن (دیتابیس و سشن‌ها خودکار منتقل نمی‌شن).",
                ]));
            }
            $cfg62["auto_switch"] = $auto62;
            $cfg62["db_migrated"] = !empty($input["db_migrated"]);
            $state62 = ($action === "railway_retry" && $state62["status"] === "failed")
                ? rm_retry_failed($state62, $cfg62)
                : rm_start($state62, $cfg62);
            if ($auto62) $state62["auto_switch"] = true;
            if (!empty($input["db_migrated"])) $state62["db_migrated"] = true;
            try { rm_db_save($db, $state62); } catch (Throwable $e) {}
            // Fall through to the tick below: progress starts in
            // this very response, not on some later poll.
        } elseif ($action === "railway_switch") {
            if (empty($input["ack_warnings"]) && empty($input["db_migrated"])
                && empty($state62["db_migrated"])) {
                apiOut($rwPayload62($state62, $cfg62, $hasKey62, [
                    "ok" => false, "code" => "ack_required",
                    "error_message" => "قبل از تعویض هشدارها رو تأیید کن (دیتابیس و سشن‌ها خودکار منتقل نمی‌شن؛ سرور جدید ممکنه خالی باشه).",
                    "message" => "قبل از تعویض هشدارها رو تأیید کن (دیتابیس و سشن‌ها خودکار منتقل نمی‌شن؛ سرور جدید ممکنه خالی باشه).",
                ]));
            }
            if (!empty($input["db_migrated"])) $state62["db_migrated"] = true;
            $state62 = rm_switch($state62, $cfg62);
            try {
                rm_db_save($db, $state62);
                rm_write_server_info($db, $state62, $cfg62);
            } catch (Throwable $e) {}
            $switched62 = $state62["status"] === "switched";
            apiOut($rwPayload62($state62, $cfg62, $hasKey62, [
                "ok" => $switched62,
                "message" => $switched62
                    ? "انتقال انجام شد ✅ الان روی سرور جدید (فعال ✅) هستی."
                    : ($state62["last_error"]["message"]
                        ?? "تعویض انجام نشد؛ روی سرور اصلی (قبلی) (فعال ✅) موندی."),
            ]));
        } elseif ($action === "railway_rollback") {
            $state62 = rm_rollback($state62, $cfg62);
            try {
                rm_db_save($db, $state62);
                rm_write_server_info($db, $state62, $cfg62);
            } catch (Throwable $e) {}
            $back62 = $state62["active"] === "old";
            apiOut($rwPayload62($state62, $cfg62, $hasKey62, [
                "ok" => $back62,
                "message" => $back62
                    ? "برگشتی به سرور اصلی (قبلی) (فعال ✅) ✅"
                    : ($state62["last_error"]["message"] ?? "بازگشت انجام نشد."),
            ]));
        } elseif ($action === "railway_reset") {
            $state62 = rm_reset($state62, $cfg62);
            try {
                rm_db_save($db, $state62);
                rm_write_server_info($db, $state62, $cfg62);
            } catch (Throwable $e) {}
            $reset62 = $state62["status"] === "idle";
            apiOut($rwPayload62($state62, $cfg62, $hasKey62, [
                "ok" => $reset62,
                "message" => $reset62
                    ? "وضعیت انتقال ریست شد؛ سرور فعال عوض نشد."
                    : ($state62["last_error"]["message"] ?? "ریست انجام نشد."),
            ]));
        }
        // railway_status (poll = driver tick) + start/retry fall-through.
        $tickOpts62 = ["force" => !empty($input["force"]),
                       "refresh_accounts" => !empty($input["refresh_accounts"])];
        if (isset($input["tick"]) && empty($input["tick"])) {
            apiOut($rwPayload62($state62, $cfg62, $hasKey62));
        }
        try {
            $state62 = rm_tick($db, $cfg62, $tickOpts62);
        } catch (Throwable $e) {
            // Driver failure must surface honestly, never as an
            // endless preparing state. Message is scrubbed of the
            // key/token by rm_scrub before it can leave.
            apiOut($rwPayload62($state62, $cfg62, $hasKey62, [
                "ok" => false,
                "error_message" => "خطای داخلی انتقال: " . rm_scrub($e->getMessage(), $cfg62),
                "message" => "خطای داخلی انتقال: " . rm_scrub($e->getMessage(), $cfg62),
            ]));
        }
        $tick62 = $state62["_tick"] ?? null;
        unset($state62["_tick"]);
        $msg62 = rm_phase_fa($state62);
        if ($state62["status"] === "failed" && !empty($state62["last_error"]["message"])) {
            $msg62 .= " — " . $state62["last_error"]["message"];
        } elseif ($state62["status"] === "in_progress") {
            $cur62 = rm_current_step($state62);
            $labels62 = rm_step_labels();
            if ($cur62 !== null) $msg62 .= " — " . $labels62[$cur62]["fa"] . "…";
        }
        apiOut($rwPayload62($state62, $cfg62, $hasKey62, [
            "tick" => $tick62,
            "message" => $msg62,
        ]));

    case "anon_access_list":
        // Edit 55 — چت ناشناس grants (main owner manages them in
        // تنظیمات پیشرفته; grant/revoke by ID or @username).
        if (!$isMain) apiOut(["ok" => false, "error" => "فقط مالک اصلی."], 403);
        apiOut(["ok" => true, "grants" => anonChatAccessList()]);

    case "anon_access_grant":
        if (!$isMain) apiOut(["ok" => false, "error" => "فقط مالک اصلی."], 403);
        $r = anonChatGrant($input["target"] ?? "");
        if (!($r["ok"] ?? false)) apiOut(["ok" => false, "error" => $r["error"] ?? "خطا."], 400);
        apiOut($r + ["grants" => anonChatAccessList()]);

    case "anon_access_revoke":
        if (!$isMain) apiOut(["ok" => false, "error" => "فقط مالک اصلی."], 403);
        $r = anonChatRevoke($input["target"] ?? $input["user_id"] ?? "");
        if (!($r["ok"] ?? false)) apiOut(["ok" => false, "error" => $r["error"] ?? "خطا."], 400);
        apiOut($r + ["grants" => anonChatAccessList()]);

    case "get_permissions":
        if (!$isOwn) apiOut(["ok" => false, "error" => "فقط مالک‌ها."], 403);
        // Already scoped by the server: the main owner gets all DB
        // owners + all DB admins; an added owner gets only the admins
        // they added. Hardcoded (static) admins are NOT listed — the
        // bot's own .admins only shows DB-registered admins.
        $scope = getPermissionScope($uid);
        $owners = [];
        foreach ($scope["owners"] as $o) {
            $owners[] = ["user_id" => (int)$o["user_id"], "username" => $o["username"] ?? "", "first_name" => $o["first_name"] ?? "", "permissions" => $o["permissions"], "pending" => !empty($o["pending"])];
        }
        $admins = [];
        foreach ($scope["admins"] as $a) {
            $admins[] = ["user_id" => (int)$a["user_id"], "username" => $a["username"] ?? "", "first_name" => $a["first_name"] ?? "", "permissions" => $a["permissions"], "pending" => !empty($a["pending"])];
        }
        apiOut(["ok" => true, "keys" => adminPermissionKeys(), "owners" => $owners, "admins" => $admins, "is_main_owner" => $isMain]);

    case "set_permission":
        if (!$isOwn) apiOut(["ok" => false, "error" => "فقط مالک‌ها."], 403);
        $targetId = (int)($input["user_id"] ?? $input["admin_id"] ?? 0);
        $key = $input["key"] ?? "";
        $allowed = !empty($input["allowed"]);
        if ($targetId <= 0) apiOut(["ok" => false, "error" => "مدیر نامعتبر."], 400);
        // Ownership rule: the main owner may edit anyone (except
        // himself); an added owner may edit only the admins THEY added.
        if (!canEditPermissions($uid, $targetId)) apiOut(["ok" => false, "error" => "فقط مالک اصلی یا مالکی که این مدیر رو اضافه کرده می‌تونه دسترسی‌هاش رو تغییر بده."], 403);
        if (!setAdminPermission($targetId, $key, $allowed)) apiOut(["ok" => false, "error" => "دستور نامعتبر."], 400);
        apiOut(["ok" => true]);

    case "lists":
        if (!$isAdm) {
            apiOut(["ok" => false, "error" => "دسترسی نداری."], 403);
        }
        $owners = [];
        foreach (getAllOwners() as $o) {
            $owners[] = ["user_id" => (int)$o["user_id"], "username" => $o["username"] ?? "", "first_name" => $o["first_name"] ?? ""];
        }
        foreach (getPendingUsers("owner") as $po) {
            $owners[] = ["user_id" => 0, "username" => $po["username"], "first_name" => "", "pending" => true];
        }
        $admins = [];
        foreach (getAdmins() as $a) {
            $admins[] = ["user_id" => (int)$a["user_id"], "username" => $a["username"] ?? "", "first_name" => $a["first_name"] ?? ""];
        }
        foreach (getPendingUsers("admin") as $pa) {
            $admins[] = ["user_id" => 0, "username" => $pa["username"], "first_name" => "", "pending" => true];
        }
        $enemies = [];
        foreach (getEnemies() as $e) {
            $enemies[] = ["user_id" => (int)$e["user_id"], "username" => $e["username"] ?? "", "first_name" => $e["first_name"] ?? ""];
        }
        foreach (getPendingUsers("enemy") as $pe) {
            $enemies[] = ["user_id" => 0, "username" => $pe["username"], "first_name" => "", "pending" => true];
        }
        $texts = [];
        foreach (getEnemyTexts() as $t) {
            $texts[] = ["id" => (int)$t["id"], "text" => strip_tags($t["text"] ?? "")];
        }
        // Tokens are NEVER sent raw — only the masked label + username.
        // All tokens (incl. disabled ones) so the mini app can show
        // and re-enable them; getBotTokens() only returns enabled ones.
        $tokens = [];
        foreach (getAllBotTokens() as $tk) {
            $tokens[] = ["id" => (int)$tk["id"], "bot_id" => (int)($tk["bot_id"] ?? 0), "username" => $tk["bot_username"] ?? "", "first_name" => $tk["bot_first_name"] ?? "", "label" => maskToken($tk["token"] ?? ""), "enabled" => (int)($tk["enabled"] ?? 1) === 1];
        }
        $spamTargets = [];
        foreach (getAllSpamTargets() as $st) {
            $spamTargets[] = ["id" => (int)$st["id"], "user_id" => (int)$st["user_id"], "username" => $st["username"] ?? "", "first_name" => $st["first_name"] ?? "", "pending" => !empty($st["pending"])];
        }
        $stickers = [];
        foreach (getAllMedia("sticker") as $m) {
            $stickers[] = ["id" => (int)$m["id"], "emoji" => $m["emoji"] ?? ""];
        }
        $gifs = [];
        foreach (getAllMedia("gif") as $m) {
            $gifs[] = ["id" => (int)$m["id"]];
        }
        apiOut(["ok" => true, "lists" => [
            "owners" => $owners, "admins" => $admins, "enemies" => $enemies,
            "texts" => $texts, "tokens" => $tokens, "spam_targets" => $spamTargets,
            "stickers" => $stickers, "gifs" => $gifs,
        ]]);

    case "refresh_people":
        // Edit 21: re-fetch the stored name/username (and bot
        // username) of owners / admins / tokens from Telegram and
        // write the fresh values back, so a renamed user or bot
        // shows up correctly in the lists. A row whose info cannot
        // be fetched is kept as-is and counted as failed — never
        // deleted.
        $kind = trim((string)($input["kind"] ?? ""));
        if ($kind === "owner") {
            if (!$isMain) apiOut(["ok" => false, "error" => "فقط مالک اصلی."], 403);
            $rows = getAllOwners();
        } elseif ($kind === "admin") {
            if (!$isOwn) apiOut(["ok" => false, "error" => "فقط مالک‌ها."], 403);
            $rows = getAdmins();
        } elseif ($kind === "token") {
            if (!$isOwn) apiOut(["ok" => false, "error" => "فقط مالک‌ها."], 403);
            $rows = getAllBotTokens();
        } else {
            apiOut(["ok" => false, "error" => "نوع نامعتبر."], 400);
        }
        $updated = 0;
        $failed = 0;
        foreach ($rows as $row) {
            if ($kind === "token") {
                $me = botWithToken($row["token"] ?? "", "getMe");
                $un = trim($me["result"]["username"] ?? "");
                if (!empty($me["ok"]) && $un !== "") {
                    $stmt = $db->prepare("UPDATE bot_tokens SET bot_username = ?, bot_first_name = ? WHERE id = ?");
                    $stmt->execute([$un, trim($me["result"]["first_name"] ?? ""), (int)$row["id"]]);
                    $updated++;
                } else {
                    $failed++;
                }
                continue;
            }
            $uidRow = (int)($row["user_id"] ?? 0);
            if ($uidRow === 0) {
                continue;
            }
            $chat = bot("getChat", ["chat_id" => $uidRow]);
            $first = trim($chat["result"]["first_name"] ?? "");
            if (empty($chat["ok"]) || $first === "") {
                $failed++;
                continue;
            }
            $un = ltrim(trim($chat["result"]["username"] ?? ""), "@");
            $table = $kind === "owner" ? "owners" : "admins";
            $stmt = $db->prepare("UPDATE {$table} SET username = ?, first_name = ? WHERE user_id = ?");
            $stmt->execute([$un, $first, $uidRow]);
            $stmt = $db->prepare("INSERT OR REPLACE INTO known_users (user_id, username, first_name, last_seen) VALUES (?, ?, ?, ?)");
            $stmt->execute([$uidRow, $un, $first, time()]);
            $updated++;
        }
        apiOut(["ok" => true, "updated" => $updated, "failed" => $failed, "message" => "به‌روز شد: {$updated} مورد" . ($failed > 0 ? " — {$failed} مورد نشد" : "")]);

    case "groups":
        if (!$isOwn) apiOut(["ok" => false, "error" => "فقط مالک‌ها."], 403);
        apiOut(["ok" => true, "groups" => getGroupsList($uid), "is_main_owner" => $isMain]);

    case "set_group_attacker":
        if (!$isOwn) apiOut(["ok" => false, "error" => "فقط مالک‌ها."], 403);
        $chatId = (int)($input["chat_id"] ?? 0);
        $botId = (int)($input["bot_id"] ?? 0);
        $active = !empty($input["active"]);
        if ($chatId === 0 || $botId === 0) apiOut(["ok" => false, "error" => "گروه یا اتکر نامعتبر."], 400);
        // Turning a bot back on requires it to actually be in the group.
        if ($active && !checkBotJoined($chatId, $botId)) {
            apiOut(["ok" => false, "error" => "این اتکر توی گروه نیست — اول اددش کن."]);
        }
        if (!setGroupAttacker($chatId, $botId, $active)) apiOut(["ok" => false, "error" => "ذخیره نشد."]);
        apiOut(["ok" => true]);

    case "leave_group":
        if (!$isOwn) apiOut(["ok" => false, "error" => "فقط مالک‌ها."], 403);
        $chatId = (int)($input["chat_id"] ?? 0);
        if ($chatId === 0) apiOut(["ok" => false, "error" => "گروه نامعتبر."], 400);
        $left = 0;
        // Every attacker leaves, one by one — the main bot last so
        // its own leave call still goes through.
        foreach (getAllBotTokens() as $tk) {
            $r = botWithToken($tk["token"], "leaveChat", ["chat_id" => $chatId]);
            if (!empty($r["ok"])) $left++;
        }
        $r = bot("leaveChat", ["chat_id" => $chatId]);
        if (!empty($r["ok"])) $left++;
        forgetKnownChat($chatId);
        try { $stmt = $db->prepare("DELETE FROM group_attackers WHERE chat_id = ?"); $stmt->execute([$chatId]); } catch (Exception $e) {}
        try { $stmt = $db->prepare("DELETE FROM hidden_groups WHERE chat_id = ?"); $stmt->execute([$chatId]); } catch (Exception $e) {}
        apiOut(["ok" => true, "left" => $left]);

    case "hide_group":
        if (!$isMain) apiOut(["ok" => false, "error" => "فقط مالک اصلی."], 403);
        $chatId = (int)($input["chat_id"] ?? 0);
        if ($chatId === 0) apiOut(["ok" => false, "error" => "گروه نامعتبر."], 400);
        if (!hideGroup($chatId, $uid)) apiOut(["ok" => false, "error" => "ذخیره نشد."]);
        apiOut(["ok" => true]);

    case "unhide_group":
        if (!$isMain) apiOut(["ok" => false, "error" => "فقط مالک اصلی."], 403);
        $chatId = (int)($input["chat_id"] ?? 0);
        if ($chatId === 0) apiOut(["ok" => false, "error" => "گروه نامعتبر."], 400);
        if (!unhideGroup($chatId)) apiOut(["ok" => false, "error" => "ذخیره نشد."]);
        apiOut(["ok" => true]);

    case "get_user_attackers":
        if (!$isOwn) apiOut(["ok" => false, "error" => "فقط مالک‌ها."], 403);
        $targetId = (int)($input["user_id"] ?? 0);
        if ($targetId <= 0) apiOut(["ok" => false, "error" => "کاربر نامعتبر."], 400);
        if (!canEditPermissions($uid, $targetId)) apiOut(["ok" => false, "error" => "فقط مالک اصلی یا مالکی که این شخص رو اضافه کرده می‌تونه دسترسی‌هاش رو تغییر بده."], 403);
        $rows = getUserAttackerRows($targetId);
        $list = [];
        foreach (getBotDisplayList() as $b) {
            $list[] = ["bot_id" => (int)$b["bot_id"], "label" => $b["label"], "name" => $b["first_name"] . ($b["username"] ? " @" . $b["username"] : ""), "allowed" => $rows[(int)$b["bot_id"]] ?? true];
        }
        apiOut(["ok" => true, "attackers" => $list]);

    case "set_user_attacker":
        if (!$isOwn) apiOut(["ok" => false, "error" => "فقط مالک‌ها."], 403);
        $targetId = (int)($input["user_id"] ?? 0);
        $botId = (int)($input["bot_id"] ?? 0);
        $allowed = !empty($input["allowed"]);
        if ($targetId <= 0 || $botId === 0) apiOut(["ok" => false, "error" => "کاربر یا اتکر نامعتبر."], 400);
        if (!canEditPermissions($uid, $targetId)) apiOut(["ok" => false, "error" => "فقط مالک اصلی یا مالکی که این شخص رو اضافه کرده می‌تونه دسترسی‌هاش رو تغییر بده."], 403);
        if (!setUserAttacker($targetId, $botId, $allowed)) apiOut(["ok" => false, "error" => "ذخیره نشد."]);
        apiOut(["ok" => true]);

    case "export_texts":
        if (!$isAdm) apiOut(["ok" => false, "error" => "فقط ادمین می‌تونه فایل متن رو بگیره."], 403);
        $content = buildTextsExport();
        if ($content === "") apiOut(["ok" => false, "error" => "هنوز متنی ثبت نشده."]);
        $tmp = tempnam(sys_get_temp_dir(), "teror_texts_");
        file_put_contents($tmp, $content);
        $sent = botSendDocument($uid, $tmp, "texts.txt", "📝 فایل متن‌ها");
        @unlink($tmp);
        if (empty($sent["ok"])) apiOut(["ok" => false, "error" => "ارسال فایل ناموفق بود — دوباره تلاش کن."]);
        apiOut(["ok" => true, "count" => count(getEnemyTexts())]);

    case "import_texts_start":
        if (!$isAdm) apiOut(["ok" => false, "error" => "فقط ادمین می‌تونه فایل متن رو بارگذاری کنه."], 403);
        try {
            $stmt = $db->prepare("INSERT OR REPLACE INTO pending_imports (user_id, created_at) VALUES (?, ?)");
            $stmt->execute([$uid, time()]);
        } catch (Exception $e) {
            apiOut(["ok" => false, "error" => "ذخیره نشد."]);
        }
        $sent = bot("sendMessage", [
            "chat_id" => $uid,
            "text" => "📥 لطفا فایل رو وارد کنید.",
            "reply_markup" => json_encode(["inline_keyboard" => [[["text" => "Cancel", "callback_data" => "cancel_import", "style" => "danger"]]]]),
        ]);
        if (empty($sent["ok"])) apiOut(["ok" => false, "error" => "پیام ارسال نشد — اول ربات رو استارت کن."]);
        apiOut(["ok" => true]);

    case "self_backup_save":
        // Edit 38 — full backup, main owner only: generate a FRESH
        // complete backup on demand (never a stale file) and send it
        // to the main owner via the main bot. The file holds sessions
        // + tokens, so it is built in a temp file, sent once and
        // deleted — never stored, never logged.
        if (!$isMain) apiOut(["ok" => false, "error" => "فقط مالک اصلی."], 403);
        $backup = selfBackupExport();
        $tmp = tempnam(sys_get_temp_dir(), "teror_backup_");
        file_put_contents($tmp, json_encode($backup, JSON_UNESCAPED_UNICODE));
        $fname = "backup-" . date("Ymd-His") . ".json";
        $caption = "بکاپ کامل — " . date("Y/m/d H:i");
        $sent = botSendDocument($uid, $tmp, $fname, $caption, "application/json");
        @unlink($tmp);
        if (empty($sent["ok"])) apiOut(["ok" => false, "error" => "ارسال بکاپ ناموفق بود — دوباره تلاش کن."]);
        apiOut(["ok" => true, "tables" => count($backup["tables"]), "user_dbs" => count($backup["user_dbs"])]);

    case "self_backup_import_start":
        // Edit 38 — full-backup import, main owner only: mark the
        // owner as "about to send a backup" (pending_imports kind
        // 'backup', same pattern as the text-file import) and ask
        // for the .json file in the bot's private chat, with a red
        // Cancel button under it (callback_data "backup_cancel").
        // The document itself is handled in index.php, which spawns
        // the detached import_job.php — the webhook never imports.
        if (!$isMain) apiOut(["ok" => false, "error" => "فقط مالک اصلی."], 403);
        if (!selfBackupImportStart($uid)) apiOut(["ok" => false, "error" => "ذخیره نشد."]);
        $sent = bot("sendMessage", [
            "chat_id" => $uid,
            "text" => "📥 فایل بکاپ کامل (.json) رو بفرست.",
            "reply_markup" => json_encode(["inline_keyboard" => [[["text" => "کنسل", "callback_data" => "backup_cancel", "style" => "danger"]]]]),
        ]);
        if (empty($sent["ok"])) apiOut(["ok" => false, "error" => "پیام ارسال نشد — اول ربات رو استارت کن."]);
        apiOut(["ok" => true]);

    default:
        apiOut(["ok" => false, "error" => "اکشن نامعتبر."], 400);
}
