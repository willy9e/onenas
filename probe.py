import io, json, os, subprocess, tempfile, time, zipfile, difflib, collections
import requests
from PIL import Image, ImageDraw, ImageFont
d=tempfile.mkdtemp(); F="/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
open(f"{d}/a.html","w").write("<html><head><title>Lease terms</title></head><body><h1>Lease</h1><p>Rent is $1,450 due on the first.</p><table><tr><td>Deposit</td><td>$1,450</td></tr></table></body></html>")
for t in ("docx","odt","rtf","pdf"): subprocess.run(["soffice","--headless","--convert-to",t if t!="docx" else "docx:MS Word 2007 XML","--outdir",d,f"{d}/a.html","--infilter=writer_web_HTML" ],capture_output=True)
if not os.path.exists(f"{d}/a.docx"):
    open(f"{d}/a.txt","w").write("Lease\nRent is $1,450 due on the first.\n")
    for t in ("docx:MS Word 2007 XML","doc:MS Word 97","odt","rtf","pdf"): subprocess.run(["soffice","--headless","--convert-to",t,"--outdir",d,f"{d}/a.txt"],capture_output=True)
open(f"{d}/b.csv","w").write("Date,Payee,Amount\n2026-01-03,Duke Energy,120.55\n2026-02-03,Duke Energy,98.10\n")
for t in ("xlsx","xls","ods"): subprocess.run(["soffice","--headless","--convert-to",t,"--outdir",d,f"{d}/b.csv"],capture_output=True)
im=Image.new("RGB",(1400,500),"white"); ImageDraw.Draw(im).text((60,180),"Gutter cleaning 4711 Maple",fill="black",font=ImageFont.truetype(F,80)); im.save(f"{d}/shot.png"); im.save(f"{d}/scan.pdf",resolution=150)
ex=Image.Exif(); ex[271]="Apple"; ex[272]="iPhone 15"; ex[306]="2026:03:04 10:11:12"; g=ex.get_ifd(0x8825); g[1]="N"; g[2]=(35.0,3.0,9.0); g[3]="W"; g[4]=(78.0,52.0,42.0); im.save(f"{d}/photo.jpg",exif=ex)
open(f"{d}/m.eml","w").write('From: Pat <pat@example.com>\nTo: me@example.com\nSubject: Water bill\nDate: Mon, 02 Mar 2026 10:00:00 -0500\nMIME-Version: 1.0\nContent-Type: multipart/mixed; boundary="x"\n\n--x\nContent-Type: text/plain\n\nYour bill is $45.\n--x\nContent-Type: text/csv; name="b.csv"\nContent-Disposition: attachment; filename="b.csv"\n\nA,B\n1,2\n--x--\n')
open(f"{d}/m.mbox","w").write("".join(f"From x@y Mon Mar  2 10:00:0{i} 2026\nFrom: p{i}@example.com\nSubject: Note {i}\nDate: Mon, 02 Mar 2026 10:00:00 -0500\n\nBody number {i}\n\n" for i in range(4)))
with zipfile.ZipFile(f"{d}/z.zip","w") as z:
    for n in ("a.pdf","b.csv","shot.png"): z.write(f"{d}/{n}",n)
with zipfile.ZipFile(f"{d}/e.epub","w") as z:
    z.writestr("mimetype","application/epub+zip"); z.writestr("META-INF/container.xml",'<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="c.opf" media-type="application/oebps-package+xml"/></rootfiles></container>')
    z.writestr("c.opf",'<package xmlns="http://www.idpf.org/2007/opf" version="2.0"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>The Quiet Tide</dc:title><dc:creator>A. Writer</dc:creator></metadata><manifest><item id="a" href="1.xhtml" media-type="application/xhtml+xml"/></manifest><spine><itemref idref="a"/></spine></package>'); z.writestr("1.xhtml",'<html xmlns="http://www.w3.org/1999/xhtml"><body><p>It was a quiet tide.</p></body></html>')
open(f"{d}/bad.pdf","wb").write(b"%PDF-1.4 broken"); open(f"{d}/empty.txt","w").close(); open(f"{d}/x.unknown","wb").write(os.urandom(4000))
T3="http://t3:9998"; T4="http://t4:9998"; NO={"pdf-parser":{"ocr":{"strategy":"NO_OCR"}},"tesseract-ocr-parser":{"skipOcr":True}}
def o(ocr,p):
    h={"Accept":"application/json","X-Tika-PDFOcrStrategy":"auto"}
    if not ocr: h["X-Tika-OCRskipOcr"]="true"
    return requests.put(T3+"/rmeta/text",data=open(p,"rb"),headers=h,timeout=300)
def n(ocr,p,url="/rmeta/config/text",cfg=NO):
    if ocr: return requests.put(T4+"/rmeta/text",data=open(p,"rb"),headers={"Accept":"application/json"},timeout=300)
    return requests.post(T4+url,files={"file":(os.path.basename(p),open(p,"rb")),"config":("config.json",json.dumps(cfg),"application/json")},headers={"Accept":"application/json"},timeout=300)

