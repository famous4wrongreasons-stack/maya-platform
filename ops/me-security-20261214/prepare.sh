set -eu
umask 077
cd ~/muzhskayaestetika.rf
root=$PWD/public_html/app
r=$(mktemp -d "$PWD/me-session-XXXXXXXX")
cd "$r"
tar -xf -
php=/usr/local/bin/php8.2
"$php" -l session.inc.php
python3 test-session.py
test ! -e "$root/session.inc.php"
echo "873ed49787eb5745f106370dccc5ff8d88e2011901f981c438095a86d62c0f2a  $root/api-proxy.php"|sha256sum -c -
cp -p "$root/api-proxy.php" before.php
cp -p before.php next.php
python3 - <<'PY'
from pathlib import Path
p=Path("next.php")
s=p.read_text()
x="$input  = json_decode(file_get_contents('php://input'), true) ?: [];"
assert s.count(x)==1
s=s.replace(x,x+"""
if (isset($_SERVER['HTTP_X_ME_SESSION'])) {
    define('ME_SESSION_V1',1);
    require __DIR__ . '/session.inc.php';
}
""")
p.write_text(s)
PY
"$php" -l next.php
echo "Protected gateway staged in ${r##*/}"
