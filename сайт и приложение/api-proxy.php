<?php
/**
 * api-proxy.php — Единая точка входа API для мобильного PWA (/club/), сайта и legacy-клиентов.
 *
 * ВАЖНО (безопасность):
 * В этом файле НЕТ зашитых секретов, токенов или IP-адресов.
 * Все секреты (bot_token, partner_token, bot_api_base) загружаются на сервере
 * из защищённого `tg-config.php` (закрыт через .htaccess) или переменных окружения.
 */

header('Content-Type: application/json; charset=utf-8');
header('Cache-Control: no-store, no-cache, must-revalidate, private');
header('Pragma: no-cache');

$allowed_origins = [
    'https://malesthetic.pro',
    'http://malesthetic.pro',
    'https://www.malesthetic.pro',
    'http://www.malesthetic.pro',
    'https://мужскаяэстетика.рф',
    'http://мужскаяэстетика.рф',
    'https://www.мужскаяэстетика.рф',
    'http://www.мужскаяэстетика.рф',
    'https://xn--80aaocmjdk0cclbf8l3a.xn--p1ai',
    'http://xn--80aaocmjdk0cclbf8l3a.xn--p1ai',
    'https://www.xn--80aaocmjdk0cclbf8l3a.xn--p1ai',
    'http://www.xn--80aaocmjdk0cclbf8l3a.xn--p1ai',
    'https://mocine3388.beget.tech',
    'http://mocine3388.beget.tech',
    'https://localhost',
    'http://localhost',
    'capacitor://localhost',
    'ionic://localhost',
];

$origin = rtrim((string)($_SERVER['HTTP_ORIGIN'] ?? ''), '/');
$local_origin = (bool)preg_match('#^https?://(?:localhost|127\.0\.0\.1)(?::\d+)?$#', $origin);
$allowed = ($origin === '' || $origin === 'null' || $local_origin || in_array($origin, $allowed_origins, true));

if (!$allowed) {
    http_response_code(403);
    echo json_encode(['ok' => false, 'success' => false, 'error' => 'Forbidden'], JSON_UNESCAPED_UNICODE);
    exit();
}

if ($origin !== '' && $origin !== 'null') {
    header('Access-Control-Allow-Origin: ' . $origin);
    header('Vary: Origin');
} else {
    header('Access-Control-Allow-Origin: *');
}
header('Access-Control-Allow-Methods: GET, POST, OPTIONS');
header('Access-Control-Allow-Headers: Content-Type, Authorization, Accept, X-Telegram-InitData, X-TG-Auth, X-Session-Token');

if (($_SERVER['REQUEST_METHOD'] ?? 'GET') === 'OPTIONS') {
    http_response_code(200);
    exit();
}

define('COMPANY_ID', '503759');
define('YC_API', 'https://api.yclients.com/api/v1');

// Загрузка серверного конфига без хранения секретов в репозитории
$TG_CONFIG = [];
$config_candidates = [
    __DIR__ . '/tg-config.php',
    __DIR__ . '/app/tg-config.php',
    dirname(__DIR__) . '/tg-config.php',
    __DIR__ . '/pwa-assets/tg-auth/tg-config.php',
];
foreach ($config_candidates as $cfg_path) {
    if (is_file($cfg_path) && is_readable($cfg_path)) {
        $loaded = @include $cfg_path;
        if (is_array($loaded)) {
            $TG_CONFIG = array_merge($TG_CONFIG, $loaded);
            break;
        }
    }
}

$BOT_TOKEN     = (string)(getenv('BOT_TOKEN') ?: ($TG_CONFIG['bot_token'] ?? ''));
$BOT_USERNAME  = (string)(getenv('BOT_USERNAME') ?: ($TG_CONFIG['bot_username'] ?? 'malesthetic_bot'));
$BOT_API_BASE  = rtrim((string)(getenv('BOT_API_BASE') ?: ($TG_CONFIG['bot_api_base'] ?? 'http://127.0.0.1:8080')), '/');
$PARTNER_TOKEN = (string)(getenv('YCLIENTS_PARTNER_TOKEN') ?: ($TG_CONFIG['yclients_partner_token'] ?? ($TG_CONFIG['partner_token'] ?? '')));
$AUTH_MAX_AGE  = (int)($TG_CONFIG['auth_max_age'] ?? 2592000);

