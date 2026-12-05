<?php

error_reporting(E_ALL);
ini_set('display_errors', 0);
ini_set('log_errors', 1);

require_once "config.php";
require_once "database.php";
require_once "security.php";
require_once "functions.php";

$update = json_decode(
    file_get_contents("php://input"),
    true
);

// Telegram may retry an update if the webhook response is delayed.
// Store update_id atomically so the same update is never executed twice.
if(is_array($update) && isset($update["update_id"])) {
    $stmt = $db->prepare("INSERT OR IGNORE INTO processed_updates(update_id, processed_at) VALUES(:id, :time)");
    $stmt->execute([
        ":id" => (int)$update["update_id"],
        ":time" => time()
    ]);

    if($stmt->rowCount() === 0) {
        http_response_code(200);
        echo "OK";
        exit;
    }

    // Cleanup only once per 500 update IDs; never scan the table on every webhook.
    $shouldCleanupUpdates = (((int)$update["update_id"] % 500) === 0);
} else {
    $shouldCleanupUpdates = false;
}

// Acknowledge Telegram before running potentially slow bot logic.
http_response_code(200);
header("Content-Type: text/plain; charset=utf-8");
echo "OK";
if(function_exists("fastcgi_finish_request")) {
    fastcgi_finish_request();
} else {
    if(function_exists("ob_get_level") && ob_get_level() > 0) {
        @ob_end_flush();
    }
    @flush();
}

if ($shouldCleanupUpdates) {
    $db->exec("DELETE FROM processed_updates WHERE processed_at < " . (time() - 604800));
}

// Edit 13 — remember everyone the bot meets (known_users) and
// migrate pending-by-username rows now that their real id is
// known. Runs BEFORE the fast-path gate and the permission gate,
// so a pending admin/owner/enemy is already a real one by the
// time any gate or handler checks them.
$updateFrom = null;
foreach (["message", "edited_message", "callback_query"] as $updKey) {
    if (is_array($update[$updKey] ?? null) && !empty($update[$updKey]["from"]["id"])) {
        $updateFrom = $update[$updKey]["from"];
        break;
    }
}
if ($updateFrom !== null) {
    rememberUser($updateFrom);
    migratePendingUser($updateFrom);
    // Also remember people the bot learns about second-hand:
    // the user being replied to, and new group members.
    if (is_array($update["message"]["reply_to_message"]["from"] ?? null)) {
        rememberUser($update["message"]["reply_to_message"]["from"]);
    }
    foreach ($update["message"]["new_chat_members"] ?? [] as $nm) {
        rememberUser($nm);
    }
}

// Edit 17 — remember every group the bot sees (known_chats), so
// the mini app can list the groups the attacker has joined.
foreach (["message", "edited_message", "callback_query"] as $updKey) {
    $updChat = $update[$updKey]["chat"] ?? $update[$updKey]["message"]["chat"] ?? null;
    if (is_array($updChat)) {
        recordKnownChat($updChat);
    }
}

