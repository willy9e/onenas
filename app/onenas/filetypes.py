"""What a file is by its name alone: a tag, and the category it goes in when nothing in it says a better one.

This is for the files that say little or nothing themselves: disk images, installers, app data, fonts, logs, temporary
files. Before, they were all Uncategorized under "Other". Everyday files aren't here: pictures, videos, music, PDFs and
office documents have File type to find them by, and get their category from what's in them. Nor are the ones their own
reader tags (formats.py: 3D prints, calendars, contacts, GPS tracks, bank exports).

An ending belongs to one tag only. Add one to a line below and the files that have it already are tagged at the next start.
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
from collections import defaultdict
from typing import Any, NamedTuple

from . import config, db

log = logging.getLogger("onenas.filetypes")

CODE, SOFTWARE, MEDIA, ARCHIVES, PERSONAL, FINANCE, OTHER = (
    "Projects & Code", "Software & Installers", "Media", "Archives", "Personal", "Taxes & Finance", "Other")

# tag, category, endings
TYPES: list[tuple[str, str, str]] = [
    # ---- software
    ("iso", SOFTWARE, "iso"),
    ("disk image", SOFTWARE, "img dmg cue ccd nrg mdf mds cdr toast isz udf daa uif wim esd swm ffu smi sparseimage ima vfd adf d64"),
    ("installer", SOFTWARE, "exe msi msix msixbundle appx appxbundle msp msu pkg mpkg deb rpm appimage snap flatpak flatpakref run cab xpi crx vsix spk qpkg "
                            "apk apks xapk aab ipa xip"),
    ("virtual machine", SOFTWARE, "vmdk qcow qcow2 vdi vhd vhdx avhdx hdd vmx vmxf vmem vmsn vmsd vmss nvram ova ovf vbox vbox-prev pvm pvs utm"),
    ("firmware", SOFTWARE, "rom bios uf2 dfu trx chk ubi squashfs ipsw efi fwu cap"),
    ("driver", SOFTWARE, "inf sys drv kext cat ppd icc icm"),
    ("program file", SOFTWARE, "dll so dylib ocx ax cpl scr com lib a o ko mui pdb jar war ear class pyc pyo pyd whl egg gem nupkg wasm elc node beam mo nib car tlb"),
    ("font", SOFTWARE, "ttf otf ttc otc woff woff2 eot pfb pfm afm fon fnt dfont suit bdf pcf glyphs ufo vfb"),
    ("game", SOFTWARE, "nes sfc smc gb gbc gba nds 3ds cia n64 z64 v64 gcm wbfs wad rvz nsp xci nro chd cso pbp sms pce pak vpk bsp uasset umap unitypackage "
                       "assets ress rpf esm esp bsa ba2 pck wz mcworld mcpack mcaddon mca schem litematic"),
    ("game save", SOFTWARE, "sav save savegame srm state dsv ess fos vdf acf"),
    # ---- code, settings and data
    ("code", CODE, "py pyw pyi pyx js mjs cjs jsx ts tsx go rs java kt kts scala groovy gradle c h cc cpp cxx hh hpp hxx ino m mm swift cs csx fs fsx vb vbs vba bas "
                   "frm php phtml rb erb pl pm lua r rmd jl dart ex exs erl hrl hs lhs elm clj cljs cljc edn lisp lsp cl el scm rkt ml mli nim zig d pas pp dpr f f90 "
                   "f95 for cob cbl ada adb ads asm s v vh sv svh vhdl tcl awk sed coffee vue svelte astro sol move proto thrift graphql gql hbs ejs pug jade "
                   "mustache twig jinja j2 liquid xaml qml glsl hlsl vert frag geom comp shader metal cu cuh cmake mk mak sln csproj vbproj fsproj vcxproj "
                   "pbxproj xcscheme xcworkspacedata storyboard xib strings xcstrings au3 ahk applescript scpt gd tscn tres"),
    ("script", CODE, "sh bash zsh fish ksh csh ps1 psm1 psd1 bat cmd command"),
    ("web page", CODE, "html htm xhtml shtml mht mhtml webarchive css scss sass less asp aspx jsp cshtml razor map wpress"),
    ("xml", CODE, "xml xsd xsl xslt dtd rss atom rdf owl wsdl xlf xliff resx plist"),
    ("json", CODE, "json jsonl ndjson json5 jsonc geojson topojson har ipynb webmanifest"),
    ("settings", CODE, "yaml yml toml ini cfg conf config cnf properties prefs env reg pol editorconfig desktop service timer socket mobileconfig rdp ovpn nmconnection "
                       "tf tfvars hcl nix lock theme itermcolors"),
    ("database", CODE, "db db3 sqlite sqlite3 sqlitedb s3db sl3 mdb accdb accde ldf ndf myd myi ibd dbf fdb gdb nsf kdb realm sql sqlite-wal sqlite-shm "
                       "sqlite-journal db-wal db-shm db-journal wal rdb aof ldb sst duckdb odb fmp12 fp7"),
    ("data", CODE, "parquet avro orc feather arrow h5 hdf5 hdf nc cdf mat npy npz pkl pickle joblib rds rda rdata dta sas7bdat por jmp arff libsvm tfrecord "
                   "fits fit fts dcm dicom nii grib grib2 las laz shp shx prj sbn sbx gpkg mbtiles osm pbf dem hgt pcap pcapng evtx etl bag"),
    ("ai model", CODE, "gguf ggml safetensors ckpt pt pth onnx tflite pb mlmodel mlpackage keras caffemodel llamafile"),
    ("log", CODE, "log trace out err dmp mdmp crash ips stackdump hprof blg"),
    ("cad", CODE, "dwg dxf dwf dwt dgn skp skb rvt rfa rte ifc sldprt sldasm slddrw ipt iam idw catpart catproduct prt 3dm igs iges sat x_t x_b f3d f3z fcstd "
                  "brep scad jt par psm vwx pln sch brd kicad_pcb kicad_sch kicad_pro gbr gtl gbl drl dsn"),
    ("3d model", CODE, "fbx glb gltf usd usda usdc usdz blend blend1 c4d max ma mb lwo lws dae abc ply wrl x3d vrm bvh ztl zpr zbp spp sbsar mtl amf ctb cbddlp photon sl1 lys"),
    ("version control", CODE, "patch diff rej orig bundle gitmodules"),
    ("translation", CODE, "po pot arb tmx"),
    # ---- creative work
    ("subtitles", MEDIA, "srt vtt ass ssa sub idx sup sbv smil ttml dfxp lrc"),
    ("playlist", MEDIA, "m3u m3u8 pls xspf wpl asx"),
    ("photoshop", MEDIA, "psd psb abr atn grd pat asl psdt"),
    ("design file", MEDIA, "ai ait indd indt idml inx eps ps cmx afdesign afphoto afpub sketch fig xd xcf kra ora clip csp procreate svgz emf wmf wpg swf fla xfl "
                           "drawio vsd vsdx vss vst puml dot gv excalidraw pub qxd qxp sla rp bmpr"),
    ("photo editing", MEDIA, "xmp lrtemplate lrcat lrprev cube 3dl look dcp lcp cos cop cof costyle pp3 dop on1 thm aae picasa exr hdr dds"),
    ("video project", MEDIA, "prproj prel aep aepx aet mogrt ffx drp drt dra veg vf fcpxml fcpxmld imovieproj imoviemobile camproj tscproj kdenlive mlt osp wlmp vpj edl aaf otio "
                             "braw r3d ari cine sesx ppj dvdproj pek cfa insp"),
    ("music project", MEDIA, "als alc alp adg adv flp fst logic logicx band cpr npr ptf pts rpp song aup aup3 reason rns rsn cwp sng omf mid midi kar syx sf2 sfz "
                             "nki nkx nkm vst3 vstpreset fxp fxb asd mscz mscx musicxml mxl sib gp gp3 gp4 gp5 gtp ptb"),
    ("sound", MEDIA, "aif aifc aa aax aaxc amr ape au snd ac3 eac3 dts mka mpc oga ra ram caf dsf dff tta wv spx mp2 mpga weba voc gsm m4r m4p it xm s3m rmi"),
    ("e-book", PERSONAL, "epub mobi azw azw1 azw3 azw4 kfx prc fb2 lit lrf cbz cbr cb7 cbt djvu djv ibooks acsm opf"),
    # ---- archives and backups
    ("archive", ARCHIVES, "zip zipx rar 7z tar gz tgz bz2 tbz tbz2 xz txz lz lz4 lzma tlz zst tzst z lzh lha arj ace arc cpio sit sitx hqx alz br par2 sfv md5 sha1 "
                          "sha256 sha512 torrent nzb"),
    ("backup", ARCHIVES, "bak bak1 bak2 bkp bkf bku backup old tib tibx gho v2i spf mrimg mrbak vbk vib vrb vbm adi afi ab hbk dss abk ibackup mdbackup mddata mdinfo "
                         "sparsebundle arq dup difflist"),
    # ---- personal papers and accounts
    ("notes", PERSONAL, "one onetoc2 onepkg enex note notes gnote org tex bib ris enl nbib rst adoc asciidoc textile wiki mmap xmind opml scriv scrivx fdx fountain "
                        "goodnotes notability nb"),
    ("text document", PERSONAL, "wpd wps wri wp5 wp6 lwp docm dotx dotm ott fodt abw sxw hwp hwpx gdoc gsheet gslides gdraw gform glink oxps xps xfdf fdf "
                                "xlsb xlt xltx xltm xlam xla xlr slk dif ots fods qpw wk1 wk3 wk4 wb2 wks pps ppsx ppsm potx potm pptm otp fodp odg otg odf odm mpp mpt"),
    ("email archive", PERSONAL, "emlx emlxpart mbx dbx olm nst nk2 oft tnef ldif"),
    ("health data", PERSONAL, "tcx fitlog hrm sml edf"),
    ("password or key", PERSONAL, "kdbx agilekeychain opvault 1pux 1pif psafe3 pem crt cer der p7b p7c p7s p7m pfx p12 jks keystore ppk asc gpg pgp sig csr crl age kbx "
                                  " wallet"),
    ("finance software", FINANCE, "qbw qbb qbm qba qbx qdf qdb qdt qph qel qif tax tax2018 tax2019 tax2020 tax2021 tax2022 tax2023 tax2024 tax2025 tax2026 t18 t19 t20 t21 t22 "
                                  "t23 t24 t25 mny moneywell gnucash ynab4 aba mt940 camt xbrl ach"),
    # ---- what programs leave lying around
    ("temporary", OTHER, "tmp temp part partial crdownload download opdownload !ut !qb bc! aria2 swp swo swn cache crswap fuse_hidden unfinished filepart td cfg~ gid laccdb"),
    ("shortcut", OTHER, "lnk url webloc inetloc fileloc pif scf library-ms searchconnector-ms appref-ms website alias"),
    ("app data", SOFTWARE, "dat bin data blob pma localstorage localstorage-wal savedstate savedsearch ds_store rsrc pack rcc asar xpt mozlz4 jsonlz4 manifest metadata "
                           "sqm etag dictionary dic aff lex hlp chm cnt mst dtbase2 photoslibrary loc mab msf nsi tdb tbn nfo sdb adm admx adml automaticdestinations-ms "
                           "customdestinations-ms pf regtrans-ms blf"),
    ("help file", SOFTWARE, "info hxs man"),
]

# Files known by their whole name (small letters)
NAMES: list[tuple[str, str, str]] = [
    ("settings", CODE, ".bashrc .zshrc .profile .bash_profile .zprofile .zshenv .vimrc .npmrc .gitconfig .gitignore .gitattributes .dockerignore .editorconfig .env .htaccess "
                       ".eslintrc .prettierrc .babelrc .wgetrc .curlrc .inputrc .tmux.conf .screenrc .nanorc .condarc .yarnrc .nvmrc hosts fstab crontab procfile pipfile "
                       "requirements.txt go.mod go.sum codeowners"),
    ("code", CODE, "dockerfile containerfile makefile gnumakefile cmakelists.txt jenkinsfile vagrantfile rakefile gemfile brewfile podfile fastfile justfile build workspace "
                   "configure"),
    ("log", CODE, ".bash_history .zsh_history .python_history .lesshst .viminfo syslog dmesg"),
    ("password or key", PERSONAL, "id_rsa id_dsa id_ecdsa id_ed25519 id_rsa.pub id_dsa.pub id_ecdsa.pub id_ed25519.pub authorized_keys known_hosts .htpasswd .netrc .pgpass"),
    ("app data", SOFTWARE, ".ds_store thumbs.db ehthumbs.db desktop.ini folder.jpg.meta .localized .volumeicon.icns ntuser.dat ntuser.ini pagefile.sys hiberfil.sys "
                           "swapfile.sys .nomedia .picasa.ini autorun.inf .com.apple.timemachine.donotpresent"),
    ("version control", CODE, ".gitmodules .gitkeep .mailmap"),
]

# And by the shape of it, before the ending counts
SHAPES: list[tuple[str, str, str]] = [
    ("temporary", OTHER, r"^~\$|^\.~lock\..+#$|^~wrl\d+|^\.fuse_hidden|^\.nfs[0-9a-f]+$|^\.sync-conflict|\.sb-[0-9a-f]{8}-\w+$|^\.goutputstream-|~$|^#.+#$"),
    ("archive", ARCHIVES, r"\.(r\d\d|s\d\d|z\d\d|part\d+\.rar|7z\.\d{3}|zip\.\d{3}|rar\.\d{3}|\d{3})$"),
    ("log", CODE, r"\.log[.-][\w.-]+$|^hs_err_pid\d+|^core\.\d+$"),
    ("program file", SOFTWARE, r"\.so(\.\d+)+$"),
    ("backup", ARCHIVES, r"\.(bak|backup|old|orig)[._-]?\d+$"),
]


class Type(NamedTuple):
    tag: str
    category: str


_EXT = {"." + e: Type(tag, cat) for tag, cat, ends in TYPES for e in ends.split()}
_NAME = {n: Type(tag, cat) for tag, cat, names in NAMES for n in names.split()}
_SHAPE = [(re.compile(rx), Type(tag, cat)) for tag, cat, rx in SHAPES]


def look(name: str) -> Type | None:
    """What a file with this name is, or None for an everyday file and for one nobody listed."""
    low = os.path.basename(name).lower()
    if hit := _NAME.get(low):
        return hit
    for rx, t in _SHAPE:
        if rx.search(low):
            return t
    return _EXT.get(os.path.splitext(low)[1])


def category(t: Type) -> str | None:
    """Its category, when that's on your list."""
    return t.category if t.category in config.CATEGORIES else None


