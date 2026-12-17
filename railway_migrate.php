<?php
/*
====================
TEROR — تنظیمات ریلوی / Railway account migration (Edit 61, part D)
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
        $steps[$s] = ['state' => 'pending', 'at' => null, 'detail' => null];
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
    ];
}

function rm_clean_domain($d)
{
    $d = trim((string)$d);
    $d = preg_replace('#^https?://#i', '', $d);
    return rtrim(explode('/', $d)[0], '.');
}

function rm_state_to_json($state)
{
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
            $s['steps'][$step] = ['state' => 'pending', 'at' => null, 'detail' => null];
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

/* UI view: ordered steps with Persian labels + overall percent. */
function rm_status_view($state)
{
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
            'state' => $st,   // pending|waiting|done|failed
            'detail' => $state['steps'][$s]['detail'] ?? null,
        ];
    }
    return [
        'status' => $state['status'],
        'active' => $state['active'],
        'percent' => (int)round(100 * $done / max(1, count(rm_steps()))),
        'steps' => $out,
        'domain' => $state['domain'],
        'old_domain' => $state['old_domain'],
        'plan' => $state['plan'],
        'last_error' => $state['last_error'],
        'can_switch' => in_array($state['status'], ['ready_to_switch', 'rolled_back'], true)
                        && !empty($state['domain']),
        'can_rollback' => $state['active'] === 'new',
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
    foreach (['api_key', 'bot_token'] as $k) {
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

function rm_fail(&$state, $cfg, $step, $message, $retryable = true)
{
    $message = rm_scrub($message, $cfg);
    $state['status'] = 'failed';
    $state['steps'][$step] = [
        'state' => 'failed',
        'at' => rm_now($cfg),
        'detail' => $message,
    ];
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
    $state['steps'][$step] = [
        'state' => 'done',
        'at' => rm_now($cfg),
        'detail' => $detail === null ? null : rm_scrub($detail, $cfg),
    ];
    if (($state['last_error']['step'] ?? null) === $step) {
        $state['last_error'] = null;
    }
    rm_touch($state, $cfg, $step, 'done', $detail);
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
    $ch = curl_init($url);
    curl_setopt_array($ch, [
        CURLOPT_CUSTOMREQUEST => $method,
        CURLOPT_RETURNTRANSFER => true,
        CURLOPT_TIMEOUT => 30,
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
    return ['ok' => true, 'workspace_id' => $picked['id'],
            'workspace_name' => $picked['name'], 'workspaces' => $list,
            'plan' => $plan];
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
        return rm_fail($state, $cfg, 'create_service',
            $r['error'] . ' — احتمالاً اکانت جدید به ریپوی گیت‌هاب دسترسی نداره',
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
        // failure — stay waiting and let the next advance re-poll.
        $state['steps']['deploy'] = [
            'state' => 'waiting', 'at' => rm_now($cfg),
            'detail' => rm_scrub($r['error'], $cfg),
        ];
        rm_touch($state, $cfg, 'deploy', 'waiting', $r['error']);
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
        $state['steps']['deploy'] = [
            'state' => 'waiting', 'at' => rm_now($cfg),
            'detail' => (string)($state['deployment_status'] ?? 'در حال دیپلوی'),
        ];
        rm_touch($state, $cfg, 'deploy', 'waiting',
                 $state['deployment_status']);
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
        return rm_fail($state, $cfg, 'health_check', $h['error']);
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
    foreach (rm_steps() as $step) {
        $st = $state['steps'][$step]['state'] ?? 'pending';
        if ($st === 'done') {
            continue;
        }
        $state = call_user_func($handlers[$step], $state, $cfg);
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

function rm_retry_failed($state)
{
    if ($state['status'] !== 'failed') {
        return $state;
    }
    foreach (rm_steps() as $step) {
        if (($state['steps'][$step]['state'] ?? '') === 'failed') {
            $state['steps'][$step] = ['state' => 'pending', 'at' => null,
                                      'detail' => null];
            if ($step === 'deploy') {
                // Fresh trigger next time, not a re-poll of the corpse.
                $state['deployment_id'] = null;
                $state['deployment_status'] = null;
            }
        }
    }
    $state['status'] = 'in_progress';
    $state['last_error'] = null;
    return $state;
}

/* ------------------------------------------------------------------ */
/* Switch / rollback (the only moments traffic moves)                  */
/* ------------------------------------------------------------------ */

function rm_webhook_url($domain, $cfg)
{
    $path = '/' . ltrim((string)$cfg['webhook_path'], '/');
    return 'https://' . rm_clean_domain($domain) . $path;
}

function rm_set_webhook($state, $cfg, $domain, $action)
{
    $url = rm_webhook_url($domain, $cfg);
    $params = ['url' => $url];
    if (is_array($cfg['allowed_updates']) && $cfg['allowed_updates']) {
        // e.g. include my_chat_member (index.php relies on it).
        $params['allowed_updates'] = array_values($cfg['allowed_updates']);
    }
    $r = rm_telegram($cfg, 'setWebhook', $params);
    if (!$r['ok']) {
        $state['last_error'] = ['step' => $action, 'message' => $r['error'],
                                'retryable' => true, 'at' => rm_now($cfg)];
        rm_touch($state, $cfg, $action, 'failed', $r['error']);
        return [$state, false];
    }
    // Verify Telegram really points where we think it does.
    $info = rm_telegram($cfg, 'getWebhookInfo');
    $actual = $info['ok'] ? ($info['result']['url'] ?? '') : '';
    if ($actual !== $url) {
        $msg = 'وبهوک ست شد ولی تأیید نشد'
            . ($actual !== '' ? ' (الان روی ' . rm_scrub($actual, $cfg) . ' هست)' : '');
        $state['last_error'] = ['step' => $action, 'message' => $msg,
                                'retryable' => true, 'at' => rm_now($cfg)];
        rm_touch($state, $cfg, $action, 'unverified', $msg);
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
    if (!in_array($state['status'], ['ready_to_switch', 'rolled_back'], true)
        || empty($state['domain'])) {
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
    $state['active'] = 'new';
    $state['status'] = 'switched';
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
    $state['active'] = 'old';
    $state['status'] = 'rolled_back';
    $state['last_error'] = null;
    $state['updated_at'] = rm_now($cfg);
    rm_touch($state, $cfg, 'rollback', 'done', $old);
    return $state;
}
