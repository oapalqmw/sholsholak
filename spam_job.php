<?php
/*
====================
TEROR SPAM JOB (mini app + dot-command + چت ناشناس)
====================

Detached worker spawned by miniapp/api.php, the .spam /
.اسپم / .فور dot-commands and چت ناشناس. The webhook stays
free to answer Cancel (PV button or the mini app's لغو
عملیات) while the job sends; the job checks the per-chat
stop flag before every message.

Edit 57 distribution: the count is split into near-equal
quotas among ALL active attackers for the chat + commander
(main + every relay, muted bots excluded — Edit 17), then
sent in turns of turnChunk (5 default / سرعت اتکر). A relay
Telegram says is not in the group is dropped BEFORE the
split and its share redistributed; the report names it.
(The old sender-by-sender rotation meant count=10 only ever
reached main + attacker 1.)

Modes:
  text      — text_b64 is the message (plain or HTML when
              use_html=1); empty = cycle the saved TEXTS.
  sticker   — extra_b64 is the saved sticker file_id.
  gif       — extra_b64 is the saved gif file_id.
  savedtext — extra_b64 is the saved enemy text.
  for       — .فور / چت ناشناس فور: text_b64 is a JSON
              payload. kind="media" {media_kind, file_id,
              caption?, caption_entities?, mention_after?}
              is re-sent BY FILE_ID by every attacker (the
              main bot captured the file_id — relays do not
              need to see the source chat, only the target).
              kind="text" {text, entities?} likewise.
              kind="copy" {from_chat_id, message_id} is the
              honest fallback when no file_id could be
              captured (protected content / poll / ...):
              copyMessage with the MAIN bot only, and the
              report says exactly that.

Usage:
  php spam_job.php <chat_id> <reply_to|0> <count> <text_b64> <mode> <extra_b64> <commander_id> <use_html> [op_msg_id] [owner_msg_id]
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
$mode = in_array($argv[5], ["text", "sticker", "gif", "savedtext", "for"], true) ? $argv[5] : "text";
$extra = base64_decode($argv[6], true);
if ($extra === false) {
    $extra = "";
}
$forPayload = null;
if ($mode === "for") {
    $forPayload = json_decode($text, true);
    if (!is_array($forPayload)) {
        exit(0);
    }
    if ($replyTo === null
        && (int)($forPayload["reply_to_message_id"] ?? 0) > 0) {
        $replyTo = (int)$forPayload["reply_to_message_id"];
    }
}
$commanderId = (int)$argv[7];
$useHtml = (int)$argv[8] === 1;
$opMsgId = isset($argv[9]) ? (int)$argv[9] : 0;
$ownerMsgId = isset($argv[10]) ? (int)$argv[10] : 0;

$texts = null;
if ($mode === "savedtext") {
    $texts = [["text" => trim($extra)]];
} elseif ($mode === "text") {
    $texts = $text !== "" ? [["text" => $text]] : getEnemyTexts();
}
if ($mode === "text" && !$texts) {
    exit(0);
}

$operationLock = acquireLongOperationLock($chatId);
if ($operationLock === false) {
    exit(0);
}
clearLongOperationStop($chatId);

$senders = getActiveSenders($chatId, $commanderId > 0 ? $commanderId : null);
$excludedLines = [];
$distributionNote = "";
if ($mode === "for" && ($forPayload["kind"] ?? "copy") === "copy") {
    // No file_id: only the main bot can copyMessage from the
    // source chat. Say so in the report — never pretend the
    // relays took part.
    $senders = [null];
    $distributionNote = (string)($forPayload["distribution_note"]
        ?? "کپی فقط با ربات اصلی انجام شد (file_id مدیا در دسترس نبود)");
} else {
    list($senders, $excludedLines) = filterSendersInChat($senders, $chatId);
}
if (!$senders) {
    releaseLongOperationLock($operationLock);
    exit(0);
}

$senderNames = [];
foreach ($senders as $sender) {
    $senderNames[] = attackerSenderLabel($sender);
}
$quotas = attackerQuotaPlan($count, count($senders));
$quotaLeft = $quotas;
$sentPerSender = array_fill(0, count($senders), 0);
$sendErrors = array_fill(0, count($senders), "");

$turn = attackerTurnSettings();
$turnChunk = $turn["chunk"];
$turnRest = $turn["rest"];

$textIndex = 0;
$textCount = ($mode === "text" && $texts) ? count($texts) : 1;
$turnNo = 0;
$cancelled = false;

// Media kind -> Bot API send method + file_id field. Caption
// is allowed on all of these except sticker / video_note.
$mediaMethods = [
    "photo" => ["sendPhoto", "photo"],
    "video" => ["sendVideo", "video"],
    "animation" => ["sendAnimation", "animation"],
    "document" => ["sendDocument", "document"],
    "sticker" => ["sendSticker", "sticker"],
    "voice" => ["sendVoice", "voice"],
    "audio" => ["sendAudio", "audio"],
    "video_note" => ["sendVideoNote", "video_note"],
];

while (array_sum($quotaLeft) > 0 && !$cancelled) {
    foreach ($senders as $senderIndex => $sender) {
        if ($quotaLeft[$senderIndex] <= 0) continue;
        if (isLongOperationStopRequested($chatId)) {
            $cancelled = true;
            break;
        }
        if ($turnNo > 0 && $turnRest > 0) {
            sleep($turnRest);
            if (isLongOperationStopRequested($chatId)) {
                $cancelled = true;
                break;
            }
        }
        $turnNo++;
        $chunk = min($turnChunk, $quotaLeft[$senderIndex]);
        for ($i = 0; $i < $chunk; $i++) {
            if (isLongOperationStopRequested($chatId)) {
                $cancelled = true;
                break;
            }
            $quotaLeft[$senderIndex]--;

            if ($mode === "for") {
                $kind = (string)($forPayload["kind"] ?? "copy");
                if ($kind === "text") {
                    $sendMethod = "sendMessage";
                    $data = ["chat_id" => $chatId,
                        "text" => (string)($forPayload["text"] ?? "")];
                    if (!empty($forPayload["entities"])) {
                        $data["entities"] = json_encode(
                            $forPayload["entities"], JSON_UNESCAPED_UNICODE);
                    }
                } elseif ($kind === "media"
                    && isset($mediaMethods[$forPayload["media_kind"] ?? ""])) {
                    list($sendMethod, $field) =
                        $mediaMethods[$forPayload["media_kind"]];
                    $data = ["chat_id" => $chatId,
                        $field => (string)($forPayload["file_id"] ?? "")];
                    $captionKind = $forPayload["media_kind"];
                    if ($captionKind !== "sticker"
                        && $captionKind !== "video_note"
                        && array_key_exists("caption", $forPayload)
                        && (string)$forPayload["caption"] !== "") {
                        $data["caption"] = (string)$forPayload["caption"];
                        if (!empty($forPayload["caption_entities"])) {
                            $data["caption_entities"] = json_encode(
                                $forPayload["caption_entities"],
                                JSON_UNESCAPED_UNICODE);
                        }
                    }
                } else {
                    $sendMethod = "copyMessage";
                    $data = ["chat_id" => $chatId,
                        "from_chat_id" => (int)($forPayload["from_chat_id"] ?? $chatId),
                        "message_id" => (int)($forPayload["message_id"] ?? 0)];
                    if (array_key_exists("caption", $forPayload)
                        && $forPayload["caption"] !== null) {
                        $data["caption"] = (string)$forPayload["caption"];
                        if (!empty($forPayload["caption_entities"])) {
                            $data["caption_entities"] = json_encode(
                                $forPayload["caption_entities"],
                                JSON_UNESCAPED_UNICODE);
                        }
                    }
                }
                if ($replyTo !== null) {
                    $data["reply_to_message_id"] = $replyTo;
                    $data["allow_sending_without_reply"] = true;
                }
            } elseif ($mode === "sticker") {
                $sendMethod = "sendSticker";
                $data = ["chat_id" => $chatId, "sticker" => $extra,
                    "reply_to_message_id" => $replyTo];
            } elseif ($mode === "gif") {
                $sendMethod = "sendAnimation";
                $data = ["chat_id" => $chatId, "animation" => $extra,
                    "reply_to_message_id" => $replyTo];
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

            // One retry on Telegram flood control (429).
            $sendResult = null;
            for ($attempt = 0; $attempt < 2; $attempt++) {
                $sendResult = ($sender === null)
                    ? bot($sendMethod, $data)
                    : botWithToken($sender["token"], $sendMethod, $data);
                if (!empty($sendResult["ok"])) break;
                $wait = (int)($sendResult["parameters"]["retry_after"] ?? 0);
                if (($sendResult["error_code"] ?? 0) === 429
                    && $wait > 0 && $attempt === 0) {
                    sleep(min($wait, 30));
                    continue;
                }
                break;
            }

            if (!empty($sendResult["ok"])) {
                $sentPerSender[$senderIndex]++;
                // Record the send for چت ناشناس history (main
                // AND relays — relay webhook copies replace the
                // row when they arrive). copyMessage returns
                // only a message_id; media sends return the
                // full message, whose file_id we keep.
                $capText = "";
                $capKind = "";
                $capFileId = "";
                if ($mode === "for") {
                    $capText = (string)($forPayload["caption"]
                        ?? $forPayload["text"] ?? "");
                    $capKind = (string)($forPayload["media_kind"] ?? "");
                    $capFileId = (string)($forPayload["file_id"] ?? "");
                } elseif ($mode === "sticker") {
                    $capKind = "sticker";
                    $capFileId = (string)$extra;
                } elseif ($mode === "gif") {
                    $capKind = "animation";
                    $capFileId = (string)$extra;
                } else {
                    $capText = strip_tags((string)($data["text"] ?? ""));
                }
                anonCaptureBotMessage($chatId,
                    (int)($sendResult["result"]["message_id"] ?? 0),
                    $capText, $capKind,
                    attackerSenderId($sender),
                    $sender === null ? "اتکر اصلی"
                        : attackerSenderLabel($sender),
                    $capFileId);
                // .فور on a sticker + @user: stickers take no
                // caption, so the tag follows as its own
                // message — from the SAME attacker.
                if ($mode === "for"
                    && !empty($forPayload["mention_after"])) {
                    $mData = ["chat_id" => $chatId,
                        "text" => (string)$forPayload["mention_after"]];
                    if (!empty($forPayload["mention_entities"])) {
                        $mData["entities"] = json_encode(
                            $forPayload["mention_entities"],
                            JSON_UNESCAPED_UNICODE);
                    }
                    $mRes = ($sender === null)
                        ? bot("sendMessage", $mData)
                        : botWithToken($sender["token"],
                            "sendMessage", $mData);
                    if (!empty($mRes["ok"])) {
                        anonCaptureBotMessage($chatId,
                            (int)($mRes["result"]["message_id"] ?? 0),
                            (string)$forPayload["mention_after"], "",
                            attackerSenderId($sender),
                            $sender === null ? "اتکر اصلی"
                                : attackerSenderLabel($sender));
                    }
                }
            } else {
                $sendErrors[$senderIndex] =
                    $sendResult["description"] ?? "خطای نامشخص";
                // Edit 92: a definitively-dead attacker (not in
                // group / kicked / burnt token) must not swallow
                // its whole quota — redistribute what is left
                // (incl. this message) over the other attackers
                // so the count still lands and every live relay
                // takes part. No other sender = end, don't hammer.
                $desc92 = strtolower((string)($sendResult["description"] ?? ""));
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
                    }
                    break;
                }
            }
        }
        if ($cancelled) break;
    }
}

releaseLongOperationLock($operationLock);

if ($commanderId > 0) {
    $totalSent = array_sum($sentPerSender);
    $reportLines = [];
    foreach ($sentPerSender as $idx => $sent) {
        $line = $senderNames[$idx] . ": " . $sent
            . " از " . $quotas[$idx];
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
    foreach ($excludedLines as $line) {
        $reportLines[] = "⚠️ " . $line;
    }
    if ($distributionNote !== "") {
        $reportLines[] = "⚠️ " . $distributionNote;
    }
    $modeLabel = "";
    if ($mode === "sticker") {
        $modeLabel = "\n🎭 استیکر";
    } elseif ($mode === "gif") {
        $modeLabel = "\n🎞️ گیف";
    } elseif ($mode === "savedtext") {
        $modeLabel = "\n📝 متن ذخیره‌شده";
    } elseif ($mode === "for") {
        $modeLabel = "\n🔁 فور";
    }
    $reportText = "📊 نتیجه " . ($mode === "for" ? "فور" : "اسپم")
        . " (ارسال شده: {$totalSent} از {$count}):{$modeLabel}\n"
        . implode("\n", $reportLines);
    if (isLongOperationStopRequested($chatId)) {
        $reportText = "⛔ عملیات لغو شد.\n" . $reportText;
    }
    if ($opMsgId > 0 || $ownerMsgId > 0) {
        editOpNotices($commanderId, $opMsgId, $ownerMsgId, $reportText);
    } else {
        bot("sendMessage", [
            "chat_id" => $commanderId,
            "text" => $reportText,
        ]);
    }
}
