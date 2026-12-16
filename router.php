<?php
/*
====================
TEROR ROUTER (Edit 39 — php -S router script)
====================

php -S on its own serves static files with NO HTTP Range handling
at all: a download manager (ADM) sends Range requests for pause /
resume / multi-connection, gets no 206 back, and reports "server
doesn't support pause and simultaneous download" — large files
never start. This router adds Range support for /dl/ files only
(command 21, تبدیل به لینک).

- Any path NOT starting with /dl/ -> `return false`, so php -S
  does its normal handling (static files, index.php webhook,
  the mini app).
- /dl/<name>: the name is basenamed (traversal guard) and
  realpath-checked to stay inside the dl/ dir; 404 when missing.
- The dl/ dir is the same one the self-bot writes to: next to the
  DB (DL_DIR env, else dirname(DB_PATH)/dl — on Railway /data/dl,
  on the persistent volume).
- MIME map: .mkv/.mp4/.mov/.webm, else application/octet-stream.
- Content-Disposition: attachment with an RFC 5987 filename* so
  Persian/bracketed names survive.
- Accept-Ranges: bytes on EVERY /dl/ response. HEAD: same headers,
  no body. Full GET: 200 + Content-Length. Single Range
  (bytes=<start>-<end> / <start>- / -<suffix>): 206 + Content-Range
  + Content-Length. Invalid / out-of-range / multi-range: 416 with
  Content-Range: bytes *\/<size> (single-range only — ADM uses
  single ranges).
- Streaming only (fopen + fseek + 256 KB fread chunks + flush):
  a 500 MB file is NEVER read into memory. set_time_limit(0) +
  ignore_user_abort(true) so a long download is not cut off.

Caveat (not a bug to fix here): php -S is single-threaded, so
ADM's parallel connections are serialised server-side — Range
makes large downloads work and resume, but not faster than the
single-threaded server allows.
*/

function router_dl_dir()
{
    $override = getenv("DL_DIR") ?: "";
    if ($override !== "") {
        return $override;
    }
    $dbPath = getenv("DB_PATH") ?: (__DIR__ . "/attack.db");
    return dirname($dbPath) . "/dl";
}

function router_dl_mime($name)
{
    $ext = strtolower(pathinfo($name, PATHINFO_EXTENSION));
    $map = [
        "mkv" => "video/x-matroska",
        "mp4" => "video/mp4",
        "mov" => "video/quicktime",
        "webm" => "video/webm",
    ];
    return $map[$ext] ?? "application/octet-stream";
}

// Edit 54 — Google Drive OAuth callback (/oauth/google/callback).
// The self mints a signed, expiring state bound to uid (same HMAC
// derivation as selfbot/main.py gdrive_make_state); here the code
// is exchanged server-side, the refresh token is stored in the
// user's own DB (encrypted at rest when GDRIVE_ENCRYPTION_KEY is
// set — identical v1:iv:ct:mac format to the Python side), the
// «Teror» folder is created/found, and gdrive_connected/email
// state is set for the mini app. Tokens/secrets are never logged
// or echoed.
function router_gdrive_page($ok, $msg)
{
    http_response_code($ok ? 200 : 400);
    header("Content-Type: text/html; charset=utf-8");
    header("Cache-Control: no-store");
    echo "<!DOCTYPE html><html lang=\"fa\" dir=\"rtl\"><head>"
        . "<meta charset=\"utf-8\"><meta name=\"viewport\" "
        . "content=\"width=device-width,initial-scale=1\">"
        . "<title>گوگل درایو</title></head>"
        . "<body style=\"font-family:sans-serif;background:#14092b;"
        . "color:#fff;text-align:center;padding:48px 20px\">"
        . "<div style=\"font-size:52px\">" . ($ok ? "☁️✅" : "☁️❌")
        . "</div><p style=\"font-size:18px;line-height:1.9\">"
        . htmlspecialchars($msg, ENT_QUOTES, "UTF-8")
        . "</p><p>برگرد به تلگرام.</p></body></html>";
    return true;
}

