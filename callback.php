<?php  
  
$callback = $update["callback_query"] ?? null;  
  
if(!$callback){  
    return;  
}  
  
$data = $callback["data"] ?? "";  
  
// /start HELP flow is public: anyone who got the welcome (including
// non-admins in a private chat) may open HELP and go back to it.
// Every other callback stays admin-only.
$isPublicCallback = ($data === "help_main" || $data === "start_main"
    || $data === "anon_sticker_done" || $data === "anon_sticker_cancel");  
  
if(!$isPublicCallback && !isAdmin($callback["from"]["id"] ?? 0)){  
    return;  
}  
  
$chat_id = $callback["message"]["chat"]["id"];  
$message_id = $callback["message"]["message_id"];  
  
  
/*
====================
CANCEL A RUNNING OPERATION (Edit 17)
====================

The red Cancel button under the "operation started" notice
(spam / repeat / replay). It only sets the stop flag — the
detached job checks it every turn and stops at the next safe
point. This callback is answered by its own webhook request,
which is never blocked by the job, so Cancel works even while
a 1000-message spam is running (the old inline loops used to
block the webhook, which is exactly why Cancel could never
answer before).
*/

// Edit 19: the Cancel button carries the TARGET chat
// ("cancel_op:<chat_id>"), so it stops exactly that operation
// when several groups run at once. A bare "cancel_op" (older
// notices) stops everything, the old global behaviour.
// Edit 61 — افزودن استیکر (چت ناشناس): «تا همینجا کافیه» /
// کنسل under the main-bot PV prompt. Granted anon users may
// not be admins, hence the public-callback exception above;
// access is re-checked here.
if ($data === "anon_sticker_done" || $data === "anon_sticker_cancel") {
    $fromId61 = (int)($callback["from"]["id"] ?? 0);
    bot("answerCallbackQuery", [
        "callback_query_id" => $callback["id"],
        "text" => $data === "anon_sticker_done" ? "✅" : "⛔ کنسل شد",
    ]);
    if ($fromId61 <= 0 || !anonChatHasAccess($fromId61)) {
        return;
    }
    $count61 = anonStickerAddFinish($fromId61,
        $data === "anon_sticker_cancel");
    $total61 = count(anonUserStickers($fromId61));
    bot("editMessageText", [
        "chat_id" => $chat_id,
        "message_id" => $message_id,
        "text" => $data === "anon_sticker_cancel"
            ? "⛔ افزودن استیکر کنسل شد."
            : "✅ تموم شد — " . $count61 . " استیکر اضافه شد (مجموع: "
                . $total61 . "). حالا توی مینی اپ، چت ناشناس، روی آیکون استیکر بزن تا بیان.",
    ]);
    return;
}

// Edit 64 — new-self notification glass buttons (تمدید اشتراک /
// حذف اشتراک under the «سلف جدید ساخته شد» report). Main owners
// only; reuses selfAccountsAdd(extend) / selfAccountsRemove.
if (str_starts_with($data, "sub_extend:")
    || str_starts_with($data, "sub_remove:")
    || str_starts_with($data, "sub_extend_days:")
    || str_starts_with($data, "sub_remove_confirm:")) {
    $fromId64 = (int)($callback["from"]["id"] ?? 0);
    if (!isMainOwner($fromId64)) {
        bot("answerCallbackQuery", [
            "callback_query_id" => $callback["id"],
            "text" => "⛔ فقط مالک اصلی.", "show_alert" => true]);
        return;
    }
    $parts64 = explode(":", $data);
    $target64 = (int)($parts64[1] ?? 0);
    if ($target64 <= 0) return;
    if ($parts64[0] === "sub_extend") {
        bot("answerCallbackQuery", [
            "callback_query_id" => $callback["id"]]);
        $rows64 = [];
        foreach ([7, 15, 30] as $d64) {
            $rows64[] = [[
                "text" => "➕ تمدید " . $d64 . " روز",
                "style" => "success",
                "callback_data" => "sub_extend_days:"
                    . $target64 . ":" . $d64]];
        }
        bot("editMessageReplyMarkup", [
            "chat_id" => $chat_id, "message_id" => $message_id,
            "reply_markup" => ["inline_keyboard" => $rows64]]);
        return;
    }
    if ($parts64[0] === "sub_extend_days") {
        $days64 = (int)($parts64[2] ?? 0);
        $r64 = selfAccountsAdd($target64, $days64,
            ["mode" => "extend"]);
        bot("answerCallbackQuery", [
            "callback_query_id" => $callback["id"],
            "text" => !empty($r64["ok"])
                ? "✅ اشتراک " . $days64 . " روز تمدید شد."
                : "❌ " . ($r64["error"] ?? "خطا."),
            "show_alert" => empty($r64["ok"])]);
        if (!empty($r64["ok"])) {
            bot("sendMessage", [
                "chat_id" => $chat_id,
                "text" => "✅ اشتراک <code>" . $target64
                    . "</code> به اندازه " . $days64
                    . " روز تمدید شد.",
                "parse_mode" => "HTML"]);
        }
        return;
    }
    if ($parts64[0] === "sub_remove") {
        bot("answerCallbackQuery", [
            "callback_query_id" => $callback["id"]]);
        bot("editMessageReplyMarkup", [
            "chat_id" => $chat_id, "message_id" => $message_id,
            "reply_markup" => ["inline_keyboard" => [[
                ["text" => "🗑 بله، حذف اشتراک", "style" => "danger",
                 "callback_data" => "sub_remove_confirm:"
                     . $target64],
                ["text" => "لغو", "style" => "primary",
                 "callback_data" => "sub_remove_cancel"],
            ]]]]);
        return;
    }
    // sub_remove_confirm
    $r64 = selfAccountsRemove($target64);
    bot("answerCallbackQuery", [
        "callback_query_id" => $callback["id"],
        "text" => !empty($r64["ok"]) ? "🗑 اشتراک حذف شد."
            : "❌ حذف نشد.",
        "show_alert" => empty($r64["ok"])]);
    if (!empty($r64["ok"])) {
        bot("sendMessage", [
            "chat_id" => $chat_id,
            "text" => "🗑 اشتراک <code>" . $target64
                . "</code> حذف شد.",
            "parse_mode" => "HTML"]);
    }
    return;
}
if ($data === "sub_remove_cancel") {
    bot("answerCallbackQuery", [
        "callback_query_id" => $callback["id"],
        "text" => "لغو شد."]);
    return;
}

if ($data == "cancel_op" || str_starts_with($data, "cancel_op:")) {

    $stopChat = null;
    if (str_starts_with($data, "cancel_op:")) {
        $stopChat = (int)substr($data, strlen("cancel_op:"));
        if ($stopChat === 0) {
            $stopChat = null;
        }
    }
    requestLongOperationStop($stopChat);

    bot("answerCallbackQuery",[
        "callback_query_id"=>$callback["id"],
        "text"=>"⛔ Cancelled"
    ]);

    bot("editMessageText",[
        "chat_id"=>$chat_id,
        "message_id"=>$message_id,
        "text"=>"⛔ عملیات لغو شد."
    ]);

    return;
}


/*
====================
CANCEL A TEXT-FILE IMPORT (Edit 17)
====================

The red Cancel button under the "please send the file" notice.
Drops the pending-import state so a later document is ignored.
*/

if ($data == "cancel_import") {

    global $db;
    try {
        $stmt = $db->prepare("DELETE FROM pending_imports WHERE user_id = ?");
        $stmt->execute([(int)($callback["from"]["id"] ?? 0)]);
    } catch (Exception $e) {
    }

    bot("answerCallbackQuery",[
        "callback_query_id"=>$callback["id"],
        "text"=>"⛔ Cancelled"
    ]);

    bot("editMessageText",[
        "chat_id"=>$chat_id,
        "message_id"=>$message_id,
        "text"=>"⛔ بارگذاری فایل لغو شد."
    ]);

    return;
}


/*
====================
CANCEL A FULL-BACKUP IMPORT (Edit 38)
====================

The red کنسل button under the "send the backup file" notice.
Only the main owner can have a backup import pending, so only
their tap clears it — anyone else's tap is answered and ignored.
*/

if ($data == "backup_cancel") {

    $fromId = (int)($callback["from"]["id"] ?? 0);
    bot("answerCallbackQuery",[
        "callback_query_id"=>$callback["id"],
        "text"=>"⛔ Cancelled"
    ]);

    if ($fromId !== (int)OWNER_ID) {
        return;
    }
    selfBackupImportCancel($fromId);

    bot("editMessageText",[
        "chat_id"=>$chat_id,
        "message_id"=>$message_id,
        "text"=>"⛔ وارد کردن بکاپ لغو شد."
    ]);

    return;
}


