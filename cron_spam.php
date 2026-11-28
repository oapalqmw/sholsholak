<?php

require_once "config.php";
require_once "database.php";
require_once "functions.php";


/*
====================
GET SCHEDULER
====================
*/

global $db;

$scheduler = getScheduler();

if(!$scheduler){
    exit;
}


/*
====================
CHECK ENABLE
====================
*/

if((int)($scheduler["enabled"] ?? 0) !== 1){
    exit;
}


/*
====================
CHECK TEXT
====================
*/

$text = trim($scheduler["text"] ?? "");

if($text === ""){
    exit;
}


/*
====================
CHECK TARGETS
====================
*/

$targets = getSpamTargets();

if(!$targets){
    exit;
}


/*
====================
CHECK DELAY
====================
*/

$delay = (int)($scheduler["delay"] ?? 60);

if($delay < 60){
    $delay = 60;
}


/*
====================
CHECK LAST SEND
====================
*/

$last_send = (int)($scheduler["last_send"] ?? 0);

if((time() - $last_send) < $delay){
    exit;
}


/*
====================
BUILD TARGET MENTIONS (HTML text_mention)
====================

برای هر تارگت یک لینک قابل کلیک واقعی می‌سازیم:
- اگر یوزرنیم داشت       -> <a href="tg://user?id=UID">@username</a>
- اگر یوزرنیم نداشت     -> <a href="tg://user?id=UID">first_name</a>
- اگر user_id هم نبود   -> رد می‌کنیم (راهی برای تگ نیست)

نکته: tg://user?id=UID دقیقاً همون لینکیه که وقتی تو تلگرام @ می‌زنی
و شخص بدون یوزرنیم رو انتخاب می‌کنی، کلاینت می‌سازه. با parse_mode=HTML
این لینک به صورت mention آبی نمایش داده می‌شه و کاربر رو نوتیفای می‌کنه.
*/

$mentions = [];

foreach($targets as $target){

    $user_id    = (int)($target["user_id"] ?? 0);
    $username   = ltrim(trim($target["username"] ?? ""), "@");
    $first_name = trim($target["first_name"] ?? "");

    // بدون user_id هیچ راهی برای تگ کردن نیست
    if($user_id <= 0){
        continue;
    }

    // escape کردن مقادیر برای جلوگیری از خراب شدن HTML
    $first_name_esc = htmlspecialchars($first_name, ENT_QUOTES | ENT_HTML5, "UTF-8");
    $username_esc   = htmlspecialchars($username,   ENT_QUOTES | ENT_HTML5, "UTF-8");

    if($username !== ""){
        // یوزرنیم داره: نمایش به صورت @username ولی لینک روی user_id
        $display = "@" . $username_esc;
    }elseif($first_name !== ""){
        // یوزرنیم نداره ولی اسم داره
        $display = $first_name_esc;
    }else{
        // هیچی نداره
        $display = "User";
    }

    $mentions[] =
        '<a href="tg://user?id=' . $user_id . '">'
        . $display
        . '</a>';
}


/*
====================
CHECK MENTIONS
====================
*/

if(!$mentions){
    exit;
}


/*
====================
BUILD FINAL MESSAGE
====================

$text از scheduler از قبل HTML است (وقتی ادمین با @ تگ می‌فرستاد
تو texts.php به HTML تبدیل شده). پس escape دوباره نمی‌کنیم.
فقط mention های تارگت‌ها رو اضافه می‌کنیم.
*/

$text .= "\n\n" . implode("\n", $mentions);


/*
====================
GET SPAM CHAT
====================
*/

$stmt = $db->query("
    SELECT chat_id
    FROM spam_settings
    WHERE id = 1
    LIMIT 1
");

$spamSettings = $stmt->fetch(PDO::FETCH_ASSOC);

$chat_id = $spamSettings["chat_id"] ?? null;

if(!$chat_id){
    exit;
}


/*
====================
SEND SPAM
====================
*/

$result = bot("sendMessage",[
    "chat_id"=>$chat_id,
    "text"=>$text,
    "parse_mode"=>"HTML",
    "disable_web_page_preview"=>true
]);


/*
====================
CHECK SEND RESULT
====================
*/

if(!empty($result["ok"])){

    updateSchedulerLastSend();

}

?>
