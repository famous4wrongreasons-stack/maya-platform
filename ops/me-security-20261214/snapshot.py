"""Private SQLite backups. Encrypt before writing outside the private runtime directory."""
from pathlib import Path
from contextlib import closing
import datetime as dt, hashlib, io, json, os, re, shutil, sqlite3, tempfile, zipfile
from cryptography.hazmat.primitives import serialization, hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
BASE = Path('/opt/barbershop-bot')
DEST = Path('/var/lib/malesthetic-snapshots')
KEY = Path('/etc/malesthetic-snapshots/recipient.pem')
MAGIC = b'ME-SQLITE-01'
NAMES = ('barbershop.db','master_push_subscriptions.sqlite3')
def snapshot():
    os.umask(0o077)
    when=dt.datetime.now(dt.timezone.utc)
    stamp=when.strftime('%Y%m%dT%H%M%SZ')
    pub=serialization.load_pem_public_key(KEY.read_bytes())
    if not isinstance(pub,rsa.RSAPublicKey) or pub.key_size!=3072:
        raise ValueError('Invalid backup recipient')
    if shutil.disk_usage(DEST).free < 1024**3:
        raise RuntimeError('Low free space')
    archive=io.BytesIO()
    manifest={'utc':stamp,'files':{}}
    with tempfile.TemporaryDirectory(dir='/run/malesthetic-snapshots') as tmp, zipfile.ZipFile(archive,'w',compression=zipfile.ZIP_DEFLATED) as z:
        for name in NAMES:
            src=BASE/name
            if not src.is_file() or src.is_symlink():raise RuntimeError('Bad SQLite input')
            dst=Path(tmp)/name
            with closing(sqlite3.connect(src.as_uri()+'?mode=ro',uri=True,timeout=8)) as a, closing(sqlite3.connect(dst)) as b:
                a.execute('PRAGMA query_only=ON')
                a.backup(b,pages=128,sleep=.1)
                b.execute('PRAGMA journal_mode=DELETE')
                if b.execute('PRAGMA integrity_check').fetchall()!=[('ok',)]:raise RuntimeError('SQLite integrity')
            payload=dst.read_bytes()
            manifest['files'][name]=hashlib.sha256(payload).hexdigest()
            z.writestr(name,payload)
        z.writestr('manifest.json',json.dumps(manifest))
    key=AESGCM.generate_key(bit_length=256)
    nonce=os.urandom(12)
    wrapped=pub.encrypt(key,padding.OAEP(mgf=padding.MGF1(hashes.SHA256()),algorithm=hashes.SHA256(),label=MAGIC))
    head=MAGIC+wrapped+nonce
    encrypted=AESGCM(key).encrypt(nonce,archive.getvalue(),head)
    outfile=DEST/('db-'+stamp+'.meb')
    with tempfile.NamedTemporaryFile(dir=DEST,delete=False) as f:
        f.write(head+encrypted)
        f.flush();os.fsync(f.fileno())
    os.replace(f.name,outfile)
    # Only our generated files rotate. Six-hourly for a week, one per day for a month.
    seen=set()
    for old in sorted(DEST.glob('db-*.meb'),reverse=True):
        if old.is_symlink() or not re.fullmatch(r'db-\d{8}T\d{6}Z\.meb',old.name):continue
        t=dt.datetime.strptime(old.stem[3:],'%Y%m%dT%H%M%SZ').replace(tzinfo=dt.timezone.utc)
        if (when-t).days>30 or ((when-t).days>=7 and t.date() in seen):old.unlink()
        seen.add(t.date())
    print('Backup encrypted, two integrity checks OK')
if __name__=='__main__':snapshot()
