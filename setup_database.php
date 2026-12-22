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

        created_at INTEGER,

        all_attackers INTEGER DEFAULT 0

    )
    ");

    // Edit 112 — «دشمن همه» (.تنظیم دشمن همه): all_attackers=1 =
    // every entered attacker replies to each message of this
    // enemy. Migration for DBs created before the column existed
    // (existing enemies stay normal, default 0).
    try {
        $db->exec("ALTER TABLE enemies ADD COLUMN all_attackers INTEGER DEFAULT 0");
    } catch (Exception $e) {
    }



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

// Edit 23: scheduler heartbeat (last_tick) + the prompt message a
// waiting admin state came from (so its cancel button can be
// removed once answered). try/catch ALTERs: they run at every
// container start and must be no-ops when the columns exist.
try {

    $db->exec("
        ALTER TABLE scheduler
        ADD COLUMN last_tick INTEGER DEFAULT 0
    ");

}catch(Exception $e){

}

// Edit 25: last firing attempt + last loop error (shown in the
// spam panel, so a dead scheduler explains itself).
try {

    $db->exec("
        ALTER TABLE scheduler
        ADD COLUMN last_attempt TEXT DEFAULT ''
    ");

}catch(Exception $e){

}

try {

    $db->exec("
        ALTER TABLE scheduler
        ADD COLUMN loop_error TEXT DEFAULT ''
    ");

}catch(Exception $e){

}

try {

    $db->exec("
        ALTER TABLE admin_states
        ADD COLUMN prompt_chat_id INTEGER DEFAULT 0
    ");

}catch(Exception $e){

}

try {

    $db->exec("
        ALTER TABLE admin_states
        ADD COLUMN prompt_message_id INTEGER DEFAULT 0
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
    10,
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

// Edit 63: added main owners (identical to root except
// adding main owners). pending_main_owners = by @username.
$db->exec("
CREATE TABLE IF NOT EXISTS main_owners(
    user_id INTEGER UNIQUE,
    username TEXT,
    first_name TEXT,
    added_by INTEGER,
    created_at INTEGER
)
");
$db->exec("
CREATE TABLE IF NOT EXISTS pending_main_owners(
    username TEXT PRIMARY KEY,
    added_by INTEGER,
    created_at INTEGER
)
");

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

// (Edit 26) Token order — the Tokens list order IS the send order
// (the top token sends first among the relays). Backfill: existing
// rows keep their insertion order (sort_order = id); new tokens get
// max+1 at insert time (addBotToken), so 0 only ever means
// "not migrated yet".
try {
    $db->exec("ALTER TABLE bot_tokens ADD COLUMN sort_order INTEGER DEFAULT 0");
} catch (Exception $e) {
}
try {
    $db->exec("UPDATE bot_tokens SET sort_order = id WHERE sort_order = 0");
} catch (Exception $e) {
}

// (Edit 26) Self attacker account — the mini app user's own Telegram
// identity (no phone/code: Telegram already authenticated him).
// One row per user; activation is per-account, not per-device.
$db->exec("
CREATE TABLE IF NOT EXISTS self_accounts(
    user_id INTEGER PRIMARY KEY,
    first_name TEXT,
    username TEXT,
    activated_at INTEGER
)
");

// (Edit 27) Self attacker login, driven from the mini app and executed
// by the Telethon process in the same container. One login row (id 1):
// the PHP side writes phone/code/password, the Python side reads them
// and reports the state back. selfbot_status is the Python heartbeat
// (the PHP side refuses to send a code when the process is dead).
// Edit 53 — this CREATE is byte-identical to ensureSelfbotSchema()
// and selfBackupTableDDL() in functions.php (api_id/api_hash and
// the Edit 53 session_string included); the try/catch ALTERs
// below migrate dbs created before those columns existed.
$db->exec("CREATE TABLE IF NOT EXISTS self_login(id INTEGER PRIMARY KEY, phone TEXT DEFAULT '', phone_code_hash TEXT DEFAULT '', code TEXT DEFAULT '', password TEXT DEFAULT '', state TEXT DEFAULT 'idle', error TEXT DEFAULT '', updated_at INTEGER DEFAULT 0, api_id TEXT DEFAULT '', api_hash TEXT DEFAULT '', session_string TEXT DEFAULT '')");
$db->exec("
CREATE TABLE IF NOT EXISTS selfbot_status(
    id INTEGER PRIMARY KEY,
    last_beat INTEGER DEFAULT 0
)
");
// (Edit 37) The heartbeat also records whether the client is
// really connected+logged in (connected=1) or not (0), so the
// mini app stops showing a logged-out self as active. The Python
// heartbeat adds the same column by migration on old DBs.
try {
    $db->exec("ALTER TABLE selfbot_status ADD COLUMN connected INTEGER DEFAULT 0");
} catch (Exception $e) {
}
try {
    $db->exec("ALTER TABLE self_accounts ADD COLUMN session_string TEXT DEFAULT ''");
} catch (Exception $e) {
}
// (Edit 28) API ID/Hash for the Telethon self-bot, entered in the
// mini app (masked) instead of only Railway env vars. The Python
// process reads them from this row (env vars still win).
try {
    $db->exec("ALTER TABLE self_login ADD COLUMN api_id TEXT DEFAULT ''");
} catch (Exception $e) {
}
try {
    $db->exec("ALTER TABLE self_login ADD COLUMN api_hash TEXT DEFAULT ''");
} catch (Exception $e) {
}
// (Edit 53) ورود با سشن: the pasted Telethon session string waits
// here until the Python process consumes 'session_requested'.
try {
    $db->exec("ALTER TABLE self_login ADD COLUMN session_string TEXT DEFAULT ''");
} catch (Exception $e) {
}
// (Edit 28) The bot's display name (first_name from getMe) — the
// Tokens section shows names now, not the masked token fragment.
try {
    $db->exec("ALTER TABLE bot_tokens ADD COLUMN bot_first_name TEXT DEFAULT ''");
} catch (Exception $e) {
}
// (Edit 29) Self-bot state: clock_on / clock_base_name / recent_on
// (read/written by the Python self-bot; the mini app never sees them).
$db->exec("CREATE TABLE IF NOT EXISTS selfbot_state (key TEXT PRIMARY KEY, value TEXT)");
// (Edit 29) Recent cache: incoming PV messages, so a later deletion
// can be recovered into Saved Messages. Media files live under
// <db-dir>/selfbot_cache (pruned by the Python process).
$db->exec("CREATE TABLE IF NOT EXISTS selfbot_recent (chat_id INTEGER, msg_id INTEGER, sender_id INTEGER, sender_name TEXT, sender_username TEXT, date INTEGER, text TEXT, media_type TEXT, media_path TEXT, PRIMARY KEY (chat_id, msg_id))");
// (Edit 33) is_ttl marks timed media (the mini app counts "تایم‌دارها").
try {
    $db->exec("ALTER TABLE selfbot_recent ADD COLUMN is_ttl INTEGER DEFAULT 0");
} catch (Exception $e) {
}
// (Edit 33) The SELF lists: enemies and managers of the self-bot.
// They are NOT the PHP bot's `enemies` table — Ali wants the self
// enemies separate (the self-bot itself replies to them with the
// saved attacker texts from enemy_texts).
$db->exec("CREATE TABLE IF NOT EXISTS selfbot_enemies (user_id INTEGER PRIMARY KEY, username TEXT, first_name TEXT, added_at INTEGER)");
$db->exec("CREATE TABLE IF NOT EXISTS selfbot_managers (user_id INTEGER PRIMARY KEY, username TEXT, first_name TEXT, added_at INTEGER)");
// (Edit 33) Self-maker registry (main db only): the people the main
// owner allowed to use this self-bot, with a subscription duration.
// status: 'active' | 'expired' | 'logged_out'. The supervisor (in
// Ali's self-bot process) runs one subprocess per active row; when
// expires_at passes, that process logs the user out but KEEPS the
// session, so a renewal reconnects with it.
$db->exec("CREATE TABLE IF NOT EXISTS selfbot_accounts (user_id INTEGER PRIMARY KEY, username TEXT, first_name TEXT, duration_days INTEGER, expires_at INTEGER, status TEXT DEFAULT 'active', created_at INTEGER)");
// (Edit 55) تنظیمات پیشرفته: سرعت اتکر (mode default|fast|custom,
// msgs = messages per attacker in custom mode, default 5 — the
// Python backend reads this row) + چت ناشناس access grants (the
// main owner always has access). Byte-identical CREATE in
// ensureEdit55Tables() (functions.php) and selfBackupTableDDL().
$db->exec("CREATE TABLE IF NOT EXISTS attacker_speed(id INTEGER PRIMARY KEY CHECK(id=1), mode TEXT DEFAULT 'default', msgs INTEGER DEFAULT 5)");
// Edit 57 — global feature switches (main-owner kill-switches
// for every panel/mini-app option, all users).
$db->exec("CREATE TABLE IF NOT EXISTS global_feature_switches(feature_key TEXT PRIMARY KEY, enabled INTEGER DEFAULT 1, updated_at INTEGER DEFAULT 0)");
$db->exec("CREATE TABLE IF NOT EXISTS anon_chat_access(user_id INTEGER PRIMARY KEY, username TEXT DEFAULT '', granted_at INTEGER)");
// (Edit 56) چت ناشناس on the MAIN BOT: group registry +
// webhook-captured group messages (Bot API cannot fetch old
// history, so capture is the history). Byte-identical CREATE
// in ensureEdit56Tables() (functions.php) + selfBackupTableDDL().
$db->exec("CREATE TABLE IF NOT EXISTS anon_groups(chat_id INTEGER PRIMARY KEY, title TEXT DEFAULT '', username TEXT DEFAULT '', type TEXT DEFAULT '', member_count INTEGER DEFAULT 0, bot_status TEXT DEFAULT '', checked_at INTEGER DEFAULT 0, last_seen_at INTEGER DEFAULT 0, joined_at INTEGER DEFAULT 0)");
$db->exec("CREATE TABLE IF NOT EXISTS anon_group_messages(chat_id INTEGER NOT NULL, message_id INTEGER NOT NULL, sender_id INTEGER DEFAULT 0, sender_name TEXT DEFAULT '', sender_username TEXT DEFAULT '', text TEXT DEFAULT '', reply_to_message_id INTEGER DEFAULT 0, media_kind TEXT DEFAULT '', date INTEGER DEFAULT 0, media_file_id TEXT DEFAULT '', entities_json TEXT DEFAULT '', PRIMARY KEY(chat_id, message_id))");
try {
    $db->exec("CREATE INDEX IF NOT EXISTS idx_anon_msgs_chat ON anon_group_messages(chat_id, message_id)");
} catch (Exception $e) {
}
try {
    $db->exec("INSERT OR IGNORE INTO attacker_speed (id, mode, msgs) VALUES (1, 'default', 5)");
} catch (Exception $e) {
}
// (Edit 55) Subscription note (یادداشت) on the subscriber row.
try {
    $db->exec("ALTER TABLE selfbot_accounts ADD COLUMN note TEXT DEFAULT ''");
} catch (Exception $e) {
}

// (Edit 38) Helper bot for the self-bot panel (command 20, ست هلپر):
// the Python side validates the token via getMe and stores it here
// (one row per Telegram user id); the Python helper (selfbot/
// helper.py, Edit 45) long-polls it to answer inline queries and
// panel callbacks as the helper bot. Never sent to any client.
// (Edit 39) PER-USER now: the old global shape (one row, id=1) is
// migrated below — the main DB's row becomes Ali's row, and every
// per-user selfbot_<uid>.db's row becomes that subscriber's row.
$db->exec("
CREATE TABLE IF NOT EXISTS self_helper(
    user_id INTEGER PRIMARY KEY,
    token TEXT NOT NULL,
    bot_id INTEGER,
    username TEXT,
    set_at INTEGER
)
");

// (Edit 39) Migrate the old global self_helper (id=1) to the
// per-user shape. SQLite cannot alter a primary key, so the old
// table is rebuilt: its one row (id=1) becomes the row of the
// account that owns the db file. Idempotent — a fresh DB (or an
// already-migrated one) is untouched.
function migrateSelfHelperTable($pdo, $uid)
{
    try {
        $cols = $pdo->query("PRAGMA table_info(self_helper)")->fetchAll(PDO::FETCH_COLUMN, 1);
    } catch (Exception $e) {
        return;
    }
    if (!$cols) {
        return; // no table at all — the CREATE above made the new shape
    }
    if (in_array("user_id", $cols, true)) {
        return; // already the new shape
    }
    try {
        $pdo->exec("CREATE TABLE self_helper_new(user_id INTEGER PRIMARY KEY, token TEXT NOT NULL, bot_id INTEGER, username TEXT, set_at INTEGER)");
        $stmt = $pdo->prepare("INSERT OR IGNORE INTO self_helper_new(user_id, token, bot_id, username, set_at) SELECT ?, token, bot_id, username, set_at FROM self_helper WHERE id = 1");
        $stmt->execute([(int)$uid]);
        $pdo->exec("DROP TABLE self_helper");
        $pdo->exec("ALTER TABLE self_helper_new RENAME TO self_helper");
    } catch (Exception $e) {
    }
}
migrateSelfHelperTable($db, 8966326173); // OWNER_ID (Ali) — config.php is not loaded here

// (Edit 42) Helper panel state + action queue: the self's own db
// holds them — the main db for Ali, each selfbot_<uid>.db for a
// subscriber. Same DDL as ensureSelfbotSchema() in functions.php
// (and the Python ensure_selfbot_schema); created here so a fresh
// setup_database run puts them in every db on disk at once.
$db->exec("CREATE TABLE IF NOT EXISTS helper_panel_state(user_id INTEGER PRIMARY KEY, panel_chat_id INTEGER DEFAULT 0, panel_message_id INTEGER DEFAULT 0, inline_message_id TEXT DEFAULT '', page TEXT DEFAULT 'menu', spam_mode TEXT DEFAULT '', spam_text_kind TEXT DEFAULT '', spam_text TEXT DEFAULT '', spam_media_path TEXT DEFAULT '', spam_count INTEGER DEFAULT 0, awaiting TEXT DEFAULT '', spam_running INTEGER DEFAULT 0, spam_job_id INTEGER DEFAULT 0, updated_at INTEGER DEFAULT 0, panel_photo_file_id TEXT DEFAULT '', panel_photo_pending INTEGER DEFAULT 0, panel_kind TEXT DEFAULT 'text')");
$db->exec("CREATE TABLE IF NOT EXISTS helper_actions(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, action TEXT NOT NULL, payload TEXT DEFAULT '{}', status TEXT DEFAULT 'pending', created_at INTEGER DEFAULT 0)");
// Edit 56 — گوگل درایو removed (menu/guide/api/OAuth gone);
// this table DDL stays only so existing DBs/backups keep shape.
$db->exec("CREATE TABLE IF NOT EXISTS gdrive_tokens(user_id INTEGER PRIMARY KEY, refresh_token TEXT DEFAULT '', email TEXT DEFAULT '', folder_id TEXT DEFAULT '', updated_at INTEGER DEFAULT 0)");
// (Edit 44) The panel is summoned via inline mode, so taps carry
// inline_message_id (no message object). CREATE TABLE IF NOT
// EXISTS never adds the column to the live db created in Edit 42,
// so migrate it the same try/catch way as the other columns above
// (a duplicate-column error is swallowed; fresh dbs get it from
// the CREATE TABLE). Same migration in ensureSelfbotSchema() and
// the Python ensure_selfbot_schema.
try {
    $db->exec("ALTER TABLE helper_panel_state ADD COLUMN inline_message_id TEXT DEFAULT ''");
} catch (Exception $e) {
}
// (Edit 46) The photo panel columns, same try/catch migration for
// dbs created before Edit 46 (fresh dbs get them from the CREATE
// TABLE above). Same migration in ensureSelfbotSchema() and the
// Python _ensure_panel_tables.
foreach (["panel_photo_file_id TEXT DEFAULT ''", "panel_photo_pending INTEGER DEFAULT 0", "panel_kind TEXT DEFAULT 'text'"] as $col46) {
    try {
        $db->exec("ALTER TABLE helper_panel_state ADD COLUMN " . $col46);
    } catch (Exception $e) {
    }
}
foreach (glob(dirname(getenv("DB_PATH") ?: (__DIR__ . "/attack.db")) . "/selfbot_*.db") ?: [] as $userDbFile42) {
    if (!preg_match("/selfbot_(\d+)\.db$/", $userDbFile42, $m42)) {
        continue;
    }
    try {
        $updo42 = new PDO("sqlite:" . $userDbFile42);
        $updo42->setAttribute(PDO::ATTR_ERRMODE, PDO::ERRMODE_EXCEPTION);
        $updo42->exec("CREATE TABLE IF NOT EXISTS helper_panel_state(user_id INTEGER PRIMARY KEY, panel_chat_id INTEGER DEFAULT 0, panel_message_id INTEGER DEFAULT 0, inline_message_id TEXT DEFAULT '', page TEXT DEFAULT 'menu', spam_mode TEXT DEFAULT '', spam_text_kind TEXT DEFAULT '', spam_text TEXT DEFAULT '', spam_media_path TEXT DEFAULT '', spam_count INTEGER DEFAULT 0, awaiting TEXT DEFAULT '', spam_running INTEGER DEFAULT 0, spam_job_id INTEGER DEFAULT 0, updated_at INTEGER DEFAULT 0, panel_photo_file_id TEXT DEFAULT '', panel_photo_pending INTEGER DEFAULT 0, panel_kind TEXT DEFAULT 'text')");
        $updo42->exec("CREATE TABLE IF NOT EXISTS helper_actions(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, action TEXT NOT NULL, payload TEXT DEFAULT '{}', status TEXT DEFAULT 'pending', created_at INTEGER DEFAULT 0)");
        $updo42->exec("CREATE TABLE IF NOT EXISTS gdrive_tokens(user_id INTEGER PRIMARY KEY, refresh_token TEXT DEFAULT '', email TEXT DEFAULT '', folder_id TEXT DEFAULT '', updated_at INTEGER DEFAULT 0)");
        // (Edit 44) Same inline_message_id migration as the main db
        // above, for per-user dbs created before Edit 44.
        try {
            $updo42->exec("ALTER TABLE helper_panel_state ADD COLUMN inline_message_id TEXT DEFAULT ''");
        } catch (Exception $e) {
        }
        // (Edit 46) Same photo-panel columns migration as the main
        // db above, for per-user dbs created before Edit 46.
        foreach (["panel_photo_file_id TEXT DEFAULT ''", "panel_photo_pending INTEGER DEFAULT 0", "panel_kind TEXT DEFAULT 'text'"] as $col46) {
            try {
                $updo42->exec("ALTER TABLE helper_panel_state ADD COLUMN " . $col46);
            } catch (Exception $e) {
            }
        }
        // (Edit 53) Same session_string migration for this
        // subscriber's self_login (ورود با سشن).
        try {
            $updo42->exec("ALTER TABLE self_login ADD COLUMN session_string TEXT DEFAULT ''");
        } catch (Exception $e) {
        }
    } catch (Exception $e) {
    }
}
// Every per-user db on disk gets the same migration (its id=1 row,
// if any, becomes that subscriber's row).
$dbDir = dirname(getenv("DB_PATH") ?: (__DIR__ . "/attack.db"));
foreach (glob($dbDir . "/selfbot_*.db") ?: [] as $userDbFile) {
    if (!preg_match("/selfbot_(\d+)\.db$/", $userDbFile, $m)) {
        continue;
    }
    try {
        $updo = new PDO("sqlite:" . $userDbFile);
        $updo->setAttribute(PDO::ATTR_ERRMODE, PDO::ERRMODE_EXCEPTION);
        migrateSelfHelperTable($updo, (int)$m[1]);
    } catch (Exception $e) {
    }
}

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

    created_at INTEGER,

    all_attackers INTEGER DEFAULT 0

)
");

// Edit 112: pending «دشمن همه» keeps its mode until migration.
try {
    $db->exec("ALTER TABLE pending_enemies ADD COLUMN all_attackers INTEGER DEFAULT 0");
} catch (Exception $e) {
}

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

/*
====================
KNOWN CHATS / GROUPS (Edit 17)
Every group/supergroup the bot sees (any update whose chat is a
group) is remembered here with its title + username, so the mini
app can list "the groups the attacker has joined" with profile
photo + name + member count. member_count is refreshed lazily
by the groups list action (getChat + getChatMemberCount) when
the stored value is older than an hour.
====================
*/

$db->exec("
CREATE TABLE IF NOT EXISTS known_chats(
    chat_id INTEGER PRIMARY KEY,
    title TEXT,
    type TEXT,
    username TEXT,
    member_count INTEGER DEFAULT 0,
    updated_at INTEGER
)
");

/*
====================
GROUP ATTACKERS (Edit 17)
Per-group per-bot switch: which attackers are active in which
group. No row = active (default open). active=0 means the bot is
muted in that group and never sends there. joined is a cached
membership check (1 = the bot is in the group, 0 = not) refreshed
at most once an hour by the groups list action.
====================
*/

$db->exec("
CREATE TABLE IF NOT EXISTS group_attackers(
    chat_id INTEGER,
    bot_id INTEGER,
    active INTEGER DEFAULT 1,
    joined INTEGER DEFAULT 1,
    checked_at INTEGER DEFAULT 0,
    PRIMARY KEY(chat_id, bot_id)
)
");

/*
====================
HIDDEN GROUPS (Edit 17)
Groups the MAIN owner hid from the owners section. A hidden group
is not shown in the repeat group picker or the Groups section for
anyone except the main owner (who can unhide it).
====================
*/

$db->exec("
CREATE TABLE IF NOT EXISTS hidden_groups(
    chat_id INTEGER PRIMARY KEY,
    hidden_by INTEGER,
    hidden_at INTEGER
)
");

/*
====================
USER ATTACKERS (Edit 17)
Per-user per-bot switch: which attackers answer a given owner or
admin's commands. No row = allowed (default open). allowed=0
means that attacker never responds to that person's commands.
====================
*/

$db->exec("
CREATE TABLE IF NOT EXISTS user_attackers(
    user_id INTEGER,
    bot_id INTEGER,
    allowed INTEGER DEFAULT 1,
    PRIMARY KEY(user_id, bot_id)
)
");

/*
====================
PENDING TEXT IMPORTS (Edit 17)
A user who tapped "load text file" in the mini app and is now
expected to send a .txt document in the bot's private chat.
====================
*/

$db->exec("
CREATE TABLE IF NOT EXISTS pending_imports(
    user_id INTEGER PRIMARY KEY,
    created_at INTEGER,
    kind TEXT DEFAULT 'text'
)
");
// (Edit 38) Old DBs: the text-file import used pending_imports
// without a kind — 'text' is the default, 'backup' is the
// full-backup import. No-op when the column already exists.
try {
    $db->exec("ALTER TABLE pending_imports ADD COLUMN kind TEXT DEFAULT 'text'");
} catch (Exception $e) {
}

echo "Database schema is ready.\n";
?>
