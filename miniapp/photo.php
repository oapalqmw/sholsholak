<?php
// Profile-photo proxy for the mini app (Edit 10/11/17).
//
// The frontend shows each relay bot's and each registered person's
// name + profile photo next to their delete/enable buttons, and the
// Groups section shows each group's photo. A photo URL from
// getFile contains the bot token, so it must NEVER be sent to the
// client — this endpoint downloads the bytes server-side (with the
// MAIN bot token) and streams them out.
//
// GET ?bot=<bot_id> (a relay bot), ?user=<user_id> (a person) or
// ?chat=<chat_id> (a group the bot knows).
//
// A user photo is served for anyone the bot knows: the main owner,
// the hardcoded static admins, anyone in known_users, or anyone
// in the DB owners/admins/enemies/spam_targets tables — never for
// an arbitrary id. (Edit 17 fix: the old code only checked the DB
// tables, so the main owner and the hardcoded admins — who are
// NOT in the DB — always got a 404 and showed a letter avatar.)
// Anything else (unknown id, or no photo) -> 404; the frontend
// falls back to an initial-letter avatar.
//
// If getUserProfilePhotos finds no photo (e.g. the user's photo
// privacy hides it from the bot), getChat is tried as a fallback —
// for users the bot has chatted with it returns their photo too.

require_once __DIR__ . "/../config.php";
require_once __DIR__ . "/../database.php";
require_once __DIR__ . "/../security.php";
require_once __DIR__ . "/../functions.php";

function photoFail()
{
    http_response_code(404);
    exit;
}

function photoServeFileId($fileId)
{
    $file = bot("getFile", ["file_id" => $fileId]);
    $path = $file["result"]["file_path"] ?? null;
    if (!$path) {
        photoFail();
    }
    $url = "https://api.telegram.org/file/bot" . TOKEN . "/" . $path;
    $ch = curl_init($url);
    curl_setopt($ch, CURLOPT_RETURNTRANSFER, true);
    curl_setopt($ch, CURLOPT_TIMEOUT, 15);
    $data = curl_exec($ch);
    $code = (int)curl_getinfo($ch, CURLINFO_HTTP_CODE);
    $contentType = curl_getinfo($ch, CURLINFO_CONTENT_TYPE) ?: "image/jpeg";
    curl_close($ch);
    if ($data === false || $code !== 200 || $data === "") {
        photoFail();
    }
    header("Content-Type: " . $contentType);
    header("Cache-Control: public, max-age=86400");
    header("Content-Length: " . strlen($data));
    echo $data;
    exit;
}

if (isset($_GET["chat"])) {
    // Group photo: only for groups the bot knows (known_chats).
    $chatId = (int)$_GET["chat"];
    if ($chatId === 0) {
        photoFail();
    }
    global $db;
    try {
        $stmt = $db->prepare("SELECT 1 FROM known_chats WHERE chat_id = ? LIMIT 1");
        $stmt->execute([$chatId]);
        if (!$stmt->fetchColumn()) {
            photoFail();
        }
    } catch (Exception $e) {
        photoFail();
    }
    $chat = bot("getChat", ["chat_id" => $chatId]);
    $photo = $chat["result"]["photo"] ?? null;
    $fileId = $photo["big_file_id"] ?? $photo["small_file_id"] ?? null;
    if (!$fileId) {
        photoFail();
    }
    photoServeFileId($fileId);
}

$targetId = (int)($_GET["bot"] ?? $_GET["user"] ?? 0);
$isBot = isset($_GET["bot"]);
if ($targetId <= 0) {
    photoFail();
}

$allowed = false;
if ($isBot) {
    $allowed = ($targetId === (int)BOT_ID);
    if (!$allowed) {
        foreach (getBotTokens() as $tk) {
            if ((int)($tk["bot_id"] ?? 0) === $targetId) {
                $allowed = true;
                break;
            }
        }
        if (!$allowed) {
            foreach (getAllBotTokens() as $tk) {
                if ((int)($tk["bot_id"] ?? 0) === $targetId) {
                    $allowed = true;
                    break;
                }
            }
        }
    }
} else {
    // The main owner and the hardcoded static admins are not in
    // the DB tables — allow them explicitly, plus anyone the bot
    // has ever met (known_users), plus the DB tables.
    if ($targetId === (int)OWNER_ID || in_array($targetId, getStaticAdminIds(), true)) {
        $allowed = true;
    } else {
        global $db;
        try {
            $stmt = $db->prepare("SELECT 1 FROM known_users WHERE user_id = ? LIMIT 1");
            $stmt->execute([$targetId]);
            if ($stmt->fetchColumn()) {
                $allowed = true;
            }
        } catch (Exception $e) {
        }
        if (!$allowed) {
            // Edit 35 — subscribers (selfbot_accounts) are known to
            // the bot too, so the mini app can show their profile
            // photos; they are not necessarily in known_users.
            foreach (["owners", "admins", "enemies", "spam_targets", "selfbot_accounts"] as $table) {
                $stmt = $db->prepare("SELECT 1 FROM $table WHERE user_id = ? LIMIT 1");
                $stmt->execute([$targetId]);
                if ($stmt->fetchColumn()) {
                    $allowed = true;
                    break;
                }
            }
        }
    }
}
if (!$allowed) {
    photoFail();
}

// Primary source: the user's (or bot's) profile photos.
// Take the LARGEST size (last in the array — up to 640px), not
// the smallest: the 160px one upscaled into the 96px profile
// modal looked soft.
$photos = bot("getUserProfilePhotos", ["user_id" => $targetId, "limit" => 1]);
$sizes = $photos["result"]["photos"][0] ?? [];
$fileId = $sizes ? ($sizes[count($sizes) - 1]["file_id"] ?? null) : null;
if ($fileId) {
    photoServeFileId($fileId);
}

// Fallback: getChat returns the current photo for users/bots the
// main bot has chatted with — covers people whose profile-photo
// privacy hides the photo from getUserProfilePhotos.
$chat = bot("getChat", ["chat_id" => $targetId]);
$photo = $chat["result"]["photo"] ?? null;
$fileId = $photo["big_file_id"] ?? $photo["small_file_id"] ?? null;
if (!$fileId) {
    photoFail();
}
photoServeFileId($fileId);
