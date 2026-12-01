# Calls panda_j2534.dll like a J2534 application does. Must run in 32-bit PowerShell:
#   %WINDIR%\SysWOW64\WindowsPowerShell\v1.0\powershell.exe -NoProfile -ExecutionPolicy Bypass -File tests\dll_harness.ps1 -Action live
# Actions:
#   live      real panda: Open, ReadVersion, Connect CAN 500k, READ_VBATT, ReadMsgs (1 s), Disconnect, Close
#   read      Open, Connect, ReadMsgs(-NumMsgs) -> prints RET/NUM/ID   (used by tests\test_dll.py)
#   vbatt     Open, Ioctl READ_VBATT -> prints RET/VAL
#   cleartx   Open, Connect, Ioctl CLEAR_TX_BUFFER, Ioctl CLEAR_RX_BUFFER -> prints RET
#   concurrent  ReadMsgs in one thread, READ_VBATT in another (-NumMsgs = loops) -> prints BAD=
param(
  [string]$Dll = (Join-Path (Split-Path $PSScriptRoot -Parent) 'panda_j2534.dll'),
  [ValidateSet('live','read','vbatt','cleartx','concurrent')][string]$Action = 'live',
  [int]$NumMsgs = 1,
  [int]$Baud = 500000
)
$ErrorActionPreference = 'Stop'
if ([IntPtr]::Size -ne 4) { throw 'Bitte mit 32-Bit-PowerShell starten / run with 32-bit PowerShell (SysWOW64).' }

Add-Type -TypeDefinition @'
using System;
using System.Text;
using System.Runtime.InteropServices;
public static class J {
  [DllImport("kernel32", SetLastError=true, CharSet=CharSet.Ansi)] static extern IntPtr LoadLibraryA(string p);
  [DllImport("kernel32", CharSet=CharSet.Ansi)] static extern IntPtr GetProcAddress(IntPtr h, string n);
  [UnmanagedFunctionPointer(CallingConvention.StdCall)] public delegate int DOpen(IntPtr name, out uint id);
  [UnmanagedFunctionPointer(CallingConvention.StdCall)] public delegate int DClose(uint id);
  [UnmanagedFunctionPointer(CallingConvention.StdCall)] public delegate int DConnect(uint dev, uint proto, uint flags, uint baud, out uint ch);
  [UnmanagedFunctionPointer(CallingConvention.StdCall)] public delegate int DDisconnect(uint ch);
  [UnmanagedFunctionPointer(CallingConvention.StdCall)] public delegate int DRead(uint ch, IntPtr msgs, ref uint num, uint tmo);
  [UnmanagedFunctionPointer(CallingConvention.StdCall)] public delegate int DIoctl(uint ch, uint id, IntPtr inp, IntPtr outp);
  [UnmanagedFunctionPointer(CallingConvention.StdCall, CharSet=CharSet.Ansi)] public delegate int DVer(uint dev, StringBuilder fw, StringBuilder dll, StringBuilder api);
  [UnmanagedFunctionPointer(CallingConvention.StdCall, CharSet=CharSet.Ansi)] public delegate int DErr(StringBuilder s);
  public static DOpen Open; public static DClose Close; public static DConnect Connect; public static DDisconnect Disconnect;
  public static DRead Read; public static DIoctl Ioctl; public static DVer Ver; public static DErr Err;
  public const int MSG_SIZE = 4152;   // 6 x u32 + 4128 data bytes
  static T F<T>(IntPtr h, string n) where T : class {
    IntPtr p = GetProcAddress(h, n);
    if (p == IntPtr.Zero) throw new Exception("export missing: " + n);
    return Marshal.GetDelegateForFunctionPointer(p, typeof(T)) as T;
  }
  public static void Load(string path) {
    IntPtr h = LoadLibraryA(path);
    if (h == IntPtr.Zero) throw new Exception("LoadLibrary failed: " + Marshal.GetLastWin32Error());
    Open = F<DOpen>(h, "PassThruOpen"); Close = F<DClose>(h, "PassThruClose");
    Connect = F<DConnect>(h, "PassThruConnect"); Disconnect = F<DDisconnect>(h, "PassThruDisconnect");
    Read = F<DRead>(h, "PassThruReadMsgs"); Ioctl = F<DIoctl>(h, "PassThruIoctl");
    Ver = F<DVer>(h, "PassThruReadVersion"); Err = F<DErr>(h, "PassThruGetLastError");
  }
  public static string LastError() { var s = new StringBuilder(256); Err(s); return s.ToString(); }
  // One thread reads messages while another polls READ_VBATT on the same device (like a host timer thread).
  public static string Concurrent(uint ch, int loops) {
    int bad = 0;
    var t = new System.Threading.Thread(() => {
      IntPtr mem = Marshal.AllocHGlobal(MSG_SIZE);
      for (int i = 0; i < loops; i++) {
        uint num = 1; int r = Read(ch, mem, ref num, 100);
        if (r != 0 || num != 1 || Marshal.ReadByte(mem, 26) != 0x06 || Marshal.ReadByte(mem, 27) != 0x5F) System.Threading.Interlocked.Increment(ref bad);
      }
      Marshal.FreeHGlobal(mem);
    });
    t.Start();
    IntPtr v = Marshal.AllocHGlobal(4);
    for (int i = 0; i < loops; i++) {
      Marshal.WriteInt32(v, 0);
      int r = Ioctl(ch, 3, IntPtr.Zero, v);
      if (r != 0 || Marshal.ReadInt32(v) != 12345) System.Threading.Interlocked.Increment(ref bad);
    }
    Marshal.FreeHGlobal(v);
    t.Join();
    return "BAD=" + bad;
  }
}
'@

