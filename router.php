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

$uri = parse_url($_SERVER["REQUEST_URI"] ?? "/", PHP_URL_PATH);
// Edit 56 — گوگل درایو removed entirely (no OAuth callback route).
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
// Edit 76: explicit sync route (never fall through to index/HTML).
if ($uri === "/server_sync.php" || $uri === "/server_sync") {
    require __DIR__ . "/server_sync.php";
    return true;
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
header("Connection: close"); // Edit 115: single PHP worker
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
        echo fread($fh, 64 * 1024);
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
    $chunk = fread($fh, min(64 * 1024, $left));
    if ($chunk === false || $chunk === "") {
        break;
    }
    echo $chunk;
    flush();
    $left -= strlen($chunk);
}
fclose($fh);
return true;
