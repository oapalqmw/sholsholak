<?php

$message = $update["message"] ?? null;


if(!$message){
    return;
}

if(!isAdmin($message["from"]["id"] ?? 0)){
    return;
}

$text = trim($message["text"] ?? "");

$chat_id = $message["chat"]["id"];
$message_id = $message["message_id"];

// Per-admin command permissions (mini app toggles). Non-owner
// admins without the permission for this command's section get a
// denial and the command never runs. Plain (non-command) text
// returns a null key and passes through (scheduler-text states).
if (!enforceCommandPermission($text, $message["from"]["id"] ?? 0, $chat_id)) {
    return;
}

// Read the admin state once; all state branches below reuse this value.
$state = getAdminState($message["from"]["id"]);

/*
====================
SPAM TEXT STATE
====================
*/



if($state == "spam_text"){

    /*
    وقتی ادمین @ می‌زنه و شخص بدون یوزرنیم (مثل امیر) رو انتخاب می‌کنه،
    Telegram داخل message.entities یک entity از نوع text_mention می‌فرسته
    که شامل user.id هست. خود message.text فقط "امیر" رو به صورت متن خالی داره.

    اگه فقط همین متن رو ذخیره کنیم، mention از دست می‌ره و بعداً وقتی cron_spam.php
    می‌فرسته، فقط اسم خالی ارسال می‌شه بدون هیچ تگی.

    پس entities رو به HTML تبدیل می‌کنیم:
        text_mention  -> <a href="tg://user?id=UID">display</a>
        mention       -> همان @username (کلاینت خودش mention می‌کنه)
        بقیه متن      -> html-escape می‌شه تا parse_mode=HTML خراب نشه
    */

    $rawText    = $message["text"] ?? "";
    $entities   = $message["entities"] ?? [];

    $htmlText = entitiesToHtml($rawText, $entities);

    setSchedulerText($htmlText);

    clearAdminState(
        $message["from"]["id"]
    );

    bot("sendMessage",[
        "chat_id"=>$chat_id,
        "text"=>"✅ متن اسپم ذخیره شد.",
        "parse_mode"=>"HTML"
    ]);

    return;
}

/*
====================
ADD TEXT COMMAND
====================
*/

if(
    str_starts_with($text, ".text add") ||
    str_starts_with($text, ".اضافه متن")
){


    $newText = trim(
        str_replace(
            ".text add",
            "",
            $text
        )
    );


    if($newText == ""){

        bot("sendMessage",[
            "chat_id"=>$chat_id,
            "text"=>"❌ متن وارد کن.\nمثال:\n.text add سلام"
        ]);

        return;
    }


    /*
    حفظ mention ها (text_mention / mention) داخل متن جدید.
    اگه کاربر @ زده و شخص بدون یوزرنیم رو انتخاب کرده،
    متن به HTML تبدیل می‌شه تا بعداً reply.php با parse_mode=HTML
    بتونه به صورت mention واقعی بفرسته.
    */
    $extracted = messageSubstringToHtml(
        $message["text"] ?? "",
        $message["entities"] ?? [],
        $newText
    );

    addEnemyText($extracted["html"]);


    bot("sendMessage",[
        "chat_id"=>$chat_id,
        "text"=>"✅ متن اضافه شد."
    ]);

    return;
}

/*
====================
SPAM TARGET
====================
*/



if($state == "spam_target"){

    if(!isset($message["reply_to_message"])){
        return;
    }

    $user = $message["reply_to_message"]["from"];

    $username = $user["username"] ?? "";
    $user_id = $user["id"] ?? 0;


    setSchedulerTarget(
        $chat_id,
        "@".$username,
        $user_id
    );


    clearAdminState(
        $message["from"]["id"]
    );


    bot("sendMessage",[
        "chat_id"=>$chat_id,
        "text"=>"✅ تارگت تنظیم شد."
    ]);

    return;
}

/*
====================
ADD TEXT BY PANEL STATE
====================
*/

$adminState = $state;


if(
    strpos($adminState,"add_text|") === 0
){

    $addMessageId = explode("|",$adminState)[1];


    // فقط ریپلای به پیام ADD
    if(
        ($message["reply_to_message"]["message_id"] ?? 0)
        !=
        $addMessageId
    ){
        return;
    }



    $newText = trim($text);


    if($newText == ""){
        return;
    }


    /*
    حفظ mention ها داخل متن جدید (همون منطق .text add).
    */
    $extracted = messageSubstringToHtml(
        $message["text"] ?? "",
        $message["entities"] ?? [],
        $newText
    );

    addEnemyText($extracted["html"]);



    bot("sendMessage",[
        "chat_id"=>$chat_id,
        "text"=>
"✅ متن اضافه شد"
    ]);


    return;

}


/*
====================
EDIT TEXT BY PANEL STATE
====================
*/




if(strpos($state,"edit_text_") === 0){


    $id = str_replace(
        "edit_text_",
        "",
        $state
    );

    /*
    حفظ mention ها داخل متن ویرایش‌شده.
    */
    $extracted = messageSubstringToHtml(
        $message["text"] ?? "",
        $message["entities"] ?? [],
        $text
    );

    $stmt = $db->prepare("
        UPDATE enemy_texts
        SET text = ?
        WHERE id = ?
    ");


    $stmt->execute([
        $extracted["html"],
        $id
    ]);


    clearAdminState(
        $message["from"]["id"]
    );


    bot("sendMessage",[
        "chat_id"=>$chat_id,
        "text"=>"✅ متن ویرایش شد."
    ]);


    return;
}


/*
====================
LIST TEXT
====================
*/

if(
    $text == ".text list" ||
    $text == ".لیست متن ها"
){


    $texts = getEnemyTexts();


    if(!$texts){

        bot("sendMessage",[
            "chat_id"=>$chat_id,
            "text"=>"❌ هیچ متنی وجود ندارد."
        ]);

        return;
    }


    $msg = "📋 Text List\n\n";


    foreach($texts as $row){

        $msg .= $row["id"].". ";
        $msg .= $row["text"];
        $msg .= "\n\n";
    }


    bot("sendMessage",[
        "chat_id"=>$chat_id,
        "text"=>$msg
    ]);


    return;
}



/*
====================
DELETE TEXT
====================
*/

if(
    strpos($text, ".text del") === 0 ||
    strpos($text, ".حذف متن") === 0
){


    if(str_starts_with($text, ".text del")){
        $id = trim(substr($text, strlen(".text del")));
    }else{
        $id = trim(substr($text, strlen(".حذف متن")));
    }


    if(!is_numeric($id)){

        bot("sendMessage",[
            "chat_id"=>$chat_id,
            "text"=>"❌ آیدی متن رو بده.\nمثال:\n.text del 2"
        ]);

        return;
    }


    deleteEnemyText($id);


    adminMessageAndDeleteCommand(
        $chat_id,
        "✅ متن حذف شد.",
        $message_id
    );


    return;
}



/*
====================
CLEAR TEXTS
====================
*/

if($text == ".text clear" || $text == ".پاکسازی متن‌ها"){


    clearEnemyTexts();


    adminMessageAndDeleteCommand(
        $chat_id,
        "✅ همه متن‌ها پاک شدند.",
        $message_id
    );


    return;
}


?>