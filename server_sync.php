<?php
/*
====================
TEROR — server_sync v2 endpoint (Edit 77)
====================

Dedicated lightweight peer-sync endpoint: POST /server_sync.php
(router.php passes non-/dl/ paths through to php -S, so this file
is reachable as-is). It replaces the Edit 70 action=server_sync
inside miniapp/api.php, which dragged in functions.php + the
initData machinery on every 30s supervisor poll and carried no
account data — an account created on one volume simply did not
exist on the other (stranded accounts, پنل dead after a switch).

This file loads ONLY config.php (constants) + railway_migrate.php
(identity / split / bundle helpers). No functions.php, no
database.php, no Telegram calls.

Request (JSON POST body):
  {action:'server_sync', ts, sig, server_id:'old'|'new',
   domain, region, running_uids:[], known_uids:[], failover:bool,
   epoch_seen:int,
   bundles_enc:{v:2,nonce,tag,ct}   // encrypted [bundle, ...]
   known_fingerprints:{uid:fingerprint}  // optional, skip resend
   force:bool}                       // honoured only from active
Auth: rm_sync_verify_v2 — HMAC over ts + sha256(bundles_enc.ct),
legacy v1 sig accepted during transition, 300s window. The bot
token / sig / body are NEVER logged; errors carry no secrets.

Response (JSON):
  {ok:true, sync_v:2, auth:'v2'|'v1', identity, mode, explicit,
   ratio_new, epoch, assignment:{uid:'old'|'new'}, stranded:[],
   heartbeats:{old,new}, server_time,
   bundles_enc:{v,nonce,tag,ct},       // ALL live accounts+owner
   bundles_meta:[{uid,fingerprint,changed_at,has_session}],
   bundles_unchanged:[uid],            // fingerprint already known
   applied:[uid], skipped:[{uid,status}], rejected:[{uid,error}]}
Bundles replicate both ways every sync (last-writer-wins per
account, see railway_migrate.php Edit 73 spec), so assignment no
longer depends on which volume happens to hold a session:
known_on is passed as null and stranded only reports accounts
whose assigned side still has no bundle/session after this sync.
*/

// Edit 76: ALWAYS JSON, even on fatal/parse error in an included
// file or a missing extension (peer answered HTML -> client
// JSONDecodeError forever, zero selves on new server).
ini_set('display_errors', '0');
ini_set('log_errors', '1');
error_reporting(E_ALL);
ob_start();
$GLOBALS['sync_sent'] = false;
register_shutdown_function(function () {
    if (!empty($GLOBALS['sync_sent'])) return;
    $err = error_get_last();
    while (ob_get_level() > 0) ob_end_clean();
    if (!headers_sent()) {
        header('Content-Type: application/json; charset=utf-8');
        header('Cache-Control: no-store');
        http_response_code(500);
    }
    echo json_encode(['ok' => false, 'sync_v' => 91,
        'error' => 'sync fatal',
        'error_type' => $err ? (int)$err['type'] : 0]);
});
header('Content-Type: application/json; charset=utf-8');
header('Cache-Control: no-store, no-cache, must-revalidate');

function sync_out($data, $code = 200)
{
    $GLOBALS['sync_sent'] = true;
    while (ob_get_level() > 0) ob_end_clean();
    http_response_code($code);
    $json = json_encode($data, JSON_UNESCAPED_UNICODE);
    echo $json === false
        ? '{"ok":false,"sync_v":91,"error":"encode failed"}' : $json;
    exit;
}

if (strtoupper($_SERVER['REQUEST_METHOD'] ?? 'GET') === 'GET') {
    // Manual health check: proves new code + route are live.
    sync_out(['ok' => true, 'sync_v' => 91,
              'endpoint' => 'server_sync', 'time' => time()]);
}
if (strtoupper($_SERVER['REQUEST_METHOD'] ?? 'GET') !== 'POST') {
    sync_out(['ok' => false, 'sync_v' => 91,
              'error' => 'POST only'], 405);
}
if ((int)($_SERVER['CONTENT_LENGTH'] ?? 0) > 16 * 1024 * 1024) {
    sync_out(['ok' => false, 'error' => 'body too large'], 413);
}
$raw = file_get_contents('php://input');
if ($raw === false || strlen($raw) > 16 * 1024 * 1024) {
    sync_out(['ok' => false, 'error' => 'body too large'], 413);
}
$input = json_decode($raw, true);
if (!is_array($input)
    || (($input['action'] ?? 'server_sync') !== 'server_sync')) {
    sync_out(['ok' => false, 'error' => 'bad request'], 400);
}