[J]::Load((Resolve-Path $Dll).Path)
$dev = [uint32]0; $ch = [uint32]0
$r = [J]::Open.Invoke([IntPtr]::Zero, [ref]$dev)
if ($r -ne 0) { "RET=0x{0:X} STEP=Open ERR={1}" -f $r, [J]::LastError(); exit 1 }

function Read-Vbatt {
  $buf = [Runtime.InteropServices.Marshal]::AllocHGlobal(4)
  [Runtime.InteropServices.Marshal]::WriteInt32($buf, 0)
  $rv = [J]::Ioctl.Invoke($dev, 3, [IntPtr]::Zero, $buf)     # 0x03 READ_VBATT
  $v = [Runtime.InteropServices.Marshal]::ReadInt32($buf)
  [Runtime.InteropServices.Marshal]::FreeHGlobal($buf)
  return @($rv, $v)
}

function Read-Msgs([int]$n, [uint32]$tmo) {
  $mem = [Runtime.InteropServices.Marshal]::AllocHGlobal([J]::MSG_SIZE * [Math]::Max($n, 1))
  $num = [uint32]$n
  $rv = [J]::Read.Invoke($ch, $mem, [ref]$num, $tmo)
  $ids = @()
  for ($i = 0; $i -lt [Math]::Min([int]$num, $n); $i++) {
    $base = [IntPtr]($mem.ToInt64() + $i * [J]::MSG_SIZE)
    $d = New-Object byte[] 4
    [Runtime.InteropServices.Marshal]::Copy([IntPtr]($base.ToInt64() + 24), $d, 0, 4)
    $ids += '{0:X}' -f (([uint32]$d[0] -shl 24) -bor ([uint32]$d[1] -shl 16) -bor ([uint32]$d[2] -shl 8) -bor [uint32]$d[3])
  }
  [Runtime.InteropServices.Marshal]::FreeHGlobal($mem)
  return @($rv, $num, ($ids -join ','))
}

switch ($Action) {
  'vbatt' {
    $rv, $v = Read-Vbatt
    "RET=0x{0:X} VAL={1}" -f $rv, $v
  }
  'read' {
    $r = [J]::Connect.Invoke($dev, 5, 0, [uint32]$Baud, [ref]$ch)   # 0x05 = CAN
    $rv, $num, $ids = Read-Msgs $NumMsgs 100
    "RET=0x{0:X} NUM={1} ID={2}" -f $rv, $num, $ids
  }
  'cleartx' {
    $r = [J]::Connect.Invoke($dev, 5, 0, [uint32]$Baud, [ref]$ch)
    $a = [J]::Ioctl.Invoke($ch, 7, [IntPtr]::Zero, [IntPtr]::Zero)   # CLEAR_TX_BUFFER
    $b = [J]::Ioctl.Invoke($ch, 8, [IntPtr]::Zero, [IntPtr]::Zero)   # CLEAR_RX_BUFFER
    "RET=0x{0:X} RET2=0x{1:X}" -f $a, $b
  }
  'concurrent' {
    $r = [J]::Connect.Invoke($dev, 5, 0, [uint32]$Baud, [ref]$ch)
    [J]::Concurrent($ch, $NumMsgs)
  }
  'live' {
    $fw = New-Object Text.StringBuilder 80; $dl = New-Object Text.StringBuilder 80; $api = New-Object Text.StringBuilder 80
    [void][J]::Ver.Invoke($dev, $fw, $dl, $api)
    "ReadVersion   : fw='$fw' dll='$dl' api='$api'"
    $r = [J]::Connect.Invoke($dev, 5, 0, [uint32]$Baud, [ref]$ch)
    "Connect CAN   : RET=0x{0:X} channel={1} baud={2}" -f $r, $ch, $Baud
    $rv, $v = Read-Vbatt
    "READ_VBATT    : RET=0x{0:X} {1} mV  (Multimeter vergleichen / compare with multimeter)" -f $rv, $v
    $rv, $num, $ids = Read-Msgs 64 1000
    "ReadMsgs 1 s  : RET=0x{0:X} frames={1} ids={2}" -f $rv, $num, $ids
    "Disconnect    : RET=0x{0:X}" -f [J]::Disconnect.Invoke($ch)
    "Close         : RET=0x{0:X}" -f [J]::Close.Invoke($dev)
    "LastError     : " + [J]::LastError()
  }
}
if ($Action -ne 'live') { [void][J]::Close.Invoke($dev) }
