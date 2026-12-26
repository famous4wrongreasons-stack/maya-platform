<?php
// Opt in only from the same-origin app. Legacy clients keep their explicit token.
if (!defined('ME_SESSION_V1')) { http_response_code(404); exit; }
header_remove('Access-Control-Allow-Origin');
header('Cache-Control: private, no-store');
function meReject($status, $reason) {
    http_response_code($status);
    echo json_encode(['ok'=>false,'error'=>$reason]);
    exit;
}
if ($_SERVER['REQUEST_METHOD'] !== 'POST'
    || !in_array($_SERVER['HTTP_HOST'] ?? '', ['malesthetic.pro','www.malesthetic.pro'],true)
    || ($_SERVER['HTTP_ORIGIN'] ?? '') !== 'https://'.$_SERVER['HTTP_HOST']
    || ($_SERVER['HTTP_SEC_FETCH_SITE'] ?? 'same-origin') !== 'same-origin'
    || strtolower(trim(explode(';',$_SERVER['CONTENT_TYPE'] ?? '')[0])) !== 'application/json'
    || count($_GET) !== 1 || !is_array($input) || !is_string($action)
    || !in_array($action,explode(' ','book cancel card cert chat chat_history dates dossier login logout masters me messages move my_salary note poll push push_key report schedule send services shift slots subscription wishes yandex_auth yandex_start'),true)) {
    meReject(403,'origin_required');
}
function meValid($t) { return is_string($t) && preg_match('/^[a-zA-Z0-9._~-]{22,256}$/D',$t); }
function meRef($t) { return 'cookie1-'.substr(hash('sha256','me-app/'.$t),0,32); }
function meWrite($t) {
    return setcookie('__Host-me_session',$t,[
        'expires'=>$t === '' ? 1 : time()+2592000, 'path'=>'/', 'httponly'=>true,
        'secure'=>true,'samesite'=>'Lax'
    ]);
}
$meRef = $_SERVER['HTTP_X_ME_SESSION'];
$meToken = $_SERVER['HTTP_X_SESSION_TOKEN'] ?? '';
if ($meRef !== 'init') {
    $meToken = $_COOKIE['__Host-me_session'] ?? '';
    if (!meValid($meToken) || !hash_equals(meRef($meToken),$meRef)) meReject(401,'session_changed');
    $_SERVER['HTTP_X_SESSION_TOKEN'] = $meToken;
    $input['session_token'] = $meToken;
} elseif ($meToken !== '' && !meValid($meToken)) {
    meReject(401,'invalid_session');
}
if ($action==='logout') meWrite('');
if (in_array($action,['login','poll','yandex_auth','me'],true)) {
    ob_start(function($out) use ($action,$meToken,$meRef) {
        $response = json_decode($out,true);
        if (!is_array($response)) return $out;
        $login = $action!=='me' && isset($response['token']);
        $migrate = $action==='me' && $meRef==='init' && meValid($meToken) && !empty($response['ok']);
        if (!$login && !$migrate) return $out;
        header_remove('Content-Length');
        $token = $login ? $response['token'] : $meToken;
        if (http_response_code() !== 200 || !empty($response['error']) || !meValid($token) || !meWrite($token)) {
            return '{"ok":false,"error":"session_setup_failed"}';
        }
        if ($login) $response['token']=meRef($token);
        else $response['cookie_ref']=meRef($token);
        return json_encode($response,JSON_UNESCAPED_UNICODE|JSON_UNESCAPED_SLASHES);
    });
}
