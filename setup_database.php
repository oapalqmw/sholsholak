<?php
// Run once from the command line when installing a fresh copy.
// Existing installations already have these tables; do not run this on every update.
if (PHP_SAPI !== "cli") {
    http_response_code(403);
    exit("CLI only");
}

try {

    $db = new PDO("sqlite:" . (getenv("DB_PATH") ?: __DIR__ . "/attack.db"));

    $db->setAttribute(
        PDO::ATTR_ERRMODE,
        PDO::ERRMODE_EXCEPTION
    );


    /*
    ====================
    ENEMIES
    ====================
    */

    $db->exec("
    CREATE TABLE IF NOT EXISTS enemies(

        id INTEGER PRIMARY KEY AUTOINCREMENT,

        user_id INTEGER UNIQUE,

        username TEXT,

        first_name TEXT,

        delay INTEGER DEFAULT 1,

        last_reply INTEGER DEFAULT 0,

        reply_count INTEGER DEFAULT 0,

        enabled INTEGER DEFAULT 1,

        added_by INTEGER,

        created_at INTEGER

    )
    ");



    /*
    ====================
    ENEMY TEXTS
    ====================
    */

    $db->exec("
    CREATE TABLE IF NOT EXISTS enemy_texts(

        id INTEGER PRIMARY KEY AUTOINCREMENT,

        text TEXT

    )
    ");




    /*
    ====================
    SETTINGS
    ====================
    */

    $db->exec("
    CREATE TABLE IF NOT EXISTS settings(

        id INTEGER PRIMARY KEY,

        system INTEGER DEFAULT 1,

        enemy_system INTEGER DEFAULT 1,

        delay INTEGER DEFAULT 1

    )
    ");




    $db->exec("
    INSERT OR IGNORE INTO settings
    (
        id,
        system,
        enemy_system,
        delay
    )
    VALUES
    (
        1,
        1,
        1,
        1
    )
    ");




    /*
    ====================
    ADMIN STATES
    ====================
    */

    $db->exec("
    CREATE TABLE IF NOT EXISTS admin_states(

        admin_id INTEGER,

        state TEXT,

        PRIMARY KEY(admin_id)

    )
    ");

/*
====================
PANEL SESSIONS
====================
*/

$db->exec("
CREATE TABLE IF NOT EXISTS panel_sessions(

    chat_id INTEGER,
    message_id INTEGER,
    created_at INTEGER,

    PRIMARY KEY(chat_id,message_id)

)
");


}catch(Exception $e){

    die(
        "DATABASE ERROR: ".$e->getMessage()
    );

}

/*
====================
SCHEDULER
====================
*/

$db->exec("
CREATE TABLE IF NOT EXISTS scheduler(

    id INTEGER PRIMARY KEY,

    enabled INTEGER DEFAULT 0,

    chat_id INTEGER,

    username TEXT,

    text TEXT,

    delay INTEGER DEFAULT 60,

    last_send INTEGER DEFAULT 0

)
");

// ADD USER ID FOR TARGET TAG
try {

    $db->exec("
        ALTER TABLE scheduler 
        ADD COLUMN user_id INTEGER
    ");

}catch(Exception $e){

}

$db->exec("
INSERT OR IGNORE INTO scheduler
(
    id,
    enabled,
    delay,
    last_send
)
VALUES
(
    1,
    0,
    60,
    0
)
");


// Rotation counter for the scheduled spam sender (main + relay bots
// take turns, like .spam). Added after the scheduler table.
try {

    $db->exec("
        ALTER TABLE scheduler
        ADD COLUMN send_count INTEGER DEFAULT 0
    ");

}catch(Exception $e){

}

/*
====================
SPAM TARGETS
====================
*/

$db->exec("
CREATE TABLE IF NOT EXISTS spam_targets(

    id INTEGER PRIMARY KEY AUTOINCREMENT,

    user_id INTEGER UNIQUE,

    username TEXT,

    first_name TEXT,

    created_by INTEGER,

    created_at INTEGER

)
");


/*
====================
SPAM SETTINGS
====================
*/

$db->exec("
CREATE TABLE IF NOT EXISTS spam_settings(

    id INTEGER PRIMARY KEY,

    enabled INTEGER DEFAULT 0,

    text TEXT DEFAULT '',

    delay INTEGER DEFAULT 60,

    last_send INTEGER DEFAULT 0

)
");

$db->exec("
INSERT OR IGNORE INTO spam_settings
(
    id,
    enabled,
    text,
    delay,
    last_send
)
VALUES
(
    1,
    0,
    '',
    60,
    0
)
");

try {

    $db->exec("
        ALTER TABLE spam_settings
        ADD COLUMN chat_id INTEGER DEFAULT NULL
    ");

} catch(Exception $e) {

}


/*
====================
ADMINS (added with .setadmin / .تنظیم مدیر)
====================
*/

$db->exec("
CREATE TABLE IF NOT EXISTS admins(
    user_id INTEGER UNIQUE,
    username TEXT,
    first_name TEXT,
    added_by INTEGER,
    created_at INTEGER
)
");


/*
====================
OWNERS (added with .setowner / .تنظیم مالک)
Only the main owner (OWNER_ID) can add/remove them. DB owners pass
isOwner(), so all owner-only commands open for them.
====================
*/

$db->exec("
CREATE TABLE IF NOT EXISTS owners(
    user_id INTEGER UNIQUE,
    username TEXT,
    first_name TEXT,
    added_by INTEGER,
    created_at INTEGER
)
");

/*
====================
PER-ADMIN COMMAND PERMISSIONS (mini app toggles, Edit 10)
No row for an admin+key means ALLOWED (default open).
====================
*/

$db->exec("
CREATE TABLE IF NOT EXISTS admin_permissions(
    admin_id INTEGER,
    perm_key TEXT,
    allowed INTEGER DEFAULT 1,
    PRIMARY KEY(admin_id, perm_key)
)
");

/*
====================
RELAY BOT TOKENS (added with .settoken / .ست توکن, max 10)
====================
*/

$db->exec("
CREATE TABLE IF NOT EXISTS bot_tokens(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    token TEXT UNIQUE,
    bot_id INTEGER,
    bot_username TEXT,
    added_by INTEGER,
    created_at INTEGER,
    enabled INTEGER DEFAULT 1
)
");

/*
====================
SAVED MEDIA (stickers + gifs, added with .سیو استیکر / .سیو گیف)
type: 'sticker' or 'gif'. Numbering is positional within each type
(1st saved sticker is #1, 1st saved gif is #1, in save order).
====================
*/

$db->exec("
CREATE TABLE IF NOT EXISTS saved_media(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    type TEXT,
    file_id TEXT,
    file_unique_id TEXT,
    emoji TEXT,
    added_by INTEGER,
    created_at INTEGER
)
");

$db->exec("CREATE INDEX IF NOT EXISTS idx_saved_media_type ON saved_media(type)");

/*
====================
WEBHOOK UPDATE DEDUPLICATION
====================
*/

$db->exec("
CREATE TABLE IF NOT EXISTS processed_updates(
    update_id INTEGER PRIMARY KEY,
    processed_at INTEGER NOT NULL
)
");

// Speeds up periodic cleanup of the webhook deduplication table.
$db->exec("CREATE INDEX IF NOT EXISTS idx_processed_updates_processed_at ON processed_updates(processed_at)");



/*
====================
KNOWN USERS (Edit 13)
====================

Every user the bot ever sees — anyone who /start's it, sends a
dot-command in a group, gets replied to, or opens the mini app —
is remembered here (id + username + first name). @username
resolution checks this table FIRST, before asking Telegram, so
adding someone the bot has already met never fails.
*/

$db->exec("
CREATE TABLE IF NOT EXISTS known_users(

    user_id INTEGER PRIMARY KEY,

    username TEXT,

    first_name TEXT,

    last_seen INTEGER

)
");



/*
====================
PENDING ADMINS / OWNERS / ENEMIES (Edit 13)
====================

A @username the bot has NEVER seen anywhere cannot be resolved
to a numeric id — Telegram's getChat only finds users the bot
already knows. Instead of erroring ("کاربر پیدا نشد"), the
username itself is stored here. The moment that user talks to
the bot (any message, any dot-command, or opening the mini app)
their real id is known and the pending row is migrated to the
real table automatically — so the add NEVER fails and the role
works from the very first message they send.
*/

$db->exec("
CREATE TABLE IF NOT EXISTS pending_admins(

    username TEXT PRIMARY KEY,

    added_by INTEGER,

    created_at INTEGER

)
");

$db->exec("
CREATE TABLE IF NOT EXISTS pending_owners(

    username TEXT PRIMARY KEY,

    added_by INTEGER,

    created_at INTEGER

)
");

$db->exec("
CREATE TABLE IF NOT EXISTS pending_enemies(

    username TEXT PRIMARY KEY,

    added_by INTEGER,

    created_at INTEGER

)
");

$db->exec("
CREATE TABLE IF NOT EXISTS pending_spam_targets(

    username TEXT PRIMARY KEY,

    added_by INTEGER,

    created_at INTEGER

)
");

/*
====================
MINI APP APPEARANCE SETTINGS (Edit 17)
One row per Telegram user: language (fa/en), theme
(purple/blue/black), background (terror/previous).
====================
*/

$db->exec("
CREATE TABLE IF NOT EXISTS user_settings(
    user_id INTEGER PRIMARY KEY,
    lang TEXT DEFAULT 'fa',
    theme TEXT DEFAULT 'purple',
    bg TEXT DEFAULT 'terror',
    updated_at INTEGER
)
");

echo "Database schema is ready.\n";
?>
