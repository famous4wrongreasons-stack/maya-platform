"""All responses are fake. No keys or external connections in these tests."""
import tempfile,unittest,sys,os,base64
from unittest.mock import patch
from pathlib import Path
from types import SimpleNamespace
import ad_cabinets as a

class Sessions(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.session=self.root/'vk-session.enc'
        self.data={'client_id':'test','client_secret':'fixture-secret'}
        self.now=1700000000
        self.http=unittest.mock.Mock()
        self.http.return_value={'access_token':'demo-access','refresh_token':'demo-refresh','expires_in':86400}
        for x in (patch.object(a,'VAULT',self.root),patch.object(a,'http',self.http),
                  patch.object(a.time,'time',lambda:self.now),
                  patch.dict(sys.modules,config=SimpleNamespace(PII_ENCRYPTION_KEY=base64.urlsafe_b64encode(b'L'*32)))):
            x.start()
            self.addCleanup(x.stop)
    def current(self):return a.get_token('vk',self.data,initial=True)
    def test_rotation_and_reuse(self):
        self.assertEqual(self.current(),'demo-access')
        self.assertEqual(0o600,self.session.stat().st_mode&0o777)
        for substring in [b'demo-access',b'demo-refresh',b'fixture-secret']:
            self.assertNotIn(substring,self.session.read_bytes())
        self.assertEqual(self.current(),'demo-access')
        self.assertEqual(1,self.http.call_count)
        self.now+=86400
        self.http.return_value={'access_token':'new-access','refresh_token':'new-refresh','expires_in':'86400'}
        self.assertEqual(self.current(),'new-access')
        self.assertEqual(self.http.call_args.kwargs['data'],dict(self.data,grant_type='refresh_token',refresh_token='demo-refresh'))
        self.assertEqual(self.current(),'new-access')
        self.assertEqual(2,self.http.call_count)
        self.now+=86400
        self.assertEqual(self.current(),'new-access')
        self.assertEqual(self.http.call_args.kwargs['data']['refresh_token'],'new-refresh')
    def test_denial_preserves_prior(self):
        self.current()
        original=self.session.read_bytes()
        self.now+=86400
        self.http.side_effect=a.Failure('forbidden')
        with self.assertRaisesRegex(a.Failure,'forbidden'):self.current()
        self.assertEqual(2,self.http.call_count)
        with self.assertRaisesRegex(a.Failure,'rejected'):self.current()
        self.assertEqual(a.maintain_vk(),'rejected')
        self.assertEqual(2,self.http.call_count)
        self.assertNotIn(b'demo-refresh',self.session.read_bytes())
    def test_direct_is_independent(self):
        self.assertEqual(a.get_token('direct',{'token':'fixture'}),'fixture')
        self.http.assert_not_called()
        self.assertFalse(self.session.exists())
    def test_integrity(self):
        self.current()
        self.session.write_bytes(b'broken')
        with self.assertRaisesRegex(a.Failure,'storage'):self.current()
        self.assertEqual(1,self.http.call_count)
    def test_changed_access(self):
        self.current()
        self.data['client_id']='other'
        with self.assertRaisesRegex(a.Failure,'storage'):self.current()
        self.assertEqual(1,self.http.call_count)
    def test_mutex(self):
        import fcntl
        self.current()
        with self.session.with_suffix('.lock').open('r+') as f:
            fcntl.flock(f,fcntl.LOCK_EX)
            with self.assertRaisesRegex(a.Failure,'limited'):self.current()
            self.assertEqual(1,self.http.call_count)
    def test_missing_refresh(self):
        del self.http.return_value['refresh_token']
        self.current()
        self.now+=86400
        with self.assertRaisesRegex(a.Failure,'rejected'):self.current()
        self.assertEqual(1,self.http.call_count)

    def test_no_implicit_first_grant(self):
        self.assertEqual(a.maintain_vk(),'missing')
        with self.assertRaisesRegex(a.Failure,'rejected'):a.get_token('vk',self.data)
        self.http.assert_not_called()
    def test_session_kept_across_module_restart(self):
        import importlib.util
        self.current()
        spec=importlib.util.spec_from_file_location('fresh_ads',a.__file__)
        other=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(other)
        with patch.object(other,'VAULT',self.root),patch.object(other,'http',side_effect=AssertionError('grant repeated')):
            self.assertEqual(other.get_token('vk',self.data),'demo-access')
    def test_scheduled(self):
        a.store_new('vk',self.data)
        self.current()
        self.assertEqual(a.maintain_vk(),'current')
        self.assertEqual(self.http.call_count,1)
        self.now+=86400-1600
        self.assertEqual(a.maintain_vk(),'checked')
        self.assertEqual(self.http.call_count,2)
        self.assertEqual(self.http.call_args.kwargs['data']['grant_type'],'refresh_token')
        self.assertEqual(a.maintain_vk(),'current')
        self.assertEqual(self.http.call_count,2)
    def test_cooldown(self):
        self.current()
        self.now+=86400-1400
        self.http.side_effect=a.Failure('limited')
        for _ in range(4):self.assertEqual(self.current(),'demo-access')
        self.assertEqual(self.http.call_count,2)
        self.now+=301
        self.http.side_effect=None
        self.current()
        self.assertEqual(self.http.call_count,3)
        self.assertEqual(self.http.call_args.kwargs['data']['grant_type'],'refresh_token')
    def test_error_classification(self):
        self.assertEqual(a._grant_error(403,b'{"error":{"code":"token_limit_exceeded"}}'),'vk_token_limit')
        self.assertEqual(a._grant_error(403,b'{"error":"access_denied"}'),'forbidden')
        self.assertEqual(a._grant_error(403,b'<html>'),'forbidden')
        self.assertEqual(a._grant_error(401,b'{"error":"invalid_client"}'),'rejected')
