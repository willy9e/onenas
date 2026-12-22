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
print("files",sorted(os.listdir(d)))
for u in ("/rmeta/config/text","/rmeta/config","/rmeta/text/config"):
  for cn,c in (("bare",NO),("pc",{"parse-context":NO}),("parsers",{"parsers":[{k:v} for k,v in NO.items()]})):
    try: r=n(False,f"{d}/shot.png",u,c); print("PROBE",u,cn,r.status_code,r.text[:300].replace("\n"," "))
    except Exception as e: print("PROBE",u,cn,e)
for u in ("/tika","/tika/text"): r=requests.put(T4+u,data=b"OneNAS check 4711",headers={"Accept":"text/plain","Content-Type":"text/plain"}); print(u,r.status_code,r.headers.get("content-type"),r.text[:200])
def tx(docs): return " ".join(" ".join((x.get("X-TIKA:content") or x.get("tk:content") or "").split()) for x in docs)
for ocr in (True,False):
  for f in sorted(os.listdir(d)):
    if f.startswith("."): continue
    try:
        a=time.time(); r3=o(ocr,f"{d}/{f}"); b=time.time(); r4=n(ocr,f"{d}/{f}"); c=time.time()
        if r3.status_code!=200 or r4.status_code!=200: print("==",f,"ocr",ocr,"STATUS",r3.status_code,r3.text[:100],"|",r4.status_code,r4.text[:300]); 
        d3=r3.json() if r3.ok else []; d4=r4.json() if r4.ok else []
        t3,t4=tx(d3),tx(d4); print("==",f,"ocr",ocr,f"{b-a:.1f}s {c-b:.1f}s","docs",len(d3),len(d4),"same" if t3==t4 else f"DIFF {difflib.SequenceMatcher(None,t3,t4).ratio():.2f}\n   3: {t3[:220]!r}\n   4: {t4[:220]!r}")
        if ocr and d3 and d4:
            print("   type",d3[0].get("Content-Type"),"|",d4[0].get("Content-Type")); s3={k for k in d3[0] if not k.startswith("X-TIKA")}; s4={k for k in d4[0] if not k.startswith("tk:")}
            print("   only3",{k:d3[0][k] for k in sorted(s3-s4)}); print("   only4",{k:d4[0][k] for k in sorted(s4-s3)}); print("   changed",{k:(d3[0][k],d4[0][k]) for k in sorted(s3&s4) if d3[0][k]!=d4[0][k]}); print("   tk",[k for k in d4[0] if k.startswith("tk:")])
    except Exception as e: print("==",f,"ERR",repr(e)[:300])
import concurrent.futures as cf
for name,fn in (("3",o),("4",n)):
    for f,k in (("a.pdf",40),("scan.pdf",12)):
        s=time.time()
        with cf.ThreadPoolExecutor(4) as e: codes=collections.Counter(r.status_code for r in e.map(lambda _: fn(True,f"{d}/{f}"),range(k)))
        print("SPEED tika",name,f,k,"files, 4 at once:",round(time.time()-s,1),"s",dict(codes))
