from unittest.mock import AsyncMock,patch
import test_service_balances as original
from unittest import IsolatedAsyncioTestCase
import time

class Managed(IsolatedAsyncioTestCase):
    asyncSetUp=original.OwnerBalances.asyncSetUp
    ask=original.OwnerBalances.ask
    async def test_latest_and_stale(self):
        with patch.object(self.b,'_managed',side_effect=lambda name: name in ('timeweb','beget')),patch.object(self.b,'_fetch',new_callable=AsyncMock) as request:
            with self.db._db() as c:
                self.b._put(c,'beget','23.00',int(time.time()),'api')
                self.b._put(c,'timeweb','30.00',int(time.time())-740,'api')
            live,old,other=(await self.ask())['balances']['items']
            self.assertFalse(live['stale'] or live['warning'] or live['editable'])
            self.assertTrue(old['stale'] and old['warning'])
            self.assertEqual(old['amount'],'30.00')
            self.assertTrue(other['editable'])
            await self.ask(409,operation='service_balance_confirm',service='timeweb',amount='77',previous_at=old['checked_at'])
            request.assert_not_called()
