"""Offline four-trace test of the actual worker loop and ZIP decoder, no driver."""
from pathlib import Path
import base64,struct
import bridge

src=Path('usb.ps1').read_text()
sim=r"""
$env:OSC_SERIAL="DEMO00001"
$ErrorActionPreference='Stop'
$out=[Console]::OpenStandardOutput()
$buf=New-Object byte[] 2048
$trace=3
function Select-Transfer($target){$script:trace=[int]$target}
function Query($cmd){
    if($cmd -match 'DISPLAY\?$'){return '1'}
    if($cmd -match 'VDIV\?$|RANGE\?$'){return '2'}
    if($cmd -match 'OFFSET\?$|POSITION\?$|START\?$|RECORD\?$'){return '0'}
    switch($cmd){
        '*IDN?' {return 'YOKOGAWA,DLM3024,DEMO00001,TEST'}
        ':WAVEFORM:TRACE?' {return "$trace"}
        ':WAVEFORM:FORMAT?' {return 'WORD'}
        ':WAVEFORM:BYTEORDER?' {return 'LSBF'}
        ':WAVEFORM:LENGTH?' {return '500'}
        ':WAVEFORM:END?' {return '499'}
        ':WAVEFORM:SRATE?' {return '100000'}
        ':WAVEFORM:SEND?' {
            $script:offset=0
            $script:length=1000
            $buf[0]=[byte]$trace
        }
        default {throw $cmd}
    }
}
"""
sim+=src[src.index('function Read-Channels'):src.index('# The sole setter')]
sim+=src[src.index('function Read-FullTraces'):src.index('    if([Y]::TmcInitialize')]
sim+=src[src.index('    $identity=Query'):src.index('finally{if($id')]
sim+='finally{}'
assert '[Y]::' not in sim
bridge.code=base64.b64encode(sim.encode('utf-16le')).decode()
try:
    for _ in range(2):
        m,d=bridge.decode_channels(*bridge.request('all'))
        assert m['originalTrace']==m['restoredTrace']=='3'
        assert len(d)==4000 and [c['TRACE'] for c in m['channels']]==[1,2,3,4]
        assert list(d[::1000])==[1,2,3,4]
    print('PASS 4 channels, two successive captures, original CH3 restored')
finally:
    bridge.release()
