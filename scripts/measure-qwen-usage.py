"""One 60-second real-provider replay per route; no telephone or production changes."""
import argparse, asyncio, base64, json, os, re, subprocess, time, wave
from pathlib import Path
import aiohttp, dashscope
from dotenv import load_dotenv

ROOT=Path(__file__).resolve().parents[1]
load_dotenv(ROOT/'.env')
OUT=ROOT/'BigApple输出/qwen-usage'
OUT.mkdir(parents=True,exist_ok=True)
parser=argparse.ArgumentParser()
parser.add_argument('--pipeline-only',action='store_true')
parser.add_argument('--run-id',default='measured')
parser.add_argument('--asr-from',type=Path)
args=parser.parse_args()
if not re.fullmatch(r'[a-zA-Z0-9_-]+',args.run_id):raise SystemExit('Invalid run ID')
TARGET=OUT/(args.run_id+'.json')
if TARGET.exists(): raise SystemExit('Existing measurement: refusing duplicate paid run')
pcm=subprocess.check_output(['ffmpeg','-v','error','-i',str(ROOT/'BigApple输出/qwen-validation/asr-reference.wav'),'-f','s16le','-ar','16000','-ac','1','pipe:1'])
assert len(pcm)<20*32000
audio=b''.join(pcm+bytes(20*32000-len(pcm)) for _ in range(3))
report={'input_seconds':60,'utterances':3,'fixture_seconds':len(pcm)/32000,'phone_call':False,'realtime':{},'asr':{},'tts':[]}
if args.pipeline_only:
    source=json.loads((OUT/'measured.json').read_text(encoding='utf-8'))
    texts=source['realtime']['texts']
    assert len(texts)==3 and all(texts)
    report['tts_text_source']='Previous measured.json realtime texts; no realtime call this run'
def save(): TARGET.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
def usage_event(e):
    return {'event':e.get('header',{}).get('event'),'usage':e.get('payload',{}).get('usage')}

async def realtime():
    r=report['realtime'];r.update(model='qwen-audio-3.1-realtime-flash',responses=[],output_bytes=0)
    url='wss://ws-kc0oqyijpss62nix.cn-beijing.maas.aliyuncs.com/api-ws/v1/realtime?model='+r['model']
    async with aiohttp.ClientSession() as client:
        async with client.ws_connect(url,headers={'Authorization':'Bearer '+os.environ['DASHSCOPE_API_KEY']}) as ws:
            await ws.send_json({'type':'session.update','session':{'modalities':['text','audio'],'voice':'longanqian','instructions':'请简短回答，每次一到两句话。','turn_detection':{'type':'server_vad','threshold':.5,'silence_duration_ms':500}}})
            async def receive():
                async for msg in ws:
                    if msg.type!=aiohttp.WSMsgType.TEXT: continue
                    e=json.loads(msg.data);t=e.get('type')
                    if t=='error':r.setdefault('errors',[]).append(e.get('error',{}).get('code'));save()
                    if t=='response.audio.delta':r['output_bytes']+=len(base64.b64decode(e['delta']))
                    if t=='response.audio_transcript.done':r.setdefault('texts',[]).append(e.get('transcript',''))
                    if t=='response.done':
                        a=e['response'];r['responses'].append({'id':a.get('id'),'status':a.get('status'),'usage':a.get('usage')});save()
            task=asyncio.create_task(receive());await asyncio.sleep(1)
            start=time.monotonic()
            for off in range(0,len(audio),3200):
                await ws.send_json({'type':'input_audio_buffer.append','audio':base64.b64encode(audio[off:off+3200]).decode()})
                await asyncio.sleep(max(0,start+(off+3200)/32000-time.monotonic()))
            r['input_window_seconds']=time.monotonic()-start
            await asyncio.sleep(2);await ws.close();await task
    save()

def pipeline():
    client=dashscope.Client(api_key=os.environ['DASHSCOPE_API_KEY'],workspace=os.getenv('DASHSCOPE_WORKSPACE',''),region='cn-beijing',timeout=90)
    if args.asr_from:
        previous=json.loads(args.asr_from.read_text(encoding='utf-8'))
        assert previous['asr'].get('usage') and len(previous['asr'].get('final_transcripts',[]))==3 and not previous['asr'].get('error_type')
        report['asr']=previous['asr']
        report['asr_source']=args.asr_from.name
        synthesize(client)
        client.close()
        return
    r=report['asr'];r.update(model='qwen-audio-3.1-asr-flash-streaming',usage_events=[])
    s=client.audio.asr.recognize(model=r['model'],format='pcm',sample_rate=16000,timeout=90)
    import threading
    s.start()
    def recv():
        try:
            for e in s.events():
                if e.get('payload',{}).get('usage') is not None:r['usage_events'].append(usage_event(e))
                sentence=e.get('payload',{}).get('output',{}).get('sentence') or {}
                if sentence.get('text') and sentence.get('sentence_end'):
                    r.setdefault('final_transcripts',[]).append(sentence['text'])
        except Exception as ex:r['error_type']=type(ex).__name__
    t=threading.Thread(target=recv);t.start();start=time.monotonic()
    try:
        for off in range(0,len(audio),3200):
            s.send_audio_frame(audio[off:off+3200]);time.sleep(max(0,start+(off+3200)/32000-time.monotonic()))
        s.stop();t.join(25)
        if t.is_alive():raise TimeoutError('ASR reader did not finish')
        r.update(request_id=s.request_id,usage=s.usage,input_window_seconds=time.monotonic()-start)
    finally:s.close();t.join(5);save()
    assert not r.get('error_type') and r['usage'] and any(e['event']=='task-finished' for e in r['usage_events'])
    synthesize(client)
    client.close()

def synthesize(client):
    for index,text in enumerate(texts if args.pipeline_only else report['realtime'].get('texts',[]),1):
        a={'model':'qwen-audio-3.1-tts-flash','text':text,'usage_events':[],'output_bytes':0};report['tts'].append(a)
        chunks=[]
        with client.audio.tts.connect(model=a['model'],voice='longanhuan_v3.1',format='pcm',sample_rate=24000,timeout=30) as s:
            s.send_text(text);s.stop()
            for e in s.events():
                if isinstance(e,bytes):a['output_bytes']+=len(e);chunks.append(e)
                elif e.get('payload',{}).get('usage') is not None:a['usage_events'].append(usage_event(e))
            a['usage']=s.usage
        assert a['usage'] and a['output_bytes']>0 and any(e['event']=='task-finished' for e in a['usage_events'])
        audio_path=OUT/(args.run_id+'-tts-'+str(index)+'.wav')
        with wave.open(str(audio_path),'wb') as wav:
            wav.setnchannels(1);wav.setsampwidth(2);wav.setframerate(24000);wav.writeframes(b''.join(chunks))
        a['audio_file']=audio_path.name
        save()

try:
    if not args.pipeline_only:asyncio.run(realtime())
    pipeline();report['completed']=True
except Exception as e:
    report['error_type']=type(e).__name__
finally:save()
print(json.dumps(report,ensure_ascii=False,indent=2))
