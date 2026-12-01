/* panda_j2534.c  -  thin 32-bit J2534 (04.04) driver for the comma.ai panda.
 *
 * J2534 application -> VW D-PDU API -> PduProtocolLayer.J2534.exe (loads THIS dll).
 * The VW layer does ISO-TP itself and only exchanges raw CAN, so this driver
 * forwards raw CAN over a local socket to panda_j2534_backend.py (python-panda).
 *
 * Accepts NULL/"" device name,
 * accepts every SET_CONFIG parameter, answers READ_VBATT with the backend's value
 * (measured, or a configurable fallback when OBD pin 16 is not connected).
 *
 * Winsock is loaded dynamically from ws2_32.dll so the file builds with TinyCC
 * 0.9.27 (whose bundled headers lack winsock2.h).  Build:
 *     src\build_dll.bat   (then: python src\undecorate_exports.py panda_j2534.dll)
 */
#include <windows.h>

#define J_PORT 23746
#define DLLEXP __declspec(dllexport)
#define STD __stdcall

/* ---- minimal winsock, loaded at runtime ---- */
typedef unsigned int SOCKET;
#define INVALID_SOCKET (SOCKET)(~0u)
struct sockaddr_in { short sin_family; unsigned short sin_port; unsigned long sin_addr; char sin_zero[8]; };
typedef int   (__stdcall *pWSAStartup)(WORD, void*);
typedef SOCKET(__stdcall *pSocket)(int,int,int);
typedef int   (__stdcall *pConnect)(SOCKET, const struct sockaddr_in*, int);
typedef int   (__stdcall *pSend)(SOCKET, const char*, int, int);
typedef int   (__stdcall *pRecv)(SOCKET, char*, int, int);
typedef int   (__stdcall *pClose)(SOCKET);
typedef unsigned short (__stdcall *pHtons)(unsigned short);
typedef unsigned long  (__stdcall *pInetAddr)(const char*);
typedef int   (__stdcall *pSetsockopt)(SOCKET,int,int,const char*,int);
static pWSAStartup  f_WSAStartup;
static pSocket      f_socket;
static pConnect     f_connect;
static pSend        f_send;
static pRecv        f_recv;
static pClose       f_close;
static pHtons       f_htons;
static pInetAddr    f_inet_addr;
static pSetsockopt  f_setsockopt;
#define AF_INET 2
#define SOCK_STREAM 1
#define IPPROTO_TCP 6
#define TCP_NODELAY 1

/* ---- backend protocol ---- */
enum { C_OPEN=1, C_CONNECT, C_CONFIG, C_FILTER, C_WRITE, C_READ, C_CLEARRX, C_DISCONN, C_CLOSE, C_VBATT };

/* ---- J2534 error codes used here ---- */
#define ERR_NULL_PARAMETER       0x04
#define ERR_FAILED               0x07
#define ERR_DEVICE_NOT_CONNECTED 0x08
#define ERR_BUFFER_EMPTY         0x10

/* ---- J2534 types ---- */
typedef struct { unsigned long ProtocolID, RxStatus, TxFlags, Timestamp, DataSize, ExtraDataIndex; unsigned char Data[4128]; } PASSTHRU_MSG;
typedef struct { unsigned long Parameter, Value; } SCONFIG;
typedef struct { unsigned long NumOfParams; SCONFIG *ConfigPtr; } SCONFIG_LIST;

static SOCKET g_sock = INVALID_SOCKET;
static char   g_err[256] = "no error";
static int    g_wsa = 0;
/* One request/reply exchange with the backend at a time: hosts may call the J2534 API from
 * several threads (e.g. READ_VBATT from a timer while another thread is in ReadMsgs). */
static CRITICAL_SECTION g_cs;

static void set_err(const char *m){ lstrcpynA(g_err, m, sizeof(g_err)); }

