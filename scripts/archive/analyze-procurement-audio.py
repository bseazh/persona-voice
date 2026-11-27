"""Transcribe user-supplied procurement recording, retaining private chunk evidence."""
import asyncio,base64,io,json,os,subprocess,wave
from pathlib import Path
import aiohttp
from dotenv import load_dotenv
ROOT=Path(__file__).resolve().parents[1]
load_dotenv(ROOT/'.env')
SOURCE=Path('/Users/Apple/Library/Containers/com.tencent.xinWeChat/Data/Documents/xwechat_files/wxid_ivkpnqrokku622_fb25/msg/file/2026-11/10月21日.m4a')
OUT=ROOT/'BigApple输出/采购案例分析'
OUT.mkdir(parents=True,exist_ok=True)
duration=2710.72
async def main():
    limit=asyncio.Semaphore(4)
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=150)) as client:
        async def chunk(i):
            target=OUT/f'chunk-{i:03d}.json'
            if target.exists():return
            async with limit:
                start=i*60;length=min(62,duration-start)
                proc=await asyncio.create_subprocess_exec('ffmpeg','-v','error','-ss',str(start),'-t',str(length),'-i',str(SOURCE),'-f','s16le','-ar','16000','-ac','1','pipe:1',stdout=asyncio.subprocess.PIPE)
                pcm,_=await proc.communicate()
                assert proc.returncode==0
                out=io.BytesIO()
                with wave.open(out,'wb') as w:
                    w.setnchannels(1);w.setsampwidth(2);w.setframerate(16000);w.writeframes(pcm)
                body={'model':'mimo-v2.5-asr','messages':[{'role':'user','content':[{'type':'input_audio','input_audio':{'data':'data:audio/wav;base64,'+base64.b64encode(out.getvalue()).decode()}}]}],'asr_options':{'language':'zh'},'stream':False}
                try:
                    async with client.post('https://api.xiaomimimo.com/v1/chat/completions',json=body,headers={'Authorization':'Bearer '+os.environ['MIMO_API_KEY']}) as r:
                        if r.status!=200:raise RuntimeError('HTTP '+str(r.status))
                        d=await r.json()
                    c=d['choices'][0]
                    assert c['finish_reason']=='stop'
                    target.write_text(json.dumps({'start':start,'seconds':length,'text':c['message']['content'],'usage':d.get('usage'),'request_id':d.get('id')},ensure_ascii=False,indent=2),encoding='utf-8')
                    print('completed',i,flush=True)
                except Exception as e:print('failed',i,type(e).__name__,flush=True)
        await asyncio.gather(*(chunk(i) for i in range(46)))
    lines=['# 采购案例原始机器转录','', 'MiMo ASR；每段约一分钟，段间重叠两秒。未做说话人分离；型号、数字须回听确认。','']
    for i in range(46):
        p=OUT/f'chunk-{i:03d}.json';lines+= [f'## {i:02d}:00','',json.loads(p.read_text(encoding='utf-8'))['text'] if p.exists() else '【转录失败，待补】','']
    (OUT/'原始转录.md').write_text('\n'.join(lines),encoding='utf-8')
asyncio.run(main())
