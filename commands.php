<?php  
  
$message = $update["message"] ?? null;  
  
if (!$message) {  
    return;  
}  
  
if(!isAdmin($message["from"]["id"] ?? 0)){  
    return;  
}  
  
  
$text = trim($message["text"] ?? "");

// All command handlers in this file use dot-prefixed commands.
// Ignore ordinary messages before touching SQLite.
if ($text === "" || $text[0] !== ".") {
    return;
}  
  
$chat_id = $message["chat"]["id"];  
  
$message_id = $message["message_id"];  
  
/*
====================
EMERGENCY STOP
====================
*/

if($text === ".stop" || $text === ".لغو") {
    requestLongOperationStop();
    adminMessage($chat_id, "⛔ درخواست توقف ثبت شد. عملیات در حال اجرا در اولین نقطهٔ امن متوقف می‌شود.");
    return;
}

/*  
====================  
SYSTEM LOCK  
====================  
*/  
  
if (  
    systemStatus() == 0 &&  
    $text != ".system on" &&  
    $text != ".system off" &&  
    $text != ".enemy system on" &&  
    $text != ".enemy system off"  
) {  
    return;  
}  
  
  
  
/*
====================
SET ENEMY
====================
*/

if (
    $text == ".setenemy" ||
    $text == ".تنظیم دشمن"|| 
    str_starts_with($text, ".setenemy ") ||
    str_starts_with($text, ".تنظیم دشمن ")
) {

    $targetUser = null;

    /*
    ====================
    REPLY MODE
    ====================
    */

    if (isset($message["reply_to_message"])) {

        $targetUser = $message["reply_to_message"]["from"];

    } else {

        /*
        ====================
        USERNAME / ID MODE
        ====================
        */

        if (str_starts_with($text, ".setenemy")) {

            $target = trim(
                substr($text, strlen(".setenemy"))
            );

        } else {

            $target = trim(
                substr($text, strlen(".تنظیم دشمن"))
            );
        }


        if ($target == "") {

            adminMessage(
                $chat_id,
                "❌ روی پیام شخص ریپلای کن یا یوزرنیم/آیدی بده.\n\nمثال:\n.setenemy @username\n.setenemy 123456789"
            );

            return;
        }


        /*
        ====================
        CLEAN USERNAME
        ====================
        */

        if (str_starts_with($target, "@")) {

            $target = $target;

        } elseif (is_numeric($target)) {

            $target = (string)$target;

        } else {

            /*
            اگر بدون @ یوزرنیم وارد شد
            */

            $target = "@".$target;
        }


        /*
        ====================
        GET USER
        ====================
        */

        $targetUser = getTelegramUser($target);


        if (!$targetUser) {

            adminMessage(
                $chat_id,
                "❌ کاربر پیدا نشد.\n\nیوزرنیم یا آیدی را بررسی کن."
            );

            return;
        }
    }


    /*
    ====================
    USER INFO
    ====================
    */

    $user_id = $targetUser["id"];

    $username = $targetUser["username"] ?? "";

    $first_name = $targetUser["first_name"] ?? "Unknown";

    $added_by = $message["from"]["id"];


    /*
    ====================
    CHECK EXIST
    ====================
    */

    if (enemyExists($user_id)) {

        adminMessage(
            $chat_id,
            "⚠️ این شخص قبلاً ثبت شده.\n\n👤 {$first_name}\n🆔 {$user_id}"
        );

        return;
    }


    /*
    ====================
    ADD ENEMY
    ====================
    */

    addEnemy(
        $user_id,
        $username,
        $first_name,
        $added_by
    );


    /*
    ====================
    SUCCESS
    ====================
    */

    $displayUsername = !empty($username)
        ? "@".$username
        : "-";


    adminMessageAndDeleteCommand(
        $chat_id,
        "✅ دشمن ثبت شد.\n\n".
        "👤 {$first_name}\n".
        "🔗 {$displayUsername}\n".
        "🆔 {$user_id}",
        $message_id
    );


    return;
}
  
  
  
/*  
====================  
SET ENEMY DELAY  
====================  
*/  
  