def fill(name: str, found: dict[str, Any]) -> dict[str, Any]:
    """Add what the name says to what was found in the file. A category from what's in it stays, unless it's only "Other"."""
    if t := look(name):
        tags = list(found.get("tags") or [])
        found["tags"] = tags if t.tag in tags else [*tags[:11], t.tag]
        if found.get("category") in (None, OTHER):
            found["category"] = category(t) or found.get("category")
    return found


def tag_older(conn, size: int = 5000) -> int:
    """The files that were read before this list, or before a line was added to it: once for each version of the list.
    Nothing is read again. What you changed by hand is left as it is, and so is a category a file has."""
    version = hashlib.sha256(repr((TYPES, NAMES, SHAPES)).encode()).hexdigest()[:16]
    if db.get_state(conn, "filetypes_seen") == version:
        return 0
    last = n = 0
    while rows := conn.execute("SELECT id, name FROM items WHERE id > %s AND status IN ('extracted', 'done') AND NOT locked ORDER BY id LIMIT %s", (last, size)).fetchall():
        last = rows[-1]["id"]
        same: dict[Type, list[int]] = defaultdict(list)
        for r in rows:
            if t := look(r["name"]):
                same[t].append(r["id"])
        for t, ids in same.items():
            cat = category(t)
            n += conn.execute("""UPDATE items SET category = coalesce(category, %s::text), updated_at = now(),
                                        tags = CASE WHEN %s::text = ANY(coalesce(tags, '{}')) THEN tags ELSE coalesce(tags, '{}') || %s::text END
                                 WHERE id = ANY(%s) AND NOT locked
                                   AND (NOT %s::text = ANY(coalesce(tags, '{}')) OR (category IS NULL AND %s::text IS NOT NULL))""",
                              (cat, t.tag, t.tag, ids, t.tag, cat)).rowcount
    db.set_state(conn, "filetypes_seen", version)
    if n:
        log.info("tagged %d files by what kind of file they are", n)
    return n
