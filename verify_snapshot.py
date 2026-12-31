"""Intercept clipboard writes in Edge so the operator's clipboard stays intact."""
import io, json, math, struct, zipfile, threading, base64
from pathlib import Path
from playwright.sync_api import sync_playwright
import bridge

bridge.PORT=19331
with bridge.Server((bridge.HOST,bridge.PORT),bridge.Handler) as srv, sync_playwright() as pw:
    threading.Thread(target=srv.serve_forever,daemon=True).start()
    browser=pw.chromium.launch(channel="msedge",headless=True)
    page=browser.new_page(viewport={'width':1300,'height':860})
    page.set_default_timeout(5000)
    page.on("pageerror",lambda e:print(e))
    page.add_init_script("""navigator.clipboard.write=async items=>{
        const blob=await items[0].getType('image/png')
        const img=await createImageBitmap(blob)
        window.testPNG=await new Promise(resolve=>{
            const reader=new FileReader()
            reader.onload=()=>resolve(reader.result.split(',')[1])
            reader.readAsDataURL(blob)
        })
        img.close()
    }""")
    fixture=page.screenshot()
    page.route('**/screen',lambda r:r.fulfill(body=fixture,content_type='image/png',
        headers={'X-Read-At':'2026-12-30T15:00:00.000','X-Device':'TEST,TEST,0,0'}))
    screens=[]
    page.on('request',lambda req:screens.append(req.url) if req.url.endswith('/screen') else None)
    page.goto('http://127.0.0.1:19331/')
    page.wait_for_timeout(950)
    assert not screens
    def copy():
        page.evaluate("window.testPNG=null")
        page.click('#copySnapshot')
        page.wait_for_timeout(300)
        print(page.text_content('#copyFeedback'),flush=True)
        page.wait_for_function('window.testPNG')
        return base64.b64decode(page.evaluate('window.testPNG'))
    page.click('#once')
    assert copy()==fixture
    page.wait_for_timeout(800)
    assert len(screens)==1
    assert page.locator('#pause').count()==0
    page.click('#analyzeTab')
    page.click('#liveTab')
    page.click('#usb')
    page.wait_for_selector('#once:disabled')
    page.click('#usb')
    page.wait_for_selector('#once:enabled')
    page.wait_for_timeout(3400)
    assert len(screens)==1
    page.get_by_role('button',name='获取屏幕图像').click()
    page.wait_for_selector('#once:enabled')
    assert len(screens)==2
    print('manual only:',len(screens))
    page.click('#analyzeTab')
    assert page.is_disabled('#copySnapshot')
    buf=io.BytesIO()
    raw=struct.pack('<4000h',*[round(3200*math.sin(i/40+j)) for j in range(2) for i in range(2000)])
    with zipfile.ZipFile(buf,'w') as z:
        z.writestr('wave.bin',raw)
        z.writestr('metadata.json',json.dumps(dict(FORMAT='WORD',BYTEORDER='LSBF',OFFSET=0,RANGE=1,SRATE=100000,bytes=len(raw),
            channels=[dict(TRACE=i+1,RANGE=1+i,OFFSET=0,POSITION=1-2*i) for i in range(2)])))
    page.set_input_files('#pick',dict(name='test.zip',mimeType='application/zip',buffer=buf.getvalue()))
    page.click('#zoomIn')
    chart=page.locator('#chart')
    def place(x,**opts):
        chart.click(position={'x':x,'y':100},**opts)
        page.wait_for_timeout(80)
        return page.inner_text('#m0'),page.inner_text('#m2')
    assert place(200)==('—','—')
    page.click('#aMark')
    a,_=place(240)
    a2,b=place(280)
    assert a!='—' and a!=a2 and b=='—'
    page.click('#bMark')
    _,b=place(420)
    left,b2=place(510)
    assert left==a2 and b!='—' and b!=b2
    assert place(300,modifiers=['Shift'])==(a2,b2)
    box=chart.bounding_box()
    page.mouse.move(box['x']+300,box['y']+70)
    page.mouse.down()
    for x in [350,300]:
        page.mouse.move(box['x']+x,box['y']+70)
    page.mouse.up()
    page.wait_for_timeout(80)
    assert page.inner_text('#m2')==b2
    page.click('#bMark')
    assert place(250)==(a2,b2)
    page.click('#clearMarks')
    assert place(200)==('—','—')
    page.click('#aMark')
    place(240)
    page.click('#bMark')
    place(510)
    # Moving either cursor must leave the zoomed overview unchanged.
    def overview():
        return page.locator('#overview').evaluate('c=>c.toDataURL()')
    def slide(start,end,y=100):
        box=chart.bounding_box()
        page.mouse.move(box['x']+start,box['y']+y)
        page.mouse.down()
        page.mouse.move(box['x']+end,box['y']+y,steps=6)
        page.mouse.up()
        page.wait_for_timeout(90)
    before=overview()
    old_a,old_b=page.inner_text('#m0'),page.inner_text('#m2')
    page.mouse.move(box['x']+243,box['y']+80)
    assert chart.evaluate('c=>c.style.cursor')=='ew-resize'
    slide(243,245)
    assert overview()==before
    assert page.inner_text('#m0')!=old_a and page.inner_text('#m2')==old_b
    slide(242,550)
    assert page.inner_text('#m0')!=old_a and page.inner_text('#m2')==old_b
    a3=page.inner_text('#m0')
    slide(510,320,12)
    assert overview()==before
    assert page.inner_text('#m0')==a3 and page.inner_text('#m2')!=old_b
    assert page.get_attribute('#bMark','aria-pressed')=='true'
    slide(390,410)
    assert overview()!=before
    page.fill('#channelLabel1','12Vs 输入')
    page.fill('#channelLabel2','SW 开关节点')
    out=copy()
    assert out.startswith(b'\x89PNG')
    assert len(out)>20000
    page.set_viewport_size({'width':375,'height':780})
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
    page.evaluate("()=>{navigator.clipboard.write=async()=>{throw new DOMException('blocked','NotAllowedError')}}")
    page.click('#copySnapshot')
    page.wait_for_function("document.getElementById('copyFeedback').textContent.includes('未获允许')")
    browser.close()
    srv.shutdown()
    print('PASS')
