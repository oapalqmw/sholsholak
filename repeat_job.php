<?php
/*
====================
TEROR REPEAT JOB (mini app + dot-command)
====================

Detached worker spawned by miniapp/api.php action "repeat" and by
the .تکرار / .تکرار دشمن dot-commands (Edit 17 — the commands no
longer loop inside the webhook, so the webhook stays free to
answer the red Cancel button while the job sends).

Same behaviour as the .تکرار dot-command: tags a user N times
with the saved TEXTS, rotating the ACTIVE attackers for that
chat + commander in 5-message turns (1s between turns),
honouring .stop / Cancel via the operation lock.

Usage:
  php repeat_job.php <chat_id> <user_id> <username> <first_name> <count> [reply_to] [commander_id] [random] [op_msg_id] [owner_msg_id]
  op_msg_id / owner_msg_id: the commander's and the main owner's
  "operation started" notice ids — the job edits BOTH with the
  result when it ends (and the edit drops the Cancel button).
  reply_to:    message id to reply to (0 = none).
  commander_id: who started it — their muted bots never send.
  random:      1 = pick a random saved text per message (.تکرار دشمن
               behaviour), 0 = cycle the texts in order (.تکرار).
*/

if ($argc < 6) {
    fwrite(STDERR, "usage: repeat_job.php <chat_id> <user_id> <username> <first_name> <count> [reply_to] [commander_id] [random]\n");
    exit(1);
}

require_once __DIR__ . "/config.php";
require_once __DIR__ . "/database.php";
require_once __DIR__ . "/security.php";
require_once __DIR__ . "/functions.php";

$chatId = (int)$argv[1];
$userId = (int)$argv[2];
$username = trim($argv[3]);
$firstName = trim($argv[4]) !== "" ? trim($argv[4]) : "Unknown";
$count = min(max((int)$argv[5], 5), 1000);
$replyTo = isset($argv[6]) && (int)$argv[6] > 0 ? (int)$argv[6] : null;
$commanderId = isset($argv[7]) ? (int)$argv[7] : 0;
$random = isset($argv[8]) && (int)$argv[8] === 1;
$opMsgId = isset($argv[9]) ? (int)$argv[9] : 0;
$ownerMsgId = isset($argv[10]) ? (int)$argv[10] : 0;

$texts = getEnemyTexts();
if (!$texts) {
    exit(0);
}

// Edit 13: real text_mention entities (see buildMentions). A
// username-only target (user_id 0) is mentioned as "@username"
// text, which Telegram links on its own.
$built = buildMentions([[
    "user_id" => $userId,
    "username" => $username,
    "first_name" => $firstName,
]]);
$mentionText = $built["text"];
$mentionEntities = $built["entities"];

$operationLock = acquireLongOperationLock($chatId);
if ($operationLock === false) {
    // Another long operation is running; the caller already told
    // the user the repeat started, so just skip quietly.
    exit(0);
}
clearLongOperationStop($chatId);

// Rotation across the ACTIVE attackers for this chat + commander
// (Edit 17: muted bots never send), exactly like .spam / .تکرار:
// 5-message turns, cycling senders in order, 1s between turns.
$senders = getActiveSenders($chatId, $commanderId > 0 ? $commanderId : null);
if (!$senders) {
    releaseLongOperationLock($operationLock);
    exit(0);
}

$remaining = $count;
$turn = 0;
$textIndex = 0;
$textCount = count($texts);

while ($remaining > 0) {

    if (isLongOperationStopRequested($chatId)) {
        break;
    }

    $chunk = min(5, $remaining);
    $senderIndex = $turn % count($senders);
    $sender = $senders[$senderIndex];

    if ($turn > 0) {
        sleep(1);
        if (isLongOperationStopRequested($chatId)) {
            break;
        }
    }

    for ($i = 0; $i < $chunk; $i++) {

        if (isLongOperationStopRequested($chatId)) {
            break 2;
        }

        $row = $random ? $texts[array_rand($texts)] : $texts[$textIndex % $textCount];
        if (!$random) {
            $textIndex++;
        }

        $msgText = $row["text"] . ($mentionText !== "" ? "\n" . $mentionText : "");
        $msgEntities = [];
        if (!empty($mentionEntities)) {
            $e = $mentionEntities[0];
            $e["offset"] = utf16Len($row["text"] . "\n");
            $msgEntities = [$e];
        }

        $sendRes = sendTaggedMessage($sender, $chatId, $msgText, $msgEntities, $replyTo);
        // Edit 56 — چت ناشناس history: record the main bot's
        // own sends (they never return via the webhook).
        if ($sender === null && !empty($sendRes["ok"])) {
            anonCaptureBotMessage($chatId,
                (int)($sendRes["result"]["message_id"] ?? 0), $msgText);
        }
    }

    $remaining -= $chunk;
    $turn++;
}

releaseLongOperationLock($operationLock);

// Edit 18: when the repeat ends, the very "started" notice is
// edited into the result — no second message, and the edit drops
// the Cancel button. (Without an op message id there is no
// notice to edit, so — as before — nothing is sent.)
if ($commanderId > 0 && ($opMsgId > 0 || $ownerMsgId > 0)) {
    $sent = $count - $remaining;
    $kind = $random ? "تکرار دشمن" : "تکرار";
    if (isLongOperationStopRequested($chatId)) {
        $doneText = "⛔ عملیات لغو شد — {$kind}: {$sent} از {$count} بار برای {$mentionText}";
    } else {
        $doneText = "✅ {$kind} تمام شد: {$sent} از {$count} بار برای {$mentionText}";
    }
    // Edit 19: edit BOTH "started" notices (commander + main
    // owner) — the edit drops the Cancel button on each.
    editOpNotices($commanderId, $opMsgId, $ownerMsgId, $doneText);
}
