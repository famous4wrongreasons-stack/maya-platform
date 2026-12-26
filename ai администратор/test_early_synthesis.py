"""Fake the two observed batches and their elapsed wall time, never call a provider."""
from unittest.mock import patch
import json,unittest
import test_mixed_audit as fixture
import audit_fixture as fx

class Early(unittest.IsolatedAsyncioTestCase):
    asyncSetUp=fixture.MixedAudit.asyncSetUp
    answer=staticmethod(fixture.MixedAudit.answer)

    async def test_ready_after_multiple_slow_batches(self):
        import owner_agent as ag
        data=fixture.mixed_reads()[:12]
        outcomes={(name,json.dumps(a,sort_keys=True)):row for name,a,row in data}
        start=[0]
        def read(od,yc,d,owner,labels,limit,name,args,q,out,*a,**kw):
            return outcomes[name,json.dumps(args,sort_keys=True)]
        def batch(i,j):
            return dict(role='assistant',content=None,tool_calls=[dict(type='function',id='r'+str(p),
                function=dict(name=n,arguments=ag._dump(a))) for p,(n,a,_) in enumerate(data[i:j],i)])
        calls=[]
        def respond(prompt,**kw):
            calls.append(kw.get('tools') is None)
            if len(calls)==1:
                start[0]=25
                return batch(0,7)
            if len(calls)==2:
                start[0]=44
                return batch(7,12)
            return self.answer('Изменение чека дало 160 000 ₽.')
        hist=[dict(question='HISTORY_MARKER',reply='Пустой пример.')]
        with patch.object(ag,'monotonic',side_effect=lambda:start[0]),patch.object(ag,'_perform',side_effect=read), \
             patch.object(ag.llm,'provider',return_value='gemini'),patch.object(ag.llm,'complete',side_effect=respond) as model, \
             patch.object(self.od,'aliases',return_value=fx.LABELS.copy()),patch.object(self.od,'visible',side_effect=lambda s,d:s):
            result=ag._turns(self.od,None,self.d,42,dict(question=fx.PROMPT,history=hist,_py_sandbox=True,_management=True),60)
        self.assertEqual(calls,[False,False,True])
        packet=model.call_args_list[2].args[0]
        self.assertNotIn('HISTORY_MARKER',str(packet))
        self.assertEqual(len(json.loads(packet[1]['content'])['results']),12)
        self.assertIn('Изменение чека дало',result['reply'])
