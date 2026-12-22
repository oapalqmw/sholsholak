<?php  
  
$message = $update["message"] ?? null;  
  
if (!$message) {  
    return;  
}  
  
$text = trim($message["text"] ?? "");

$chat_id = $message["chat"]["id"];

$message_id = $message["message_id"];


if (($text === "/start" || str_starts_with($text, "/start ")) && ($message["chat"]["type"] ?? "") === "private") {

    $greetName = trim($message["from"]["first_name"] ?? "");
    bot("sendMessage", [
        "chat_id" => $chat_id,
        "text" =>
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
        "parse_mode" => "HTML",
        "reply_markup" => json_encode([
            "inline_keyboard" => [
                [
                    [
                        // Bot API 9.4 (9 Feb 2026): real button colors.
                        // "success" = green. Older clients show it plain.
                        "text" => "HELP",
                        "callback_data" => "help_main",
                        "style" => "success"
                    ]
                ],
                [
                    [
                        // Opens the mini app via the bot's own t.me link
                        // (t.me/<bot>?startapp) — Telegram opens the Mini
                        // App itself, so the server domain never shows
                        // to users. "primary" = blue.
                        "text" => "Mini App",
                        "url" => "https://t.me/teror6449bot?startapp",
                        "style" => "primary"
                    ]
                ]
            ]
        ])
    ]);

    return;
}

if(!isAdmin($message["from"]["id"] ?? 0)){  
    return;  
}  
  
  
// All command handlers in this file use dot-prefixed commands.
// Ignore ordinary messages before touching SQLite.
/*
====================
START / WELCOME (admin only)
====================
*/


if ($text === "" || $text[0] !== ".") {
    return;
}

// Per-admin command permissions (mini app toggles). Non-owner
// admins without the permission for this command's section get a
// denial and the command never runs. Owners and commands with no
// permission key pass through.
if (!enforceCommandPermission($text, $message["from"]["id"] ?? 0, $chat_id)) {
    return;
}

/*
====================
EMERGENCY STOP
====================
*/

