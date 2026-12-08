# SPDX-License-Identifier: GPL-2.0-or-later
"""Convertisseur HEIC/HEIF -> JPEG / PNG / PDF pour Windows (interface Tkinter).

La conversion tourne dans un pool de processus (1 par cœur) ; l'interface
reçoit les résultats via une file d'attente lue avec root.after.
Les fichiers originaux ne sont jamais modifiés.
"""
from __future__ import annotations

import multiprocessing
import os
import queue
import sys
import threading
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

HEIF_EXTS = {".heic", ".heif", ".hif"}
EXIF_ORIENTATION = 0x0112
PNG_COMPRESS_LEVEL = 1  # 6 (défaut Pillow) est ~3x plus lent pour un gain de taille modeste


# --------------------------------------------------------------------------
# Conversion (exécutée dans les processus workers)
# --------------------------------------------------------------------------

def worker_init() -> None:
    import pillow_heif
    pillow_heif.register_heif_opener()


def _clean_exif(exif_bytes: bytes | None) -> bytes | None:
    """libheif applique déjà la rotation : on force Orientation=1 pour éviter
    qu'une visionneuse tourne l'image une seconde fois."""
    if not exif_bytes:
        return None
    from PIL import Image
    try:
        exif = Image.Exif()
        exif.load(exif_bytes)
        if exif.get(EXIF_ORIENTATION, 1) != 1:
            exif[EXIF_ORIENTATION] = 1
        return exif.tobytes()
    except Exception:
        return None  # EXIF illisible : on l'abandonne plutôt que d'échouer


def _flatten_on_white(img):
    from PIL import Image
    if img.mode in ("RGBA", "LA", "PA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        bg = Image.new("RGB", rgba.size, (255, 255, 255))
        bg.paste(rgba, mask=rgba.getchannel("A"))
        return bg
    return img if img.mode in ("RGB", "L") else img.convert("RGB")


def _open_unique(directory: Path, stem: str, ext: str):
    """Crée le fichier de sortie de façon exclusive (mode 'xb') : jamais
    d'écrasement, même si deux workers visent le même nom en même temps."""
    n = 0
    while True:
        name = f"{stem}{ext}" if n == 0 else f"{stem}_{n}{ext}"
        path = directory / name
        try:
            return path, open(path, "xb")
        except FileExistsError:
            n += 1


def _save(img, info: dict, directory: Path, stem: str, fmt: str, quality: int) -> str:
    exif = _clean_exif(info.get("exif"))
    icc = info.get("icc_profile")
    kwargs = {}
    if exif:
        kwargs["exif"] = exif
    if icc:
        kwargs["icc_profile"] = icc

    if fmt == "JPEG":
        img = _flatten_on_white(img)
        kwargs.update(quality=quality, optimize=False, subsampling=0 if quality >= 90 else 2)
        ext = ".jpg"
    else:
        if img.mode not in ("RGB", "RGBA", "L", "LA", "I;16", "P"):
            img = img.convert("RGBA" if "A" in img.mode else "RGB")
        kwargs.update(compress_level=PNG_COMPRESS_LEVEL)
        ext = ".png"

    path, fh = _open_unique(directory, stem, ext)
    try:
        with fh:
            img.save(fh, fmt, **kwargs)
    except BaseException:
        try:
            path.unlink()
        except OSError:
            pass
        raise
    return str(path)


A4_LONG, A4_SHORT = 842.0, 595.0  # points PDF (1/72 pouce)


def _jpeg_bytes(img, quality: int) -> tuple[bytes, int, int, str]:
    import io
    img = _flatten_on_white(img)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality, subsampling=0 if quality >= 90 else 2)
    return buf.getvalue(), img.width, img.height, img.mode