/*  
====================  
CLOSE PANEL  
====================  
*/  
  
if($data == "panel_close"){  
  
    clearAdminState(  
        $callback["from"]["id"]  
    );  
  
    bot("editMessageText",[  
        "chat_id"=>$chat_id,  
        "message_id"=>$message_id,  
        "parse_mode"=>"HTML",  
        "text"=>"☑️ 𝗣𝗔𝗡𝗘𝗟 𝗖𝗟𝗢𝗦𝗘𝗗"  
    ]);  
  
    return;  
}  
  
  
  
/*  
====================  
MAIN PANEL BACK  
====================  
*/  
  
if($data == "panel_back"){  
  
    bot("editMessageText",[  
        "chat_id"=>$chat_id,  
        "message_id"=>$message_id,  
        "parse_mode"=>"HTML",  
        "text"=>  
"『 ⚙️ 𝗔𝗧𝗧𝗔𝗖𝗞𝗘𝗥 𝗣𝗔𝗡𝗘𝗟 』  

𝗖𝗵𝗼𝗼𝘀𝗲 𝗮 𝘀𝗲𝗰𝘁𝗶𝗼𝗻 👇",  
  
        "reply_markup"=>json_encode([
            "inline_keyboard"=>[

                [
                    [
                        "text"=>"👥 𝗘𝗡𝗘𝗠𝗜𝗘𝗦",
                        "callback_data"=>"panel_enemies",
                        "style"=>"success"
                    ],
                    [
                        "text"=>"📝 𝗧𝗘𝗫𝗧𝗦",
                        "callback_data"=>"panel_texts",
                        "style"=>"success"
                    ]
                ],

                [
                    [
                        "text"=>"📢 𝗦𝗣𝗔𝗠",
                        "callback_data"=>"panel_spam",
                        "style"=>"success"
                    ]
                ],

                [
                    [
                        "text"=>"📊 𝗦𝗧𝗔𝗧𝗜𝗦𝗧𝗜𝗖𝗦",
                        "callback_data"=>"panel_stats",
                        "style"=>"primary"
                    ],
                    [
                        "text"=>"📖 𝗛𝗘𝗟𝗣",
                        "callback_data"=>"panel_help",
                        "style"=>"primary"
                    ]
                ],

                [
                    [
                        "text"=>"⚙️ 𝗦𝗘𝗧𝗧𝗜𝗡𝗚𝗦",
                        "callback_data"=>"panel_settings",
                        "style"=>"primary"
                    ]
                ],

                [
                    [
                        "text"=>"☑️ 𝗖𝗟𝗢𝗦𝗘",
                        "callback_data"=>"panel_close",
                        "style"=>"danger"
                    ]
                ]

            ]
        ])  
    ]);  
  
    return;  
}  
  
  
  
/*  
====================  
ENEMIES MAIN PAGE  
====================  
*/  
  
if($data == "panel_enemies"){  
  
    $enemies = getEnemies();  
  
    $count = count($enemies);  
  
  
    bot("editMessageText",[  
        "chat_id"=>$chat_id,  
        "message_id"=>$message_id,  
        "parse_mode"=>"HTML",  
        "text"=>  
"『 👥 𝗘𝗡𝗘𝗠𝗜𝗘𝗦 』  
  
👤 Total Enemies : {$count}  
  
Select an option 👇",  
  
        "reply_markup"=>json_encode([  
            "inline_keyboard"=>[  
  
                [  
                    [  
                        "text"=>"📋 𝗟𝗜𝗦𝗧",  
                        "callback_data"=>"enemy_list",  
                        "style"=>"success"  
                    ]  
                ],  
  
                [  
                    [  
                        "text"=>"⚙️ 𝗠𝗔𝗡𝗔𝗚𝗘",  
                        "callback_data"=>"enemy_manage",  
                        "style"=>"primary"  
                    ]  
                ],  
  
                [  
                    [  
                        "text"=>"🗑 𝗖𝗟𝗘𝗔𝗥 𝗔𝗟𝗟",  
                        "callback_data"=>"enemy_clear",  
                        "style"=>"danger"  
                    ]  
                ],  
  
                [  
                    [  
                        "text"=>"🔙 𝗕𝗔𝗖𝗞",  
                        "callback_data"=>"panel_back",  
                        "style"=>"danger"  
                    ]  
                ]  
  
            ]  
        ])  
    ]);  
  
    return;  
}  
  
  
/*  
====================  
TEXTS MAIN PAGE  
====================  
*/  
  
if($data == "panel_texts"){  
  
    clearAdminState(  
        $callback["from"]["id"]  
    );  
  
    $texts = getEnemyTexts();  
  
    $count = count($texts);  
  
  
    bot("editMessageText",[  
        "chat_id"=>$chat_id,  
        "message_id"=>$message_id,  
        "parse_mode"=>"HTML",  
        "text"=>  
"『 📝 𝗧𝗘𝗫𝗧𝗦 』  
  
📝 Total Texts : {$count}  
  
Select an option 👇",  
  
        "reply_markup"=>json_encode([  
            "inline_keyboard"=>[  
  
                [  
                    [  
                        "text"=>"📋 𝗟𝗜𝗦𝗧",  
                        "callback_data"=>"text_list_1",  
                        "style"=>"success"  
                    ]  
                ],  
  
                [  
                    [  
                        "text"=>"➕ 𝗔𝗗𝗗",  
                        "callback_data"=>"text_add",  
                        "style"=>"success"  
                    ]  
                ],  
  
                [  
                    [  
                        "text"=>"🗑 𝗖𝗟𝗘𝗔𝗥",  
                        "callback_data"=>"text_clear",  
                        "style"=>"danger"  
                    ]  
                ],  
  
                [  
                    [  
                        "text"=>"🔙 𝗕𝗔𝗖𝗞",  
                        "callback_data"=>"panel_back",  
                        "style"=>"danger"  
                    ]  
                ]  
  
            ]  
        ])  
    ]);  
  
    return;  
}  
  
  
/*  
====================  
ENEMY CLEAR CONFIRM  
====================  
*/  
  
if($data == "enemy_clear"){  
  
    bot("editMessageText",[  
        "chat_id"=>$chat_id,  
        "message_id"=>$message_id,  
        "parse_mode"=>"HTML",  
  
        "text"=>  
"『 🗑 𝗖𝗟𝗘𝗔𝗥 𝗘𝗡𝗘𝗠𝗜𝗘𝗦 』  
  
⚠️ Are you sure?  
  
All enemies will be deleted permanently.",  
  
        "reply_markup"=>json_encode([  
            "inline_keyboard"=>[  
  
                [  
                    [  
                        "text"=>"✅ 𝗖𝗢𝗡𝗙𝗜𝗥𝗠",  
                        "callback_data"=>"enemy_clear_confirm",  
                        "style"=>"success"  
                    ],  
                    [  
                        "text"=>"❌ 𝗖𝗔𝗡𝗖𝗘𝗟",  
                        "callback_data"=>"panel_enemies",  
                        "style"=>"danger"  
                    ]  
                ]  
  
            ]  
        ])  
    ]);  
  
    return;  
}  
  
  
/*  
====================  
ENEMY CLEAR EXECUTE  
====================  
*/  
  
if($data == "enemy_clear_confirm"){  
  
    clearEnemies();  
  
    bot("editMessageText",[  
        "chat_id"=>$chat_id,  
        "message_id"=>$message_id,  
        "parse_mode"=>"HTML",  
  
        "text"=>  
"『 🗑 𝗖𝗟𝗘𝗔𝗥 𝗘𝗡𝗘𝗠𝗜𝗘𝗦 』  
  
✅ All enemies deleted successfully.",  
  
        "reply_markup"=>json_encode([  
            "inline_keyboard"=>[  
  
                [  
                    [  
                        "text"=>"🔙 𝗕𝗔𝗖𝗞",  
                        "callback_data"=>"panel_enemies",  
                        "style"=>"danger"  
                    ]  
                ]  
  
            ]  
        ])  
    ]);  
  
    return;  
}

/*  
====================  
TEXT LIST  
====================  
*/  
  
