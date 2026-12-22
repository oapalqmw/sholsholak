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

    // Reply to the target's message (the old way) — or just send
    // their @username / id as plain text (Edit 19: no reply, no
    // need to be in the group at all).
    if(isset($message["reply_to_message"])){

        $target =
        $message["reply_to_message"]["from"];


        addSpamTarget(
            $target["id"],
            $target["username"] ?? "",
            $target["first_name"] ?? "",
            $user_id
        );


        // Edit 23: the answered prompt loses its ✖ کنسل button.
        clearPromptKeyboard($user_id);
        clearAdminState($user_id);


        bot("sendMessage",[
            "chat_id"=>$chat_id,
            "text"=>"✅ Target added"
        ]);


        return;
    }

    // Edit 21: a USER's chat link (t.me/<username>) IS a target —
    // the bot follows the link, resolves the username and locks
    // onto them. Group links stay rejected below (they are not
    // users — use SET GROUP for those).
    $linkUser = userLinkUsername($text);
    if ($linkUser !== null) {
        $text = "@" . $linkUser;
    }

    // Edit 20: a chat link is NOT a target. It used to fall through
    // to resolveTargetUser, which stored the whole link as a pending
    // (username-only) target — invisible in the list, undeletable,
    // and mentioned by the scheduler next to the real target. The
    // state stays set, so the correct target can be sent right after.
    if (str_contains($text, "t.me/") || str_starts_with($text, "http") || str_contains($text, "://")) {
        bot("sendMessage",[
            "chat_id"=>$chat_id,
            "text"=>"❌ این لینک گروهه، نه تارگت — برای ست کردن گروه از 🔗 SET GROUP استفاده کن."
        ]);
        return;
    }

    $target = resolveTargetUser($text);
    if (!$target) {
        bot("sendMessage",[
            "chat_id"=>$chat_id,
            "text"=>"❌ روی پیام شخص ریپلای کن یا یوزرنیم/آیدیش رو بفرست."
        ]);
        return;
    }
    if ($target["kind"] === "username") {
        $pendName = $target["username"];
        if (pendingUserExists("spam", $pendName)) {
            // Edit 23: the answered prompt loses its ✖ کنسل button.
            clearPromptKeyboard($user_id);
            clearAdminState($user_id);
            bot("sendMessage",[
                "chat_id"=>$chat_id,
                "text"=>"این یوزرنیم قبلاً به‌عنوان تارگت اسپم در انتظار ثبت شده."
            ]);
            return;
        }
        addPendingUser("spam", $pendName, $user_id);
        // Edit 23: the answered prompt loses its ✖ کنسل button.
        clearPromptKeyboard($user_id);
        clearAdminState($user_id);
        bot("sendMessage",[
            "chat_id"=>$chat_id,
            "text"=>"⏳ تارگت اسپم ثبت شد: @{$pendName} — تا وقتی آیدیش معلوم بشه با یوزرنیم منشن می‌شه."
        ]);
        return;
    }
    addSpamTarget(
        (int)$target["id"],
        $target["username"] ?? "",
        $target["first_name"] ?? "Unknown",
        $user_id
    );
    // Edit 23: the answered prompt loses its ✖ کنسل button.
    clearPromptKeyboard($user_id);
    clearAdminState($user_id);
    bot("sendMessage",[
        "chat_id"=>$chat_id,
        "text"=>"✅ Target added: " . ($target["first_name"] ?? "")
    ]);

    return;
}

/*
====================
SET SCHEDULER GROUP BY CHAT LINK (Edit 19)
====================

The scheduler's group used to be set only by pressing ADD
TARGET inside that group. Now the admin sends a chat link from
anywhere; the bot verifies it is in the group and points the
scheduler there. No target is needed — with no targets the
scheduler sends the bare text on schedule.
*/

