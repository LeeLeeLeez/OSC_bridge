"""Run with XWirepuller disconnected and bridge stopped."""
import io, json, threading, zipfile, urllib.request, concurrent.futures
import bridge as b
from playwright.sync_api import sync_playwright

def get(path):
    with urllib.request.urlopen(b.URL+path,timeout=30) as r:
        return r.read()

with b.Server((b.HOST,b.PORT),b.Handler) as server:
    thread=threading.Thread(target=server.serve_forever,daemon=True)
    thread.start()
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(channel='msedge',headless=True)
            page=browser.new_page(viewport={'width':1280,'height':840})
            page.set_default_timeout(15000)
            page.on('pageerror',lambda e:print(e))
            page.goto(b.URL)


            page.click('#once')
            page.wait_for_selector('#state.live')
            print(page.locator('#once').evaluate('e=>getComputedStyle(e).backgroundColor'))
            page.screenshot(path='preview.png')
            with concurrent.futures.ThreadPoolExecutor(3) as pool:
                a,c,w=pool.map(get,['/screen','/screen','/wave.zip'])
                assert a==c and a.startswith(b'\x89PNG')
                z=zipfile.ZipFile(io.BytesIO(w))
                print(json.loads(z.read('metadata.json')),z.testzip())
            stamp=page.inner_text('#stamp')
            page.wait_for_timeout(900)
            assert page.inner_text('#stamp')==stamp
            with page.expect_download() as dl:
                page.click('#save')
            assert dl.value.path().stat().st_size>100
            page.set_viewport_size({'width':375,'height':760})
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
            page.click('#usb')
            page.get_by_text('连接 USB',exact=True).wait_for()
            assert b.worker is None
            try:
                get('/screen')
                raise AssertionError()
            except urllib.error.HTTPError as exc:
                assert exc.code==503
            page.click('#usb')
            page.wait_for_selector('#once:enabled')
            with page.expect_download() as dl:
                page.click('#wave')
            assert zipfile.is_zipfile(dl.value.path())
            page.on('dialog',lambda dialog:dialog.accept())
            page.click('#quit')
            page.get_by_text('服务已退出',exact=True).wait_for()
            browser.close()
            print('PASS')
    finally:
        server.shutdown()
        with b.lock:
            b.release()


