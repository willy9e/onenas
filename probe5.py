import json,os,time,requests,threading,zipfile
U="http://t5:9998"; NO={"pdf-parser":{"ocr":{"strategy":"NO_OCR"}},"tesseract-ocr-parser":{"skipOcr":True}}
class F:
    def __init__(s,p):
        import io
        f=open(p,"rb"); b="onenas-7f3a9c51"; s.t="multipart/form-data; boundary="+b
        h=(f'--{b}\r\nContent-Disposition: form-data; name="config"; filename="config.json"\r\nContent-Type: application/json\r\n\r\n{json.dumps(NO)}\r\n--{b}\r\nContent-Disposition: form-data; name="file"; filename="file"\r\nContent-Type: application/octet-stream\r\n\r\n').encode()
        e=f"\r\n--{b}--\r\n".encode(); s.p=[io.BytesIO(h),f,io.BytesIO(e)]; s.n=len(h)+os.path.getsize(p)+len(e)
    def __len__(s): return s.n
    def read(s,n=-1):
        for p in s.p:
            if c:=p.read(n): return c
        return b""
def go(p,ocr):
    s=time.time()
    try:
        if ocr: r=requests.put(U+"/rmeta/text",data=open(p,"rb"),headers={"Accept":"application/json"},timeout=900)
        else:
            f=F(p); r=requests.post(U+"/rmeta/config/text",data=f,headers={"Accept":"application/json","Content-Type":f.t},timeout=900)
        j=r.json() if r.ok else []
        txt="".join(d.get("X-TIKA:content") or d.get("tk:content") or "" for d in j)
        print("LIMIT",os.path.basename(p),round(os.path.getsize(p)/1e6),"MB","ocr" if ocr else "form",r.status_code,round(len(r.content)/1e6,1),"MB back",round(time.time()-s,1),"s parts",len(j),"chars",len(txt),repr(txt[:60]),[k+"="+str(v)[:90] for x in j[:1] for k,v in x.items() if "xception" in k.lower() or "limit" in k.lower()],"" if r.ok else r.text[:200],flush=True)
    except Exception as e: print("LIMIT",p,repr(e)[:250],round(time.time()-s,1),flush=True)
msg="".join(f"line {i} of a letter about the lease and the roof\n" for i in range(9))
b64=("QUJD"*19+"\n")*1300
def mbox(p,mb):
    with open(p,"w") as f:
        i=0
        while f.tell()<mb*1e6:
            i+=1; f.write(f"From x@y Mon Mar  2 10:00:00 2026\nFrom: p{i}@example.com\nSubject: Note {i}\nDate: Mon, 02 Mar 2026 10:00:00 -0500\nMIME-Version: 1.0\nContent-Type: multipart/mixed; boundary=\"q\"\n\n--q\nContent-Type: text/plain\n\nBody number {i}\n{msg}\n--q\nContent-Type: application/octet-stream; name=a.bin\nContent-Transfer-Encoding: base64\n\n{b64}\n--q--\n\n")
    return i
for mb in (20,60,950,2300):
    n=mbox("/tmp/a.mbox",mb); print("messages",n,flush=True); go("/tmp/a.mbox",False)
    if mb==950: go("/tmp/a.mbox",True)
os.remove("/tmp/a.mbox")
with zipfile.ZipFile("/tmp/a.zip","w") as z:
    for i in range(3000): z.writestr(f"n{i}.txt",f"file {i}\n"+msg*4)
    z.writestr("big.bin",os.urandom(90_000_000))
go("/tmp/a.zip",False)
open("/tmp/a.txt","w").write(msg*12000); go("/tmp/a.txt",True); go("/tmp/a.txt",False)