// ─── Rate-limit по IP + action ───────────────────────────────────────────────
$ip = $_SERVER['REMOTE_ADDR'] ?? 'unknown';
$now = time();
$action = (string)($_GET['action'] ?? '');
$rl_action = preg_replace('/[^a-zA-Z0-9_:-]/', '_', $action ?: 'default');

$high_read_actions = [
    'poll', 'me', 'masters', 'services', 'dates', 'slots', 'card', 'messages',
    'schedule', 'dossier', 'push_key', 'my_salary', 'report',
    'get_services', 'get_dates', 'get_times', 'nearest_slot', 'booking_prefill', 'auth_status',
];
$write_actions = [
    'book', 'move', 'cancel', 'wishes', 'send', 'cert', 'subscription',
    'note', 'push', 'shift', 'logout',
    'create_record', 'client_book_loyalty', 'client_cancel_record', 'client_reschedule_record',
];
$auth_actions = ['login', 'yandex_start', 'yandex_auth', 'applogin_start', 'applogin_poll', 'tg_login_verify'];

$rate_cap = 90;
if (in_array($rl_action, $high_read_actions, true)) {
    $rate_cap = 240;
} elseif (in_array($rl_action, $write_actions, true)) {
    $rate_cap = 60;
} elseif (in_array($rl_action, $auth_actions, true)) {
    $rate_cap = 45;
}

$rate_file = sys_get_temp_dir() . '/me_rate_' . md5($ip . '|' . $rl_action) . '.json';
$rate_data = is_file($rate_file) ? (json_decode((string)@file_get_contents($rate_file), true) ?: []) : [];
$rate_data = array_values(array_filter($rate_data, static fn($t) => ($now - (int)$t) < 60));
if (count($rate_data) >= $rate_cap) {
    http_response_code(429);
    echo json_encode([
        'ok' => false,
        'success' => false,
        'error' => 'rate_limited',
        'message' => 'Слишком много запросов. Подождите несколько секунд и повторите.',
        'retry_after' => 60,
    ], JSON_UNESCAPED_UNICODE);
    exit();
}
$rate_data[] = $now;
@file_put_contents($rate_file, json_encode($rate_data), LOCK_EX);

$raw_input = (string)file_get_contents('php://input');
$input = json_decode($raw_input, true);
if (!is_array($input)) {
    $input = [];
}

// Подмешиваем GET-параметры (кроме action), чтобы GET и POST работали единообразно
$merged_payload = $input;
foreach ($_GET as $gk => $gv) {
    if ($gk === 'action') {
        continue;
    }
    if (!array_key_exists($gk, $merged_payload)) {
        $merged_payload[$gk] = $gv;
    }
}

/**
 * Прозрачный прокси-вызов Python-сервера (`webhook_server.py` / `club_api.py`).
 * Передаёт заголовки авторизации и возвращает исходный HTTP-код.
 */
