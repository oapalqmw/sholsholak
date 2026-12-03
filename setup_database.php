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

echo "Database schema is ready.\n";
?>