if (  
    str_starts_with($text, ".setenemy delay") ||  
    str_starts_with($text, ".تنظیم دشمن دیلی")  
) {  
  
  
    if (!isset($message["reply_to_message"])) {  
  
        adminMessage(  
            $chat_id,  
            "❌ روی پیام شخص موردنظر ریپلای کن."  
        );  
  
        return;  
    }  
  
  
    $delay = trim(  
        str_replace(  
            ".setenemy delay",  
            "",  
            $text  
        )  
    );  
  
  
    if (!is_numeric($delay)) {  
  
        adminMessage(  
            $chat_id,  
            "❌ عدد وارد کن."  
        );  
  
        return;  
    }  
  
  
    $delay = max(0,(int)$delay);  
  
  
    $target = $message["reply_to_message"]["from"];  
  
  
    $user_id = $target["id"];  
    $username = $target["username"] ?? "";  
    $first_name = $target["first_name"] ?? "Unknown";  
    $added_by = $message["from"]["id"];  
  
  
    if(!isEnemy($user_id)){  
  
        addEnemy(  
            $user_id,  
            $username,  
            $first_name,  
            $added_by  
        );  
  
    }  
  
  
    setEnemyDelay(  
        $user_id,  
        $delay  
    );  
  
  
    adminMessageAndDeleteCommand(  
        $chat_id,  
        "✅ Delay تنظیم شد روی {$delay} ثانیه.",
        $message_id
    );  
  
  
    return;  
}  
  
/*  
====================  
ENEMY DELAY  
====================  
*/  
  
if (  
    str_starts_with($text, ".enemy delay") ||  
    str_starts_with($text, ".دیلی دشمن")  
) {  
  
  
    if (!isset($message["reply_to_message"])) {  
  
        adminMessage(  
            $chat_id,  
            "❌ روی پیام دشمن ریپلای کن."  
        );  
  
        return;  
    }  
  
  
    $delay = trim(  
        str_replace(  
            ".enemy delay",  
            "",  
            $text  
        )  
    );  
  
  
    if (!is_numeric($delay)) {  
  
        adminMessage(  
            $chat_id,  
            "❌ عدد وارد کن."  
        );  
  
        return;  
    }  
  
  
    $delay = max(0,(int)$delay);  
  
  
    $user_id = $message["reply_to_message"]["from"]["id"];  
  
  
    if(!isEnemy($user_id)){  
  
        adminMessage(  
            $chat_id,  
            "❌ این شخص دشمن نیست."  
        );  
  
        return;  
    }  
  
  
    setEnemyDelay(  
        $user_id,  
        $delay  
    );  
  
  
    adminMessageAndDeleteCommand(  
        $chat_id,  
        "✅ Delay تنظیم شد روی {$delay} ثانیه.",
        $message_id
    );  
  
  
    return;  
}  
  
  
  
/*  
====================  
ENEMY INFO  
====================  
*/  
  
if(  
    $text == ".enemy info" ||  
    $text == ".اطلاعات دشمن"  
){  
  
  
    if(!isset($message["reply_to_message"])){  
  
        adminMessage(  
            $chat_id,  
            "❌ روی پیام دشمن ریپلای کن."  
        );  
  
        return;  
    }  
  
  
    $user_id = $message["reply_to_message"]["from"]["id"];  
  
  
    $enemy = getEnemy($user_id);  
  
  
    if(!$enemy){  
  
        adminMessage(  
            $chat_id,  
            "❌ این شخص دشمن نیست."  
        );  
  
        return;  
    }  
  
  
    $status =  
    ($enemy["enabled"] ?? 1)  
    ? "🟢 ON"  
    : "🔴 OFF";  
  
  
    $username =  
    !empty($enemy["username"])  
    ? "@".$enemy["username"]  
    : "-";  
  
  
    $msg =  
"👤 Name : {$enemy["first_name"]}  
  
🆔 ID : {$enemy["user_id"]}  
  
👤 Username : {$username}  
  
⚡ Status : {$status}  
  
⏱ Delay : {$enemy["delay"]} sec  
  
💬 Replies : {$enemy["reply_count"]}  
  
📅 Added :  
".formatDateTime($enemy["created_at"])."  
  
🕒 Last Reply :  
".formatDateTime($enemy["last_reply"]);  
  
  
  
    // این یکی عمداً پاک نمی‌شود  
    bot("sendMessage",[  
        "chat_id"=>$chat_id,  
        "text"=>$msg  
    ]);  
  
  
    return;  
}  
  
  
  
