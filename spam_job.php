<?php
/*
====================
TEROR SPAM JOB (mini app)
====================

Detached worker spawned by miniapp/api.php action "spam".
Sends N messages to a chat (optionally as replies to one message),
rotating main + relay bots in 5-message turns, honouring .stop
via the operation lock — exactly like .spam / repeat_job.php.

Usage:
  php spam_job.php <chat_id> <message_id|0> <count> <text_b64>
  text_b64: "" = cycle the saved TEXTS; otherwise this one text.
*/

if ($argc < 5) {
    fwrite(STDERR, "usage: spam_job.php <chat_id> <message_id> <count> <text_b64>\n");
    exit(1);
}

require_once __DIR__ . "/config.php";
require_once __DIR__ . "/database.php";
require_once __DIR__ . "/security.php";
require_once __DIR__ . "/functions.php";

$chatId = (int)$argv[1];
$replyTo = (int)$argv[2] > 0 ? (int)$argv[2] : null;
$count = min(max((int)$argv[3], 5), 1000);
$text = base64_decode($argv[4], true);
if ($text === false) {
    $text = "";
}
$text = trim($text);

if ($text !== "") {
    $texts = [["text" => $text]];
} else {
    $texts = getEnemyTexts();
}
if (!$texts) {
    exit(0);
}

$operationLock = acquireLongOperationLock();
if ($operationLock === false) {
    // Another long operation is running; the mini app already told
    // the user the spam started, so just skip quietly.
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

        sendTaggedMessage($sender, $chatId, $row["text"], [], $replyTo);
    }

    $remaining -= $chunk;
    $turn++;
}

releaseLongOperationLock($operationLock);