def write_pdf(fh, pages) -> int:
    """Écrit un PDF minimal : une page par image JPEG, intégrée telle quelle
    (filtre DCTDecode, sans réencodage). `pages` : liste de callables qui
    renvoient (jpeg_bytes, largeur, hauteur, mode) — chargés un par un pour
    limiter la mémoire. Chaque page est ajustée au format A4 (portrait ou
    paysage selon l'image). Renvoie le nombre de pages."""
    n = len(pages)
    offsets: list[int] = []
    pos = 0

    def out(data: bytes) -> None:
        nonlocal pos
        fh.write(data)
        pos += len(data)

    def obj(num: int, body: bytes, stream: bytes | None = None) -> None:
        offsets.append(pos)
        out(f"{num} 0 obj\n".encode() + body)
        if stream is not None:
            out(b"\nstream\n")
            out(stream)
            out(b"\nendstream")
        out(b"\nendobj\n")

    out(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    kids = " ".join(f"{3 + 3 * i} 0 R" for i in range(n))
    obj(1, b"<< /Type /Catalog /Pages 2 0 R >>")
    obj(2, f"<< /Type /Pages /Count {n} /Kids [{kids}] >>".encode())
    for i, load in enumerate(pages):
        data, w, h, mode = load()
        page_no, img_no, content_no = 3 + 3 * i, 4 + 3 * i, 5 + 3 * i
        scale = min(A4_LONG / max(w, h), A4_SHORT / min(w, h))
        pw, ph = w * scale, h * scale
        cs = "/DeviceGray" if mode == "L" else "/DeviceRGB"
        obj(page_no, (f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {pw:.2f} {ph:.2f}] "
                      f"/Resources << /XObject << /Im0 {img_no} 0 R >> >> "
                      f"/Contents {content_no} 0 R >>").encode())
        obj(img_no, (f"<< /Type /XObject /Subtype /Image /Width {w} /Height {h} "
                     f"/ColorSpace {cs} /BitsPerComponent 8 /Filter /DCTDecode "
                     f"/Length {len(data)} >>").encode(), data)
        content = f"q {pw:.2f} 0 0 {ph:.2f} 0 0 cm /Im0 Do Q".encode()
        obj(content_no, f"<< /Length {len(content)} >>".encode(), content)
    xref = pos
    total = 3 + 3 * n
    out(f"xref\n0 {total}\n0000000000 65535 f \n".encode())
    for off in offsets:
        out(f"{off:010d} 00000 n \n".encode())
    out(f"trailer\n<< /Size {total} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return n


def _save_pdf(img, directory: Path, stem: str, quality: int) -> str:
    page = _jpeg_bytes(img, quality)
    path, fh = _open_unique(directory, stem, ".pdf")
    try:
        with fh:
            write_pdf(fh, [lambda: page])
    except BaseException:
        try:
            path.unlink()
        except OSError:
            pass
        raise
    return str(path)


def _save_temp_jpeg(img, tmp_dir: Path, quality: int) -> str:
    """Mode « un seul PDF » : chaque image est encodée par un worker dans un
    fichier temporaire ; le PDF est assemblé à la fin, dans l'ordre de la liste."""
    import tempfile
    data, w, h, mode = _jpeg_bytes(img, quality)
    fd, name = tempfile.mkstemp(suffix=f"_{w}x{h}_{mode}.jpg", dir=tmp_dir)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    return name


def _temp_page_loader(name: str):
    def load():
        return (Path(name).read_bytes(), *_parse_dims(name))
    return load


def _parse_dims(name: str) -> tuple[int, int, str]:
    dims, mode = Path(name).stem.rsplit("_", 2)[1:]
    w, h = dims.split("x")
    return int(w), int(h), mode


def assemble_pdf(temp_jpegs: list[str], dest: Path) -> tuple[str, int]:
    """Assemble les JPEG temporaires (dans l'ordre) en un seul PDF.
    Ne remplace jamais un fichier existant : suffixe _1, _2… si besoin."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    path, fh = _open_unique(dest.parent, dest.stem, ".pdf")
    try:
        with fh:
            n = write_pdf(fh, [_temp_page_loader(t) for t in temp_jpegs])
    except BaseException:
        try:
            path.unlink()
        except OSError:
            pass
        raise
    return str(path), n


def _emit(img, info: dict, directory: Path, stem: str, fmt: str, quality: int,
          tmp_dir: str | None) -> str:
    if fmt == "PDF":
        if tmp_dir:
            return _save_temp_jpeg(img, Path(tmp_dir), quality)
        return _save_pdf(img, directory, stem, quality)
    return _save(img, info, directory, stem, fmt, quality)


def convert_file(src: str, out_dir: str | None, fmt: str, quality: int,
                 all_images: bool, tmp_dir: str | None = None
                 ) -> tuple[str, list[str], str | None]:
    """Convertit un fichier. Renvoie (source, [sorties], message d'erreur ou None).
    fmt : "JPEG", "PNG" ou "PDF". Si tmp_dir est donné (mode « un seul PDF »),
    les sorties sont des JPEG temporaires à assembler ensuite.
    Ne lève jamais d'exception : un fichier corrompu n'arrête pas le lot."""
    src_path = Path(src)
    outputs: list[str] = []
    try:
        import pillow_heif
        from PIL import Image

        directory = Path(out_dir) if out_dir else src_path.parent
        if not tmp_dir:
            directory.mkdir(parents=True, exist_ok=True)
        stem = src_path.stem

        heif = pillow_heif.open_heif(src_path, convert_hdr_to_8bit=True)
        count = len(heif)
        if all_images and count > 1:
            for i in range(count):
                frame = heif[i]
                img = frame.to_pillow()
                outputs.append(_emit(img, frame.info, directory, f"{stem}_{i}", fmt, quality, tmp_dir))
        else:
            with Image.open(src_path) as img:  # image principale
                img.load()
                outputs.append(_emit(img, img.info, directory, stem, fmt, quality, tmp_dir))
        return src, outputs, None
    except Exception as exc:  # noqa: BLE001
        msg = str(exc) or type(exc).__name__
        return src, outputs, f"{type(exc).__name__} : {msg}"


# --------------------------------------------------------------------------
# Interface graphique
# --------------------------------------------------------------------------

def find_heif_files(folder: Path, recursive: bool) -> list[Path]:
    it = folder.rglob("*") if recursive else folder.glob("*")
    return sorted(p for p in it if p.is_file() and p.suffix.lower() in HEIF_EXTS)


class App:
    def __init__(self, root) -> None:
        import tkinter as tk
        from tkinter import ttk

        self.tk = tk
        self.root = root
        self.files: list[Path] = []
        self.file_set: set[str] = set()
        self.events: queue.Queue = queue.Queue()
        self.cancel_event = threading.Event()
        self.running = False
        self.last_output_dirs: list[str] = []

        root.title("Convertisseur HEIC → JPEG / PNG / PDF")
        root.minsize(720, 560)

        self.var_recursive = tk.BooleanVar(value=True)
        self.var_format = tk.StringVar(value="JPEG")
        self.var_pdf_mode = tk.StringVar(value="each")
        self.var_quality = tk.IntVar(value=90)
        self.var_out_mode = tk.StringVar(value="beside")
        self.var_out_dir = tk.StringVar(value="")
        self.var_all = tk.StringVar(value="primary")
        self.var_count = tk.StringVar(value="0 fichier")
        self.var_progress_text = tk.StringVar(value="")

        pad = {"padx": 8, "pady": 4}
        main = ttk.Frame(root, padding=10)
        main.pack(fill="both", expand=True)
        main.columnconfigure(0, weight=1)
        main.rowconfigure(1, weight=1)

        # --- Sélection des fichiers
        bar = ttk.Frame(main)
        bar.grid(row=0, column=0, sticky="ew")
        ttk.Button(bar, text="Ajouter des fichiers…", command=self.add_files).pack(side="left")
        ttk.Button(bar, text="Ajouter un dossier…", command=self.add_folder).pack(side="left", padx=6)
        ttk.Checkbutton(bar, text="inclure les sous-dossiers", variable=self.var_recursive).pack(side="left")
        ttk.Button(bar, text="Vider la liste", command=self.clear_files).pack(side="right")
        ttk.Button(bar, text="Retirer la sélection", command=self.remove_selected).pack(side="right", padx=6)

        lst = ttk.Frame(main)
        lst.grid(row=1, column=0, sticky="nsew", pady=(6, 0))
        lst.columnconfigure(0, weight=1)
        lst.rowconfigure(0, weight=1)
        self.listbox = tk.Listbox(lst, selectmode="extended", activestyle="none")
        sb = ttk.Scrollbar(lst, orient="vertical", command=self.listbox.yview)
        self.listbox.configure(yscrollcommand=sb.set)
        self.listbox.grid(row=0, column=0, sticky="nsew")
        sb.grid(row=0, column=1, sticky="ns")
        self.listbox.bind("<Delete>", lambda e: self.remove_selected())
        ttk.Label(main, textvariable=self.var_count).grid(row=2, column=0, sticky="w", pady=(2, 6))

        # --- Options
        opts = ttk.LabelFrame(main, text="Options", padding=6)
        opts.grid(row=3, column=0, sticky="ew")
        opts.columnconfigure(2, weight=1)

        ttk.Label(opts, text="Format :").grid(row=0, column=0, sticky="w", **pad)
        fmt = ttk.Frame(opts)
        fmt.grid(row=0, column=1, columnspan=3, sticky="w")
        ttk.Radiobutton(fmt, text="JPEG", value="JPEG", variable=self.var_format,
                        command=self._sync_quality).pack(side="left")
        ttk.Radiobutton(fmt, text="PNG", value="PNG", variable=self.var_format,
                        command=self._sync_quality).pack(side="left", padx=10)
        ttk.Radiobutton(fmt, text="PDF", value="PDF", variable=self.var_format,
                        command=self._sync_quality).pack(side="left")
        ttk.Label(fmt, text="     Qualité JPEG :").pack(side="left")
        self.scale = ttk.Scale(fmt, from_=1, to=100, length=180, orient="horizontal",
                               command=lambda v: self.var_quality.set(int(float(v))))
        self.scale.set(90)
        self.scale.pack(side="left", padx=6)
        self.lbl_quality = ttk.Label(fmt, textvariable=self.var_quality, width=4)
        self.lbl_quality.pack(side="left")

        pdfrow = ttk.Frame(opts)
        pdfrow.grid(row=4, column=1, columnspan=3, sticky="w")
        self.rb_pdf = [
            ttk.Radiobutton(pdfrow, text="un PDF par image", value="each", variable=self.var_pdf_mode),
            ttk.Radiobutton(pdfrow, text="un seul PDF avec toutes les images",
                            value="single", variable=self.var_pdf_mode),
        ]
        self.rb_pdf[0].pack(side="left")
        self.rb_pdf[1].pack(side="left", padx=10)
        self.lbl_pdf = ttk.Label(opts, text="PDF :")
        self.lbl_pdf.grid(row=4, column=0, sticky="w", **pad)

        ttk.Label(opts, text="Sortie :").grid(row=1, column=0, sticky="w", **pad)
        ttk.Radiobutton(opts, text="à côté des originaux", value="beside",
                        variable=self.var_out_mode, command=self._sync_out).grid(row=1, column=1, sticky="w")
        out = ttk.Frame(opts)
        out.grid(row=2, column=1, columnspan=3, sticky="ew")
        out.columnconfigure(1, weight=1)
        ttk.Radiobutton(out, text="dossier :", value="custom", variable=self.var_out_mode,
                        command=self._sync_out).grid(row=0, column=0, sticky="w")
        self.entry_out = ttk.Entry(out, textvariable=self.var_out_dir)
        self.entry_out.grid(row=0, column=1, sticky="ew", padx=6)
        self.btn_out = ttk.Button(out, text="Choisir…", command=self.choose_out_dir)
        self.btn_out.grid(row=0, column=2)

        ttk.Label(opts, text="Plusieurs images :").grid(row=3, column=0, sticky="w", **pad)
        multi = ttk.Frame(opts)
        multi.grid(row=3, column=1, columnspan=3, sticky="w")
        ttk.Radiobutton(multi, text="image principale seulement", value="primary",
                        variable=self.var_all).pack(side="left")
        ttk.Radiobutton(multi, text="toutes les images (nom_0, nom_1…)", value="all",
                        variable=self.var_all).pack(side="left", padx=10)

        # --- Lancement / progression
        run = ttk.Frame(main)
        run.grid(row=4, column=0, sticky="ew", pady=(8, 4))
        run.columnconfigure(1, weight=1)
        self.btn_start = ttk.Button(run, text="Convertir", command=self.start)
        self.btn_start.grid(row=0, column=0)
        self.progress = ttk.Progressbar(run, mode="determinate")
        self.progress.grid(row=0, column=1, sticky="ew", padx=8)
        ttk.Label(run, textvariable=self.var_progress_text, width=22).grid(row=0, column=2)
        self.btn_cancel = ttk.Button(run, text="Annuler", command=self.cancel, state="disabled")
        self.btn_cancel.grid(row=0, column=3, padx=(0, 6))
        self.btn_open = ttk.Button(run, text="Ouvrir le dossier de sortie",
                                   command=self.open_output, state="disabled")
        self.btn_open.grid(row=0, column=4)

        # --- Journal
        logf = ttk.LabelFrame(main, text="Journal", padding=4)
        logf.grid(row=5, column=0, sticky="nsew")
        main.rowconfigure(5, weight=0)
        logf.columnconfigure(0, weight=1)
        self.log = tk.Text(logf, height=8, wrap="word", state="disabled", font="TkDefaultFont")
        lsb = ttk.Scrollbar(logf, orient="vertical", command=self.log.yview)
        self.log.configure(yscrollcommand=lsb.set)
        self.log.grid(row=0, column=0, sticky="nsew")
        lsb.grid(row=0, column=1, sticky="ns")
        self.log.tag_configure("err", foreground="#b00020")
        self.log.tag_configure("ok", foreground="#1b6e20")

        self._sync_quality()
        self._sync_out()
        root.protocol("WM_DELETE_WINDOW", self.on_close)

    # ---- helpers UI
    def _sync_quality(self) -> None:
        fmt = self.var_format.get()
        self.scale.state(["!disabled"] if fmt in ("JPEG", "PDF") else ["disabled"])
        for rb in self.rb_pdf:
            rb.state(["!disabled"] if fmt == "PDF" else ["disabled"])

    def _sync_out(self) -> None:
        custom = self.var_out_mode.get() == "custom"
        self.entry_out.configure(state="normal" if custom else "disabled")
        self.btn_out.configure(state="normal" if custom else "disabled")

    def _log(self, text: str, tag: str | None = None) -> None:
        self.log.configure(state="normal")
        self.log.insert("end", text + "\n", tag or ())
        self.log.see("end")
        self.log.configure(state="disabled")

    def _refresh_count(self) -> None:
        n = len(self.files)
        self.var_count.set(f"{n} fichier" + ("s" if n > 1 else ""))

    def _add_paths(self, paths) -> int:
        added = 0
        for p in paths:
            p = Path(p).resolve()
            key = os.path.normcase(str(p))
            if key in self.file_set:
                continue
            self.file_set.add(key)
            self.files.append(p)
            self.listbox.insert("end", str(p))
            added += 1
        self._refresh_count()
        return added

    # ---- actions
    def add_files(self) -> None:
        from tkinter import filedialog
        paths = filedialog.askopenfilenames(
            title="Choisir des images HEIC",
            filetypes=[("Images HEIC/HEIF", "*.heic *.heif *.hif"), ("Tous les fichiers", "*.*")])
        if paths:
            self._add_paths(paths)

    def add_folder(self) -> None:
        from tkinter import filedialog
        folder = filedialog.askdirectory(title="Choisir un dossier")
        if not folder:
            return
        found = find_heif_files(Path(folder), self.var_recursive.get())
        added = self._add_paths(found)
        self._log(f"{folder} : {len(found)} fichier(s) HEIC trouvé(s), {added} ajouté(s).")

    def remove_selected(self) -> None:
        if self.running:
            return
        for idx in reversed(self.listbox.curselection()):
            p = self.files.pop(idx)
            self.file_set.discard(os.path.normcase(str(p)))
            self.listbox.delete(idx)
        self._refresh_count()

    def clear_files(self) -> None:
        if self.running:
            return
        self.files.clear()
        self.file_set.clear()
        self.listbox.delete(0, "end")
        self._refresh_count()

    def choose_out_dir(self) -> None:
        from tkinter import filedialog
        folder = filedialog.askdirectory(title="Dossier de sortie")
        if folder:
            self.var_out_dir.set(folder)

    def open_output(self) -> None:
        if self.last_output_dirs:
            try:
                os.startfile(self.last_output_dirs[0])  # type: ignore[attr-defined]
            except OSError as exc:
                self._log(f"Impossible d'ouvrir le dossier : {exc}", "err")

    def _set_running(self, running: bool) -> None:
        self.running = running
        self.btn_start.configure(state="disabled" if running else "normal")
        self.btn_cancel.configure(state="normal" if running else "disabled")

    def start(self) -> None:
        from tkinter import messagebox
        if self.running:
            return
        if not self.files:
            messagebox.showinfo("Aucun fichier", "Ajoutez d'abord des fichiers ou un dossier.")
            return
        out_dir = None
        if self.var_out_mode.get() == "custom":
            out_dir = self.var_out_dir.get().strip()
            if not out_dir:
                messagebox.showwarning("Dossier de sortie", "Choisissez un dossier de sortie.")
                return
        jobs = [str(p) for p in self.files]
        fmt = self.var_format.get()
        quality = int(self.var_quality.get())
        all_images = self.var_all.get() == "all"

        single_pdf: Path | None = None
        if fmt == "PDF" and self.var_pdf_mode.get() == "single":
            from tkinter import filedialog
            name = filedialog.asksaveasfilename(
                title="Enregistrer le PDF", defaultextension=".pdf",
                initialdir=out_dir or str(self.files[0].parent), initialfile="images.pdf",
                filetypes=[("PDF", "*.pdf")], confirmoverwrite=False)
            if not name:
                return
            single_pdf = Path(name)

        self.cancel_event.clear()
        self.last_output_dirs = []
        self.btn_open.configure(state="disabled")
        self.progress.configure(maximum=len(jobs), value=0)
        self.var_progress_text.set(f"0 / {len(jobs)}")
        self._set_running(True)
        label = fmt + (" (un seul fichier)" if single_pdf else "")
        self._log(f"— Conversion de {len(jobs)} fichier(s) en {label}"
                  + (f", qualité {quality}" if fmt != "PNG" else "") + " —")
        self._t0 = time.perf_counter()
        self._stats = {"ok": 0, "err": 0, "images": 0}
        self._single_pdf = single_pdf
        threading.Thread(target=self._run_pool,
                         args=(jobs, out_dir, fmt, quality, all_images, single_pdf),
                         daemon=True).start()
        self.root.after(50, self._poll)

    def _run_pool(self, jobs, out_dir, fmt, quality, all_images, single_pdf) -> None:
        """Thread de fond : pilote le pool et pousse les résultats dans la file."""
        import shutil
        import tempfile
        workers = max(1, min(os.cpu_count() or 1, len(jobs)))
        tmp_dir = tempfile.mkdtemp(prefix="heic_pdf_") if single_pdf else None
        ordered: dict[int, list[str]] = {}
        try:
            with ProcessPoolExecutor(max_workers=workers, initializer=worker_init) as pool:
                futures = {pool.submit(convert_file, j, out_dir, fmt, quality, all_images, tmp_dir): i
                           for i, j in enumerate(jobs)}
                for fut in as_completed(futures):
                    if self.cancel_event.is_set():
                        for f in futures:
                            f.cancel()
                        break
                    try:
                        res = fut.result()
                    except Exception as exc:  # processus worker mort, etc.
                        res = (jobs[futures[fut]], [], f"{type(exc).__name__} : {exc}")
                    ordered[futures[fut]] = res[1]
                    self.events.put(("result", res))
            if single_pdf and not self.cancel_event.is_set():
                pages = [t for i in sorted(ordered) for t in ordered[i]]
                if pages:
                    self.events.put(("status", "Assemblage du PDF…"))
                    path, n = assemble_pdf(pages, single_pdf)
                    self.events.put(("pdf", (path, n)))
                else:
                    self.events.put(("fatal", "Aucune image convertie : PDF non créé."))
        except Exception as exc:
            self.events.put(("fatal", f"{type(exc).__name__} : {exc}"))
        finally:
            if tmp_dir:
                shutil.rmtree(tmp_dir, ignore_errors=True)
        self.events.put(("done", None))

    def _poll(self) -> None:
        done = False
        try:
            while True:
                kind, payload = self.events.get_nowait()
                if kind == "result":
                    self._on_result(*payload)
                elif kind == "fatal":
                    self._log(f"Erreur : {payload}", "err")
                elif kind == "status":
                    self.var_progress_text.set(payload)
                elif kind == "pdf":
                    path, n = payload
                    self._log(f"PDF créé : {path} ({n} page(s))", "ok")
                    self.last_output_dirs.insert(0, str(Path(path).parent))
                elif kind == "done":
                    done = True
        except queue.Empty:
            pass
        if done:
            self._finish()
        else:
            self.root.after(50, self._poll)

    def _on_result(self, src: str, outputs: list[str], error: str | None) -> None:
        if error:
            self._stats["err"] += 1
            self._log(f"✗ {src}\n    {error}", "err")
        else:
            self._stats["ok"] += 1
        self._stats["images"] += len(outputs)
        for o in ([] if self._single_pdf else outputs):  # JPEG temporaires : pas un dossier de sortie
            d = str(Path(o).parent)
            if d not in self.last_output_dirs:
                self.last_output_dirs.append(d)
        done = self._stats["ok"] + self._stats["err"]
        self.progress.configure(value=done)  # (step() reviendrait à 0 en atteignant le maximum)
        self.var_progress_text.set(f"{done} / {int(self.progress['maximum'])}")

    def _finish(self) -> None:
        self._set_running(False)
        s = self._stats
        dt = time.perf_counter() - self._t0
        status = "annulée" if self.cancel_event.is_set() else "terminée"
        self.var_progress_text.set(f"{s['ok'] + s['err']} / {int(self.progress['maximum'])}")
        self._log(f"Conversion {status} en {dt:.1f} s : {s['ok']} fichier(s) converti(s), "
                  f"{s['images']} image(s) créée(s), {s['err']} erreur(s).",
                  "err" if s["err"] else "ok")
        if self.last_output_dirs:
            self.btn_open.configure(state="normal")

    def cancel(self) -> None:
        if self.running:
            self.cancel_event.set()
            self._log("Annulation demandée (les conversions en cours se terminent)…")

    def on_close(self) -> None:
        self.cancel_event.set()
        self.root.destroy()


def collect_inputs(paths, recursive: bool) -> list[Path]:
    """Même règle de sélection que l'interface : extension .heic/.heif/.hif
    (insensible à la casse), fichiers uniquement, sans doublons."""
    seen: set[str] = set()
    result: list[Path] = []
    for raw_path in paths:
        p = Path(raw_path).resolve()
        found = find_heif_files(p, recursive) if p.is_dir() else (
            [p] if p.is_file() and p.suffix.lower() in HEIF_EXTS else [])
        for f in found:
            key = os.path.normcase(str(f))
            if key not in seen:
                seen.add(key)
                result.append(f)
    return result


def run_cli(argv: list[str]) -> int:
    """Mode sans interface (tests, scripts) :
    HeicConverter.exe --batch DOSSIER_OU_FICHIER... [--format jpeg|png|pdf]
        [--quality 90] [--out DOSSIER] [--recursive] [--all-images]
        [--pdf-single FICHIER.pdf] [--report rapport.txt]"""
    import argparse
    import shutil
    import tempfile

    report = None
    if "--report" in argv:
        i = argv.index("--report")
        if i + 1 < len(argv):
            report = open(argv[i + 1], "w", encoding="utf-8")
    if sys.stdout is None or report:  # exe --windowed : pas de console
        sys.stdout = sys.stderr = report or open(os.devnull, "w", encoding="utf-8")

    ap = argparse.ArgumentParser(prog="HeicConverter")
    ap.add_argument("--batch", nargs="+", required=True, metavar="CHEMIN")
    ap.add_argument("--format", choices=["jpeg", "png", "pdf"], default="jpeg")
    ap.add_argument("--quality", type=int, default=90)
    ap.add_argument("--out")
    ap.add_argument("--recursive", action="store_true")
    ap.add_argument("--all-images", action="store_true")
    ap.add_argument("--pdf-single", metavar="FICHIER.pdf")
    ap.add_argument("--report")
    args = ap.parse_args(argv)
    fmt = args.format.upper()

    files = collect_inputs(args.batch, args.recursive)
    print(f"SELECTION {len(files)}")
    for f in files:
        print(f"  {f}")
    errors = 0
    tmp_dir = tempfile.mkdtemp(prefix="heic_pdf_") if fmt == "PDF" and args.pdf_single else None
    pages: list[str] = []
    try:
        if files:
            with ProcessPoolExecutor(max_workers=min(os.cpu_count() or 1, len(files)),
                                     initializer=worker_init) as pool:
                futs = [pool.submit(convert_file, str(f), args.out, fmt, args.quality,
                                    args.all_images, tmp_dir) for f in files]
                for fut in futs:  # ordre de la liste
                    src, outputs, err = fut.result()
                    if err:
                        errors += 1
                        print(f"ERREUR {src} :: {err}")
                    else:
                        pages.extend(outputs)
                        for o in ([] if tmp_dir else outputs):
                            print(f"OK {src} -> {o}")
        if tmp_dir and pages:
            path, n = assemble_pdf(pages, Path(args.pdf_single))
            print(f"PDF {path} ({n} pages)")
    finally:
        if tmp_dir:
            shutil.rmtree(tmp_dir, ignore_errors=True)
    print(f"FIN fichiers={len(files)} erreurs={errors}")
    sys.stdout.flush()
    return 1 if errors else 0


def main() -> None:
    if "--batch" in sys.argv[1:]:
        sys.exit(run_cli(sys.argv[1:]))
    import tkinter as tk
    if sys.platform == "win32":
        try:  # texte net sur les écrans haute résolution
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
    root = tk.Tk()
    try:
        from tkinter import ttk
        ttk.Style(root).theme_use("vista" if sys.platform == "win32" else "clam")
    except Exception:
        pass
    App(root)
    root.mainloop()


if __name__ == "__main__":
    multiprocessing.freeze_support()  # indispensable pour l'exe PyInstaller sous Windows
    main()
