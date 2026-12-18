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

Edit 70 — two servers: scheduled spam is single-active with the
webhook. This loop may exist on the non-active peer (spawned by a
health hit, or left over from when it WAS active), but its ticks
stand down via terorScheduledSpamRunsHere() (functions.php) so
the peer's stale scheduler row never double-sends. The process
stays alive while stood down: failover (split_failover, set by
the supervisor after the active server is confirmed unreachable)
or a webhook switch back here resumes firing on the next tick,
no respawn needed. runScheduledSpam() re-checks the same gate,
so the webhook/mini-app/callback self-triggers are covered too.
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
// spawn error) even if the first cycle crashes. Edit 70: a
// stood-down peer stamps no heartbeat (its clock is not the
// scheduler's clock).
if (terorScheduledSpamRunsHere()) {
    schedulerHeartbeat();
}
clearSchedulerLoopError();
$wasRunning70 = null;

while (true) {
    // Edit 23: if another loop took over (its pid is in the file),
    // this one exits instead of double-ticking.
    $currentPid = (int)@file_get_contents($pidFile);
    if ($currentPid > 0 && $currentPid !== $myPid) {
        exit(0);
    }
    // Edit 70: stand down on the non-active peer (see header).
    // Checked every tick so failover / switch-back resumes
    // within one interval; logged on transitions only.
    $runsHere70 = terorScheduledSpamRunsHere();
    if ($runsHere70 === $wasRunning70) {
        // no transition
    } elseif (!$runsHere70) {
        error_log("CRON LOOP: Edit 70 stand-down — scheduled "
            . "spam runs on the webhook-active server only");
        $wasRunning70 = false;
    } else {
        if ($wasRunning70 === false) {
            error_log("CRON LOOP: Edit 70 active here again — "
                . "scheduled spam resumed");
        }
        $wasRunning70 = true;
    }
    if (!$runsHere70) {
        sleep($interval);
        continue;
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
