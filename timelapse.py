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
            for x in re.split(r"(\\d+)", value)]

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

def get_dimensions(mode):
    return {
        "Full HD horizontal (1920 × 1080)": (1920, 1080),
        "Full HD vertical (1080 × 1920)": (1080, 1920),
        "4K horizontal (3840 × 2160)": (3840, 2160),
        "Original de la primera foto": None,
    }[mode]

def prepare_frame(path, size):
    with Image.open(path) as source:
        im = ImageOps.exif_transpose(source).convert("RGB")
        if size is None:
            target = im.size
        else:
            target = size
        # Ajustar sin deformar: agrega bandas si la proporción es diferente.
        fitted = ImageOps.contain(im, target, method=Image.Resampling.LANCZOS)
        canvas = Image.new("RGB", target, (0, 0, 0))
        x = (target[0] - fitted.width) // 2
        y = (target[1] - fitted.height) // 2
        canvas.paste(fitted, (x, y))
        return canvas

class App:
    def __init__(self, root):
        self.root = root
        root.title("Creador de Time-lapse")
        root.geometry("690x520")
        root.minsize(630, 480)

        self.folder = tk.StringVar()
        self.output = tk.StringVar()
        self.music = tk.StringVar()
        self.sort_mode = tk.StringVar(value="Fecha de captura (EXIF)")
        self.fps = tk.IntVar(value=15)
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

        ttk.Label(frame, text="RESOLUCIÓN").grid(row=6, column=0, sticky="w", pady=5)
        ttk.Combobox(frame, textvariable=self.resolution, state="readonly",
                     values=["Full HD horizontal (1920 × 1080)",
                             "Full HD vertical (1080 × 1920)",
                             "4K horizontal (3840 × 2160)",
                             "Original de la primera foto"]).grid(row=6, column=1, columnspan=2, sticky="ew", pady=5)

        ttk.Label(frame, text="MÚSICA (OPCIONAL)").grid(row=7, column=0, sticky="w", pady=(18, 5))
        ttk.Entry(frame, textvariable=self.music).grid(row=8, column=0, columnspan=2, sticky="ew", padx=(0, 8))
        ttk.Button(frame, text="Elegir audio…", command=self.choose_music).grid(row=8, column=2)

        ttk.Separator(frame).grid(row=9, column=0, columnspan=3, sticky="ew", pady=18)
        self.run_button = ttk.Button(frame, text="CREAR VIDEO", command=self.start)
        self.run_button.grid(row=10, column=0, columnspan=3, sticky="ew", ipady=8)
        ttk.Progressbar(frame, variable=self.progress, maximum=100).grid(row=11, column=0, columnspan=3, sticky="ew", pady=(16, 6))
        ttk.Label(frame, textvariable=self.status, wraplength=640).grid(row=12, column=0, columnspan=3, sticky="w")
        ttk.Label(frame, text="Las fotos originales no se modifican. Las imágenes se ajustan sin deformarse.",
                  foreground="#555").grid(row=13, column=0, columnspan=3, sticky="w", pady=(16, 0))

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
        args = (photos, output, fps, get_dimensions(self.resolution.get()), music)
        threading.Thread(target=self.render, args=args, daemon=True).start()

    def ui(self, fn):
        self.root.after(0, fn)

    def render(self, photos, output, fps, size, music):
        temp_video = None
        try:
            output.parent.mkdir(parents=True, exist_ok=True)
            if size is None:
                with Image.open(photos[0]) as im:
                    first = ImageOps.exif_transpose(im)
                    size = first.size
            fd, temp_name = tempfile.mkstemp(suffix=".mp4")
            os.close(fd)
            temp_video = Path(temp_name)
            writer = imageio.get_writer(str(temp_video), fps=fps, codec="libx264",
                                        quality=8, macro_block_size=1,
                                        pixelformat="yuv420p")
            try:
                total = len(photos)
                for i, photo in enumerate(photos, 1):
                    frame = prepare_frame(photo, size)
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
                messagebox.showinfo("Listo", f"El video se creó correctamente:\\n{output}")))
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
