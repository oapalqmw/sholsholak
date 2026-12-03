<?php

require_once "config.php";
require_once "database.php";
require_once "functions.php";

// Scheduled mention spam (panel SPAM section).
//
// The real logic lives in runScheduledSpam() in functions.php, so the
// webhook self-trigger (index.php) and this cron entry point share one
// implementation. Safe to run every minute: it exits immediately unless
// the scheduler is enabled, has a text and targets, and its delay has
// passed. Each firing goes out from the next bot in turn (main + relay
// bots rotate, like .spam).
runScheduledSpam();

?>
