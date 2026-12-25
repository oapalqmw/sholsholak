<?php
/* Edit 92 FULL ROLLBACK: server sync DISABLED.
 * Single server (old) only — no peer bundles are accepted or
 * applied ever again (applying them over local panel/helper/
 * login state is what broke پنل every minute). Parent stops
 * the new-server deployment; this endpoint stays as a loud
 * tombstone so any stale caller fails visibly, never silently
 * overwrites state. */
header("Content-Type: application/json; charset=utf-8");
header("Cache-Control: no-store, no-cache, must-revalidate");
http_response_code(410);
echo json_encode(['ok' => false, 'sync_v' => 118,
    'error' => 'disabled_single_server',
    'single_server92' => true], JSON_UNESCAPED_UNICODE);
