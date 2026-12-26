import json, os, subprocess, time
from pathlib import Path
now = int(time.time())
report = {'checked':now, 'backup':max([int(p.stat().st_mtime) for p in Path('/var/lib/malesthetic-snapshots').glob('db-*.meb') if p.is_file()] or [0]),
          'hourly':0, 'failures':0, 'password_logins':0}
with subprocess.Popen(['journalctl','-u','ssh.service','-u','sshd.service','--since','24 hours ago','--no-pager','-o','short-unix'],
                      stdout=subprocess.PIPE) as proc:
    for line in proc.stdout:
        if b'Failed password for ' in line or b'Failed publickey for ' in line:
            report['failures']+=1
            if float(line.split()[0])>=now-3600: report['hourly']+=1
        if b'Accepted password for ' in line: report['password_logins']+=1
    if proc.wait():raise SystemExit(1)
folder=Path('/run/malesthetic-health')
stage=folder/'checks.new'
stage.write_text(json.dumps(report))
os.chmod(stage,0o644)
os.replace(stage,folder/'checks.json')
# Keep only counts. Never persist journal lines, account names, tokens or addresses here.
import collections, datetime, re
state=Path('/var/lib/malesthetic-health')
day=datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%d')
hour=str(now//3600)
out=state/(day+'.json')
data=json.loads(out.read_text()) if out.is_file() else {}
counts=collections.Counter()
with subprocess.Popen(['journalctl','--no-pager','--since','1 hour ago','-u','barbershop-bot.service',
                       '-u','malesthetic-snapshots.service','-o','cat'],stdout=subprocess.PIPE) as proc:
    for line in proc.stdout:
        if b'Failed with result' in line:counts['failed_units']+=1
        if b'Traceback (most recent call last)' in line:counts['tracebacks']+=1
        if b'PermissionError:' in line:counts['permissions']+=1
        if b'NetworkError:' in line:counts['network']+=1
        if b'OperationalError:' in line:counts['database']+=1
    if proc.wait():raise SystemExit(1)
data[hour]=dict(now=now,backup=report['backup'],ssh_failures=report['hourly'],
                ssh_password_successes_24h=report['password_logins'],service=dict(counts))
work=out.with_suffix('.new')
work.write_text(json.dumps(data))
os.replace(work,out)
for item in state.glob('????-??-??.json'):
    if not item.is_symlink() and re.fullmatch('[0-9]{4}-[0-9]{2}-[0-9]{2}.json',item.name) and now-item.stat().st_mtime>90*86400:
        item.unlink()
