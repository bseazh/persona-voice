"""Replay saved real evidence to measure extraction/cache, not cloud latency."""
import asyncio
import json
from pathlib import Path
import sys
from unittest.mock import AsyncMock

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'services/agent'))
from procurement_knowledge import ProcurementKnowledge, focused_content

async def main():
    source=ROOT/'BigApple输出/latency-benchmark/procurement-smart-turn-20261106-1.json'
    data=json.loads(source.read_text(encoding='utf-8'))
    rows=[]
    for repeat in (1,2):
        for entry in data['events']:
            if entry['kind']!='voice.knowledge.tool_input':continue
            query=entry['payload']['input']['query']
            result=next(e for e in data['events'] if e['kind']=='voice.knowledge.tool_output'
                        and e['payload']['tool_id']==entry['payload']['tool_id'])
            outcome=json.loads(result['payload']['output'])
            client=ProcurementKnowledge()
            client.search=AsyncMock(return_value=outcome)
            first=await client.invoke_tool(query)
            second=await client.invoke_tool(query)
            before=sum(len(r['content']) for r in outcome['results'])
            after=sum(len(r['content']) for r in json.loads(first)['results'])
            assert first==second and client.search.await_count==1
            for original,compact in zip(outcome['results'],json.loads(first)['results']):
                assert all(line in original['content'].splitlines() for line in compact['content'].splitlines())
            rows.append({'repeat':repeat,'query':query,'source_characters':before,
                'returned_characters':after,'reduction_percent':round(100*(before-after)/before,1),
                'search_calls_for_two_identical_requests':client.search.await_count})
    print(json.dumps({'mode':'offline_saved_evidence_replay','cloud_latency_measured':False,'rows':rows},ensure_ascii=False,indent=2))

if __name__=='__main__':asyncio.run(main())
