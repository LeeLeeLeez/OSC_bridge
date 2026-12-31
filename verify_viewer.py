from playwright.sync_api import sync_playwright
import os, io, zipfile, json, struct
with sync_playwright() as p:
    browser=p.chromium.launch(channel="msedge",headless=True)
    tab=browser.new_page(viewport={"width":1360,"height":850})
    tab.set_default_timeout(12000)
    errors=[]
    tab.on("pageerror", lambda e:errors.append(str(e)))
    tab.goto(os.getenv("TEST_URL","http://127.0.0.1:19324/"))
    tab.click("#analyzeTab")
    tab.click("#capture")
    tab.wait_for_function("document.getElementById('s5').textContent!='—'")
    print(tab.inner_text('#analysis'))
    box=tab.locator('#chart').bounding_box()
    for key,f in zip(("#aMark","#bMark"),[.43,.65]):
        tab.click(key)
        tab.mouse.click(box['x']+box['width']*f,box['y']+80)
    tab.wait_for_timeout(220)
    tab.screenshot(path='viewer-preview.png')
    with tab.expect_download() as z:
        tab.click('#archive')
    before=tab.inner_text('#s5')
    for i in range(4):tab.click('#zoomIn')
    with tab.expect_download() as csv:
        tab.click('#csv')
    assert csv.value.path().stat().st_size>50
    tab.set_input_files('#pick',str(z.value.path()))
    tab.wait_for_function("v=>document.getElementById('s5').textContent===v",arg=before)
    def test_record():
        buf=io.BytesIO()
        with zipfile.ZipFile(buf,'w') as file:
            file.writestr('wave.bin',struct.pack('>101h',*range(101)))
            file.writestr('metadata.json',json.dumps(dict(SRATE=1000,RANGE=5,OFFSET=0,TRACE='1',FORMAT='WORD',BYTEORDER='MSBF',bytes=202)))
        return dict(name='test.zip',mimeType='application/zip',buffer=buf.getvalue())
    tab.set_input_files('#pick',test_record())
    tab.wait_for_function("document.getElementById('s5').textContent==='101'")
    assert tab.inner_text('#s3')=='78.125 mV' and tab.inner_text('#s2')=='156.25 mV'
    for key,f in zip(("#aMark","#bMark"),[.25,.75]):
        tab.click(key)
        tab.mouse.click(box['x']+86+(box['width']-101)*f,box['y']+40)
    tab.wait_for_timeout(120)
    print(tab.inner_text('#m4'),tab.inner_text('#m6'),errors)
    assert tab.inner_text('#m6')=='20 Hz'
    import bridge
    packet=struct.pack('<HQ',4,42)
    for ch in [3,1,0,2]:
        packet+=struct.pack('<I8xI',ch,101)+struct.pack('<101h',*[i*(32-ch) for i in range(101)])
    channels=[dict(TRACE=i+1,RANGE=2**i,OFFSET=i,POSITION=i-2) for i in range(4)]
    meta,raw=bridge.decode_channels(dict(channels=channels,packet='ALL',SRATE=1000,RANGE=1,OFFSET=0),packet)
    assert meta['acquisition']=='42'
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,'w') as file:
        file.writestr('wave.bin',raw)
        file.writestr('metadata.json',json.dumps(meta))
    tab.set_input_files('#pick',dict(name='4ch-test.zip',mimeType='application/zip',buffer=buf.getvalue()))
    tab.wait_for_selector('#tracks button:nth-child(5)')
    tab.click('#tracks button:nth-child(4)')
    tab.wait_for_timeout(150)
    assert tab.inner_text('#s0')=='3 V' and tab.inner_text('#s1')=='10.25 V'
    tab.click('#tracks button:nth-child(5)')
    with tab.expect_download() as out:
        tab.click('#csv')
    assert out.value.path().read_text().splitlines()[-1]=='0.1,3200,1,3100,2.9375,3000,5.75,2900,10.25'
    tab.click('#tracks button:nth-child(4)')
    assert 'CH1' in tab.inner_text('#meter')
    tab.set_viewport_size({'width':380,'height':765})
    tab.wait_for_timeout(140)
    assert tab.evaluate("document.documentElement.scrollWidth<=innerWidth")
    tab.click('#liveTab')
    tab.wait_for_selector('#once:enabled')
    assert not errors
    browser.close()
