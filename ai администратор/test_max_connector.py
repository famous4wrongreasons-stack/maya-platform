from pathlib import Path
from types import SimpleNamespace
import os,sys,tempfile,unittest
from unittest.mock import patch
import max_connector as mc
import max_login as ml

TOKEN = "dummy-"*6
USER = {"first_name":"Мужская Эстетика","username":"barber_test_bot","is_bot":True}
EMPTY = {"subscriptions":[]}
LIVE = {"subscriptions":[{"url":mc.HOOK,"update_types":list(mc.KINDS)}]}


sys.modules["config"] = SimpleNamespace(PII_ENCRYPTION_KEY=mc.base64.urlsafe_b64encode(bytes(32)))

class Connector(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for ctx in [patch.object(mc,"VAULT", Path(tmp.name)/"vault"),
                    patch.dict(os.environ, {"MAYA_MAX_LOGIN_ENABLED":"1","MAYA_MAX_SOURCE":"vault"},clear=True)]:
            ctx.start()
            self.addCleanup(ctx.stop)

    def setup_bot(self):
        with patch.object(mc,"call",side_effect=[USER,EMPTY]) as api:
            self.assertEqual(mc.connect(TOKEN.encode()),"checked")
            self.assertEqual([c.args[1] for c in api.call_args_list],["/me","/subscriptions"])
        return mc.read()

    def test_invalid_inputs(self):
        with patch.object(mc,"call") as api:
            for raw in (b"",b"test",b"x"*1025,(TOKEN+"\n").encode()):
                self.assertEqual(mc.connect(raw),"invalid")
            api.assert_not_called()
        for bad in (dict(USER,first_name="Иной"),dict(USER,is_bot=False),dict(USER,username="u?bot")):
            with patch.object(mc,"call",return_value=bad),self.assertRaises(mc.Problem):
                mc.connect(TOKEN.encode())
        self.assertFalse(mc.VAULT.exists())

    def test_conflict(self):
        with patch.object(mc,"call",side_effect=[USER,LIVE]):
            self.assertEqual(mc.connect(TOKEN.encode()),"busy")
        self.assertFalse(mc.VAULT.exists())

    def test_sealed_read_once(self):
        stored = self.setup_bot()
        self.assertEqual(mc.VAULT.stat().st_mode&0o777,0o600)
        for x in stored:
            self.assertNotIn(x.encode(),mc.VAULT.read_bytes())
        self.assertEqual(mc.connect(TOKEN.encode()),"checked")
        self.assertEqual(mc.connect(b"x"*36),"exists")
        with patch.object(mc,"tls"):
            self.assertEqual(ml.settings(),stored)
            mc.VAULT.chmod(0o644)
            self.assertIsNone(ml.settings())
            mc.VAULT.chmod(0o600)
            mc.VAULT.write_bytes(b"x"*20)
            self.assertIsNone(ml.settings())

    def test_activation(self):
        name,token,secret = self.setup_bot()
        with patch.object(mc,"call",side_effect=[USER,EMPTY,{"success":True},LIVE]) as api:
            self.assertEqual(mc.run("activate"),"active")
            self.assertEqual(api.call_args_list[2].args,(token,"/subscriptions",dict(url=mc.HOOK,secret=secret,update_types=list(mc.KINDS))))
        with patch.object(mc,"call",side_effect=[USER,LIVE]) as api:
            self.assertEqual(mc.run("activate"),"busy")
            self.assertEqual(api.call_count,2)
        with patch.object(mc,"call",side_effect=[USER,EMPTY,TimeoutError(),EMPTY]):
            self.assertEqual(mc.run("activate"),"unconfirmed")

    def test_untrusted_cert_rejected(self):
        self.setup_bot()
        with patch.object(mc,"CA",mc.VAULT):
            self.assertIsNone(ml.settings())

    def test_foreign_subscription(self):
        self.setup_bot()
        with patch.object(mc,"call",side_effect=[USER,{"subscriptions":[dict(url="https://example.invalid",update_types=list(mc.KINDS))]}]):
            self.assertEqual(mc.run("verify"),"unconfirmed")