function router_gdrive_http($url, $post = null, $headers = [])
{
    $opts = ["http" => [
        "method" => $post === null ? "GET" : "POST",
        "header" => implode("\r\n", $headers),
        "timeout" => 30,
        "ignore_errors" => true,
    ]];
    if ($post !== null) {
        $opts["http"]["content"] = is_array($post)
            ? http_build_query($post) : $post;
    }
    $raw = @file_get_contents($url, false,
        stream_context_create($opts));
    if ($raw === false) {
        return [0, []];
    }
    $status = 0;
    foreach ($http_response_header ?? [] as $h) {
        if (preg_match("#^HTTP/\\S+ (\\d+)#", $h, $m)) {
            $status = (int)$m[1];
        }
    }
    $data = json_decode($raw, true);
    return [$status, is_array($data) ? $data : []];
}

function router_gdrive_encrypt($plain)
{
    $raw = getenv("GDRIVE_ENCRYPTION_KEY") ?: "";
    if ($raw === "" || $plain === "") {
        return "plain:" . $plain;
    }
    $key = hash("sha256", "teror-gdrive-token:" . $raw, true);
    $iv = random_bytes(16);
    $ct = openssl_encrypt($plain, "aes-256-ctr", $key,
        OPENSSL_RAW_DATA, $iv);
    if ($ct === false) {
        return "plain:" . $plain;
    }
    $mac = hash_hmac("sha256", $iv . $ct, $key, true);
    return "v1:" . base64_encode($iv) . ":" . base64_encode($ct)
        . ":" . base64_encode($mac);
}