try {
    require_once __DIR__ . '/config.php';
    require_once __DIR__ . '/railway_migrate.php';
} catch (Throwable $e) {
    error_log('server_sync include failed: ' . get_class($e));
    sync_out(['ok' => false, 'sync_v' => 91,
              'error' => 'sync include failed'], 500);
}

// Edit 80: prove arrival + apply outcome in deploy logs
// (POSTs returned 200 with no visible bundle log before).
error_log('server_sync POST received caller='
    . (string)($input['server_id'] ?? '?')
    . ' bytes=' . strlen((string)$raw));
$token = getenv('BOT_TOKEN') ?: (defined('TOKEN') ? TOKEN : '');
$ownerId = defined('OWNER_ID') ? (int)OWNER_ID : 0;
$ctString = '';
if (isset($input['bundles_enc']) && is_array($input['bundles_enc'])
    && is_string($input['bundles_enc']['ct'] ?? null)) {
    $ctString = $input['bundles_enc']['ct'];
}
$auth = rm_sync_verify_v2($token, (int)($input['ts'] ?? 0),
    (string)($input['sig'] ?? ''), $ctString);
if ($auth === false) {
    error_log('server_sync auth failed caller_fp='
        . (string)($input['token_fp'] ?? '?') . ' mine_fp='
        . substr(hash('sha256', (string)$token), 0, 12));
    sync_out(['ok' => false, 'error' => 'token_mismatch',
              'sync_v' => 91,
              'token_fp' => substr(hash('sha256', (string)$token), 0, 12)], 401);
}
$caller = ($input['server_id'] ?? '') === 'new' ? 'new'
    : ((($input['server_id'] ?? '') === 'old') ? 'old' : '');
if ($caller === '') {
    sync_out(['ok' => false, 'error' => 'bad server_id'], 400);
}

