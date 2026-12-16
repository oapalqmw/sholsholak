<?php
/*
====================
TEROR SPAM JOB (mini app + dot-command)
====================

Detached worker spawned by miniapp/api.php action "spam" and by
the .spam / .اسپم dot-command (Edit 17 — the command no longer
loops inside the webhook, so the webhook stays free to answer
the red Cancel button while the job sends).

Sends N messages to a chat (optionally as replies to one message),
rotating the ACTIVE attackers for that chat + commander in
5-message turns, honouring .stop / Cancel via the operation lock.

Modes (same as .spam):
  text      — text_b64 is the message (plain or HTML when use_html=1);
              empty text_b64 = cycle the saved TEXTS.
  sticker   — extra_b64 is the saved sticker file_id.
  gif       — extra_b64 is the saved gif file_id.
  savedtext — extra_b64 is the saved enemy text.

Usage:
  php spam_job.php <chat_id> <reply_to|0> <count> <text_b64> <mode> <extra_b64> <commander_id> <use_html> [op_msg_id] [owner_msg_id]
  op_msg_id: the commander's "operation started" notice id, and
  owner_msg_id: the main owner's copy (0 when the commander IS
  the main owner) — the job edits BOTH with the result when it
  ends (and the edit drops the Cancel button), instead of
  sending a second message.
*/

