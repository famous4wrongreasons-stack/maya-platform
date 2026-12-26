<?php
/**
 * download-apk.php — Отдача нативного Android-пакета «Мужская Эстетика»
 * с официальным MIME-типом application/vnd.android.package-archive,
 * чтобы Samsung Internet, Chrome и встроенные браузеры сразу запускали установщик APK,
 * минуя статический nginx Content-Type: application/octet-stream.
 */
$apkPath = __DIR__ . '/Malesthetic.apk';
if (!is_file($apkPath) || !is_readable($apkPath)) {
    http_response_code(404);
    header('Content-Type: text/plain; charset=utf-8');
    echo 'APK file not found';
    exit;
}

$size = filesize($apkPath);
header('Content-Type: application/vnd.android.package-archive');
header('Content-Disposition: attachment; filename="Malesthetic.apk"');
header('Content-Length: ' . $size);
header('Cache-Control: no-store, no-cache, must-revalidate, max-age=0');
header('Pragma: no-cache');
header('X-Content-Type-Options: nosniff');

if (($_SERVER['REQUEST_METHOD'] ?? 'GET') === 'HEAD') {
    exit;
}

readfile($apkPath);
exit;
