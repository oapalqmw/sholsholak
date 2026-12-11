<?php
/*
====================
TEROR FULL-BACKUP IMPORT JOB (Edit 38)
====================

Detached worker spawned by index.php when the main owner sends the
backup .json file in the bot's private chat. Restores every table
of attack.db (INSERT OR REPLACE, so a re-import merges) and every
per-user selfbot_<uid>.db, then edits the loading message with the
final summary.

Why detached: php -S is single-threaded — a long import inside the
webhook would block every other update (including the Cancel
button) until it finished. The webhook only downloads the file,
sends the loading message and spawns this job, then answers at once.

Progress edits: the loading message is edited at most once every
3 seconds while the restore runs (a 3s cadence is enough for the
owner to see movement without spamming editMessageText calls).
When the import is instant the first edit IS the final summary,
so no separate loading state is ever visible.

Usage:
  php import_job.php <backup_file> <chat_id> <loading_message_id>
The backup file is deleted after the restore (success or failure).
*/

if ($argc < 4) {
    fwrite(STDERR, "usage: import_job.php <backup_file> <chat_id> <loading_message_id>\n");
    exit(1);
}

require_once __DIR__ . "/config.php";
require_once __DIR__ . "/database.php";
require_once __DIR__ . "/security.php";
require_once __DIR__ . "/functions.php";

$backupFile = $argv[1];
$chatId = (int)$argv[2];
$loadingMsgId = (int)$argv[3];

function importJobEdit($chatId, $msgId, $text)
{
    if ($msgId <= 0) {
        return;
    }
    // A failed edit (e.g. message deleted) must never kill the job.
    try {
        bot("editMessageText", [
            "chat_id" => $chatId,
            "message_id" => $msgId,
            "text" => $text,
        ]);
    } catch (Exception $e) {
    }
}

$raw = is_file($backupFile) ? file_get_contents($backupFile) : false;
if ($raw === false || $raw === "") {
    importJobEdit($chatId, $loadingMsgId, "❌ فایل بکاپ خوانده نشد.");
    @unlink($backupFile);
    exit(1);
}
$data = json_decode($raw, true);
if (!is_array($data)) {
    importJobEdit($chatId, $loadingMsgId, "❌ فایل بکاپ معتبر نیست — JSON خرابه.");
    @unlink($backupFile);
    exit(1);
}

// 3s progress cadence: only edit when 3s passed since the last
// edit, so a fast import edits once (the final summary) and a
// slow one shows movement without an edit storm. The clock starts
// at job start, so an import that finishes in under 3s never
// shows a loading state at all.
$startedAt = time();
$lastEditAt = $startedAt;
$done = [];
$progress = function ($label, $n) use ($chatId, $loadingMsgId, &$lastEditAt, &$done) {
    $done[$label] = ($done[$label] ?? 0) + $n;
    $now = time();
    if ($now - $lastEditAt < 3) {
        return;
    }
    $lastEditAt = $now;
    $lines = ["⏳ در حال وارد کردن بکاپ کامل..."];
    foreach ($done as $l => $c) {
        $lines[] = $l . " ✓ (" . $c . ")";
    }
    importJobEdit($chatId, $loadingMsgId, implode("\n", $lines));
};

$result = selfBackupRestore($data, $progress);
@unlink($backupFile);

if (empty($result["ok"])) {
    importJobEdit($chatId, $loadingMsgId, "❌ وارد کردن بکاپ نشد. " . ($result["error"] ?? ""));
    exit(1);
}
$lines = ["✅ بکاپ کامل وارد شد."];
foreach ($result["restored"] as $label => $count) {
    $lines[] = $label . " ✓ (" . $count . ")";
}
if (!empty($result["skipped"])) {
    $lines[] = "⚠️ رد شد: " . implode("، ", $result["skipped"]);
}
$lines[] = "";
$lines[] = "سلف با وضعیت جدید از همین حالا کار می‌کنه.";
importJobEdit($chatId, $loadingMsgId, implode("\n", $lines));
exit(0);
