<?php
// Profile-photo proxy for the mini app (Edit 10/11).
//
// The frontend shows each relay bot's and each registered person's
// name + profile photo next to their delete/enable buttons. A photo
// URL from getFile contains the bot token, so it must NEVER be sent
// to the client — this endpoint downloads the bytes server-side
// (with the MAIN bot token, which may fetch any user's profile
// photos) and streams them out.
//
// GET ?bot=<bot_id> (a relay bot) or ?user=<user_id> (a person).
// A user photo is served only for people the bot knows: DB owners,
// DB admins, enemies or spam targets — never for an arbitrary id.
// Anything else (unknown id, or no photo) -> 404; the frontend falls
// back to an initial-letter avatar.

require_once __DIR__ . "/../config.php";
require_once __DIR__ . "/../database.php";
require_once __DIR__ . "/../security.php";
require_once __DIR__ . "/../functions.php";

$targetId = (int)($_GET["bot"] ?? $_GET["user"] ?? 0);
$isBot = isset($_GET["bot"]);
if ($targetId <= 0) {
    http_response_code(404);
    exit;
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
    // Only people registered in the bot's own tables.
    global $db;
    foreach (["owners", "admins", "enemies", "spam_targets"] as $table) {
        $stmt = $db->prepare("SELECT 1 FROM $table WHERE user_id = ? LIMIT 1");
        $stmt->execute([$targetId]);
        if ($stmt->fetchColumn()) {
            $allowed = true;
            break;
        }
    }
}
if (!$allowed) {
    http_response_code(404);
    exit;
}

$photos = bot("getUserProfilePhotos", ["user_id" => $targetId, "limit" => 1]);
$fileId = $photos["result"]["photos"][0][0]["file_id"] ?? null;
if (!$fileId) {
    http_response_code(404);
    exit;
}

$file = bot("getFile", ["file_id" => $fileId]);
$path = $file["result"]["file_path"] ?? null;
if (!$path) {
    http_response_code(404);
    exit;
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
    http_response_code(404);
    exit;
}

header("Content-Type: " . $contentType);
header("Cache-Control: public, max-age=86400");
header("Content-Length: " . strlen($data));
echo $data;
