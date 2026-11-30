# -*- coding: utf-8 -*-
import os
import re
import threading
import subprocess
import tempfile
from pathlib import Path
from datetime import datetime

import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from PIL import Image, ImageOps
import imageio.v2 as imageio
import imageio_ffmpeg

EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".webp"}

def natural_key(value):
    return [int(x) if x.isdigit() else x.lower()
            for x in re.split(r"(\d+)", value)]

def photo_datetime(path):
    try:
        with Image.open(path) as im:
            exif = im.getexif()
            # DateTimeOriginal (36867), then DateTime (306)
            raw = exif.get(36867) or exif.get(306)
            if raw:
                return datetime.strptime(str(raw), "%Y:%m:%d %H:%M:%S").timestamp()
    except Exception:
        pass
    try:
        return path.stat().st_mtime
    except Exception:
        return 0

RATIOS = {
    "16:9 horizontal": (16, 9),
    "9:16 vertical": (9, 16),
    "1:1 cuadrado": (1, 1),
    "4:3 horizontal": (4, 3),
    "3:2 horizontal": (3, 2),
    "Original de la primera foto": None,
}

FRAMING = [
    "Rellenar y recortar - centro",
    "Rellenar y recortar - arriba",
    "Rellenar y recortar - abajo",
    "Mostrar foto completa - bandas negras",
]

def get_dimensions(ratio_name, quality, first_path):
    ratio = RATIOS[ratio_name]
    if ratio is None:
        with Image.open(first_path) as im:
            w, h = ImageOps.exif_transpose(im).size
        # H.264 yuv420p requiere dimensiones pares.
        return (max(2, w - w % 2), max(2, h - h % 2))
    rw, rh = ratio
    long_side = 3840 if quality == "4K" else 1920
    if rw >= rh:
        w = long_side
        h = round(w * rh / rw)
    else:
        h = long_side
        w = round(h * rw / rh)
    return (max(2, w - w % 2), max(2, h - h % 2))