if ($adminState === "spam_set_group") {

    $parsed = parseChatLink($text);
    if (!$parsed) {
        bot("sendMessage",[
            "chat_id"=>$chat_id,
            "text"=>"❌ لینک چت درست نیست. مثال:
https://t.me/c/1234567890
@groupname"
        ]);
        return;
    }
    $chat = bot("getChat", ["chat_id" => $parsed["chat_id"]]);
    if (empty($chat["ok"]) || empty($chat["result"]["id"])) {
        bot("sendMessage",[
            "chat_id"=>$chat_id,
            "text"=>"❌ گروه پیدا نشد — ربات باید توی گروه باشه."
        ]);
        return;
    }
    $gid = (int)$chat["result"]["id"];
    // Edit 25 — validate the group BEFORE storing it: a PV id can
    // never be a spam group, and a group the bot is not in can
    // never receive a message. A bad group can no longer be stored.
    if ($gid > 0) {
        bot("sendMessage",[
            "chat_id"=>$chat_id,
            "text"=>"❌ این آیدی پی‌وی یه کاربره، نه گروه — لینک گروه رو بفرست."
        ]);
        return;
    }
    $member = bot("getChatMember", ["chat_id" => $gid, "user_id" => (int)BOT_ID]);
    $mstatus = $member["result"]["status"] ?? "";
    if (empty($member["ok"]) || !in_array($mstatus, ["member", "administrator", "creator"], true)) {
        bot("sendMessage",[
            "chat_id"=>$chat_id,
            "text"=>"❌ ربات توی این گروه نیست — اول ربات رو به گروه اضافه کن، بعد لینکش رو بفرست."
        ]);
        return;
    }
    setSpamChat($gid);
    // Edit 23: the answered prompt loses its ✖ کنسل button.
    clearPromptKeyboard($user_id);
    clearAdminState($user_id);
    $gname = trim($chat["result"]["title"] ?? "");
    if ($gname === "") {
        $gname = !empty($chat["result"]["username"]) ? "@" . $chat["result"]["username"] : (string)$gid;
    }
    bot("sendMessage",[
        "chat_id"=>$chat_id,
        "text"=>"✅ گروه اسپم تنظیم شد: " . $gname . "
بدون تارگت هم کار می‌کنه — فقط متن رو با ✏️ CHANGE TEXT بذار و ▶️ START رو بزن."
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
ENEMY-ALL MODE (Edit 112)
====================

.تنظیم دشمن همه: EVERY entered attacker replies to this one
enemy message — the main bot plus every relay token (tokens
are capped at 10 on entry, so at most 11 senders; the slice
below is the hard guard for a legacy DB with more rows). The
sender pool is the same getActiveSenders() pool as normal
mode, so an attacker muted in this group stays silent here
too. Each sender gets its own enemy_texts text, rotating by
reply_count (pickEnemyTextsForAttackers): no duplicates in a
round while enough distinct texts exist.

Unlike normal mode (no delay gate, below), all-mode DOES
respect the per-enemy delay as a cooldown between rounds —
one enemy message already fans out to every attacker, so
rapid-fire messages inside the delay window get no second
fan-out. enemy_system / enabled gates above apply unchanged.
A failed sender is not retried through another attacker:
every other attacker is already sending its own reply, and a
retry would double-send from that bot.
*/

if (!empty($enemy["all_attackers"])) {

    $delay112 = max(0, (int)($enemy["delay"] ?? 0));
    $lastReply112 = (int)($enemy["last_reply"] ?? 0);
    if ($delay112 > 0 && $lastReply112 > 0 && (time() - $lastReply112) < $delay112) {
        return;
    }

    $senders112 = array_slice(getActiveSenders($chat_id), 0, 11);
    if (!$senders112) {
        return;
    }

    $texts112 = pickEnemyTextsForAttackers(
        count($senders112),
        (int)($enemy["reply_count"] ?? 0)
    );
    if (!$texts112) {
        return;
    }

    foreach ($senders112 as $i112 => $sender112) {
        $replyData112 = [
            "chat_id" => $chat_id,
            "text" => $texts112[$i112],
            "parse_mode" => "HTML",
            "disable_web_page_preview" => true,
            "reply_to_message_id" => $message_id
        ];
        if ($sender112 === null) {
            bot("sendMessage", $replyData112);
        } else {
            botWithToken($sender112["token"], "sendMessage", $replyData112);
        }
    }

    // One round = one reply_count bump (it is also the text
    // rotation offset for the next round), even if some
    // senders failed — same attempt-counting as normal mode.
    $stmt = $db->prepare("
        UPDATE enemies
        SET last_reply = ?, reply_count = reply_count + 1
        WHERE user_id = ?
    ");
    $stmt->execute([time(), $user_id]);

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
The delay setting is kept in the database but no longer drops
replies in normal mode (all-mode above still uses it as a
cooldown between fan-out rounds).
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

// Edit 92: try EVERY active attacker in rotation order until
// one lands — a relay out of the group used to swallow the
// reply silently, so only the main attacker seemed to answer.
$sent92 = false;
for ($try92 = 0; $try92 < count($senders); $try92++) {
    $sender = $senders[($senderIndex + $try92) % count($senders)];
    $res92 = $sender === null
        ? bot("sendMessage", $replyData)
        : botWithToken($sender["token"], "sendMessage", $replyData);
    if (!empty($res92["ok"])) { $sent92 = true; break; }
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