static int load_ws(void){
    HMODULE h;
    if(f_socket) return 0;
    h = LoadLibraryA("ws2_32.dll");
    if(!h){ set_err("ws2_32 load failed"); return -1; }
    f_WSAStartup =(pWSAStartup) GetProcAddress(h,"WSAStartup");
    f_socket     =(pSocket)     GetProcAddress(h,"socket");
    f_connect    =(pConnect)    GetProcAddress(h,"connect");
    f_send       =(pSend)       GetProcAddress(h,"send");
    f_recv       =(pRecv)       GetProcAddress(h,"recv");
    f_close      =(pClose)      GetProcAddress(h,"closesocket");
    f_htons      =(pHtons)      GetProcAddress(h,"htons");
    f_inet_addr  =(pInetAddr)   GetProcAddress(h,"inet_addr");
    f_setsockopt =(pSetsockopt) GetProcAddress(h,"setsockopt");
    if(!f_socket||!f_connect||!f_send||!f_recv||!f_WSAStartup){ set_err("ws2_32 procs missing"); return -1; }
    return 0;
}

static int sock_tx(const void *buf, int n){
    const char *p=(const char*)buf; int s;
    while(n>0){ s=f_send(g_sock,p,n,0); if(s<=0) return -1; p+=s; n-=s; }
    return 0;
}
static int sock_rx(void *buf, int n){
    char *p=(char*)buf; int s;
    while(n>0){ s=f_recv(g_sock,p,n,0); if(s<=0) return -1; p+=s; n-=s; }
    return 0;
}
/* Backend answer broken or out of bounds: the stream is no longer in sync -> drop it. */
static long drop_conn(const char *why){
    if(g_sock!=INVALID_SOCKET){ f_close(g_sock); g_sock=INVALID_SOCKET; }
    set_err(why);
    return ERR_FAILED;
}

static void spawn_backend(void){
    char dir[600], cmd[1400];
    STARTUPINFOA si; PROCESS_INFORMATION pi; DWORD n; char *s;
    n = GetModuleFileNameA(GetModuleHandleA("panda_j2534.dll"), dir, sizeof(dir));
    if(n==0 || n>=sizeof(dir)) GetModuleFileNameA(NULL, dir, sizeof(dir));
    s = dir; { char *last=dir; while(*s){ if(*s=='\\') last=s; s++; } *last=0; }   /* dir = folder */
    lstrcpyA(cmd, "pythonw.exe -I \"");
    lstrcatA(cmd, dir); lstrcatA(cmd, "\\panda_j2534_backend.py\"");
    { int i; ZeroMemory(&si,sizeof(si)); si.cb=sizeof(si); ZeroMemory(&pi,sizeof(pi)); i=i; }
    if(CreateProcessA(NULL, cmd, NULL, NULL, FALSE, CREATE_NO_WINDOW, NULL, dir, &si, &pi)){
        CloseHandle(pi.hProcess); CloseHandle(pi.hThread);
    }
}

static int connect_once(void){
    struct sockaddr_in a;
    g_sock=f_socket(AF_INET,SOCK_STREAM,0);
    if(g_sock==INVALID_SOCKET) return -1;
    a.sin_family=AF_INET; a.sin_port=f_htons(J_PORT); a.sin_addr=f_inet_addr("127.0.0.1");
    ZeroMemory(a.sin_zero,sizeof(a.sin_zero));
    if(f_connect(g_sock,&a,sizeof(a))!=0){ f_close(g_sock); g_sock=INVALID_SOCKET; return -1; }
    { int one=1; if(f_setsockopt) f_setsockopt(g_sock,IPPROTO_TCP,TCP_NODELAY,(char*)&one,sizeof(one)); }
    return 0;
}

static int ensure_backend(void){
    int i;
    if(load_ws()!=0) return -1;
    if(!g_wsa){ char wsadata[512]; if(f_WSAStartup(MAKEWORD(2,2), wsadata)!=0){ set_err("WSAStartup failed"); return -1; } g_wsa=1; }
    if(g_sock!=INVALID_SOCKET) return 0;
    if(connect_once()==0) return 0;
    spawn_backend();
    for(i=0;i<50;i++){ Sleep(200); if(connect_once()==0) return 0; }
    set_err("panda backend not reachable");
    return -1;
}

