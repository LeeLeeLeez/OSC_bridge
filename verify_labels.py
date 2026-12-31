"""Exercise local label persistence on an isolated port, with no USB or OS clipboard access."""
import io, json, tempfile, threading, zipfile
from playwright.sync_api import sync_playwright
import bridge

bridge.PORT=19333
url=f'http://127.0.0.1:{bridge.PORT}/'
record=io.BytesIO()
with zipfile.ZipFile(record,'w') as z:
    z.writestr('wave.bin',bytes(800))
    z.writestr('metadata.json',json.dumps(dict(FORMAT='WORD',BYTEORDER='LSBF',bytes=800,
        SRATE=1000,RANGE=5,OFFSET=0,channels=[dict(TRACE=i,RANGE=5,OFFSET=0) for i in (1,2)])))

def start():
    server=bridge.Server((bridge.HOST,bridge.PORT),bridge.Handler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    return server

with tempfile.TemporaryDirectory() as profile, sync_playwright() as pw:
    def launch():
        ctx=pw.chromium.launch_persistent_context(profile,channel='msedge',headless=True)
        ctx.set_default_timeout(4500)
        ctx.route('**/screen',lambda r:r.abort())
        ctx.route('**/channels.zip',lambda r:r.fulfill(body=record.getvalue(),content_type='application/zip'))
        return ctx
    for step in (0,1):
        srv=start()
        ctx=launch()
        try:
            p=ctx.pages[0]
            p.goto(url)
            if step==0:
                p.fill('#liveLabel1','12V 输入')
                p.click('#analyzeTab')
                assert p.input_value('#channelLabel1')=='12V 输入'
                p.click('#capture')
                p.wait_for_selector('#archive:enabled')
                assert p.input_value('#channelLabel1')=='12V 输入'
                p.fill('#channelLabel2','SW 开关节点')
                assert '12V 输入' in p.inner_text('#meter')
                q=ctx.new_page()
                q.goto(url)
                assert q.input_value('#liveLabel2')=='SW 开关节点'
                q.fill('#liveLabel1','电源 A')
                p.wait_for_function("document.querySelector('#meter').innerText.includes('电源 A')")
                p.click('#liveTab')
                assert p.input_value('#liveLabel2')=='SW 开关节点'
                p.reload()
                assert p.input_value('#liveLabel1')=='电源 A'
                assert p.locator('#liveLabel1').evaluate('e=>getComputedStyle(e).fontSize')=='14px'
                p.set_viewport_size({'width':375,'height':760})
                assert p.evaluate('document.documentElement.scrollWidth<=innerWidth')
            else:
                assert p.input_value('#liveLabel1')=='电源 A'
                assert p.input_value('#liveLabel2')=='SW 开关节点'
                p.fill('#liveLabel2','')
                p.reload()
                assert not p.input_value('#channelLabel2')
                assert p.input_value('#channelLabel1')=='电源 A'
        finally:
            ctx.close()
            srv.shutdown()
            srv.server_close()
print('PASS labels, reload, tabs, browser and server restart, clearing')

