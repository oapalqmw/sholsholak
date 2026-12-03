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
  add_owner -> main owner only
  add_admin -> owner (main + DB owners)
  add_enemy / add_text / lists -> admin and up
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

    ksort($data);
    $pairs = [];
    foreach ($data as $k => $v) {
        $pairs[] = $k . "=" . $v;
    }
    $checkString = implode("\n", $pairs);

    $secret = hash_hmac("sha256", "WebAppData", TOKEN, true);
    $calc = hash_hmac("sha256", $checkString, $secret);

    if (!hash_equals($calc, $hash)) {
        return false;
    }

    $user = json_decode($data["user"] ?? "", true);
    if (!is_array($user) || empty($user["id"])) {
        return false;
    }

    return $user;
}

function resolveTarget($target)
{
    $target = trim((string)$target);
    if ($target === "") {
        return false;
    }

    if (str_starts_with($target, "@")) {
        // keep as-is
    } elseif (is_numeric($target)) {
        // keep as-is
    } else {
        $target = "@" . $target;
    }

    $user = getTelegramUser($target);
    return $user ?: false;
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

    case "add_owner":
        if (!$isMain) {
            apiOut(["ok" => false, "error" => "فقط اونر اصلی می‌تونه مالک تنظیم کنه."], 403);
        }
        $target = resolveTarget($input["target"] ?? "");
        if (!$target) {
            apiOut(["ok" => false, "error" => "کاربر پیدا نشد — یوزرنیم یا آیدی رو بررسی کن."], 404);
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
        $target = resolveTarget($input["target"] ?? "");
        if (!$target) {
            apiOut(["ok" => false, "error" => "کاربر پیدا نشد — یوزرنیم یا آیدی رو بررسی کن."], 404);
        }
        if ((int)$target["id"] === (int)OWNER_ID) {
            apiOut(["ok" => false, "error" => "این شخص خودش اونره."]);
        }
        if (adminExists((int)$target["id"])) {
            apiOut(["ok" => false, "error" => "این شخص قبلاً مدیره."]);
        }
        addAdmin((int)$target["id"], $target["username"] ?? "", $target["first_name"] ?? "Unknown", $uid);
        apiOut(["ok" => true, "message" => "مدیر ثبت شد: " . ($target["first_name"] ?? "")]);

    case "add_enemy":
        if (!$isAdm) {
            apiOut(["ok" => false, "error" => "فقط ادمین می‌تونه دشمن تنظیم کنه."], 403);
        }
        $target = resolveTarget($input["target"] ?? "");
        if (!$target) {
            apiOut(["ok" => false, "error" => "کاربر پیدا نشد — یوزرنیم یا آیدی رو بررسی کن."], 404);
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

    case "lists":
        if (!$isAdm) {
            apiOut(["ok" => false, "error" => "دسترسی نداری."], 403);
        }
        $owners = [];
        foreach (getAllOwners() as $o) {
            $owners[] = ["user_id" => (int)$o["user_id"], "username" => $o["username"] ?? "", "first_name" => $o["first_name"] ?? ""];
        }
        $admins = [];
        foreach (getAdmins() as $a) {
            $admins[] = ["user_id" => (int)$a["user_id"], "username" => $a["username"] ?? "", "first_name" => $a["first_name"] ?? ""];
        }
        $enemies = [];
        foreach (getEnemies() as $e) {
            $enemies[] = ["user_id" => (int)$e["user_id"], "username" => $e["username"] ?? "", "first_name" => $e["first_name"] ?? ""];
        }
        $texts = [];
        foreach (getEnemyTexts() as $t) {
            $texts[] = ["id" => (int)$t["id"], "text" => strip_tags($t["text"] ?? "")];
        }
        apiOut(["ok" => true, "lists" => ["owners" => $owners, "admins" => $admins, "enemies" => $enemies, "texts" => $texts]]);

    default:
        apiOut(["ok" => false, "error" => "اکشن نامعتبر."], 400);
}