if($text === ".stop" || $text === ".لغو") {
    // Edit 19: operations are per-chat now. In a group this
    // stops only that group's operation; from a private chat
    // (no group context) it stops every running operation.
    if ($chat_id < 0) {
        requestLongOperationStop($chat_id);
        adminMessage($chat_id, "⛔ درخواست توقف ثبت شد. عملیات این گپ در اولین نقطهٔ امن متوقف می‌شود.");
    } else {
        requestLongOperationStop();
        adminMessage($chat_id, "⛔ درخواست توقف ثبت شد. همهٔ عملیات‌های در حال اجرا در اولین نقطهٔ امن متوقف می‌شوند.");
    }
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
SET / UNSET ENEMY-ALL (Edit 112)
====================

.تنظیم دشمن همه — every entered attacker (main bot + relay
tokens) replies to EACH message of this enemy, each with its
own rotating enemy_texts text (reply.php). Target exactly like
.تنظیم دشمن: reply to their message, or @username / id after
the command. On a non-enemy it creates the enemy + all-mode;
on a normal enemy it just switches the mode on; an unknown
@username is stored pending with the mode and keeps it when
the pending row migrates (migratePendingUser).

.حذف دشمن همه — removes ONLY the all-mode; the enemy stays a
normal (one-sender rotation) enemy. Must run BEFORE the plain
.تنظیم دشمن handler below, which would otherwise read «همه»
as a username target.
*/

if (
    $text == ".تنظیم دشمن همه" ||
    str_starts_with($text, ".تنظیم دشمن همه ") ||
    $text == ".حذف دشمن همه" ||
    str_starts_with($text, ".حذف دشمن همه ")
) {

    $allOn112 = str_starts_with($text, ".تنظیم دشمن همه");
    $allCmd112 = $allOn112 ? ".تنظیم دشمن همه" : ".حذف دشمن همه";
    $targetUser = null;

    if (isset($message["reply_to_message"])) {

        $targetUser = $message["reply_to_message"]["from"];

    } else {

        $target = trim(substr($text, strlen($allCmd112)));

        if ($target == "") {
            adminMessage(
                $chat_id,
                "❌ روی پیام شخص ریپلای کن یا یوزرنیم/آیدی بده.\n\nمثال:\n{$allCmd112} @username\n{$allCmd112} 123456789"
            );
            return;
        }

        if (!str_starts_with($target, "@") && !is_numeric($target)) {
            $target = "@".$target;
        }

        $resolved = resolveTargetUser($target);
        if (!$resolved) {
            adminMessage($chat_id, "❌ یوزرنیم یا آیدی رو بده.");
            return;
        }

        if ($resolved["kind"] === "username") {
            $pendName = $resolved["username"];
            // A real enemy row may already carry this username even
            // though Telegram/known_users could not resolve it now.
            $byName112 = getEnemyByUsername($pendName);
            if ($byName112) {
                $targetUser = ["id" => $byName112["user_id"], "username" => $byName112["username"] ?? $pendName, "first_name" => $byName112["first_name"] ?? "Unknown"];
            } else {
                $pend112 = getPendingEnemy($pendName);
                if ($allOn112) {
                    if ($pend112 && !empty($pend112["all_attackers"])) {
                        adminMessage($chat_id, "⚠️ @{$pendName} قبلاً به‌عنوان «دشمن همه» در انتظار ثبت شده.");
                        return;
                    }
                    if ($pend112) {
                        setPendingEnemyAllAttackers($pendName, 1);
                    } else {
                        addPendingUser("enemy", $pendName, $message["from"]["id"], 1);
                    }
                    adminMessageAndDeleteCommand(
                        $chat_id,
                        "⏳ @{$pendName} به‌عنوان «دشمن همه» در انتظار ثبت شد.\n\nربات هنوز آیدی عددیش رو نمی‌دونه — به محض اینکه کاربر با ربات کار کنه، دشمن می‌شه و همه‌ی اتکرها به هر پیامش جواب می‌دن.",
                        $message_id
                    );
                    return;
                }
                if (!$pend112) {
                    adminMessage($chat_id, "❌ این شخص در لیست دشمنان نیست.");
                    return;
                }
                if (empty($pend112["all_attackers"])) {
                    adminMessage($chat_id, "⚠️ حالت «همه» برای @{$pendName} فعال نیست — دشمن در انتظارِ معمولی موند.");
                    return;
                }
                setPendingEnemyAllAttackers($pendName, 0);
                adminMessageAndDeleteCommand(
                    $chat_id,
                    "✅ حالت «همه» برای @{$pendName} حذف شد — دشمن در انتظارِ معمولی موند.",
                    $message_id
                );
                return;
            }
        } else {
            $targetUser = ["id" => $resolved["id"], "username" => $resolved["username"], "first_name" => $resolved["first_name"]];
        }
    }

    $user_id = $targetUser["id"];
    $username = $targetUser["username"] ?? "";
    $first_name = $targetUser["first_name"] ?? "Unknown";
    $added_by = $message["from"]["id"];
    $existing112 = enemyExists($user_id);
    $displayUsername = !empty($username) ? "@".$username : "-";

    if ($allOn112) {
        if ($existing112 && !empty($existing112["all_attackers"])) {
            adminMessage(
                $chat_id,
                "⚠️ حالت «همه» قبلاً برای این شخص فعاله.\n\n👤 {$first_name}\n🆔 {$user_id}"
            );
            return;
        }
        if ($existing112) {
            setEnemyAllAttackers($user_id, 1);
            $msg112 = "✅ حالت «دشمن همه» فعال شد.\n\n".
                "👤 {$first_name}\n".
                "🔗 {$displayUsername}\n".
                "🆔 {$user_id}\n\n".
                "از این به بعد همه‌ی اتکرها (اصلی + رله‌ها) به هر پیامش جواب می‌دن.";
        } else {
            addEnemy($user_id, $username, $first_name, $added_by, 1);
            $msg112 = "✅ دشمن ثبت شد و حالت «همه» براش فعال شد.\n\n".
                "👤 {$first_name}\n".
                "🔗 {$displayUsername}\n".
                "🆔 {$user_id}\n\n".
                "همه‌ی اتکرها (اصلی + رله‌ها) به هر پیامش جواب می‌دن.";
        }
        adminMessageAndDeleteCommand($chat_id, $msg112, $message_id);
        return;
    }

    // .حذف دشمن همه — all-mode off only, enemy stays normal.
    if (!$existing112) {
        adminMessage($chat_id, "❌ این شخص در لیست دشمنان نیست.");
        return;
    }
    if (empty($existing112["all_attackers"])) {
        adminMessage(
            $chat_id,
            "⚠️ حالت «همه» برای این شخص فعال نیست — دشمن معمولی موند.\n\n👤 {$first_name}\n🆔 {$user_id}"
        );
        return;
    }
    setEnemyAllAttackers($user_id, 0);
    adminMessageAndDeleteCommand(
        $chat_id,
        "✅ حالت «همه» حذف شد — دشمن معمولی موند و جواب‌ها دوباره نوبتی (هر پیام یه اتکر) می‌شن.\n\n".
        "👤 {$first_name}\n".
        "🔗 {$displayUsername}\n".
        "🆔 {$user_id}",
        $message_id
    );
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

        $resolved = resolveTargetUser($target);
        if (!$resolved) {
            adminMessage($chat_id, "❌ یوزرنیم یا آیدی رو بده.");
            return;
        }
        if ($resolved["kind"] === "username") {
            $pendName = $resolved["username"];
            if (pendingUserExists("enemy", $pendName)) {
                adminMessage($chat_id, "⚠️ @{$pendName} قبلاً به‌عنوان دشمن در انتظار ثبت شده.");
                return;
            }
            addPendingUser("enemy", $pendName, $message["from"]["id"]);
            adminMessageAndDeleteCommand(
                $chat_id,
                "⏳ @{$pendName} به‌عنوان دشمن در انتظار ثبت شد.\n\nربات هنوز آیدی عددیش رو نمی‌دونه — به محض اینکه کاربر با ربات کار کنه (توی گروه دستور بزنه یا مینی اپ رو باز کنه)، دشمن می‌شه و جواب خودکار براش فعال می‌شه.",
                $message_id
            );
            return;
        }
        $targetUser = ["id" => $resolved["id"], "username" => $resolved["username"], "first_name" => $resolved["first_name"]];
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
  
👥 All Attackers : " . (!empty($enemy["all_attackers"]) ? "🟢 ON" : "🔴 OFF") . "  
  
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
SET ADMIN (owner only)
====================
*/

if (
    $text == ".setadmin" ||
    $text == ".تنظیم مدیر" ||
    str_starts_with($text, ".setadmin ") ||
    str_starts_with($text, ".تنظیم مدیر ")
) {

    if (!isOwner($message["from"]["id"] ?? 0)) {
        adminMessage($chat_id, "❌ فقط اونر می‌تونه مدیر تنظیم کنه.");
        return;
    }

    $targetUser = null;

    if (isset($message["reply_to_message"])) {

        $targetUser = $message["reply_to_message"]["from"];

    } else {

        if (str_starts_with($text, ".setadmin")) {
            $target = trim(substr($text, strlen(".setadmin")));
        } else {
            $target = trim(substr($text, strlen(".تنظیم مدیر")));
        }

        if ($target == "") {
            adminMessage(
                $chat_id,
                "❌ روی پیام شخص ریپلای کن یا یوزرنیم/آیدی بده.\n\nمثال:\n.setadmin @username\n.setadmin 123456789"
            );
            return;
        }

        if (str_starts_with($target, "@")) {
            $target = $target;
        } elseif (is_numeric($target)) {
            $target = (string)$target;
        } else {
            $target = "@".$target;
        }

        $resolved = resolveTargetUser($target);
        if (!$resolved) {
            adminMessage($chat_id, "❌ یوزرنیم یا آیدی رو بده.");
            return;
        }
        if ($resolved["kind"] === "username") {
            $pendName = $resolved["username"];
            if (pendingUserExists("admin", $pendName)) {
                adminMessage($chat_id, "⚠️ @{$pendName} قبلاً به‌عنوان مدیر در انتظار ثبت شده.");
                return;
            }
            addPendingUser("admin", $pendName, $message["from"]["id"]);
            adminMessageAndDeleteCommand(
                $chat_id,
                "⏳ @{$pendName} به‌عنوان مدیر در انتظار ثبت شد.\n\nربات هنوز آیدی عددیش رو نمی‌دونه — به محض اینکه کاربر با ربات کار کنه (توی گروه دستور بزنه یا مینی اپ رو باز کنه)، مدیر می‌شه. تا اون موقع هم اگه دستوری بزنه قبول می‌شه.",
                $message_id
            );
            return;
        }
        $targetUser = ["id" => $resolved["id"], "username" => $resolved["username"], "first_name" => $resolved["first_name"]];
    }

    $user_id = $targetUser["id"];
    $username = $targetUser["username"] ?? "";
    $first_name = $targetUser["first_name"] ?? "Unknown";

    if ((int)$user_id === (int)OWNER_ID) {
        adminMessage($chat_id, "👑 این شخص خودش اونره.");
        return;
    }

    if (adminExists($user_id)) {
        adminMessage(
            $chat_id,
            "⚠️ این شخص قبلاً مدیره.\n\n👤 {$first_name}\n🆔 {$user_id}"
        );
        return;
    }

    addAdmin(
        $user_id,
        $username,
        $first_name,
        $message["from"]["id"]
    );

    $displayUsername = !empty($username)
        ? "@".$username
        : "-";

    adminMessageAndDeleteCommand(
        $chat_id,
        "✅ مدیر ثبت شد.\n\n".
        "👤 {$first_name}\n".
        "🔗 {$displayUsername}\n".
        "🆔 {$user_id}",
        $message_id
    );

    return;
}



/*
====================
DELETE ADMIN (owner only)
====================
*/

if (
    $text == ".deladmin" ||
    $text == ".حذف مدیر" ||
    str_starts_with($text, ".deladmin ") ||
    str_starts_with($text, ".حذف مدیر ")
) {

    if (!isOwner($message["from"]["id"] ?? 0)) {
        adminMessage($chat_id, "❌ فقط اونر می‌تونه مدیر حذف کنه.");
        return;
    }

    $targetUser = null;

    if (isset($message["reply_to_message"])) {

        $targetUser = $message["reply_to_message"]["from"];

    } else {

        if (str_starts_with($text, ".deladmin")) {
            $target = trim(substr($text, strlen(".deladmin")));
        } else {
            $target = trim(substr($text, strlen(".حذف مدیر")));
        }

        if ($target == "") {
            adminMessage(
                $chat_id,
                "❌ روی پیام شخص ریپلای کن یا یوزرنیم/آیدی بده.\n\nمثال:\n.deladmin @username\n.deladmin 123456789"
            );
            return;
        }

        if (str_starts_with($target, "@")) {
            $target = $target;
        } elseif (is_numeric($target)) {
            $target = (string)$target;
        } else {
            $target = "@".$target;
        }

        $resolved = resolveTargetUser($target);
        if (!$resolved) {
            adminMessage($chat_id, "❌ یوزرنیم یا آیدی رو بده.");
            return;
        }
        if ($resolved["kind"] === "username") {
            $pendName = $resolved["username"];
            if (!pendingUserExists("admin", $pendName)) {
                adminMessage($chat_id, "⚠️ @{$pendName} مدیر نیست.");
                return;
            }
            removePendingUser("admin", $pendName);
            adminMessageAndDeleteCommand($chat_id, "✅ مدیر در انتظار حذف شد: @{$pendName}", $message_id);
            return;
        }
        $targetUser = ["id" => $resolved["id"], "username" => $resolved["username"], "first_name" => $resolved["first_name"]];
    }

    $user_id = $targetUser["id"];
    $username = $targetUser["username"] ?? "";
    $first_name = $targetUser["first_name"] ?? "Unknown";

    if ((int)$user_id === (int)OWNER_ID) {
        adminMessage($chat_id, "❌ نمی‌تونی اونر رو حذف کنی.");
        return;
    }

    if (!adminExists($user_id)) {
        adminMessage(
            $chat_id,
            "⚠️ این شخص مدیر نیست.\n\n👤 {$first_name}\n🆔 {$user_id}"
        );
        return;
    }

    removeAdmin($user_id);

    $displayUsername = !empty($username)
        ? "@".$username
        : "-";

    adminMessageAndDeleteCommand(
        $chat_id,
        "✅ مدیر حذف شد.\n\n".
        "👤 {$first_name}\n".
        "🔗 {$displayUsername}\n".
        "🆔 {$user_id}",
        $message_id
    );

    return;
}



/*
====================
LIST ADMINS
====================
*/

/*
====================
DELETE ALL ADMINS (owner only)
====================
*/

if ($text == ".deladmins" || $text == ".حذف مدیران") {

    if (!isOwner($message["from"]["id"] ?? 0)) {
        adminMessage($chat_id, "❌ فقط اونر می‌تونه همه مدیران رو حذف کنه.");
        return;
    }

    $deleted = deleteAllAdmins();

    adminMessage(
        $chat_id,
        "✅ همه مدیران حذف شدند.\n\n🗑️ تعداد: {$deleted}\n\n(اونر و مدیران ثابت سر جاشون هستن.)"
    );

    return;
}



/*
====================
LIST ADMINS
====================
*/

if ($text == ".admins" || $text == ".مدیران") {

    $admins = getAdmins();
    $pendAdmins = getPendingUsers("admin");

    $lines = [];
    $lines[] = "👑 اونر:\n🆔 " . OWNER_ID;

    if (!$admins && !$pendAdmins) {
        $lines[] = "\n— مدیر دیگه‌ای ثبت نشده.";
    } else {
        $lines[] = "";
        foreach ($admins as $admin) {
            $name = $admin["first_name"] ?? "Unknown";
            $uname = !empty($admin["username"]) ? " @" . $admin["username"] : "";
            $lines[] = "👤 {$name}{$uname}\n🆔 {$admin["user_id"]}";
        }
        foreach ($pendAdmins as $pa) {
            $lines[] = "⏳ @" . $pa["username"] . "\n(در انتظار — به محض اینکه کاربر با ربات کار کنه ثبت نهایی می‌شه)";
        }
    }

    adminMessage(
        $chat_id,
        "👥 مدیران:\n\n" . implode("\n", $lines)
    );

    return;
}

/*
====================
SET OWNER (MAIN owner only)
Reply to someone (or @username/id) to give them full owner access:
settoken, testtokens, setadmin, panel settings, everything the
main owner can do. They are stored in the owners table.
====================
*/

if (
    $text == ".setowner" ||
    $text == ".تنظیم مالک" ||
    str_starts_with($text, ".setowner ") ||
    str_starts_with($text, ".تنظیم مالک ")
) {

    if (!isMainOwner($message["from"]["id"] ?? 0)) {
        adminMessage($chat_id, "❌ فقط اونر اصلی می‌تونه مالک تنظیم کنه.");
        return;
    }

    $targetUser = null;

    if (isset($message["reply_to_message"])) {

        $targetUser = $message["reply_to_message"]["from"];

    } else {

        if (str_starts_with($text, ".setowner")) {
            $target = trim(substr($text, strlen(".setowner")));
        } else {
            $target = trim(substr($text, strlen(".تنظیم مالک")));
        }

        if ($target == "") {
            adminMessage(
                $chat_id,
                "❌ روی پیام شخص ریپلای کن یا یوزرنیم/آیدی بده.\n\nمثال:\n.setowner @username\n.setowner 123456789"
            );
            return;
        }

        if (str_starts_with($target, "@")) {
            $target = $target;
        } elseif (is_numeric($target)) {
            $target = (string)$target;
        } else {
            $target = "@".$target;
        }

        $resolved = resolveTargetUser($target);
        if (!$resolved) {
            adminMessage($chat_id, "❌ یوزرنیم یا آیدی رو بده.");
            return;
        }
        if ($resolved["kind"] === "username") {
            $pendName = $resolved["username"];
            if (pendingUserExists("owner", $pendName)) {
                adminMessage($chat_id, "⚠️ @{$pendName} قبلاً به‌عنوان مالک در انتظار ثبت شده.");
                return;
            }
            addPendingUser("owner", $pendName, $message["from"]["id"]);
            adminMessageAndDeleteCommand(
                $chat_id,
                "⏳ @{$pendName} به‌عنوان مالک در انتظار ثبت شد.\n\nربات هنوز آیدی عددیش رو نمی‌دونه — به محض اینکه کاربر با ربات کار کنه (توی گروه دستور بزنه یا مینی اپ رو باز کنه)، مالک می‌شه. تا اون موقع هم اگه دستوری بزنه قبول می‌شه.",
                $message_id
            );
            return;
        }
        $targetUser = ["id" => $resolved["id"], "username" => $resolved["username"], "first_name" => $resolved["first_name"]];
    }

    $user_id = $targetUser["id"];
    $username = $targetUser["username"] ?? "";
    $first_name = $targetUser["first_name"] ?? "Unknown";

    if ((int)$user_id === (int)OWNER_ID) {
        adminMessage($chat_id, "👑 این شخص خودش اونر اصلیه.");
        return;
    }

    if (ownerExists($user_id)) {
        adminMessage(
            $chat_id,
            "⚠️ این شخص قبلاً مالکه.\n\n👤 {$first_name}\n🆔 {$user_id}"
        );
        return;
    }

    addOwner(
        $user_id,
        $username,
        $first_name,
        $message["from"]["id"]
    );

    $displayUsername = !empty($username)
        ? "@".$username
        : "-";

    adminMessageAndDeleteCommand(
        $chat_id,
        "✅ مالک ثبت شد.\n\n".
        "👤 {$first_name}\n".
        "🔗 {$displayUsername}\n".
        "🆔 {$user_id}\n\n".
        "👑 حالا همه دستورای اونر (ست توکن، تست توکن و...) واسش بازه.",
        $message_id
    );

    return;
}



/*
====================
DELETE OWNER (MAIN owner only)
====================
*/

if (
    $text == ".delowner" ||
    $text == ".حذف مالک" ||
    str_starts_with($text, ".delowner ") ||
    str_starts_with($text, ".حذف مالک ")
) {

    if (!isMainOwner($message["from"]["id"] ?? 0)) {
        adminMessage($chat_id, "❌ فقط اونر اصلی می‌تونه مالک حذف کنه.");
        return;
    }

    $targetUser = null;

    if (isset($message["reply_to_message"])) {

        $targetUser = $message["reply_to_message"]["from"];

    } else {

        if (str_starts_with($text, ".delowner")) {
            $target = trim(substr($text, strlen(".delowner")));
        } else {
            $target = trim(substr($text, strlen(".حذف مالک")));
        }

        if ($target == "") {
            adminMessage(
                $chat_id,
                "❌ روی پیام شخص ریپلای کن یا یوزرنیم/آیدی بده.\n\nمثال:\n.delowner @username\n.delowner 123456789"
            );
            return;
        }

        if (str_starts_with($target, "@")) {
            $target = $target;
        } elseif (is_numeric($target)) {
            $target = (string)$target;
        } else {
            $target = "@".$target;
        }

        $resolved = resolveTargetUser($target);
        if (!$resolved) {
            adminMessage($chat_id, "❌ یوزرنیم یا آیدی رو بده.");
            return;
        }
        if ($resolved["kind"] === "username") {
            $pendName = $resolved["username"];
            if (!pendingUserExists("owner", $pendName)) {
                adminMessage($chat_id, "⚠️ @{$pendName} مالک نیست.");
                return;
            }
            removePendingUser("owner", $pendName);
            adminMessageAndDeleteCommand($chat_id, "✅ مالک در انتظار حذف شد: @{$pendName}", $message_id);
            return;
        }
        $targetUser = ["id" => $resolved["id"], "username" => $resolved["username"], "first_name" => $resolved["first_name"]];
    }

    $user_id = $targetUser["id"];
    $username = $targetUser["username"] ?? "";
    $first_name = $targetUser["first_name"] ?? "Unknown";

    if ((int)$user_id === (int)OWNER_ID) {
        adminMessage($chat_id, "❌ نمی‌تونی اونر اصلی رو حذف کنی.");
        return;
    }

    if (!ownerExists($user_id)) {
        adminMessage(
            $chat_id,
            "⚠️ این شخص مالک نیست.\n\n👤 {$first_name}\n🆔 {$user_id}"
        );
        return;
    }

    removeOwner($user_id);

    $displayUsername = !empty($username)
        ? "@".$username
        : "-";

    adminMessageAndDeleteCommand(
        $chat_id,
        "✅ مالک حذف شد.\n\n".
        "👤 {$first_name}\n".
        "🔗 {$displayUsername}\n".
        "🆔 {$user_id}",
        $message_id
    );

    return;
}



/*
====================
LIST OWNERS
====================
*/

if ($text == ".owners" || $text == ".مالک ها" || $text == ".مالک‌ها") {

    if (!isOwner($message["from"]["id"] ?? 0)) {
        adminMessage($chat_id, "❌ فقط اونر می‌تونه مالک‌ها رو ببینه.");
        return;
    }

    $owners = getAllOwners();
    $pendOwners = getPendingUsers("owner");

    $lines = [];
    $lines[] = "👑 اونر اصلی:\n🆔 " . OWNER_ID;

    if (!$owners && !$pendOwners) {
        $lines[] = "\n— مالک دیگه‌ای ثبت نشده.";
    } else {
        $lines[] = "";
        foreach ($owners as $owner) {
            $name = $owner["first_name"] ?? "Unknown";
            $uname = !empty($owner["username"]) ? " @" . $owner["username"] : "";
            $lines[] = "👤 {$name}{$uname}\n🆔 {$owner["user_id"]}";
        }
        foreach ($pendOwners as $po) {
            $lines[] = "⏳ @" . $po["username"] . "\n(در انتظار — به محض اینکه کاربر با ربات کار کنه ثبت نهایی می‌شه)";
        }
    }

    adminMessage(
        $chat_id,
        "👑 مالک‌ها:\n\n" . implode("\n", $lines)
    );

    return;
}




/*
====================
SET TOKEN (owner only, max 10)
====================
*/

if (
    str_starts_with($text, ".settoken") ||
    str_starts_with($text, ".ست توکن")
) {

    if (!isOwner($message["from"]["id"] ?? 0)) {
        adminMessage($chat_id, "❌ فقط اونر می‌تونه توکن ست کنه.");
        return;
    }

    if (str_starts_with($text, ".settoken")) {
        $token = trim(substr($text, strlen(".settoken")));
    } else {
        $token = trim(substr($text, strlen(".ست توکن")));
    }

    $token = preg_replace('/\s+/', '', $token);

    if ($token === "") {

        // Batch mode: reply to a message with tokens, one per line,
        // and send .settoken / .ست توکن on the reply.
        // Tokens are set one by one with 5s gaps to avoid limits.
        $replyText = trim($message["reply_to_message"]["text"] ?? "");

        if ($replyText === "") {
            adminMessage(
                $chat_id,
                "❌ توکن رو بده.\n\nمثال:\n.settoken 123456:ABC-DEF1234ghIkl-zyx57W2v1u123ew11\n\nیا چند توکن رو زیر هم بنویس، روی پیام ریپلای کن و .ست توکن رو بفرست."
            );
            return;
        }

        $lines = preg_split('/\r\n|\r|\n/', $replyText);
        $tokens = [];
        foreach ($lines as $line) {
            $line = preg_replace('/\s+/', '', trim($line));
            if ($line !== "") {
                $tokens[] = $line;
            }
        }

        if (!$tokens) {
            adminMessage($chat_id, "❌ توکنی توی پیام ریپلای‌شده پیدا نشد.");
            return;
        }

        adminMessage(
            $chat_id,
            "⏳ شروع ست کردن " . count($tokens) . " توکن...\n(بین هر توکن ۵ ثانیه فاصله هست)"
        );

        $results = [];

        foreach ($tokens as $idx => $lineToken) {

            if ($idx > 0) {
                sleep(5);
            }

            if (countBotTokens() >= 10) {
                $results[] = "🛑 سقف ۱۰ توکن پر شد — بقیه ست نشدن.";
                break;
            }

            $me = validateBotToken($lineToken);

            if (!$me) {
                $results[] = "❌ " . maskToken($lineToken) . " — توکن معتبر نیست.";
                continue;
            }

            if ((int)($me["id"] ?? 0) === (int)BOT_ID) {
                $results[] = "❌ " . maskToken($lineToken) . " — این توکن خود ربات اصلیه.";
                continue;
            }

            $added = addBotToken(
                $lineToken,
                (int)$me["id"],
                $me["username"] ?? "",
                $message["from"]["id"]
            );

            if (!$added) {
                $results[] = "⚠️ @" . ($me["username"] ?? $me["id"]) . " — قبلاً ثبت شده.";
                continue;
            }

            $results[] = "✅ @" . ($me["username"] ?? $me["id"]) . " ثبت شد.";
        }

        adminMessage(
            $chat_id,
            "📋 نتیجه ست کردن توکن‌ها:\n\n" . implode("\n", $results)
        );

        return;
    }

    if (countBotTokens() >= 10) {
        adminMessage(
            $chat_id,
            "❌ حداکثر ۱۰ توکن می‌تونی ست کنی.\n\nبرای اضافه کردن توکن جدید، اول یکی رو با .deltoken حذف کن."
        );
        return;
    }

    $me = validateBotToken($token);

    if (!$me) {
        adminMessage(
            $chat_id,
            "❌ توکن معتبر نیست.\n\nتوکن رو از BotFather بگیر و دوباره بفرست."
        );
        return;
    }

    if ((int)($me["id"] ?? 0) === (int)BOT_ID) {
        adminMessage(
            $chat_id,
            "❌ این توکن خود ربات اصلیه؛ نمی‌تونی همون رو به‌عنوان رله ست کنی."
        );
        return;
    }

    $added = addBotToken(
        $token,
        (int)$me["id"],
        $me["username"] ?? "",
        $message["from"]["id"]
    );

    if (!$added) {
        adminMessage(
            $chat_id,
            "⚠️ این توکن قبلاً ثبت شده."
        );
        return;
    }

    $num = countBotTokens();
    $botName = !empty($me["username"]) ? "@" . $me["username"] : $me["id"];

    adminMessage(
        $chat_id,
        "✅ توکن ثبت شد.\n\n".
        "🤖 {$botName}\n".
        "🔢 شماره: {$num} از ۱۰\n\n".
        "⚠️ این ربات رو توی گروه ادد کن تا بتونه پیام بفرسته."
    );

    return;
}



/*
====================
DELETE ALL TOKENS (owner only)
====================
*/

if ($text == ".deltokens" || $text == ".حذف توکن ها" || $text == ".حذف توکن‌ها") {

    if (!isOwner($message["from"]["id"] ?? 0)) {
        adminMessage($chat_id, "❌ فقط اونر می‌تونه توکن‌ها رو حذف کنه.");
        return;
    }

    $deleted = deleteAllBotTokens();

    adminMessage(
        $chat_id,
        "✅ همه توکن‌ها حذف شدند.\n\n🗑️ تعداد: {$deleted}"
    );

    return;
}



/*
====================
DELETE TOKEN (owner only)
====================
*/

if (
    str_starts_with($text, ".deltoken") ||
    str_starts_with($text, ".حذف توکن")
) {

    if (!isOwner($message["from"]["id"] ?? 0)) {
        adminMessage($chat_id, "❌ فقط اونر می‌تونه توکن حذف کنه.");
        return;
    }

    if (str_starts_with($text, ".deltoken")) {
        $num = trim(substr($text, strlen(".deltoken")));
    } else {
        $num = trim(substr($text, strlen(".حذف توکن")));
    }

    if (!is_numeric($num)) {
        adminMessage(
            $chat_id,
            "❌ شماره توکن رو بده.\n\nمثال:\n.deltoken 2\n\nشماره‌ها رو با .tokens ببین."
        );
        return;
    }

    $row = getBotTokenByNumber((int)$num);

    if (!$row) {
        adminMessage(
            $chat_id,
            "❌ توکنی با این شماره نیست."
        );
        return;
    }

    deleteBotToken((int)$row["id"]);

    $botName = !empty($row["bot_username"]) ? "@" . $row["bot_username"] : $row["bot_id"];

    adminMessage(
        $chat_id,
        "✅ توکن حذف شد.\n\n🤖 {$botName}"
    );

    return;
}



/*
====================
LIST TOKENS (owner only)
====================
*/

if ($text == ".tokens" || $text == ".توکن ها" || $text == ".توکن‌ها") {

    if (!isOwner($message["from"]["id"] ?? 0)) {
        adminMessage($chat_id, "❌ فقط اونر می‌تونه توکن‌ها رو ببینه.");
        return;
    }

    $tokens = getAllBotTokens();

    if (!$tokens) {
        adminMessage(
            $chat_id,
            "🤖 هنوز توکنی ست نشده.\n\nمثال:\n.settoken 123456:ABC-DEF1234ghIkl-zyx57W2v1u123ew11"
        );
        return;
    }

    $lines = [];
    foreach ($tokens as $i => $row) {
        $n = $i + 1;
        $botName = !empty($row["bot_username"]) ? "@" . $row["bot_username"] : $row["bot_id"];
        $lines[] = "{$n}. {$botName}\n" . maskToken($row["token"]);
    }

    adminMessage(
        $chat_id,
        "🤖 توکن‌ها (" . count($tokens) . "/10):\n\n" . implode("\n\n", $lines)
    );

    return;
}



/*
====================
TEST TOKENS (owner only)
Checks every stored token: is it still alive (getMe), and is that
bot a member of THIS group (getChatMember)? This is the answer to
"why does only one relay bot send anything".
====================
*/

if ($text == ".testtokens" || $text == ".تست توکن ها" || $text == ".تست توکن‌ها") {

    if (!isOwner($message["from"]["id"] ?? 0)) {
        adminMessage($chat_id, "❌ فقط اونر می‌تونه توکن‌ها رو تست کنه.");
        return;
    }

    $tokens = getAllBotTokens();

    if (!$tokens) {
        adminMessage(
            $chat_id,
            "🤖 هنوز توکنی ست نشده.\n\nمثال:\n.settoken 123456:ABC-DEF1234ghIkl-zyx57W2v1u123ew11"
        );
        return;
    }

    $chatType = $message["chat"]["type"] ?? "";
    $lines = [];

    foreach ($tokens as $row) {
        $botName = !empty($row["bot_username"]) ? "@" . $row["bot_username"] : ("bot " . $row["bot_id"]);

        $me = validateBotToken($row["token"]);
        if (!$me) {
            $lines[] = "❌ {$botName} — توکن سوخته (getMe جواب نداد) — دوباره ست کن.";
            continue;
        }

        if ($chatType === "private") {
            $lines[] = "✅ {$botName} — توکن سالمه. (برای چک عضویت گروه، همین دستور رو توی گروه بفرست.)";
            continue;
        }

        $member = bot("getChatMember", [
            "chat_id" => $chat_id,
            "user_id" => (int)$row["bot_id"]
        ]);

        $status = $member["result"]["status"] ?? "";

        if (!empty($member["ok"]) && in_array($status, ["member", "administrator", "creator"], true)) {
            $lines[] = "✅ {$botName} — توی گروه هست ({$status}).";
        } elseif (!empty($member["ok"])) {
            $lines[] = "❌ {$botName} — توی گروه نیست (وضعیت: {$status}) — اددش کن.";
        } else {
            $lines[] = "❌ {$botName} — نمی‌تونم عضویتش رو چک کنم: " . ($member["description"] ?? "خطا");
        }
    }

    adminMessage(
        $chat_id,
        "🔍 تست توکن‌ها:\n\n" . implode("\n", $lines)
    );

    return;
}



/*
====================
SAVE STICKER (admin, reply to a sticker)
====================
*/

if ($text == ".savesticker" || $text == ".سیو استیکر") {

    $sticker = $message["reply_to_message"]["sticker"] ?? null;

    if (empty($sticker["file_id"])) {
        adminMessage(
            $chat_id,
            "❌ روی یه استیکر ریپلای کن.\n\nمثال: روی استیکر ریپلای کن و .سیو استیکر رو بفرست."
        );
        return;
    }

    $existing = getMediaByUniqueId("sticker", $sticker["file_unique_id"] ?? "");

    if ($existing) {
        $existingNum = getMediaNumber("sticker", $existing["id"]);
        adminMessage(
            $chat_id,
            "⚠️ این استیکر قبلاً سیو شده.\n\n🎭 شماره: {$existingNum}"
        );
        return;
    }

    $id = saveMedia(
        "sticker",
        $sticker["file_id"],
        $sticker["file_unique_id"] ?? "",
        $sticker["emoji"] ?? "",
        $message["from"]["id"]
    );

    if (!$id) {
        adminMessage($chat_id, "❌ سیو نشد، دوباره تلاش کن.");
        return;
    }

    $num = countMedia("sticker");

    adminMessage(
        $chat_id,
        "✅ استیکر {$num} سیو شد."
    );

    return;
}



/*
====================
SAVE GIF (admin, reply to a gif/animation)
====================
*/

if ($text == ".savegif" || $text == ".سیو گیف") {

    $gif = $message["reply_to_message"]["animation"] ?? null;

    if (empty($gif["file_id"])) {
        adminMessage(
            $chat_id,
            "❌ روی یه گیف ریپلای کن.\n\nمثال: روی گیف ریپلای کن و .سیو گیف رو بفرست."
        );
        return;
    }

    $existing = getMediaByUniqueId("gif", $gif["file_unique_id"] ?? "");

    if ($existing) {
        $existingNum = getMediaNumber("gif", $existing["id"]);
        adminMessage(
            $chat_id,
            "⚠️ این گیف قبلاً سیو شده.\n\n🎞️ شماره: {$existingNum}"
        );
        return;
    }

    $id = saveMedia(
        "gif",
        $gif["file_id"],
        $gif["file_unique_id"] ?? "",
        "",
        $message["from"]["id"]
    );

    if (!$id) {
        adminMessage($chat_id, "❌ سیو نشد، دوباره تلاش کن.");
        return;
    }

    $num = countMedia("gif");

    adminMessage(
        $chat_id,
        "✅ گیف {$num} سیو شد."
    );

    return;
}



/*
====================
DELETE ALL STICKERS (admin)
====================
*/

if ($text == ".delstickers" || $text == ".حذف استیکرها" || $text == ".حذف استیکر ها") {

    $deleted = deleteAllMedia("sticker");

    adminMessage(
        $chat_id,
        "✅ همه استیکرها حذف شدند.\n\n🗑️ تعداد: {$deleted}"
    );

    return;
}



/*
====================
DELETE STICKER (admin, by number)
====================
*/

if (
    str_starts_with($text, ".delsticker ") ||
    str_starts_with($text, ".حذف استیکر ")
) {

    if (str_starts_with($text, ".delsticker")) {
        $num = trim(substr($text, strlen(".delsticker")));
    } else {
        $num = trim(substr($text, strlen(".حذف استیکر")));
    }

    if (!is_numeric($num)) {
        adminMessage(
            $chat_id,
            "❌ شماره استیکر رو بده.\n\nمثال:\n.delsticker 1"
        );
        return;
    }

    $row = getMediaByNumber("sticker", (int)$num);

    if (!$row) {
        adminMessage(
            $chat_id,
            "❌ استیکری با این شماره نیست."
        );
        return;
    }

    deleteMedia("sticker", (int)$row["id"]);

    adminMessage(
        $chat_id,
        "✅ استیکر {$num} حذف شد."
    );

    return;
}

if ($text == ".delsticker" || $text == ".حذف استیکر") {
    adminMessage(
        $chat_id,
        "❌ شماره استیکر رو بده.\n\nمثال:\n.delsticker 1"
    );
    return;
}



/*
====================
DELETE ALL GIFS (admin)
====================
*/

if ($text == ".delgifs" || $text == ".حذف گیف‌ها" || $text == ".حذف گیف ها") {

    $deleted = deleteAllMedia("gif");

    adminMessage(
        $chat_id,
        "✅ همه گیف‌ها حذف شدند.\n\n🗑️ تعداد: {$deleted}"
    );

    return;
}



/*
====================
DELETE GIF (admin, by number)
====================
*/

if (
    str_starts_with($text, ".delgif ") ||
    str_starts_with($text, ".حذف گیف ")
) {

    if (str_starts_with($text, ".delgif")) {
        $num = trim(substr($text, strlen(".delgif")));
    } else {
        $num = trim(substr($text, strlen(".حذف گیف")));
    }

    if (!is_numeric($num)) {
        adminMessage(
            $chat_id,
            "❌ شماره گیف رو بده.\n\nمثال:\n.delgif 1"
        );
        return;
    }

    $row = getMediaByNumber("gif", (int)$num);

    if (!$row) {
        adminMessage(
            $chat_id,
            "❌ گیفی با این شماره نیست."
        );
        return;
    }

    deleteMedia("gif", (int)$row["id"]);

    adminMessage(
        $chat_id,
        "✅ گیف {$num} حذف شد."
    );

    return;
}

if ($text == ".delgif" || $text == ".حذف گیف") {
    adminMessage(
        $chat_id,
        "❌ شماره گیف رو بده.\n\nمثال:\n.delgif 1"
    );
    return;
}



/*
====================
LIST STICKERS (admin)
====================
*/

if ($text == ".stickers" || $text == ".استیکرها") {

    $items = getAllMedia("sticker");

    if (!$items) {
        adminMessage(
            $chat_id,
            "🎭 هنوز استیکری سیو نشده.\n\nروی یه استیکر ریپلای کن و .سیو استیکر رو بفرست."
        );
        return;
    }

    $lines = [];
    foreach ($items as $i => $row) {
        $lines[] = ($i + 1) . ". " . (!empty($row["emoji"]) ? $row["emoji"] . " " : "") . "استیکر";
    }

    adminMessage(
        $chat_id,
        "🎭 استیکرها (" . count($items) . "):\n\n" . implode("\n", $lines)
    );

    return;
}



/*
====================
LIST GIFS (admin)
====================
*/

if ($text == ".gifs" || $text == ".گیف‌ها") {

    $items = getAllMedia("gif");

    if (!$items) {
        adminMessage(
            $chat_id,
            "🎞️ هنوز گیفی سیو نشده.\n\nروی یه گیف ریپلای کن و .سیو گیف رو بفرست."
        );
        return;
    }

    $lines = [];
    foreach ($items as $i => $row) {
        $lines[] = ($i + 1) . ". گیف";
    }

    adminMessage(
        $chat_id,
        "🎞️ گیف‌ها (" . count($items) . "):\n\n" . implode("\n", $lines)
    );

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
            "❌ مثال:\n.spam 20 hi\n.spam enemy 20 hi\n.spam 10 استیکر 1\n.spam 10 گیف 1\n.spam 10 متن 1"
        );

        return;
    }


    $count = min(
        (int)$parts[0],
        1000
    );


    $spamText = $parts[1];


    /*
    ====================
    SEND MODES: text / saved sticker / saved gif / saved text
    ====================

    .spam 10 استیکر 1  -> reply saved sticker #1 to the target
    .spam 10 گیف 1     -> reply saved gif #1 to the target
    .spam 10 متن 1     -> reply saved enemy text #1 to the target
    (all three need a reply to the target message)
    */

    $sendMode = "text";
    $mediaFileId = null;
    $mediaNum = 0;
    $savedText = "";

    if (preg_match('/^(استیکر|sticker)\s+(\d+)$/u', $spamText, $m)) {
        $sendMode = "sticker";
        $mediaNum = (int)$m[2];
    } elseif (preg_match('/^(گیف|gif)\s+(\d+)$/u', $spamText, $m)) {
        $sendMode = "gif";
        $mediaNum = (int)$m[2];
    } elseif (preg_match('/^(متن|text)\s+(\d+)$/u', $spamText, $m)) {
        $sendMode = "savedtext";
        $mediaNum = (int)$m[2];
    }

    if ($sendMode !== "text") {

        if (!isset($message["reply_to_message"])) {
            adminMessage(
                $chat_id,
                "❌ برای اسپم استیکر/گیف/متن روی پیام شخص ریپلای کن."
            );
            return;
        }

        if ($sendMode === "sticker" || $sendMode === "gif") {
            $mediaRow = getMediaByNumber($sendMode, $mediaNum);
            if (!$mediaRow) {
                adminMessage(
                    $chat_id,
                    "❌ " . ($sendMode === "sticker" ? "استیکری" : "گیفی") . " با این شماره نیست."
                );
                return;
            }
            $mediaFileId = $mediaRow["file_id"];
        } else {
            $textRow = getEnemyTextById($mediaNum);
            if (!$textRow) {
                adminMessage(
                    $chat_id,
                    "❌ متنی با این شماره نیست."
                );
                return;
            }
            $savedText = $textRow["text"];
        }
    }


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

    $spamFinal = "";
    $useHtml = false;

    if ($sendMode === "text") {
        $fullText    = $message["text"] ?? "";
        $rawEntities = $message["entities"] ?? [];

        $extracted = messageSubstringToHtml($fullText, $rawEntities, $spamText);

        $spamFinal = $extracted["html"];
        $useHtml   = $extracted["useHtml"];
    }


    /*
    ====================
    REPLY TARGET
    ====================
    */

    // The reply target is the message the command replies to,
    // in every mode (plain text, enemy, sticker, gif, saved text).
    $replyTo = $message["reply_to_message"]["message_id"] ?? null;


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

    // Edit 17 — detached job: the spam no longer loops inside the
    // webhook (php -S is single-threaded, so a running .spam used to
    // block EVERYTHING, including the Cancel button). The job runs
    // in its own process and checks the stop flag every turn; the
    // webhook stays free to answer callbacks.
    $commanderId = (int)($message["from"]["id"] ?? 0);
    $activeSenders = getActiveSenders($chat_id, $commanderId);
    if (!$activeSenders) {
        adminMessage($chat_id, "❌ همه اتکرها برای این گروه یا برای تو خاموش هستن — اول از بخش گروه‌ها یا دسترسی‌ها یکی رو روشن کن.");
        return;
    }
    $probeLock = acquireLongOperationLock($chat_id);
    if ($probeLock === false) {
        adminMessage($chat_id, "⏳ توی این گپ یه عملیات دیگه در حال اجراست. اول متوقفش کن.");
        return;
    }
    releaseLongOperationLock($probeLock);

    // Job payload: the text (or HTML when mentions were extracted),
    // the mode, and the mode payload (sticker/gif file_id or the
    // saved text).
    $jobText = ($sendMode === "text") ? $spamFinal : "";
    $jobExtra = "";
    if ($sendMode === "sticker" || $sendMode === "gif") {
        $jobExtra = (string)$mediaFileId;
    } elseif ($sendMode === "savedtext") {
        $jobExtra = $savedText;
    }
    // The commander gets the "started" notice in their private chat
    // with the red Cancel button FIRST — the job needs that
    // message's id so it can edit it with the result when it ends
    // (Edit 18: no second report message, the Cancel button goes
    // away with the edit).
    $modeLabel = "";
    if ($sendMode === "sticker") {
        $modeLabel = "🎭 استیکر {$mediaNum}";
    } elseif ($sendMode === "gif") {
        $modeLabel = "🎞️ گیف {$mediaNum}";
    } elseif ($sendMode === "savedtext") {
        $modeLabel = "📝 متن {$mediaNum}";
    }
    if ($enemyMode) {
        $modeLabel = ($modeLabel !== "" ? $modeLabel . " — " : "") . "🎯 دشمن";
    }
    // Edit 19: the "started" notice goes to the commander AND
    // to the main owner (with who started it); the job gets both
    // message ids and edits both notices with the result.
    $starterName = trim(($message["from"]["first_name"] ?? "") . (!empty($message["from"]["username"]) ? " (@" . $message["from"]["username"] . ")" : ""));
    $opIds = notifyOpStarted($commanderId, "اسپم", $count, $modeLabel, $chat_id, $starterName);
    $opMsgId = $opIds["commander"];

    $job = __DIR__ . "/spam_job.php";
    $cmd = "nohup php " . escapeshellarg($job)
        . " " . escapeshellarg((string)$chat_id)
        . " " . escapeshellarg((string)($replyTo ?? 0))
        . " " . escapeshellarg((string)$count)
        . " " . escapeshellarg(base64_encode($jobText))
        . " " . escapeshellarg($sendMode)
        . " " . escapeshellarg(base64_encode($jobExtra))
        . " " . escapeshellarg((string)$commanderId)
        . " " . escapeshellarg($useHtml ? "1" : "0")
        . " " . escapeshellarg((string)$opMsgId)
        . " " . escapeshellarg((string)$opIds["owner"])
        . " > /dev/null 2>&1 &";
    shell_exec($cmd);

    return;
}
  
  
/*
====================
FOR (.فور) — Edit 56/57, ATTACKER command (main bot, never self)

Exact semantics (Edit 57):
  reply on media + .فور 50
      ALL attackers (main + every relay, near-equal quotas)
      re-send the same media 50 times in the SAME group by
      file_id, exact caption/entities. Nothing is saved
      anywhere user-visible (no PV copy, no saved_media row).
  reply on media + .فور 50 <chat link>
      the media is captured/saved into the job payload
      (file_id + exact caption) and re-sent 50 times by all
      attackers onto that chat target — as replies to the
      linked message when the link names one
      (t.me/<chat>/<msg>), plain sends into the chat when it
      does not (t.me/<chat>).
  .فور 50 <message link> (no reply)
      legacy form: the linked message is the SOURCE. The main
      bot captures its file_id (forward to the commander's PV,
      read, delete the capture copy) so relays can send it by
      file_id here; if capture fails (protected content / main
      bot cannot see it) it falls back to main-bot copyMessage
      and the report says so honestly.
  .فور 50 @username (reply)
      same as reply form + tag on every copy (caption append
      for media, text append for text, follow-up tag for
      stickers/video notes, sent by the same attacker).
Only owner/managers (the isAdmin gate above + the "for"
permission key), group only, main bot must be group admin
in the SOURCE group. Count 5..1000. Cancellable via the
op-started notice; relays not in the target group are
excluded up front and their share redistributed.
====================
*/

