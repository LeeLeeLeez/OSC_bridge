$ProgressPreference="SilentlyContinue"
$ErrorActionPreference="Stop"
$d="D:\Program Files (x86)\Yokogawa\Xwirepuller"
$env:Path=$d+";"+$env:Path
Add-Type -TypeDefinition '
using System.Runtime.InteropServices;
public class Y {
[DllImport("tmctl.dll")] public static extern int TmcSearchDevices(int w,[Out] byte[] b,int len,out int size,int option);
[DllImport("tmctl.dll")] public static extern int TmcInitialize(int w,string sn,out int id);
[DllImport("tmctl.dll")] public static extern int TmcFinish(int id);
[DllImport("tmctl.dll")] public static extern int TmcSend(int id,string cmd);
[DllImport("tmctl.dll")] public static extern int TmcReceive(int id,[Out] byte[] b,int len,out int size);
[DllImport("tmctl.dll")] public static extern int TmcGetLastError(int id);
}'

$out=[Console]::OpenStandardOutput()
$buf=New-Object byte[] 33554432
function Query([string]$cmd){
    if($cmd -notmatch '^:CHANNEL[1-4]:(DISPLAY|VDIV|POSITION|OFFSET)\?$|^:WAVEFORM:ALL:(TRACE\?|SEND\? 0)$|^\*IDN\?$|^:IMAGE:SEND\?$|^:WAVEFORM:(TRACE|LENGTH|SRATE|OFFSET|RANGE|FORMAT|BYTEORDER|START|END|RECORD|SEND)\?$'){throw 'query rejected'}
    if([Y]::TmcSend($id,$cmd)){throw "send failed $cmd"}
    $n=0
    if([Y]::TmcReceive($id,$buf,$buf.Length,[ref]$n)){throw "receive failed $cmd"}
    if($n -le 0 -or $n -ge $buf.Length){throw 'response too large or empty'}
    if(!$cmd.EndsWith('SEND?') -and $cmd -ne ':WAVEFORM:ALL:SEND? 0'){return [Text.Encoding]::ASCII.GetString($buf,0,$n).Trim().Split(' ')[-1]}
    $h=[Array]::IndexOf($buf,[byte]35,0,$n)
    if($h -lt 0 -or $h -gt 64){throw 'invalid header'}
    $k=$buf[$h+1]-48
    if($k -lt 1 -or $k -gt 9){throw 'invalid block'}
    $script:offset=$h+2+$k
    $script:length=[int][Text.Encoding]::ASCII.GetString($buf,$h+2,$k)
    if($length -le 0 -or $offset+$length -gt $n){throw 'incomplete block'}
}
function Read-Channels {
    $ch=@()
    foreach($i in 1..4){
        $pre=':CHANNEL'+$i+':'
        if((Query ($pre+'DISPLAY?')) -in '1','ON'){
            $ch+=@{TRACE=$i;RANGE=(Query ($pre+'VDIV?'));OFFSET=(Query ($pre+'OFFSET?'));POSITION=(Query ($pre+'POSITION?'))}
        }
    }
    return $ch
}
# The sole setter is restricted to the communication trace selector.
function Select-Transfer([string]$target) {
    if($target -notmatch '^[1-4]$'){throw 'invalid analog trace'}
    if([Y]::TmcSend($id,':WAVEFORM:TRACE '+$target)){throw 'trace switch failed'}
    if((Query ':WAVEFORM:TRACE?') -ne $target){throw "trace not confirmed: $target"}
}