function router_gdrive_callback()
{
    $code = $_GET["code"] ?? "";
    $state = $_GET["state"] ?? "";
    $clientId = getenv("GOOGLE_CLIENT_ID") ?: "";
    $clientSecret = getenv("GOOGLE_CLIENT_SECRET") ?: "";
    if ($code === "" || $clientId === "" || $clientSecret === "") {
        return router_gdrive_page(false,
            "اتصال گوگل درایو کامل نشد — دوباره از مینی‌اپ تلاش کن.");
    }
    $parts = explode(".", (string)$state);
    if (count($parts) !== 4) {
        return router_gdrive_page(false, "لینک اتصال معتبر نیست.");
    }
    [$uidS, $expS, $nonce, $sig] = $parts;
    $signRaw = getenv("GDRIVE_STATE_KEY") ?: $clientSecret;
    $signKey = hash("sha256", "teror-gdrive-state:" . $signRaw,
        true);
    $body = $uidS . "." . $expS . "." . $nonce;
    $want = hash_hmac("sha256", $body, $signKey);
    if (!hash_equals($want, (string)$sig)
        || (int)$expS < time() || (int)$uidS <= 0) {
        return router_gdrive_page(false,
            "لینک اتصال منقضی شده — دوباره از مینی‌اپ تلاش کن.");
    }
    $uid = (int)$uidS;
    $domain = trim(getenv("RAILWAY_PUBLIC_DOMAIN") ?: "", "/");
    if ($domain !== "" && strpos($domain, "http") !== 0) {
        $domain = "https://" . $domain;
    }
    [$status, $tok] = router_gdrive_http(
        "https://oauth2.googleapis.com/token",
        [
            "code" => $code,
            "client_id" => $clientId,
            "client_secret" => $clientSecret,
            "redirect_uri" => $domain . "/oauth/google/callback",
            "grant_type" => "authorization_code",
        ],
        ["Content-Type: application/x-www-form-urlencoded"]);
    $refresh = (string)($tok["refresh_token"] ?? "");
    $access = (string)($tok["access_token"] ?? "");
    if ($status !== 200 || $refresh === "" || $access === "") {
        return router_gdrive_page(false,
            "گوگل توکن نداد — دوباره تلاش کن (اگه قبلاً وصل بودی، "
            . "اول قطع اتصال بزن).");
    }
    $auth = ["Authorization: Bearer " . $access];
    $email = "";
    [, $about] = router_gdrive_http(
        "https://www.googleapis.com/drive/v3/about"
        . "?fields=user(emailAddress)", null, $auth);
    $email = (string)($about["user"]["emailAddress"] ?? "");
    // Find or create the «Teror» folder.
    $folderId = "";
    $q = "name='Teror' and mimeType='application/vnd.google-apps"
        . ".folder' and trashed=false";
    [, $found] = router_gdrive_http(
        "https://www.googleapis.com/drive/v3/files?q="
        . urlencode($q) . "&fields=files(id)", null, $auth);
    if (!empty($found["files"][0]["id"])) {
        $folderId = (string)$found["files"][0]["id"];
    } else {
        [, $made] = router_gdrive_http(
            "https://www.googleapis.com/drive/v3/files",
            json_encode([
                "name" => "Teror",
                "mimeType" =>
                    "application/vnd.google-apps.folder",
            ]),
            array_merge($auth,
                ["Content-Type: application/json"]));
        $folderId = (string)($made["id"] ?? "");
    }
    $dbPath = getenv("DB_PATH") ?: (__DIR__ . "/attack.db");
    $userDb = dirname($dbPath) . "/selfbot_" . $uid . ".db";
    $target = is_file($userDb) ? $userDb : $dbPath;
    try {
        $pdo = new PDO("sqlite:" . $target);
        $pdo->setAttribute(PDO::ATTR_ERRMODE,
            PDO::ERRMODE_EXCEPTION);
        $pdo->exec("CREATE TABLE IF NOT EXISTS gdrive_tokens(user_id INTEGER PRIMARY KEY, refresh_token TEXT DEFAULT '', email TEXT DEFAULT '', folder_id TEXT DEFAULT '', updated_at INTEGER DEFAULT 0)");
        $pdo->exec("CREATE TABLE IF NOT EXISTS selfbot_state(key TEXT PRIMARY KEY, value TEXT)");
        $pdo->prepare(
            "INSERT INTO gdrive_tokens (user_id, refresh_token, "
            . "email, folder_id, updated_at) VALUES (?, ?, ?, ?, ?) "
            . "ON CONFLICT(user_id) DO UPDATE SET "
            . "refresh_token = excluded.refresh_token, "
            . "email = excluded.email, "
            . "folder_id = excluded.folder_id, "
            . "updated_at = excluded.updated_at")
            ->execute([$uid, router_gdrive_encrypt($refresh),
                $email, $folderId, time()]);
        $set = $pdo->prepare(
            "INSERT INTO selfbot_state (key, value) VALUES (?, ?) "
            . "ON CONFLICT(key) DO UPDATE SET value = excluded.value");
        $set->execute(["gdrive_connected", "1"]);
        $set->execute(["gdrive_email", $email]);
    } catch (Exception $e) {
        return router_gdrive_page(false,
            "ذخیره اتصال نشد — دوباره تلاش کن.");
    }
    return router_gdrive_page(true,
        "گوگل درایو وصل شد" . ($email !== "" ? " (" . $email . ")" : "")
        . " — تبدیل به لینک از این به بعد توی پوشه Teror درایوت "
        . "آپلود می‌شه.");
}


$uri = parse_url($_SERVER["REQUEST_URI"] ?? "/", PHP_URL_PATH);
if ($uri === "/oauth/google/callback") {
    return router_gdrive_callback();
}
// Edit 49 — the mini-app page must NEVER come from a stale WebView
// cache: Ali kept landing on the main page because his client
// served an old index.html without the startapp=self handling
// (php -S sends no cache headers, so heuristic caching kept it).
// Serve it ourselves with no-cache so every open is fresh.
if ($uri === "/miniapp/" || $uri === "/miniapp/index.html"
    || $uri === "/miniapp") {
    $file = __DIR__ . "/miniapp/index.html";
    if (is_file($file)) {
        header("Content-Type: text/html; charset=utf-8");
        header("Cache-Control: no-cache, no-store, must-revalidate");
        header("Pragma: no-cache");
        header("Expires: 0");
        header("Content-Length: " . filesize($file));
        if (strtoupper($_SERVER["REQUEST_METHOD"] ?? "GET") !== "HEAD") {
            readfile($file);
        }
        return true;
    }
}
if ($uri === false || $uri === null) {
    $uri = "/";
}
if (strpos($uri, "/dl/") !== 0) {
    // Not a download: let php -S handle it normally.
    return false;
}