if (preg_match('/^\.فور(?:\s+(.*))?$/u', $text, $forMatch)) {

    $forUsage = "❌ مثال:\nروی یه مدیا ریپلای کن و بزن:\n.فور 50\n.فور 50 @username\n.فور 50 https://t.me/groupname\n.فور 50 https://t.me/c/123456/88";

    if (($message["chat"]["type"] ?? "") === "private") {
        adminMessage($chat_id, "❌ فور فقط توی گروه کار می‌کنه — ربات اصلی باید توی گروه ادمین باشه.");
        return;
    }

    $forArgs = trim(normalizeFaDigits($forMatch[1] ?? ""));
    $forCount = 0;
    $forMention = "";
    $forLink = "";
    foreach (preg_split('/\s+/', $forArgs, -1, PREG_SPLIT_NO_EMPTY) as $tok) {
        if (strpos($tok, "t.me/") !== false) {
            $forLink = $tok;
        } elseif ($tok !== "" && $tok[0] === "@"
            && preg_match('/^@\d+$/', $tok)) {
            $forMention = $tok;
        } elseif ($tok !== "" && $tok[0] === "@"
            && isset($message["reply_to_message"])
            && $forMention === "") {
            // @username with a reply = tag. (Without a reply an
            // @name is a chat target link, handled below.)
            $forMention = $tok;
        } elseif ($tok !== "" && $tok[0] === "@") {
            $forLink = $tok;
        } elseif (ctype_digit($tok) && $forCount === 0) {
            $forCount = (int)$tok;
        }
    }
    if ($forCount < 5 || $forCount > 1000) {
        adminMessage($chat_id, "❌ تعداد فور باید بین ۵ تا ۱۰۰۰ باشه.\n\n" . $forUsage);
        return;
    }

    // Main bot must be a group admin (Ali's rule for .فور).
    $forStatus = anonBotStatus($chat_id, true);
    if (!in_array($forStatus, ["creator", "administrator"], true)) {
        adminMessage($chat_id, "❌ ربات اصلی باید توی این گروه ادمین باشه تا فور کار کنه.");
        return;
    }

    $commanderId = (int)($message["from"]["id"] ?? 0);
    $destChat = (int)$chat_id;
    $destReply = 0;
    $forPayload = null;
    $hasReply = isset($message["reply_to_message"]);

    if ($hasReply && $forLink !== "") {
        // Reply + chat link: destination form. The media is
        // saved into the payload and replied onto that target.
        $target = parseForChatLink($forLink);
        if ($target === null || (int)$target["chat_id"] === 0) {
            adminMessage($chat_id, "❌ لینک چت درست نیست — ربات اصلی باید بتونه چت مقصد رو ببینه.\n\n" . $forUsage);
            return;
        }
        $destChat = (int)$target["chat_id"];
        $destReply = (int)($target["message_id"] ?? 0);
    }

    if ($hasReply) {
        $src = $message["reply_to_message"];
        $srcMsg = (int)($src["message_id"] ?? 0);
        $kind = anonMediaKind($src);
        $forPayload = forMediaPayload($src);
        if ($forPayload === null) {
            // Poll/contact/location/dice etc.: no file_id
            // re-send path — copyMessage fallback, main only,
            // and the report must say so.
            $forPayload = ["kind" => "copy",
                "from_chat_id" => (int)$chat_id,
                "message_id" => $srcMsg, "media_kind" => $kind,
                "distribution_note" => "این نوع پیام با file_id فرستاده نمی‌شه — کپی فقط با ربات اصلی انجام شد"];
        }
        $forPayload["saved"] = $forLink !== "";
        if ($forMention !== "") {
            $mentionText = $forMention;
            $mentionEntity = null;
            $atToken = ltrim($forMention, "@");
            if (ctype_digit($atToken)) {
                $resolved = getTelegramUser($atToken);
                $display = trim($resolved["first_name"] ?? "") !== ""
                    ? trim($resolved["first_name"]) : "کاربر";
                $mentionText = $display;
                $mentionEntity = ["type" => "text_mention",
                    "user" => ["id" => (int)$atToken,
                        "is_bot" => false, "first_name" => $display]];
            }
            if (($forPayload["kind"] ?? "") === "media"
                && in_array($kind, ["sticker", "video_note"], true)) {
                $forPayload["mention_after"] = $mentionText;
                if ($mentionEntity) {
                    $mentionEntity["offset"] = 0;
                    $mentionEntity["length"] = utf16Len($mentionText);
                    $forPayload["mention_entities"] = [$mentionEntity];
                }
            } elseif (($forPayload["kind"] ?? "") === "media") {
                $caption = (string)($forPayload["caption"] ?? "");
                $entities = $forPayload["caption_entities"] ?? [];
                $prefix = $caption !== "" ? $caption . "\n" : "";
                if ($mentionEntity) {
                    $mentionEntity["offset"] = utf16Len($prefix);
                    $mentionEntity["length"] = utf16Len($mentionText);
                    $entities[] = $mentionEntity;
                }
                $forPayload["caption"] = $prefix . $mentionText;
                $forPayload["caption_entities"] = $entities;
            } elseif (($forPayload["kind"] ?? "") === "text") {
                $srcText = (string)($forPayload["text"] ?? "");
                $entities = $forPayload["entities"] ?? [];
                $prefix = $srcText !== "" ? $srcText . "\n" : "";
                if ($mentionEntity) {
                    $mentionEntity["offset"] = utf16Len($prefix);
                    $mentionEntity["length"] = utf16Len($mentionText);
                    $entities[] = $mentionEntity;
                }
                $forPayload["text"] = $prefix . $mentionText;
                $forPayload["entities"] = $entities;
            } elseif (($forPayload["kind"] ?? "") === "copy") {
                $forPayload["mention_after"] = $mentionText;
                if ($mentionEntity) {
                    $mentionEntity["offset"] = 0;
                    $mentionEntity["length"] = utf16Len($mentionText);
                    $forPayload["mention_entities"] = [$mentionEntity];
                }
            }
        }
    } elseif ($forLink !== "") {
        $target = parseForChatLink($forLink);
        if ($target === null || (int)$target["chat_id"] === 0) {
            adminMessage($chat_id, "❌ لینک پیام درست نیست.\n\n" . $forUsage);
            return;
        }
        if ((int)($target["message_id"] ?? 0) <= 0) {
            adminMessage($chat_id, "❌ برای فور به یه چت دیگه، روی مدیا ریپلای کن و لینک چت رو بده.\n\n" . $forUsage);
            return;
        }
        // Message-link source: capture the file_id so ALL
        // attackers send it; copyMessage only as fallback.
        $forPayload = captureForMedia((int)$target["chat_id"],
            (int)$target["message_id"], $commanderId);
        if ($forPayload === null) {
            $forPayload = ["kind" => "copy",
                "from_chat_id" => (int)$target["chat_id"],
                "message_id" => (int)$target["message_id"],
                "media_kind" => "",
                "distribution_note" => "file_id مدیا گرفته نشد — کپی فقط با ربات اصلی انجام شد"];
        }
    } else {
        adminMessage($chat_id, "❌ برای فور روی پیام ریپلای کن یا لینک پیام رو بده.\n\n" . $forUsage);
        return;
    }

    $forPayload["destination_chat_id"] = $destChat;
    $forPayload["reply_to_message_id"] = $destReply;

    $probeLock = acquireLongOperationLock($destChat);
    if ($probeLock === false) {
        adminMessage($chat_id, "⏳ توی چت مقصد یه عملیات دیگه در حال اجراست. اول متوقفش کن.");
        return;
    }
    releaseLongOperationLock($probeLock);

    bot("deleteMessage", [
        "chat_id" => $chat_id,
        "message_id" => $message_id
    ]);

    $starterName = trim(($message["from"]["first_name"] ?? "") . (!empty($message["from"]["username"]) ? " (@"
        . $message["from"]["username"] . ")" : ""));
    $forDetail = $destChat !== (int)$chat_id
        ? "مقصد: " . $destChat
            . ($destReply > 0 ? " — ریپلای روی پیام " . $destReply : "")
        : "";
    $opIds = notifyOpStarted($commanderId, "فور", $forCount,
        $forDetail, $destChat, $starterName);

    spawnSpamJob($destChat, $destReply, $forCount,
        json_encode($forPayload, JSON_UNESCAPED_UNICODE),
        "for", "", $commanderId, false,
        $opIds["commander"], $opIds["owner"]);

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


    // Edit 25: same 5..1000 range as .تکرار — the old silent
    // min(..., 50) clamp capped enemy replays at 50 with no message.
    $count = (int)$count;
    if ($count < 5 || $count > 1000) {
        adminMessage(
            $chat_id,
            "❌ تعداد باید بین ۵ تا ۱۰۰۰ باشه.\n\nمثال:\n.replay 10"
        );
        return;
    }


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

    // Edit 17 — detached job (same reason as .spam: a synchronous
    // loop blocks the webhook, so the Cancel button could never
    // answer while the replay was running). The job picks a RANDOM
    // saved text per message, exactly like the old inline replay.
    $commanderId = (int)($message["from"]["id"] ?? 0);
    $activeSenders = getActiveSenders($chat_id, $commanderId);
    if (!$activeSenders) {
        adminMessage($chat_id, "❌ همه اتکرها برای این گروه یا برای تو خاموش هستن — اول از بخش گروه‌ها یا دسترسی‌ها یکی رو روشن کن.");
        return;
    }
    $probeLock = acquireLongOperationLock($chat_id);
    if ($probeLock === false) {
        adminMessage($chat_id, "⏳ توی این گپ یه عملیات دیگه در حال اجراست. اول متوقفش کن.");
        return;
    }
    releaseLongOperationLock($probeLock);

    $enemyFrom = $message["reply_to_message"]["from"];
    $starterName = trim(($message["from"]["first_name"] ?? "") . (!empty($message["from"]["username"]) ? " (@" . $message["from"]["username"] . ")" : ""));
    $opIds = notifyOpStarted($commanderId, "تکرار دشمن", $count, "برای " . ($enemyFrom["first_name"] ?? "دشمن"), $chat_id, $starterName);
    $opMsgId = $opIds["commander"];

    $job = __DIR__ . "/repeat_job.php";
    $cmd = "nohup php " . escapeshellarg($job)
        . " " . escapeshellarg((string)$chat_id)
        . " " . escapeshellarg((string)((int)($enemyFrom["id"] ?? 0)))
        . " " . escapeshellarg($enemyFrom["username"] ?? "")
        . " " . escapeshellarg($enemyFrom["first_name"] ?? "Unknown")
        . " " . escapeshellarg((string)$count)
        . " " . escapeshellarg((string)((int)$message["reply_to_message"]["message_id"]))
        . " " . escapeshellarg((string)$commanderId)
        . " " . escapeshellarg("1")
        . " " . escapeshellarg((string)$opMsgId)
        . " " . escapeshellarg((string)$opIds["owner"])
        . " > /dev/null 2>&1 &";
    shell_exec($cmd);

    return;
}

