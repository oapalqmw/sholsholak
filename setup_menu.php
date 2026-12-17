<?php
/*
====================
ONE-TIME SETUP: Menu Button -> Mini App
====================

Open this URL once in a browser (after deploy):
  https://sholsholak-production.up.railway.app/setup_menu.php

It sets the bot's menu button to open the mini app. The bot token
comes from the BOT_TOKEN env var and is never printed. Re-opening it
just re-sets the same button (harmless).
*/

header("Content-Type: application/json; charset=utf-8");

require_once __DIR__ . "/config.php";
require_once __DIR__ . "/functions.php";

$result = bot("setChatMenuButton", [
    "menu_button" => json_encode([
        "type" => "web_app",
        "text" => "مینی اپ",
        // ?v=65 cache-buster (Edit 65): Telegram caches the mini app
        // page, so a new query string forces it to fetch the new
        // version instead of the cached one. Bump on every mini-app
        // change that must reach users immediately.
        "web_app" => ["url" => "https://sholsholak-production.up.railway.app/miniapp/?v=65"],
    ]),
]);

echo json_encode([
    "ok" => !empty($result["ok"]),
    "menu_button" => "miniapp",
    "url" => "https://sholsholak-production.up.railway.app/miniapp/?v=65",
    "telegram_says" => $result,
], JSON_UNESCAPED_UNICODE);