function forward_to_backend(string $base_url, string $path, array $payload, int $timeout = 25, string $method = 'POST'): void {
    if ($base_url === '') {
        http_response_code(503);
        echo json_encode([
            'ok' => false,
            'success' => false,
            'error' => 'backend_not_configured',
            'message' => 'Сервер интеграций не настроен.',
        ], JSON_UNESCAPED_UNICODE);
        return;
    }

    $headers = [
        'Content-Type: application/json',
        'Accept: application/json',
    ];
    if (!empty($_SERVER['HTTP_X_SESSION_TOKEN'])) {
        $headers[] = 'X-Session-Token: ' . $_SERVER['HTTP_X_SESSION_TOKEN'];
    } elseif (!empty($payload['session_token'])) {
        $headers[] = 'X-Session-Token: ' . (string)$payload['session_token'];
    }
    if (!empty($_SERVER['HTTP_AUTHORIZATION'])) {
        $headers[] = 'Authorization: ' . $_SERVER['HTTP_AUTHORIZATION'];
    }
    if (!empty($_SERVER['HTTP_X_TELEGRAM_INITDATA'])) {
        $headers[] = 'X-Telegram-InitData: ' . $_SERVER['HTTP_X_TELEGRAM_INITDATA'];
    }

    $url = $base_url . $path;
    $ch = curl_init($url);
    $opts = [
        CURLOPT_RETURNTRANSFER => true,
        CURLOPT_HTTPHEADER     => $headers,
        CURLOPT_TIMEOUT        => $timeout,
        CURLOPT_CONNECTTIMEOUT => 5,
    ];
    if ($method === 'GET') {
        if (!empty($payload)) {
            $url .= (strpos($url, '?') === false ? '?' : '&') . http_build_query($payload);
            curl_setopt($ch, CURLOPT_URL, $url);
        }
    } else {
        $opts[CURLOPT_POST] = true;
        $opts[CURLOPT_POSTFIELDS] = json_encode($payload, JSON_UNESCAPED_UNICODE);
    }
    curl_setopt_array($ch, $opts);

    $body = curl_exec($ch);
    $status = (int)curl_getinfo($ch, CURLINFO_HTTP_CODE);
    $err = curl_error($ch);
    curl_close($ch);

    if ($err) {
        http_response_code(502);
        echo json_encode([
            'ok' => false,
            'success' => false,
            'error' => 'bot_unreachable',
            'message' => 'Нет связи с сервером салона. Проверьте соединение и повторите.',
        ], JSON_UNESCAPED_UNICODE);
        return;
    }

    http_response_code($status > 0 ? $status : 502);
    echo ($body !== false && $body !== '') ? $body : '{"ok":false,"error":"empty_response"}';
}

// ─── 1. Действия мобильного приложения «Мужская Эстетика» (/club/) ───────────
$club_actions = [
    // Вход
    'login'        => ['/api/club/login', 15],
    'poll'         => ['/api/club/poll', 15],
    'me'           => ['/api/club/me', 15],
    'logout'       => ['/api/club/logout', 12],
    'yandex_start' => ['/api/auth/yandex/start', 15],
    'yandex_auth'  => ['/api/auth/yandex', 20],
    // Запись гостя (филиал 503759)
    'masters'      => ['/api/club/masters', 15],
    'services'     => ['/api/club/services', 20],
    'dates'        => ['/api/club/dates', 25],
    'slots'        => ['/api/club/slots', 20],
    'book'         => ['/api/club/book', 30],
    'move'         => ['/api/club/move', 25],
    'cancel'       => ['/api/club/cancel', 20],
    // Карта и чат с живым администратором
    'card'         => ['/api/club/card', 35],
    'wishes'       => ['/api/club/wishes', 15],
    'messages'     => ['/api/club/messages', 15],
    'send'         => ['/api/club/send', 20],
    // Покупки ЮKassa
    'cert'         => ['/api/club/cert', 25],
    'subscription' => ['/api/club/subscription', 25],
    // Кабинет мастера
    'schedule'     => ['/api/club/schedule', 30],
    'dossier'      => ['/api/club/dossier', 30],
    'note'         => ['/api/club/note', 15],
    'push_key'     => ['/api/club/push_key', 10],
    'push'         => ['/api/club/push', 15],
    'my_salary'    => ['/api/club/my_salary', 30],
    // Кабинет руководителя
    'report'       => ['/api/club/report', 40],
    'shift'        => ['/api/club/shift', 30],
    // Webhook ЮKassa
    'yookassa_webhook' => ['/api/yookassa/webhook', 20],
];

if (isset($club_actions[$action])) {
    [$target_path, $timeout_sec] = $club_actions[$action];
    forward_to_backend($BOT_API_BASE, $target_path, $merged_payload, $timeout_sec, 'POST');
    exit();
}

