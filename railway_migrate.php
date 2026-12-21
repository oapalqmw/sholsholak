<?php
/*
====================
TEROR — تنظیمات ریلوی / Railway account migration (Edit 61 D + Edit 62 B)
====================

What this is
------------
A step machine that gradually provisions the WHOLE current stack
(PHP webhook bot + mini-app + Telethon self + helper/attacker — all
of it is ONE Railway service running start.sh from the Dockerfile)
on a NEW Railway account, using an API key the user pastes into the
mini-app, and then switches Telegram's webhook from the old domain
to the new one — with a one-call rollback. The old account/service
is NEVER touched by provisioning; the only thing that ever changes
on the "old side" is the Telegram webhook URL, and only after the
new instance passes a health check.

Current deployment shape this mirrors (read from the repo):
- One service, Dockerfile build, CMD sh start.sh: php -l gate,
  storage cleanup, setup_database.php, selfbot/main.py +
  selfbot/helper.py in restart loops, php -S 0.0.0.0:$PORT router.php.
- Webhook: POST https://<domain>/  (index.php). Mini-app:
  https://<domain>/miniapp/ (router.php serves it no-cache).
  Download links: https://<domain>/dl/<name> (router.php Range).
- Volume mounted at /data (500 MB on Trial/Free), DB_PATH=/data/attack.db;
  per-user selfbot DBs, recent cache and dl/ live next to it on /data.
- Variables (names only): BOT_TOKEN, DB_PATH, GFWDEV_LICENSE,
  TELETHON_API_ID, TELETHON_API_HASH, RAILWAY_API_TOKEN.
  PORT and RAILWAY_PUBLIC_DOMAIN are provided by Railway itself.

Safety contract
---------------
- The Railway API key and the bot token are passed in by the caller
  on EVERY call (config array), used only in Authorization headers /
  the Telegram API URL, and are NEVER written into the state, never
  logged, never echoed. Every error/detail string that lands in the
  state is scrubbed of the key, the bot token and every variable
  value first (rm_scrub). Storing the key server-side (encrypted at
  rest, owner-only endpoints) is the integration layer's job.
- Provisioning never deletes or modifies anything on the old
  account, and never switches the webhook. Switch is a separate,
  explicit call (rm_switch) that re-probes health first and
  verifies getWebhookInfo afterwards. Rollback (rm_rollback) points
  the webhook back at the old domain; the new service is left
  running (deleting it is a manual dashboard action, on purpose).
- Every step is idempotent/resumable: IDs are persisted in the
  state as soon as they exist, a finished step is never repeated,
  and project/service/domain are adopted by name if the state was
  lost but the resource already exists on the new account.
- One step per rm_advance() call, so the mini-app can poll and show
  progress (Persian labels via rm_status_view) instead of blocking
  on a multi-minute deploy. The deploy step reports "waiting" while
  Railway builds and is re-checked by the next rm_advance().
- Edit 62 driver: NOTHING ran the steps before (api.php answered a
  hard-coded «در حال آماده‌سازی» forever — the stuck-preparing bug).
  rm_tick($pdo,$cfg) is the driver: the mini-app status poll calls
  it, it takes a non-blocking flock (concurrent polls just read),
  persists a 'running' marker BEFORE each step (crash mid-step is
  detected as stale-running and reset for an idempotent retry),
  advances steps within a time budget, throttles deploy/health
  re-polls via next_poll_at, and fails deploy/health honestly
  after their timeouts instead of waiting forever. Time spent
  with the mini-app closed does not count against the timeouts:
  a stale gap shifts the waiting clocks forward on resume.
  A cron_loop hook could call rm_tick too, but poll-driving is
  enough and needs no other file changed.

Honest limits (v1) — read before promising the user anything
-------------------------------------------------------------
1. GitHub repo access: serviceCreate deploys from a GitHub repo
   (default oapalqmw/sholsholak, private). The NEW Railway account
   must be connected to a GitHub account that can read that repo
   (Railway GitHub App installed + repo granted), otherwise
   serviceCreate/deploy fails with a repo-access error. An account
   API key alone cannot grant repo access. Alternatives: connect
   the same GitHub account to the new Railway account, add the new
   GitHub account as a collaborator, or point cfg['repo'] at a
   public mirror. This is the single most likely failure.
2. Trial/plan limits: a fresh Trial/Free account has limited credit
   ($5 / trial days), 0.5 GB RAM and a 500 MB volume cap — the same
   ceiling the current account has. Dry-run reports trial status
   and remaining credit, but only Railway decides at create time;
   volumeCreate can still fail on plan limits. Nothing here can
   raise those limits.
3. Database/session migration is NOT automatic in v1. The new
   service starts with an EMPTY /data: setup_database.php creates
   fresh tables, so subscribers, enemies, texts, helper tokens and
   — critically — the Telethon sessions in selfbot_*.db do NOT
   exist there until the integration layer exports attack.db +
   selfbot_*.db from the old volume and imports them into the new
   one (backup export/import flow). Until then the new instance is
   a healthy but empty bot: webhook switch alone would lose every
   subscriber/session. Import BEFORE switching, and note the
   overlap hazard: once the DB (with sessions + helper tokens) is
   on the new instance, BOTH instances' self-bots/helpers run at
   the same time until the old service is stopped — duplicate
   replies/actions are possible in that window. Keep the window
   short: import, switch webhook, stop/pause the old service.
4. Domain changes: the new service gets a NEW *.up.railway.app
   domain. Everything that hard-codes the old domain must follow:
   BotFather mini-app URL, /dl/ links already sent to users (they
   keep working only while the old service runs), and any external
   cron hitting the old domain.
5. Downtime window at switch: setWebhook itself is near-instant and
   Telegram queues updates, but updates already delivered to the
   old instance finish there; expect a few seconds of overlap, not
   loss. Rollback is the same operation in reverse.
6. API surface risk: apiToken{workspaces} and
   workspace{customer} are proven in this codebase
   (selfbot/main.py fetch_railway_trial, incl. the Cloudflare
   browser-UA quirk replicated below). The create mutations follow
   Railway's public GraphQL docs but have NOT been run against a
   real account from here (no key available); the first real run
   is the test, which is exactly why provisioning is step-by-step
   with the old account untouched.
7. One service only: cron_loop/cron_* run inside the same service
   today (webhook self-trigger), so there is nothing else to
   provision. If separate Railway cron services are ever added,
   they are not migrated by this file.

Integration surface (see bottom of file for DDL + JSON helpers)
---------------------------------------------------------------
  $state = rm_new_state($oldDomain);
  $dry   = rm_dry_run($cfg);              // creates nothing
  $state = rm_advance($state, $cfg);      // one step; persist state
  $state = rm_retry_failed($state);       // after a failed step
  $state = rm_switch($state, $cfg);       // webhook -> new domain
  $state = rm_rollback($state, $cfg);     // webhook -> old domain
  $view  = rm_status_view($state);        // UI steps + percent

$cfg keys: api_key (required), bot_token (required for switch/
rollback; also copied as BOT_TOKEN variable), repo, branch,
project_name, service_name, workspace_id (pick when the key sees
several), variables (name => value, values never stored/logged),
old_domain, webhook_path ('/'), allowed_updates (array|null),
health_path ('/miniapp/'), set_railway_token_var (bool, default
true: RAILWAY_API_TOKEN on the new service = the new key, so the
مشخصات trial check keeps working there), http (transport callable,
tests inject a stub), sleep (callable), now (callable -> int).
*/

if (!defined('RM_GRAPHQL_URL')) {
    define('RM_GRAPHQL_URL', 'https://backboard.railway.app/graphql/v2');
}
if (!defined('RM_TELEGRAM_API')) {
    define('RM_TELEGRAM_API', 'https://api.telegram.org');
}

/* Step order. Switch/rollback are actions, not provisioning steps. */
function rm_steps()
{
    return [
        'validate_key',
        'create_project',
        'create_service',
        'create_volume',
        'set_variables',
        'create_domain',
        'deploy',
        'health_check',
    ];
}

function rm_step_labels()
{
    return [
        'validate_key'   => ['fa' => 'بررسی کلید ریلوی', 'en' => 'Validate API key'],
        'create_project' => ['fa' => 'ساخت پروژه', 'en' => 'Create project'],
        'create_service' => ['fa' => 'ساخت سرویس از گیت‌هاب', 'en' => 'Create service from GitHub'],
        'create_volume'  => ['fa' => 'ساخت فضای ذخیره‌سازی', 'en' => 'Create volume'],
        'set_variables'  => ['fa' => 'تنظیم متغیرها', 'en' => 'Set variables'],
        'create_domain'  => ['fa' => 'ساخت دامنه', 'en' => 'Create domain'],
        'deploy'         => ['fa' => 'دیپلوی', 'en' => 'Deploy'],
        'health_check'   => ['fa' => 'بررسی سلامت سرویس جدید', 'en' => 'Health check'],
        'ready_to_switch' => ['fa' => 'آماده‌ی انتقال', 'en' => 'Ready to switch'],
        'switch'         => ['fa' => 'انتقال وبهوک به اکانت جدید', 'en' => 'Switch webhook'],
        'rollback'       => ['fa' => 'بازگشت به اکانت قبلی', 'en' => 'Roll back'],
    ];
}

/* Variables copied to the new service (names only). Values come
 * from cfg['variables'] / cfg['bot_token'] / the API key itself;
 * DB_PATH has a safe default. Anything else the integration passes
 * in cfg['variables'] is forwarded too, except Railway-reserved
 * names. PORT is Railway's, never set it. */
function rm_variable_names()
{
    return ['BOT_TOKEN', 'DB_PATH', 'GFWDEV_LICENSE',
            'TELETHON_API_ID', 'TELETHON_API_HASH', 'RAILWAY_API_TOKEN'];
}

function rm_reserved_variable_names()
{
    return ['PORT', 'RAILWAY_PUBLIC_DOMAIN', 'RAILWAY_PRIVATE_DOMAIN',
            'RAILWAY_PROJECT_ID', 'RAILWAY_SERVICE_ID',
            'RAILWAY_ENVIRONMENT_ID', 'RAILWAY_ENVIRONMENT_NAME',
            'RAILWAY_PROJECT_NAME', 'RAILWAY_SERVICE_NAME',
            'RAILWAY_VOLUME_NAME', 'RAILWAY_VOLUME_MOUNT_PATH'];
}

/* ------------------------------------------------------------------ */
/* State                                                               */
/* ------------------------------------------------------------------ */

function rm_new_state($oldDomain = '')
{
    $steps = [];
    foreach (rm_steps() as $s) {
        $steps[$s] = rm_blank_step();
    }
    return [
        'version' => 1,
        // idle | in_progress | ready_to_switch | switched |
        // rolled_back | failed
        'status' => 'idle',
        'active' => 'old',               // which account serves traffic
        'old_domain' => rm_clean_domain($oldDomain),
        'steps' => $steps,
        'workspace_id' => null,
        'workspace_name' => null,
        'plan' => null,                  // trial snapshot, no secrets
        'project_id' => null,
        'environment_id' => null,
        'service_id' => null,
        'volume_id' => null,
        'domain' => null,                // new *.up.railway.app
        'deployment_id' => null,
        'deployment_status' => null,
        'variables_set' => [],           // NAMES only, never values
        'last_error' => null,            // {step, message, retryable, at}
        'history' => [],                 // capped audit trail, scrubbed
        'created_at' => time(),
        'updated_at' => time(),
        // Edit 62: driver/timeout/account bookkeeping (no secrets).
        'started_at' => null,
        'switched_at' => null,
        'rolled_back_at' => null,
        'next_poll_at' => null,
        'auto_switch' => false,          // انتقال: switch once healthy
        'db_migrated' => false,          // user ack: DB/sessions moved
        'account_name' => null,          // NEW account (me query, if any)
        'account_email' => null,
        'current_account' => null,       // snapshot of CURRENT account
        'new_account' => null,           // snapshot of NEW account
        'last_stale_at' => null,
    ];
}

function rm_blank_step()
{
    return ['state' => 'pending', 'at' => null, 'detail' => null,
            'attempts' => 0, 'started_at' => null, 'waiting_since' => null];
}

function rm_clean_domain($d)
{
    $d = trim((string)$d);
    $d = preg_replace('#^https?://#i', '', $d);
    $d = explode('/', $d)[0];
    $d = preg_replace('/:\\d+$/', '', $d);   // strip :port (local hosts)
    return rtrim($d, '.');
}

function rm_state_to_json($state)
{
    foreach (array_keys((array)$state) as $k) {
        if ($k !== '' && $k[0] === '_') {
            unset($state[$k]);
        }
    }
    return json_encode($state, JSON_UNESCAPED_UNICODE);
}

function rm_state_from_json($json)
{
    $s = json_decode((string)$json, true);
    if (!is_array($s) || !isset($s['steps']) || !is_array($s['steps'])) {
        return null;
    }
    // Tolerate older/partial states: fill anything missing.
    $base = rm_new_state($s['old_domain'] ?? '');
    foreach ($base as $k => $v) {
        if (!array_key_exists($k, $s)) {
            $s[$k] = $v;
        }
    }
    foreach (rm_steps() as $step) {
        if (!isset($s['steps'][$step]) || !is_array($s['steps'][$step])) {
            $s['steps'][$step] = rm_blank_step();
        } else {
            $s['steps'][$step] += rm_blank_step();
        }
    }
    foreach (array_keys($s) as $k) {
        if ($k !== '' && $k[0] === '_') {
            unset($s[$k]);   // transient tick info never persists
        }
    }
    return $s;
}

/* DDL for the integration layer. Deliberately NO api-key column:
 * the key is stored separately by integration (encrypted at rest,
 * owner-only), never beside the state that gets shown in the UI. */
function rm_state_ddl()
{
    return "CREATE TABLE IF NOT EXISTS railway_migration (\n"
        . "  id INTEGER PRIMARY KEY CHECK (id = 1),\n"
        . "  state_json TEXT NOT NULL,\n"
        . "  updated_at INTEGER NOT NULL\n"
        . ")";
}

function rm_db_save($pdo, $state)
{
    $pdo->exec(rm_state_ddl());
    $stmt = $pdo->prepare(
        'INSERT INTO railway_migration (id, state_json, updated_at)
         VALUES (1, :j, :t)
         ON CONFLICT(id) DO UPDATE SET state_json = :j, updated_at = :t'
    );
    $stmt->execute([':j' => rm_state_to_json($state), ':t' => time()]);
}

function rm_db_load($pdo)
{
    $pdo->exec(rm_state_ddl());
    $row = $pdo->query('SELECT state_json FROM railway_migration WHERE id = 1')
               ->fetch(PDO::FETCH_ASSOC);
    return $row ? rm_state_from_json($row['state_json']) : null;
}

/* Honest limits/warnings for the UI — always shown, never hidden
 * behind a success message. */
function rm_warnings($state)
{
    $w = [
        ['id' => 'github_access',
         'message' => 'اکانت جدید ریلوی باید به ریپوی گیت‌هاب دسترسی داشته باشه؛ کلید API به‌تنهایی این دسترسی رو نمی‌ده.'],
        ['id' => 'trial_limits',
         'message' => 'روی تریال/فری سقف دیسک ۵۰۰ مگ و اعتبار محدوده؛ انتقال این سقف‌ها رو بالا نمی‌بره.'],
        ['id' => 'domain_change',
         'message' => 'دامنه عوض می‌شه: لینک مینی‌اپ توی BotFather و لینک‌های دانلود قبلی باید به دامنه‌ی جدید برن.'],
    ];
    if (empty($state['db_migrated'])) {
        $w[] = ['id' => 'db_not_migrated',
            'message' => 'دیتابیس و سشن‌ها خودکار منتقل نمی‌شن؛ سرور جدید اول خالیه. قبل از تعویض نهایی بکاپ رو منتقل کن، وگرنه مشترک‌ها و سشن‌ها روی سرور جدید نیستن.'];
    }
    return $w;
}

function rm_phase_fa($state)
{
    switch ($state['status'] ?? 'idle') {
        case 'in_progress': return 'در حال انتقال به سرور جدید';
        // Edit 77: canonical labels everywhere — old is always
        // the original server, new is the new server, and
        // whichever holds the webhook is marked active. The
        // old wording meant old in one place and active in
        // another, which is exactly how switching back to old
        // still showed users on new.
        case 'ready_to_switch': return 'سرور جدید آماده‌ست؛ هنوز روی سرور اصلی (قبلی) (فعال ✅) هستی';
        case 'switched': return 'انتقال انجام شد؛ روی سرور جدید (فعال ✅) هستی';
        case 'rolled_back': return 'روی سرور اصلی (قبلی) (فعال ✅) هستی (بازگشت انجام شده)';
        case 'failed': return 'انتقال ناموفق بود؛ هنوز روی سرور اصلی (قبلی) (فعال ✅) هستی';
        default: return 'هنوز انتقالی شروع نشده؛ روی سرور اصلی (قبلی) (فعال ✅) هستی';
    }
}

function rm_current_step($state)
{
    foreach (rm_steps() as $step) {
        if (($state['steps'][$step]['state'] ?? 'pending') !== 'done') {
            return $step;
        }
    }
    return null;
}

function rm_service_status($state)
{
    if (($state['active'] ?? 'old') === 'new') return 'active_on_new';
    switch ($state['status'] ?? 'idle') {
        case 'ready_to_switch': return 'healthy_waiting_switch';
        case 'rolled_back': return 'healthy_rolled_back';
        case 'failed': return 'failed_on_current';
        case 'in_progress':
            $cur = rm_current_step($state);
            if ($cur === 'deploy') {
                return 'deploying:' . strtolower((string)($state['deployment_status'] ?? 'queued'));
            }
            return 'provisioning:' . ($cur ?? 'unknown');
        default: return 'on_current';
    }
}

/* One account card for the UI. $snap = cached snapshot (may be
 * null); volume usage is only ever LOCAL disk data attributed to
 * the side this process is actually running on — the other side's
 * usage is honestly null, its limit is the trial cap when known. */
function rm_account_card($snap, $fallback, $volume)
{
    $snap = is_array($snap) ? $snap : [];
    $plan = $snap['plan'] ?? ($fallback['plan'] ?? null);
    $limit = $volume['limit_bytes'] ?? null;
    if (is_array($plan) && !empty($plan['is_trialing'])) {
        // Trial cap wins even if disk_total reports the host disk.
        $limit = $limit === null ? 500 * 1024 * 1024
            : min($limit, 500 * 1024 * 1024);
    }
    $used = $volume['used_bytes'] ?? null;
    return [
        'account_name' => $snap['account_name'] ?? ($fallback['account_name'] ?? null),
        'email' => $snap['email'] ?? ($fallback['email'] ?? null),
        'workspace_name' => $snap['workspace_name'] ?? ($fallback['workspace_name'] ?? null),
        'workspace_id' => $snap['workspace_id'] ?? ($fallback['workspace_id'] ?? null),
        'service_name' => $fallback['service_name'] ?? null,
        'domain' => $fallback['domain'] ?? null,
        'plan' => $plan,
        // Edit 63: display-safe plan name (UI concatenated
        // the plan OBJECT -> "[object Object]" in Ali's shot).
        'plan_name' => is_array($plan)
            ? (!empty($plan['is_trialing']) ? 'تریال' : 'پولی')
            : (is_string($plan) && $plan !== '' ? $plan : null),
        'is_trialing' => is_array($plan) ? !empty($plan['is_trialing']) : null,
        'trial_days_remaining' => is_array($plan) ? ($plan['trial_days_remaining'] ?? null) : null,
        'credit_remaining' => is_array($plan) ? ($plan['credit_remaining'] ?? null) : null,
        'credit_total' => is_array($plan) ? ($plan['credit_total'] ?? null) : null,
        'current_usage' => is_array($plan) ? ($plan['current_usage'] ?? null) : null,
        'volume' => [
            'mount' => $volume['mount'] ?? '/data',
            'used_bytes' => $used,
            'free_bytes' => $volume['free_bytes'] ?? null,
            'limit_bytes' => $limit,
            'usage_percent' => ($used !== null && $limit)
                ? round(100 * $used / $limit, 1) : null,
            'source' => $volume['source'] ?? ($limit !== null ? 'trial_cap' : 'unknown'),
        ],
        'fetched_at' => $snap['fetched_at'] ?? null,
        'error' => $snap['error'] ?? null,
        'known' => !empty($snap['workspace_id']) || !empty($fallback['domain']),
    ];
}

