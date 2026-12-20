import os,sys,re,json,time,hmac,hashlib,base64,urllib.request
NL=chr(10)
STATE=os.environ.get('NOTIFY_STATE','/app/data/notify_state.json')
PAT=r'^\s+(\w+)\s+linked=(\d+)\s+already-correct=(\d+)\s+no-match=(\d+)\s+other=(\d+)'

def load():
    try:
        return json.load(open(STATE))
    except Exception:
        return {}

def save(s):
    try:
        json.dump(s,open(STATE,'w'))
    except Exception:
        pass

def post(url,body,hdr=None):
    h={'Content-Type':'application/json'}
    h.update(hdr or {})
    req=urllib.request.Request(url,json.dumps(body).encode(),h)
    with urllib.request.urlopen(req,timeout=15) as r:
        return r.status,r.read(500).decode('utf-8','replace')

def feishu(text):
    url=os.environ.get('FEISHU_WEBHOOK_URL')
    if not url:
        return 'feishu:skip'
    body={'msg_type':'text','content':{'text':text}}
    sec=os.environ.get('FEISHU_WEBHOOK_SECRET')
    if sec:
        ts=str(int(time.time()))
        body['timestamp']=ts
        body['sign']=base64.b64encode(hmac.new((ts+NL+sec).encode(),digestmod=hashlib.sha256).digest()).decode()
    try:
        st,txt=post(url,body)
        d=json.loads(txt)
        return 'feishu:%s code=%s'%(st,d.get('code',d.get('StatusCode')))
    except Exception as e:
        return 'feishu:error '+type(e).__name__

def telegram(text):
    q=os.environ.get('TG_QUEUE_FILE')
    if not q:
        return 'telegram:skip'
    try:
        if os.path.exists(q) and os.path.getsize(q)>204800:
            return 'telegram:error queue-full'
        line=json.dumps({'ts':int(time.time()),'text':text},ensure_ascii=True)
        with open(q,'a',encoding='utf-8') as f:
            f.write(line+NL)
        return 'telegram:queued'
    except Exception as e:
        return 'telegram:error '+type(e).__name__

def main():
    log=open(sys.argv[1],encoding='utf-8',errors='replace').read() if len(sys.argv)>1 else ''
    rc=int(sys.argv[2]) if len(sys.argv)>2 else -1
    rows=re.findall(PAT,log,re.M)
    ls=log.split(NL)
    detail=[l.strip()[:160] for l in ls if re.match(r'^\s+(Garmin|Stryd|Runalyze|Intervals)\s+\[',l)]
    warn=[l.strip()[:160] for l in ls if re.search(r'expired|Traceback|Error|failed',l,re.I)][:5]
    linked=sum(int(r[1]) for r in rows)
    okrun=bool(rows) or ('Nothing to sync' in log)
    failed=(rc!=0) or (not okrun) or any(('Traceback' in w) or ('expired' in w.lower()) for w in warn)
    missing = sorted(line for line in detail if re.search(
        r'\] (?:no-uuid|no-id|no-runalyze-equipment|no-intervals-gear):', line
    ))
    missing_sig = hashlib.sha256(NL.join(missing).encode()).hexdigest()
    st=load()
    now=time.strftime('%Y-%m-%d %H:%M:%S',time.gmtime(time.time()+28800))
    today=now[:10]
    sig=str(rc)+'|'+'|'.join(warn[:2])
    if not failed and not missing and 'missing_sig' in st:
        st.pop('missing_sig', None)
        st.pop('missing_ts', None)
        save(st)
    if failed:
        if st.get('fail_sig')==sig and time.time()-st.get('fail_ts',0)<21600:
            print('notify: repeat failure suppressed')
            return
        kind='失败/需处理'
    elif missing:
        if (not linked and st.get('missing_sig') == missing_sig
                and time.time() - st.get('missing_ts', 0) < 21600):
            print('notify: repeat missing equipment suppressed')
            return
        kind = '部分同步成功，装备待匹配' if linked else '装备待匹配'
    elif linked:
        kind='有同步改动'
    elif detail:
        kind='同步提示'
    elif st.get('hb')!=today:
        kind='每日心跳(无改动)'
    else:
        print('notify: nothing to send')
        return
    lines=['GearSync '+kind+'  '+now+' (Asia/Shanghai)','退出码: '+str(rc)]
    lines+=['%s linked=%s already=%s no-match=%s other=%s'%(r[0],r[1],r[2],r[3],r[4]) for r in rows]
    lines+=(missing + [line for line in detail if line not in missing])[:8]
    if failed or warn:
        lines+=['注意: '+w for w in warn]
    text=NL.join(lines)
    res=[feishu(text),telegram(text)]
    print('notify:',' ; '.join(res))
    ok=any(r.startswith('feishu:200 code=0') or r.startswith('telegram:queued') for r in res)
    if ok:
        if failed:
            st['fail_sig']=sig
            st['fail_ts']=time.time()
        else:
            st.pop('fail_sig',None)
            if missing:
                st['missing_sig'] = missing_sig
                st['missing_ts'] = time.time()
            else:
                st['hb']=today
        save(st)

try:
    main()
except Exception as e:
    print('notify error',type(e).__name__)
