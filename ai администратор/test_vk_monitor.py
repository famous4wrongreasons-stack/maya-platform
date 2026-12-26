"""Offline worker lifecycle checks with a simulated clock."""
import asyncio
import unittest
from unittest.mock import patch
import test_club_acceptance as base
base._ensure_test_config()
import ad_performance as p


class Monitor(unittest.IsolatedAsyncioTestCase):
    async def test_morning_job_independent_and_timer_stops(self):
        seen=[]
        parked=asyncio.Event()
        complete=asyncio.Event()
        async def delay(seconds):
            seen.append(seconds)
            if seconds==55:
                await parked.wait()
            if seconds==300 and seen.count(300)==2:
                complete.set()
                await parked.wait()
        async def inline(fn):
            return fn()
        with patch.object(p.asyncio,'sleep',delay), patch.object(p.asyncio,'to_thread',inline), \
             patch.object(p.ads,'maintain_vk',side_effect=['missing','current']) as check, \
             patch.object(p.ads,'http',side_effect=AssertionError('network')) as network:
            job=p.monitor(None,None)(None)
            await job.__anext__()
            try:
                await asyncio.wait_for(complete.wait(),1)
            finally:
                await job.aclose()
            self.assertEqual(check.call_count,2)
            network.assert_not_called()
            self.assertEqual([s for s in seen if s!=55],[35,300,300])
            self.assertFalse(any('monitor.<locals>' in t.get_coro().__qualname__
                                 for t in asyncio.all_tasks() if not t.done()))
