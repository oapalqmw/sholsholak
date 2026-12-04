<?php
/*
====================
TEROR REPEAT JOB (mini app)
====================

Detached worker spawned by miniapp/api.php action "repeat".
Same behaviour as the .تکرار dot-command: tags a user N times
with the saved TEXTS, rotating main + relay bots in 5-message
turns (1s between turns), honouring .stop via the operation lock.

Usage:
  php repeat_job.php <chat_id> <user_id> <username> <first_name> <count>
*/

if ($argc < 6) {
    fwrite(STDERR, "usage: repeat_job.php <chat_id> <user_id> <username> <first_name> <count>\n");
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

$operationLock = acquireLongOperationLock();
if ($operationLock === false) {
    // Another long operation is running; the mini app already told
    // the user the repeat started, so just skip quietly.
    exit(0);
}
clearLongOperationStop();

// Rotation across main + relay bots, exactly like .spam / .تکرار:
// 5-message turns, cycling senders in order, 1s between turns.
$senders = [null];
foreach (getBotTokens() as $relayToken) {
    $senders[] = $relayToken;
}

$remaining = $count;
$turn = 0;
$textIndex = 0;
$textCount = count($texts);

while ($remaining > 0) {

    if (isLongOperationStopRequested()) {
        break;
    }

    $chunk = min(5, $remaining);
    $senderIndex = $turn % count($senders);
    $sender = $senders[$senderIndex];

    if ($turn > 0) {
        sleep(1);
        if (isLongOperationStopRequested()) {
            break;
        }
    }

    for ($i = 0; $i < $chunk; $i++) {

        if (isLongOperationStopRequested()) {
            break 2;
        }

        $row = $texts[$textIndex % $textCount];
        $textIndex++;

        $msgText = $row["text"] . ($mentionText !== "" ? "\n" . $mentionText : "");
        $msgEntities = [];
        if (!empty($mentionEntities)) {
            $e = $mentionEntities[0];
            $e["offset"] = utf16Len($row["text"] . "\n");
            $msgEntities = [$e];
        }

        sendTaggedMessage($sender, $chatId, $msgText, $msgEntities);
    }

    $remaining -= $chunk;
    $turn++;
}

releaseLongOperationLock($operationLock);