def prepare_frame(path, size, framing):
    with Image.open(path) as source:
        im = ImageOps.exif_transpose(source).convert("RGB")
        if framing.startswith("Mostrar foto completa"):
            fitted = ImageOps.contain(im, size, method=Image.Resampling.LANCZOS)
            canvas = Image.new("RGB", size, (0, 0, 0))
            canvas.paste(fitted, ((size[0] - fitted.width) // 2,
                                  (size[1] - fitted.height) // 2))
            return canvas
        centering = (0.5, 0.5)
        if framing.endswith("arriba"):
            centering = (0.5, 0.0)
        elif framing.endswith("abajo"):
            centering = (0.5, 1.0)
        return ImageOps.fit(im, size, method=Image.Resampling.LANCZOS,
                            centering=centering)

class App:
    def __init__(self, root):
        self.root = root
        root.title("Creador de Time-lapse")
        root.geometry("740x640")
        root.minsize(680, 600)

        self.folder = tk.StringVar()
        self.output = tk.StringVar()
        self.music = tk.StringVar()
        self.sort_mode = tk.StringVar(value="Fecha de captura (EXIF)")
        self.fps = tk.IntVar(value=15)
        self.reverse = tk.BooleanVar(value=False)
        self.ratio = tk.StringVar(value="16:9 horizontal")
        self.quality = tk.StringVar(value="Full HD")
        self.framing = tk.StringVar(value=FRAMING[0])
        self.resolution = tk.StringVar(value="Full HD horizontal (1920 × 1080)")
        self.status = tk.StringVar(value="Selecciona la carpeta que contiene las fotografías.")
        self.progress = tk.DoubleVar(value=0)

        frame = ttk.Frame(root, padding=18)
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(1, weight=1)

        ttk.Label(frame, text="CARPETA DE FOTOGRAFÍAS", font=("Segoe UI", 10, "bold")).grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 6))
        ttk.Entry(frame, textvariable=self.folder).grid(row=1, column=0, columnspan=2, sticky="ew", padx=(0, 8))
        ttk.Button(frame, text="Examinar…", command=self.choose_folder).grid(row=1, column=2)

        ttk.Label(frame, text="ARCHIVO DE SALIDA (MP4)", font=("Segoe UI", 10, "bold")).grid(row=2, column=0, columnspan=3, sticky="w", pady=(16, 6))
        ttk.Entry(frame, textvariable=self.output).grid(row=3, column=0, columnspan=2, sticky="ew", padx=(0, 8))
        ttk.Button(frame, text="Guardar como…", command=self.choose_output).grid(row=3, column=2)

        ttk.Label(frame, text="ORDEN DE LAS FOTOGRAFÍAS").grid(row=4, column=0, sticky="w", pady=(18, 5))
        ttk.Combobox(frame, textvariable=self.sort_mode, state="readonly",
                     values=["Fecha de captura (EXIF)", "Nombre de archivo"]).grid(row=4, column=1, columnspan=2, sticky="ew", pady=(18, 5))

        ttk.Label(frame, text="VELOCIDAD").grid(row=5, column=0, sticky="w", pady=5)
        ttk.Spinbox(frame, from_=1, to=60, textvariable=self.fps, width=8).grid(row=5, column=1, sticky="w", pady=5)
        ttk.Label(frame, text="fotogramas por segundo (más alto = más rápido)").grid(row=5, column=2, sticky="w", pady=5)

        ttk.Checkbutton(frame, text="Reproducir en orden inverso (última foto primero)",
                        variable=self.reverse).grid(row=6, column=0, columnspan=3, sticky="w", pady=(6, 8))

        ttk.Label(frame, text="FORMATO / PROPORCIÓN").grid(row=7, column=0, sticky="w", pady=5)
        ttk.Combobox(frame, textvariable=self.ratio, state="readonly",
                     values=list(RATIOS)).grid(row=7, column=1, columnspan=2, sticky="ew", pady=5)

        ttk.Label(frame, text="CALIDAD").grid(row=8, column=0, sticky="w", pady=5)
        ttk.Combobox(frame, textvariable=self.quality, state="readonly",
                     values=["Full HD", "4K"]).grid(row=8, column=1, columnspan=2, sticky="ew", pady=5)

        ttk.Label(frame, text="ENCUADRE").grid(row=9, column=0, sticky="w", pady=5)
        ttk.Combobox(frame, textvariable=self.framing, state="readonly",
                     values=FRAMING).grid(row=9, column=1, columnspan=2, sticky="ew", pady=5)

        ttk.Label(frame, text="MÚSICA (OPCIONAL)").grid(row=10, column=0, sticky="w", pady=(18, 5))
        ttk.Entry(frame, textvariable=self.music).grid(row=11, column=0, columnspan=2, sticky="ew", padx=(0, 8))
        ttk.Button(frame, text="Elegir audio…", command=self.choose_music).grid(row=11, column=2)

        ttk.Separator(frame).grid(row=12, column=0, columnspan=3, sticky="ew", pady=18)
        self.run_button = ttk.Button(frame, text="CREAR VIDEO", command=self.start)
        self.run_button.grid(row=13, column=0, columnspan=3, sticky="ew", ipady=8)
        ttk.Progressbar(frame, variable=self.progress, maximum=100).grid(row=14, column=0, columnspan=3, sticky="ew", pady=(16, 6))
        ttk.Label(frame, textvariable=self.status, wraplength=640).grid(row=15, column=0, columnspan=3, sticky="w")
        ttk.Label(frame, text="Las fotos originales no se modifican. Recorte o bandas según el encuadre elegido.",
                  foreground="#555").grid(row=16, column=0, columnspan=3, sticky="w", pady=(16, 0))

    def choose_folder(self):
        path = filedialog.askdirectory()
        if path:
            self.folder.set(path)
            if not self.output.get():
                self.output.set(str(Path(path) / "timelapse.mp4"))

    def choose_output(self):
        path = filedialog.asksaveasfilename(defaultextension=".mp4",
                    filetypes=[("Video MP4", "*.mp4")], initialfile="timelapse.mp4")
        if path:
            self.output.set(path)

    def choose_music(self):
        path = filedialog.askopenfilename(filetypes=[
            ("Archivos de audio", "*.mp3 *.wav *.m4a *.aac *.ogg"),
            ("Todos los archivos", "*.*")])
        if path:
            self.music.set(path)

    def start(self):
        folder = Path(self.folder.get()) if self.folder.get() else None
        output = Path(self.output.get()) if self.output.get() else None
        if not folder or not folder.is_dir():
            messagebox.showerror("Falta la carpeta", "Selecciona una carpeta válida con fotografías.")
            return
        if not output:
            messagebox.showerror("Falta el destino", "Indica dónde guardar el video.")
            return
        photos = [p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in EXTS]
        if len(photos) < 2:
            messagebox.showerror("Pocas fotografías", "La carpeta debe contener al menos 2 imágenes.")
            return
        if self.sort_mode.get().startswith("Fecha"):
            photos.sort(key=photo_datetime)
        else:
            photos.sort(key=lambda p: natural_key(p.name))
        if self.reverse.get():
            photos.reverse()
        try:
            fps = int(self.fps.get())
            if not 1 <= fps <= 60:
                raise ValueError()
        except Exception:
            messagebox.showerror("Velocidad inválida", "Usa un valor entre 1 y 60 FPS.")
            return
        music = Path(self.music.get()) if self.music.get() else None
        if music and not music.is_file():
            messagebox.showerror("Audio no encontrado", "Selecciona un archivo de audio válido.")
            return
        self.run_button.config(state="disabled")
        self.progress.set(0)
        self.status.set(f"Preparando {len(photos):,} fotografías…")
        size = get_dimensions(self.ratio.get(), self.quality.get(), photos[0])
        args = (photos, output, fps, size, self.framing.get(), music)
        threading.Thread(target=self.render, args=args, daemon=True).start()

    def ui(self, fn):
        self.root.after(0, fn)

    def render(self, photos, output, fps, size, framing, music):
        temp_video = None
        try:
            output.parent.mkdir(parents=True, exist_ok=True)
            fd, temp_name = tempfile.mkstemp(suffix=".mp4")
            os.close(fd)
            temp_video = Path(temp_name)
            writer = imageio.get_writer(str(temp_video), fps=fps, codec="libx264",
                                        quality=8, macro_block_size=1,
                                        pixelformat="yuv420p")
            try:
                total = len(photos)
                for i, photo in enumerate(photos, 1):
                    frame = prepare_frame(photo, size, framing)
                    writer.append_data(__import__("numpy").asarray(frame))
                    if i == 1 or i % 5 == 0 or i == total:
                        pct = i * 100 / total
                        self.ui(lambda p=pct, n=i, t=total:
                            (self.progress.set(p), self.status.set(f"Procesando fotografía {n:,} de {t:,}…")))
            finally:
                writer.close()

            if music:
                self.ui(lambda: self.status.set("Añadiendo música…"))
                ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
                cmd = [ffmpeg, "-y", "-i", str(temp_video), "-stream_loop", "-1",
                       "-i", str(music), "-map", "0:v:0", "-map", "1:a:0",
                       "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                       "-shortest", "-movflags", "+faststart", str(output)]
                result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                if result.returncode != 0:
                    raise RuntimeError("No se pudo añadir la música. Detalle: " + result.stderr[-1200:])
            else:
                import shutil
                shutil.copy2(temp_video, output)

            self.ui(lambda: (self.progress.set(100),
                self.status.set(f"Video terminado: {output}"),
                self.run_button.config(state="normal"),
                messagebox.showinfo("Listo", f"El video se creó correctamente:\n{output}")))
        except Exception as e:
            msg = str(e)
            self.ui(lambda m=msg: (self.status.set("Ocurrió un error."), self.run_button.config(state="normal"),
                                   messagebox.showerror("No se pudo crear el video", m)))
        finally:
            if temp_video and temp_video.exists():
                try:
                    temp_video.unlink()
                except Exception:
                    pass

if __name__ == "__main__":
    root = tk.Tk()
    App(root)
    root.mainloop()