// ─── 2. Совместимость с действующими маршрутами сайта и legacy PWA ──────────
$legacy_forward_map = [
    'applogin_start'           => ['/api/applogin/start', 20, 'POST'],
    'applogin_poll'            => ['/api/applogin/poll', 20, 'POST'],
    'auth_status'              => ['/api/auth/status', 8, 'GET'],
    'cabinet_me'               => ['/api/cabinet/me', 15, 'GET'],
    'cabinet_me_login'         => ['/api/cabinet/me-via-login', 15, 'POST'],
    'cabinet_session'          => ['/api/cabinet/me-via-session', 15, 'POST'],
    'booking_prefill'          => ['/api/booking/prefill', 15, 'POST'],
    'client_book_loyalty'      => ['/api/client/book-with-loyalty', 30, 'POST'],
    'client_cancel_record'     => ['/api/client/cancel-record', 20, 'POST'],
    'client_reschedule_record' => ['/api/client/reschedule-record', 20, 'POST'],
    'nearest_slot'             => ['/api/nearest-slot', 15, 'GET'],
    'consent_status'           => ['/api/consent/status', 15, 'POST'],
    'consent_submit'           => ['/api/consent/submit', 15, 'POST'],
    'cert_create'              => ['/api/cert/create', 20, 'POST'],
    'sub_create'               => ['/api/sub/create', 20, 'POST'],
    'push_subscribe'           => ['/api/push/subscribe', 15, 'POST'],
    'tip_sent'                 => ['/api/tips/sent', 10, 'POST'],
    'me_photo'                 => ['/api/me/photo', 20, 'POST'],
    'promo_gift'               => ['/api/promo_gift', 20, 'POST'],
    'panel_me'                 => ['/api/panel/me', 15, 'POST'],
    'panel_dashboard'          => ['/api/panel/dashboard', 20, 'POST'],
    'panel_daily_report'       => ['/api/panel/daily_report', 30, 'POST'],
    'panel_master_overview'    => ['/api/panel/master/overview', 40, 'POST'],
    'panel_master_day'         => ['/api/panel/master/day', 50, 'POST'],
    'panel_master_clients'     => ['/api/panel/master/clients', 55, 'POST'],
    'panel_my_earnings'        => ['/api/panel/my_earnings', 30, 'POST'],
    'panel_salary'             => ['/api/panel/salary', 30, 'POST'],
    'panel_journal'            => ['/api/panel/journal', 30, 'POST'],
    'panel_journal_create'     => ['/api/panel/journal_create', 30, 'POST'],
    'panel_journal_reschedule' => ['/api/panel/journal_reschedule', 30, 'POST'],
    'panel_journal_cancel'     => ['/api/panel/journal_cancel', 30, 'POST'],
    'panel_journal_attendance' => ['/api/panel/journal_attendance', 30, 'POST'],
    'panel_journal_record'     => ['/api/panel/journal_record', 30, 'POST'],
    'panel_journal_pay'        => ['/api/panel/journal_pay', 30, 'POST'],
    'panel_salon_stats'        => ['/api/panel/salon_stats', 35, 'POST'],
    'panel_salon_today'        => ['/api/panel/salon_today', 20, 'POST'],
    'panel_masters_stats'      => ['/api/panel/masters_stats', 30, 'POST'],
    'chat'                     => ['/api/chat', 90, 'POST'],
    'chat_history'             => ['/api/chat/history', 20, 'POST'],
    'chat_delete'              => ['/api/chat/delete', 20, 'POST'],
];

if (isset($legacy_forward_map[$action])) {
    [$l_path, $l_timeout, $l_method] = $legacy_forward_map[$action];
    forward_to_backend($BOT_API_BASE, $l_path, $merged_payload, $l_timeout, $l_method);
    exit();
}

