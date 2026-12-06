<?php

/*
==========================
LOAD UPDATE
==========================
*/

$message  = $update["message"] ?? null;
$callback = $update["callback_query"] ?? null;


/*
==========================
OPEN PANEL
==========================
*/

if ($message) {

    $text = trim($message["text"] ?? "");

if (
    $text != ".panel" &&
    $text != ".پنل"
) {
    return;
}

    if (!isAdmin($message["from"]["id"] ?? 0)) {
        return;
    }

    $chat_id = $message["chat"]["id"];

    // Per-admin command permissions (mini app toggles). This file runs
    // after commands.php in index.php, so a denial there alone would
    // not stop this handler — enforce it here too.
    if (!enforceCommandPermission($text, $message["from"]["id"] ?? 0, $chat_id)) {
        return;
    }

    // Edit 25 — group detection: .پنل sent inside a group makes
    // that group the spam group (the bot is in it by definition —
    // it received the command there). Only on a real panel open:
    // a refresh of the spam panel must never move the group
    // (that broke حذف گروه + a panel open in another group).
    if ((int)$chat_id < 0) {
        setSpamChat((int)$chat_id);
    }

    $keyboard = [
    "inline_keyboard" => [

        [
            [
                "text" => "👥 𝗘𝗡𝗘𝗠𝗜𝗘𝗦",
                "callback_data" => "panel_enemies",
                "style" => "success"
            ],
            [
                "text" => "📝 𝗧𝗘𝗫𝗧𝗦",
                "callback_data" => "panel_texts",
                "style" => "success"
            ]
        ],

        [
            [
                "text" => "📢 𝗦𝗣𝗔𝗠",
                "callback_data" => "panel_spam",
                "style" => "success"
            ]
        ],

        [
            [
                "text" => "📊 𝗦𝗧𝗔𝗧𝗜𝗦𝗧𝗜𝗖𝗦",
                "callback_data" => "panel_stats",
                "style" => "primary"
            ],
            [
                "text" => "📖 𝗛𝗘𝗟𝗣",
                "callback_data" => "panel_help",
                "style" => "primary"
            ]
        ],

        [
            [
                "text" => "⚙️ 𝗦𝗘𝗧𝗧𝗜𝗡𝗚𝗦",
                "callback_data" => "panel_settings",
                "style" => "primary"
            ]
        ],

        [
            [
                "text" => "☑️ 𝗖𝗟𝗢𝗦𝗘",
                "callback_data" => "panel_close",
                "style" => "danger"
            ]
        ]

    ]
];

    $result = bot("sendMessage",[
    "chat_id"=>$chat_id,
    "parse_mode"=>"HTML",
    "text"=>
"『 ⚙️ 𝗔𝗧𝗧𝗔𝗖𝗞𝗘𝗥 𝗣𝗔𝗡𝗘𝗟 』

𝗦𝗲𝗹𝗲𝗰𝘁 𝗮 𝘀𝗲𝗰𝘁𝗶𝗼𝗻 👇",
    "reply_markup"=>json_encode($keyboard)
]);


if(
    isset($result["result"]["message_id"])
){

    savePanelSession(
        $chat_id,
        $result["result"]["message_id"]
    );

}


/*
==========================
CHECK CALLBACK
==========================
*/

if (!$callback) {
    return;
}

if (!isAdmin($callback["from"]["id"] ?? 0)) {
    return;
}

$data = $callback["data"];

$chat_id    = $callback["message"]["chat"]["id"];
$message_id = $callback["message"]["message_id"];

bot("answerCallbackQuery",[
    "callback_query_id"=>$callback["id"]
]);
    
}