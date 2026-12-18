<?php
/*
====================
TEROR REPEAT JOB (mini app + dot-command + چت ناشناس)
====================

Detached worker spawned by miniapp/api.php action "repeat",
the .تکرار / .تکرار دشمن dot-commands, and چت ناشناس
تکرار/دشمن/تکرار دشمن (Edit 57). Tags a user N times with
the saved TEXTS, split among ALL active attackers for that
chat + commander (near-equal quotas, Edit 57 — never just
main + attacker 1), honouring .stop / Cancel (PV button and
the چت ناشناس لغو عملیات button share the stop flag).

Usage:
  php repeat_job.php <chat_id> <user_id> <username> <first_name> <count> [reply_to] [commander_id] [random] [op_msg_id] [owner_msg_id]
  random: 1 = random saved text (.تکرار دشمن / دشمن),
          0 = cycle in order (.تکرار).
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

$built = buildMentions([[
    "user_id" => $userId,
    "username" => $username,
    "first_name" => $firstName,
]]);
$mentionText = $built["text"];
$mentionEntities = $built["entities"];

$operationLock = acquireLongOperationLock($chatId);
if ($operationLock === false) {
    exit(0);
}
clearLongOperationStop($chatId);

// Edit 57: ALL active attackers, near-equal quotas; a relay
// definitely not in the group is excluded up front and its
// share redistributed (named in the report).
$senders = getActiveSenders($chatId, $commanderId > 0 ? $commanderId : null);
list($senders, $excludedLines) = filterSendersInChat($senders, $chatId);
if (!$senders) {
    releaseLongOperationLock($operationLock);
    exit(0);
}
$quotas = attackerQuotaPlan($count, count($senders));
$quotaLeft = $quotas;
$sentPerSender = array_fill(0, count($senders), 0);
$sendErrors = array_fill(0, count($senders), "");
$turnSettings = attackerTurnSettings();
$turnChunk = $turnSettings["chunk"];
$turnRest = $turnSettings["rest"];

$remaining = $count;
$turn = 0;
$textIndex = 0;
$textCount = count($texts);
$cancelled = false;

while ($remaining > 0 && !$cancelled) {
    foreach ($senders as $senderIndex => $sender) {
        if ($remaining <= 0) break;
        if (($quotaLeft[$senderIndex] ?? 0) <= 0) continue;
        if (isLongOperationStopRequested($chatId)) {
            $cancelled = true;
            break;
        }
        if ($turn > 0 && $turnRest > 0) {
            sleep($turnRest);
            if (isLongOperationStopRequested($chatId)) {
                $cancelled = true;
                break;
            }
        }
        $turn++;
        $chunk = min($turnChunk, $quotaLeft[$senderIndex], $remaining);
        for ($i = 0; $i < $chunk; $i++) {
            if (isLongOperationStopRequested($chatId)) {
                $cancelled = true;
                break 2;
            }
            $row = $random ? $texts[array_rand($texts)]
                : $texts[$textIndex % $textCount];
            if (!$random) $textIndex++;
            $msgText = $row["text"]
                . ($mentionText !== "" ? "\n" . $mentionText : "");
            $msgEntities = [];
            if (!empty($mentionEntities)) {
                $e = $mentionEntities[0];
                $e["offset"] = utf16Len($row["text"] . "\n");
                $msgEntities = [$e];
            }
            // One 429 retry, same as spam_job.
            $sendRes = null;
            for ($attempt = 0; $attempt < 2; $attempt++) {
                $sendRes = sendTaggedMessage($sender, $chatId,
                    $msgText, $msgEntities, $replyTo);
                if (!empty($sendRes["ok"])) break;
                $wait = (int)($sendRes["parameters"]["retry_after"] ?? 0);
                if (($sendRes["error_code"] ?? 0) === 429
                    && $wait > 0 && $attempt === 0) {
                    sleep(min($wait, 30));
                    continue;
                }
                break;
            }
            $quotaLeft[$senderIndex]--;
            $remaining--;
            if (!empty($sendRes["ok"])) {
                $sentPerSender[$senderIndex]++;
                anonCaptureBotMessage($chatId,
                    (int)($sendRes["result"]["message_id"] ?? 0),
                    $msgText, "",
                    attackerSenderId($sender),
                    $sender === null ? "اتکر اصلی"
                        : attackerSenderLabel($sender));
            } else {
                $sendErrors[$senderIndex] =
                    $sendRes["description"] ?? "خطای نامشخص";
                // Edit 92: dead attacker quota redistributed to
                // the other attackers (see spam_job.php).
                $desc92 = strtolower((string)($sendRes["description"] ?? ""));
                if (strpos($desc92, "not a member") !== false
                    || strpos($desc92, "kicked") !== false
                    || strpos($desc92, "unauthorized") !== false
                    || strpos($desc92, "chat not found") !== false) {
                    $left92 = (int)$quotaLeft[$senderIndex] + 1;
                    $quotaLeft[$senderIndex] = 0;
                    $others92 = [];
                    foreach ($senders as $oi92 => $os92) {
                        if ($oi92 !== $senderIndex) $others92[] = $oi92;
                    }
                    if ($others92) {
                        $plan92 = attackerQuotaPlan($left92, count($others92));
                        foreach ($others92 as $k92 => $oi92) {
                            $quotaLeft[$oi92] += $plan92[$k92];
                            $quotas[$oi92] += $plan92[$k92];
                        }
                        $remaining++;
                    }
                    break;
                }
            }
        }
    }
}

releaseLongOperationLock($operationLock);

if ($commanderId > 0 && ($opMsgId > 0 || $ownerMsgId > 0)) {
    $sent = array_sum($sentPerSender);
    $kind = $random ? "تکرار دشمن" : "تکرار";
    if (isLongOperationStopRequested($chatId)) {
        $doneText = "⛔ عملیات لغو شد — {$kind}: {$sent} از {$count} بار برای {$mentionText}";
    } else {
        $doneText = "✅ {$kind} تمام شد: {$sent} از {$count} بار برای {$mentionText}";
    }
    // Honest per-attacker distribution (Edit 57).
    foreach ($sentPerSender as $idx => $sentN) {
        $line = "\n" . attackerSenderLabel($senders[$idx])
            . ": " . $sentN . " از " . $quotas[$idx];
        if (!empty($sendErrors[$idx])) {
            $line .= " — ⚠️ " . $sendErrors[$idx];
        }
        $doneText .= $line;
    }
    foreach ($excludedLines as $line) {
        $doneText .= "\n⚠️ " . $line;
    }
    editOpNotices($commanderId, $opMsgId, $ownerMsgId, $doneText);
}