switch ($action) {
    case 'version':
        echo json_encode([
            'ok' => true,
            'success' => true,
            'version' => 'v8_malesthetic_club',
            'company_id' => (int)COMPANY_ID,
            'bot' => '@' . $BOT_USERNAME,
        ], JSON_UNESCAPED_UNICODE);
        break;

    case 'get_services':
        $staff_id = (int)($_GET['staff_id'] ?? 0);
        $url = YC_API . '/book_services/' . COMPANY_ID . '/' . ($staff_id ? "?staff_id={$staff_id}" : '');
        $result = yc_request('GET', $url, null, '', $PARTNER_TOKEN);
        $services = $result['data']['services'] ?? ($result['data'] ?? []);
        echo json_encode(['success' => true, 'data' => ['services' => $services]], JSON_UNESCAPED_UNICODE);
        break;

    case 'get_dates':
        $staff_id = (int)($_GET['staff_id'] ?? 0);
        $service_ids = array_filter(array_map('intval', explode(',', (string)($_GET['service_id'] ?? '0'))));
        if (!$service_ids) {
            $service_ids = [0];
        }
        $svc_parts = [];
        foreach ($service_ids as $sid) {
            $svc_parts[] = 'service_ids[]=' . $sid;
        }
        $date_from = preg_replace('/[^0-9-]/', '', (string)($_GET['date_from'] ?? date('Y-m-d')));
        $date_to   = preg_replace('/[^0-9-]/', '', (string)($_GET['date_to'] ?? date('Y-m-d', strtotime('+30 days'))));
        $url = YC_API . '/book_dates/' . COMPANY_ID . '/?staff_id=' . $staff_id . '&' . implode('&', $svc_parts)
             . '&date_from=' . $date_from . '&date_to=' . $date_to . '&with_seances=1';
        $result = yc_request('GET', $url, null, '', $PARTNER_TOKEN);
        echo json_encode(['success' => true, 'data' => $result['data']['booking_dates'] ?? []], JSON_UNESCAPED_UNICODE);
        break;

    case 'get_times':
        $staff_id = (int)($_GET['staff_id'] ?? 0);
        $service_ids = array_filter(array_map('intval', explode(',', (string)($_GET['service_id'] ?? '0'))));
        if (!$service_ids) {
            $service_ids = [0];
        }
        $svc_parts = [];
        foreach ($service_ids as $sid) {
            $svc_parts[] = 'service_ids[]=' . $sid;
        }
        $date = preg_replace('/[^0-9-]/', '', (string)($_GET['date'] ?? date('Y-m-d')));
        $url = YC_API . '/book_times/' . COMPANY_ID . "/{$staff_id}/{$date}/?" . implode('&', $svc_parts);
        $result = yc_request('GET', $url, null, '', $PARTNER_TOKEN);
        $times = [];
        foreach (($result['data'] ?? []) as $item) {
            $t = is_string($item) ? $item : ($item['time'] ?? ($item['datetime'] ?? ''));
            if (strlen($t) >= 5) {
                $times[] = strlen($t) > 5 ? substr($t, 11, 5) : $t;
            }
        }
        echo json_encode(['success' => true, 'data' => $times], JSON_UNESCAPED_UNICODE);
        break;

    case 'create_record':
        $staff_id    = (int)($input['staff_id'] ?? 0);
        $service_ids = array_values(array_filter(array_map('intval', explode(',', (string)($input['service_id'] ?? '0')))));
        $date        = (string)($input['date'] ?? '');
        $time        = (string)($input['time'] ?? '');
        $phone       = normalize_phone((string)($input['phone'] ?? ''));
        $fullname    = trim((string)($input['fullname'] ?? ''));
        if ($staff_id <= 0 || !$service_ids || !preg_match('/^\d{4}-\d{2}-\d{2}$/', $date) || !preg_match('/^\d{2}:\d{2}$/', $time)) {
            http_response_code(400);
            echo json_encode(['success' => false, 'error' => 'Проверьте мастера, услугу и время.', 'code' => 'bad_params'], JSON_UNESCAPED_UNICODE);
            break;
        }
        if (strlen($phone) !== 11 || $phone[0] !== '7' || $fullname === '') {
            http_response_code(400);
            echo json_encode(['success' => false, 'error' => 'Проверьте имя и номер телефона.', 'code' => 'bad_contact'], JSON_UNESCAPED_UNICODE);
            break;
        }
        $appointments = [[
            'id'       => 1,
            'services' => $service_ids,
            'staff_id' => $staff_id,
            'datetime' => $date . ' ' . $time . ':00',
        ]];
        $result = yc_request('POST', YC_API . '/book_record/' . COMPANY_ID, [
            'phone'        => $phone,
            'fullname'     => $fullname,
            'email'        => '',
            'appointments' => $appointments,
        ], '', $PARTNER_TOKEN);
        echo json_encode($result, JSON_UNESCAPED_UNICODE);
        break;

    case 'tg_login_verify':
        if ($BOT_TOKEN === '') {
            http_response_code(503);
            echo json_encode(['success' => false, 'error' => 'bot_token_missing']);
            break;
        }
        $auth_data = $input['auth_data'] ?? [];
        if (!is_array($auth_data) || !tg_verify_login_widget($auth_data, $BOT_TOKEN, $AUTH_MAX_AGE)) {
            http_response_code(401);
            echo json_encode(['success' => false, 'error' => 'invalid_signature_or_expired']);
            break;
        }
        echo json_encode([
            'success' => true,
            'user' => [
                'id'         => (int)$auth_data['id'],
                'first_name' => (string)($auth_data['first_name'] ?? ''),
                'last_name'  => (string)($auth_data['last_name'] ?? ''),
                'username'   => (string)($auth_data['username'] ?? ''),
                'photo_url'  => (string)($auth_data['photo_url'] ?? ''),
                'auth_date'  => (int)($auth_data['auth_date'] ?? 0),
            ],
        ], JSON_UNESCAPED_UNICODE);
        break;

    case 'send_sms':
    case 'verify_sms':
    case 'vk_auth':
    case 'vk_sdk_auth':
    case 'try_haircut':
    case 'haircut_status':
    case 'analyze_face':
        http_response_code(410);
        echo json_encode(['ok' => false, 'success' => false, 'error' => 'disabled'], JSON_UNESCAPED_UNICODE);
        break;

    default:
        http_response_code(400);
        echo json_encode([
            'ok' => false,
            'success' => false,
            'error' => 'unknown_action',
            'action' => $action,
            'version' => 'v8_malesthetic_club',
        ], JSON_UNESCAPED_UNICODE);
        break;
}

