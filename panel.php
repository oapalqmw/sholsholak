<?php

/*
==========================
LOAD UPDATE
==========================
*/

$message  = $update["message"] ?? null;
$callback = $update["callback_query"] ?? null;

$admins = [
    OWNER_ID,
    8280083249,
    8182242056,
    8507731793,
    7167723099
];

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

    if (!in_array($message["from"]["id"] ?? 0, $admins)) {
        return;
    }

    $chat_id = $message["chat"]["id"];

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

if (!in_array($callback["from"]["id"] ?? 0, $admins)) {
    return;
}

$data = $callback["data"];

$chat_id    = $callback["message"]["chat"]["id"];
$message_id = $callback["message"]["message_id"];

bot("answerCallbackQuery",[
    "callback_query_id"=>$callback["id"]
]);
    
}