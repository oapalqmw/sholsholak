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

require_once __DIR__ . "/../config.php";
require_once __DIR__ . "/../database.php";
require_once __DIR__ . "/../security.php";
require_once __DIR__ . "/../functions.php";

function apiOut($data, $code = 200)
{
    http_response_code($code);
    echo json_encode($data, JSON_UNESCAPED_UNICODE);
    exit;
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
$initData = $input["initData"] ?? "";

$user = validateInitData($initData);
if ($user === false) {
    apiOut(["ok" => false, "error" => "احراز هویت ناموفق — مینی اپ رو از داخل تلگرام باز کن."], 401);
}

$uid = (int)$user["id"];
// Edit 13: a pending-by-username admin/owner/enemy opening the
// mini app is migrated to the real table right here, so their
// role in THIS request is already the real one. The user is also
// remembered in known_users for future @username resolution.
rememberUser($user);
migratePendingUser($user);
$isMain = isMainOwner($uid);
$isOwn = isOwner($uid);
$isAdm = isAdmin($uid);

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
        ]);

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
        $added = addBotToken($token, (int)$me["id"], $me["username"] ?? "", $uid);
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
        // Detached job: same 5-message rotation as .تکرار, does not
        // block the API response.
        $job = __DIR__ . "/../repeat_job.php";
        $cmd = "nohup php " . escapeshellarg($job)
            . " " . escapeshellarg((string)$chatId)
            . " " . escapeshellarg((string)$target["id"])
            . " " . escapeshellarg($target["username"] ?? "")
            . " " . escapeshellarg($target["first_name"] ?? "Unknown")
            . " " . escapeshellarg((string)$count)
            . " > /dev/null 2>&1 &";
        shell_exec($cmd);
        $msg = "تکرار شروع شد: " . $count . " بار برای " . ($target["kind"] === "username" ? "@" . $target["username"] : ($target["first_name"] ?? ""));
        if ($groupRaw !== "") {
            $msg .= " (گروه: " . $chatId . ")";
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
            $tokens[] = ["id" => (int)$tk["id"], "bot_id" => (int)($tk["bot_id"] ?? 0), "username" => $tk["bot_username"] ?? "", "label" => maskToken($tk["token"] ?? ""), "enabled" => (int)($tk["enabled"] ?? 1) === 1];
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

    default:
        apiOut(["ok" => false, "error" => "اکشن نامعتبر."], 400);
}