if(strpos($data,"text_list") === 0){  
  
    $page = str_replace(  
        "text_list_",  
        "",  
        $data  
    );  
  
    if(!$page){  
        $page = 1;  
    }  
  
    $texts = getEnemyTexts();  
  
    $total = count($texts);  
  
    $limit = 10;  
  
    $pages = ceil($total / $limit);  
  
    if($pages < 1){  
        $pages = 1;  
    }  
  
    $offset = ($page - 1) * $limit;  
  
    $list = array_slice(  
        $texts,  
        $offset,  
        $limit  
    );  
  
    if(!$list){  
  
        $msg =  
"『 📋 𝗧𝗘𝗫𝗧 𝗟𝗜𝗦𝗧 』  
  
❌ No texts found.";  
  
    }else{  
  
        $msg =  
"『 📋 𝗧𝗘𝗫𝗧 𝗟𝗜𝗦𝗧 』  
  
";  
  
        foreach($list as $i=>$row){  
  
            $num = $offset + $i + 1;  
  
            $msg .=  
"{$num}. ".$row["text"]."\n\n";  
  
        }  
  
        $msg .=  
"📄 Page {$page}/{$pages}";  
  
    }  
  
    $keyboard = [];  
  
    /*  
    ====================  
    EDIT DELETE BUTTONS  
    ====================  
    */  
  
    foreach($list as $i=>$row){  
  
        $num = $offset + $i + 1;  
  
        $keyboard[] = [  
  
            [  
                "text"=>"✏️ Edit ".$num,  
                "callback_data"=>"text_edit_".$row["id"],  
                "style"=>"primary"  
            ],  
  
            [  
                "text"=>"🗑 Del ".$num,  
                "callback_data"=>"text_del_".$row["id"],  
                "style"=>"danger"  
            ]  
  
        ];  
  
    }  
  
    /*  
    ====================  
    PAGE BUTTONS  
    ====================  
    */  
  
    $buttons = [];  
  
    if($page > 1){  
  
        $buttons[] = [  
            "text"=>"⬅️ PREV",  
            "callback_data"=>"text_list_".($page-1),  
            "style"=>"success"  
        ];  
  
    }  
  
    if($page < $pages){  
  
        $buttons[] = [  
            "text"=>"NEXT ➡️",  
            "callback_data"=>"text_list_".($page+1),  
            "style"=>"success"  
        ];  
  
    }  
  
    if($buttons){  
        $keyboard[] = $buttons;  
    }  
  
    $keyboard[] = [  
        [  
            "text"=>"🔙 BACK",  
            "callback_data"=>"panel_texts",  
            "style"=>"danger"  
        ]  
    ];  
  
    bot("editMessageText",[  
        "chat_id"=>$chat_id,  
        "message_id"=>$message_id,  
        "parse_mode"=>"HTML",  
        "text"=>$msg,  
        "reply_markup"=>json_encode([  
            "inline_keyboard"=>$keyboard  
        ])  
    ]);  
  
    return;  
}  
  
  
/*  
====================  
TEXT CLEAR CONFIRM  
====================  
*/  
  
if($data == "text_clear"){  
  
    bot("editMessageText",[  
        "chat_id"=>$chat_id,  
        "message_id"=>$message_id,  
        "parse_mode"=>"HTML",  
        "text"=>  
"『 🗑 𝗧𝗘𝗫𝗧 𝗖𝗟𝗘𝗔𝗥 』  
  
⚠️ Are you sure?  
  
All texts will be deleted.",  
  
        "reply_markup"=>json_encode([  
            "inline_keyboard"=>[  
  
                [  
                    [  
                        "text"=>"✅ 𝗖𝗢𝗡𝗙𝗜𝗥𝗠",  
                        "callback_data"=>"text_clear_confirm",  
                        "style"=>"success"  
                    ],  
                    [  
                        "text"=>"❌ 𝗖𝗔𝗡𝗖𝗘𝗟",  
                        "callback_data"=>"panel_texts",  
                        "style"=>"danger"  
                    ]  
                ]  
  
            ]  
        ])  
    ]);  
  
    return;  
}  
  
  
/*  
====================  
TEXT CLEAR EXECUTE  
====================  
*/  
  
if($data == "text_clear_confirm"){  
  
    clearEnemyTexts();  
  
    bot("editMessageText",[  
        "chat_id"=>$chat_id,  
        "message_id"=>$message_id,  
        "parse_mode"=>"HTML",  
        "text"=>  
"『 🗑 𝗧𝗘𝗫𝗧 𝗖𝗟𝗘𝗔𝗥 』  
  
✅ All texts deleted successfully.",  
  
        "reply_markup"=>json_encode([  
            "inline_keyboard"=>[  
  
                [  
                    [  
                        "text"=>"🔙 𝗕𝗔𝗖𝗞",  
                        "callback_data"=>"panel_texts",  
                        "style"=>"danger"  
                    ]  
                ]  
  
            ]  
        ])  
    ]);  
  
    return;  
}  
  
  
/*  
====================  
SETTINGS PAGE  
====================  
*/  
  
if($data == "panel_settings"){  
  
    showSettings(  
        $chat_id,  
        $message_id  
    );  
  
    return;  
}  
  
  
/*  
====================  
TOGGLE ATTACKER SYSTEM  
====================  
*/  
  
if($data == "toggle_system"){  
  
    $settings = getSettings();  
  
    $new = ($settings["system"] ?? 0) ? 0 : 1;  
  
    setSystem($new);  
  
    showSettings(  
        $chat_id,  
        $message_id  
    );  
  
    return;  
}  
  
  
/*  
====================  
TOGGLE ENEMY SYSTEM  
====================  
*/  
  
if($data == "toggle_enemy_system"){  
  
    $settings = getSettings();  
  
    $new = ($settings["enemy_system"] ?? 1) ? 0 : 1;  
  
    setEnemySystem($new);  
  
    showSettings(  
        $chat_id,  
        $message_id  
    );  
  
    return;  
}


/*
====================
COMMANDS MENU (glass)
====================
*/

if($data == "panel_commands"){

    showCommandsMenu(
        $chat_id,
        $message_id
    );

    return;
}

/*  
====================  
GLOBAL DELAY UP  
====================  
*/  
  