if ($argc < 9) {
    fwrite(STDERR, "usage: spam_job.php <chat_id> <reply_to> <count> <text_b64> <mode> <extra_b64> <commander_id> <use_html>\n");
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
$mode = in_array($argv[5], ["text", "sticker", "gif", "savedtext"], true) ? $argv[5] : "text";
$extra = base64_decode($argv[6], true);
if ($extra === false) {
    $extra = "";
}
$commanderId = (int)$argv[7];
$useHtml = (int)$argv[8] === 1;
$opMsgId = isset($argv[9]) ? (int)$argv[9] : 0;
$ownerMsgId = isset($argv[10]) ? (int)$argv[10] : 0;

// The single text for text/savedtext mode, or the saved-texts
// cycle when no text was given (mini app spam with an empty field).
$texts = null;
if ($mode === "savedtext") {
    $texts = [["text" => trim($extra)]];
} elseif ($mode === "text") {
    if ($text !== "") {
        $texts = [["text" => $text]];
    } else {
        $texts = getEnemyTexts();
    }
}
if ($mode === "text" && !$texts) {
    exit(0);
}

$operationLock = acquireLongOperationLock($chatId);
if ($operationLock === false) {
    // Another long operation is running; the caller already told
    // the user the spam started, so just skip quietly.
    exit(0);
}
clearLongOperationStop($chatId);

// Rotation across the ACTIVE attackers for this chat + commander
// (Edit 17: muted bots never send), exactly like .spam:
// 5-message turns, cycling senders in order, 1s between turns.
$senders = getActiveSenders($chatId, $commanderId > 0 ? $commanderId : null);
if (!$senders) {
    releaseLongOperationLock($operationLock);
    exit(0);
}

$senderNames = ["🤖 اصلی"];
foreach (array_slice($senders, 1) as $relayToken) {
    $senderNames[] = !empty($relayToken["bot_username"])
        ? "@" . $relayToken["bot_username"]
        : ("bot " . $relayToken["bot_id"]);
}
$sentPerSender = array_fill(0, count($senders), 0);
$sendErrors = array_fill(0, count($senders), "");

// Edit 55 — سرعت اتکر (تنظیمات پیشرفته, main owner): mode
// default = today's behaviour untouched (5-message turns, 1s
// between turns); fast = same turns, NO rest between turns;
// custom = msgs_per_attacker per turn, no rest. Missing table /
// row = default, so old installs see zero change.
$speedMode = "default";
$msgsPerAttacker = 5;
try {
    $pdoSpeed = $db;
    $pdoSpeed->exec("CREATE TABLE IF NOT EXISTS attacker_speed (id INTEGER PRIMARY KEY CHECK(id=1), mode TEXT DEFAULT 'default', msgs INTEGER DEFAULT 5)");
    $rowSpeed = $pdoSpeed->query("SELECT mode, msgs FROM attacker_speed WHERE id = 1")->fetch(PDO::FETCH_ASSOC);
    if ($rowSpeed) {
        if (in_array($rowSpeed["mode"], ["default", "fast", "custom"], true)) {
            $speedMode = $rowSpeed["mode"];
        }
        $msgsPerAttacker = min(max((int)$rowSpeed["msgs"], 1), 1000);
    }
} catch (Exception $e) {
    $speedMode = "default";
    $msgsPerAttacker = 5;
}
$turnChunk = ($speedMode === "custom") ? $msgsPerAttacker : 5;
$turnRest = ($speedMode === "default") ? 1 : 0;

$remaining = $count;
$turn = 0;
$textIndex = 0;
$textCount = ($mode === "text" && $texts) ? count($texts) : 1;

while ($remaining > 0) {

    if (isLongOperationStopRequested($chatId)) {
        break;
    }

    $chunk = min($turnChunk, $remaining);
    $senderIndex = $turn % count($senders);
    $sender = $senders[$senderIndex];

    if ($turn > 0 && $turnRest > 0) {
        sleep($turnRest);
        if (isLongOperationStopRequested($chatId)) {
            break;
        }
    }

    for ($i = 0; $i < $chunk; $i++) {

        if (isLongOperationStopRequested($chatId)) {
            break 2;
        }

        if ($mode === "sticker") {
            $sendMethod = "sendSticker";
            $data = ["chat_id" => $chatId, "sticker" => $extra, "reply_to_message_id" => $replyTo];
        } elseif ($mode === "gif") {
            $sendMethod = "sendAnimation";
            $data = ["chat_id" => $chatId, "animation" => $extra, "reply_to_message_id" => $replyTo];
        } else {
            $sendMethod = "sendMessage";
            $row = $texts[$textIndex % $textCount];
            $textIndex++;
            $data = ["chat_id" => $chatId, "text" => $row["text"]];
            if ($useHtml) {
                $data["parse_mode"] = "HTML";
                $data["disable_web_page_preview"] = true;
            }
            if ($replyTo !== null) {
                $data["reply_to_message_id"] = $replyTo;
            }
        }

        // One retry on Telegram flood control (429): wait out the
        // retry_after Telegram asks for, then resend the same message.
        $sendResult = null;
        for ($attempt = 0; $attempt < 2; $attempt++) {
            $sendResult = ($sender === null)
                ? bot($sendMethod, $data)
                : botWithToken($sender["token"], $sendMethod, $data);

            if (!empty($sendResult["ok"])) {
                break;
            }

            $wait = (int)($sendResult["parameters"]["retry_after"] ?? 0);
            if (($sendResult["error_code"] ?? 0) === 429 && $wait > 0 && $attempt === 0) {
                sleep(min($wait, 30));
                continue;
            }
            break;
        }

        if (!empty($sendResult["ok"])) {
            $sentPerSender[$senderIndex]++;
        } else {
            // Keep the last failure reason per sender so the PV
            // report can say WHY a relay bot sent nothing.
            $sendErrors[$senderIndex] = $sendResult["description"] ?? "خطای نامشخص";
        }
    }

    $remaining -= $chunk;
    $turn++;
}

releaseLongOperationLock($operationLock);

// The relay report goes to the command user's private chat,
// not to the group (same format as the old inline .spam).
if ($commanderId > 0) {
    $totalSent = array_sum($sentPerSender);
    $reportLines = [];
    foreach ($sentPerSender as $idx => $sent) {
        $line = $senderNames[$idx] . ": " . $sent;
        if (!empty($sendErrors[$idx])) {
            $err = $sendErrors[$idx];
            if (strpos($err, "not a member of the group") !== false) {
                $err .= " (ربات توی گروه نیست — اددش کن)";
            } elseif (strpos($err, "bot was kicked") !== false) {
                $err .= " (ربات از گروه بیرون انداخته شده)";
            } elseif (strpos($err, "chat not found") !== false) {
                $err .= " (گروه پیدا نشد)";
            } elseif (strpos($err, "Unauthorized") !== false) {
                $err .= " (توکن سوخته — دوباره ست کن)";
            }
            $line .= " — ⚠️ " . $err;
        }
        $reportLines[] = $line;
    }
    $modeLabel = "";
    if ($mode === "sticker") {
        $modeLabel = "\n🎭 استیکر";
    } elseif ($mode === "gif") {
        $modeLabel = "\n🎞️ گیف";
    } elseif ($mode === "savedtext") {
        $modeLabel = "\n📝 متن ذخیره‌شده";
    }
    $reportText = "📊 نتیجه اسپم (ارسال شده: {$totalSent} از {$count}):{$modeLabel}\n" . implode("\n", $reportLines);
    // Edit 18: when the spam ends WITHOUT Cancel, the very
    // "started" notice is edited into the result — no second
    // message, and the edit drops the Cancel button. When it was
    // cancelled, the notice (already edited to "لغو شد" by the
    // callback) is overwritten with the partial result.
    if (isLongOperationStopRequested($chatId)) {
        $reportText = "⛔ عملیات لغو شد.\n" . $reportText;
    }
    // Edit 19: the result edits BOTH "started" notices (the
    // commander's and the main owner's copy) — the edit drops
    // the Cancel button on each. With no notice at all, fall
    // back to sending the report as a message.
    if ($opMsgId > 0 || $ownerMsgId > 0) {
        editOpNotices($commanderId, $opMsgId, $ownerMsgId, $reportText);
    } else {
        bot("sendMessage", [
            "chat_id" => $commanderId,
            "text" => $reportText,
        ]);
    }
}