try {
    $dbPath = getenv('DB_PATH') ?: (__DIR__ . '/attack.db');
    $dbDir = dirname($dbPath);
    if (!is_dir($dbDir)) @mkdir($dbDir, 0775, true);
    $db = new PDO('sqlite:' . $dbPath);
    $db->setAttribute(PDO::ATTR_ERRMODE, PDO::ERRMODE_EXCEPTION);
    $db->setAttribute(PDO::ATTR_DEFAULT_FETCH_MODE, PDO::FETCH_ASSOC);
    $db->exec('PRAGMA busy_timeout = 5000');
    $db->exec('PRAGMA temp_store = MEMORY');

    try {
        $state = rm_db_load($db);
    } catch (Throwable $e) {
        $state = null;
    }
    if ($state === null) {
        $state = rm_new_state(getenv('RAILWAY_PUBLIC_DOMAIN') ?: '');
    }
    $cfg = ['own_domain' => getenv('RAILWAY_PUBLIC_DOMAIN') ?: ''];
    // Edit 71: fresh webhook-probe cache wins over diverging
    // state copies (both-peer bug killed پنل everywhere).
    try {
        $wa = rm_state_kv_get($db, 'webhook_active_server', '');
        $waAt = (int)rm_state_kv_get($db, 'webhook_active_at', '0');
        if (($wa === 'old' || $wa === 'new') && time() - $waAt < 600) {
            $cfg['webhook_active'] = $wa;
        }
    } catch (Throwable $e) {
    }
    $identity = rm_server_identity($state, $cfg);
    $now = time();
    // Edit 74: newest split config wins, either direction.
    try { rm_split_config_adopt($db, $input['split'] ?? null); } catch (Throwable $e) {}

    // Record the caller's heartbeat (running/known accounts).
    if ($caller !== $identity['this_server']) {
        try {
            rm_heartbeat_write($db, $caller, [
                'domain' => (string)($input['domain'] ?? ''),
                'region' => $input['region'] ?? null,
                'running_uids' => array_map('intval',
                    (array)($input['running_uids'] ?? [])),
                'connected_uids' => array_map('intval',
                    (array)($input['connected_uids'] ?? [])),
                'known_uids' => array_map('intval',
                    (array)($input['known_uids'] ?? [])),
                'failover' => !empty($input['failover']),
                'epoch_seen' => (int)($input['epoch_seen'] ?? 0),
                // Edit 77: caller's version for the peer-old
                // warning in تنظیمات ریلوی.
                'sync_v' => isset($input['sync_v'])
                    ? (int)$input['sync_v'] : null,
            ], $now);
            if (isset($input['sync_v'])) {
                rm_peer_sync_record($db, $caller,
                    (int)$input['sync_v'], $now);
            }
        } catch (Throwable $e) {
        }
    }

    // Incoming bundles: encrypted list preferred; a plaintext
    // 'bundles' list is accepted only for the transition (the v2
    // sig binds bundles_enc.ct, so plaintext is v1-grade trust).
    $incoming = [];
    if (isset($input['bundles_enc'])) {
        $plain = rm_sync_decrypt($token, $input['bundles_enc']);
        $decoded = $plain === null ? null : json_decode($plain, true);
        if (!is_array($decoded)) {
            sync_out(['ok' => false,
                      'error' => 'bundles decrypt failed'], 400);
        }
        $incoming = $decoded;
    } elseif (isset($input['bundles']) && is_array($input['bundles'])) {
        $incoming = $input['bundles'];
    }
    if (count($incoming) > 200) {
        sync_out(['ok' => false, 'error' => 'too many bundles'], 413);
    }
    // Force (overwrite newer local) only from the webhook-active
    // server: the caller is active and we are not. An explicit
    // force flag from the non-active side is ignored.
    $callerIsActive = $caller === $identity['active_server']
        && $caller !== $identity['this_server'];
    $force = $callerIsActive;

    $applied = [];
    $skipped = [];
    $rejected = [];
    $incomingUids = [];
    foreach ($incoming as $bundle) {
        $result = rm_apply_account_bundle($db, $bundle, $dbDir, [
            'owner_id' => $ownerId,
            'now' => $now,
            'force' => $force,
            'source' => $caller,
        ]);
        if ($result['uid'] > 0) {
            $incomingUids[] = $result['uid'];
        }
        if ($result['status'] === 'applied') {
            $applied[] = $result['uid'];
        } elseif ($result['status'] === 'rejected') {
            $rejected[] = ['uid' => $result['uid'],
                           'error' => $result['error'] ?? 'rejected'];
        } else {
            $skipped[] = ['uid' => $result['uid'],
                          'status' => $result['status']];
        }
    }

    // Live accounts AFTER applying incoming bundles, so a freshly
    // replicated account joins the partition in the same sync.
    $accounts = [];
    try {
        $rows = $db->query(
            'SELECT user_id, username, first_name, expires_at '
            . 'FROM selfbot_accounts')->fetchAll(PDO::FETCH_ASSOC);
        foreach ($rows as $r) {
            $exp = (int)($r['expires_at'] ?? 0);
            if ($exp === 0 || $exp > $now) {
                $accounts[] = $r;
            }
        }
    } catch (Throwable $e) {
    }
    if ($ownerId > 0) {
        $accounts[] = ['user_id' => $ownerId,
            'first_name' => 'اونر اصلی (رودی)', 'username' => ''];
    }
    $view = rm_split_refresh_assignment($db, $state, $cfg,
        $accounts, $ownerId);

    // Bundles replicate now, so known_on must not block the
    // partition: recompute with null and persist that map (the
    // view's map may still carry the old stranded fallback).
    $uids = [];
    foreach ($accounts as $a) {
        $uid = (int)($a['user_id'] ?? 0);
        if ($uid > 0) {
            $uids[] = $uid;
        }
    }
    $uids = array_values(array_unique($uids));
    $computed = rm_compute_assignment($uids, $view['mode'],
        $view['ratio_new'], $identity['active_server'], $ownerId, null);
    $map = $computed['map'];
    // Edit 75: $map is DESIRED; never persist as effective.
    // Merge caller handover records (newer wins).
    try {
        $remoteHo = $input['handover'] ?? null;
        if (is_array($remoteHo) && $remoteHo) {
            $localHo = json_decode((string)rm_state_kv_get(
                $db, 'split_handover_json', '{}'), true);
            if (!is_array($localHo)) $localHo = [];
            foreach ($remoteHo as $k => $v) {
                if (!is_array($v)) continue;
                $cur = $localHo[$k] ?? [];
                $rAt = (int)($v['since'] ?? $v['started'] ?? 0);
                $cAt = (int)($cur['since'] ?? $cur['started'] ?? 0);
                // Edit 81: strictly newer (seq, then clock).
                if ((int)($v['seq'] ?? 0) > (int)($cur['seq'] ?? 0)
                    || ((int)($v['seq'] ?? 0) === (int)($cur['seq'] ?? 0)
                        && $rAt > $cAt)) $localHo[$k] = $v;
            }
            rm_state_kv_set($db, 'split_handover_json',
                json_encode($localHo, JSON_UNESCAPED_UNICODE));
        }
    } catch (Throwable $e) {
    }

    // Outgoing bundles for ALL live accounts (+ owner), not only
    // the caller's assigned ones: the peer stays a warm standby
    // for split changes and failover. Skip resending a bundle
    // whose fingerprint the caller already holds.
    $knownFp = [];
    foreach ((array)($input['known_fingerprints'] ?? []) as $k => $v) {
        if (is_string($v)) {
            $knownFp[(int)$k] = strtolower(trim($v));
        }
    }
    $outgoing = [];
    $bundlesMeta = [];
    $unchanged = [];
    $localSession = [];
    foreach ($uids as $uid) {
        $bundle = rm_export_account_bundle($db, $uid, $dbDir, [
            'owner_id' => $ownerId,
            'now' => $now,
        ]);
        if ($bundle === null) {
            continue;
        }
        $hasSession = rm_bundle_has_session($bundle);
        $localSession[$uid] = $hasSession;
        $bundlesMeta[] = [
            'uid' => $uid,
            'fingerprint' => $bundle['fingerprint'],
            'changed_at' => $bundle['changed_at'],
            'has_session' => $hasSession,
        ];
        if (($knownFp[$uid] ?? '') === $bundle['fingerprint']) {
            $unchanged[] = $uid;
            continue;
        }
        $outgoing[] = $bundle;
    }

    // Stranded = assigned side still has no bundle/session after
    // this sync. Empty whenever a bundle was present either way.
    $callerKnown = array_map('intval',
        (array)($input['known_uids'] ?? []));
    $outgoingUids = array_map(function ($b) {
        return (int)$b['uid'];
    }, $outgoing);
    $stranded = [];
    foreach ($map as $uid => $sid) {
        if ($sid === $identity['this_server']) {
            $has = !empty($localSession[$uid])
                || in_array($uid, $incomingUids, true);
        } else {
            $has = in_array($uid, $callerKnown, true)
                || in_array($uid, $incomingUids, true)
                || (in_array($uid, $outgoingUids, true)
                    && !empty($localSession[$uid]))
                || in_array($uid, $unchanged, true);
        }
        if (!$has) {
            $stranded[] = (int)$uid;
        }
    }

    // Empty main/user sections must encode as {} not [] so the
    // Python side always sees dicts.
    foreach ($outgoing as &$outBundle) {
        foreach (['main', 'user'] as $section) {
            if (($outBundle[$section] ?? []) === []) {
                $outBundle[$section] = new stdClass();
            }
        }
    }
    unset($outBundle);
    error_log('server_sync caller=' . $caller
        . ' incoming=' . count($incoming)
        . ' applied=' . count($applied)
        . ' skipped=' . count($skipped)
        . ' rejected=' . count($rejected)
        . ' outgoing=' . count($outgoing));
    $bundlesJson = json_encode($outgoing,
        JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES);
    sync_out([
        'ok' => true,
        'sync_v' => 91,
        'token_fp' => substr(hash('sha256', (string)$token), 0, 12),
        'auth' => $auth,
        'identity' => $identity,
        'mode' => $view['mode'],
        'explicit' => $view['mode'] === 'split',
        'explicit87' => !empty($view['explicit87']),
        'ratio_new' => $view['ratio_new'],
        'epoch' => $view['epoch'],
        'split_updated_at' => $view['updated_at'] ?? 0,
        'assignment' => $map, // desired (Edit 75)
        'desired_assignment' => $map,
        'handover' => json_decode((string)rm_state_kv_get(
            $db, 'split_handover_json', '{}'), true) ?: [],
        'stranded' => $stranded,
        'heartbeats' => $view['heartbeats'],
        'server_time' => $now,
        'bundles_enc' => rm_sync_encrypt($token,
            $bundlesJson === false ? '[]' : $bundlesJson),
        'bundles_meta' => $bundlesMeta,
        'bundles_unchanged' => $unchanged,
        'applied' => $applied,
        'skipped' => $skipped,
        'rejected' => $rejected,
    ]);
} catch (Throwable $e) {
    // Class only: messages can carry paths/SQL values, and this
    // endpoint must never log secrets or payload fragments.
    error_log('server_sync failed: ' . get_class($e));
    sync_out(['ok' => false, 'error' => 'sync failed'], 500);
}