function Read-FullTraces {
    $original=Query ':WAVEFORM:TRACE?'
    if($original -notmatch '^[1-4]$'){throw 'cannot safely restore non-analog transfer trace'}
    $m.originalTrace=$original
    $m.channels=@(Read-Channels)
    if(!$m.channels.Count){throw 'no analog channels'}
    $before=$m.channels | ConvertTo-Json -Compress
    $current=$original
    $changed=$false
    try{
        foreach($ch in $m.channels){
            $target=[string]$ch.TRACE
            if($current -ne $target){
                $changed=$true
                Select-Transfer $target
                $current=$target
            }
            foreach($key in 'LENGTH','SRATE','FORMAT','BYTEORDER','START','END','RECORD'){
                $v=Query (':WAVEFORM:'+$key+'?')
                if($m.ContainsKey($key) -and $m[$key] -ne $v){throw "inconsistent $key"}
                $m[$key]=$v
            }
            $points=[long]$m.LENGTH
            if([long]$m.START -ne 0 -or [long]$m.END -lt ($points-1)){throw 'transfer range excludes part of record; START/END unchanged'}
            if($m.FORMAT -notin 'WORD','BYTE' -or $points -lt 2 -or $points -gt 50000000){throw 'unsupported record'}
            $size=$points
            if($m.FORMAT -eq 'WORD'){$size*=2}
            if($size*$m.channels.Count -gt 200000000){throw 'record exceeds 200 MB'}
            if($buf.Length -lt $size+4096){$script:buf=New-Object byte[] ($size+4096)}
            $ch.RANGE=Query ':WAVEFORM:RANGE?'
            $ch.OFFSET=Query ':WAVEFORM:OFFSET?'
            Query ':WAVEFORM:SEND?'
            if($length -ne $size){throw "CH$target incomplete ($length/$size bytes)"}
            $part=New-Object byte[] $length
            [Array]::Copy($buf,$offset,$part,0,$length)
            [void]$parts.Add($part)
            if((Query ':WAVEFORM:TRACE?') -ne $target){throw 'trace changed during transfer'}
        }
    }finally{
        try{
            if($changed){Select-Transfer $original}
            $m.restoredTrace=Query ':WAVEFORM:TRACE?'
            if($m.restoredTrace -ne $original){throw 'trace mismatch'}
        }catch{throw "USB transfer trace restoration unverified: CH$original. $_"}
    }
    if((Read-Channels | ConvertTo-Json -Compress) -ne $before -or (Query ':WAVEFORM:SRATE?') -ne $m.SRATE){throw 'channel settings changed'}
    $m.TRACE=$m.channels[0].TRACE
    $m.RANGE=$m.channels[0].RANGE
    $m.OFFSET=$m.channels[0].OFFSET
    $m.packet='FULL'
    $m.points=$points
    $m.bytes=$size*$parts.Count
}
$id=-1
try{
    $serial=$env:OSC_SERIAL
    if(!$serial -or $serial -notmatch '^[A-Za-z0-9-]+$'){throw 'Set OSC_SERIAL to your DLM3024 serial number'}
    $address=[BitConverter]::ToString([Text.Encoding]::ASCII.GetBytes($serial)).Replace('-','')
    if([Y]::TmcInitialize(7,$address,[ref]$id)){throw 'USB unavailable'}
    $identity=Query '*IDN?'
    if($identity -notlike "YOKOGAWA,DLM3024,$serial,*"){throw 'unexpected device'}
    while($op=[Console]::ReadLine()){
        $length=0
        $m=@{device=$identity}
        switch($op){
            'image' {Query ':IMAGE:SEND?'}
            'all' {
                $parts=New-Object System.Collections.ArrayList
                Read-FullTraces
                [Console]::WriteLine(($m|ConvertTo-Json -Depth 5 -Compress))
                foreach($part in $parts){$out.Write($part,0,$part.Length)}
                $out.Flush()
                $parts.Clear()
                $part=$null
            }
            'wave' {
                foreach($key in 'TRACE','LENGTH','SRATE','OFFSET','RANGE','FORMAT','BYTEORDER','START','END','RECORD'){
                    $m[$key]=Query (':WAVEFORM:'+$key+'?')
                }
                if([long]$m.LENGTH -gt 16000000 -or $m.FORMAT -notin 'WORD','BYTE'){throw 'unsupported record'}
                Query ':WAVEFORM:SEND?'
            }
            'info' {}
            default {throw 'unknown request'}
        }
        if($op -eq 'all'){continue}
        $m.bytes=$length
        [Console]::WriteLine(($m|ConvertTo-Json -Depth 5 -Compress))
        if($length){$out.Write($buf,$offset,$length);$out.Flush()}
    }
}catch{[Console]::WriteLine((@{error=$_.Exception.Message}|ConvertTo-Json -Compress))}
finally{if($id -ge 0){[void][Y]::TmcFinish($id)}}
