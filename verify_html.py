"""Check the exact Markdown target in Edge without touching USB or the OS clipboard."""
from pathlib import Path
import threading, io, json, struct, math, zipfile, tempfile
import bridge
from playwright.sync_api import sync_playwright

bridge.PORT=19330
with tempfile.TemporaryDirectory(dir=bridge.ROOT) as tmp, sync_playwright() as pw:
    app=bridge.ROOT
    bridge.ROOT=Path(tmp)
    for asset in ('index.html','oink-ui.css','LICENSE.oink-ui'):
        (bridge.ROOT/asset).write_bytes((app/asset).read_bytes())
    browser=pw.chromium.launch(channel='msedge',headless=True)
    ctx=browser.new_context(viewport={'width':1360,'height':840})
    ctx.add_init_script("if(navigator.clipboard)navigator.clipboard.writeText=async s=>{window.link=s}")
    tab=ctx.new_page()
    tab.set_default_timeout(6000)
    tab.on('pageerror',lambda e:print('JS:',e))
    buf=io.BytesIO()
    raw=struct.pack('<4000h',*[round(3200*math.sin(i/40+j)) for j in range(2) for i in range(2000)])
    raw=raw*2500  # 5 million total samples
    with zipfile.ZipFile(buf,'w') as z:
        z.writestr('wave.bin',raw)
        z.writestr('metadata.json',json.dumps(dict(FORMAT='WORD',BYTEORDER='LSBF',OFFSET=0,RANGE=1,SRATE=100000,bytes=len(raw),
            channels=[dict(TRACE=i+1,RANGE=1+i,OFFSET=0,POSITION=1-2*i) for i in range(2)])))
    def snapshot():
        tab.click('#share')
        tab.wait_for_function('window.link')
        return tab.evaluate('window.link').split('](')[1][:-1]
    def readings():
        tab.wait_for_timeout(200)
        return [tab.inner_text('#'+key) for key in ('meter','m4','s2','s5','m1','m3')]
    with bridge.Server((bridge.HOST,bridge.PORT),bridge.Handler) as srv:
        threading.Thread(target=srv.serve_forever,daemon=True).start()
        try:
            tab.route('**/screen',lambda r:r.abort())
            tab.goto('http://127.0.0.1:19330/')
            tab.click('#analyzeTab')
            tab.set_input_files('#pick',dict(name='test.zip',mimeType='application/zip',buffer=buf.getvalue()))
            tab.click('#zoomIn')
            tab.click('#tracks button:nth-child(2)')
            for key,x in zip(("#aMark","#bMark"),(220,500)):
                tab.click(key)
                tab.locator('#chart').click(position={'x':x,'y':60})
            tab.fill('#channelLabel1','12V 输入')
            tab.fill('#channelLabel2','开关节点 SW ⚡')
            expected=readings()
            uri=snapshot()
            print(uri,expected)
        finally:
            srv.shutdown()
    ctx.set_offline(True)
    requests=[]
    tab.on('request',lambda req:requests.append(req.url))
    tab.goto(uri)
    tab.wait_for_selector('#archive:enabled')
    assert expected==readings(),readings()
    assert tab.input_value('#channelLabel1')=='12V 输入'
    assert tab.input_value('#channelLabel2')=='开关节点 SW ⚡'
    assert tab.locator('#channelLabels').bounding_box()['x'] < tab.locator('#chart').bounding_box()['x']
    tab.fill('#channelLabel2','备用 / 关断')
    assert not tab.is_visible('#capture')
    assert tab.locator('#share').evaluate('b=>getComputedStyle(b).height')!='0px'
    tab.click('#zoomIn')
    tab.click('#tracks button:nth-child(2)')
    view=readings()
    assert view!=expected
    uri2=snapshot()
    tab.goto('about:blank')
    tab.goto(uri2)
    tab.wait_for_selector('#archive:enabled')
    assert readings()==view
    assert tab.input_value('#channelLabel2')=='备用 / 关断'
    assert tab.input_value('#channelLabel1')=='12V 输入' 
    tab.evaluate("()=>{navigator.clipboard.writeText=async()=>{throw Error('denied')}}")
    tab.click('#share')
    tab.wait_for_function("document.activeElement.id==='linkText'")
    assert uri2 in tab.input_value('#linkText')
    tab.click('#zoomIn')
    tab.click('#zoomIn')
    for name in ['archive','csv']:
        with tab.expect_download() as event:
            tab.click('#'+name)
        if name=='archive':assert event.value.path().read_bytes()==buf.getvalue()
        else:assert b'CH1_V' in event.value.path().read_bytes()
    tab.set_viewport_size({'width':390,'height':800})
    assert tab.evaluate('document.documentElement.scrollWidth<=innerWidth')
    assert not any(r.startswith('http') for r in requests),requests
    print('PASS offline',view)
    browser.close()