/*  
====================  
ENEMY ON  
====================  
*/  
  
if(  
    $text == ".enemy on" ||  
    $text == ".روشن کردن دشمن"  
){  
  
  
    if(!isset($message["reply_to_message"])){  
  
        adminMessage(  
            $chat_id,  
            "❌ روی پیام دشمن ریپلای کن."  
        );  
  
        return;  
    }  
  
  
    $user_id =  
    $message["reply_to_message"]["from"]["id"];  
  
  
    if(!isEnemy($user_id)){  
  
        adminMessage(  
            $chat_id,  
            "❌ این شخص دشمن نیست."  
        );  
  
        return;  
    }  
  
  
    setEnemyEnabled(  
        $user_id,  
        1  
    );  
  
  
    adminMessageAndDeleteCommand(  
        $chat_id,  
        "🟢 Enemy Enabled",
        $message_id
    );  
  
  
    return;  
}  
  
  
  
/*  
====================  
ENEMY OFF  
====================  
*/  
  
if(  
    $text == ".enemy off" ||  
    $text == ".خاموش کردن دشمن"  
){  
  
  
    if(!isset($message["reply_to_message"])){  
  
        adminMessage(  
            $chat_id,  
            "❌ روی پیام دشمن ریپلای کن."  
        );  
  
        return;  
    }  
  
  
    $user_id =  
    $message["reply_to_message"]["from"]["id"];  
  
  
    if(!isEnemy($user_id)){  
  
        adminMessage(  
            $chat_id,  
            "❌ این شخص دشمن نیست."  
        );  
  
        return;  
    }  
  
  
    setEnemyEnabled(  
        $user_id,  
        0  
    );  
  
  
    adminMessageAndDeleteCommand(  
        $chat_id,  
        "🔴 Enemy Disabled",
        $message_id
    );  
  
  
    return;  
}  
  
  
  
/*  
====================  
ENEMY SYSTEM ON  
====================  
*/  
  
if(  
    $text == ".enemy system on" ||  
    $text == ".سیستم دشمن روشن"  
){  
  
  
    setEnemySystem(1);  
  
  
    adminMessageAndDeleteCommand(  
        $chat_id,  
        "🟢 Enemy System Enabled",
        $message_id
    );  
  
  
    return;  
}  
  
  
  
/*  
====================  
ENEMY SYSTEM OFF  
====================  
*/  
  
if(  
    $text == ".enemy system off" ||  
    $text == ".سیستم دشمن خاموش"  
){  
  
  
    setEnemySystem(0);  
  
  
    adminMessageAndDeleteCommand(  
        $chat_id,  
        "🔴 Enemy System Disabled",
        $message_id
    );  
  
  
    return;  
}  
  
/*  
====================  
ENEMY LIST  
====================  
*/  
  
if (  
    $text == ".enemy list" ||  
    $text == ".لیست دشمنان"  
) {  
  
  
    $enemies = getEnemies();  
  
  
    if(!$enemies){  
  
        adminMessage(  
            $chat_id,  
            "❌ هیچ دشمنی ثبت نشده."  
        );  
  
        return;  
    }  
  
  
    $msg = "📋 Enemy List\n\n";  
  
  
    foreach($enemies as $i=>$enemy){  
  
        $num = $i + 1;  
  
        $msg .= "{$num}. ".$enemy["first_name"]."\n";  
        $msg .= "🆔 ".$enemy["user_id"]."\n\n";  
  
    }  
  
  
    // لیست عمداً پاک نمی‌شود  
    bot("sendMessage",[  
        "chat_id"=>$chat_id,  
        "text"=>$msg  
    ]);  
  
  
    return;  
}  
  
  
  