/* ---- J2534 exports ---- */
static long do_Open(void *pName, unsigned long *pDeviceID){
    unsigned char c=C_OPEN, st, hw, l; char buf[256];
    (void)pName;
    if(ensure_backend()!=0) return 0x08;                 /* ERR_DEVICE_NOT_CONNECTED */
    if(sock_tx(&c,1)||sock_rx(&st,1)||st){ set_err("open failed"); return 0x08; }
    if(sock_rx(&hw,1)) return 0x08;
    if(sock_rx(&l,1)) return 0x08; if(l && sock_rx(buf,l)) return 0x08;   /* serial */
    if(sock_rx(&l,1)) return 0x08; if(l && sock_rx(buf,l)) return 0x08;   /* fw */
    if(pDeviceID) *pDeviceID=1;
    return 0;
}

static long do_Close(unsigned long DeviceID){
    unsigned char c=C_CLOSE, st; (void)DeviceID;
    if(g_sock!=INVALID_SOCKET){ sock_tx(&c,1); sock_rx(&st,1); f_close(g_sock); g_sock=INVALID_SOCKET; }
    return 0;
}

static long do_Connect(unsigned long DeviceID, unsigned long ProtocolID,
        unsigned long Flags, unsigned long BaudRate, unsigned long *pChannelID){
    unsigned char c=C_CONNECT, st; unsigned long pl[2];
    (void)DeviceID; (void)ProtocolID;
    if(ensure_backend()!=0) return 0x08;
    pl[0]=BaudRate; pl[1]=Flags;
    if(sock_tx(&c,1)||sock_tx(pl,8)||sock_rx(&st,1)||st){ set_err("connect failed"); return 0x01; }
    if(pChannelID) *pChannelID=1;
    return 0;
}

static long do_Disconnect(unsigned long ChannelID){
    unsigned char c=C_DISCONN, st; (void)ChannelID;
    if(g_sock!=INVALID_SOCKET){ sock_tx(&c,1); sock_rx(&st,1); }
    return 0;
}

static long do_ReadMsgs(unsigned long ChannelID, PASSTHRU_MSG *pMsg,
        unsigned long *pNumMsgs, unsigned long Timeout){
    unsigned char c=C_READ, st; unsigned long req[2], cnt, i;
    (void)ChannelID;
    if(!pNumMsgs || !pMsg){ if(pNumMsgs)*pNumMsgs=0; return ERR_NULL_PARAMETER; }
    if(g_sock==INVALID_SOCKET){ *pNumMsgs=0; return ERR_DEVICE_NOT_CONNECTED; }
    req[0]=*pNumMsgs; req[1]=Timeout;
    *pNumMsgs=0;
    if(sock_tx(&c,1)||sock_tx(req,8)||sock_rx(&st,1)) return drop_conn("read: backend connection lost");
    if(st){ set_err("read failed"); return ERR_FAILED; }
    if(sock_rx(&cnt,4)) return drop_conn("read: backend connection lost");
    if(cnt>req[0]) return drop_conn("read: backend returned more messages than requested");
    for(i=0;i<cnt;i++){
        unsigned long id,ts; unsigned char flags,len,data[8]; PASSTHRU_MSG *m=&pMsg[i];
        if(sock_rx(&id,4)||sock_rx(&flags,1)||sock_rx(&len,1)) return drop_conn("read: backend connection lost");
        if(len>8) return drop_conn("read: backend returned CAN payload > 8 bytes");
        if(len && sock_rx(data,len)) return drop_conn("read: backend connection lost");
        if(sock_rx(&ts,4)) return drop_conn("read: backend connection lost");
        ZeroMemory(m,sizeof(*m));
        m->ProtocolID=5;
        m->RxStatus=((flags&1)?0x01:0) | ((flags&2)?0x100:0);
        m->Timestamp=ts;
        m->Data[0]=(unsigned char)(id>>24); m->Data[1]=(unsigned char)(id>>16);
        m->Data[2]=(unsigned char)(id>>8);  m->Data[3]=(unsigned char)id;
        if(len){ unsigned char k; for(k=0;k<len;k++) m->Data[4+k]=data[k]; }
        m->DataSize=4+len;
    }
    *pNumMsgs=cnt;
    return cnt? 0 : ERR_BUFFER_EMPTY;
}