/*
====================
REPEAT TAG: .تکرار 10 @username  /  .repeat 10 @username
Tags a user N times with the saved TEXTS (enemy_texts), rotating
across the main bot + relay bots in 5-message turns, like .spam.
Each bot sends 5, then the next bot takes over. Texts cycle through
the TEXTS list in order. @username in the args wins; without it,
reply to the target's message instead.
====================
*/

if (
    str_starts_with($text, ".تکرار ") ||
    str_starts_with($text, ".repeat ")
) {

    $cmd = str_starts_with($text, ".تکرار")
        ? ".تکرار"
        : ".repeat";

    $args = trim(substr($text, strlen($cmd)));

    // Target parsing (Edit 13): the bot NEVER validates the target.
    // - "@moki" (any length, even 1 char) is sent verbatim — Telegram
    //   links the @text itself; a wrong @id is Telegram's problem,
    //   not the bot's. The old {5,} regex rejected short @ids.
    // - "@123456789" (an id written with @) is a NUMERIC id, not a
    //   username — it becomes a real text_mention, not dead text.
    // - A bare numeric id is also a target (any number above 1000
    //   can only be the user id; the count is 5..1000).
    $targetTag = "";
    $targetId = 0;
    if (preg_match('/@([A-Za-z0-9_]+)/u', $args, $m)) {
        $atToken = $m[1];
        if (ctype_digit($atToken)) {
            $targetId = (int)$atToken;
        } else {
            $targetTag = "@" . $atToken;
        }
        $args = trim(str_replace($m[0], "", $args));
    }
    // No-username target written as @FirstName: if the bot has met
    // someone with that name (known_users), tag THEM for real —
    // "@Amir" as plain text would never link anywhere.
    if ($targetTag !== "") {
        $byName = findKnownUserByName(ltrim($targetTag, "@"));
        if ($byName) {
            $targetId = (int)$byName["id"];
            $targetTag = "";
        }
    }
    if ($targetTag === "" && $targetId === 0) {
        foreach (preg_split('/\s+/', $args, -1, PREG_SPLIT_NO_EMPTY) as $tok) {
            if (ctype_digit($tok) && (int)$tok > 1000) {
                $targetId = (int)$tok;
                $args = trim(str_replace($tok, "", $args));
                break;
            }
        }
    }
    if ($targetTag === "" && $targetId === 0) {
        foreach (preg_split('/\s+/', $args, -1, PREG_SPLIT_NO_EMPTY) as $tok) {
            if (!ctype_digit($tok)) {
                $byName = findKnownUserByName($tok);
                if ($byName) {
                    $targetId = (int)$byName["id"];
                    $args = trim(str_replace($tok, "", $args));
                    break;
                }
            }
        }
    }

    $targetUser = null;
    if ($targetTag === "" && $targetId === 0 && isset($message["reply_to_message"])) {
        $targetUser = $message["reply_to_message"]["from"];
    }

    if ($targetTag === "" && $targetId === 0 && $targetUser === null) {
        adminMessage(
            $chat_id,
            "❌ یوزرنیم یا آیدی تارگت رو بده یا روی پیامش ریپلای کن.\n\nمثال:\n.تکرار 10 @username\n.تکرار 10 123456789\n.تکرار 10 Amir"
        );
        return;
    }

    $count = 0;
    foreach (preg_split('/\s+/', $args, -1, PREG_SPLIT_NO_EMPTY) as $tok) {
        if (ctype_digit($tok)) {
            $count = (int)$tok;
            break;
        }
    }
    if ($count < 5 || $count > 1000) {
        adminMessage(
            $chat_id,
            "❌ تعداد باید بین ۵ تا ۱۰۰۰ باشه.\n\nمثال:\n.تکرار 10 @username"
        );
        return;
    }

    // Mention (Edit 13): exactly how Telegram tags someone when you
    // pick them from the @ menu — a text_mention ENTITY carrying the
    // user id, so the name renders blue + tappable + notifying.
    // - @username target: plain "@username" text, no entity (Telegram
    //   links it on its own, whatever it is).
    // - numeric id / reply target: display name + text_mention entity.
    //   The name is resolved best-effort (known_users / getChat);
    //   a user the bot has never seen still tags as "کاربر".
    // The entity offset is filled in per message at send time (the
    // mention sits after the enemy text + newline).
    $mentionText = "";
    $mentionEntity = null;
    if ($targetTag !== "") {
        $mentionText = $targetTag;
    } else {
        if ($targetId !== 0) {
            $uid = $targetId;
            $resolved = getTelegramUser((string)$targetId);
            $display = trim($resolved["first_name"] ?? "") !== ""
                ? trim($resolved["first_name"])
                : "کاربر";
        } else {
            $uid = (int)($targetUser["id"] ?? 0);
            $display = trim($targetUser["first_name"] ?? "") !== ""
                ? trim($targetUser["first_name"])
                : "کاربر";
        }
        $mentionText = $display;
        $mentionEntity = textMentionEntity($uid, $display, 0);
    }

    // In reply mode the tags also land as replies on their message.
    $repeatReplyTo = isset($message["reply_to_message"])
        ? (int)$message["reply_to_message"]["message_id"]
        : null;

    $texts = getEnemyTexts();
    if (!$texts) {
        adminMessage(
            $chat_id,
            "❌ هنوز متنی ثبت نشده.\n\nاول با .text add متن اضافه کن."
        );
        return;
    }

    bot("deleteMessage", [
        "chat_id" => $chat_id,
        "message_id" => $message_id
    ]);

    // Edit 17 — detached job (same reason as .spam: a synchronous
    // loop blocks the webhook, so the Cancel button could never
    // answer while the repeat was running). The job rebuilds the
    // same mention from the resolved target (numeric id / reply =
    // real text_mention, @username-only = plain @text).
    $commanderId = (int)($message["from"]["id"] ?? 0);
    $activeSenders = getActiveSenders($chat_id, $commanderId);
    if (!$activeSenders) {
        adminMessage($chat_id, "❌ همه اتکرها برای این گروه یا برای تو خاموش هستن — اول از بخش گروه‌ها یا دسترسی‌ها یکی رو روشن کن.");
        return;
    }
    $probeLock = acquireLongOperationLock($chat_id);
    if ($probeLock === false) {
        adminMessage($chat_id, "⏳ توی این گپ یه عملیات دیگه در حال اجراست. اول متوقفش کن.");
        return;
    }
    releaseLongOperationLock($probeLock);

    // Job target: numeric/reply targets carry the id + display name;
    // @username-only targets carry user_id 0 + the username.
    $jobUserId = 0;
    $jobUsername = "";
    $jobFirstName = "Unknown";
    if ($targetTag !== "") {
        $jobUsername = ltrim($targetTag, "@");
    } elseif ($targetId !== 0) {
        $jobUserId = (int)$targetId;
        $jobFirstName = $display;
    } else {
        $jobUserId = (int)($targetUser["id"] ?? 0);
        $jobFirstName = $display;
    }
    $starterName = trim(($message["from"]["first_name"] ?? "") . (!empty($message["from"]["username"]) ? " (@" . $message["from"]["username"] . ")" : ""));
    $opIds = notifyOpStarted($commanderId, "تکرار", $count, "برای " . $mentionText, $chat_id, $starterName);
    $opMsgId = $opIds["commander"];

    $job = __DIR__ . "/repeat_job.php";
    $cmd = "nohup php " . escapeshellarg($job)
        . " " . escapeshellarg((string)$chat_id)
        . " " . escapeshellarg((string)$jobUserId)
        . " " . escapeshellarg($jobUsername)
        . " " . escapeshellarg($jobFirstName)
        . " " . escapeshellarg((string)$count)
        . " " . escapeshellarg((string)($repeatReplyTo ?? 0))
        . " " . escapeshellarg((string)$commanderId)
        . " " . escapeshellarg("0")
        . " " . escapeshellarg((string)$opMsgId)
        . " " . escapeshellarg((string)$opIds["owner"])
        . " > /dev/null 2>&1 &";
    shell_exec($cmd);

    return;
}



?>
  
  
?>