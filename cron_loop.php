<?php
/*
====================
SCHEDULED SPAM LOOP (code-only cron)
====================

A background loop for scheduled spam — no Railway cron service, no
external cron service, nothing for the owner to set up on his phone.

How it runs:
  - ensureCronLoop() (functions.php) spawns this file detached from the
    webhook (index.php) on the first request after a (re)deploy.
  - It calls runScheduledSpam() every CRON_LOOP_INTERVAL seconds
    (default 10 — the scheduler delay can go down to 10s now, so
    the loop must tick at least that fast in quiet groups). That
    function is a cheap no-op unless the scheduler is enabled, has
    a text, and its delay has passed — so the loop costs nothing
    while idle.
  - On container restart the PID goes stale and the next webhook
    request respawns the loop. The webhook self-trigger in index.php
    is the backstop: it fires the scheduler whenever any message
    arrives, even if the loop is momentarily down.

CRON_LOOP_INTERVAL env (seconds, min 5) is for tests; production
uses the default 10.
*/

require_once __DIR__ . "/config.php";
require_once __DIR__ . "/database.php";
require_once __DIR__ . "/security.php";
require_once __DIR__ . "/functions.php";

$interval = (int)(getenv("CRON_LOOP_INTERVAL") ?: 10);
if ($interval < 5) {
    $interval = 5;
}

// Single instance: if another loop is already alive, exit quietly.
$pidFile = cronLoopPidFile();
$myPid = getmypid();
$oldPid = (int)@file_get_contents($pidFile);
if ($oldPid > 0 && $oldPid !== $myPid && cronLoopIsAlive($oldPid)) {
    exit(0);
}
@file_put_contents($pidFile, (string)$myPid);

// Edit 25: prove the loop started (heartbeat + clear any old
// spawn error) even if the first cycle crashes.
schedulerHeartbeat();
clearSchedulerLoopError();

while (true) {
    // Edit 23: if another loop took over (its pid is in the file),
    // this one exits instead of double-ticking.
    $currentPid = (int)@file_get_contents($pidFile);
    if ($currentPid > 0 && $currentPid !== $myPid) {
        exit(0);
    }
    try {
        runScheduledSpam();
    } catch (Throwable $e) {
        // Edit 25: the panel shows the loop's last error.
        error_log("CRON LOOP ERROR: " . $e->getMessage());
        setSchedulerLoopError("خطای ساعت: " . $e->getMessage());
    }
    sleep($interval);
}