function rm_accounts_view($state, $cfg = [])
{
    $cfg = rm_cfg($cfg);
    $local = is_array($cfg['local_volume'] ?? null) ? $cfg['local_volume'] : [];
    $runningNew = !empty($cfg['running_on_new']);
    $localVol = [
        'mount' => $local['mount'] ?? $cfg['volume_mount'],
        'used_bytes' => $local['used_bytes'] ?? null,
        'free_bytes' => $local['free_bytes'] ?? null,
        'limit_bytes' => $local['limit_bytes'] ?? ($cfg['volume_limit_bytes'] ?? null),
        'source' => ($local['used_bytes'] ?? null) !== null ? 'local_disk' : 'unknown',
    ];
    $emptyVol = ['mount' => $cfg['volume_mount'], 'used_bytes' => null,
                 'free_bytes' => null, 'limit_bytes' => null, 'source' => 'unknown'];
    $current = rm_account_card($state['current_account'] ?? null, [
        'domain' => $state['old_domain'] ?: null,
        'service_name' => $cfg['service_name'],
    ], $runningNew ? $emptyVol : $localVol);
    $new = rm_account_card($state['new_account'] ?? null, [
        'account_name' => $state['account_name'] ?? null,
        'email' => $state['account_email'] ?? null,
        'workspace_name' => $state['workspace_name'] ?? null,
        'workspace_id' => $state['workspace_id'] ?? null,
        'plan' => $state['plan'] ?? null,
        'domain' => $state['domain'] ?? null,
        'service_name' => $cfg['service_name'],
    ], $runningNew ? $localVol : $emptyVol);
    // Edit 77: 'current' is the OLD server's account (legacy key
    // kept for compat) — label it so the UI never calls it the
    // current one when the new server is the active one.
    $current['server_id'] = 'old';
    $current['server_label_fa'] = rm_server_label_fa('old');
    $new['server_id'] = 'new';
    $new['server_label_fa'] = rm_server_label_fa('new');
    return ['current' => $current, 'old' => $current, 'new' => $new];
}

/* railway_server_info: written to selfbot_state so مشخصات (and the
 * mini-app) can show the ACTIVE server's specs after a transfer.
 * Contains no secrets. active_target: 'current' | 'new'. */
function rm_server_info($state, $cfg = [])
{
    $cfg = rm_cfg($cfg);
    $accounts = rm_accounts_view($state, $cfg);
    $identity70 = rm_server_identity($state, $cfg);
    $onNew = (($state['active'] ?? 'old') === 'new');
    $active = $onNew ? $accounts['new'] : $accounts['current'];
    return [
        'version' => 1,
        'active_target' => $onNew ? 'new' : 'current',
        'account_name' => $active['account_name'],
        'email' => $active['email'],
        'workspace_name' => $active['workspace_name'],
        'service' => $active['service_name'],
        'service_name' => $active['service_name'],
        'project_name' => $cfg['project_name'],
        'domain' => $active['domain'],
        'old_domain' => $state['old_domain'] ?: null,
        'new_domain' => $state['domain'] ?? null,
        'volume' => $active['volume'],
        'volume_used_bytes' => $active['volume']['used_bytes'],
        'volume_limit_bytes' => $active['volume']['limit_bytes'],
        'plan' => $active['plan'],
        'service_status' => rm_service_status($state),
        'deployment_status' => $state['deployment_status'] ?? null,
        'status' => $state['status'],
        // Edit 70 current-server indicator (مشخصات/مینی‌اپ).
        'this_server' => $identity70['this_server'],
        'this_server_label_fa' => $identity70['this_label_fa'],
        'active_server' => $identity70['active_server'],
        'active_server_label_fa' => $identity70['active_label_fa'],
        'is_active_server' => $identity70['is_active_server'],
        'peer_domain' => $identity70['peer_domain'],
        'region' => $identity70['region'],
        'runs_fa' => $identity70['runs_fa'],
        'switched_at' => $state['switched_at'] ?? null,
        'updated_at' => rm_now($cfg),
    ];
}