$dlDir = router_dl_dir();
$dlReal = realpath($dlDir);
$name = basename(urldecode(substr($uri, 4)));
$path = ($dlReal !== false && $name !== "" && $name !== "." && $name !== "..")
    ? realpath($dlReal . DIRECTORY_SEPARATOR . $name)
    : false;

header("Accept-Ranges: bytes");
if ($path === false || strpos($path, $dlReal . DIRECTORY_SEPARATOR) !== 0 || !is_file($path)) {
    http_response_code(404);
    header("Content-Type: text/plain; charset=utf-8");
    echo "Not found";
    return true;
}

$size = filesize($path);
$method = strtoupper($_SERVER["REQUEST_METHOD"] ?? "GET");
$ascii = preg_replace("/[^\x20-\x7E]/", "_", $name);
$ascii = str_replace(["\"", "\\"], "_", $ascii);
header("Content-Type: " . router_dl_mime($name));
header("Content-Disposition: attachment; filename=\"" . $ascii . "\"; filename*=UTF-8''" . rawurlencode($name));

$range = trim((string)($_SERVER["HTTP_RANGE"] ?? ""));
if ($range === "") {
    // Full GET (or HEAD): 200 with the whole file.
    header("Content-Length: " . $size);
    if ($method === "HEAD") {
        return true;
    }
    set_time_limit(0);
    ignore_user_abort(true);
    $fh = fopen($path, "rb");
    while (!feof($fh)) {
        echo fread($fh, 256 * 1024);
        flush();
    }
    fclose($fh);
    return true;
}

// Single-range only: "bytes=<start>-<end>", "bytes=<start>-" or
// "bytes=-<suffix>". Anything else (multi-range, garbage) is 416.
$start = null;
$end = null;
if (!preg_match("/^bytes=(\d*)-(\d*)$/", $range, $m)) {
    http_response_code(416);
    header("Content-Range: bytes */" . $size);
    return true;
}
if ($m[1] === "" && $m[2] === "") {
    http_response_code(416);
    header("Content-Range: bytes */" . $size);
    return true;
}
if ($m[1] === "") {
    // Suffix: the last N bytes.
    $suffix = (int)$m[2];
    if ($suffix <= 0) {
        http_response_code(416);
        header("Content-Range: bytes */" . $size);
        return true;
    }
    $start = $suffix >= $size ? 0 : $size - $suffix;
    $end = $size - 1;
} else {
    $start = (int)$m[1];
    $end = $m[2] === "" ? $size - 1 : (int)$m[2];
}
if ($start >= $size || $start > $end || $end >= $size) {
    http_response_code(416);
    header("Content-Range: bytes */" . $size);
    return true;
}

http_response_code(206);
header("Content-Range: bytes " . $start . "-" . $end . "/" . $size);
header("Content-Length: " . ($end - $start + 1));
if ($method === "HEAD") {
    return true;
}
set_time_limit(0);
ignore_user_abort(true);
$fh = fopen($path, "rb");
fseek($fh, $start);
$left = $end - $start + 1;
while ($left > 0 && !feof($fh)) {
    $chunk = fread($fh, min(256 * 1024, $left));
    if ($chunk === false || $chunk === "") {
        break;
    }
    echo $chunk;
    flush();
    $left -= strlen($chunk);
}
fclose($fh);
return true;
