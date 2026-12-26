<?php
define('ME_SESSION_V1',1);
$action=$_GET['action'];
$input=[];
$_SERVER['HTTP_HOST']='malesthetic.pro';
require __DIR__.'/session.inc.php';
header('Content-Type: application/json');
http_response_code(200);
if ($action==='login') echo json_encode(['ok'=>true,'token'=>str_repeat('z',43)]);
else echo json_encode(['ok'=>true,'matched'=>($input['session_token']??'')===str_repeat('z',43)]);
