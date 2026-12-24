<?php
/*
====================
STARTUP SETUP: Webhook + Menu Button -> Mini App (Edit 94)
====================

Edit 94 ROOT («اتکر اصلا خاموشه، /start هم جواب نمیده»): after
the Edit 92 single-server rollback the second server was stopped,
but NOTHING ever pointed the main bot's webhook back at this
(old/main) server — setWebhook only existed inside the railway
migration switch/rollback flow, and start.sh never ran any setup.
Telegram kept delivering every update (incl. /start) to the
stopped second server, so the attacker looked completely dead
while this server was healthy.

start.sh now runs this file on EVERY boot (background, retried):
  1. setWebhook -> https://<this service domain>/  (index.php),
     preserving the current allowed_updates and unioning the
     ones index.php needs (my_chat_member / chat_join_request
     only arrive when listed), drop_pending_updates=false so
     queued updates are delivered, not thrown away.
  2. getWebhookInfo verify — the result is printed (CLI log /
     browser JSON) so a wrong webhook is visible, never silent.
  3. setChatMenuButton -> mini app on THIS domain (?v=115).

Guard: a process that identifies as the second server
(TEROR_SERVER_ID=new) must NEVER steal the webhook back — it
exits without touching Telegram. Single-server (Edit 92): only
the old/main server runs this.

The bot token comes from BOT_TOKEN and is never printed.
Re-running is harmless (same webhook, same button).
*/

if (php_sapi_name() !== "cli") {
    header("Content-Type: application/json; charset=utf-8");
}

require_once __DIR__ . "/config.php";
require_once __DIR__ . "/functions.php";

$serverId94 = getenv("TEROR_SERVER_ID") ?: "";
if ($serverId94 === "new") {
    echo json_encode([
        "ok" => false,
        "skipped" => "second_server_must_not_steal_webhook",
    ], JSON_UNESCAPED_UNICODE) . "\n";
    exit(0);
}

$ownDomain94 = getenv("RAILWAY_PUBLIC_DOMAIN")
    ?: "sholsholak-production.up.railway.app";
$webhookUrl94 = "https://" . $ownDomain94 . "/";
$miniUrl94 = "https://" . $ownDomain94 . "/miniapp/?v=115";

// Preserve whatever allowed_updates Telegram already has and add
// the ones index.php handles — a bare setWebhook would silently
// drop my_chat_member / chat_join_request.
$required94 = ["message", "edited_message", "callback_query",
               "my_chat_member", "chat_join_request"];
$before94 = bot("getWebhookInfo", []);
$allowed94 = $required94;
if (!empty($before94["ok"])
        && is_array($before94["result"]["allowed_updates"] ?? null)) {
    $allowed94 = array_values(array_unique(array_merge(
        $before94["result"]["allowed_updates"], $required94)));
}

$set94 = bot("setWebhook", [
    "url" => $webhookUrl94,
    "allowed_updates" => json_encode($allowed94),
    "drop_pending_updates" => "false",
]);
$info94 = bot("getWebhookInfo", []);
$actual94 = $info94["result"]["url"] ?? "";
$webhookOk94 = !empty($set94["ok"]) && $actual94 === $webhookUrl94;

$result = bot("setChatMenuButton", [
    "menu_button" => json_encode([
        "type" => "web_app",
        "text" => "مینی اپ",
        // ?v=115 cache-buster: Telegram caches the mini app page,
        // a new query string forces the new version.
        "web_app" => ["url" => $miniUrl94],
    ]),
]);

echo json_encode([
    "ok" => $webhookOk94 && !empty($result["ok"]),
    "webhook" => $webhookUrl94,
    "webhook_ok" => $webhookOk94,
    "webhook_actual" => $actual94,
    "pending_updates" => $info94["result"]["pending_update_count"] ?? null,
    "menu_button" => "miniapp",
    "url" => $miniUrl94,
], JSON_UNESCAPED_UNICODE) . "\n";

// Non-zero exit when the webhook did not land, so start.sh's
// retry loop keeps trying instead of declaring success.
exit($webhookOk94 ? 0 : 1);