static long do_WriteMsgs(unsigned long ChannelID, PASSTHRU_MSG *pMsg,
        unsigned long *pNumMsgs, unsigned long Timeout){
    unsigned long i,n; (void)ChannelID; (void)Timeout;
    if(!pNumMsgs || !pMsg) return ERR_NULL_PARAMETER;
    if(g_sock==INVALID_SOCKET) return ERR_DEVICE_NOT_CONNECTED;
    n=*pNumMsgs;
    for(i=0;i<n;i++){
        PASSTHRU_MSG *m=&pMsg[i]; unsigned char c=C_WRITE, st, ext, len, hdr[6]; unsigned long id;
        if(m->DataSize<4) continue;
        id=((unsigned long)m->Data[0]<<24)|((unsigned long)m->Data[1]<<16)|((unsigned long)m->Data[2]<<8)|m->Data[3];
        ext=(m->TxFlags&0x100)?1:0;
        len=(unsigned char)(m->DataSize-4); if(len>8) len=8;
        hdr[0]=(unsigned char)id; hdr[1]=(unsigned char)(id>>8); hdr[2]=(unsigned char)(id>>16); hdr[3]=(unsigned char)(id>>24);
        hdr[4]=ext; hdr[5]=len;
        if(sock_tx(&c,1)||sock_tx(hdr,6)||(len?sock_tx(&m->Data[4],len):0)||sock_rx(&st,1)||st){ set_err("write failed"); return 0x01; }
    }
    return 0;
}

static long do_StartMsgFilter(unsigned long ChannelID, unsigned long FilterType,
        PASSTHRU_MSG *pMask, PASSTHRU_MSG *pPattern, PASSTHRU_MSG *pFlow, unsigned long *pFilterID){
    unsigned char c=C_FILTER, st; unsigned long fid=0x3001;
    (void)ChannelID;(void)FilterType;(void)pMask;(void)pPattern;(void)pFlow;
    if(g_sock!=INVALID_SOCKET){ if(!(sock_tx(&c,1)||sock_rx(&st,1)||st)) sock_rx(&fid,4); }
    if(pFilterID) *pFilterID=fid;
    return 0;
}

DLLEXP long STD PassThruStopMsgFilter(unsigned long ChannelID, unsigned long FilterID){ (void)ChannelID;(void)FilterID; return 0; }

static long do_Ioctl(unsigned long ChannelID, unsigned long IoctlID, void *pInput, void *pOutput){
    (void)ChannelID;
    switch(IoctlID){
        case 3: {                                                       /* READ_VBATT (mV) from backend */
            unsigned char c=C_VBATT, st; unsigned long mv;
            if(!pOutput) return ERR_NULL_PARAMETER;
            if(g_sock==INVALID_SOCKET) return ERR_DEVICE_NOT_CONNECTED;
            if(sock_tx(&c,1)||sock_rx(&st,1)) return drop_conn("vbatt: backend connection lost");
            if(st){ set_err("vbatt failed"); return ERR_FAILED; }
            if(sock_rx(&mv,4)) return drop_conn("vbatt: backend connection lost");
            *(unsigned long*)pOutput=mv; return 0; }
        case 14: if(pOutput) *(unsigned long*)pOutput=0; return 0;       /* READ_PROG_VOLTAGE */
        case 7: return 0;                    /* CLEAR_TX_BUFFER: TX is synchronous, nothing is buffered */
        case 8: {                                                       /* CLEAR_RX_BUFFER */
            unsigned char c=C_CLEARRX, st; if(g_sock!=INVALID_SOCKET){ sock_tx(&c,1); sock_rx(&st,1); } return 0; }
        case 2: {                                                       /* SET_CONFIG */
            SCONFIG_LIST *l=(SCONFIG_LIST*)pInput; unsigned long i, rate=0, loop=0;
            if(l && l->ConfigPtr) for(i=0;i<l->NumOfParams;i++){
                if(l->ConfigPtr[i].Parameter==1) rate=l->ConfigPtr[i].Value;
                if(l->ConfigPtr[i].Parameter==3) loop=l->ConfigPtr[i].Value;
            }
            if(g_sock!=INVALID_SOCKET){ unsigned char c=C_CONFIG, st, lb=(unsigned char)loop;
                sock_tx(&c,1); sock_tx(&lb,1); sock_tx(&rate,4); sock_rx(&st,1); }
            return 0; }
        default: return 0;
    }
}

