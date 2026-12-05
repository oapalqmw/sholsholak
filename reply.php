<?php


$message = $update["message"] ?? null;

if (!$message) {
    return;
}

if (($message["from"]["is_bot"] ?? false)) {
    return;
}

$text = trim($message["text"] ?? "");

if(str_starts_with($text, ".")){
    return;
}

$user_id = $message["from"]["id"];

$chat_id = $message["chat"]["id"];

$message_id = $message["message_id"];

/*
====================
SPAM TARGET STATE
====================
*/

// Fetch admin state, enemy settings and enemy row in one indexed query.
$stmt = $db->prepare("
    SELECT e.*, s.enemy_system AS enemy_system, a.state AS admin_state
    FROM settings s
    LEFT JOIN enemies e ON e.user_id = :enemy_uid
    LEFT JOIN admin_states a ON a.admin_id = :admin_uid
    WHERE s.id = 1
    LIMIT 1
");
$stmt->execute([
    ":enemy_uid" => $user_id,
    ":admin_uid" => $user_id
]);
$context = $stmt->fetch(PDO::FETCH_ASSOC) ?: [];
$adminState = $context["admin_state"] ?? null;

if ($adminState === "spam_add_target") {

    if(!isset($message["reply_to_message"])){

        bot("sendMessage",[
            "chat_id"=>$chat_id,
            "text"=>"❌ باید روی پیام شخص ریپلای کنی."
        ]);

        return;
    }


    $target =
    $message["reply_to_message"]["from"];


    addSpamTarget(
        $target["id"],
        $target["username"] ?? "",
        $target["first_name"] ?? "",
        $user_id
    );


    clearAdminState($user_id);


    bot("sendMessage",[
        "chat_id"=>$chat_id,
        "text"=>"✅ Target added"
    ]);


    return;
}

/*
====================
CHECK ENEMY
====================
*/

$enemy = !empty($context["user_id"]) ? $context : false;
if (!$enemy) {
    return;
}

/*
====================
CHECK ENEMY SYSTEM
====================
*/

if ((int)($enemy["enemy_system"] ?? 0) === 0) {
    return;
}


/*
====================
CHECK ENABLED
====================
*/

if (($enemy["enabled"] ?? 1) == 0) {
    return;
}


/*
====================
NO DELAY GATE ANY MORE
====================

The old per-enemy delay skipped rapid messages (of 3 fast messages
only the 1st got a reply). Replies now rotate across the bots instead
(see SEND REPLY below), so every enemy message gets an answer and the
load is spread over the main bot + relay bots, exactly like .spam.
The delay setting is kept in the database but no longer drops replies.
*/


/*
====================
GET RANDOM TEXT
====================
*/

$text = getRandomEnemyText();


if (!$text) {
    return;
}


/*
====================
SEND REPLY
====================

متن enemy_text حالا ممکنه HTML mention داشته باشه (چون texts.php
وقتی .text add با @ تگ می‌زنی، به HTML تبدیل می‌کنه). پس با
parse_mode=HTML می‌فرستیم.
*/

// Rotate the reply across the active attackers for this group
// (Edit 17: a bot muted in the group never replies there).
// Exactly like .spam: enemy message 1 answered by the main bot,
// message 2 by relay 1, message 3 by relay 2, then back to the
// main bot. The rotation key is reply_count, which is bumped on
// every attempt below, so a failed send does not stick the
// rotation on one bot.
$senders = getActiveSenders($chat_id);
if (!$senders) {
    return;
}
$senderIndex = ((int)($enemy["reply_count"] ?? 0)) % count($senders);
$sender = $senders[$senderIndex];

$replyData = [
    "chat_id" => $chat_id,
    "text" => $text,
    "parse_mode" => "HTML",
    "disable_web_page_preview" => true,
    "reply_to_message_id" => $message_id
];

if ($sender === null) {
    bot("sendMessage", $replyData);
} else {
    botWithToken($sender["token"], "sendMessage", $replyData);
}



/*
====================
UPDATE STATS
====================
*/

$stmt = $db->prepare("
    UPDATE enemies
    SET last_reply = ?, reply_count = reply_count + 1
    WHERE user_id = ?
");
$stmt->execute([time(), $user_id]);


/*
====================
END
====================
*/

?>