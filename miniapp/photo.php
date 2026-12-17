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

function photoServeFileId($fileId, $maxAge = 86400)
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
    header("Cache-Control: public, max-age=" . (int)$maxAge);
    header("Content-Length: " . strlen($data));
    echo $data;
    exit;
}

// Edit 61 — anon-chat media + saved-sticker thumbnails.
// ?anon_media=<chat_id>:<message_id> serves the captured
// photo/sticker thumb file_id (only while inside its
// few-hours TTL; expired -> 404, UI falls back to the label).
// ?anon_sticker=<row id> serves a saved sticker's thumb
// (or the static webp itself). file_ids/token never leave
// the server; only image bytes do, like every branch here.
if (isset($_GET["anon_media"]) || isset($_GET["anon_sticker"])) {
    global $db;
    ensureEdit56Tables();
    if (isset($_GET["anon_sticker"])) {
        $sid61 = (int)$_GET["anon_sticker"];
        if ($sid61 <= 0) photoFail();
        try {
            $stmt61 = $db->prepare("SELECT file_id, thumb_file_id, is_animated, is_video FROM anon_user_stickers WHERE id = ?");
            $stmt61->execute([$sid61]);
            $row61 = $stmt61->fetch(PDO::FETCH_ASSOC) ?: null;
        } catch (Exception $e) {
            $row61 = null;
        }
        if (!$row61) photoFail();
        $fid61 = (string)($row61["thumb_file_id"] ?? "");
        if ($fid61 === "" && empty($row61["is_animated"])
            && empty($row61["is_video"])) {
            $fid61 = (string)($row61["file_id"] ?? "");
        }
        if ($fid61 === "") photoFail();
        photoServeFileId($fid61, 3600);
    }
    $parts61 = explode(":", (string)$_GET["anon_media"], 2);
    $chat61 = (int)($parts61[0] ?? 0);
    $msg61 = (int)($parts61[1] ?? 0);
    if ($chat61 >= 0 || $msg61 <= 0) photoFail();
    anonMediaCleanup();
    try {
        $stmt61 = $db->prepare("SELECT media_kind, media_file_id, thumb_file_id, media_expires_at FROM anon_group_messages WHERE chat_id = ? AND message_id = ?");
        $stmt61->execute([$chat61, $msg61]);
        $row61 = $stmt61->fetch(PDO::FETCH_ASSOC) ?: null;
    } catch (Exception $e) {
        $row61 = null;
    }
    if (!$row61) photoFail();
    $kind61 = (string)($row61["media_kind"] ?? "");
    if (!in_array($kind61, ["photo", "sticker", "animation", "document"], true)) photoFail();
    $exp61 = (int)($row61["media_expires_at"] ?? 0);
    if ($exp61 > 0 && $exp61 < time()) photoFail();
    $fid61 = (string)($row61["thumb_file_id"] ?? "");
    if ($fid61 === "" && ($kind61 === "photo" || $kind61 === "sticker")) {
        $fid61 = (string)($row61["media_file_id"] ?? "");
    }
    if ($fid61 === "") photoFail();
    photoServeFileId($fid61, 3600);
}

// Edit 67 — self-account anon thumbs downloaded by that
// account's self process into anon_cache_<owner>/ next to
// the DB (its PVs/bots/groups are invisible to the main
// bot, so ?user=/?chat= cannot serve them). Only files
// inside that cache dir, ids strictly numeric.
if (isset($_GET["anon_self_photo"])
    || isset($_GET["anon_self_media"])) {
    $isMedia67 = isset($_GET["anon_self_media"]);
    $parts67 = explode(":", (string)($isMedia67
        ? $_GET["anon_self_media"]
        : $_GET["anon_self_photo"]));
    $owner67 = (int)($parts67[0] ?? 0);
    if ($owner67 <= 0 || count($parts67) !== ($isMedia67 ? 3 : 2)) {
        photoFail();
    }
    $dbDir67 = dirname(getenv("DB_PATH")
        ?: __DIR__ . "/../attack.db");
    $file67 = $dbDir67 . "/anon_cache_" . $owner67 . "/"
        . ($isMedia67
            ? "m_" . (int)$parts67[1] . "_" . (int)$parts67[2]
                . ".jpg"
            : "p_" . (int)$parts67[1] . ".jpg");
    if (!is_file($file67) || filesize($file67) <= 0) {
        photoFail();
    }
    $data67 = file_get_contents($file67);
    if ($data67 === false || $data67 === "") photoFail();
    $mime67 = "image/jpeg";
    if (substr($data67, 0, 4) === "RIFF") $mime67 = "image/webp";
    elseif (substr($data67, 0, 4) === "\x89PNG") {
        $mime67 = "image/png";
    }
    header("Content-Type: " . $mime67);
    header("Cache-Control: public, max-age=3600");
    header("Content-Length: " . strlen($data67));
    echo $data67;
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

// Edit 66: ?bot=main = the main (attacker) bot itself, so
// the client never needs its numeric id.
$targetId = (($_GET["bot"] ?? "") === "main")
    ? (int)BOT_ID
    : (int)($_GET["bot"] ?? $_GET["user"] ?? 0);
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