DLLEXP long STD PassThruSetProgrammingVoltage(unsigned long DeviceID, unsigned long PinNumber, unsigned long Voltage){
    (void)DeviceID;(void)PinNumber;(void)Voltage; return 0; }

DLLEXP long STD PassThruStartPeriodicMsg(unsigned long ChannelID, PASSTHRU_MSG *pMsg,
        unsigned long *pMsgID, unsigned long TimeInterval){
    (void)ChannelID;(void)pMsg;(void)TimeInterval; if(pMsgID)*pMsgID=1; return 0; }

DLLEXP long STD PassThruStopPeriodicMsg(unsigned long ChannelID, unsigned long MsgID){ (void)ChannelID;(void)MsgID; return 0; }

DLLEXP long STD PassThruReadVersion(unsigned long DeviceID, char *pFirmware, char *pDll, char *pApi){
    (void)DeviceID;
    if(pFirmware) lstrcpyA(pFirmware,"panda white");
    if(pDll)      lstrcpyA(pDll,"panda_j2534 1.0.1");
    if(pApi)      lstrcpyA(pApi,"04.04");
    return 0;
}

DLLEXP long STD PassThruGetLastError(char *pErrorDescription){
    if(pErrorDescription) lstrcpyA(pErrorDescription, g_err);
    return 0;
}

/* ---- exported entry points that talk to the backend: serialized by g_cs ---- */
#define LOCKED(call) { long r_; EnterCriticalSection(&g_cs); r_ = (call); LeaveCriticalSection(&g_cs); return r_; }

DLLEXP long STD PassThruOpen(void *pName, unsigned long *pDeviceID)
    LOCKED(do_Open(pName, pDeviceID))
DLLEXP long STD PassThruClose(unsigned long DeviceID)
    LOCKED(do_Close(DeviceID))
DLLEXP long STD PassThruConnect(unsigned long DeviceID, unsigned long ProtocolID,
        unsigned long Flags, unsigned long BaudRate, unsigned long *pChannelID)
    LOCKED(do_Connect(DeviceID, ProtocolID, Flags, BaudRate, pChannelID))
DLLEXP long STD PassThruDisconnect(unsigned long ChannelID)
    LOCKED(do_Disconnect(ChannelID))
DLLEXP long STD PassThruReadMsgs(unsigned long ChannelID, PASSTHRU_MSG *pMsg,
        unsigned long *pNumMsgs, unsigned long Timeout)
    LOCKED(do_ReadMsgs(ChannelID, pMsg, pNumMsgs, Timeout))
DLLEXP long STD PassThruWriteMsgs(unsigned long ChannelID, PASSTHRU_MSG *pMsg,
        unsigned long *pNumMsgs, unsigned long Timeout)
    LOCKED(do_WriteMsgs(ChannelID, pMsg, pNumMsgs, Timeout))
DLLEXP long STD PassThruStartMsgFilter(unsigned long ChannelID, unsigned long FilterType,
        PASSTHRU_MSG *pMask, PASSTHRU_MSG *pPattern, PASSTHRU_MSG *pFlow, unsigned long *pFilterID)
    LOCKED(do_StartMsgFilter(ChannelID, FilterType, pMask, pPattern, pFlow, pFilterID))
DLLEXP long STD PassThruIoctl(unsigned long ChannelID, unsigned long IoctlID, void *pInput, void *pOutput)
    LOCKED(do_Ioctl(ChannelID, IoctlID, pInput, pOutput))

BOOL WINAPI DllMain(HINSTANCE h, DWORD reason, LPVOID r){
    (void)h;(void)r;
    if(reason==DLL_PROCESS_ATTACH) InitializeCriticalSection(&g_cs);
    else if(reason==DLL_PROCESS_DETACH) DeleteCriticalSection(&g_cs);
    return TRUE;
}