/*  
====================  
REMOVE ENEMY  
====================  
*/  
  
if (  
    $text == ".unenemy" ||  
    $text == ".حذف دشمن"  
) {  
  
  
    if(!isset($message["reply_to_message"])){  
  
        adminMessage(  
            $chat_id,  
            "❌ روی پیام دشمن ریپلای کن."  
        );  
  
        return;  
    }  
  
  
    $user_id =  
    $message["reply_to_message"]["from"]["id"];  
  
  
    if(!isEnemy($user_id)){  
  
        adminMessage(  
            $chat_id,  
            "❌ این شخص در لیست دشمنان نیست."  
        );  
  
        return;  
    }  
  
  
    removeEnemy($user_id);  
  
  
    adminMessageAndDeleteCommand(  
        $chat_id,  
        "✅ دشمن حذف شد.",
        $message_id
    );  
  
  
    return;  
}  
  
  
  
/*  
====================  
CLEAR ENEMIES  
====================  
*/  
  
if (  
    $text == ".enemy clear" ||  
    $text == ".پاکسازی دشمنان"  
) {  
  
  
    clearEnemies();  
  
  
    adminMessageAndDeleteCommand(  
        $chat_id,  
        "✅ Enemy list cleared.",
        $message_id
    );  
  
  
    return;  
}  
  
  
  
/*  
====================  
SYSTEM ON  
====================  
*/  
  
if (  
    $text == ".system on" ||  
    $text == ".سیستم روشن"  
) {  
  
  
    setSystem(1);  
  
  
    adminMessageAndDeleteCommand(  
        $chat_id,  
        "✅ Attacker Enabled",
        $message_id
    );  
  
  
    return;  
}  
  
  
  
/*  
====================  
SYSTEM OFF  
====================  
*/  
  
if (  
    $text == ".system off" ||  
    $text == ".سیستم خاموش"  
) {  
  
  
    setSystem(0);  
  
  
    adminMessageAndDeleteCommand(  
        $chat_id,  
        "⛔ Attacker Disabled",
        $message_id
    );  
  
  
    return;  
}  


/*
====================
PING
====================
*/

if ($text == ".پینگ" || $text == ".ping") {

    $start = microtime(true);

    $msg = bot("sendMessage", [
        "chat_id" => $chat_id,
        "reply_to_message_id" => $message_id,
        "text" => "⚡ Ping » ..."
    ]);

    $ping = round((microtime(true) - $start) * 1000);

    bot("editMessageText", [
        "chat_id" => $chat_id,
        "message_id" => $msg["result"]["message_id"],
        "text" => "⚡ Ping » {$ping} ms"
    ]);

    return;
}
  
  
/*
====================
SPAM SYSTEM
====================
*/