function tg_verify_login_widget(array $data, string $bot_token, int $max_age = 2592000): bool {
    if (empty($data['hash']) || empty($data['auth_date'])) {
        return false;
    }
    $received_hash = (string)$data['hash'];
    $auth_date = (int)$data['auth_date'];
    if ($auth_date <= 0 || (time() - $auth_date) > $max_age) {
        return false;
    }
    $check_data = $data;
    unset($check_data['hash']);
    ksort($check_data);
    $lines = [];
    foreach ($check_data as $k => $v) {
        $lines[] = $k . '=' . (is_bool($v) ? ($v ? 'true' : 'false') : (string)$v);
    }
    $secret_key = hash('sha256', $bot_token, true);
    $computed = hash_hmac('sha256', implode("\n", $lines), $secret_key);
    return hash_equals($computed, $received_hash);
}

function normalize_phone(string $phone): string {
    $digits = preg_replace('/\D+/', '', $phone) ?? '';
    if (strlen($digits) === 11 && $digits[0] === '8') {
        $digits = '7' . substr($digits, 1);
    }
    if (strlen($digits) === 10) {
        $digits = '7' . $digits;
    }
    return $digits;
}

function yc_request(string $method, string $url, ?array $data, string $user_token, string $partner_token): array {
    if ($partner_token === '') {
        return ['success' => false, 'error' => 'partner_token_not_configured', 'code' => 'yclients_unavailable'];
    }
    $auth = 'Bearer ' . $partner_token . ($user_token !== '' ? ', User ' . $user_token : '');
    $headers = [
        'Authorization: ' . $auth,
        'Accept: application/vnd.yclients.v2+json',
        'Content-Type: application/json',
    ];
    $ch = curl_init($url);
    $opts = [
        CURLOPT_RETURNTRANSFER => true,
        CURLOPT_CUSTOMREQUEST  => $method,
        CURLOPT_HTTPHEADER     => $headers,
        CURLOPT_TIMEOUT        => 15,
        CURLOPT_CONNECTTIMEOUT => 5,
    ];
    if ($data !== null) {
        $opts[CURLOPT_POSTFIELDS] = json_encode($data, JSON_UNESCAPED_UNICODE);
    }
    curl_setopt_array($ch, $opts);
    $resp = curl_exec($ch);
    $status = (int)curl_getinfo($ch, CURLINFO_HTTP_CODE);
    curl_close($ch);
    if ($resp === false || $resp === '') {
        return ['success' => false, 'error' => 'request_failed', 'code' => 'yclients_unavailable', 'http_status' => $status];
    }
    $decoded = json_decode((string)$resp, true);
    if (!is_array($decoded)) {
        return ['success' => false, 'error' => 'bad_json', 'code' => 'bad_yclients_response', 'http_status' => $status];
    }
    $decoded['http_status'] = $status;
    return $decoded;
}
