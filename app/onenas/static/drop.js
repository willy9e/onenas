/* The upload link's page (uploads.py): sends the chosen files one after another. */
(() => {
  const box = document.getElementById("drop"), list = document.getElementById("list"), input = document.getElementById("files"), who = document.getElementById("who");
  const area = box.querySelector(".drop"), queue = []; let busy = false;
  const size = n => n > 1e9 ? (n / 1073741824).toFixed(1) + " GB" : n > 1e6 ? (n / 1048576).toFixed(1) + " MB" : Math.max(1, Math.round(n / 1024)) + " KB";
  function row(f) {
    const el = document.createElement("div"); el.className = "f";
    const nm = document.createElement("span"); nm.className = "grow nm"; nm.textContent = f.name;
    const sz = document.createElement("span"); sz.className = "muted"; sz.textContent = size(f.size);
    const st = document.createElement("span"); st.textContent = "Waiting"; st.className = "muted"; el.append(nm, sz, st); list.append(el); return st;
  }
  function send(f, st) {
    return new Promise(done => {
      const x = new XMLHttpRequest(), bar = document.createElement("progress"); bar.max = 1; bar.value = 0; st.textContent = ""; st.append(bar);
      x.open("PUT", `/u/${box.dataset.token}/file?name=${encodeURIComponent(f.name)}&who=${encodeURIComponent(who ? who.value.trim() : "")}`);
      x.upload.onprogress = e => { if (e.lengthComputable) bar.value = e.loaded / e.total; };
      const end = (ok, text) => { st.textContent = text; st.className = ok ? "ok" : "bad"; done(); };
      x.onload = () => { let d = ""; try { d = JSON.parse(x.responseText).detail || ""; } catch { /* plain */ } end(x.status < 300, x.status < 300 ? "Sent" : d || "Didn't go through"); };
      // the browser says no more than that it failed, also when it's the file that couldn't be read: a folder was dropped, or it was moved away
      x.onerror = () => (f.size ? f.slice(0, 1) : f).arrayBuffer().then(() => end(false, "Didn't go through; check your connection"),
        () => end(false, "Couldn't be read here. If it's a folder, open it and choose the files in it"));
      x.send(f);
    });
  }
  async function run() { if (busy) return; busy = true; while (queue.length) { const [f, st] = queue.shift(); await send(f, st); } busy = false; }
  function add(files) {
    if (who && !who.value.trim()) { who.focus(); who.placeholder = "Please type your name first"; return; }
    for (const f of files) queue.push([f, row(f)]); run();
  }
  document.getElementById("pick").onclick = () => { if (who && !who.value.trim()) add([]); else input.click(); };
  input.onchange = () => { add([...input.files]); input.value = ""; };
  for (const t of ["dragenter", "dragover"]) area.addEventListener(t, e => { e.preventDefault(); area.classList.add("over"); });
  for (const t of ["dragleave", "drop"]) area.addEventListener(t, e => { e.preventDefault(); area.classList.remove("over"); });
  area.addEventListener("drop", e => add([...e.dataTransfer.files]));
  addEventListener("beforeunload", e => { if (busy) e.preventDefault(); });
})();