if(
    str_starts_with($text, ".spam") ||
    str_starts_with($text, ".اسپم")
){

    $cmd = str_starts_with($text, ".spam")
        ? ".spam"
        : ".اسپم";


    $args = trim(
        str_replace(
            $cmd,
            "",
            $text
        )
    );


    $enemyMode = false;


    /*
    ====================
    ENEMY MODE
    ====================
    */

    if(
        str_starts_with($args, "enemy") ||
        str_starts_with($args, "دشمن")
    ){

        $enemyMode = true;


        if(!isset($message["reply_to_message"])){

            adminMessage(
                $chat_id,
                "❌ برای اسپم دشمن روی پیام ریپلای کن."
            );

            return;
        }


        $args = trim(
            preg_replace(
                '/^(enemy|دشمن)\s*/',
                "",
                $args
            )
        );
    }


    /*
    ====================
    ARGUMENTS
    ====================
    */

    $parts = preg_split(
        '/\s+/',
        $args,
        2
    );


    if(
        count($parts) < 2 ||
        !is_numeric($parts[0])
    ){

        adminMessage(
            $chat_id,
            "❌ مثال:\n.spam 20 hi\n.spam enemy 20 hi"
        );

        return;
    }


    $count = min(
        (int)$parts[0],
        100
    );


    $spamText = $parts[1];


    /*
    ====================
    PRESERVE MENTIONS (text_mention / mention)
    ====================

    وقتی ادمین @ می‌زنه و شخص بدون یوزرنیم (مثل Alucard) رو انتخاب می‌کنه،
    Telegram تو message.entities یک text_mention با user.id می‌فرسته.
    خود message.text فقط "Alucard" رو به صورت متن خالی داره.

    messageSubstringToHtml:
    - position spamText داخل message.text کامل (UTF-16) رو پیدا می‌کنه
    - entity های داخل بازه رو فیلتر و شیفت می‌ده
    - HTML برمی‌گردونه + flag استفاده از parse_mode
    */

    $fullText    = $message["text"] ?? "";
    $rawEntities = $message["entities"] ?? [];

    $extracted = messageSubstringToHtml($fullText, $rawEntities, $spamText);

    $spamFinal = $extracted["html"];
    $useHtml   = $extracted["useHtml"];


    /*
    ====================
    REPLY TARGET
    ====================
    */

    $replyTo = null;


    if($enemyMode){

        $replyTo =
            $message["reply_to_message"]["message_id"];
    }


    /*
    ====================
    DELETE COMMAND
    ====================
    */

    bot("deleteMessage",[
        "chat_id" => $chat_id,
        "message_id" => $message_id
    ]);


    /*
    ====================
    SEND SPAM
    ====================
    */

    $operationLock = acquireLongOperationLock();
    if($operationLock === false){
        adminMessage($chat_id, "⏳ یک عملیات طولانی دیگر در حال اجراست. ابتدا آن را متوقف کن.");
        return;
    }
    clearLongOperationStop();

    for($i = 0; $i < $count; $i++){

        if(isLongOperationStopRequested()){
            break;
        }

        $data = [
            "chat_id" => $chat_id,
            "text" => $spamFinal
        ];

        if($useHtml){
            $data["parse_mode"]              = "HTML";
            $data["disable_web_page_preview"] = true;
        }


        if($replyTo !== null){

            $data["reply_to_message_id"] = $replyTo;
        }


        bot(
            "sendMessage",
            $data
        );

    }


    releaseLongOperationLock($operationLock);

    return;
}
  
  
/*
====================
REPLAY ENEMY
====================
*/

if(
    str_starts_with($text, ".replay") ||
    str_starts_with($text, ".تکرار دشمن")
){

    if(!isset($message["reply_to_message"])){

        adminMessage(
            $chat_id,
            "❌ روی پیام دشمن ریپلای کن."
        );

        return;
    }


    $cmd = str_starts_with($text, ".replay")
        ? ".replay"
        : ".تکرار دشمن";


    $count = trim(
        str_replace(
            $cmd,
            "",
            $text
        )
    );


    if(!is_numeric($count)){

        adminMessage(
            $chat_id,
            "❌ مثال:\n.replay 10"
        );

        return;
    }


    $count = min(
        (int)$count,
        50
    );


    /*
    ====================
    DELETE COMMAND
    ====================
    */

    bot("deleteMessage",[
        "chat_id"=>$chat_id,
        "message_id"=>$message_id
    ]);


    /*
    ====================
    SEND REPLIES
    ====================
    */

    $operationLock = acquireLongOperationLock();
    if($operationLock === false){
        adminMessage($chat_id, "⏳ یک عملیات طولانی دیگر در حال اجراست. ابتدا آن را متوقف کن.");
        return;
    }
    clearLongOperationStop();

    for($i = 0; $i < $count; $i++){

        if(isLongOperationStopRequested()){
            break;
        }

        $replyText = getRandomEnemyText();


        if(!$replyText){
            break;
        }


        bot("sendMessage",[
            "chat_id"=>$chat_id,
            "text"=>$replyText,
            "parse_mode"=>"HTML",
            "disable_web_page_preview"=>true,
            "reply_to_message_id" =>
                $message["reply_to_message"]["message_id"]
        ]);

    }


    releaseLongOperationLock($operationLock);

    return;
}


?>
  
  
?>