def tx(docs): return " ".join(" ".join((x.get("X-TIKA:content") or x.get("tk:content") or "").split()) for x in docs)
keys=lambda x:{k for k in x[0]}
for f in sorted(os.listdir(d)):
    if f.startswith("."): continue
    # the old OneNAS (3.x headers) talking to Tika 4 with the legacy filter
    a=o(True,f"{d}/{f}").json(); b=requests.put(T4+"/rmeta/text",data=open(f"{d}/{f}","rb"),headers={"Accept":"application/json","X-Tika-PDFOcrStrategy":"auto"}).json()
    j=lambda docs:" ".join(" ".join((x.get("X-TIKA:content") or "").split()) for x in docs)
    print("==",f,"same" if j(a)==j(b) else "DIFF","| only3",sorted(keys(a)-keys(b))[:12],"| only4",sorted(keys(b)-keys(a))[:14])
class Up:
    def __init__(s,p,cfg):
        s.f=open(p,"rb"); n=os.path.getsize(p); B="x7f"; s.boundary=B
        s.h=io.BytesIO((f'--{B}\r\nContent-Disposition: form-data; name="config"; filename="c.json"\r\nContent-Type: application/json\r\n\r\n{json.dumps(cfg)}\r\n--{B}\r\nContent-Disposition: form-data; name="file"; filename="{os.path.basename(p)}"\r\nContent-Type: application/octet-stream\r\n\r\n').encode()); s.t=io.BytesIO(f"\r\n--{B}--\r\n".encode())
        s.n=len(s.h.getvalue())+n+len(s.t.getvalue())
    def __len__(s): return s.n
    def read(s,k=-1): return s.h.read(k) or s.f.read(k) or s.t.read(k)
def big(p,url=T4):
    u=Up(p,NO); return requests.post(url+"/rmeta/config/text",data=u,headers={"Accept":"application/json","Content-Type":f"multipart/form-data; boundary={u.boundary}"},timeout=900)
r=big(f"{d}/z.zip"); print("STREAMED",r.status_code,len(r.json()))
from PIL import Image as I
pg=[]
for k in range(6):
    q=I.new("RGB",(1700,2200),"white"); w=ImageDraw.Draw(q)
    for y in range(40): w.text((120,120+y*48),f"Line {y} of page {k}: the tenant shall pay rent on the first day of each month",fill="black",font=ImageFont.truetype(F,30))
    pg.append(q)
pg[0].save(f"{d}/long.pdf",save_all=True,append_images=pg[1:],resolution=200)
import concurrent.futures as cf
for t in ("t4","t4o","t4o3","t3o","t3"):
    u=f"http://{t}:9998/rmeta/text"; h={"Accept":"application/json","X-Tika-PDFOcrStrategy":"auto"}; requests.put(u,data=b"warm",headers=h)
    for f,k,w in (("a.pdf",60,4),("long.pdf",1,1),("long.pdf",6,4)):
        s=time.time()
        def one(_):
            try: return requests.put(u,data=open(f"{d}/{f}","rb"),headers=h,timeout=600)
            except Exception as e:
                r=requests.Response(); r.status_code=599; r._content=repr(e)[:80].encode(); return r
        with cf.ThreadPoolExecutor(w) as e: rs=list(e.map(one,range(k)))
        print("SPEED",t,f,k,"files",w,"at once:",round(time.time()-s,1),"s",dict(collections.Counter(r.status_code for r in rs)),len(tx(rs[0].json())) if rs[0].ok else rs[0].text[:200],flush=True)

def mb(n):
    with open(f"{d}/big.mbox","w") as f:
        for i in range(n*10): f.write(f"From x@y Mon Mar  2 10:00:00 2026\nFrom: p@example.com\nSubject: Note {i}\nDate: Mon, 02 Mar 2026 10:00:00 -0500\n\n"+("Body number %d. "%i)*6000+"\n\n")
for n in (60,250,900):
    mb(n); print("mbox",round(os.path.getsize(f"{d}/big.mbox")/1e6),"MB",flush=True)
    for name,fn in (("3",lambda: o(False,f"{d}/big.mbox")),("4 multipart",lambda: big(f"{d}/big.mbox")),("4 put",lambda: requests.put(T4+"/rmeta/text",data=open(f"{d}/big.mbox","rb"),headers={"Accept":"application/json"},timeout=900))):
        s0=time.time()
        try:
            r=fn(); print("BIG",name,r.status_code,round(len(r.content)/1e6,1),"MB",round(time.time()-s0,1),"s", (len(r.json()),[k+"="+str(v)[:120] for x in r.json()[:1] for k,v in x.items() if "xception" in k.lower() or "limit" in k.lower()]) if r.ok else (r.reason,dict(r.headers),r.text[:300]),flush=True)
        except Exception as e: print("BIG",name,repr(e)[:200],round(time.time()-s0,1),flush=True)
        time.sleep(8)