function rm_write_server_info($pdo, $state, $cfg = [])
{
    $info = rm_server_info($state, $cfg);
    $pdo->exec("CREATE TABLE IF NOT EXISTS selfbot_state (key TEXT PRIMARY KEY, value TEXT)");
    $stmt = $pdo->prepare(
        "INSERT INTO selfbot_state (key, value) VALUES ('railway_server_info', ?)
         ON CONFLICT(key) DO UPDATE SET value = excluded.value");
    $stmt->execute([json_encode($info, JSON_UNESCAPED_UNICODE)]);
    return $info;
}

/* UI view: ordered steps with Persian labels + percent + accounts.
 * This is the status-API payload core (api.php adds has_key etc). */
function rm_status_view($state, $cfg = [])
{
    $cfg = rm_cfg($cfg);
    $labels = rm_step_labels();
    $out = [];
    $done = 0;
    foreach (rm_steps() as $s) {
        $st = $state['steps'][$s]['state'] ?? 'pending';
        if ($st === 'done') {
            $done++;
        }
        $out[] = [
            'id' => $s,
            'label_fa' => $labels[$s]['fa'],
            'label_en' => $labels[$s]['en'],
            'state' => $st,   // pending|running|waiting|done|failed
            'detail' => $state['steps'][$s]['detail'] ?? null,
            'at' => $state['steps'][$s]['at'] ?? null,
            'attempts' => (int)($state['steps'][$s]['attempts'] ?? 0),
        ];
    }
    $status = $state['status'];
    $now = rm_now($cfg);
    $stale = $status === 'in_progress'
        && ($now - (int)($state['updated_at'] ?? $now)) > (int)$cfg['stale_after_sec'];
    return [
        'status' => $status,
        'phase_fa' => rm_phase_fa($state),
        'message' => rm_phase_fa($state),
        'active' => $state['active'],
        // Edit 77: canonical active id is 'old'|'new' (same as
        // identity.active_server); active_target 'current' is a
        // legacy alias the UI must no longer read as a label.
        'active_server' => $state['active'] === 'new' ? 'new' : 'old',
        'active_label_fa' => rm_server_label_fa(
            $state['active'] === 'new' ? 'new' : 'old'),
        'old_label_fa' => rm_server_label_fa('old'),
        'new_label_fa' => rm_server_label_fa('new'),
        'active_target' => $state['active'] === 'new' ? 'new' : 'current',
        'percent' => (int)round(100 * $done / max(1, count(rm_steps()))),
        'steps' => $out,
        'current_step' => $status === 'in_progress' ? rm_current_step($state) : null,
        'domain' => $state['domain'],
        'new_domain' => $state['domain'],
        'old_domain' => $state['old_domain'],
        'plan' => $state['plan'],
        'accounts' => rm_accounts_view($state, $cfg),
        'identity' => rm_server_identity($state, $cfg),
        'server_info' => rm_server_info($state, $cfg),
        'service_status' => rm_service_status($state),
        'deployment_status' => $state['deployment_status'] ?? null,
        'error' => $state['last_error'],
        'last_error' => $state['last_error'],
        'error_message' => $state['last_error']['message'] ?? null,
        'can_start' => in_array($status, ['idle', 'failed', 'rolled_back'], true),
        // Edit 63: switching between the two servers exists
        // REGARDLESS — any time the new server has a domain
        // and is not already active, even after a failed
        // attempt. rm_switch health-checks before flipping.
        'can_switch' => !empty($state['domain'])
                        && $state['active'] !== 'new',
        'can_rollback' => $state['active'] === 'new',
        'can_retry' => $status === 'failed',
        'can_reset' => $state['active'] !== 'new' && $status !== 'idle',
        'auto_switch' => !empty($state['auto_switch']),
        'db_migrated' => !empty($state['db_migrated']),
        'stale' => $stale,
        'next_poll_ms' => $status === 'in_progress'
            ? (!empty($state['next_poll_at']) && $state['next_poll_at'] > $now
                ? max(1000, min(15000, ($state['next_poll_at'] - $now) * 1000))
                : 3000)
            : 0,
        'started_at' => $state['started_at'] ?? null,
        'switched_at' => $state['switched_at'] ?? null,
        'updated_at' => $state['updated_at'] ?? null,
        'warnings' => rm_warnings($state),
        'limits' => array_column(rm_warnings($state), 'message'),
    ];
}

/* ------------------------------------------------------------------ */
/* Config / secrets hygiene                                            */
/* ------------------------------------------------------------------ */

function rm_cfg($cfg)
{
    $cfg = is_array($cfg) ? $cfg : [];
    $cfg += [
        'api_key' => '',
        'bot_token' => '',
        'repo' => 'oapalqmw/sholsholak',
        'branch' => null,               // null = repo default branch
        'project_name' => 'sholsholak',
        'service_name' => 'sholsholak',
        'workspace_id' => null,
        'variables' => [],
        'old_domain' => '',
        'webhook_path' => '/',
        'allowed_updates' => null,      // null = leave Telegram default
        'health_path' => '/miniapp/',
        'volume_mount' => '/data',
        'set_railway_token_var' => true,
        'http' => null,                 // transport callable (tests)
        'sleep' => null,
        'now' => null,
        // Edit 62 driver/timeouts/accounts.
        'current_api_key' => '',         // RAILWAY_API_TOKEN of THIS server
        'deploy_timeout_sec' => 1200,    // waiting deploy -> honest fail
        'health_timeout_sec' => 300,     // waiting health -> honest fail
        'step_stale_sec' => 240,         // running marker older = crashed
        'stale_after_sec' => 120,        // in_progress untouched = stale
        'tick_budget_sec' => 25,         // max seconds per poll tick
        'tick_max_steps' => 4,
        'http_timeout_sec' => 15,
        'account_refresh_sec' => 600,
        'lock_path' => null,             // flock file for rm_tick
        'local_volume' => null,          // {mount,used,free,limit} bytes
        'volume_limit_bytes' => null,
        'running_on_new' => false,       // this process IS the new service
        'auto_switch' => null,           // null = leave state as-is
        'db_migrated' => null,
        // Edit 70 identity overrides (tests); env wins otherwise.
        'webhook_active' => null,        // Edit 71 probe cache
        'server_id' => null,             // TEROR_SERVER_ID
        'own_domain' => null,            // RAILWAY_PUBLIC_DOMAIN
        'region' => null,
    ];
    return $cfg;
}

function rm_now($cfg)
{
    return isset($cfg['now']) && is_callable($cfg['now'])
        ? (int)call_user_func($cfg['now']) : time();
}

/* Every secret value that must never reach state/logs/UI. */
function rm_secrets($cfg)
{
    $out = [];
    foreach (['api_key', 'bot_token', 'current_api_key'] as $k) {
        if (!empty($cfg[$k])) {
            $out[] = (string)$cfg[$k];
        }
    }
    foreach ((array)($cfg['variables'] ?? []) as $v) {
        if (is_string($v) && $v !== '') {
            $out[] = $v;
        }
    }
    return $out;
}

function rm_scrub($text, $cfg)
{
    $text = (string)$text;
    foreach (rm_secrets($cfg) as $secret) {
        if (strlen($secret) >= 4) {
            $text = str_replace($secret, '[redacted]', $text);
        }
    }
    // Belt and braces: Telegram bot URLs and Bearer headers.
    $text = preg_replace('#bot\d+:[A-Za-z0-9_-]+#', 'bot[redacted]', $text);
    $text = preg_replace('/Bearer\s+\S+/i', 'Bearer [redacted]', $text);
    return $text;
}

function rm_touch(&$state, $cfg, $step, $event, $detail = null)
{
    $state['updated_at'] = rm_now($cfg);
    $state['history'][] = [
        'at' => $state['updated_at'],
        'step' => $step,
        'event' => $event,
        'detail' => $detail === null ? null : rm_scrub($detail, $cfg),
    ];
    if (count($state['history']) > 100) {
        $state['history'] = array_slice($state['history'], -100);
    }
}

/* Edit 69 — restricted Railway workspace (Ali's transfer test:
 * project/service/volume created, then تنظیم متغیرها failed with
 * "This workspace is restricted, so API tokens, OAuth apps and
 * agents can't access it"). This is an ACCOUNT verification
 * block, not a code/key failure: progress is kept (done steps
 * stay done), retry resumes from the SAME step, and the switch
 * never happens until provisioning completes. Explain in
 * Persian with exact dashboard steps. */
function rm_is_restricted_workspace($message)
{
    return stripos((string)$message, 'workspace is restricted') !== false
        || stripos((string)$message, 'restricted, so API tokens') !== false;
}
function rm_restricted_guidance()
{
    return 'اکانت جدید ریلوی محدود (Restricted) شده و ریلوی اجازه '
        . 'دسترسی با کلید API رو نمیده — برای همین انتقال وسط کار '
        . 'وایساده. پیشرفتت پاک نشده؛ پروژه/سرویس ساخته‌شده سر جاشه '
        . 'و سرور اصلی (قبلی) هم دست نخورده.\n'
        . 'برای رفع محدودیت:\n'
        . '۱) با مرورگر وارد railway.app شو (همون اکانت جدید).\n'
        . '۲) اگه بنر تایید ایمیل/احراز هویت دیدی، کاملش کن '
        . '(ایمیل رو تایید کن).\n'
        . '۳) از Account Settings بخش Billing یک کارت اضافه کن '
        . 'یا پلن Hobby رو فعال کن — اکانت‌های تریال تاییدنشده '
        . 'معمولا همین‌جا محدود میشن.\n'
        . '۴) اگه باز محدود بود، از داشبورد یک پروژه دستی بساز '
        . 'تا اکانت فعال بشه، بعد برگرد اینجا.\n'
        . '۵) بعد از رفع محدودیت، «تلاش دوباره» رو بزن — ادامه '
        . 'از همون مرحله‌ایه که وایساده، از اول شروع نمیشه.';
}

function rm_fail(&$state, $cfg, $step, $message, $retryable = true)
{
    $message = rm_scrub($message, $cfg);
    if (rm_is_restricted_workspace($message)) {
        $message = rm_restricted_guidance();
        $retryable = true; // resume same step after unrestrict
    }
    $state['status'] = 'failed';
    $state['next_poll_at'] = null;
    $state['steps'][$step] = array_merge(
        $state['steps'][$step] ?? rm_blank_step(), [
        'state' => 'failed',
        'at' => rm_now($cfg),
        'detail' => $message,
        'waiting_since' => null,
    ]);
    $state['last_error'] = [
        'step' => $step,
        'message' => $message,
        'retryable' => (bool)$retryable,
        'at' => rm_now($cfg),
    ];
    rm_touch($state, $cfg, $step, 'failed', $message);
    return $state;
}

function rm_done(&$state, $cfg, $step, $detail = null)
{
    $state['steps'][$step] = array_merge(
        $state['steps'][$step] ?? rm_blank_step(), [
        'state' => 'done',
        'at' => rm_now($cfg),
        'detail' => $detail === null ? null : rm_scrub($detail, $cfg),
        'waiting_since' => null,
    ]);
    if (($state['last_error']['step'] ?? null) === $step) {
        $state['last_error'] = null;
    }
    rm_touch($state, $cfg, $step, 'done', $detail);
}

/* Mark a step waiting (deploy building / health warming up).
 * waiting_since is set ONCE per wait so timeouts measure the whole
 * wait; returns true when the wait has exceeded $timeoutSec and
 * the caller must fail the step instead of waiting forever. */
function rm_waiting(&$state, $cfg, $step, $detail, $timeoutSec, $pollAfterSec = 10)
{
    $now = rm_now($cfg);
    $prev = $state['steps'][$step] ?? rm_blank_step();
    $since = !empty($prev['waiting_since']) ? (int)$prev['waiting_since'] : $now;
    $state['steps'][$step] = array_merge($prev, [
        'state' => 'waiting', 'at' => $now,
        'detail' => $detail === null ? null : rm_scrub($detail, $cfg),
        'waiting_since' => $since,
    ]);
    $state['next_poll_at'] = $now + max(1, (int)$pollAfterSec);
    rm_touch($state, $cfg, $step, 'waiting', $detail);
    return ($now - $since) >= (int)$timeoutSec;
}

/* ------------------------------------------------------------------ */
/* HTTP transport (injectable; tests stub this)                        */
/* ------------------------------------------------------------------ */

/* Transport contract:
 *   fn(string $method, string $url, array $headers, ?string $body)
 *     -> ['status' => int, 'body' => string]
 * May throw on network failure; callers convert to step errors.
 * The default uses curl. NOTE: URLs/headers passed here can contain
 * secrets (Telegram token in path, Bearer key) — a transport must
 * never log them. */
function rm_http($cfg, $method, $url, $headers = [], $body = null)
{
    if (isset($cfg['http']) && is_callable($cfg['http'])) {
        $r = call_user_func($cfg['http'], $method, $url, $headers, $body);
        return [
            'status' => (int)($r['status'] ?? 0),
            'body' => (string)($r['body'] ?? ''),
        ];
    }
    if (!function_exists('curl_init')) {
        // Edit 76: no-curl fallback (streams) — missing extension
        // must never fatal a sync/provisioning call.
        $ctx = stream_context_create(['http' => [
            'method' => $method,
            'header' => implode("\r\n", $headers),
            'content' => $body ?? '',
            'timeout' => max(3, (int)($cfg['http_timeout_sec'] ?? 15)),
            'ignore_errors' => true,
        ]]);
        $resp = @file_get_contents($url, false, $ctx);
        $status = 0;
        foreach (($http_response_header ?? []) as $h) {
            if (preg_match('#^HTTP/\S+\s+(\d+)#', $h, $m)) {
                $status = (int)$m[1];
            }
        }
        if ($resp === false && $status === 0) {
            throw new RuntimeException('network error: stream failed');
        }
        return ['status' => $status, 'body' => (string)$resp];
    }
    $ch = curl_init($url);
    curl_setopt_array($ch, [
        CURLOPT_CUSTOMREQUEST => $method,
        CURLOPT_RETURNTRANSFER => true,
        CURLOPT_TIMEOUT => max(3, (int)($cfg['http_timeout_sec'] ?? 15)),
        CURLOPT_CONNECTTIMEOUT => 10,
        CURLOPT_HTTPHEADER => $headers,
    ]);
    if ($body !== null) {
        curl_setopt($ch, CURLOPT_POSTFIELDS, $body);
    }
    $resp = curl_exec($ch);
    if ($resp === false) {
        $err = curl_error($ch);
        curl_close($ch);
        throw new RuntimeException('network error: ' . $err);
    }
    $status = (int)curl_getinfo($ch, CURLINFO_RESPONSE_CODE);
    curl_close($ch);
    return ['status' => $status, 'body' => (string)$resp];
}

/* Railway GraphQL call. Returns ['ok'=>bool, 'data'=>array|null,
 * 'error'=>string|null, 'retryable'=>bool]. Never throws for API
 * errors; the key travels only in the Authorization header.
 * The browser User-Agent mirrors selfbot/main.py: Railway's edge
 * (Cloudflare 1010) intermittently 403s plain clients from
 * datacenter IPs, so 403/429/5xx get up to 2 retries. */
function rm_gql($cfg, $query, $variables = [])
{
    if (trim((string)$cfg['api_key']) === '') {
        return ['ok' => false, 'data' => null,
                'error' => 'کلید ریلوی وارد نشده', 'retryable' => false];
    }
    $headers = [
        'Content-Type: application/json',
        'Authorization: Bearer ' . $cfg['api_key'],
        'User-Agent: Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
            . 'AppleWebKit/537.36 (KHTML, like Gecko) '
            . 'Chrome/120.0.0.0 Safari/537.36',
    ];
    $payload = json_encode(['query' => $query, 'variables' => (object)$variables]);
    $sleep = (isset($cfg['sleep']) && is_callable($cfg['sleep']))
        ? $cfg['sleep'] : function ($s) { sleep($s); };
    $last = null;
    for ($attempt = 0; $attempt < 3; $attempt++) {
        if ($attempt > 0) {
            call_user_func($sleep, 2);
        }
        try {
            $r = rm_http($cfg, 'POST', RM_GRAPHQL_URL, $headers, $payload);
        } catch (Throwable $e) {
            $last = ['ok' => false, 'data' => null,
                     'error' => rm_scrub($e->getMessage(), $cfg),
                     'retryable' => true];
            continue;
        }
        if (in_array($r['status'], [403, 429], true) || $r['status'] >= 500) {
            $last = ['ok' => false, 'data' => null,
                     'error' => 'Railway HTTP ' . $r['status'],
                     'retryable' => true];
            continue;
        }
        $json = json_decode($r['body'], true);
        if (!is_array($json)) {
            return ['ok' => false, 'data' => null,
                    'error' => 'پاسخ نامعتبر از ریلوی (HTTP ' . $r['status'] . ')',
                    'retryable' => true];
        }
        if (!empty($json['errors'])) {
            $msgs = [];
            foreach ((array)$json['errors'] as $e) {
                $msgs[] = is_array($e) ? ($e['message'] ?? 'GraphQL error') : (string)$e;
            }
            return ['ok' => false, 'data' => null,
                    'error' => rm_scrub(implode('; ', $msgs), $cfg),
                    'retryable' => false];
        }
        if ($r['status'] === 401) {
            return ['ok' => false, 'data' => null,
                    'error' => 'کلید ریلوی معتبر نیست', 'retryable' => false];
        }
        return ['ok' => true, 'data' => $json['data'] ?? [], 'error' => null,
                'retryable' => false];
    }
    return $last;
}

/* Telegram Bot API call. Token only in the URL path; errors are
 * scrubbed before they can reach state. */
function rm_telegram($cfg, $method, $params = [])
{
    if (trim((string)$cfg['bot_token']) === '') {
        return ['ok' => false, 'error' => 'توکن بات در دسترس نیست'];
    }
    $url = RM_TELEGRAM_API . '/bot' . $cfg['bot_token'] . '/' . $method;
    try {
        $r = rm_http($cfg, 'POST', $url,
                     ['Content-Type: application/json'],
                     json_encode((object)$params));
    } catch (Throwable $e) {
        return ['ok' => false, 'error' => rm_scrub($e->getMessage(), $cfg)];
    }
    $json = json_decode($r['body'], true);
    if (!is_array($json) || empty($json['ok'])) {
        $desc = is_array($json) ? ($json['description'] ?? '') : '';
        return ['ok' => false,
                'error' => rm_scrub('Telegram ' . $method . ' failed'
                    . ($desc !== '' ? ': ' . $desc : ' (HTTP ' . $r['status'] . ')'), $cfg)];
    }
    return ['ok' => true, 'result' => $json['result'] ?? null];
}

/* ------------------------------------------------------------------ */
/* GraphQL documents                                                   */
/* ------------------------------------------------------------------ */
/* Proven in this codebase (fetch_railway_trial): apiToken workspaces
 * + workspace customer. The rest follow Railway's public GraphQL
 * docs and are stub-tested only — see limit 6 in the header. */

function rm_q_workspaces()
{
    return 'query RmWorkspaces { apiToken { workspaces { id name } } }';
}

function rm_q_customer()
{
    return 'query RmCustomer($workspaceId: String!) {'
        . ' workspace(workspaceId: $workspaceId) { id name'
        . ' customer { creditBalance currentUsage isTrialing'
        . ' trialDaysRemaining remainingUsageCreditBalance } } }';
}

/* Best-effort account identity. `me` works for account tokens;
 * project/workspace tokens may reject it — callers ignore failure
 * and fall back to the workspace name. Never fatal. */
function rm_q_me()
{
    return 'query RmMe { me { id name email } }';
}

function rm_q_project_volumes()
{
    return 'query RmProjectVolumes($projectId: String!) {'
        . ' project(id: $projectId) { volumes { edges { node { id name } } } } }';
}

function rm_q_workspace_projects()
{
    return 'query RmWorkspaceProjects($workspaceId: String!) {'
        . ' workspace(workspaceId: $workspaceId) {'
        . ' projects { edges { node { id name } } } } }';
}

function rm_m_project_create()
{
    return 'mutation RmProjectCreate($input: ProjectCreateInput!) {'
        . ' projectCreate(input: $input) { id name'
        . ' environments { edges { node { id name } } } } }';
}

function rm_q_project_services()
{
    return 'query RmProjectServices($projectId: String!) {'
        . ' project(id: $projectId) { id'
        . ' environments { edges { node { id name } } }'
        . ' services { edges { node { id name } } } } }';
}

function rm_m_service_create()
{
    return 'mutation RmServiceCreate($input: ServiceCreateInput!) {'
        . ' serviceCreate(input: $input) { id name } }';
}

function rm_m_volume_create()
{
    return 'mutation RmVolumeCreate($input: VolumeCreateInput!) {'
        . ' volumeCreate(input: $input) { id name } }';
}

function rm_m_variables_upsert()
{
    return 'mutation RmVariablesUpsert($input: VariableCollectionUpsertInput!) {'
        . ' variableCollectionUpsert(input: $input) }';
}

function rm_q_service_instance()
{
    return 'query RmServiceInstance($environmentId: String!, $serviceId: String!) {'
        . ' serviceInstance(environmentId: $environmentId, serviceId: $serviceId) {'
        . ' id domains { serviceDomains { id domain } } } }';
}

function rm_m_domain_create()
{
    return 'mutation RmDomainCreate($input: ServiceDomainCreateInput!) {'
        . ' serviceDomainCreate(input: $input) { id domain } }';
}

function rm_m_deploy()
{
    return 'mutation RmDeploy($environmentId: String!, $serviceId: String!) {'
        . ' serviceInstanceDeploy(environmentId: $environmentId, serviceId: $serviceId) }';
}

function rm_q_deployments()
{
    return 'query RmDeployments($input: DeploymentListInput!, $first: Int) {'
        . ' deployments(input: $input, first: $first) {'
        . ' edges { node { id status createdAt } } } }';
}

/* ------------------------------------------------------------------ */
/* Key validation / plan snapshot / dry-run                            */
/* ------------------------------------------------------------------ */

/* Resolves workspace + plan. Returns
 * ['ok', 'error', 'retryable', 'workspace_id', 'workspace_name',
 *  'workspaces' => [{id,name}], 'plan' => {...}|null] */
function rm_validate_key($cfg)
{
    $cfg = rm_cfg($cfg);
    $r = rm_gql($cfg, rm_q_workspaces());
    if (!$r['ok']) {
        return ['ok' => false, 'error' => $r['error'],
                'retryable' => $r['retryable']];
    }
    $ws = $r['data']['apiToken']['workspaces'] ?? [];
    $list = [];
    foreach ((array)$ws as $w) {
        if (!empty($w['id'])) {
            $list[] = ['id' => $w['id'], 'name' => $w['name'] ?? ''];
        }
    }
    if (!$list) {
        return ['ok' => false, 'retryable' => false,
                'error' => 'این کلید به هیچ ورک‌اسپیسی دسترسی نداره'];
    }
    $picked = null;
    if (!empty($cfg['workspace_id'])) {
        foreach ($list as $w) {
            if ($w['id'] === $cfg['workspace_id']) {
                $picked = $w;
            }
        }
        if ($picked === null) {
            return ['ok' => false, 'retryable' => false,
                    'error' => 'ورک‌اسپیس انتخاب‌شده با این کلید در دسترس نیست'];
        }
    } else {
        $picked = $list[0];
    }
    $plan = null;
    $c = rm_gql($cfg, rm_q_customer(), ['workspaceId' => $picked['id']]);
    if ($c['ok']) {
        $cust = $c['data']['workspace']['customer'] ?? null;
        if (is_array($cust)) {
            $plan = [
                'is_trialing' => !empty($cust['isTrialing']),
                'trial_days_remaining' => $cust['trialDaysRemaining'] ?? null,
                'credit_remaining' => $cust['remainingUsageCreditBalance'] ?? null,
                'credit_total' => $cust['creditBalance'] ?? null,
                'current_usage' => $cust['currentUsage'] ?? null,
            ];
        }
    }
    $accountName = null;
    $email = null;
    $me = rm_gql($cfg, rm_q_me());
    if ($me['ok']) {
        $accountName = $me['data']['me']['name'] ?? null;
        $email = $me['data']['me']['email'] ?? null;
    }
    return ['ok' => true, 'workspace_id' => $picked['id'],
            'workspace_name' => $picked['name'], 'workspaces' => $list,
            'plan' => $plan, 'account_name' => $accountName,
            'email' => $email];
}

/* Account snapshot for state/UI (no secrets). $cfg['api_key'] is
 * whichever account to describe (new key, or current key). */
function rm_account_info($cfg)
{
    $cfg = rm_cfg($cfg);
    $v = rm_validate_key($cfg);
    if (!$v['ok']) {
        return ['ok' => false, 'error' => $v['error'],
                'retryable' => $v['retryable'] ?? true];
    }
    return ['ok' => true, 'snapshot' => [
        'account_name' => $v['account_name'],
        'email' => $v['email'],
        'workspace_id' => $v['workspace_id'],
        'workspace_name' => $v['workspace_name'],
        'plan' => $v['plan'],
        'fetched_at' => rm_now($cfg),
    ]];
}

/* Refresh cached current/new account snapshots when stale.
 * Skipped while provisioning is in flight (progress first) unless
 * forced — a status poll must never spend a minute on account
 * cards instead of advancing the transfer. */
function rm_refresh_accounts($state, $cfg, $force = false)
{
    $cfg = rm_cfg($cfg);
    if (!$force && ($state['status'] ?? '') === 'in_progress') {
        return $state;
    }
    $now = rm_now($cfg);
    $fresh = function ($snap) use ($now, $cfg) {
        return is_array($snap) && !empty($snap['fetched_at'])
            && ($now - (int)$snap['fetched_at']) < (int)$cfg['account_refresh_sec'];
    };
    if (!empty($cfg['current_api_key']) && ($force || !$fresh($state['current_account'] ?? null))) {
        $c = $cfg;
        $c['api_key'] = $cfg['current_api_key'];
        $info = rm_account_info($c);
        $state['current_account'] = $info['ok'] ? $info['snapshot']
            : array_merge(is_array($state['current_account'] ?? null)
                    ? $state['current_account'] : [],
                ['fetched_at' => $now,
                 'error' => rm_scrub($info['error'] ?? 'خوانده نشد', $cfg)]);
    }
    if (!empty($cfg['api_key']) && ($force || !$fresh($state['new_account'] ?? null))) {
        $info = rm_account_info($cfg);
        if (!$info['ok']) {
            $state['new_account'] = array_merge(
                is_array($state['new_account'] ?? null) ? $state['new_account'] : [],
                ['fetched_at' => $now,
                 'error' => rm_scrub($info['error'] ?? 'خوانده نشد', $cfg)]);
        }
        if ($info['ok']) {
            $state['new_account'] = $info['snapshot'];
            $state['account_name'] = $info['snapshot']['account_name'];
            $state['account_email'] = $info['snapshot']['email'];
            if (empty($state['workspace_id'])) {
                $state['workspace_id'] = $info['snapshot']['workspace_id'];
                $state['workspace_name'] = $info['snapshot']['workspace_name'];
            }
            if (empty($state['plan'])) {
                $state['plan'] = $info['snapshot']['plan'];
            }
        }
    }
    return $state;
}

/* Dry-run: validates the key and reports plan/limits WITHOUT
 * creating anything. Repo access cannot be proven without creating
 * the service (limit 1), so it is reported as an explicit unknown. */
function rm_dry_run($cfg)
{
    $cfg = rm_cfg($cfg);
    $checks = [];
    $add = function ($id, $fa, $state, $detail = null) use (&$checks, $cfg) {
        $checks[] = ['id' => $id, 'label_fa' => $fa, 'state' => $state,
                     'detail' => $detail === null ? null : rm_scrub($detail, $cfg)];
    };
    $v = rm_validate_key($cfg);
    if (!$v['ok']) {
        $add('api_key', 'کلید ریلوی', 'fail', $v['error']);
        return ['ok' => false, 'checks' => $checks, 'plan' => null,
                'workspace_id' => null, 'workspace_name' => null,
                'workspaces' => []];
    }
    $add('api_key', 'کلید ریلوی', 'ok', $v['workspace_name']);
    if (count($v['workspaces']) > 1 && empty($cfg['workspace_id'])) {
        $add('workspace', 'ورک‌اسپیس', 'warn',
             'این کلید چند ورک‌اسپیس داره؛ اولی انتخاب شد');
    } else {
        $add('workspace', 'ورک‌اسپیس', 'ok', $v['workspace_name']);
    }
    $plan = $v['plan'];
    if ($plan === null) {
        $add('plan', 'پلن و اعتبار', 'warn', 'وضعیت پلن خونده نشد');
    } elseif ($plan['is_trialing']) {
        $days = $plan['trial_days_remaining'];
        $credit = $plan['credit_remaining'];
        $detail = 'تریال'
            . ($days !== null ? ' — ' . $days . ' روز مونده' : '')
            . ($credit !== null ? ' — اعتبار باقی‌مونده $' . $credit : '')
            . '؛ سقف حجم دیسک روی تریال ۵۰۰ مگه';
        $add('plan', 'پلن و اعتبار',
             ($credit !== null && (float)$credit <= 0) ? 'fail' : 'warn', $detail);
    } else {
        $add('plan', 'پلن و اعتبار', 'ok', 'اکانت تریال نیست');
    }
    // Name collision = adoption on the real run, not an error.
    $p = rm_gql($cfg, rm_q_workspace_projects(),
                ['workspaceId' => $v['workspace_id']]);
    if ($p['ok']) {
        $found = false;
        foreach (($p['data']['workspace']['projects']['edges'] ?? []) as $e) {
            if (($e['node']['name'] ?? '') === $cfg['project_name']) {
                $found = true;
            }
        }
        $add('project_name', 'پروژه‌ی هم‌نام', $found ? 'warn' : 'ok',
             $found ? 'پروژه‌ای با این اسم هست؛ همون ادامه پیدا می‌کنه'
                    : 'پروژه‌ی جدید ساخته می‌شه');
    } else {
        $add('project_name', 'پروژه‌ی هم‌نام', 'warn', $p['error']);
    }
    $add('repo_access', 'دسترسی به ریپوی گیت‌هاب', 'warn',
         'تا وقتی سرویس ساخته نشه معلوم نمی‌شه؛ اکانت جدید باید به ریپوی '
         . $cfg['repo'] . ' دسترسی داشته باشه');
    $add('db_migration', 'انتقال دیتابیس و سشن‌ها', 'warn',
         'خودکار نیست؛ بکاپ attack.db و سشن‌ها باید جدا منتقل بشه');
    $ok = true;
    foreach ($checks as $c) {
        if ($c['state'] === 'fail') {
            $ok = false;
        }
    }
    return ['ok' => $ok, 'checks' => $checks, 'plan' => $plan,
            'workspace_id' => $v['workspace_id'],
            'workspace_name' => $v['workspace_name'],
            'workspaces' => $v['workspaces']];
}

/* ------------------------------------------------------------------ */
/* Provisioning steps (each: state+cfg -> state, idempotent)           */
/* ------------------------------------------------------------------ */

function rm_step_validate_key($state, $cfg)
{
    $v = rm_validate_key($cfg);
    if (!$v['ok']) {
        return rm_fail($state, $cfg, 'validate_key', $v['error'], $v['retryable']);
    }
    $state['workspace_id'] = $v['workspace_id'];
    $state['workspace_name'] = $v['workspace_name'];
    $state['plan'] = $v['plan'];
    $state['account_name'] = $v['account_name'] ?? null;
    $state['account_email'] = $v['email'] ?? null;
    $state['new_account'] = [
        'account_name' => $state['account_name'],
        'email' => $state['account_email'],
        'workspace_id' => $v['workspace_id'],
        'workspace_name' => $v['workspace_name'],
        'plan' => $v['plan'],
        'fetched_at' => rm_now($cfg),
    ];
    rm_done($state, $cfg, 'validate_key', $v['workspace_name']);
    return $state;
}

function rm_first_environment_id($projectNode)
{
    foreach (($projectNode['environments']['edges'] ?? []) as $e) {
        if (!empty($e['node']['id'])) {
            return $e['node']['id'];
        }
    }
    return null;
}

function rm_step_create_project($state, $cfg)
{
    if (!empty($state['project_id']) && !empty($state['environment_id'])) {
        rm_done($state, $cfg, 'create_project', 'از قبل ساخته شده');
        return $state;
    }
    // Adopt a same-name project (state lost / earlier partial run).
    if (empty($state['project_id']) && !empty($state['workspace_id'])) {
        $p = rm_gql($cfg, rm_q_workspace_projects(),
                    ['workspaceId' => $state['workspace_id']]);
        if ($p['ok']) {
            foreach (($p['data']['workspace']['projects']['edges'] ?? []) as $e) {
                if (($e['node']['name'] ?? '') === $cfg['project_name']
                    && !empty($e['node']['id'])) {
                    $state['project_id'] = $e['node']['id'];
                    break;
                }
            }
        }
    }
    if (empty($state['project_id'])) {
        $input = ['name' => $cfg['project_name']];
        if (!empty($state['workspace_id'])) {
            $input['workspaceId'] = $state['workspace_id'];
        }
        $r = rm_gql($cfg, rm_m_project_create(), ['input' => $input]);
        if (!$r['ok']) {
            return rm_fail($state, $cfg, 'create_project', $r['error'], $r['retryable']);
        }
        $node = $r['data']['projectCreate'] ?? [];
        $state['project_id'] = $node['id'] ?? null;
        $state['environment_id'] = rm_first_environment_id($node);
        if (empty($state['project_id'])) {
            return rm_fail($state, $cfg, 'create_project',
                           'پروژه ساخته شد ولی آیدیش برنگشت');
        }
    }
    if (empty($state['environment_id'])) {
        $r = rm_gql($cfg, rm_q_project_services(),
                    ['projectId' => $state['project_id']]);
        if (!$r['ok']) {
            return rm_fail($state, $cfg, 'create_project', $r['error'], $r['retryable']);
        }
        $state['environment_id'] =
            rm_first_environment_id($r['data']['project'] ?? []);
        if (empty($state['environment_id'])) {
            return rm_fail($state, $cfg, 'create_project',
                           'ان‌وایرنمنت پروژه پیدا نشد');
        }
    }
    rm_done($state, $cfg, 'create_project', $cfg['project_name']);
    return $state;
}

function rm_step_create_service($state, $cfg)
{
    if (!empty($state['service_id'])) {
        rm_done($state, $cfg, 'create_service', 'از قبل ساخته شده');
        return $state;
    }
    // Adopt a same-name service inside the project.
    $r = rm_gql($cfg, rm_q_project_services(),
                ['projectId' => $state['project_id']]);
    if ($r['ok']) {
        foreach (($r['data']['project']['services']['edges'] ?? []) as $e) {
            if (($e['node']['name'] ?? '') === $cfg['service_name']
                && !empty($e['node']['id'])) {
                $state['service_id'] = $e['node']['id'];
                rm_done($state, $cfg, 'create_service',
                        'سرویس هم‌نام از قبل بود؛ همون استفاده شد');
                return $state;
            }
        }
    }
    $input = [
        'projectId' => $state['project_id'],
        'name' => $cfg['service_name'],
        'source' => ['repo' => $cfg['repo']],
    ];
    if (!empty($cfg['branch'])) {
        $input['branch'] = $cfg['branch'];
    }
    $r = rm_gql($cfg, rm_m_service_create(), ['input' => $input]);
    if (!$r['ok']) {
        // Most likely cause: the new account's GitHub connection
        // cannot read the (private) repo — limit 1 in the header.
        // Edit 63: exact failure Ali hit — project created,
        // service refused: new account's GitHub connection
        // cannot read the private repo. Precise steps; retry
        // resumes from this step (project_id already saved).
        return rm_fail($state, $cfg, 'create_service',
            $r['error'] . "\nپروژه ساخته شد، فقط ساخت سرویس مونده. قدم‌ها:\n"
            . "۱) با اکانت جدید ریلوی برو Account Settings ← Integrations\n"
            . "۲) گیت‌هاب رو وصل کن (همون اکانتی که به ریپو دسترسی داره)\n"
            . "۳) Railway GitHub App رو روی ریپو نصب/مجاز کن (Configure ← انتخاب ریپو)\n"
            . "۴) برگرد اینجا و «تلاش دوباره» رو بزن — از همین مرحله ادامه میده و پروژه از اول ساخته نمی‌شه.",
            $r['retryable']);
    }
    $state['service_id'] = $r['data']['serviceCreate']['id'] ?? null;
    if (empty($state['service_id'])) {
        return rm_fail($state, $cfg, 'create_service',
                       'سرویس ساخته شد ولی آیدیش برنگشت');
    }
    rm_done($state, $cfg, 'create_service', $cfg['repo']);
    return $state;
}

function rm_step_create_volume($state, $cfg)
{
    if (!empty($state['volume_id'])) {
        rm_done($state, $cfg, 'create_volume', 'از قبل ساخته شده');
        return $state;
    }
    // Adopt an existing volume (crash after create, before save):
    // a second volumeCreate on the same service would just error.
    $q = rm_gql($cfg, rm_q_project_volumes(),
                ['projectId' => $state['project_id']]);
    if ($q['ok']) {
        $vols = [];
        foreach (($q['data']['project']['volumes']['edges'] ?? []) as $e) {
            if (!empty($e['node']['id'])) {
                $vols[] = $e['node'];
            }
        }
        foreach ($vols as $vol) {
            if (($vol['name'] ?? '') === 'data' || count($vols) === 1) {
                $state['volume_id'] = $vol['id'];
                rm_done($state, $cfg, 'create_volume',
                        'حجم از قبل بود؛ همون استفاده شد');
                return $state;
            }
        }
    }
    $r = rm_gql($cfg, rm_m_volume_create(), ['input' => [
        'projectId' => $state['project_id'],
        'environmentId' => $state['environment_id'],
        'serviceId' => $state['service_id'],
        'mountPath' => $cfg['volume_mount'],
    ]]);
    if (!$r['ok']) {
        // Trial cap (500 MB) / plan limits surface here.
        return rm_fail($state, $cfg, 'create_volume', $r['error'], $r['retryable']);
    }
    $state['volume_id'] = $r['data']['volumeCreate']['id'] ?? null;
    if (empty($state['volume_id'])) {
        return rm_fail($state, $cfg, 'create_volume',
                       'حجم ساخته شد ولی آیدیش برنگشت');
    }
    rm_done($state, $cfg, 'create_volume', $cfg['volume_mount']);
    return $state;
}

/* Builds the name => value map to upsert. Values live only in this
 * local array + the GraphQL request; state records names only. */
function rm_variable_values($cfg)
{
    $vars = [];
    foreach ((array)$cfg['variables'] as $name => $value) {
        $name = strtoupper(trim((string)$name));
        if (!preg_match('/^[A-Z][A-Z0-9_]*$/', $name)) {
            continue;
        }
        if (in_array($name, rm_reserved_variable_names(), true)) {
            continue;
        }
        if ($value === null || $value === '') {
            continue;
        }
        $vars[$name] = (string)$value;
    }
    if (empty($vars['BOT_TOKEN']) && !empty($cfg['bot_token'])) {
        $vars['BOT_TOKEN'] = (string)$cfg['bot_token'];
    }
    if (empty($vars['DB_PATH'])) {
        $vars['DB_PATH'] = rtrim($cfg['volume_mount'], '/') . '/attack.db';
    }
    // Edit 70: the NEW service identifies itself as 'new' forever
    // (the original has no such variable and defaults to 'old'),
    // so مشخصات/مینی‌اپ/supervisor never guess which server they
    // are on. Not a secret; names-only state may list it.
    $vars['TEROR_SERVER_ID'] = 'new';
    if (!empty($cfg['set_railway_token_var'])
        && empty($vars['RAILWAY_API_TOKEN']) && !empty($cfg['api_key'])) {
        // مشخصات trial check on the new account reads this.
        $vars['RAILWAY_API_TOKEN'] = (string)$cfg['api_key'];
    }
    return $vars;
}

function rm_step_set_variables($state, $cfg)
{
    $vars = rm_variable_values($cfg);
    if (empty($vars['BOT_TOKEN'])) {
        return rm_fail($state, $cfg, 'set_variables',
                       'توکن بات برای انتقال در دسترس نیست', false);
    }
    $r = rm_gql($cfg, rm_m_variables_upsert(), ['input' => [
        'projectId' => $state['project_id'],
        'environmentId' => $state['environment_id'],
        'serviceId' => $state['service_id'],
        'variables' => (object)$vars,
        'replace' => false,
        // No deploy storm: the explicit deploy step deploys once,
        // with volume + variables already in place.
        'skipDeploys' => true,
    ]]);
    if (!$r['ok']) {
        return rm_fail($state, $cfg, 'set_variables', $r['error'], $r['retryable']);
    }
    $names = array_keys($vars);
    sort($names);
    $state['variables_set'] = $names;
    rm_done($state, $cfg, 'set_variables', implode(', ', $names));
    return $state;
}

function rm_step_create_domain($state, $cfg)
{
    if (!empty($state['domain'])) {
        rm_done($state, $cfg, 'create_domain', $state['domain']);
        return $state;
    }
    // Adopt an existing service domain if one is already attached.
    $r = rm_gql($cfg, rm_q_service_instance(), [
        'environmentId' => $state['environment_id'],
        'serviceId' => $state['service_id'],
    ]);
    if ($r['ok']) {
        $doms = $r['data']['serviceInstance']['domains']['serviceDomains'] ?? [];
        foreach ((array)$doms as $d) {
            if (!empty($d['domain'])) {
                $state['domain'] = rm_clean_domain($d['domain']);
                rm_done($state, $cfg, 'create_domain', $state['domain']);
                return $state;
            }
        }
    }
    $r = rm_gql($cfg, rm_m_domain_create(), ['input' => [
        'environmentId' => $state['environment_id'],
        'serviceId' => $state['service_id'],
    ]]);
    if (!$r['ok']) {
        return rm_fail($state, $cfg, 'create_domain', $r['error'], $r['retryable']);
    }
    $state['domain'] = rm_clean_domain($r['data']['serviceDomainCreate']['domain'] ?? '');
    if ($state['domain'] === '') {
        return rm_fail($state, $cfg, 'create_domain',
                       'دامنه ساخته شد ولی برنگشت');
    }
    rm_done($state, $cfg, 'create_domain', $state['domain']);
    return $state;
}

function rm_deployment_terminal($status)
{
    // Returns 'success' | 'failed' | 'waiting'
    $s = strtoupper((string)$status);
    if ($s === 'SUCCESS') {
        return 'success';
    }
    if (in_array($s, ['FAILED', 'CRASHED', 'REMOVED', 'SKIPPED'], true)) {
        return 'failed';
    }
    return 'waiting';   // BUILDING/DEPLOYING/QUEUED/WAITING/...
}

function rm_step_deploy($state, $cfg)
{
    // Trigger once; later advances only poll status. A failed
    // deployment clears deployment_id on retry (rm_retry_failed)
    // so the next advance triggers a fresh one.
    if (empty($state['deployment_id'])) {
        $r = rm_gql($cfg, rm_m_deploy(), [
            'environmentId' => $state['environment_id'],
            'serviceId' => $state['service_id'],
        ]);
        if (!$r['ok']) {
            return rm_fail($state, $cfg, 'deploy', $r['error'], $r['retryable']);
        }
        $depId = $r['data']['serviceInstanceDeploy'] ?? null;
        $state['deployment_id'] = is_string($depId) ? $depId : 'triggered';
        $state['deployment_status'] = 'QUEUED';
    }
    $r = rm_gql($cfg, rm_q_deployments(), [
        'input' => [
            'projectId' => $state['project_id'],
            'environmentId' => $state['environment_id'],
            'serviceId' => $state['service_id'],
        ],
        'first' => 1,
    ]);
    if (!$r['ok']) {
        // Trigger already sent; a poll failure is not a deploy
        // failure — stay waiting (bounded by the deploy timeout).
        if (rm_waiting($state, $cfg, 'deploy', $r['error'],
                       $cfg['deploy_timeout_sec'])) {
            return rm_fail($state, $cfg, 'deploy',
                'وضعیت دیپلوی خونده نشد و مهلتش تموم شد: ' . $r['error']);
        }
        return $state;
    }
    $node = $r['data']['deployments']['edges'][0]['node'] ?? null;
    if (is_array($node)) {
        if (!empty($node['id'])) {
            $state['deployment_id'] = $node['id'];
        }
        $state['deployment_status'] = $node['status'] ?? null;
    }
    $verdict = rm_deployment_terminal($state['deployment_status']);
    if ($verdict === 'success') {
        rm_done($state, $cfg, 'deploy', 'SUCCESS');
    } elseif ($verdict === 'failed') {
        return rm_fail($state, $cfg, 'deploy',
            'دیپلوی ناموفق بود (' . $state['deployment_status']
            . ')؛ لاگ بیلد رو توی داشبورد اکانت جدید ببین');
    } else {
        $detail = (string)($state['deployment_status'] ?? 'در حال دیپلوی');
        if (rm_waiting($state, $cfg, 'deploy', $detail,
                       $cfg['deploy_timeout_sec'])) {
            return rm_fail($state, $cfg, 'deploy',
                'دیپلوی بیش از ' . (int)round($cfg['deploy_timeout_sec'] / 60)
                . ' دقیقه طول کشید (' . $detail
                . ')؛ لاگ بیلد رو توی داشبورد اکانت جدید ببین و دوباره تلاش کن');
        }
    }
    return $state;
}

/* Health = webhook endpoint answers + mini-app page serves.
 * GET / hits index.php with an empty update: it answers 200 "OK"
 * without touching Telegram. This proves the new instance is up;
 * it does NOT prove DB/sessions were migrated (limit 3). */
function rm_health_probe($domain, $cfg)
{
    $cfg = rm_cfg($cfg);
    $domain = rm_clean_domain($domain);
    if ($domain === '') {
        return ['ok' => false, 'error' => 'دامنه‌ی جدید مشخص نیست'];
    }
    try {
        $root = rm_http($cfg, 'GET', 'https://' . $domain . '/', [], null);
    } catch (Throwable $e) {
        return ['ok' => false, 'error' => rm_scrub($e->getMessage(), $cfg)];
    }
    if ($root['status'] !== 200) {
        return ['ok' => false,
                'error' => 'وبهوک سرویس جدید جواب نداد (HTTP ' . $root['status'] . ')'];
    }
    try {
        $mini = rm_http($cfg, 'GET',
                        'https://' . $domain . $cfg['health_path'], [], null);
    } catch (Throwable $e) {
        return ['ok' => false, 'error' => rm_scrub($e->getMessage(), $cfg)];
    }
    if ($mini['status'] !== 200 || stripos($mini['body'], '<') === false) {
        return ['ok' => false,
                'error' => 'مینی‌اپ سرویس جدید بالا نیومده (HTTP ' . $mini['status'] . ')'];
    }
    return ['ok' => true, 'error' => null];
}

function rm_step_health_check($state, $cfg)
{
    $h = rm_health_probe($state['domain'] ?? '', $cfg);
    if (!$h['ok']) {
        // A just-deployed service may need a warm-up minute; wait
        // (bounded) instead of failing on the first probe — but
        // never wait forever.
        if ((int)$cfg['health_timeout_sec'] <= 0
            || rm_waiting($state, $cfg, 'health_check', $h['error'],
                          $cfg['health_timeout_sec'])) {
            return rm_fail($state, $cfg, 'health_check',
                $h['error'] . ' — سرور جدید سالم نشد؛ روی سرور اصلی (قبلی) (فعال ✅) موندی');
        }
        return $state;
    }
    rm_done($state, $cfg, 'health_check', $state['domain']);
    return $state;
}

/* ------------------------------------------------------------------ */
/* Advance / retry                                                     */
/* ------------------------------------------------------------------ */

/* Runs exactly ONE provisioning step (the first not-done one).
 * No-op when ready/switched/failed — a failed step needs an
 * explicit rm_retry_failed() so the UI can show the error first. */
function rm_advance($state, $cfg)
{
    $cfg = rm_cfg($cfg);
    if (empty($state['old_domain']) && !empty($cfg['old_domain'])) {
        $state['old_domain'] = rm_clean_domain($cfg['old_domain']);
    }
    if (in_array($state['status'], ['ready_to_switch', 'switched', 'failed'], true)) {
        return $state;
    }
    $state['status'] = 'in_progress';
    $handlers = [
        'validate_key' => 'rm_step_validate_key',
        'create_project' => 'rm_step_create_project',
        'create_service' => 'rm_step_create_service',
        'create_volume' => 'rm_step_create_volume',
        'set_variables' => 'rm_step_set_variables',
        'create_domain' => 'rm_step_create_domain',
        'deploy' => 'rm_step_deploy',
        'health_check' => 'rm_step_health_check',
    ];
    if (empty($state['started_at'])) {
        $state['started_at'] = rm_now($cfg);
    }
    foreach (rm_steps() as $step) {
        $st = $state['steps'][$step]['state'] ?? 'pending';
        if ($st === 'done') {
            continue;
        }
        // Running marker: rm_tick persists this BEFORE the step so
        // a crash mid-step is detectable (stale-running reset).
        $prev = $state['steps'][$step] ?? rm_blank_step();
        $state['steps'][$step] = array_merge($prev, [
            'state' => 'running',
            'started_at' => rm_now($cfg),
            'attempts' => (int)($prev['attempts'] ?? 0)
                + ($st === 'waiting' ? 0 : 1),
        ]);
        $state = call_user_func($handlers[$step], $state, $cfg);
        if (($state['steps'][$step]['state'] ?? '') !== 'waiting') {
            $state['next_poll_at'] = null;
        }
        break;
    }
    if ($state['status'] !== 'failed') {
        $allDone = true;
        foreach (rm_steps() as $step) {
            if (($state['steps'][$step]['state'] ?? '') !== 'done') {
                $allDone = false;
            }
        }
        $state['status'] = $allDone ? 'ready_to_switch' : 'in_progress';
        if ($allDone) {
            rm_touch($state, $cfg, 'ready_to_switch', 'ready',
                     $state['domain']);
        }
    }
    $state['updated_at'] = rm_now($cfg);
    return $state;
}

/* Convenience loop for CLI/tests; the mini-app should poll
 * rm_advance instead. Stops on failure or a waiting deploy. */
function rm_run_until_blocked($state, $cfg, $maxSteps = 20)
{
    for ($i = 0; $i < $maxSteps; $i++) {
        $before = rm_state_to_json($state);
        $state = rm_advance($state, $cfg);
        if (in_array($state['status'], ['ready_to_switch', 'switched', 'failed'], true)) {
            break;
        }
        if (rm_state_to_json($state) === $before) {
            break;
        }
        foreach (rm_steps() as $step) {
            if (($state['steps'][$step]['state'] ?? '') === 'waiting') {
                return $state;
            }
        }
    }
    return $state;
}

function rm_retry_failed($state, $cfg = [])
{
    if ($state['status'] !== 'failed') {
        return $state;
    }
    foreach (rm_steps() as $step) {
        if (($state['steps'][$step]['state'] ?? '') === 'failed') {
            $prev = $state['steps'][$step] ?? rm_blank_step();
            $state['steps'][$step] = array_merge(rm_blank_step(), [
                'attempts' => (int)($prev['attempts'] ?? 0),
            ]);
            if ($step === 'deploy') {
                // Fresh trigger next time, not a re-poll of the corpse.
                $state['deployment_id'] = null;
                $state['deployment_status'] = null;
            }
        }
    }
    $state['status'] = 'in_progress';
    $state['last_error'] = null;
    $state['next_poll_at'] = null;
    $state['updated_at'] = rm_now(rm_cfg($cfg));
    return $state;
}

/* انتقال به سرور جدید: start (or resume) provisioning.
 * auto_switch=true means: once healthy, rm_tick switches the
 * webhook by itself; any failure leaves traffic on the current
 * server (webhook is only touched after a fresh health probe). */
function rm_start($state, $cfg = [])
{
    $cfg = rm_cfg($cfg);
    if (!empty($cfg['old_domain']) && empty($state['old_domain'])) {
        $state['old_domain'] = rm_clean_domain($cfg['old_domain']);
    }
    if ($state['status'] === 'switched' && $state['active'] === 'new') {
        $state['last_error'] = ['step' => 'start', 'retryable' => false,
            'at' => rm_now($cfg),
            'message' => 'الان روی سرور جدید (فعال ✅) هستی؛ اول برگرد به سرور اصلی (قبلی)'];
        return $state;
    }
    if (array_key_exists('auto_switch', $cfg) && $cfg['auto_switch'] !== null) {
        $state['auto_switch'] = !empty($cfg['auto_switch']);
    }
    if (!empty($cfg['db_migrated'])) {
        $state['db_migrated'] = true;
    }
    if ($state['status'] === 'failed') {
        $state = rm_retry_failed($state, $cfg);
    } elseif (in_array($state['status'], ['idle', 'rolled_back'], true)) {
        // Fresh run from rolled_back keeps created resources (IDs
        // stay, steps re-verify cheaply); from idle nothing exists.
        if ($state['status'] === 'idle') {
            foreach (rm_steps() as $step) {
                $state['steps'][$step] = rm_blank_step();
            }
            $state['started_at'] = null;
        }
        $state['status'] = 'in_progress';
        $state['last_error'] = null;
    }
    // in_progress / ready_to_switch: resume as-is (idempotent).
    if (empty($state['started_at'])) {
        $state['started_at'] = rm_now($cfg);
    }
    $state['next_poll_at'] = null;
    $state['updated_at'] = rm_now($cfg);
    rm_touch($state, $cfg, 'start', 'started',
             !empty($state['auto_switch']) ? 'auto_switch' : 'provision_only');
    return $state;
}

/* Escape hatch from any stuck state: forget the migration (the
 * webhook is NOT touched; created resources on the new account
 * are left for manual dashboard cleanup). Refused while traffic
 * is on the new server — roll back first. */
function rm_reset($state, $cfg = [])
{
    $cfg = rm_cfg($cfg);
    if (($state['active'] ?? 'old') === 'new') {
        $state['last_error'] = ['step' => 'reset', 'retryable' => false,
            'at' => rm_now($cfg),
            'message' => 'الان روی سرور جدید (فعال ✅) هستی؛ اول بازگشت به سرور اصلی (قبلی) رو بزن'];
        return $state;
    }
    $fresh = rm_new_state($state['old_domain'] ?? ($cfg['old_domain'] ?? ''));
    $fresh['current_account'] = $state['current_account'] ?? null;
    $fresh['created_at'] = $state['created_at'] ?? $fresh['created_at'];
    rm_touch($fresh, $cfg, 'reset', 'reset', null);
    return $fresh;
}

/* ------------------------------------------------------------------ */
/* Tick driver (Edit 62) — what actually runs the steps                */
/* ------------------------------------------------------------------ */

/* Called by the mini-app status poll (and safe for a cron_loop
 * hook). Loads state, recovers stale/crashed steps, advances
 * within a time budget, auto-switches when asked + healthy,
 * persists after every step, writes railway_server_info, and
 * returns the state with a transient '_tick' report. Concurrent
 * polls: flock winner drives, losers return the stored state
 * with busy=true instead of double-running a step. */
function rm_tick($pdo, $cfg = [], $opts = [])
{
    $cfg = rm_cfg($cfg);
    $now = rm_now($cfg);
    $tick = ['driven' => false, 'busy' => false, 'stale' => false,
             'steps_run' => 0, 'recovered' => null];
    $lockFh = null;
    if (!empty($cfg['lock_path'])) {
        $lockFh = @fopen($cfg['lock_path'], 'c');
        if ($lockFh && !flock($lockFh, LOCK_EX | LOCK_NB)) {
            $state = rm_db_load($pdo) ?: rm_new_state($cfg['old_domain']);
            $tick['busy'] = true;
            $state['_tick'] = $tick;
            fclose($lockFh);
            return $state;
        }
    }
    try {
        $state = rm_db_load($pdo);
        if ($state === null) {
            $state = rm_new_state($cfg['old_domain']);
            rm_db_save($pdo, $state);
        }
        if (!empty($cfg['old_domain']) && empty($state['old_domain'])) {
            $state['old_domain'] = rm_clean_domain($cfg['old_domain']);
        }
        // Stale: in_progress but nobody polled for a while. The
        // closed-app gap must not eat the deploy/health timeouts,
        // so shift the waiting clocks forward by the gap, then
        // drive immediately — never sit in «آماده‌سازی».
        if ($state['status'] === 'in_progress'
            && ($now - (int)$state['updated_at']) > (int)$cfg['stale_after_sec']) {
            $gap = $now - (int)$state['updated_at'];
            $tick['stale'] = true;
            $state['last_stale_at'] = $now;
            foreach (rm_steps() as $step) {
                if (!empty($state['steps'][$step]['waiting_since'])) {
                    $state['steps'][$step]['waiting_since'] += $gap;
                }
                if (!empty($state['steps'][$step]['started_at'])) {
                    $state['steps'][$step]['started_at'] += $gap;
                }
            }
            if (!empty($state['started_at'])) {
                $state['started_at'] += $gap;
            }
            rm_touch($state, $cfg, 'tick', 'stale_resume', (string)$gap);
            $state['next_poll_at'] = null;
        }
        // Crashed mid-step: 'running' marker older than any single
        // step can legitimately take -> reset for idempotent retry
        // (adoption by name covers resources already created).
        if ($state['status'] === 'in_progress') {
            $cur = rm_current_step($state);
            if ($cur !== null
                && ($state['steps'][$cur]['state'] ?? '') === 'running'
                && !empty($state['steps'][$cur]['started_at'])
                && ($now - (int)$state['steps'][$cur]['started_at'])
                    > (int)$cfg['step_stale_sec']) {
                $attempts = (int)($state['steps'][$cur]['attempts'] ?? 0);
                $state['steps'][$cur] = array_merge(rm_blank_step(),
                    ['attempts' => $attempts]);
                if ($cur === 'deploy') {
                    $state['deployment_id'] = null;
                    $state['deployment_status'] = null;
                }
                $tick['recovered'] = $cur;
                rm_touch($state, $cfg, $cur, 'stale_running_reset', null);
                $state['next_poll_at'] = null;
            }
        }
        $state = rm_refresh_accounts($state, $cfg, !empty($opts['refresh_accounts']));
        // Drive provisioning.
        if ($state['status'] === 'in_progress'
            && (empty($state['next_poll_at']) || $state['next_poll_at'] <= $now
                || !empty($opts['force']))) {
            $deadline = $now + max(1, (int)$cfg['tick_budget_sec']);
            $maxSteps = max(1, (int)$cfg['tick_max_steps']);
            for ($i = 0; $i < $maxSteps; $i++) {
                $cur = rm_current_step($state);
                if ($cur === null) {
                    break;
                }
                // Persist the running marker BEFORE executing.
                $prev = $state['steps'][$cur] ?? rm_blank_step();
                if (($prev['state'] ?? '') !== 'waiting') {
                    $state['steps'][$cur] = array_merge($prev, [
                        'state' => 'running', 'started_at' => rm_now($cfg)]);
                    rm_db_save($pdo, $state);
                }
                $state = rm_advance($state, $cfg);
                $tick['driven'] = true;
                $tick['steps_run']++;
                rm_db_save($pdo, $state);
                if ($state['status'] !== 'in_progress') {
                    break;
                }
                $curState = $state['steps'][$cur]['state'] ?? '';
                if ($curState === 'waiting' || $curState === 'failed') {
                    break;
                }
                if (rm_now($cfg) >= $deadline) {
                    break;
                }
            }
        }
        // انتقال خودکار: healthy + asked -> switch now. Failure
        // leaves the webhook on the current server (rm_switch
        // re-probes health first) and disarms auto_switch so
        // polls don't hammer Telegram; user retries explicitly.
        if ($state['status'] === 'ready_to_switch'
            && !empty($state['auto_switch'])) {
            $state = rm_switch($state, $cfg);
            $tick['driven'] = true;
            if ($state['status'] !== 'switched') {
                $state['auto_switch'] = false;
            }
            rm_db_save($pdo, $state);
        }
        rm_db_save($pdo, $state);
        try {
            rm_write_server_info($pdo, $state, $cfg);
        } catch (Throwable $e) {
            // مشخصات info is best-effort; never break the driver.
        }
        $state['_tick'] = $tick;
        return $state;
    } finally {
        if ($lockFh) {
            flock($lockFh, LOCK_UN);
            fclose($lockFh);
        }
    }
}

/* ------------------------------------------------------------------ */
/* Switch / rollback (the only moments traffic moves)                  */
/* ------------------------------------------------------------------ */

function rm_webhook_url($domain, $cfg)
{
    $path = '/' . ltrim((string)$cfg['webhook_path'], '/');
    return 'https://' . rm_clean_domain($domain) . $path;
}

function rm_raw_set_webhook($cfg, $url, $allowedUpdates)
{
    $params = ['url' => $url];
    if (is_array($allowedUpdates) && $allowedUpdates) {
        $params['allowed_updates'] = array_values($allowedUpdates);
    }
    $r = rm_telegram($cfg, 'setWebhook', $params);
    if (!$r['ok']) {
        return [false, $r['error']];
    }
    $info = rm_telegram($cfg, 'getWebhookInfo');
    $actual = $info['ok'] ? ($info['result']['url'] ?? '') : '';
    if ($actual !== $url) {
        return [false, 'وبهوک ست شد ولی تأیید نشد'
            . ($actual !== '' ? ' (الان روی ' . rm_scrub($actual, $cfg) . ' هست)' : '')];
    }
    return [true, null];
}

function rm_set_webhook($state, $cfg, $domain, $action)
{
    $url = rm_webhook_url($domain, $cfg);
    // Preserve the CURRENT allowed_updates (my_chat_member etc.
    // only arrive when listed; a bare setWebhook would silently
    // drop them) unless cfg overrides explicitly.
    $allowed = $cfg['allowed_updates'];
    $before = rm_telegram($cfg, 'getWebhookInfo');
    $beforeUrl = $before['ok'] ? ($before['result']['url'] ?? '') : '';
    if (!is_array($allowed) || !$allowed) {
        $allowed = $before['ok']
            ? ($before['result']['allowed_updates'] ?? null) : null;
    }
    list($ok, $err) = rm_raw_set_webhook($cfg, $url, $allowed);
    if (!$ok) {
        // Automatic rollback: if Telegram ended up somewhere else,
        // point it back where it was before we touched anything.
        if ($beforeUrl !== '' && $beforeUrl !== $url) {
            list($backOk, $backErr) = rm_raw_set_webhook($cfg, $beforeUrl, $allowed);
            $err .= $backOk
                ? ' — وبهوک به سرور اصلی (قبلی) برگردونده شد'
                : ' — برگردوندن وبهوک هم ناموفق بود: ' . $backErr;
            rm_touch($state, $cfg, $action, 'auto_rollback',
                     $backOk ? $beforeUrl : $backErr);
        }
        $state['last_error'] = ['step' => $action, 'message' => $err,
                                'retryable' => true, 'at' => rm_now($cfg)];
        rm_touch($state, $cfg, $action, 'failed', $err);
        return [$state, false];
    }
    return [$state, true];
}

/* Webhook -> new domain. Only from ready_to_switch / rolled_back,
 * and only after a FRESH health probe. On any failure the webhook
 * stays wherever it was (old), status/active unchanged. */
function rm_switch($state, $cfg)
{
    $cfg = rm_cfg($cfg);
    if ($state['status'] === 'switched' && $state['active'] === 'new') {
        return $state;   // already there: idempotent no-op
    }
    // Edit 63: switch exists regardless of provisioning
    // status — a domain + a passing health probe is the
    // gate, not the state machine's happy path.
    if (empty($state['domain']) || $state['active'] === 'new') {
        $state['last_error'] = [
            'step' => 'switch', 'retryable' => false, 'at' => rm_now($cfg),
            'message' => 'سرویس جدید هنوز آماده‌ی انتقال نیست',
        ];
        return $state;
    }
    $h = rm_health_probe($state['domain'], $cfg);
    if (!$h['ok']) {
        $state['last_error'] = ['step' => 'switch', 'message' => $h['error'],
                                'retryable' => true, 'at' => rm_now($cfg)];
        rm_touch($state, $cfg, 'switch', 'blocked_unhealthy', $h['error']);
        return $state;
    }
    list($state, $ok) = rm_set_webhook($state, $cfg, $state['domain'], 'switch');
    if (!$ok) {
        return $state;
    }
    // Edit 70: warm the new instance before Ali opens the panel
    // there (cold opcache/shell read as «پنل کنده»).
    rm_warmup($state['domain'], $cfg);
    $state['active'] = 'new';
    $state['status'] = 'switched';
    $state['switched_at'] = rm_now($cfg);
    $state['auto_switch'] = false;
    $state['last_error'] = null;
    $state['updated_at'] = rm_now($cfg);
    rm_touch($state, $cfg, 'switch', 'done', $state['domain']);
    return $state;
}

/* Webhook -> old domain. Safe to call when never switched (no
 * Telegram call at all). The new service is left running — delete
 * it manually in the dashboard once sure; nothing here deletes. */
function rm_rollback($state, $cfg)
{
    $cfg = rm_cfg($cfg);
    $old = $state['old_domain'] ?: rm_clean_domain($cfg['old_domain']);
    if ($old === '') {
        $state['last_error'] = [
            'step' => 'rollback', 'retryable' => false, 'at' => rm_now($cfg),
            'message' => 'دامنه‌ی قبلی مشخص نیست؛ بازگشت ممکن نیست',
        ];
        return $state;
    }
    $state['old_domain'] = $old;
    if ($state['active'] !== 'new') {
        if ($state['status'] === 'ready_to_switch') {
            $state['status'] = 'rolled_back';
        }
        rm_touch($state, $cfg, 'rollback', 'noop_never_switched', $old);
        return $state;
    }
    list($state, $ok) = rm_set_webhook($state, $cfg, $old, 'rollback');
    if (!$ok) {
        return $state;   // still active=new; caller can retry
    }
    rm_warmup($old, $cfg);
    $state['active'] = 'old';
    $state['status'] = 'rolled_back';
    $state['rolled_back_at'] = rm_now($cfg);
    $state['auto_switch'] = false;
    $state['last_error'] = null;
    $state['updated_at'] = rm_now($cfg);
    rm_touch($state, $cfg, 'rollback', 'done', $old);
    return $state;
}

/* ------------------------------------------------------------------ */
/* Edit 70 — TWO servers: identity, load split, sync, warmup           */
/* ------------------------------------------------------------------ */
/*
 * After a successful transfer BOTH Railway services keep running
 * (rollback stays possible), and Ali could not tell which server
 * runs the self / attacker / mini-app, nor split the load. Design,
 * honestly:
 *
 * - Identity: every instance knows itself. TEROR_SERVER_ID ('old' |
 *   'new') is set as a variable on the NEW service during
 *   provisioning (rm_variable_values); the original service has no
 *   such variable and defaults to 'old'. Domain matching against
 *   the migration state (old_domain / domain) is the fallback, so
 *   already-provisioned pairs identify correctly with no dashboard
 *   work. Webhook + mini-app are SINGLE-active: Telegram points at
 *   exactly one domain (state['active']); the other instance only
 *   runs the self accounts assigned to it.
 * - Volumes are NOT shared: each service has its own /data. A DB
 *   flag alone therefore CANNOT coordinate the pair — each side
 *   would read its own diverging copy. So the webhook-active
 *   instance is authoritative for the split config + assignment
 *   table, and the other instance's supervisor polls it over HTTPS
 *   (miniapp/api.php action=server_sync, HMAC-signed with a key
 *   derived from the bot token both instances already hold),
 *   caches the assignment in its local DB, and runs ONLY its
 *   assigned accounts. The partition is disjoint by construction,
 *   so no account runs on both — as long as both sides honour the
 *   same epoch. Heartbeats ride the same sync call.
 * - Session/DB safety: an account assigned to a server runs with
 *   the session copy on THAT volume; its per-account data
 *   (settings/recent/enemies) then lives there and diverges from
 *   the stale copy on the other side. There is no replication.
 *   Accounts the peer reports as missing locally (no session DB
 *   there — e.g. created after the transfer) are kept on the
 *   active server instead of being stranded. The main owner's own
 *   self is pinned to the webhook-active server (login/panel/
 *   mini-app coherence); attacker bots stay single-active with
 *   the webhook, and each helper bot is long-polled only by the
 *   instance running its account (Edit 70 integration gate in
 *   selfbot/helper.py, same assignment cache).
 * - Failover: if the peer is unreachable (sync + health probe) for
 *   RM_FAILOVER_AFTER_SEC, the surviving supervisor runs ALL
 *   accounts (see selfbot/main.py). A network partition where both
 *   sides are alive but cannot see each other can therefore
 *   double-run during the partition — the per-volume lease cannot
 *   help across volumes. The long threshold + health probe make
 *   that the rare case; it is stated in the UI, not hidden.
 */

if (!defined('RM_FAILOVER_AFTER_SEC')) {
    define('RM_FAILOVER_AFTER_SEC', 300);
}
if (!defined('RM_HEARTBEAT_FRESH_SEC')) {
    define('RM_HEARTBEAT_FRESH_SEC', 120);
}
// Edit 77: peer is stale for the تنظیمات ریلوی warning after
// 5 minutes without a heartbeat (supervisor syncs ~30s).
if (!defined('RM_PEER_STALE_SEC')) {
    define('RM_PEER_STALE_SEC', 300);
}
// Edit 77: sync protocol/display version both servers must run.
// server_sync.php + miniapp/api.php report it as sync_v; the
// peer's value is probed/stored so the UI can warn when the
// other service never redeployed (the «users still on new»
// confusion after switching back to old).
if (!defined('RM_SYNC_V')) {
    define('RM_SYNC_V', 108);
}

/* Edit 77 — ONE canonical label per server, used by every
 * surface (identity banner, account cards, split list, phase
 * text, switch/rollback): old = original, new = new, and the
 * webhook holder gets the active marker. Never «current»:
 * that word meant old in one row and active in the next. */
function rm_server_label_fa($id)
{
    return $id === 'new' ? 'سرور جدید' : 'سرور اصلی (قبلی)';
}

function rm_server_label_active_fa($id, $activeId)
{
    $label = rm_server_label_fa($id);
    return $id === $activeId ? $label . ' (فعال ✅)' : $label;
}

/* Which server is THIS process, which one holds webhook/mini-app,
 * and where is the peer? $cfg may carry server_id / own_domain /
 * region overrides (tests); otherwise env is read. */
function rm_server_identity($state, $cfg = [])
{
    // Edit 92 FULL ROLLBACK: single old server only.
    $cfg92 = is_array($cfg) ? $cfg : [];
    $own92 = rm_clean_domain($cfg92['own_domain']
        ?? (getenv('RAILWAY_PUBLIC_DOMAIN') ?: ''));
    $region92 = trim((string)($cfg92['region']
        ?? (getenv('RAILWAY_REPLICA_REGION')
            ?: (getenv('RAILWAY_REGION') ?: ''))));
    return [
        'this_server' => 'old',
        'this_label_fa' => rm_server_label_fa('old'),
        'old_label_fa' => rm_server_label_fa('old'),
        'new_label_fa' => rm_server_label_fa('new'),
        'this_label_active_fa' => rm_server_label_active_fa('old', 'old'),
        'peer_label_active_fa' => rm_server_label_active_fa('new', 'old'),
        'this_domain' => $own92,
        'active_server' => 'old',
        'active_label_fa' => rm_server_label_fa('old'),
        'active_label_active_fa' => rm_server_label_active_fa('old', 'old'),
        'is_active_server' => true,
        'peer_server' => 'new',
        'peer_label_fa' => rm_server_label_fa('new'),
        'peer_domain' => '',
        'old_domain' => $own92,
        'new_domain' => '',
        'has_peer' => false,
        'region' => $region92 !== '' ? $region92 : null,
        'runs_fa' => 'وبهوک + مینی‌اپ + اتکر روی این سروره',
        'single_server92' => true,
    ];
    $cfg = rm_cfg($cfg);
    $state = is_array($state) ? $state : [];
    $oldDomain = rm_clean_domain(getenv('TEROR_OLD_DOMAIN') ?: ($state['old_domain'] ?? ''));
    $newDomain = rm_clean_domain(getenv('TEROR_NEW_DOMAIN') ?: ($state['domain'] ?? ''));
    $peerEnvDomain = rm_clean_domain(getenv('TEROR_PEER_DOMAIN') ?: ''); // Edit80
    $own = rm_clean_domain($cfg['own_domain']
        ?? (getenv('RAILWAY_PUBLIC_DOMAIN') ?: ''));
    $id = strtolower(trim((string)($cfg['server_id']
        ?? (getenv('TEROR_SERVER_ID') ?: ''))));
    if ($id !== 'old' && $id !== 'new') {
        if ($own !== '' && $newDomain !== '' && $own === $newDomain
                && $newDomain !== $oldDomain) {
            // Edit 81: stale copy recording old domain as
            // state['domain'] must not make old identify as new.
            $id = 'new';
        } elseif ($own !== '' && $oldDomain !== '' && $own === $oldDomain) {
            $id = 'old';
        } elseif (!empty($cfg['running_on_new'])) {
            $id = 'new';
        } else {
            $id = 'old';   // single-server installs are the original
        }
    }
    $active = (($state['active'] ?? 'old') === 'new') ? 'new' : 'old';
    // Edit 71: state copies diverge on switch/rollback and both
    // sides believed the other was active (پنل dead everywhere).
    // The supervisor probes Telegram getWebhookInfo and caches
    // webhook_active_server; callers pass it as cfg override.
    $wa = $cfg['webhook_active'] ?? null;
    if ($wa === 'old' || $wa === 'new') {
        $active = $wa;
    }
    $peer = $id === 'new' ? 'old' : 'new';
    $region = trim((string)($cfg['region']
        ?? (getenv('RAILWAY_REPLICA_REGION')
            ?: (getenv('RAILWAY_REGION') ?: ''))));
    return [
        'this_server' => $id,
        'this_label_fa' => rm_server_label_fa($id),
        'old_label_fa' => rm_server_label_fa('old'),
        'new_label_fa' => rm_server_label_fa('new'),
        'this_label_active_fa' => rm_server_label_active_fa($id, $active),
        'peer_label_active_fa' => rm_server_label_active_fa($peer, $active),
        'this_domain' => $own !== '' ? $own
            : ($id === 'new' ? $newDomain : $oldDomain),
        'active_server' => $active,
        'active_label_fa' => rm_server_label_fa($active),
        'active_label_active_fa' => rm_server_label_active_fa(
            $active, $active),
        'is_active_server' => $id === $active,
        'peer_server' => $peer,
        'peer_label_fa' => rm_server_label_fa($peer),
        'peer_domain' => $peerEnvDomain !== '' ? $peerEnvDomain : ($peer === 'new' ? $newDomain : $oldDomain),
        'old_domain' => $oldDomain,
        'new_domain' => $newDomain,
        // TEROR_SERVER_ID=new alone proves a peer (the original)
        // exists, even if this volume's state copy predates the
        // domain being recorded (mirror of functions.php).
        'has_peer' => $peerEnvDomain !== '' || $newDomain !== '' || $id === 'new',
        'region' => $region !== '' ? $region : null,
        // What runs where, in one honest line for the UI/مشخصات.
        'runs_fa' => $id === $active
            ? 'وبهوک + مینی‌اپ + اتکر روی این سروره'
            : 'وبهوک/مینی‌اپ/اتکر روی ' . rm_server_label_fa($active)
                . 'ه؛ این سرور فقط سلف‌های واگذارشده رو اجرا می‌کنه',
    ];
}

/* ---- split config + assignment table (authoritative DB) ---- */

function rm_assignment_ddl()
{
    return "CREATE TABLE IF NOT EXISTS server_assignment (\n"
        . "  user_id INTEGER PRIMARY KEY,\n"
        . "  server_id TEXT NOT NULL,\n"
        . "  epoch INTEGER NOT NULL DEFAULT 0,\n"
        . "  updated_at INTEGER NOT NULL DEFAULT 0\n"
        . ")";
}

function rm_state_kv_get($pdo, $key, $default = null)
{
    try {
        $pdo->exec("CREATE TABLE IF NOT EXISTS selfbot_state "
            . "(key TEXT PRIMARY KEY, value TEXT)");
        $st = $pdo->prepare(
            "SELECT value FROM selfbot_state WHERE key = ?");
        $st->execute([$key]);
        $v = $st->fetchColumn();
        return $v === false ? $default : $v;
    } catch (Throwable $e) {
        return $default;
    }
}

function rm_state_kv_set($pdo, $key, $value)
{
    $pdo->exec("CREATE TABLE IF NOT EXISTS selfbot_state "
        . "(key TEXT PRIMARY KEY, value TEXT)");
    $pdo->prepare(
        "INSERT INTO selfbot_state (key, value) VALUES (?, ?) "
        . "ON CONFLICT(key) DO UPDATE SET value = excluded.value")
        ->execute([$key, (string)$value]);
}

/* mode: 'off' (everything on the webhook-active server — the
 * pre-Edit-70 behaviour) | 'split' (ratio_new % of subscriber
 * accounts on the new server, the rest on the old). */
function rm_split_config($pdo)
{
    // Edit 92: split permanently off (single server).
    return ['mode' => 'off', 'explicit' => false,
        'explicit87' => false, 'ratio_new' => 0, 'epoch' => 0,
        'updated_at' => 0, 'single_server92' => true];
    $mode = (string)rm_state_kv_get($pdo, 'split_mode', 'off');
    // Edit 72: only an explicit owner enable counts.
    // Edit 87 SAFE ROLLBACK: pre-87 split_explicit=1 is void;
    // split stays OFF until Ali re-enables after Edit 87
    // (rm_split_config_set sets split_explicit87=1).
    if ((string)rm_state_kv_get($pdo, 'split_explicit', '0') !== '1'
        || (string)rm_state_kv_get($pdo, 'split_explicit87', '0') !== '1') {
        $mode = 'off';
    }
    if ($mode !== 'split') {
        $mode = 'off';
    }
    $ratio = (int)rm_state_kv_get($pdo, 'split_ratio_new', '50');
    $ratio = max(0, min(100, $ratio));
    return [
        'mode' => $mode,
        'explicit' => $mode === 'split',
        'explicit87' => $mode === 'split',
        'ratio_new' => $ratio,
        'epoch' => (int)rm_state_kv_get($pdo, 'split_epoch', '0'),
        'updated_at' => (int)rm_state_kv_get($pdo, 'split_updated_at', '0'),
    ];
}

function rm_split_config_set($pdo, $mode, $ratioNew, $now = null)
{
    $mode = 'off'; // Edit 92: split cannot be enabled.
    $ratioNew = 0;
    $cur = rm_split_config($pdo);
    $epoch = $cur['epoch'] + 1;
    rm_state_kv_set($pdo, 'split_mode', $mode);
    rm_state_kv_set($pdo, 'split_explicit',
        $mode === 'split' ? '1' : '0');
    // Edit 87: this explicit set IS the post-87 re-enable.
    rm_state_kv_set($pdo, 'split_explicit87',
        $mode === 'split' ? '1' : '0');
    rm_state_kv_set($pdo, 'split_ratio_new', (string)$ratioNew);
    rm_state_kv_set($pdo, 'split_epoch', (string)$epoch);
    rm_state_kv_set($pdo, 'split_updated_at',
        (string)($now === null ? time() : (int)$now));
    return ['mode' => $mode, 'ratio_new' => $ratioNew,
            'epoch' => $epoch,
            'updated_at' => $now === null ? time() : (int)$now];
}

/* Deterministic, stable partition. Accounts are ranked by a hash
 * of their id, so raising the ratio only moves MORE accounts to
 * the new server (never reshuffles who is already there), and both
 * sides compute the identical map from the same inputs.
 * $peerKnownUids: when the peer has reported which accounts it
 * actually holds a session for, an account that would land on a
 * server without its session stays on the active server instead
 * (reported in 'stranded'). The owner is pinned to $activeId. */
/* Edit 74: adopt a peer split config when strictly newer
 * (updated_at, then epoch) so تنظیمات ریلوی works from either
 * server. Returns true when adopted. */
function rm_split_config_adopt($pdo, $remote)
{
    if (!is_array($remote)) {
        return false;
    }
    $cur = rm_split_config($pdo);
    $rAt = (int)($remote['updated_at'] ?? 0);
    $rEpoch = (int)($remote['epoch'] ?? 0);
    if ($rAt < $cur['updated_at']
        || ($rAt === $cur['updated_at']
            && $rEpoch <= $cur['epoch'])) {
        return false;
    }
    // Edit 87: stale pre-87 config (no explicit87) adopts OFF.
    $mode = (($remote['mode'] ?? '') === 'split'
        && !empty($remote['explicit'])
        && !empty($remote['explicit87'])) ? 'split' : 'off';
    rm_state_kv_set($pdo, 'split_mode', $mode);
    rm_state_kv_set($pdo, 'split_explicit',
        $mode === 'split' ? '1' : '0');
    rm_state_kv_set($pdo, 'split_explicit87',
        $mode === 'split' ? '1' : '0');
    rm_state_kv_set($pdo, 'split_ratio_new',
        (string)max(0, min(100, (int)($remote['ratio_new'] ?? 50))));
    rm_state_kv_set($pdo, 'split_epoch', (string)$rEpoch);
    rm_state_kv_set($pdo, 'split_updated_at', (string)$rAt);
    return true;
}

function rm_compute_assignment($uids, $mode, $ratioNew, $activeId,
                               $ownerId = 0, $knownOn = null)
{
    $uids = array_values(array_unique(array_map('intval', (array)$uids)));
    $map = [];
    $stranded = [];
    foreach ($uids as $uid92) $map[$uid92] = 'old'; // Edit 92
    return ['map' => $map, 'stranded' => $stranded];
    if ($mode !== 'split') {
        foreach ($uids as $uid) {
            // Edit 81: align with Python compute_assignment —
            // split OFF = ALL on old (peer standby). PHP used
            // activeId here, so the two sides disagreed on
            // desired and double-ran / stood down wrongly.
            $map[$uid] = 'old';
        }
        return ['map' => $map, 'stranded' => $stranded];
    }
    $subs = [];
    foreach ($uids as $uid) {
        if ($ownerId && $uid === (int)$ownerId) {
            $map[$uid] = 'old'; // Edit 75 owner home
        } else {
            $subs[] = $uid;
        }
    }
    usort($subs, function ($a, $b) {
        $ha = hash('sha256', 'teror-split:' . $a);
        $hb = hash('sha256', 'teror-split:' . $b);
        return strcmp($ha, $hb);
    });
    $k = (int)round(count($subs) * max(0, min(100, (int)$ratioNew)) / 100);
    foreach ($subs as $i => $uid) {
        $target = $i < $k ? 'new' : 'old';
        if (is_array($knownOn) && isset($knownOn[$target])
            && is_array($knownOn[$target])
            && !in_array($uid, $knownOn[$target], true)) {
            // No session copy on the target volume: running it
            // there is impossible, stranding it is worse. The
            // active server keeps it until a DB sync lands it.
            $stranded[] = $uid;
            $target = $activeId;
        }
        $map[$uid] = $target;
    }
    ksort($map);
    return ['map' => $map, 'stranded' => $stranded];
}

function rm_assignment_save($pdo, $map, $epoch, $now = null)
{
    $now = $now === null ? time() : (int)$now;
    $pdo->exec(rm_assignment_ddl());
    $pdo->beginTransaction();
    try {
        $pdo->exec("DELETE FROM server_assignment");
        $st = $pdo->prepare(
            "INSERT INTO server_assignment "
            . "(user_id, server_id, epoch, updated_at) VALUES (?, ?, ?, ?)");
        foreach ((array)$map as $uid => $server) {
            $st->execute([(int)$uid,
                $server === 'new' ? 'new' : 'old', (int)$epoch, $now]);
        }
        $pdo->commit();
    } catch (Throwable $e) {
        if ($pdo->inTransaction()) {
            $pdo->rollBack();
        }
        throw $e;
    }
}

function rm_assignment_load($pdo)
{
    try {
        $pdo->exec(rm_assignment_ddl());
        $rows = $pdo->query(
            "SELECT user_id, server_id, epoch FROM server_assignment")
            ->fetchAll(PDO::FETCH_ASSOC);
    } catch (Throwable $e) {
        return ['map' => [], 'epoch' => 0];
    }
    $map = [];
    $epoch = 0;
    foreach ($rows as $r) {
        $map[(int)$r['user_id']] = $r['server_id'] === 'new' ? 'new' : 'old';
        $epoch = max($epoch, (int)$r['epoch']);
    }
    ksort($map);
    return ['map' => $map, 'epoch' => $epoch];
}

/* ---- heartbeats (each supervisor reports itself) ---- */

function rm_heartbeat_write($pdo, $serverId, $payload, $now = null)
{
    $payload = is_array($payload) ? $payload : [];
    $payload['server_id'] = $serverId === 'new' ? 'new' : 'old';
    $payload['at'] = $now === null ? time() : (int)$now;
    rm_state_kv_set($pdo, 'server_hb_' . $payload['server_id'],
        json_encode($payload, JSON_UNESCAPED_UNICODE));
    return $payload;
}

function rm_heartbeat_read($pdo, $serverId, $now = null)
{
    $raw = rm_state_kv_get($pdo,
        'server_hb_' . ($serverId === 'new' ? 'new' : 'old'), '');
    $hb = json_decode((string)$raw, true);
    if (!is_array($hb) || empty($hb['at'])) {
        return null;
    }
    $now = $now === null ? time() : (int)$now;
    $hb['age_sec'] = max(0, $now - (int)$hb['at']);
    $hb['online'] = $hb['age_sec'] <= RM_HEARTBEAT_FRESH_SEC;
    return $hb;
}

/* ---- cross-instance sync auth ----
 * Both instances hold the same BOT_TOKEN env var (copied during
 * provisioning). The sync signature is HMAC over a timestamp with
 * a key derived from it — the token itself never travels. */
function rm_sync_signature($botToken, $ts)
{
    $key = hash('sha256', 'teror-server-sync-key:' . (string)$botToken, true);
    return hash_hmac('sha256', 'teror-server-sync:' . (int)$ts, $key);
}

function rm_sync_verify($botToken, $ts, $sig, $now = null)
{
    if ((string)$botToken === '' || (string)$sig === '') {
        return false;
    }
    $now = $now === null ? time() : (int)$now;
    if (abs($now - (int)$ts) > 300) {
        return false;
    }
    return hash_equals(rm_sync_signature($botToken, (int)$ts),
        strtolower(trim((string)$sig)));
}

/* ---- Edit 77: peer health (sync_v + heartbeat staleness) ----
 * The peer's sync_v reaches this volume three ways, newest
 * first: its heartbeat (when its supervisor sends sync_v), a
 * kv record written by server_sync.php/api.php when the peer
 * syncs in, and a direct GET probe of the peer's
 * /server_sync.php health route (rm_peer_sync_probe, called
 * only from the main-owner railway payload, throttled).
 * Unknown (null) is NOT old: only a known value < RM_SYNC_V
 * warns about the version; a missing/stale heartbeat warns
 * on its own. */
function rm_peer_sync_record($pdo, $serverId, $syncV, $now = null)
{
    $sid = $serverId === 'new' ? 'new' : 'old';
    $now = $now === null ? time() : (int)$now;
    try {
        rm_state_kv_set($pdo, 'peer_sync_v_' . $sid, (string)(int)$syncV);
        rm_state_kv_set($pdo, 'peer_sync_v_at_' . $sid, (string)$now);
    } catch (Throwable $e) {
    }
}

function rm_peer_health($pdo, $identity, $heartbeats, $now = null)
{
    $now = $now === null ? time() : (int)$now;
    $peer = ($identity['peer_server'] ?? 'new') === 'new' ? 'new' : 'old';
    $peerLabel = rm_server_label_fa($peer);
    $hb = is_array($heartbeats[$peer] ?? null) ? $heartbeats[$peer] : null;
    $age = $hb ? max(0, $now - (int)($hb['at'] ?? $now)) : null;
    $stale = !empty($identity['has_peer'])
        && ($age === null || $age > RM_PEER_STALE_SEC);
    $syncV = null;
    if ($hb && isset($hb['sync_v']) && is_numeric($hb['sync_v'])) {
        $syncV = (int)$hb['sync_v'];
    } else {
        $stored = rm_state_kv_get($pdo, 'peer_sync_v_' . $peer, null);
        if ($stored !== null && $stored !== '' && is_numeric($stored)) {
            $syncV = (int)$stored;
        }
    }
    $syncOld = !empty($identity['has_peer'])
        && $syncV !== null && $syncV < RM_SYNC_V;
    $warning = null;
    $authErr = null;
    try {
        $rawAuth = rm_state_kv_get($pdo, 'sync_auth_error', '');
        $authErr = $rawAuth ? json_decode($rawAuth, true) : null;
    } catch (Throwable $e) {
    }
    if (!empty($identity['has_peer']) && is_array($authErr)
        && ($now - (int)($authErr['at'] ?? 0)) < 3600) {
        $warning = '⛔ همگام‌سازی دو سرور رد شد: BOT_TOKEN دو سرور '
            . 'یکی نیست (اثر انگشت این سرور '
            . ($authErr['mine_fp'] ?? '?') . '، سرور مقابل '
            . ($authErr['peer_fp'] ?? '?') . '). تا توکن هر دو '
            . 'سرویس Railway دقیقاً یکی نشه، هیچ سلفی روی سرور '
            . 'مقابل بالا نمیاد. Variables هر دو سرویس رو چک کن.';
    } elseif (!empty($identity['has_peer']) && ($syncOld || $stale)) {
        $reasons = [];
        if ($syncOld) {
            $reasons[] = 'نسخه‌ی همگام‌سازیش قدیمیه (sync_v='
                . $syncV . '، باید ' . RM_SYNC_V . ' باشه)';
        }
        if ($stale) {
            $reasons[] = $age === null
                ? 'تا حالا هیچ ضربانی ازش ثبت نشده'
                : 'آخرین ضربانش ' . (int)round($age / 60)
                    . ' دقیقه پیش بوده (بیشتر از ۵ دقیقه)';
        }
        // Exact fix, in Persian, naming the peer service: the
        // usual cause is the new Railway service never
        // redeploying from the latest GitHub commit.
        $warning = '⚠️ ' . $peerLabel . ' (سرور مقابل) به‌روز/زنده نیست: '
            . implode(' و ', $reasons) . '. تا درست نشه، نمایش '
            . 'واگذاری اکانت‌ها و تقسیم بار ممکنه با واقعیت یکی نباشه.'
            . "\nدرستش کن: توی داشبورد Railway سرویسِ " . $peerLabel
            . ' رو باز کن ← Settings ← Source: مطمئن شو Auto Deploy '
            . 'روشنه و سرویس به آخرین کامیت گیت‌هاب وصله؛ بعد برو '
            . 'Deployments ← آخرین دیپلوی ← Redeploy رو بزن تا سرویس '
            . $peerLabel . ' از آخرین کامیت گیت‌هاب دوباره دیپلوی بشه. '
            . '۱ تا ۲ دقیقه صبر کن، برگرد اینجا و «بررسی وضعیت» رو بزن؛ '
            . 'ضربان و sync_v=' . RM_SYNC_V . ' باید برگرده.';
    }
    return [
        'peer_server' => $peer,
        'peer_label_fa' => $peerLabel,
        'has_peer' => !empty($identity['has_peer']),
        'sync_v' => $syncV,
        'sync_v_expected' => RM_SYNC_V,
        'sync_old' => $syncOld,
        'heartbeat_age_sec' => $age,
        'heartbeat_stale' => $stale,
        'stale_after_sec' => RM_PEER_STALE_SEC,
        'warning_fa' => $warning,
    ];
}

/* Probe the peer's /server_sync.php health route for its
 * sync_v and store it. Throttled to once a minute per peer so
 * the status poll never hammers it; a network failure stores
 * nothing (unknown stays unknown, never a fake «old»). A peer
 * answering without sync_v IS old code: stored as 0.
 * $cfg['http'] is injectable for tests. Never throws. */
function rm_peer_sync_probe($pdo, $identity, $cfg = [], $now = null)
{
    $cfg = rm_cfg($cfg);
    $now = $now === null ? rm_now($cfg) : (int)$now;
    if (empty($identity['has_peer'])
        || empty($identity['peer_domain'])) {
        return null;
    }
    $peer = $identity['peer_server'] === 'new' ? 'new' : 'old';
    $lastAt = (int)rm_state_kv_get($pdo, 'peer_sync_probe_at_' . $peer, '0');
    $stored = rm_state_kv_get($pdo, 'peer_sync_v_' . $peer, null);
    if ($stored !== null && $now - $lastAt < 60) {
        return is_numeric($stored) ? (int)$stored : null;
    }
    try {
        rm_state_kv_set($pdo, 'peer_sync_probe_at_' . $peer, (string)$now);
        $probeCfg = $cfg;
        $probeCfg['http_timeout_sec'] = 3;
        $r = rm_http($probeCfg, 'GET',
            'https://' . $identity['peer_domain'] . '/server_sync.php',
            ['User-Agent: teror-server-sync'], null);
        if (($r['status'] ?? 0) === 0) {
            return null;
        }
        $data = json_decode((string)($r['body'] ?? ''), true);
        $syncV = (is_array($data) && isset($data['sync_v'])
            && is_numeric($data['sync_v'])) ? (int)$data['sync_v'] : 0;
        rm_peer_sync_record($pdo, $peer, $syncV, $now);
        return $syncV;
    } catch (Throwable $e) {
        return null;
    }
}

/* Everything the تنظیمات ریلوی page + مشخصات need about the pair.
 * $accounts: [['user_id'=>, 'first_name'=>, 'username'=>], ...]
 * live subscriber rows (caller reads selfbot_accounts). */
function rm_split_view($pdo, $state, $cfg, $accounts, $ownerId = 0)
{
    $cfg = rm_cfg($cfg);
    $identity = rm_server_identity($state, $cfg);
    $split = rm_split_config($pdo);
    $now = rm_now($cfg);
    $hb = [
        'old' => rm_heartbeat_read($pdo, 'old', $now),
        'new' => rm_heartbeat_read($pdo, 'new', $now),
    ];
    // Accounts each side is known to hold a session for (from its
    // heartbeat). Unknown (no heartbeat yet) = assume present, the
    // transfer imported the DB; a later heartbeat corrects it.
    $knownOn = [];
    foreach (['old', 'new'] as $sid) {
        if (is_array($hb[$sid]) && isset($hb[$sid]['known_uids'])
            && is_array($hb[$sid]['known_uids'])) {
            $knownOn[$sid] = array_map('intval', $hb[$sid]['known_uids']);
        }
    }
    $uids = [];
    $names = [];
    foreach ((array)$accounts as $a) {
        $uid = (int)($a['user_id'] ?? 0);
        if ($uid) {
            $uids[] = $uid;
            $names[$uid] = trim((string)($a['first_name'] ?? ''))
                . (!empty($a['username']) ? ' @' . $a['username'] : '');
        }
    }
    // Edit 77 — DESIRED vs EFFECTIVE, labelled. $computed is
    // only the desired partition; showing it as where users
    // ARE was the bug (switch back to old, list still said
    // new). Effective truth, strongest first:
    //   1. fresh heartbeat connected_uids (proved connected)
    //   2. fresh heartbeat running_uids
    //   3. handover record (trial = still on source until the
    //      target proves connected; failback = back on source)
    //   4. local effective cache (server_assignment, written
    //      by the supervisor's handover machine) — split mode
    //      only; with split off a contradicting cache is a
    //      stale pre-switch leftover, desired (active) wins
    //   5. desired, marked assumed (no fresh proof either way)
    // Owner home is old unless connected proof says otherwise
    // (confirmed failover).
    $computed = rm_compute_assignment($uids, $split['mode'],
        $split['ratio_new'], $identity['active_server'], $ownerId,
        $knownOn ?: null);
    $effectiveCache = rm_assignment_load($pdo)['map'];
    $handover = json_decode((string)rm_state_kv_get(
        $pdo, 'split_handover_json', '{}'), true);
    if (!is_array($handover)) {
        $handover = [];
    }
    $proof = ['connected' => ['old' => [], 'new' => []],
              'running' => ['old' => [], 'new' => []]];
    foreach (['old', 'new'] as $sid) {
        if (!is_array($hb[$sid])
            || ($hb[$sid]['age_sec'] ?? PHP_INT_MAX)
                > RM_HEARTBEAT_FRESH_SEC) {
            continue;   // stale heartbeat proves nothing now
        }
        foreach (['connected_uids' => 'connected',
                  'running_uids' => 'running'] as $key => $kind) {
            if (isset($hb[$sid][$key]) && is_array($hb[$sid][$key])) {
                $proof[$kind][$sid] = array_map(
                    'intval', $hb[$sid][$key]);
            }
        }
    }
    $counts = ['old' => 0, 'new' => 0, 'unknown' => 0, 'both' => 0];
    $desiredCounts = ['old' => 0, 'new' => 0];
    $pendingCount = 0;
    $list = [];
    foreach ($computed['map'] as $uid => $desired) {
        $desiredCounts[$desired]++;
        $isOwner = $ownerId && $uid === (int)$ownerId;
        $rec = is_array($handover[$uid] ?? $handover[(string)$uid] ?? null)
            ? ($handover[$uid] ?? $handover[(string)$uid]) : [];
        $eff = null;
        $source = 'assumed';
        $statusFa = 'بر اساس تنظیم فعلی؛ ضربان تازه‌ای برای اثبات نیست';
        $both = false;
        foreach (['connected', 'running'] as $kind) {
            $on = [];
            foreach (['old', 'new'] as $sid) {
                if (in_array($uid, $proof[$kind][$sid], true)) {
                    $on[] = $sid;
                }
            }
            if (count($on) === 1) {
                $eff = $on[0];
                $source = $kind;
                $statusFa = $kind === 'connected'
                    ? 'متصل و در حال اجرا ✅'
                    : 'در حال اجرا (اتصالش هنوز ثابت نشده)';
                break;
            }
            if (count($on) === 2) {
                $both = true;
                $source = $kind . '_both';
                $statusFa = '⚠️ روی هر دو سرور '
                    . ($kind === 'connected' ? 'متصله' : 'در حال اجراست');
                break;
            }
        }
        if ($eff === null && !$both) {
            if ($isOwner) {
                $eff = 'old';
                $source = 'owner_home';
                $statusFa = 'سلف خودت — خونه‌اش سرور اصلی (قبلی)ه';
            } elseif (($rec['status'] ?? '') === 'trial'
                && in_array($rec['from'] ?? '', ['old', 'new'], true)) {
                $eff = $rec['from'];
                $source = 'handover_trial';
                $statusFa = 'در حال انتقال به '
                    . rm_server_label_fa($desired)
                    . ' — هنوز اونجا متصل نشده';
            } elseif (($rec['status'] ?? '') === 'failback'
                && in_array($rec['to'] ?? '', ['old', 'new'], true)) {
                $eff = $rec['to'];
                $source = 'handover_failback';
                $statusFa = 'انتقال ناموفق بود؛ برگشته روی '
                    . rm_server_label_fa($eff);
            } elseif ($split['mode'] === 'split'
                && isset($effectiveCache[$uid])) {
                $eff = $effectiveCache[$uid];
                $source = 'effective_cache';
                $statusFa = 'آخرین واگذاری مؤثر ثبت‌شده';
            } else {
                $eff = $desired;
            }
        }
        $pending = $both || ($eff !== null && $eff !== $desired);
        if ($pending) {
            $pendingCount++;
        }
        if ($both) {
            $counts['both']++;
        } elseif ($eff === null) {
            $counts['unknown']++;
        } else {
            $counts[$eff]++;
        }
        $list[] = [
            'user_id' => $uid,
            'name' => trim($names[$uid] ?? ''),
            // Compat: server_id is the EFFECTIVE server now.
            'server_id' => $eff,
            'server_label_fa' => $eff === null ? 'نامشخص'
                : rm_server_label_fa($eff),
            'desired_server_id' => $desired,
            'desired_label_fa' => rm_server_label_fa($desired),
            'effective_server_id' => $eff,
            'effective_label_fa' => $eff === null ? 'نامشخص'
                : rm_server_label_fa($eff),
            'effective_source' => $source,
            'effective_status_fa' => $statusFa,
            'pending' => $pending,
            'both' => $both,
            'pinned_owner' => $isOwner,
            'stranded' => in_array($uid, $computed['stranded'], true),
        ];
    }
    $peerHealth = rm_peer_health($pdo, $identity, $hb, $now);
    $warnings = [];
    if ($split['mode'] === 'split') {
        $warnings[] = 'سشن، هلپر و اطلاعات هر اکانت هر ۳۰ ثانیه رمزنگاری‌شده بین دو سرور همگام می‌شه؛ اکانتی که می‌ره روی سرور جدید واقعاً اونجا کار می‌کنه. نسبت رو ثابت نگه دار، هی جابه‌جاش نکن.';
        $warnings[] = 'وبهوک، مینی‌اپ و اتکرها همیشه فقط روی سرور فعالن؛ تقسیم بار فقط سلف‌هاست. سلف خودت همیشه روی سرور اصلی (قبلی) می‌مونه و با تقسیم جابه‌جا نمی‌شه؛ هر اکانتی هم که روی سرور مقصد وصل نشه خودکار برمی‌گرده سرور قبلی.';
        if (!empty($computed['stranded'])) {
            $warnings[] = count($computed['stranded'])
                . ' اکانت هنوز روی سرور مقصد سشن نداره؛ با اولین همگام‌سازی موفق (حدود ۳۰ ثانیه بعد از دیپلوی هر دو سرور) سشنش می‌رسه و اونجا اجرا می‌شه.';
        }
    }
    if ($pendingCount > 0) {
        $warnings[] = $pendingCount . ' اکانت هنوز به مقصد تنظیم‌شده نرسیده؛ '
            . 'توی لیست، «الان واقعاً روی» وضعیت واقعی و «مقصد» '
            . 'تنظیم تقسیم باره — این دو تا رو قاطی نکن.';
    }
    return [
        'identity' => $identity,
        'mode' => $split['mode'],
        'explicit87' => !empty($split['explicit87']),
        'ratio_new' => $split['ratio_new'],
        'epoch' => $split['epoch'],
        'updated_at' => $split['updated_at'],
        // counts = EFFECTIVE (where accounts really are);
        // desired_counts = the configured partition.
        'counts' => $counts,
        'desired_counts' => $desiredCounts,
        'pending_count' => $pendingCount,
        'total' => count($list),
        'assignment' => $list,
        'stranded' => $computed['stranded'],
        'heartbeats' => $hb,
        'peer_health' => $peerHealth,
        'sync_v' => RM_SYNC_V,
        'failover_after_sec' => RM_FAILOVER_AFTER_SEC,
        'warnings_fa' => $warnings,
        'region_note_fa' => 'اگه پنل روی سرور جدید کنده، اول ریجن رو توی داشبورد ریلوی چک کن: سرور اصلی (قبلی) اروپا (آمستردام) بود؛ ریجن دورتر (مثلاً آمریکا) یعنی پینگ بیشتر تا تلگرام و کندی پنل. ریجن سرویس جدید رو مثل قبلی کن. چند دقیقه‌ی اول بعد از هر دیپلوی هم کش‌ها سردن و پنل کندتره — وارم‌آپ خودکار انجام می‌شه.',
    ];
}

/* Persist the authoritative assignment for the computed view so
 * the local supervisor (and the sync endpoint) read one table.
 * Called when the owner changes the split and on each sync, so new
 * accounts join the partition without owner action. */
function rm_split_refresh_assignment($pdo, $state, $cfg, $accounts,
                                     $ownerId = 0)
{
    $view = rm_split_view($pdo, $state, $cfg, $accounts, $ownerId);
    $map = [];
    foreach ($view['assignment'] as $row) {
        // Edit 77: row server_id is EFFECTIVE (display truth);
        // the sync map stays the DESIRED partition.
        $map[$row['user_id']] = $row['desired_server_id'];
    }
    // Edit 75: this map is DESIRED only. Persisting it as the
    // effective assignment was the root cause of all selves
    // dying on split enable (source stopped accounts before
    // target proved connected). Python supervisor owns the
    // effective cache + trial/failback state machine.
    $view['map'] = $map;
    return $view;
}

/* Warm the peer/active instance after a switch or on demand:
 * a few health-path hits so PHP opcache + the mini-app shell are
 * hot before Ali opens it (cold first-hit was part of «پنل روی
 * سرور جدید کنده»). Best-effort, bounded, never throws. */
function rm_warmup($domain, $cfg = [], $hits = 3)
{
    $cfg = rm_cfg($cfg);
    $domain = rm_clean_domain($domain);
    if ($domain === '') {
        return ['ok' => false, 'hits' => 0];
    }
    $ok = 0;
    for ($i = 0; $i < max(1, min(5, (int)$hits)); $i++) {
        try {
            $r = rm_http($cfg, 'GET',
                'https://' . $domain . $cfg['health_path'], [], null);
            if (($r['status'] ?? 0) === 200) {
                $ok++;
            }
        } catch (Throwable $e) {
            break;
        }
    }
    return ['ok' => $ok > 0, 'hits' => $ok, 'domain' => $domain];
}

/* ------------------------------------------------------------------ */
/* Edit 73 — server_sync v2: body-bound auth, encrypted account       */
/* bundle replication between the two Railway volumes                 */
/* ------------------------------------------------------------------ */
/*
 * Why: Edit 70 sync rode miniapp/api.php (heavy: functions.php +
 * initData machinery) and carried no account data, so an account
 * created/changed on one volume did not exist on the other
 * (stranded accounts, پنل dead after switch). Edit 73 adds a
 * dedicated lightweight endpoint (server_sync.php, repo root) and
 * replicates per-account "bundles" both ways on every sync, so
 * either server can run any account (split or failover) with its
 * session/settings. Volumes are still not shared; this HTTPS sync
 * is the replication channel. Last-writer-wins per account.
 *
 * ---- Auth (request signature) ----
 * Key (unchanged from Edit 70):
 *   key = SHA256('teror-server-sync-key:' + BOT_TOKEN)   [raw bytes]
 * v2 message binds the encrypted bundle payload:
 *   sig = HMAC_SHA256(key, 'teror-server-sync:' + ts + ':'
 *                     + SHA256_HEX(bundles_enc.ct string))
 *   - ts is decimal unix seconds; bundles_enc.ct is the base64
 *     ciphertext STRING exactly as it appears in the JSON body
 *     ('' when no bundles_enc is sent).
 * v1 (legacy, accepted during transition only):
 *   sig = HMAC_SHA256(key, 'teror-server-sync:' + ts)
 * Timestamp window: |now - ts| <= 300s. Compare with hash_equals.
 * The bot token / sig / body are never logged.
 *
 * ---- Bundle payload encryption (encrypt-then-MAC, HMAC-CTR) ----
 * Python stdlib has no AES-GCM, so both sides implement this with
 * hashlib/hmac (Python) and hash/hash_hmac (PHP) only:
 *   enc_key = SHA256('teror-sync-enc:' + BOT_TOKEN)      [raw]
 *   mac_key = SHA256('teror-sync-mac:' + BOT_TOKEN)      [raw]
 *   nonce   = 16 random bytes (fresh per envelope)
 *   keystream block i (i = 0,1,2,...) =
 *             HMAC_SHA256(enc_key, nonce || uint32be(i))
 *   ct      = plaintext XOR keystream[0:len(plaintext)]
 *   tag     = HMAC_SHA256(mac_key, 'teror-sync-v2' || nonce || ct)
 *   envelope = {v:2, nonce:b64(nonce), tag:b64(tag), ct:b64(ct)}
 * Base64 is standard alphabet WITH padding. Verify tag with a
 * constant-time compare BEFORE decrypting; any mismatch, bad
 * base64, wrong lengths or v != 2 => reject (null), never partial
 * plaintext. Plaintext is UTF-8 JSON: a list of account bundles
 * (request field bundles_enc, response field bundles_enc).
 *
 * ---- Account bundle JSON ----
 * {uid:int, exported_at:int, changed_at:int, fingerprint:hex64,
 *  main:{<table>:{sql:string|null, rows:[{col:value,...}]}},
 *  user:{<table>:{sql:string|null, rows:[...]}}}
 * - main tables come from the main DB (attack.db), user tables
 *   from selfbot_<uid>.db next to it; the main owner's user
 *   tables live in the main DB itself.
 * - sql is the CREATE TABLE text from sqlite_master so the peer
 *   can create a missing table; apply only executes it when the
 *   table is allowlisted, missing locally, and the sql is a
 *   single CREATE TABLE for exactly that table.
 * - fingerprint = SHA256_HEX of canonical JSON of
 *   {main:{table:rows}, user:{table:rows}} (sql excluded):
 *   object keys sorted, rows sorted by their canonical JSON
 *   string, separators ',' and ':', UTF-8 unescaped
 *   (Python: json.dumps(..., sort_keys=True,
 *    separators=(',',':'), ensure_ascii=False)).
 * - changed_at is when this exact fingerprint was first seen on
 *   the exporting side (sync_meta table in the main DB); it is
 *   the last-writer-wins clock. exported_at is just export time.
 * - Apply: INSERT OR REPLACE per row, column intersection with
 *   the local schema, allowlisted tables only, uid-scoped rows
 *   forced to the bundle uid. Skip when the local copy is newer
 *   (changed_at) unless forced by the webhook-active server.
 *   Deletions do NOT propagate (upsert only) — a removed
 *   enemy/manager row can reappear from the peer; stated, not
 *   hidden.
 * - Never replicated: queues/leases/poll offsets/seen/recent
 *   (helper_actions, self_lease, helper_poll_offsets,
 *   helper_seen_updates, selfbot_recent), the heartbeat table
 *   selfbot_status (stale beats would lie to the mini-app), and
 *   volatile/secret selfbot_state keys (split_*, server_hb_*,
 *   webhook_active*, railway_api_key, ai_api_key, *_token, ...).
 *   Sessions (self_accounts/self_login session_string) and the
 *   helper bot token (self_helper) DO replicate — that is the
 *   point — but only inside the encrypted envelope.
 */

if (!defined('RM_SYNC_WINDOW_SEC')) {
    define('RM_SYNC_WINDOW_SEC', 300);
}
if (!defined('RM_BUNDLE_MAX_BYTES')) {
    define('RM_BUNDLE_MAX_BYTES', 4 * 1024 * 1024);
}

/* v2 signature: binds ts + the bundles_enc.ct string. */
function rm_sync_signature_v2($botToken, $ts, $ctB64)
{
    $key = hash('sha256', 'teror-server-sync-key:' . (string)$botToken, true);
    $msg = 'teror-server-sync:' . (int)$ts . ':'
        . hash('sha256', (string)$ctB64);
    return hash_hmac('sha256', $msg, $key);
}

/* Returns 'v2', 'v1' (legacy accepted) or false. */
function rm_sync_verify_v2($botToken, $ts, $sig, $ctB64, $now = null)
{
    if ((string)$botToken === '' || (string)$sig === '') {
        return false;
    }
    $now = $now === null ? time() : (int)$now;
    if (abs($now - (int)$ts) > RM_SYNC_WINDOW_SEC) {
        return false;
    }
    $sig = strtolower(trim((string)$sig));
    if (hash_equals(rm_sync_signature_v2($botToken, (int)$ts, $ctB64), $sig)) {
        return 'v2';
    }
    if (hash_equals(rm_sync_signature($botToken, (int)$ts), $sig)) {
        return 'v1';
    }
    return false;
}

function rm_sync_keystream($encKey, $nonce, $len)
{
    $out = '';
    for ($i = 0; strlen($out) < $len; $i++) {
        $out .= hash_hmac('sha256', $nonce . pack('N', $i), $encKey, true);
    }
    return substr($out, 0, $len);
}

/* Encrypt a string into the {v,nonce,tag,ct} envelope (see spec
 * above). $nonce is injectable for tests only. */
function rm_sync_encrypt($botToken, $plaintext, $nonce = null)
{
    $plaintext = (string)$plaintext;
    $nonce = $nonce === null ? random_bytes(16) : (string)$nonce;
    $encKey = hash('sha256', 'teror-sync-enc:' . (string)$botToken, true);
    $macKey = hash('sha256', 'teror-sync-mac:' . (string)$botToken, true);
    $ct = $plaintext === '' ? ''
        : $plaintext ^ rm_sync_keystream($encKey, $nonce, strlen($plaintext));
    $tag = hash_hmac('sha256', 'teror-sync-v2' . $nonce . $ct, $macKey, true);
    return [
        'v' => 2,
        'nonce' => base64_encode($nonce),
        'tag' => base64_encode($tag),
        'ct' => base64_encode($ct),
    ];
}

/* Decrypt an envelope; null on ANY failure (tag verified with
 * hash_equals before a single byte is decrypted). */
function rm_sync_decrypt($botToken, $envelope)
{
    if (!is_array($envelope) || (int)($envelope['v'] ?? 0) !== 2) {
        return null;
    }
    $nonce = base64_decode((string)($envelope['nonce'] ?? ''), true);
    $tag = base64_decode((string)($envelope['tag'] ?? ''), true);
    $ct = base64_decode((string)($envelope['ct'] ?? ''), true);
    if ($nonce === false || $tag === false || $ct === false
        || strlen($nonce) !== 16 || strlen($tag) !== 32) {
        return null;
    }
    $macKey = hash('sha256', 'teror-sync-mac:' . (string)$botToken, true);
    $expect = hash_hmac('sha256', 'teror-sync-v2' . $nonce . $ct, $macKey, true);
    if (!hash_equals($expect, $tag)) {
        return null;
    }
    if ($ct === '') {
        return '';
    }
    $encKey = hash('sha256', 'teror-sync-enc:' . (string)$botToken, true);
    return $ct ^ rm_sync_keystream($encKey, $nonce, strlen($ct));
}

/* ---- bundle table allowlists ----
 * scope 'uid': rows belong to the bundle uid (WHERE user_id = uid
 *   on export, user_id forced to uid on apply);
 * scope 'login': the single self_login row (id = 1);
 * scope 'all': whole table (per-user DB content / global rows). */
function rm_bundle_main_tables()
{
    return [
        'selfbot_accounts' => ['scope' => 'uid', 'max_rows' => 5],
        'self_helper' => ['scope' => 'uid', 'max_rows' => 5],
    ];
}

function rm_bundle_user_tables()
{
    return [
        'self_accounts' => ['scope' => 'uid', 'max_rows' => 5],
        'self_login' => ['scope' => 'login', 'max_rows' => 5],
        'self_helper' => ['scope' => 'uid', 'max_rows' => 5],
        'selfbot_state' => ['scope' => 'all', 'max_rows' => 1000],
        'helper_panel_state' => ['scope' => 'uid', 'max_rows' => 5],
        'selfbot_enemies' => ['scope' => 'all', 'max_rows' => 5000],
        'selfbot_managers' => ['scope' => 'all', 'max_rows' => 5000],
        'global_feature_switches' => ['scope' => 'all', 'max_rows' => 500],
    ];
}

/* selfbot_state keys that must never replicate: split/heartbeat/
 * webhook bookkeeping (each volume's own truth), secrets, caches
 * and per-message churn. Everything else is account settings. */
function rm_bundle_state_key_allowed($key)
{
    $key = (string)$key;
    if ($key === '') {
        return false;
    }
    foreach (['split_', 'server_hb_', 'webhook_active', 'sync_',
              'panel_result_', 'helper_delivery_file_', 'game_msg_',
              'lease', 'poll_', 'seen_'] as $prefix) {
        if (strpos($key, $prefix) === 0) {
            return false;
        }
    }
    if (strpos($key, 'api_key') !== false
        || substr($key, -6) === '_token') {
        return false;
    }
    return !in_array($key, [
        'railway_api_key', 'ai_api_key', 'panel_pending_token',
        'railway_server_info', 'railway_trial_cache',
        'currency_cache', 'dl_ledger', 'cleanup_scan',
        'inline_outbox', 'panel_instances', 'self_uptime_since',
        'last_ping_at', 'last_ping_ms', 'ping_requested_at',
        'bio_clock_last', 'clock_last_name', 'counter_state',
        'split_failover',
    ], true);
}

function rm_bundle_table_sql($pdo, $table)
{
    try {
        $st = $pdo->prepare(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?");
        $st->execute([$table]);
        $sql = $st->fetchColumn();
        return is_string($sql) && $sql !== '' ? $sql : null;
    } catch (Throwable $e) {
        return null;
    }
}

function rm_bundle_columns($pdo, $table)
{
    try {
        $rows = $pdo->query('PRAGMA table_info("' . $table . '")')
            ->fetchAll(PDO::FETCH_ASSOC);
    } catch (Throwable $e) {
        return [];
    }
    $cols = [];
    foreach ($rows as $r) {
        $cols[] = (string)$r['name'];
    }
    return $cols;
}

function rm_bundle_pk_columns($pdo, $table)
{
    try {
        $rows = $pdo->query('PRAGMA table_info("' . $table . '")')
            ->fetchAll(PDO::FETCH_ASSOC);
    } catch (Throwable $e) {
        return [];
    }
    $pk = [];
    foreach ($rows as $r) {
        if ((int)($r['pk'] ?? 0) > 0) {
            $pk[(int)$r['pk']] = (string)$r['name'];
        }
    }
    ksort($pk);
    return array_values($pk);
}

/* Canonical JSON for fingerprints (see spec above). */
function rm_bundle_canonical_json($value)
{
    if (is_array($value)) {
        $isList = $value === []
            || array_keys($value) === range(0, count($value) - 1);
        if (!$isList) {
            ksort($value, SORT_STRING);
        }
        $parts = [];
        foreach ($value as $k => $v) {
            $parts[] = $isList
                ? rm_bundle_canonical_json($v)
                : json_encode((string)$k,
                      JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES)
                  . ':' . rm_bundle_canonical_json($v);
        }
        return $isList ? '[' . implode(',', $parts) . ']'
                       : '{' . implode(',', $parts) . '}';
    }
    $json = json_encode($value,
        JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES);
    return $json === false ? 'null' : $json;
}

function rm_bundle_fingerprint($main, $user)
{
    $norm = function ($tables) {
        $out = [];
        foreach ((array)$tables as $table => $data) {
            $rows = [];
            foreach ((array)($data['rows'] ?? []) as $row) {
                if (is_array($row)) {
                    ksort($row, SORT_STRING);
                    $rows[] = $row;
                }
            }
            usort($rows, function ($a, $b) {
                return strcmp(rm_bundle_canonical_json($a),
                              rm_bundle_canonical_json($b));
            });
            $out[(string)$table] = $rows;
        }
        ksort($out, SORT_STRING);
        return $out;
    };
    return hash('sha256', rm_bundle_canonical_json([
        'main' => $norm($main),
        'user' => $norm($user),
    ]));
}

/* ---- sync_meta: per-account replication clock (main DB) ---- */

function rm_sync_meta_ddl()
{
    return "CREATE TABLE IF NOT EXISTS sync_meta (\n"
        . "  user_id INTEGER PRIMARY KEY,\n"
        . "  fingerprint TEXT NOT NULL DEFAULT '',\n"
        . "  bundle_fingerprint TEXT NOT NULL DEFAULT '',\n"
        . "  changed_at INTEGER NOT NULL DEFAULT 0,\n"
        . "  exported_at INTEGER NOT NULL DEFAULT 0,\n"
        . "  applied_at INTEGER NOT NULL DEFAULT 0,\n"
        . "  source TEXT NOT NULL DEFAULT ''\n"
        . ")";
}

function rm_sync_meta_get($pdo, $uid)
{
    try {
        $pdo->exec(rm_sync_meta_ddl());
        $st = $pdo->prepare(
            'SELECT * FROM sync_meta WHERE user_id = ?');
        $st->execute([(int)$uid]);
        $row = $st->fetch(PDO::FETCH_ASSOC);
        return is_array($row) ? $row : null;
    } catch (Throwable $e) {
        return null;
    }
}

function rm_sync_meta_set($pdo, $uid, $fields)
{
    $pdo->exec(rm_sync_meta_ddl());
    $cur = rm_sync_meta_get($pdo, $uid) ?: [];
    $row = array_merge([
        'fingerprint' => '', 'bundle_fingerprint' => '',
        'changed_at' => 0, 'exported_at' => 0, 'applied_at' => 0,
        'source' => '',
    ], $cur, (array)$fields);
    $pdo->prepare(
        'INSERT INTO sync_meta (user_id, fingerprint, '
        . 'bundle_fingerprint, changed_at, exported_at, applied_at, '
        . 'source) VALUES (?, ?, ?, ?, ?, ?, ?) '
        . 'ON CONFLICT(user_id) DO UPDATE SET '
        . 'fingerprint = excluded.fingerprint, '
        . 'bundle_fingerprint = excluded.bundle_fingerprint, '
        . 'changed_at = excluded.changed_at, '
        . 'exported_at = excluded.exported_at, '
        . 'applied_at = excluded.applied_at, '
        . 'source = excluded.source')
        ->execute([(int)$uid, (string)$row['fingerprint'],
            (string)$row['bundle_fingerprint'], (int)$row['changed_at'],
            (int)$row['exported_at'], (int)$row['applied_at'],
            (string)$row['source']]);
}

/* Per-user DB path; null for the main owner (main DB is his). */
function rm_user_db_path($dbDir, $uid, $ownerId = 0)
{
    if ($ownerId && (int)$uid === (int)$ownerId) {
        return null;
    }
    return rtrim((string)$dbDir, '/') . '/selfbot_' . (int)$uid . '.db';
}

function rm_bundle_open_db($path, $create)
{
    if (!$create && !is_file($path)) {
        return null;
    }
    $pdo = new PDO('sqlite:' . $path);
    $pdo->setAttribute(PDO::ATTR_ERRMODE, PDO::ERRMODE_EXCEPTION);
    $pdo->setAttribute(PDO::ATTR_DEFAULT_FETCH_MODE, PDO::FETCH_ASSOC);
    $pdo->exec('PRAGMA busy_timeout = 5000');
    return $pdo;
}

function rm_bundle_export_table($pdo, $table, $spec, $uid)
{
    $sql = rm_bundle_table_sql($pdo, $table);
    if ($sql === null) {
        return null;   // table does not exist on this side
    }
    $max = max(1, (int)($spec['max_rows'] ?? 1000));
    if (($spec['scope'] ?? 'all') === 'uid') {
        $st = $pdo->prepare('SELECT * FROM "' . $table
            . '" WHERE user_id = ? LIMIT ' . $max);
        $st->execute([(int)$uid]);
    } elseif (($spec['scope'] ?? '') === 'login') {
        $st = $pdo->query('SELECT * FROM "' . $table
            . '" WHERE id = 1 LIMIT ' . $max);
    } else {
        $st = $pdo->query('SELECT * FROM "' . $table
            . '" LIMIT ' . $max);
    }
    $rows = $st->fetchAll(PDO::FETCH_ASSOC);
    if ($table === 'selfbot_state') {
        $rows = array_values(array_filter($rows, function ($r) {
            return rm_bundle_state_key_allowed($r['key'] ?? '');
        }));
    }
    return ['sql' => $sql, 'rows' => $rows];
}

/* Collect {main, user} table data for one account, no meta writes. */
function rm_bundle_collect($pdo, $uid, $dbDir, $ownerId = 0)
{
    $main = [];
    foreach (rm_bundle_main_tables() as $table => $spec) {
        try {
            $data = rm_bundle_export_table($pdo, $table, $spec, $uid);
        } catch (Throwable $e) {
            $data = null;
        }
        if ($data !== null) {
            $main[$table] = $data;
        }
    }
    $user = [];
    $userPath = rm_user_db_path($dbDir, $uid, $ownerId);
    $userPdo = $pdo;
    if ($userPath !== null) {
        try {
            $userPdo = rm_bundle_open_db($userPath, false);
        } catch (Throwable $e) {
            $userPdo = null;
        }
    }
    if ($userPdo !== null) {
        foreach (rm_bundle_user_tables() as $table => $spec) {
            try {
                $data = rm_bundle_export_table($userPdo, $table, $spec, $uid);
            } catch (Throwable $e) {
                $data = null;
            }
            if ($data !== null) {
                $user[$table] = $data;
            }
        }
    }
    // Edit 76: mirror helper both sections + shared API creds
    // into subscriber self_login (peer readers differ).
    $mh = $main['self_helper']['rows'] ?? [];
    $uh = $user['self_helper']['rows'] ?? [];
    if ($mh && !$uh && isset($main['self_helper'])) {
        $user['self_helper'] = $main['self_helper'];
    } elseif ($uh && !$mh && isset($user['self_helper'])) {
        $main['self_helper'] = $user['self_helper'];
    }
    if ($ownerId && (int)$uid !== (int)$ownerId) {
        try {
            $lr = $pdo->query(
                'SELECT api_id, api_hash FROM self_login WHERE id=1')
                ->fetch(PDO::FETCH_ASSOC);
            if ($lr && ($lr['api_id'] ?? '') && ($lr['api_hash'] ?? '')) {
                if (!isset($user['self_login'])) {
                    $user['self_login'] = [
                        'sql' => 'CREATE TABLE IF NOT EXISTS '
                            . 'self_login (id INTEGER PRIMARY KEY, '
                            . 'api_id TEXT, api_hash TEXT, '
                            . 'session_string TEXT)',
                        'rows' => [['id' => 1]]];
                }
                foreach ($user['self_login']['rows'] as &$r) {
                    if (empty($r['api_id']) || empty($r['api_hash'])) {
                        $r['api_id'] = $lr['api_id'];
                        $r['api_hash'] = $lr['api_hash'];
                    }
                }
                unset($r);
            }
        } catch (Throwable $e) {
        }
    }
    return ['main' => $main, 'user' => $user];
}

function rm_bundle_has_rows($bundle)
{
    foreach (['main', 'user'] as $section) {
        foreach ((array)($bundle[$section] ?? []) as $data) {
            if (!empty($data['rows'])) {
                return true;
            }
        }
    }
    return false;
}

/* Does this bundle carry a usable Telethon session? */
function rm_bundle_has_session($bundle)
{
    foreach (['self_accounts', 'self_login'] as $table) {
        foreach ((array)($bundle['user'][$table]['rows'] ?? []) as $row) {
            if (is_array($row)
                && trim((string)($row['session_string'] ?? '')) !== '') {
                return true;
            }
        }
    }
    return false;
}

/*
 * Export one account bundle. $opts: owner_id, now, touch_meta
 * (default true: a changed fingerprint stamps changed_at=now in
 * sync_meta, an unchanged one keeps its first-seen changed_at).
 * Returns the bundle array, or null for an invalid uid / a bundle
 * over RM_BUNDLE_MAX_BYTES.
 */
function rm_export_account_bundle($pdo, $uid, $dbDir, $opts = [])
{
    $uid = (int)$uid;
    if ($uid <= 0) {
        return null;
    }
    $now = isset($opts['now']) ? (int)$opts['now'] : time();
    $ownerId = (int)($opts['owner_id'] ?? 0);
    $collected = rm_bundle_collect($pdo, $uid, $dbDir, $ownerId);
    $fingerprint = rm_bundle_fingerprint(
        $collected['main'], $collected['user']);
    $meta = rm_sync_meta_get($pdo, $uid);
    if ($meta !== null && ($meta['fingerprint'] ?? '') === $fingerprint) {
        $changedAt = (int)$meta['changed_at'];
    } else {
        $changedAt = $now;
    }
    if (($opts['touch_meta'] ?? true)
        && ($meta === null
            || ($meta['fingerprint'] ?? '') !== $fingerprint)) {
        try {
            rm_sync_meta_set($pdo, $uid, [
                'fingerprint' => $fingerprint,
                'changed_at' => $changedAt,
                'exported_at' => $now,
                'source' => 'local',
            ]);
        } catch (Throwable $e) {
            // Meta is bookkeeping; the bundle still ships.
        }
    }
    $bundle = [
        'uid' => $uid,
        'exported_at' => $now,
        'changed_at' => $changedAt,
        'fingerprint' => $fingerprint,
        'main' => $collected['main'],
        'user' => $collected['user'],
    ];
    $json = json_encode($bundle,
        JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES);
    if ($json === false || strlen($json) > RM_BUNDLE_MAX_BYTES) {
        return null;
    }
    return $bundle;
}

/* Validate bundle-supplied CREATE TABLE sql: single statement,
 * exactly the allowlisted table it claims to create. */
function rm_bundle_sql_ok($sql, $table)
{
    if (!is_string($sql) || trim($sql) === '') {
        return false;
    }
    $sql = trim($sql);
    if (substr($sql, -1) === ';') {
        $sql = rtrim(substr($sql, 0, -1));
    }
    if (strpos($sql, ';') !== false) {
        return false;
    }
    return (bool)preg_match(
        '/^CREATE\s+TABLE\s+(IF\s+NOT\s+EXISTS\s+)?["\'`\[]?'
        . preg_quote($table, '/') . '["\'`\]]?\s*\(/i', $sql);
}

/* Upsert one section's tables into $targetPdo (already in a
 * transaction). Returns [rowsApplied, tablesApplied, rejected]. */
function rm_bundle_apply_section($targetPdo, $sectionData, $allowlist, $uid)
{
    $rowsApplied = 0;
    $tablesApplied = [];
    $rejected = [];
    foreach ((array)$sectionData as $table => $data) {
        $table = (string)$table;
        if (!isset($allowlist[$table]) || !is_array($data)) {
            $rejected[] = $table;
            continue;
        }
        $spec = $allowlist[$table];
        if (rm_bundle_table_sql($targetPdo, $table) === null) {
            if (!rm_bundle_sql_ok($data['sql'] ?? null, $table)) {
                $rejected[] = $table;
                continue;
            }
            $targetPdo->exec(trim((string)$data['sql']));
        }
        $localCols = rm_bundle_columns($targetPdo, $table);
        $pkCols = rm_bundle_pk_columns($targetPdo, $table);
        $maxRows = max(1, (int)($spec['max_rows'] ?? 1000));
        $rows = array_slice((array)($data['rows'] ?? []), 0, $maxRows);
        foreach ($rows as $row) {
            if (!is_array($row)) {
                continue;
            }
            if ($table === 'selfbot_state'
                && !rm_bundle_state_key_allowed($row['key'] ?? '')) {
                continue;
            }
            if (($spec['scope'] ?? 'all') === 'uid'
                && in_array('user_id', $localCols, true)) {
                $row['user_id'] = (int)$uid;
            }
            if (($spec['scope'] ?? '') === 'login'
                && in_array('id', $localCols, true)) {
                $row['id'] = 1;
            }
            if ($table === 'self_login'
                && in_array('login_seq', $localCols, true)) {
                try {
                    $cur83 = $targetPdo->query(
                        'SELECT login_seq FROM self_login WHERE id=1')
                        ->fetchColumn();
                    if ((int)$cur83 > (int)($row['login_seq'] ?? 0)) {
                        continue;
                    }
                } catch (Throwable $e) {
                }
            }
            if ($table === 'helper_panel_state'
                && in_array('panel_photo_file_id', $localCols, true)) {
                // Edit 81: local panel photo runtime state wins
                // over a peer bundle (mid-summon overwrite).
                try {
                    $cur81 = $targetPdo->prepare(
                        'SELECT panel_photo_file_id, '
                        . 'panel_photo_pending FROM '
                        . 'helper_panel_state WHERE user_id = ?');
                    $cur81->execute([(int)$uid]);
                    $curRow81 = $cur81->fetch(PDO::FETCH_ASSOC);
                    if ($curRow81
                        && !empty($curRow81['panel_photo_file_id'])) {
                        $row['panel_photo_file_id'] =
                            $curRow81['panel_photo_file_id'];
                        $row['panel_photo_pending'] =
                            $curRow81['panel_photo_pending'] ?? 0;
                    }
                } catch (Throwable $e) {
                }
            }
            $cols = [];
            $vals = [];
            foreach ($row as $col => $val) {
                if (!in_array((string)$col, $localCols, true)) {
                    continue;   // column intersection only
                }
                if (is_bool($val)) {
                    $val = $val ? 1 : 0;
                }
                if ($val !== null && !is_int($val) && !is_float($val)
                    && !is_string($val)) {
                    continue 2;   // non-scalar value: skip the row
                }
                if (is_string($val) && strlen($val) > 1048576) {
                    continue 2;
                }
                $cols[] = (string)$col;
                $vals[] = $val;
            }
            if ($cols === []
                || ($pkCols !== []
                    && array_intersect($pkCols, $cols) === [])) {
                continue;
            }
            $targetPdo->prepare(
                'INSERT OR REPLACE INTO "' . $table . '" ('
                . implode(',', array_map(function ($c) {
                      return '"' . $c . '"';
                  }, $cols))
                . ') VALUES ('
                . implode(',', array_fill(0, count($cols), '?'))
                . ')')->execute($vals);
            $rowsApplied++;
        }
        $tablesApplied[] = $table;
    }
    return [$rowsApplied, $tablesApplied, $rejected];
}

/*
 * Apply one account bundle (last-writer-wins). $opts: owner_id,
 * now, force (only honoured by the caller when the bundle comes
 * from the webhook-active server), source ('old'|'new'|...).
 * Returns {uid, status: applied|skipped_same|skipped_newer|
 * rejected, rows, tables, rejected_tables, error?}.
 */
function rm_apply_account_bundle($pdo, $bundle, $dbDir, $opts = [])
{
    $now = isset($opts['now']) ? (int)$opts['now'] : time();
    $ownerId = (int)($opts['owner_id'] ?? 0);
    $force = !empty($opts['force']);
    $uidRaw = is_array($bundle) ? ($bundle['uid'] ?? null) : null;
    $uid = is_int($uidRaw) ? $uidRaw
        : (is_string($uidRaw) && ctype_digit($uidRaw) ? (int)$uidRaw : 0);
    if ($uid <= 0 || !is_array($bundle['main'] ?? null)
        || !is_array($bundle['user'] ?? null)) {
        return ['uid' => $uid, 'status' => 'rejected', 'rows' => 0,
                'tables' => [], 'rejected_tables' => [],
                'error' => 'bad bundle shape'];
    }
    $changedAt = (int)($bundle['changed_at'] ?? 0);
    $bundleFp = strtolower(trim((string)($bundle['fingerprint'] ?? '')));

    // Local truth: current content + its first-seen clock. A local
    // change nobody exported yet is stamped now, so an older
    // incoming bundle cannot silently overwrite it.
    $local = rm_bundle_collect($pdo, $uid, $dbDir, $ownerId);
    $localFp = rm_bundle_fingerprint($local['main'], $local['user']);
    $meta = rm_sync_meta_get($pdo, $uid);
    $localHasRows = rm_bundle_has_rows($local);
    if ($meta !== null && ($meta['fingerprint'] ?? '') === $localFp) {
        $localChangedAt = (int)$meta['changed_at'];
    } elseif (!$localHasRows) {
        $localChangedAt = 0;
    } elseif ($meta === null) {
        $localChangedAt = null;   // pre-replication data, age unknown
    } else {
        $localChangedAt = $now;
        try {
            rm_sync_meta_set($pdo, $uid, [
                'fingerprint' => $localFp,
                'changed_at' => $now,
                'source' => 'local',
            ]);
        } catch (Throwable $e) {
        }
    }

    // Edit 78 ROOT: fresh peer local rows (empty login/state)
    // with NO session looked "pre-replication/newer" and every
    // real bundle was skipped forever. Session bundle always
    // wins over a local copy without a session.
    $bundleHasSession = rm_bundle_has_session($bundle);
    $localHasSession = rm_bundle_has_session(
        ['main' => $local['main'], 'user' => $local['user']]);
    if ($bundleHasSession && !$localHasSession) {
        $force = true;
    }
    if (!$force) {
        if ($bundleFp !== '' && ($bundleFp === $localFp
            || ($meta !== null
                && ($meta['bundle_fingerprint'] ?? '') === $bundleFp))) {
            return ['uid' => $uid, 'status' => 'skipped_same',
                    'rows' => 0, 'tables' => [], 'rejected_tables' => []];
        }
        if ($localChangedAt === null) {
            // Existing local data with no replication clock: only
            // the active server (force) may overwrite it.
            return ['uid' => $uid, 'status' => 'skipped_newer',
                    'rows' => 0, 'tables' => [], 'rejected_tables' => [],
                    'error' => 'local data predates replication'];
        }
        if ($localChangedAt > $changedAt
            || ($localChangedAt === $changedAt && $localChangedAt > 0
                && $bundleFp !== '' && strcmp($bundleFp, $localFp) < 0)) {
            return ['uid' => $uid, 'status' => 'skipped_newer',
                    'rows' => 0, 'tables' => [], 'rejected_tables' => []];
        }
    }

    $userPath = rm_user_db_path($dbDir, $uid, $ownerId);
    $rowsApplied = 0;
    $tablesApplied = [];
    $rejected = [];
    try {
        if ($userPath === null) {
            // Owner: user + main sections share the main DB.
            $pdo->beginTransaction();
            try {
                list($r1, $t1, $x1) = rm_bundle_apply_section(
                    $pdo, $bundle['user'], rm_bundle_user_tables(), $uid);
                list($r2, $t2, $x2) = rm_bundle_apply_section(
                    $pdo, $bundle['main'], rm_bundle_main_tables(), $uid);
                $pdo->commit();
            } catch (Throwable $e) {
                if ($pdo->inTransaction()) {
                    $pdo->rollBack();
                }
                throw $e;
            }
            $rowsApplied = $r1 + $r2;
            $tablesApplied = array_merge($t1, $t2);
            $rejected = array_merge($x1, $x2);
        } else {
            // Subscriber: user DB first, main DB (incl. sync_meta)
            // last, so a crash mid-apply simply re-applies on the
            // next sync (upserts are idempotent).
            $userPdo = rm_bundle_open_db($userPath, true);
            $userPdo->beginTransaction();
            try {
                list($r1, $t1, $x1) = rm_bundle_apply_section(
                    $userPdo, $bundle['user'], rm_bundle_user_tables(), $uid);
                $userPdo->commit();
            } catch (Throwable $e) {
                if ($userPdo->inTransaction()) {
                    $userPdo->rollBack();
                }
                throw $e;
            }
            $pdo->beginTransaction();
            try {
                list($r2, $t2, $x2) = rm_bundle_apply_section(
                    $pdo, $bundle['main'], rm_bundle_main_tables(), $uid);
                $pdo->commit();
            } catch (Throwable $e) {
                if ($pdo->inTransaction()) {
                    $pdo->rollBack();
                }
                throw $e;
            }
            $rowsApplied = $r1 + $r2;
            $tablesApplied = array_merge($t1, $t2);
            $rejected = array_merge($x1, $x2);
        }
    } catch (Throwable $e) {
        return ['uid' => $uid, 'status' => 'rejected', 'rows' => 0,
                'tables' => [], 'rejected_tables' => $rejected,
                'error' => 'apply failed: ' . get_class($e)];
    }

    // Edit 78: supervisor spawns from selfbot_accounts; create
    // the row if bundle carried session but no account row.
    if ($ownerId === 0 || $uid !== $ownerId) {
        try {
            $pdo->exec('CREATE TABLE IF NOT EXISTS selfbot_accounts '
                . '(user_id INTEGER PRIMARY KEY, expires_at INTEGER '
                . 'DEFAULT 0, status TEXT DEFAULT \'active\')');
            $cols = rm_bundle_columns($pdo, 'selfbot_accounts');
            $st = $pdo->prepare('SELECT 1 FROM selfbot_accounts '
                . 'WHERE user_id = ?');
            $st->execute([$uid]);
            if (!$st->fetchColumn()) {
                $use = array_values(array_intersect(
                    ['user_id', 'expires_at', 'status'], $cols));
                $vals = ['user_id' => $uid, 'expires_at' => 0,
                         'status' => 'active'];
                $pdo->prepare('INSERT INTO selfbot_accounts ('
                    . implode(',', $use) . ') VALUES ('
                    . implode(',', array_fill(0, count($use), '?'))
                    . ')')->execute(array_map(
                        function ($c) use ($vals) { return $vals[$c]; },
                        $use));
                $rowsApplied++;
            }
        } catch (Throwable $e) {
        }
    }
    // Meta stores the LOCAL canonical fingerprint of what now
    // sits on disk (peer fingerprints may canonicalise slightly
    // differently) plus the bundle fingerprint for same-checks.
    $after = rm_bundle_collect($pdo, $uid, $dbDir, $ownerId);
    try {
        rm_sync_meta_set($pdo, $uid, [
            'fingerprint' => rm_bundle_fingerprint(
                $after['main'], $after['user']),
            'bundle_fingerprint' => $bundleFp,
            'changed_at' => $changedAt > 0 ? $changedAt : $now,
            'applied_at' => $now,
            'source' => (string)($opts['source'] ?? 'peer'),
        ]);
    } catch (Throwable $e) {
    }
    return ['uid' => $uid, 'status' => 'applied',
            'rows' => $rowsApplied, 'tables' => $tablesApplied,
            'rejected_tables' => $rejected];
}
