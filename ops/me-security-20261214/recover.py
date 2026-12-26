from pathlib import Path
import sqlite3, io, zipfile, os, sys, json, hashlib
from contextlib import closing
from cryptography.hazmat.primitives import serialization, hashes
from cryptography.hazmat.primitives.asymmetric import padding,rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
def create_key(dest):
    if dest.exists():
        return serialization.load_pem_private_key(dest.read_bytes(),password=None)
    key=rsa.generate_private_key(public_exponent=65537,key_size=3072)
    with dest.open("xb") as f:
        f.write(key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
    return key
def verify(archive,key):
    magic=b'ME-SQLITE-01'
    buf=archive.read_bytes()
    off=len(magic)
    assert buf.startswith(magic)
    aes=key.decrypt(buf[off:off+384],padding.OAEP(mgf=padding.MGF1(hashes.SHA256()),algorithm=hashes.SHA256(),label=magic))
    pos=off+384+12
    data=AESGCM(aes).decrypt(buf[pos-12:pos],buf[pos:],buf[:pos])
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        meta=json.loads(z.read('manifest.json'))
        for name,table in [('barbershop.db','clients'),('master_push_subscriptions.sqlite3','master_push_subscriptions')]:
            entry=z.read(name)
            assert hashlib.sha256(entry).hexdigest()==meta['files'][name]
            with closing(sqlite3.connect(':memory:')) as db:
                db.execute('pragma trusted_schema=off')
                db.deserialize(entry)
                db.execute('pragma query_only=on')
                assert db.execute('PRAGMA integrity_check').fetchall()==[('ok',)]
                assert db.execute('select 1 from sqlite_master where name=? and type="table"',(table,)).fetchone()
    print('Verified both databases in memory, UTC',meta['utc'])
if __name__=='__main__':
    os.umask(0o077)
    dest=Path.home()/'.malesthetic-recovery'
    dest.mkdir(mode=0o700,exist_ok=True)
    assert not dest.is_symlink() and not (dest.stat().st_mode & 0o077)
    priv=dest/'recovery-v1.pem'
    if sys.argv[1]=='init':
        key=create_key(priv)
        pub=key.public_key().public_bytes(serialization.Encoding.PEM,serialization.PublicFormat.SubjectPublicKeyInfo)
        Path(sys.argv[2]).write_bytes(pub)
    else:verify(Path(sys.argv[1]),serialization.load_pem_private_key(priv.read_bytes(),password=None))