// Edit 17 — text-file import: an admin who tapped "load text
// file" in the mini app is expected to send a .txt document in
// the bot's private chat. Each non-empty line becomes a text.
$docMsg = $update["message"] ?? null;
if (is_array($docMsg) && !empty($docMsg["document"]) && empty($docMsg["from"]["is_bot"])
    && (($docMsg["chat"]["type"] ?? "") === "private")) {
    $docUser = (int)($docMsg["from"]["id"] ?? 0);
    $pendingImport = false;
    try {
        $stmt = $db->prepare("SELECT 1 FROM pending_imports WHERE user_id = ? LIMIT 1");
        $stmt->execute([$docUser]);
        $pendingImport = (bool)$stmt->fetchColumn();
    } catch (Exception $e) {
    }
    if ($pendingImport && isAdmin($docUser)) {
        $fileId = $docMsg["document"]["file_id"] ?? "";
        $imported = 0;
        $importErr = "";
        if ($fileId !== "") {
            $file = bot("getFile", ["file_id" => $fileId]);
            $path = $file["result"]["file_path"] ?? "";
            if ($path !== "") {
                $ch = curl_init("https://api.telegram.org/file/bot" . TOKEN . "/" . $path);
                curl_setopt($ch, CURLOPT_RETURNTRANSFER, true);
                curl_setopt($ch, CURLOPT_TIMEOUT, 30);
                $data = curl_exec($ch);
                // A failed download (bad file_path / bad token) returns
                // Telegram's JSON error body — never import that as
                // text. Only a 200 body is the file.
                $dlCode = (int)curl_getinfo($ch, CURLINFO_HTTP_CODE);
                curl_close($ch);
                if ($data !== false && $data !== "" && $dlCode === 200) {
                    foreach (preg_split('/\r\n|\r|\n/', $data) as $line) {
                        $line = trim($line);
                        if ($line !== "") {
                            addEnemyText($line);
                            $imported++;
                        }
                    }
                } else {
                    $importErr = "فایل خوانده نشد.";
                }
            } else {
                $importErr = "فایل پیدا نشد.";
            }
        } else {
            $importErr = "فایل پیدا نشد.";
        }
        try {
            $stmt = $db->prepare("DELETE FROM pending_imports WHERE user_id = ?");
            $stmt->execute([$docUser]);
        } catch (Exception $e) {
        }
        if ($imported > 0) {
            bot("sendMessage", ["chat_id" => $docUser, "text" => "✅ {$imported} متن از فایل اضافه شد."]);
        } else {
            bot("sendMessage", ["chat_id" => $docUser, "text" => "❌ متنی از فایل اضافه نشد. " . $importErr]);
        }
    }
}

// Scheduled spam self-trigger: no external cron needed. Exits after one
// cheap SELECT unless the scheduler is enabled and its delay has passed.
runScheduledSpam();

// Code-only cron: make sure the background loop (cron_loop.php) is
// alive, so scheduled spam also fires on time when the group is
// quiet and no update arrives. Cheap no-op when it already runs.
ensureCronLoop();

// Speed fast-path: in big groups most messages are from users the bot
// does not care about. If the sender is not an owner/admin/enemy and
// the message is not a command, skip loading the (large) handler files
// entirely — they would all return without doing anything anyway.
$messageForGate = $update["message"] ?? null;
$skipHandlers = false;
if (is_array($messageForGate) && empty($messageForGate["from"]["is_bot"])) {
    $gateText = trim($messageForGate["text"] ?? "");
    $isCommand = $gateText !== "" && ($gateText[0] === "." || $gateText[0] === "/");
    if (!$isCommand) {
        $gateUserId = (int)($messageForGate["from"]["id"] ?? 0);
        if (!isAdmin($gateUserId)) {
            $stmt = $db->prepare("SELECT 1 FROM enemies WHERE user_id = ? AND enabled = 1 LIMIT 1");
            $stmt->execute([$gateUserId]);
            if (!$stmt->fetchColumn()) {
                $skipHandlers = true;
            }
        }
    }
}

if (!$skipHandlers) {
    // Per-admin command permissions (mini app toggles) — central gate.
    // The handler files also enforce it themselves (and the harness
    // tests them directly), but a `return` in one required file does
    // not stop the next one from loading, so the gate must live here
    // too: a denied command never reaches any handler.
    $permMsg = $update["message"] ?? null;
    if (is_array($permMsg) && empty($permMsg["from"]["is_bot"])) {
        $permText = trim($permMsg["text"] ?? "");
        $permUser = (int)($permMsg["from"]["id"] ?? 0);
        // Edit 18: the main attacker muted for this person answers
        // NONE of their messages — not even .panel or /start. (The
        // per-user mute used to only filter spam/repeat senders, so
        // a muted main bot still answered .panel.) Callbacks are
        // NOT gated here — Cancel must keep working.
        if ($permUser > 0 && isAdmin($permUser) && isBotMutedForUser($permUser, (int)BOT_ID)) {
            $skipHandlers = true;
        }
        if ($permText !== "" && $permText[0] === "." && isAdmin($permUser)) {
            if (!enforceCommandPermission($permText, $permUser, (int)($permMsg["chat"]["id"] ?? 0))) {
                $skipHandlers = true;
            }
        }
    }
}

if (!$skipHandlers) {
    require_once "commands.php";
    require_once "texts.php";
    require_once "reply.php";
    require_once "panel.php";
    require_once "callback.php";
}


?>