if($data == "delay_global_up"){  
  
    $settings = getSettings();  
  
    $delay = ($settings["delay"] ?? 5) + 1;  
  
    global $db;  
  
    $stmt = $db->prepare("  
        UPDATE settings  
        SET delay = ?  
        WHERE id = 1  
    ");  
  
    $stmt->execute([  
        $delay  
    ]);  
  
    showSettings(  
        $chat_id,  
        $message_id  
    );  
  
    return;  
}  
  
  
  
/*  
====================  
GLOBAL DELAY DOWN  
====================  
*/  
  
if($data == "delay_global_down"){  
  
    $settings = getSettings();  
  
    $delay = ($settings["delay"] ?? 5) - 1;  
  
    if($delay < 1){  
        $delay = 1;  
    }  
  
    global $db;  
  
    $stmt = $db->prepare("  
        UPDATE settings  
        SET delay = ?  
        WHERE id = 1  
    ");  
  
    $stmt->execute([  
        $delay  
    ]);  
  
    showSettings(  
        $chat_id,  
        $message_id  
    );  
  
    return;  
}  
  
  
if($data == "delay_global_plus5"){  
  
    $settings = getSettings();  
  
    setDelay(  
        ($settings["delay"] ?? 5) + 5  
    );  
  
    showSettings(  
        $chat_id,  
        $message_id  
    );  
  
    return;  
}  
  
  
if($data == "delay_global_minus5"){  
  
    $settings = getSettings();  
  
    $delay = ($settings["delay"] ?? 5) - 5;  
  
    if($delay < 1){  
        $delay = 1;  
    }  
  
    setDelay($delay);  
  
    showSettings(  
        $chat_id,  
        $message_id  
    );  
  
    return;  
}  
  
  
if($data == "delay_global_reset"){  
  
    setDelay(1);  
  
    showSettings(  
        $chat_id,  
        $message_id  
    );  
  
    return;  
}  
  
  
if($data == "delay_reset"){  
  
    setDelay(1);  
  
    showSettings(  
        $chat_id,  
        $message_id  
    );  
  
    return;  
}  
  
  
/*  
====================  
STATISTICS  
====================  
*/  
  
if($data == "panel_stats"){  
  
    $enemies = getEnemies();  
  
    $enemy_count = count($enemies);  
  
    $enabled = 0;  
    $disabled = 0;  
    $replies = 0;  
  
    foreach($enemies as $enemy){  
  
        if(($enemy["enabled"] ?? 1) == 1){  
  
            $enabled++;  
  
        }else{  
  
            $disabled++;  
  
        }  
  
        $replies += $enemy["reply_count"] ?? 0;  
  
    }  
  
    $texts = getEnemyTexts();  
  
    $text_count = count($texts);  
  
    $settings = getSettings();  
  
    $system =  
        ($settings["system"] ?? 0)  
        ? "🟢 ON"  
        : "🔴 OFF";  
  
    $delay =  
        $settings["delay"] ?? 0;  
  
    bot("editMessageText",[  
        "chat_id"=>$chat_id,  
        "message_id"=>$message_id,  
        "parse_mode"=>"HTML",  
  
        "text"=>  
"『 📊 𝗦𝗧𝗔𝗧𝗜𝗦𝗧𝗜𝗖𝗦 』  
  
👥 Enemies:  
{$enemy_count}  
  
🟢 Enabled:  
{$enabled}  
  
🔴 Disabled:  
{$disabled}  
  
📝 Texts:  
{$text_count}  
  
💬 Replies:  
{$replies}  
  
⚙️ Attacker System:  
{$system}  
  
👥 Enemy System:  
{$system}  
  
⏱️ Default Delay:  
{$delay}s",  
  
        "reply_markup"=>json_encode([  
            "inline_keyboard"=>[  
  
                [  
                    [  
                        "text"=>"🔄 𝗥𝗘𝗙𝗥𝗘𝗦𝗛",  
                        "callback_data"=>"panel_stats",  
                        "style"=>"success"  
                    ]  
                ],  
  
                [  
                    [  
                        "text"=>"🔙 𝗕𝗔𝗖𝗞",  
                        "callback_data"=>"panel_back",  
                        "style"=>"danger"  
                    ]  
                ]  
  
            ]  
        ])  
    ]);  
  
    return;  
}  
  
  
/*  
====================  
HELP MENU  
====================  
*/  
  
if($data == "panel_help"){  
  
    bot("editMessageText",[  
        "chat_id"=>$chat_id,  
        "message_id"=>$message_id,  
        "parse_mode"=>"HTML",  
  
        "text"=>  
"『 📖 𝗛𝗘𝗟𝗣 』  
  
یکی از بخش‌ها را انتخاب کن 👇",  
  
        "reply_markup"=>json_encode([  
            "inline_keyboard"=>[  
  
                [  
                    [  
                        "text"=>"⚙️ پنل",  
                        "callback_data"=>"help_panel",  
                        "style"=>"primary"  
                    ],  
                    [  
                        "text"=>"📌 دستورات",  
                        "callback_data"=>"help_commands",  
                        "style"=>"primary"  
                    ]  
                ],  
  
                [  
                    [  
                        "text"=>"🔙 BACK",  
                        "callback_data"=>"panel_back",  
                        "style"=>"danger"  
                    ]  
                ]  
  
            ]  
        ])  
    ]);  
  
    return;  
}  
  
  
  
/*  
====================  
HELP PANEL  
====================  
*/  
  
if($data == "help_panel"){  
  
    bot("editMessageText",[  
        "chat_id"=>$chat_id,  
        "message_id"=>$message_id,  
        "parse_mode"=>"HTML",  
  
        "text"=>  
"『 ⚙️ 𝗣𝗔𝗡𝗘𝗟 𝗛𝗘𝗟𝗣 』  
  
👥 ENEMIES  
مدیریت دشمنان، اضافه کردن، حذف کردن و تنظیمات آنها.  
  
📝 TEXTS  
مدیریت متن‌های پاسخ.  
  
📊 STATISTICS  
نمایش آمار ربات.  
  
⚙️ SETTINGS  
تنظیم سیستم‌ها و دیلی پیش‌فرض.  
  
📖 HELP  
راهنمای کامل پنل و دستورات.",  
  
        "reply_markup"=>json_encode([  
            "inline_keyboard"=>[  
  
                [  
                    [  
                        "text"=>"🔙 BACK",  
                        "callback_data"=>"panel_help",  
                        "style"=>"danger"  
                    ]  
                ]  
  
            ]  
        ])  
    ]);  
  
    return;  
}  
  
  
  
/*  
====================  
HELP COMMANDS  
====================  
*/  
  
if($data == "help_commands"){  
  
    bot("editMessageText",[  
        "chat_id"=>$chat_id,  
        "message_id"=>$message_id,  
        "parse_mode"=>"HTML",  
  
        "text"=>  
"『 📌 𝗖𝗢𝗠𝗠𝗔𝗡𝗗 𝗛𝗘𝗟𝗣 』  
  
━━━━━━━━━━━━━━  
  
⚙️ سیستم  
  
<code>.system on</code>  
<code>.سیستم روشن</code>  
  
<code>.system off</code>  
<code>.سیستم خاموش</code>  
  
━━━━━━━━━━━━━━  
  
👥 دشمنان  
  
<code>.setenemy</code>  
<code>.تنظیم دشمن</code>  
  
<code>.تنظیم دشمن همه</code>  
همه‌ی اتکرها (اصلی + رله‌ها) به هر پیامش جواب می‌دن — ریپلای روی پیامش یا @یوزرنیم/آیدی  
  
<code>.setenemy delay X</code>  
<code>.تنظیم دشمن دیلی X</code>  
  
<code>.enemy delay X</code>  
<code>.دیلی دشمن X</code>  
  
<code>.enemy info</code>  
<code>.اطلاعات دشمن</code>  
  
<code>.enemy on</code>  
<code>.روشن کردن دشمن</code>  
  
<code>.enemy off</code>  
<code>.خاموش کردن دشمن</code>  
  
<code>.enemy system on</code>  
<code>.سیستم دشمن روشن</code>  
  
<code>.enemy system off</code>  
<code>.سیستم دشمن خاموش</code>  
  
<code>.enemy list</code>  
<code>.لیست دشمنان</code>  
  
<code>.unenemy</code>  
<code>.حذف دشمن</code>  
  
<code>.حذف دشمن همه</code>  
فقط حالت «همه» حذف می‌شه؛ دشمن معمولی می‌مونه  
  
<code>.enemy clear</code>  
<code>.پاکسازی دشمنان</code>  
  
━━━━━━━━━━━━━━  
  
📝 متن‌ها  
  
<code>.text list</code>  
<code>.لیست متن‌ها</code>  
  
<code>.text del X</code>  
<code>.حذف متن X</code>  
  
<code>.text add TEXT</code>  
<code>.متن جدید TEXT</code>  
  
━━━━━━━━━━━━━━  
  
🔁 𝗦𝗣𝗔𝗠  
  
<code>.spam X TEXT</code>  
<code>.اسپم X TEXT</code>  
  
ارسال متن به تعداد مشخص  
  
━━━━━━━━━━━━━━  
  
🔁 فور (همه اتکرها)  
 
<code>.فور X</code>  
<code>.فور X @username</code>  
<code>.فور X لینک چت</code>  
<code>.فور X لینک پیام</code>  
 
روی مدیا ریپلای کن — همه اتکرها همون مدیا رو X بار توی همون گپ می‌فرستن؛ با لینک چت، مدیا ذخیره و روی چت مقصد ریپلای می‌شه  
 
━━━━━━━━━━━━━━  
  
👥 𝗘𝗡𝗘𝗠𝗬 𝗦𝗣𝗔𝗠  
  
<code>.spam enemy X TEXT</code>  
<code>.اسپم دشمن X TEXT</code>  
  
ارسال متن با ریپلای روی پیام  
  
━━━━━━━━━━━━━━  
  
🔄 𝗘𝗡𝗘𝗠𝗬 𝗥𝗘𝗣𝗟𝗬  
  
<code>.repeat enemy X</code>  
<code>.تکرار دشمن X</code>  
  
ارسال متن‌های ذخیره شده دشمن با ریپلای  
  
━━━━━━━━━━━━━━  
  
🛠 𝗣𝗔𝗡𝗘𝗟  
  
<code>.panel</code>
<code>.پنل</code>

━━━━━━━━━━━━━━

👑 مالک‌ها

<code>.setowner</code>
<code>.تنظیم مالک</code>

<code>.delowner</code>
<code>.حذف مالک</code>

<code>.owners</code>
<code>.مالک ها</code>

━━━━━━━━━━━━━━

🤖 توکن‌ها

<code>.testtokens</code>
<code>.تست توکن ها</code>

━━━━━━━━━━━━━━

🔂 تکرار

<code>.repeat X @username</code>
<code>.تکرار X @username</code>

تگ کردن کاربر با متن‌های TEXTS

━━━━━━━━━━━━━━

🎭 استیکر و گیف

<code>.سیو استیکر</code>
<code>.سیو گیف</code>

<code>.اسپم X استیکر N</code>
<code>.اسپم X گیف N</code>
<code>.اسپم X متن N</code>",  
  
        "reply_markup"=>json_encode([  
            "inline_keyboard"=>[  
  
                [  
                    [  
                        "text"=>"🔙 BACK",  
                        "callback_data"=>"panel_help",  
                        "style"=>"danger"  
                    ]  
                ]  
  
            ]  
        ])  
    ]);  
  
    return;  
}


/*
====================
HELP MAIN (from /start HELP button)
Full help: every section of the bot, in one place.
====================
*/

if($data == "help_main"){

    bot("editMessageText",[
        "chat_id"=>$chat_id,
        "message_id"=>$message_id,
        "parse_mode"=>"HTML",

        "text"=>
"『 𝗛𝗘𝗟𝗣 』

『 👑 𝗧𝗘𝗥𝗢𝗥 』 — ربات اتکر گروه 😈

━━━━━━━━━━━━━━

👥 <b>دشمن‌ها</b>
دشمن رو با <code>.تنظیم دشمن</code> ثبت کن؛ ربات به پیام‌هاش با متن‌های TEXTS جواب می‌ده — به نوبت با ربات اصلی و ربات‌های رله. با <code>.تنظیم دشمن همه</code> همه‌ی اتکرها به هر پیامش جواب می‌دن و با <code>.حذف دشمن همه</code> فقط همون حالت «همه» برداشته می‌شه.
<code>.تکرار دشمن X</code> همون متن‌ها رو X بار روی پیام دشمن ریپلای می‌کنه.

📝 <b>متن‌ها (TEXTS)</b>
متن‌های جواب دشمن این‌جان. <code>.text add TEXT</code> اضافه می‌کنه، <code>.text list</code> لیست می‌کنه، <code>.text del X</code> حذف می‌کنه.

🔁 <b>اسپم</b>
<code>.spam X TEXT</code> — X بار متن رو می‌فرسته. <code>.spam X استیکر N</code> / <code>.گیف N</code> / <code>.متن N</code> استیکر، گیف یا متن سیو‌شده رو روی پیام تارگت ریپلای می‌کنه. هر ربات ۵ پیام می‌فرسته، بعد نوبت ربات بعدیه.

🔂 <b>تکرار</b>
<code>.تکرار X @username</code> — کاربر رو X بار با متن‌های TEXTS تگ می‌کنه، چرخشی با همه ربات‌ها.

📢 <b>اسپم زمان‌بندی‌شده</b>
از پنل (📢 SPAM) روشن می‌شه: متن + تارگت + فاصله زمانی. سر وقت خودش تارگت رو تگ می‌کنه، هر بار با یه ربات متفاوت.

🎭 <b>استیکر و گیف</b>
روی استیکر/گیف ریپلای کن و <code>.سیو استیکر</code> / <code>.سیو گیف</code> رو بفرست. <code>.استیکرها</code> و <code>.گیف‌ها</code> لیست می‌کنن، <code>.حذف استیکر N</code> / <code>.حذف استیکرها</code> حذف می‌کنن.

🤖 <b>توکن‌ها (ربات‌های رله)</b>
<code>.settoken TOKEN</code> ربات رله اضافه می‌کنه (یا چند توکن رو زیر هم بنویس و روشون <code>.ست توکن</code> رو بفرست). <code>.تست توکن ها</code> چک می‌کنه هر ربات توی گروه هست یا نه. <code>.توکن ها</code> لیست، <code>.حذف توکن</code> حذف.

👑 <b>مالک‌ها و مدیرها</b>
اونر اصلی با <code>.تنظیم مالک</code> (ریپلای روی شخص) به بقیه دسترسی کامل اونر رو می‌ده — ست توکن، تست توکن و همه دستورای اونر. <code>.حذف مالک</code> دسترسی رو می‌گیره. <code>.تنظیم مدیر</code> مدیر اضافه می‌کنه (دستورای معمولی، بدون دستورای اونر).

⚙️ <b>سیستم</b>
<code>.system on/off</code> کل ربات رو روشن/خاموش می‌کنه. <code>.panel</code> پنل شیشه‌ای رو باز می‌کنه.",

        "reply_markup"=>json_encode([
            "inline_keyboard"=>[

                [
                    [
                        "text"=>"🔙 BACK",
                        "callback_data"=>"start_main",
                        "style"=>"danger"
                    ]
                ]

            ]
        ])
    ]);

    return;
}



/*
====================
START MAIN (back to the /start welcome)
====================
*/

if($data == "start_main"){

    $greetName = trim($callback["from"]["first_name"] ?? "");
    bot("editMessageText",[
        "chat_id"=>$chat_id,
        "message_id"=>$message_id,
        "parse_mode"=>"HTML",

        "text"=>
"『 👑 𝗧𝗘𝗥𝗢𝗥 』
درود " . ($greetName ? htmlspecialchars($greetName) . " " : "") . "👋
ربات اتکر گروه 😈
دشمن رو تگ کن، بقیه‌ش با منه!

👥 <b>دشمن‌ها</b>
جواب خودکار به پیام دشمن با متن‌های ذخیره‌شده

🔁 <b>اسپم</b>
اسپم چرخشی با ربات اصلی + ربات‌های رله

📢 <b>اسپم زمان‌بندی‌شده</b>
تگ دشمن سر وقت، از پنل تنظیم می‌شه

🎭 <b>استیکر و گیف</b>
سیو کن، بعد اسپم کن روی تارگت

🔂 <b>تکرار</b>
تگ کردن کاربر با متن‌های TEXTS

🤖 <b>توکن‌ها</b>
ربات‌های رله برای اسپم و جواب دشمن

همه‌ی دستورات و تنظیمات رو از دکمه‌ی HELP ببین 👇",

        "reply_markup"=>json_encode([
            "inline_keyboard"=>[

                [
                    [
                        "text"=>"HELP",
                        "callback_data"=>"help_main",
                        "style"=>"success"
                    ]
                ],
                [
                    [
                        "text"=>"Mini App",
                        "url"=>"https://t.me/teror6449bot?startapp",
                        "style"=>"primary"
                    ]
                ]

            ]
        ])
    ]);

    return;
}


/*  
====================  
TEXT ADD  
====================  
*/  
  
if($data == "text_add"){  
  
    setAdminState(  
        $callback["from"]["id"],  
        "add_text|".$message_id  
    );  
  
    bot("editMessageText",[  
        "chat_id"=>$chat_id,  
        "message_id"=>$message_id,  
        "parse_mode"=>"HTML",  
        "text"=>  
"『 ➕ 𝗔𝗗𝗗 𝗧𝗘𝗫𝗧 』  
  
✏️ Send your text now.",  
  
        "reply_markup"=>json_encode([  
            "inline_keyboard"=>[  
  
                [  
                    [  
                        "text"=>"🔙 𝗕𝗔𝗖𝗞",  
                        "callback_data"=>"panel_texts",  
                        "style"=>"danger"  
                    ]  
                ]  
  
            ]  
        ])  
    ]);  
  
    return;  
}  
  
  
/*  
====================  
ENEMY MANAGE SELECT  
====================  
*/  
  
if($data == "enemy_manage"){  
  
    $enemies = getEnemies();  
  
    if(!$enemies){  
  
        $text =  
"『 ⚙️ 𝗠𝗔𝗡𝗔𝗚𝗘 𝗘𝗡𝗘𝗠𝗬 』  
  
❌ No enemies found.";  
  
        $keyboard = [  
  
            [  
                [  
                    "text"=>"🔙 𝗕𝗔𝗖𝗞",  
                    "callback_data"=>"panel_enemies",  
                    "style"=>"danger"  
                ]  
            ]  
  
        ];  
  
    }else{  
  
        $keyboard = [];  
  
        foreach($enemies as $enemy){  
  
            $name = $enemy["first_name"] ?? "Unknown";  
  
            $keyboard[] = [  
  
                [  
                    "text"=>"👤 ".$name,  
                    "callback_data"=>"manage_enemy_".$enemy["user_id"],  
                    "style"=>"primary"  
                ]  
  
            ];  
  
        }  
  
        $keyboard[] = [  
  
            [  
                "text"=>"🔙 𝗕𝗔𝗖𝗞",  
                "callback_data"=>"panel_enemies",  
                "style"=>"danger"  
            ]  
  
        ];  
  
        $text =  
"『 ⚙️ 𝗠𝗔𝗡𝗔𝗚𝗘 𝗘𝗡𝗘𝗠𝗬 』  
  
Select an enemy 👇";  
  
    }  
  
    bot("editMessageText",[  
        "chat_id"=>$chat_id,  
        "message_id"=>$message_id,  
        "parse_mode"=>"HTML",  
        "text"=>$text,  
        "reply_markup"=>json_encode([  
            "inline_keyboard"=>$keyboard  
        ])  
    ]);  
  
    return;  
}  
  
  
  
/*  
====================  
SELECTED ENEMY MENU  
====================  
*/  
  
if(strpos($data,"manage_enemy_") === 0){  
  
    $enemy_id = str_replace(  
        "manage_enemy_",  
        "",  
        $data  
    );  
  
    $enemy = getEnemy($enemy_id);  
  
    if(!$enemy){  
  
        bot("editMessageText",[  
            "chat_id"=>$chat_id,  
            "message_id"=>$message_id,  
            "text"=>"❌ Enemy not found."  
        ]);  
  
        return;  
    }  
  
    $name = $enemy["first_name"] ?? "Unknown";  
  
    $username = $enemy["username"]  
        ? "@".$enemy["username"]  
        : "-";  
  
    bot("editMessageText",[  
        "chat_id"=>$chat_id,  
        "message_id"=>$message_id,  
        "parse_mode"=>"HTML",  
        "text"=>  
"『 👤 𝗘𝗡𝗘𝗠𝗬 𝗠𝗘𝗡𝗨 』  
  
👤 Name: {$name}  
  
🆔 ID:  
{$enemy_id}  
  
👤 Username:  
{$username}  
  
Select an option 👇",  
  
        "reply_markup"=>json_encode([  
            "inline_keyboard"=>[  
  
                [  
                    [  
                        "text"=>"ℹ️ 𝗜𝗡𝗙𝗢",  
                        "callback_data"=>"enemy_info_".$enemy_id,  
                        "style"=>"primary"  
                    ]  
                ],  
  
                [  
                    [  
                        "text"=>"⚙️ 𝗦𝗘𝗧𝗧𝗜𝗡𝗚𝗦",  
                        "callback_data"=>"enemy_settings_".$enemy_id,  
                        "style"=>"primary"  
                    ]  
                ],  
  
                [  
                    [  
                        "text"=>"🗑 𝗥𝗘𝗠𝗢𝗩𝗘",  
                        "callback_data"=>"enemy_remove_".$enemy_id,  
                        "style"=>"danger"  
                    ]  
                ],  
  
                [  
                    [  
                        "text"=>"🔙 𝗕𝗔𝗖𝗞",  
                        "callback_data"=>"enemy_manage",  
                        "style"=>"danger"  
                    ]  
                ]  
  
            ]  
        ])  
    ]);  
  
    return;  
}  
  
  
/*  
====================  
ENEMY INFO  
====================  
*/  
  
if(strpos($data,"enemy_info_") === 0){  
  
    $enemy_id = str_replace(  
        "enemy_info_",  
        "",  
        $data  
    );  
  
    $enemy = getEnemy($enemy_id);  
  
    if(!$enemy){  
  
        bot("editMessageText",[  
            "chat_id"=>$chat_id,  
            "message_id"=>$message_id,  
            "text"=>"❌ Enemy not found."  
        ]);  
  
        return;  
    }  
  
    $name = $enemy["first_name"] ?? "Unknown";  
  
    $username = $enemy["username"]  
        ? "@".$enemy["username"]  
        : "-";  
  
    $delay = $enemy["delay"] ?? 0;  
  
    $reply = $enemy["reply_count"] ?? 0;  
  
    $status = ($enemy["enabled"] ?? 1)  
        ? "🟢 Enabled"  
        : "🔴 Disabled";  
  
    $added = formatDateTime(  
        $enemy["created_at"] ?? 0  
    );  
  
    bot("editMessageText",[  
        "chat_id"=>$chat_id,  
        "message_id"=>$message_id,  
        "parse_mode"=>"HTML",  
        "text"=>  
"『 ℹ️ 𝗘𝗡𝗘𝗠𝗬 𝗜𝗡𝗙𝗢 』  
  
👤 Name:  
{$name}  
  
🆔 ID:  
{$enemy_id}  
  
👤 Username:  
{$username}  
  
⏱️ Delay:  
{$delay}s  
  
💬 Replies:  
{$reply}  
  
📡 Status:  
{$status}  
  
📅 Added:  
{$added}",  
  
        "reply_markup"=>json_encode([  
            "inline_keyboard"=>[  
  
                [  
                    [  
                        "text"=>"🔙 𝗕𝗔𝗖𝗞",  
                        "callback_data"=>"manage_enemy_".$enemy_id,  
                        "style"=>"danger"  
                    ]  
                ]  
  
            ]  
        ])  
    ]);  
  
    return;  
}  
  
  
/*  
====================  
ENEMY SETTINGS  
====================  
*/  
  
if(strpos($data,"enemy_settings_") === 0){  
  
    $enemy_id = str_replace(  
        "enemy_settings_",  
        "",  
        $data  
    );  
  
    showEnemySettings(  
        $chat_id,  
        $message_id,  
        $enemy_id  
    );  
  
    return;  
}

/*  
====================  
INCREASE DELAY  
====================  
*/  
  
if(strpos($data,"delay_up_") === 0){  
  
    $enemy_id = str_replace(  
        "delay_up_",  
        "",  
        $data  
    );  
  
    $enemy = getEnemy($enemy_id);  
  
    if($enemy){  
  
        $delay = ($enemy["delay"] ?? 0) + 1;  
  
        setEnemyDelay(  
            $enemy_id,  
            $delay  
        );  
  
    }  
  
    showEnemySettings(  
        $chat_id,  
        $message_id,  
        $enemy_id  
    );  
  
    return;  
}  
  
  
/*  
====================  
DECREASE DELAY  
====================  
*/  
  
if(strpos($data,"delay_down_") === 0){  
  
    $enemy_id = str_replace(  
        "delay_down_",  
        "",  
        $data  
    );  
  
    $enemy = getEnemy($enemy_id);  
  
    if($enemy){  
  
        $delay = ($enemy["delay"] ?? 0) - 1;  
  
        if($delay < 0){  
            $delay = 0;  
        }  
  
        setEnemyDelay(  
            $enemy_id,  
            $delay  
        );  
  
    }  
  
    showEnemySettings(  
        $chat_id,  
        $message_id,  
        $enemy_id  
    );  
  
    return;  
}  
  
  
/*  
====================  
ENABLE ENEMY  
====================  
*/  
  
if(strpos($data,"enable_enemy_") === 0){  
  
    $enemy_id = str_replace(  
        "enable_enemy_",  
        "",  
        $data  
    );  
  
    setEnemyEnabled(  
        $enemy_id,  
        1  
    );  
  
    showEnemySettings(  
        $chat_id,  
        $message_id,  
        $enemy_id  
    );  
  
    return;  
}  
  
  
/*  
====================  
DISABLE ENEMY  
====================  
*/  
  
if(strpos($data,"disable_enemy_") === 0){  
  
    $enemy_id = str_replace(  
        "disable_enemy_",  
        "",  
        $data  
    );  
  
    setEnemyEnabled(  
        $enemy_id,  
        0  
    );  
  
    showEnemySettings(  
        $chat_id,  
        $message_id,  
        $enemy_id  
    );  
  
    return;  
}  
  
  
/*  
====================  
REMOVE ENEMY  
====================  
*/  
  
if(strpos($data,"enemy_remove_") === 0){  
  
    $enemy_id = str_replace(  
        "enemy_remove_",  
        "",  
        $data  
    );  
  
    removeEnemy(  
        $enemy_id  
    );  
  
    bot("editMessageText",[  
        "chat_id"=>$chat_id,  
        "message_id"=>$message_id,  
        "parse_mode"=>"HTML",  
        "text"=>  
"『 🗑 𝗘𝗡𝗘𝗠𝗬 𝗥𝗘𝗠𝗢𝗩𝗘𝗗 』  
  
✅ Enemy deleted successfully.",  
  
        "reply_markup"=>json_encode([  
            "inline_keyboard"=>[  
  
                [  
                    [  
                        "text"=>"🔙 𝗕𝗔𝗖𝗞",  
                        "callback_data"=>"panel_enemies",  
                        "style"=>"danger"  
                    ]  
                ]  
  
            ]  
        ])  
    ]);  
  
    return;  
}  
  
  
/*  
====================  
ENEMY LIST  
====================  
*/  
  
if($data == "enemy_list"){  
  
    $enemies = getEnemies();  
  
    if(!$enemies){  
  
        $text =  
"『 📋 𝗘𝗡𝗘𝗠𝗬 𝗟𝗜𝗦𝗧 』  
  
❌ No enemies found.";  
  
    }else{  
  
        $text =  
"『 📋 𝗘𝗡𝗘𝗠𝗬 𝗟𝗜𝗦𝗧 』  
  
";  
  
        foreach($enemies as $i=>$enemy){  
  
            $num = $i + 1;  
  
            $name =  
                $enemy["first_name"] ?? "Unknown";  
  
            $username =  
                !empty($enemy["username"])  
                ? "@".$enemy["username"]  
                : "-";  
  
            $text .=  
"{$num}. 👤 {$name}  
🆔 {$enemy["user_id"]}  
👤 {$username}  
  
";  
  
        }  
  
    }  
  
    bot("editMessageText",[  
        "chat_id"=>$chat_id,  
        "message_id"=>$message_id,  
        "parse_mode"=>"HTML",  
        "text"=>$text,  
  
        "reply_markup"=>json_encode([  
            "inline_keyboard"=>[  
  
                [  
                    [  
                        "text"=>"🔙 𝗕𝗔𝗖𝗞",  
                        "callback_data"=>"panel_enemies",  
                        "style"=>"danger"  
                    ]  
                ]  
  
            ]  
        ])  
    ]);  
  
    return;  
}  

/*
====================
TEXT DELETE
====================
*/

if(strpos($data,"text_del_") === 0){

    $id = str_replace(
        "text_del_",
        "",
        $data
    );

    deleteEnemyText($id);

    bot("answerCallbackQuery",[
        "callback_query_id"=>$callback["id"],
        "text"=>"✅ Deleted"
    ]);

    $texts = getEnemyTexts();

    $msg =
"『 📋 𝗧𝗘𝗫𝗧 𝗟𝗜𝗦𝗧 』

";

    $keyboard = [];

    if(!$texts){

        $msg .= "❌ No texts found.";

    }else{

        foreach($texts as $i=>$row){

            $num = $i + 1;

            $msg .=
"{$num}. ".$row["text"]."\n\n";

            $keyboard[] = [

                [
                    "text"=>"✏️ Edit ".$num,
                    "callback_data"=>"text_edit_".$row["id"],
                    "style"=>"primary"
                ],

                [
                    "text"=>"🗑 Del ".$num,
                    "callback_data"=>"text_del_".$row["id"],
                    "style"=>"danger"
                ]

            ];
        }
    }

    $keyboard[] = [

        [
            "text"=>"🔙 BACK",
            "callback_data"=>"panel_texts",
            "style"=>"danger"
        ]

    ];

    bot("editMessageText",[
        "chat_id"=>$chat_id,
        "message_id"=>$message_id,
        "parse_mode"=>"HTML",
        "text"=>$msg,
        "reply_markup"=>json_encode([
            "inline_keyboard"=>$keyboard
        ])
    ]);

    return;
}


/*
====================
TEXT EDIT
====================
*/

if(strpos($data,"text_edit_") === 0){

    $id = str_replace(
        "text_edit_",
        "",
        $data
    );

    setAdminState(
        $callback["from"]["id"],
        "edit_text_".$id
    );

    bot("answerCallbackQuery",[
        "callback_query_id"=>$callback["id"],
        "text"=>"✏️ متن جدید رو بفرست"
    ]);

    bot("sendMessage",[
        "chat_id"=>$chat_id,
        "text"=>"✏️ متن جدید رو ارسال کن."
    ]);

    return;
}


/*
====================
SPAM PANEL
====================
*/

if($data == "panel_spam"){

    showSpamPanel(
        $chat_id,
        $message_id
    );

    return;
}


switch($data){

    case "spam_start":

        // Edit 21: START validates first — the scheduler used to
        // enable blindly while the loop then failed silently (no
        // text / no group / bot not in the group / no sender), so
        // from the outside it just looked dead. Now it refuses
        // and says exactly what is missing.
        $readyProblems = checkSchedulerReady();
        if ($readyProblems) {
            bot("answerCallbackQuery",[
                "callback_query_id"=>$callback["id"],
                "text"=>"⚠️ آماده نیست"
            ]);

            bot("sendMessage",[
                "chat_id"=>$chat_id,
                "text"=>"⚠️ اسپم آماده نیست:\n• " . implode("\n• ", $readyProblems)
            ]);

            showSpamPanel(
                $chat_id,
                $message_id
            );

            break;
        }

        setSchedulerStatus(1);
        // First message on the next loop tick, not after a stale delay.
        setSchedulerLastSend(0);

        bot("answerCallbackQuery",[
            "callback_query_id"=>$callback["id"],
            "text"=>"✅ شروع شد"
        ]);

        // Edit 23: prove START works right now — fire one scheduled
        // message synchronously in this request instead of trusting
        // the background loop for the first one (the loop can be
        // dead after a deploy; TEST proved the chain works but
        // START never did). The loop still owns the later firings,
        // and the claim-slot logic keeps the sync tick and the loop
        // from double-sending.
        if (!runScheduledSpam()) {
            bot("sendMessage",[
                "chat_id"=>$chat_id,
                "text"=>"⚠️ تایمر روشن شد ولی اولین پیام فرستاده نشد — احتمالاً ارسال لحظه‌ای خطا داد؛ تایمر دوباره تلاش می‌کنه. اگه پیام بعدی هم نیومد، توی پنل خط «ساعت» رو چک کن."
            ]);
        }

        showSpamPanel(
            $chat_id,
            $message_id
        );

        break;


    case "spam_stop":

        setSchedulerStatus(0);

        showSpamPanel(
            $chat_id,
            $message_id
        );

        break;




    case "spam_delay_up":

        $scheduler = getScheduler();

        $delay = (int)(
            $scheduler["delay"] ?? 60
        );

        $delay += 10;

        setSchedulerDelay($delay);

        showSpamPanel(
            $chat_id,
            $message_id
        );

        break;


    case "spam_delay_down":

        $scheduler = getScheduler();

        $delay = (int)(
            $scheduler["delay"] ?? 60
        );

        $delay -= 10;

        if($delay < 10){
            $delay = 10;
        }

        setSchedulerDelay($delay);

        showSpamPanel(
            $chat_id,
            $message_id
        );

        break;


    case "spam_delay_plus60":

        $scheduler = getScheduler();

        $delay = (int)(
            $scheduler["delay"] ?? 60
        );

        $delay += 60;

        setSchedulerDelay($delay);

        showSpamPanel(
            $chat_id,
            $message_id
        );

        break;


    case "spam_delay_minus60":

        $scheduler = getScheduler();

        $delay = (int)(
            $scheduler["delay"] ?? 60
        );

        $delay -= 60;

        if($delay < 10){
            $delay = 10;
        }

        setSchedulerDelay($delay);

        showSpamPanel(
            $chat_id,
            $message_id
        );

        break;
}


/*
====================
SPAM TEXT
====================
*/

/*
====================
CLEAR SCHEDULER TEXT (Edit 20)
====================
The red glass DELETE TEXT button under the "send the new text"
prompt: clears any previously set scheduler text (no text at
all) and drops the waiting-for-text state, so the next message
does not set a text again.
*/

if($data == "spam_text_clear"){

    setSchedulerText("");

    clearAdminState(
        $callback["from"]["id"]
    );

    bot("answerCallbackQuery",[
        "callback_query_id"=>$callback["id"],
        "text"=>"🗑 متن پاک شد"
    ]);

    bot("editMessageText",[
        "chat_id"=>$chat_id,
        "message_id"=>$message_id,
        "text"=>"🗑 متن اسپم پاک شد — بدون متن تنظیم شد."
    ]);

    return;
}


if($data == "spam_text"){

    setAdminState(
        $callback["from"]["id"],
        "spam_text"
    );

    bot("answerCallbackQuery",[
        "callback_query_id"=>$callback["id"],
        "text"=>"✏️ Send text"
    ]);

    bot("sendMessage",[
        "chat_id"=>$chat_id,
        "text"=>"✏️ متن اسپم را ارسال کن.",
        // Edit 20: a red glass DELETE TEXT button under the prompt —
        // tapping it clears any previously set text (no text at all).
        "reply_markup"=>json_encode([
            "inline_keyboard"=>[[
                [
                    "text"=>"🗑 حذف متن",
                    "callback_data"=>"spam_text_clear",
                    "style"=>"danger"
                ]
            ]]
        ])
    ]);

    return;
}


/*
====================
SPAM TARGET
====================
*/

/*
====================
SET SCHEDULER GROUP BY CHAT LINK (Edit 19)
====================

The scheduler used to be pointed at a group only by pressing
ADD TARGET inside that group (which also set the chat). Now the
group is set from anywhere: send a chat link, the bot verifies
it is in the group, and the scheduler (and its fallback) point
there. No target is needed — with no targets the scheduler
sends the bare text on schedule.
*/

if($data == "spam_set_group"){

    setAdminState(
        $callback["from"]["id"],
        "spam_set_group"
    );

    bot("answerCallbackQuery",[
        "callback_query_id"=>$callback["id"],
        "text"=>"🔗 Send the group link"
    ]);

    // Edit 23: remember which message this prompt is, so answering
    // it can strip its ✖ کنسل button (setAdminState again with
    // the prompt ids — INSERT OR REPLACE overwrites the row).
    $promptRes = bot("sendMessage",[
        "chat_id"=>$chat_id,
        "text"=>
"🔗 لینک گروه رو بفرست.

مثال:
https://t.me/c/1234567890
@groupname

ربات باید توی گروه باشه.",
        // Edit 21: red Cancel under the prompt — clears the
        // waiting state without sending anything.
        "reply_markup"=>json_encode([
            "inline_keyboard"=>[[
                [
                    "text"=>"✖ کنسل",
                    "callback_data"=>"spam_prompt_cancel",
                    "style"=>"danger"
                ]
            ]]
        ])
    ]);
    setAdminState(
        $callback["from"]["id"],
        "spam_set_group",
        $chat_id,
        (int)($promptRes["result"]["message_id"] ?? 0)
    );

    return;
}

if($data == "spam_target"){

    setAdminState(
        $callback["from"]["id"],
        "spam_add_target"
    );

    // Edit 20: NO setSpamChat here any more. This used to point
    // the scheduler at the CURRENT chat every time ADD TARGET was
    // pressed — in a private chat that meant the scheduler's group
    // became Ali's own PV, so the scheduled spam fired into his PV
    // instead of the group. Only 🔗 SET GROUP sets the group now.

    bot("answerCallbackQuery",[
        "callback_query_id"=>$callback["id"],
        "text"=>"🎯 Select target"
    ]);

    // Edit 23: remember which message this prompt is, so answering
    // it can strip its ✖ کنسل button (see spam_set_group above).
    $promptRes = bot("sendMessage",[
        "chat_id"=>$chat_id,
        "text"=>"🎯 روی پیام شخص موردنظر ریپلای کن یا یوزرنیم/آیدیش رو بفرست. لینک چت کاربر (t.me/username) هم قبول می‌شه.",
        // Edit 21: red Cancel under the prompt — clears the
        // waiting state without sending anything.
        "reply_markup"=>json_encode([
            "inline_keyboard"=>[[
                [
                    "text"=>"✖ کنسل",
                    "callback_data"=>"spam_prompt_cancel",
                    "style"=>"danger"
                ]
            ]]
        ])
    ]);
    setAdminState(
        $callback["from"]["id"],
        "spam_add_target",
        $chat_id,
        (int)($promptRes["result"]["message_id"] ?? 0)
    );

    return;
}


/*
====================
CANCEL A SPAM PROMPT (Edit 21)
====================
The red ✖ کنسل button under the ADD TARGET / SET GROUP prompts:
clears the waiting state and edits the prompt away, so a stuck
state never needs a random message to escape it.
*/

if($data == "spam_prompt_cancel"){

    clearAdminState(
        $callback["from"]["id"]
    );

    bot("answerCallbackQuery",[
        "callback_query_id"=>$callback["id"],
        "text"=>"✖ لغو شد"
    ]);

    bot("editMessageText",[
        "chat_id"=>$chat_id,
        "message_id"=>$message_id,
        "text"=>"✖ لغو شد."
    ]);

    return;
}


/*
====================
CLEAR TARGET
====================
*/

/*
====================
CLEAR SCHEDULER GROUP (Edit 20)
====================
The 🗑 حذف گروه button in the Spam panel: unsets the scheduler
group (both the scheduler row and its fallback), so the
scheduled spam has nowhere to go until a new group is set.
*/

if($data == "spam_group_clear"){

    setSpamChat(0);

    bot("answerCallbackQuery",[
        "callback_query_id"=>$callback["id"],
        "text"=>"✅ گروه پاک شد"
    ]);

    showSpamPanel(
        $chat_id,
        $message_id
    );

    return;
}


if($data == "spam_target_clear"){

    setSchedulerTarget(
        0,
        "",
        0
    );

    bot("answerCallbackQuery",[
        "callback_query_id"=>$callback["id"],
        "text"=>"✅ Target cleared"
    ]);

    showSpamPanel(
        $chat_id,
        $message_id
    );

    return;
}

/*
====================
SPAM TEXT STATE
====================
*/

if(
    getAdminState($message["from"]["id"] ?? 0)
    == "spam_text"
){

    $text = trim(
        $message["text"] ?? ""
    );

    if($text == ""){
        return;
    }

    setSchedulerText(
        $text
    );

    clearAdminState(
        $message["from"]["id"]
    );

    bot("sendMessage",[
        "chat_id"=>$message["chat"]["id"],
        "text"=>"✅ متن اسپم ذخیره شد."
    ]);

    return;
}


/*
====================
ADD TARGET
====================
*/

if($data == "spam_add_target"){

    setAdminState(
        $callback["from"]["id"],
        "spam_add_target"
    );

    bot("answerCallbackQuery",[
        "callback_query_id"=>$callback["id"],
        "text"=>"🎯 Reply target message"
    ]);

    bot("sendMessage",[
        "chat_id"=>$chat_id,
        "text"=>
"🎯 روی پیام شخص موردنظر ریپلای کن.

بعد ارسال کن."
    ]);

    return;
}


/*
====================
TARGET LIST
====================
*/

if($data == "spam_targets_list"){

    // Edit 20: shared renderer (real + pending rows, both deletable).
    renderSpamTargetsList($chat_id, $message_id);

    return;
}


/*
====================
DELETE PENDING TARGET (Edit 20)
====================
Pending (username-only) targets have no numeric id — the button
carries an md5 prefix of the username, so the handler finds the
matching pending row and removes it.
*/

if(strpos($data,"spam_target_delete_pend_") === 0){

    $prefix = str_replace(
        "spam_target_delete_pend_",
        "",
        $data
    );

    foreach (getPendingUsers("spam") as $p) {
        $name = ltrim($p["username"] ?? "", "@");
        if (substr(md5($name), 0, 12) === $prefix) {
            removePendingUser("spam", $name);
            break;
        }
    }

    bot("answerCallbackQuery",[
        "callback_query_id"=>$callback["id"],
        "text"=>"✅ Target deleted"
    ]);

    // Edit 20: shared renderer (real + pending rows, both deletable).
    renderSpamTargetsList($chat_id, $message_id);

    return;
}


/*
====================
DELETE TARGET
====================
*/

if(strpos($data,"spam_target_delete_") === 0){

    $id = str_replace(
        "spam_target_delete_",
        "",
        $data
    );

    deleteSpamTarget($id);

    bot("answerCallbackQuery",[
        "callback_query_id"=>$callback["id"],
        "text"=>"✅ Target deleted"
    ]);

    // Edit 20: shared renderer (real + pending rows, both deletable).
    renderSpamTargetsList($chat_id, $message_id);

    return;
}


/*
====================
CLEAR TARGETS
====================
*/

if($data == "spam_target_clear_confirm"){

    clearSpamTargets();

    bot("answerCallbackQuery",[
        "callback_query_id"=>$callback["id"],
        "text"=>"✅ All targets cleared"
    ]);

    showSpamPanel(
        $chat_id,
        $message_id
    );

    return;
}