<?php

define("TOKEN", getenv("BOT_TOKEN") ?: "PASTE_NEW_BOT_TOKEN_HERE");


define("OWNER_ID", 8966326173);

define("BOT_ID", 9165375223);

define(
    "API",
    "https://api.telegram.org/bot".TOKEN."/"
);


date_default_timezone_set("Asia/Tehran");

?>