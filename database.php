<?php
// Lightweight per-request SQLite connection. Schema creation belongs in setup_database.php.
try {
    $db = new PDO("sqlite:" . (getenv("DB_PATH") ?: __DIR__ . "/attack.db"));
    $db->setAttribute(PDO::ATTR_ERRMODE, PDO::ERRMODE_EXCEPTION);
    $db->setAttribute(PDO::ATTR_DEFAULT_FETCH_MODE, PDO::FETCH_ASSOC);

    // Avoid immediate SQLITE_BUSY failures when webhook/cron requests overlap.
    $db->exec("PRAGMA busy_timeout = 5000");
    $db->exec("PRAGMA temp_store = MEMORY");
} catch (Exception $e) {
    error_log("DATABASE ERROR: " . $e->getMessage());
    http_response_code(500);
    exit("DATABASE ERROR");
}
?>
