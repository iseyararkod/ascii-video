"""ASCII Video - pencereli arayuz.

Calistirmak icin:  python ascii_video_gui.py   (veya "ASCII Video.bat" dosyasina cift tikla)

Videolar indirilmeden aninda oynar (akis). Sistem acilista olculur; kalite ve netlik
bilgisayari zorlamayacak sekilde otomatik secilir ve izlerken ayarlanir.

Kisayollar (oynaticida): Bosluk duraklat, Sol/Sag 10 sn sar, Yukari/Asagi ses,
F tam ekran, Esc geri/tam ekrandan cik, G goruntu modu, R renkli, C altyazi.
"""
import ctypes
import os
import queue
import subprocess
import sys
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import tkinter as tk
from tkinter import ttk

try:
    from PIL import Image, ImageDraw, ImageFont, ImageTk
except ImportError:
    subprocess.call([sys.executable, "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "pillow"])
    from PIL import Image, ImageDraw, ImageFont, ImageTk

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ascii_video as av  # noqa: E402  (eksik paketleri de kurar)
import akis  # noqa: E402
import cv2  # noqa: E402
import numpy as np  # noqa: E402

# ---------------------------------------------------------------- tema

BG = "#0e1014"
PANEL = "#161920"
KART = "#1c2029"
KART_UST = "#252a35"
CIZGI = "#2a2f3a"
YAZI = "#e9ebef"
SOLUK = "#9299a6"
VURGU = "#3ddc97"
VURGU_KOYU = "#25b37a"
UYARI = "#ff6b6b"
FONT = "Segoe UI"
THUMB_W, THUMB_H = 176, 99  # liste kartlari
IZ_W, IZ_H = 224, 126  # ana sayfa kartlari
IZ_KART = IZ_W + 16
THUMB_DIR = os.path.join(av.CACHE, "kucuk_resimler")

# ---------------------------------------------------------------- ascii cizimi (piksel olarak)

_atlas = {}


def font_bul(boyut):
    for ad in ("consola.ttf", "Consolas.ttf", "DejaVuSansMono.ttf", "LiberationMono-Regular.ttf",
               "cour.ttf", "Menlo.ttc"):
        try:
            return ImageFont.truetype(ad, boyut)
        except Exception:
            pass
    return ImageFont.load_default()


def braille_atlasi(cw, ch):
    A = np.zeros((256, ch, cw), np.uint8)
    S = 4  # yumusak kenar icin buyuk ciz, kucult
    r = max(0.55, min(cw / 4.0, ch / 8.0) * 0.85)
    for kod in range(256):
        im = np.zeros((ch * S, cw * S), np.uint8)
        for ry in range(4):
            for cx in range(2):
                if kod & int(av.BRAILLE_BIT[ry, cx]):
                    merkez = (int((cx * 0.5 + 0.25) * cw * S), int((ry * 0.25 + 0.125) * ch * S))
                    cv2.circle(im, merkez, max(1, int(r * S)), 255, -1, cv2.LINE_AA)
        A[kod] = cv2.resize(im, (cw, ch), interpolation=cv2.INTER_AREA)
    return A


def karakter_atlasi(mod, cw, ch):
    """Her karakterin cw x ch boyutunda bir kez cizilmis resmi; kareler bunlardan dizilir."""
    anahtar = (mod, cw, ch)
    if anahtar in _atlas:
        return _atlas[anahtar]
    if mod == "braille":
        A = braille_atlasi(cw, ch)
    else:
        chars = av.KARAKTERLER[mod]
        font = font_bul(max(6, int(min(cw * 1.75, ch * 0.95))))
        A = np.zeros((len(chars), ch, cw), np.uint8)
        for i, c in enumerate(chars):
            if c == " ":
                continue
            im = Image.new("L", (cw, ch), 0)
            ImageDraw.Draw(im).text((cw / 2, ch / 2), c, fill=255, font=font, anchor="mm")
            A[i] = np.asarray(im)
    if len(_atlas) > 40:
        _atlas.clear()
    _atlas[anahtar] = A
    return A


def _diz(A, idx, rows, cols, cw, ch):
    return A[idx].transpose(0, 2, 1, 3).reshape(rows * ch, cols * cw)


def kare_resmi(frame, cols, a, W, H, t=0.0):
    """Video karesini W x H alana sigan bir resme (RGB numpy) cevirir."""
    fh, fw = frame.shape[:2]
    if a.mod == "orijinal":
        s = min(W / fw, H / fh)
        boyut = (max(2, int(fw * s)), max(2, int(fh * s)))
        img = cv2.resize(frame, boyut, interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_LINEAR)
        if a.iyilestir:
            img = av.keskinlestir(img, 0.35)
        img = av.kontrast(img, a.kontrast)
        return cv2.cvtColor(img, cv2.COLOR_BGR2RGB)

    oran = fh / fw * 0.5
    for _ in range(12):
        rows = max(4, int(cols * oran))
        cw = min(W // cols, H // (rows * 2))
        if cw >= 2 or cols <= 24:
            break
        cols = int(cols * 0.85)
    cw = max(2, cw)
    ch = cw * 2

    if a.mod == "gercekci":
        img = cv2.resize(frame, (cols, rows * 2), interpolation=cv2.INTER_AREA)
        if a.iyilestir:
            img = av.iyilestir_renkli(img)
        img = av.kontrast(img, a.kontrast)
        if a.ters:
            img = 255 - img
        buyuk = cv2.resize(img, (cols * cw, rows * ch), interpolation=cv2.INTER_NEAREST)
        if cw >= 6:  # buyuk hucrelerde LED ekran gibi ince araliklar
            buyuk[:, cw - 1::cw] = (buyuk[:, cw - 1::cw] * 0.55).astype(np.uint8)
            buyuk[cw - 1::cw, :] = (buyuk[cw - 1::cw, :] * 0.55).astype(np.uint8)
        return cv2.cvtColor(buyuk, cv2.COLOR_BGR2RGB)

    kucuk = cv2.resize(frame, (cols, rows), interpolation=cv2.INTER_AREA)
    if a.mod == "matrix":
        g = cv2.cvtColor(kucuk, cv2.COLOR_BGR2GRAY)
        if a.iyilestir:
            g = av.CLAHE.apply(g)
        idx, parlak, bas = av.matrix_veri(av.kontrast(g, a.kontrast).astype(np.float32) / 255.0, t)
        G = _diz(karakter_atlasi("matrix", cw, ch), idx, rows, cols, cw, ch)
        renk = np.stack([parlak * 60, parlak * 255, parlak * 110], axis=-1)
        renk[bas] = (210, 255, 220)
        C = cv2.resize(renk.astype(np.uint8), (cols * cw, rows * ch), interpolation=cv2.INTER_NEAREST)
        return (G[:, :, None].astype(np.uint16) * C >> 8).astype(np.uint8)

    if a.iyilestir:
        kucuk = av.iyilestir_renkli(kucuk)
    if a.mod == "kenar":
        g = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        if a.iyilestir:
            g = av.CLAHE.apply(g)
        idx = av.kenar_idx(g, cols, rows)
    elif a.mod == "braille":
        g = cv2.resize(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), (cols * 2, rows * 4),
                       interpolation=cv2.INTER_AREA)
        if a.iyilestir:
            g = av.keskinlestir(av.CLAHE.apply(g), 0.6)
        g = av.kontrast(g, a.kontrast).astype(np.float32) / 255.0
        if a.ters:
            g = 1 - g
        idx = av.braille_kod(g, rows, cols)
    else:
        n = len(av.KARAKTERLER[a.mod])
        g = av.kontrast(cv2.cvtColor(kucuk, cv2.COLOR_BGR2GRAY), a.kontrast).astype(np.float32) / 255.0
        if a.ters:
            g = 1 - g
        idx = (g * (n - 1)).round().astype(np.int32)
    G = _diz(karakter_atlasi(a.mod, cw, ch), idx, rows, cols, cw, ch)
    if not a.renkli:
        return cv2.cvtColor((G.astype(np.uint16) * 235 >> 8).astype(np.uint8), cv2.COLOR_GRAY2RGB)
    # ince karakterler/noktalar ekranin az kismini kaplar; renkleri parlatarak telafi et
    C = np.minimum(255, kucuk.astype(np.uint16) * 14 // 10 + 25).astype(np.uint8)
    C = cv2.resize(C, (cols * cw, rows * ch), interpolation=cv2.INTER_NEAREST)
    out = (G[:, :, None].astype(np.uint16) * C >> 8).astype(np.uint8)
    return cv2.cvtColor(out, cv2.COLOR_BGR2RGB)


# ---------------------------------------------------------------- sistem analizi

PROFILLER = {
    # kalite: ASCII modlari icin; orijinal_kalite: yazilarin okunmasi icin; cozme: cozulen kare genisligi
    "Güçlü": {"kalite": 720, "orijinal_kalite": 1080, "sutun": 220, "sutun_max": 320, "cozme": 854,
              "orijinal_cozme": 1280},
    "Orta": {"kalite": 480, "orijinal_kalite": 720, "sutun": 160, "sutun_max": 240, "cozme": 640,
             "orijinal_cozme": 1280},
    "Zayıf": {"kalite": 360, "orijinal_kalite": 480, "sutun": 100, "sutun_max": 150, "cozme": 480,
              "orijinal_cozme": 854},
}


def ram_gb():
    try:
        class MS(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong)] + \
                       [(n, ctypes.c_ulonglong) for n in ("tp", "ap", "tpf", "apf", "tv", "av", "aev")]
        m = MS()
        m.dwLength = ctypes.sizeof(MS)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
        return m.tp / 1024 ** 3
    except Exception:
        try:
            return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1024 ** 3
        except Exception:
            return 8.0


def sistem_analizi():
    """Islemci, bellek ve gercek cizim hizini olcer; uygun profili secer."""
    cekirdek = os.cpu_count() or 2
    ram = ram_gb()
    rng = np.random.default_rng(1)
    kare = cv2.resize(rng.integers(0, 255, (60, 107, 3), dtype=np.uint8), (854, 480),
                      interpolation=cv2.INTER_CUBIC)

    class A:
        renkli, iyilestir, kontrast, ters = True, True, 1.0, False
    a = A()
    sureler = []
    for mod in ("gercekci", "braille", "detayli"):
        a.mod = mod
        kare_resmi(kare, 160, a, 1180, 560)  # atlas hazirlansin
        t0 = time.perf_counter()
        for _ in range(4):
            r = kare_resmi(kare, 160, a, 1180, 560)
            Image.fromarray(r).tobytes()  # ekrana aktarma maliyetine yakin
        sureler.append((time.perf_counter() - t0) / 4 * 1000)
    ms = sum(sureler) / len(sureler)
    if ms < 16 and cekirdek >= 6 and ram >= 7.5:
        ad = "Güçlü"
    elif ms < 32 and cekirdek >= 4 and ram >= 3.5:
        ad = "Orta"
    else:
        ad = "Zayıf"
    return {"ad": ad, "cekirdek": cekirdek, "ram": ram, "ms": ms, **PROFILLER[ad]}


# ---------------------------------------------------------------- kucuk parcalar


def buton(parent, metin, komut, ana=False, **kw):
    renk, ust = (VURGU, VURGU_KOYU) if ana else (KART_UST, CIZGI)
    b = tk.Button(parent, text=metin, command=komut, bg=renk, fg="#0b0d10" if ana else YAZI,
                  activebackground=ust, activeforeground="#0b0d10" if ana else YAZI,
                  relief="flat", bd=0, padx=kw.pop("padx", 14), pady=kw.pop("pady", 7),
                  font=kw.pop("font", (FONT, 10, "bold" if ana else "normal")), cursor="hand2",
                  disabledforeground=SOLUK, **kw)
    b.bind("<Enter>", lambda e: b.config(bg=ust) if str(b["state"]) != "disabled" else None)
    b.bind("<Leave>", lambda e: b.config(bg=renk))
    return b


def secici(parent, metin):
    """Acilir menu dugmesi."""
    mb = tk.Menubutton(parent, text=metin, bg=KART_UST, fg=YAZI, activebackground=CIZGI, activeforeground=YAZI,
                       relief="flat", bd=0, padx=12, pady=7, font=(FONT, 10), cursor="hand2",
                       indicatoron=False, disabledforeground=SOLUK)
    m = tk.Menu(mb, tearoff=0, bg=PANEL, fg=YAZI, activebackground=VURGU, activeforeground="#0b0d10",
                selectcolor=VURGU, font=(FONT, 10), bd=0)
    mb.config(menu=m)
    return mb, m


class Kaydirici(tk.Canvas):
    """Ince, yuvarlak tutamacli kaydirici. degisti(deger) surerken, birakti(deger) birakinca cagrilir."""

    def __init__(self, parent, en=120, alt=0, ust=100, deger=0, degisti=None, birakti=None, bg=PANEL):
        super().__init__(parent, width=en, height=18, bg=bg, highlightthickness=0, cursor="hand2")
        self.alt, self.ust, self.deger = alt, ust, deger
        self.degisti, self.birakti = degisti, birakti
        self.surukleniyor = False
        self._ust = False
        self.bind("<Configure>", lambda e: self._ciz())
        self.bind("<ButtonPress-1>", self._bas)
        self.bind("<B1-Motion>", self._suruk)
        self.bind("<ButtonRelease-1>", self._birak)
        self.bind("<Enter>", lambda e: self._ciz(True))
        self.bind("<Leave>", lambda e: self._ciz(False))

    def _x_deger(self, x):
        w = max(1, self.winfo_width() - 12)
        return self.alt + min(1.0, max(0.0, (x - 6) / w)) * (self.ust - self.alt)

    def _bas(self, e):
        self.surukleniyor = True
        self._suruk(e)

    def _suruk(self, e):
        self.deger = self._x_deger(e.x)
        self._ciz()
        if self.degisti:
            self.degisti(self.deger)

    def _birak(self, e):
        self.deger = self._x_deger(e.x)
        self.surukleniyor = False
        self._ciz()
        if self.birakti:
            self.birakti(self.deger)

    def ayarla(self, deger):
        if not self.surukleniyor:
            yeni = min(self.ust, max(self.alt, deger))
            if abs(yeni - self.deger) > 1e-6:
                self.deger = yeni
                self._ciz()

    def _ciz(self, ust=None):
        if ust is not None:
            self._ust = ust
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w < 14:
            return
        y = h // 2
        oran = (self.deger - self.alt) / max(1e-9, self.ust - self.alt)
        x = 6 + oran * (w - 12)
        kalin = 6 if (self._ust or self.surukleniyor) else 4
        self.create_line(6, y, w - 6, y, fill=CIZGI, width=kalin, capstyle="round")
        if x > 6:
            self.create_line(6, y, x, y, fill=VURGU, width=kalin, capstyle="round")
        r = 7 if (self._ust or self.surukleniyor) else 5
        self.create_oval(x - r, y - r, x + r, y + r, fill=YAZI, outline="")


class Kaydirilabilir(tk.Frame):
    """Dikey kaydirilabilen alan; icerik self.ic icine konur."""

    def __init__(self, parent):
        super().__init__(parent, bg=BG)
        self.cv = tk.Canvas(self, bg=BG, highlightthickness=0)
        sb = ttk.Scrollbar(self, orient="vertical", command=self.cv.yview, style="Koyu.Vertical.TScrollbar")
        self.ic = tk.Frame(self.cv, bg=BG)
        pencere = self.cv.create_window((0, 0), window=self.ic, anchor="nw")
        self.ic.bind("<Configure>", lambda e: self.cv.configure(scrollregion=self.cv.bbox("all")))
        self.cv.bind("<Configure>", lambda e: self.cv.itemconfig(pencere, width=e.width), add="+")
        self.cv.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.cv.pack(side="left", fill="both", expand=True)
        self.bind_all("<MouseWheel>", self._tekerlek, add="+")

    def _tekerlek(self, e):
        if not self.winfo_ismapped():
            return
        w = self.winfo_containing(e.x_root, e.y_root)
        while w is not None and w is not self:
            w = w.master
        if w is self:
            self.cv.yview_scroll(int(-e.delta / 120) * 3, "units")

    def temizle(self):
        for c in self.ic.winfo_children():
            c.destroy()
        self.cv.yview_moveto(0)

    def mesaj(self, baslik, alt=""):
        self.temizle()
        f = tk.Frame(self.ic, bg=BG)
        f.pack(fill="x", pady=60)
        tk.Label(f, text=baslik, bg=BG, fg=YAZI, font=(FONT, 15, "bold")).pack()
        if alt:
            tk.Label(f, text=alt, bg=BG, fg=SOLUK, font=(FONT, 10), justify="center").pack(pady=6)

    def kart(self, resim, baslik, alt, tiklama, butonlar=()):
        """Yatay liste karti (arama sonuclari, indirdiklerim)."""
        k = tk.Frame(self.ic, bg=KART, cursor="hand2")
        k.pack(fill="x", padx=18, pady=5)
        lbl_resim = tk.Label(k, image=resim, bg=KART, bd=0)
        lbl_resim.pack(side="left", padx=10, pady=10)
        metin = tk.Frame(k, bg=KART)
        metin.pack(side="left", fill="both", expand=True, pady=10)
        lb = tk.Label(metin, text=baslik, bg=KART, fg=YAZI, font=(FONT, 11, "bold"),
                      anchor="w", justify="left", wraplength=560)
        lb.pack(fill="x")
        la = tk.Label(metin, text=alt, bg=KART, fg=SOLUK, font=(FONT, 9), anchor="w")
        la.pack(fill="x", pady=(4, 0))
        sag = tk.Frame(k, bg=KART)
        sag.pack(side="right", padx=12)
        for m, komut, ana in butonlar:
            buton(sag, m, komut, ana=ana).pack(side="left", padx=3)
        _tiklanir((k, lbl_resim, metin, lb, la), tiklama, baslik=lb)
        k.bind("<Configure>", lambda e: lb.config(wraplength=max(200, e.width - THUMB_W - 260)), add="+")
        return lbl_resim


def _tiklanir(parcalar, tiklama, renk=None, ust_renk=None, baslik=None):
    """Tiklanabilir yapar. Ustune gelince sadece basligin rengi degisir: arka planlari
    yeniden boyamak bazi Windows ekranlarinda kartlarin bozuk cizilmesine yol aciyordu."""
    for w in parcalar:
        w.bind("<Button-1>", lambda e: tiklama())
        if baslik is not None:
            w.bind("<Enter>", lambda e: baslik.config(fg=VURGU))
            w.bind("<Leave>", lambda e: baslik.config(fg=YAZI))


class VideoKarti(tk.Frame):
    """Ana sayfadaki dikey video karti: kucuk resim, baslik, kanal/sure."""

    def __init__(self, parent, resim, baslik, alt, tiklama):
        super().__init__(parent, bg=BG, cursor="hand2", width=IZ_KART)
        self.resim = tk.Label(self, image=resim, bg=BG, bd=0)
        self.resim.pack(anchor="w")
        lb = tk.Label(self, text=av.kisalt(baslik, 62), bg=BG, fg=YAZI, font=(FONT, 10, "bold"), anchor="nw",
                      justify="left", wraplength=IZ_W, height=2)
        lb.pack(fill="x", pady=(6, 0))
        la = tk.Label(self, text=av.kisalt(alt, 40), bg=BG, fg=SOLUK, font=(FONT, 9), anchor="w")
        la.pack(fill="x")
        _tiklanir((self, self.resim, lb, la), tiklama, baslik=lb)


# ---------------------------------------------------------------- uygulama


class Uygulama:
    def __init__(self, root):
        self.root = root
        self.a = av.Ayarlar()
        if self.a.mod not in av.MOD_ADI:
            self.a.mod = "gercekci"
        self.q = queue.Queue()
        self.havuz = ThreadPoolExecutor(max_workers=4)  # aramalar
        self.resim_havuzu = ThreadPoolExecutor(max_workers=6)  # kucuk resimler aramalari beklemesin
        self.resimler = {}  # PhotoImage referanslari
        self.gorev = 0  # video acilirken baska video secilirse eskisini yok saymak icin
        self.aktif = "ana"
        self.sistem = {"ad": "Orta", "cekirdek": os.cpu_count() or 2, "ram": 0, "ms": 0, **PROFILLER["Orta"]}
        self.oto_sutun = self.sistem["sutun"]
        self.ag_dusus = 0  # internet yavasligi yuzunden kac kalite basamagi dusuldu

        # oynatici durumu
        self.k = None  # akis.Kaynak
        self.video = None
        self.ses = None
        self.saat = None
        self.kare = None
        self.kare_zamani = 0.0
        self.baslatma_bekliyor = False
        self.baslatma_t0 = 0.0
        self.tampon_bas = None
        self.ciz = False
        self.tam_ekran = False
        self.foto = None
        self.bilgi_metni = ""
        self.bilgi_bitis = 0
        self.yukleniyor = None  # (metin, oran)  oran<0 = hata
        self.altyazi = None  # (etiket, satirlar)
        self.altyazi_ipucu = 0
        self.son_kayit = 0.0
        self.isler = []  # cizim sureleri (otomatik ayar icin)
        self.tamponlar = []  # takilma zamanlari
        self.son_ayar = time.perf_counter()
        self.son_yeniden = 0.0  # son atlama/acilis/kalite degisimi
        self.son_takilma = 0.0
        self.indirme = None

        root.title("ASCII Video")
        root.geometry("1220x780")
        root.minsize(900, 560)
        root.configure(bg=BG)
        stil = ttk.Style()
        try:
            stil.theme_use("clam")
        except tk.TclError:
            pass
        stil.configure("Koyu.Vertical.TScrollbar", background=KART_UST, troughcolor=BG,
                       bordercolor=BG, arrowcolor=SOLUK, lightcolor=KART_UST, darkcolor=KART_UST)

        self.bos_resim = self._bos_resim(THUMB_W, THUMB_H)
        self.bos_resim_buyuk = self._bos_resim(IZ_W, IZ_H)

        profil = akis.profiller_oku()["aktif"]
        if profil:
            akis.profil_sec(profil)
        self.oneri_zamani = 0.0
        self.engellendi = False  # YouTube "bot musun" dediyse bu oturumda arka plan istegi yapma
        self._ust_cubuk()
        self.govde = tk.Frame(root, bg=BG)
        self.govde.pack(fill="both", expand=True)
        self._ana_sayfa()
        self._liste_sayfasi()
        self._oynatici_sayfasi()
        self.sayfa_goster("ana")
        if not profil:
            self.giris_ekrani()
        if not self.a.yasal_onay:
            root.after(300, self.kosullar)

        root.bind_all("<KeyPress>", self._tus)
        root.protocol("WM_DELETE_WINDOW", self.kapat)
        root.after(30, self._kuyruk)
        root.after(10, self._tik)
        # olcum biraz islemci kullanir: pencere ve ana sayfa yerlesince yap
        root.after(2500, lambda: self.arka(sistem_analizi, self._sistem_hazir))

    @staticmethod
    def _bos_resim(w, h):
        bos = Image.new("RGB", (w, h), "#232833")
        d = ImageDraw.Draw(bos)
        d.polygon([(w / 2 - 12, h / 2 - 14), (w / 2 - 12, h / 2 + 14), (w / 2 + 14, h / 2)], fill="#3a4150")
        return ImageTk.PhotoImage(bos)

    # ------------------------------------------------------------ ust cubuk

    def _ust_cubuk(self):
        self.ust = tk.Frame(self.root, bg=PANEL, height=64)
        self.ust.pack(fill="x")
        logo = tk.Label(self.ust, text="▚ ASCII Video", bg=PANEL, fg=VURGU, font=("Consolas", 17, "bold"),
                        cursor="hand2")
        logo.pack(side="left", padx=(18, 22), pady=12)
        logo.bind("<Button-1>", lambda e: self.sayfa_goster("ana"))

        kutu = tk.Frame(self.ust, bg=KART_UST, highlightthickness=1, highlightbackground=CIZGI,
                        highlightcolor=VURGU)
        kutu.pack(side="left", fill="x", expand=True, pady=12)
        self.arama = tk.Entry(kutu, bg=KART_UST, fg=YAZI, insertbackground=YAZI, relief="flat",
                              font=(FONT, 12), bd=0)
        self.arama.pack(side="left", fill="x", expand=True, padx=12, ipady=7)
        self.yer_tutucu = "YouTube'da ara ya da link yapıştır..."
        self._yer_tutucu_koy()
        self.arama.bind("<FocusIn>", self._yer_tutucu_sil)
        self.arama.bind("<FocusOut>", lambda e: self._yer_tutucu_koy())
        self.arama.bind("<Return>", lambda e: self.ara())
        buton(kutu, "Ara", self.ara, ana=True, pady=6).pack(side="right", padx=4, pady=4)

        sag = tk.Frame(self.ust, bg=PANEL)
        sag.pack(side="right", padx=14)
        self.btn_profil, self.menu_profil = secici(sag, "")
        self.btn_profil.config(bg=KART_UST, fg=VURGU, font=(FONT, 10, "bold"))
        self.btn_profil.pack(side="right", padx=(8, 0))
        self._profil_menusu()
        self.btn_oynatici = buton(sag, "▶ Oynatılan", lambda: self.sayfa_goster("oynatici"))
        buton(sag, "İndirdiklerim", self.indirilenleri_goster).pack(side="right", padx=4)
        buton(sag, "Ana sayfa", lambda: self.sayfa_goster("ana")).pack(side="right", padx=4)

    # ------------------------------------------------------------ profiller

    def _profil_menusu(self):
        p = akis.profiller_oku()
        self.btn_profil.config(text=f"👤 {av.kisalt(p['aktif'], 14) if p['aktif'] else 'Giriş yap'} ▾")
        m = self.menu_profil
        m.delete(0, "end")
        for ad in p["liste"]:
            m.add_command(label=("● " if ad == p["aktif"] else "    ") + ad, command=lambda a=ad: self.profile_gec(a))
        if p["liste"]:
            m.add_separator()
        m.add_command(label="    + Yeni profil", command=self.giris_ekrani)
        if p["aktif"]:
            m.add_command(label="    Çıkış yap", command=self.cikis_yap)
        m.add_separator()
        m.add_command(label="    Kullanım koşulları", command=self.kosullar)

    def giris_ekrani(self):
        if getattr(self, "giris", None) is not None:
            return
        g = self.giris = tk.Frame(self.root, bg=BG)
        g.place(x=0, y=0, relwidth=1, relheight=1)
        kutu = tk.Frame(g, bg=PANEL, padx=36, pady=30)
        kutu.place(relx=0.5, rely=0.45, anchor="center")
        tk.Label(kutu, text="▚ ASCII Video", bg=PANEL, fg=VURGU, font=("Consolas", 22, "bold")).pack()
        tk.Label(kutu, text="Profilini seç ya da yeni bir profil oluştur.\n"
                            "İzlediklerine göre ana sayfada sana özel videolar çıkar.",
                 bg=PANEL, fg=SOLUK, font=(FONT, 10), justify="center").pack(pady=(6, 16))
        liste = akis.profiller_oku()["liste"]
        if liste:
            f = tk.Frame(kutu, bg=PANEL)
            f.pack(pady=(0, 14))
            for ad in liste:
                buton(f, "👤 " + ad, lambda a=ad: self.profile_gec(a), padx=16).pack(side="left", padx=4)
        tk.Label(kutu, text="Yeni profil adı", bg=PANEL, fg=YAZI, font=(FONT, 10)).pack(anchor="w")
        giris = tk.Entry(kutu, bg=KART_UST, fg=YAZI, insertbackground=YAZI, relief="flat", font=(FONT, 12),
                         width=28)
        giris.pack(ipady=7, pady=(4, 12), fill="x")
        giris.focus_set()

        def tamam(_e=None):
            ad = giris.get().strip()
            if ad:
                self.profile_gec(ad[:30])
        giris.bind("<Return>", tamam)
        buton(kutu, "Giriş yap", tamam, ana=True).pack(fill="x")
        if akis.profiller_oku()["aktif"]:
            l = tk.Label(kutu, text="Vazgeç", bg=PANEL, fg=SOLUK, font=(FONT, 9), cursor="hand2")
            l.pack(pady=(10, 0))
            l.bind("<Button-1>", lambda e: self._giris_kapat())
        tk.Label(kutu, text="Profiller sadece bu bilgisayarda tutulur, şifre gerekmez.",
                 bg=PANEL, fg=SOLUK, font=(FONT, 8)).pack(pady=(12, 0))

    def kosullar(self):
        """Ilk acilista (ve 👤 menusunden) gosterilen kullanim kosullari."""
        p = tk.Toplevel(self.root, bg=PANEL)
        p.title("Kullanım koşulları")
        p.transient(self.root)
        p.resizable(False, False)
        tk.Label(p, text="Kullanım koşulları", bg=PANEL, fg=YAZI, font=(FONT, 13, "bold")).pack(
            padx=26, pady=(20, 8), anchor="w")
        tk.Label(p, text=KOSULLAR, bg=PANEL, fg=SOLUK, font=(FONT, 10), justify="left", wraplength=520).pack(
            padx=26, anchor="w")

        def kabul():
            self.a.yasal_onay = True
            self.a.kaydet()
            p.destroy()
        buton(p, "Okudum, kabul ediyorum", kabul, ana=True).pack(padx=26, pady=18, anchor="e")
        p.protocol("WM_DELETE_WINDOW", kabul if self.a.yasal_onay else self.kapat)
        p.grab_set()

    def youtubeda_ac(self):
        import webbrowser
        if self.k is not None and self.k.url:
            self.saat and not self.saat.durdu and self.oynat_duraklat()
            webbrowser.open(self.k.url)

    def _giris_kapat(self):
        if getattr(self, "giris", None) is not None:
            self.giris.destroy()
            self.giris = None

    def profile_gec(self, ad):
        self.oynaticiyi_kapat()
        akis.profil_sec(ad)
        self._giris_kapat()
        self._profil_menusu()
        self.oneri_zamani = 0.0
        self.sayfa_goster("ana")
        self.root.title(f"ASCII Video  ·  {ad}")

    def cikis_yap(self):
        self.oynaticiyi_kapat()
        p = akis.profiller_oku()
        p["aktif"] = None
        akis.profiller_yaz(p)
        self._profil_menusu()
        self.giris_ekrani()

    def oneri_yenile(self):
        """Izleme gecmisine gore 'Senin icin' bolumunu doldurur."""
        sorgular = akis.oneri_sorgulari(2)
        f = self.bolumler["oneri"][0]
        if not sorgular:
            f.pack_forget()
            return
        self.oneri_zamani = time.time()
        self._ust_bolumleri_diz(oneri=True)
        if not self.bolumler["oneri"][2]:
            self._bolum_mesaj("oneri", "İzlediklerine göre videolar hazırlanıyor...")
        izlenen = akis.izlenenler()

        def getir():
            gruplar = []
            for s in sorgular:
                try:
                    gruplar.append([v for v in akis_ara(s, 15)
                                    if v.get("id") not in izlenen and v.get("sure") and v["sure"] >= 60])
                except Exception:
                    pass
            out, gorulen = [], set()
            for i in range(15):  # sorgulari karistir: her birinden sirayla
                for gr in gruplar:
                    if i < len(gr) and gr[i]["id"] not in gorulen:
                        gorulen.add(gr[i]["id"])
                        out.append(gr[i])
            return out[:12]

        def bitti(v):
            if v:
                self._bolum_doldur("oneri", v)
            elif not self.bolumler["oneri"][2]:
                f.pack_forget()
        self.arka(getir, bitti, havuz=True)

    def _ust_bolumleri_diz(self, oneri=None):
        """'Izlemeye devam et' ve 'Senin icin' bolumlerini kategori satirlarinin ustune dizer."""
        ilk_kategori = self.bolumler[akis.KATEGORILER[0][0]][0]
        for anahtar in ("devam", "oneri"):
            f = self.bolumler[anahtar][0]
            goster = f.winfo_manager() != "" if (anahtar == "oneri" and oneri is None) else \
                (oneri if anahtar == "oneri" else bool(self.bolumler["devam"][2]))
            f.pack_forget()
            if goster:
                f.pack(fill="x", before=ilk_kategori)

    def _yer_tutucu_koy(self):
        if not self.arama.get():
            self.arama.insert(0, self.yer_tutucu)
            self.arama.config(fg=SOLUK)

    def _yer_tutucu_sil(self, _e=None):
        if self.arama.get() == self.yer_tutucu:
            self.arama.delete(0, "end")
            self.arama.config(fg=YAZI)

    def sayfa_goster(self, ad):
        if ad == "oynatici" and self.k is None and self.yukleniyor is None:
            return
        for s in (self.sayfa_ana, self.sayfa_liste, self.sayfa_oynat):
            s.pack_forget()
        {"ana": self.sayfa_ana, "liste": self.sayfa_liste, "oynatici": self.sayfa_oynat}[ad].pack(
            fill="both", expand=True)
        self.aktif = ad
        if ad == "oynatici":
            self.ekran.focus_set()
            self.btn_oynatici.pack_forget()
            self.ciz = True
        else:
            if self.k is not None or self.yukleniyor is not None:
                self.btn_oynatici.pack(side="right", padx=4)
            if ad == "ana":
                self._devam_bolumunu_yenile()

    # ------------------------------------------------------------ ana sayfa

    def _ana_sayfa(self):
        self.sayfa_ana = tk.Frame(self.govde, bg=BG)
        self.ana = Kaydirilabilir(self.sayfa_ana)
        self.ana.pack(fill="both", expand=True)
        ic = self.ana.ic

        cipler = tk.Frame(ic, bg=BG)
        cipler.pack(fill="x", padx=20, pady=(16, 4))
        for ad, sorgu in akis.KATEGORILER:
            b = tk.Button(cipler, text=ad, bg=KART_UST, fg=YAZI, activebackground=VURGU,
                          activeforeground="#0b0d10", relief="flat", bd=0, padx=14, pady=5,
                          font=(FONT, 10), cursor="hand2",
                          command=lambda s=sorgu, a=ad: self.ara(s, a))
            b.pack(side="left", padx=(0, 8))

        self.bolumler = {}  # ad -> (cerceve, satir, [kartlar])
        self.bolum_sira = []
        self._bolum_olustur("devam", "İzlemeye devam et")
        self._bolum_olustur("oneri", "Senin için")
        for ad, sorgu in akis.KATEGORILER:
            self._bolum_olustur(ad, ad, tumu=lambda s=sorgu, a=ad: self.ara(s, a))
        self._yerlesim_bekliyor = None
        self.ana.cv.bind("<Configure>", lambda e: self._yerlesim_planla(), add="+")

        onbellek = akis.anasayfa_onbellek()
        for ad, _ in akis.KATEGORILER:
            if onbellek["bolumler"].get(ad):
                self._bolum_doldur(ad, onbellek["bolumler"][ad])
            else:
                self._bolum_mesaj(ad, "Yükleniyor...")
        if onbellek.get("surum") != 2:  # eski (filtresiz) liste: hepsini yenile
            onbellek["surum"] = 2
            onbellek["zamanlar"] = {}
        self.ana_sayfayi_yenile(onbellek)  # sadece eskiyen bolumleri getirir

    def _bolum_olustur(self, anahtar, baslik, tumu=None):
        f = tk.Frame(self.ana.ic, bg=BG)
        bas = tk.Frame(f, bg=BG)
        bas.pack(fill="x", padx=20, pady=(18, 8))
        tk.Label(bas, text=baslik, bg=BG, fg=YAZI, font=(FONT, 14, "bold")).pack(side="left")
        if tumu:
            l = tk.Label(bas, text="Tümünü gör ›", bg=BG, fg=VURGU, font=(FONT, 10), cursor="hand2")
            l.pack(side="right")
            l.bind("<Button-1>", lambda e: tumu())
        satir = tk.Frame(f, bg=BG)
        satir.pack(fill="x", padx=13)
        self.bolumler[anahtar] = (f, satir, [])
        self.bolum_sira.append(anahtar)
        if anahtar not in ("devam", "oneri"):
            f.pack(fill="x")

    def _bolum_mesaj(self, anahtar, metin):
        f, satir, kartlar = self.bolumler[anahtar]
        for c in satir.winfo_children():
            c.destroy()
        kartlar.clear()
        tk.Label(satir, text=metin, bg=BG, fg=SOLUK, font=(FONT, 10)).pack(anchor="w", padx=8, pady=20)

    def _bolum_doldur(self, anahtar, videolar, ilerlemeler=None):
        f, satir, kartlar = self.bolumler[anahtar]
        for c in satir.winfo_children():
            c.destroy()
        kartlar.clear()
        for i, v in enumerate(videolar[:12]):
            alt = " · ".join(x for x in (v.get("kanal", ""), av.sure_yaz(v["sure"]) if v.get("sure") else "") if x)
            oran = ilerlemeler[i] if ilerlemeler else None
            kart = VideoKarti(satir, self.bos_resim_buyuk, v.get("baslik", ""), alt,
                              lambda v=v: self.izle(v["url"], v.get("baslik", ""), v.get("id")))
            kartlar.append(kart)
            self.kucuk_resim(v.get("id"), kart.resim, (IZ_W, IZ_H), oran)
        self._yerlestir()

    def _yerlesim_planla(self):
        if self._yerlesim_bekliyor:
            self.root.after_cancel(self._yerlesim_bekliyor)
        self._yerlesim_bekliyor = self.root.after(120, self._yerlestir)

    def _yerlestir(self):
        self._yerlesim_bekliyor = None
        gen = max(300, self.ana.cv.winfo_width())
        n = max(1, (gen - 30) // IZ_KART)
        for anahtar in self.bolum_sira:
            _, _, kartlar = self.bolumler[anahtar]
            for i, k in enumerate(kartlar):
                if i < n:
                    k.grid(row=0, column=i, padx=7, pady=2, sticky="n")
                else:
                    k.grid_remove()

    def _devam_bolumunu_yenile(self):
        liste = akis.devam_listesi()
        if liste:
            oranlar = [min(1.0, e["t"] / e["sure"]) if e.get("sure") else 0 for e in liste]
            self._bolum_doldur("devam", liste, oranlar)
        else:
            self.bolumler["devam"][2].clear()
        self._ust_bolumleri_diz()
        if time.time() - self.oneri_zamani > 1800 and not self.engellendi:  # yarim saatte bir
            self.oneri_yenile()

    def ana_sayfayi_yenile(self, onbellek):
        def getir(ad, sorgu):
            # cok sonuc al, kalitesizleri ele: kisa (shorts), az izlenen ve canli yayinlari at,
            # kalanlari izlenmeye gore sirala
            sonuc = akis_ara(sorgu, 20)
            iyi = [v for v in sonuc if v.get("sure") and v["sure"] >= 90 and (v.get("izlenme") or 0) >= 100_000]
            if len(iyi) < 6:
                iyi = [v for v in sonuc if v.get("sure") and v["sure"] >= 60]
            iyi.sort(key=lambda v: -(v.get("izlenme") or 0))
            return iyi[:12]

        def bitti(ad, sonuc):
            if sonuc:
                onbellek["bolumler"][ad] = sonuc
                onbellek.setdefault("zamanlar", {})[ad] = time.time()
                onbellek["zaman"] = time.time()
                akis.anasayfa_kaydet(onbellek)
                self._bolum_doldur(ad, sonuc)

        def hata(ad):
            if not self.bolumler[ad][2]:
                self._bolum_mesaj(ad, "Yüklenemedi. İnternet bağlantını kontrol et.")

        # YouTube'u yormamak icin: sadece 1 gunden eski bolumler, tek tek ve aralikli
        zamanlar = onbellek.get("zamanlar", {})
        eskiler = [(ad, s) for ad, s in akis.KATEGORILER
                   if not onbellek["bolumler"].get(ad) or time.time() - zamanlar.get(ad, 0) > ONBELLEK_SURESI]

        def sirayla():
            for ad, sorgu in eskiler:
                if self.engellendi:
                    return
                try:
                    self.q.put((bitti, (ad, getir(ad, sorgu))))
                except Exception as e:
                    hata_kaydet()
                    if bot_engeli(e):
                        self.engellendi = True
                    self.q.put((hata, (ad,)))
                time.sleep(3)
        threading.Thread(target=sirayla, daemon=True).start()

    # ------------------------------------------------------------ liste sayfasi

    def _liste_sayfasi(self):
        self.sayfa_liste = tk.Frame(self.govde, bg=BG)
        self.liste_baslik = tk.Label(self.sayfa_liste, text="", bg=BG, fg=YAZI, font=(FONT, 14, "bold"),
                                     anchor="w")
        self.liste_baslik.pack(fill="x", padx=20, pady=(16, 6))
        self.liste = Kaydirilabilir(self.sayfa_liste)
        self.liste.pack(fill="both", expand=True)

    def ara(self, sorgu=None, baslik=None):
        if sorgu is None:
            self._yer_tutucu_sil()
            sorgu = self.arama.get().strip()
            if not sorgu:
                return
            self.root.focus_set()
            if av.link_mi(sorgu):
                self.izle(sorgu, "")
                return
        baslik = baslik or f"“{sorgu}”"
        self.sayfa_goster("liste")
        self.liste_baslik.config(text=f"{baslik} aranıyor...")
        self.liste.mesaj("Aranıyor...", "")
        self.arka(lambda: akis_ara(sorgu, 20),
                  lambda s: self._sonuclar(baslik, s),
                  lambda e: self.liste.mesaj("Arama yapılamadı",
                                             "İnternet bağlantını kontrol et.\n" + av.kisalt(e, 200)))

    def _sonuclar(self, baslik, sonuclar):
        self.liste_baslik.config(text=f"{baslik} için sonuçlar" if baslik.startswith("“") else baslik)
        if not sonuclar:
            self.liste.mesaj("Sonuç bulunamadı", "Başka kelimelerle dene.")
            return
        self.liste.temizle()
        for v in sonuclar:
            alt = [v["kanal"], av.sure_yaz(v["sure"]) if v["sure"] else "canlı yayın"]
            if v["izlenme"]:
                alt.append(f"{v['izlenme']:,} izlenme".replace(",", "."))
            if akis.yerel_dosya(v.get("id")):
                alt.append("✓ indirildi")
            izle = (lambda v=v: self.izle(v["url"], v["baslik"], v.get("id")))
            lbl = self.liste.kart(self.bos_resim, v["baslik"], "   ·   ".join(x for x in alt if x), izle,
                                  [("▶ İzle", izle, True)])
            self.kucuk_resim(v.get("id"), lbl)

    def indirilenleri_goster(self):
        self.sayfa_goster("liste")
        videolar = av.indirilenler()
        if not videolar:
            self.liste_baslik.config(text="İndirdiklerim")
            self.liste.mesaj("Henüz indirilmiş video yok",
                             "İzlerken '⬇ İndir' düğmesine basarsan video buraya kaydedilir\n"
                             "ve sonra internetsiz izlenebilir.")
            return
        toplam = sum(v["boyut"] for v in videolar) / 1024 / 1024
        self.liste_baslik.config(
            text=f"İndirdiklerim  ·  {len(videolar)} video  ·  {toplam:.0f} MB  ·  internetsiz izlenir")
        self.liste.temizle()
        for v in videolar:
            alt = [v["kanal"], av.sure_yaz(v["sure"]) if v["sure"] else "", f"{v['boyut'] / 1024 / 1024:.1f} MB"]
            izle = (lambda v=v: self.dosya_ac(v["yol"], v["baslik"]))
            sil = (lambda v=v: self.sil(v))
            lbl = self.liste.kart(self.bos_resim, v["baslik"], "   ·   ".join(x for x in alt if x), izle,
                                  [("▶ İzle", izle, True), ("Sil", sil, False)])
            vid = os.path.splitext(os.path.basename(v["yol"]))[0]
            if len(vid) == 11:
                self.kucuk_resim(vid, lbl)

    def sil(self, v):
        pencere = tk.Toplevel(self.root, bg=PANEL)
        pencere.title("Sil")
        pencere.transient(self.root)
        pencere.resizable(False, False)
        tk.Label(pencere, text="Bu video silinsin mi?", bg=PANEL, fg=YAZI, font=(FONT, 12, "bold")).pack(
            padx=24, pady=(20, 4))
        tk.Label(pencere, text=av.kisalt(v["baslik"], 70), bg=PANEL, fg=SOLUK, font=(FONT, 10)).pack(padx=24)
        f = tk.Frame(pencere, bg=PANEL)
        f.pack(pady=18)

        def evet():
            if self.k is not None and self.k.yerel == v["yol"]:
                self.oynaticiyi_kapat()
            av.video_sil(v["yol"])
            pencere.destroy()
            self.indirilenleri_goster()
        buton(f, "Evet, sil", evet, ana=True).pack(side="left", padx=6)
        buton(f, "Vazgeç", pencere.destroy).pack(side="left", padx=6)
        pencere.grab_set()

    # ------------------------------------------------------------ arka plan isleri

    def _kuyruk(self):
        try:
            while True:
                f, args = self.q.get_nowait()
                try:
                    f(*args)
                except tk.TclError:
                    pass
                except Exception:  # bir hata kuyrugu durdurmasin (yoksa resimler/videolar hic acilmaz)
                    hata_kaydet()
        except queue.Empty:
            pass
        self.root.after(30, self._kuyruk)

    def arka(self, is_, bitince=None, hata=None, havuz=False):
        def calis():
            try:
                sonuc = is_()
                if bitince:
                    self.q.put((bitince, (sonuc,)))
            except Exception as e:  # noqa: BLE001
                hata_kaydet()
                if hata:
                    self.q.put((hata, (e,)))
        if havuz:
            self.havuz.submit(calis)
        else:
            threading.Thread(target=calis, daemon=True).start()

    def kucuk_resim(self, vid, etiket, boyut=(THUMB_W, THUMB_H), oran=None):
        """Kucuk resmi diskten ya da YouTube'dan getirir, etikete koyar (oran: izleme cubugu)."""
        if not vid:
            return
        anahtar = (vid, boyut, None if oran is None else round(oran, 2))
        if anahtar in self.resimler:
            etiket.config(image=self.resimler[anahtar])
            return
        yol = os.path.join(THUMB_DIR, vid + ".jpg")

        def koy(_):
            try:
                im = Image.open(yol).convert("RGB").resize(boyut, Image.LANCZOS)
                if oran is not None:
                    d = ImageDraw.Draw(im)
                    d.rectangle([0, boyut[1] - 5, boyut[0], boyut[1]], fill="#3a3f4a")
                    d.rectangle([0, boyut[1] - 5, int(boyut[0] * oran), boyut[1]], fill=UYARI)
                self.resimler[anahtar] = ImageTk.PhotoImage(im)
                if etiket.winfo_exists():
                    etiket.config(image=self.resimler[anahtar])
            except Exception:
                pass

        def calis():
            try:
                if not os.path.exists(yol):
                    os.makedirs(THUMB_DIR, exist_ok=True)
                    with urllib.request.urlopen(f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg", timeout=8) as r:
                        veri = r.read()
                    with open(yol, "wb") as f:
                        f.write(veri)
                self.q.put((koy, (None,)))
            except Exception:
                pass
        self.resim_havuzu.submit(calis)

    # ------------------------------------------------------------ sistem ve otomatik ayar

    def _sistem_hazir(self, s):
        self.sistem = s
        self.oto_sutun = s["sutun"]
        self._durum_yaz()
        if self.k is not None and self.a.otomatik:
            self._kaliteyi_uygula()

    def sutun(self):
        return self.oto_sutun if self.a.otomatik else self.a.gui_sutun

    def hedef_kalite(self):
        if self.a.otomatik or not self.a.kalite:
            anahtar = "orijinal_kalite" if self.a.mod == "orijinal" else "kalite"
            q = self.sistem[anahtar]
            for _ in range(self.ag_dusus):
                kucukler = [x for x in akis.KALITELER if x < q]
                q = kucukler[-1] if kucukler else q
            return q
        return self.a.kalite

    def cozme_genisligi(self):
        return self.sistem["orijinal_cozme" if self.a.mod == "orijinal" else "cozme"]

    def _durum_yaz(self):
        s = self.sistem
        ram = f", {s['ram']:.0f} GB" if s.get("ram") else ""
        kalite = f"{self.k.kalite}p" if self.k else f"{self.hedef_kalite()}p"
        oto = "otomatik" if self.a.otomatik else "elle"
        self.lbl_durum.config(text=f"Sistem: {s['ad']} ({s['cekirdek']} çekirdek{ram})  ·  {kalite}  ·  "
                                   f"netlik {self.sutun()}  ·  {oto}")
        self.btn_kalite.config(text=f"Kalite: {'Otomatik' if self.a.otomatik else str(self.a.kalite) + 'p'} ▾")

    def _otomatik_ayarla(self):
        """Her 3 saniyede: sistem zorlaniyorsa netligi/kaliteyi dusur, rahatsa yukselt."""
        simdi = time.perf_counter()
        if simdi - self.son_ayar < 3 or not self.a.otomatik or not self.isler or not self.k:
            return
        self.son_ayar = simdi
        ort = sum(self.isler) / len(self.isler)
        self.isler.clear()
        aralik = 1.0 / max(1.0, self.k.fps)
        self.tamponlar = [t for t in self.tamponlar if simdi - t < 15]
        if self.ag_dusus and not self.tamponlar and simdi - self.son_takilma > 90:
            self.ag_dusus -= 1  # internet bir sure sorunsuz: kaliteyi geri yukselt
            self.son_takilma = simdi
            if self._kaliteyi_uygula():
                self.bilgi(f"İnternet düzeldi: kalite {self.k.kalite}p")
            return
        if len(self.tamponlar) >= 2 and self.k.yerel is None and self.k.kalite > 240:
            self.ag_dusus += 1
            self.tamponlar.clear()
            if self._kaliteyi_uygula():
                self.bilgi(f"İnternet yavaş: kalite {self.k.kalite}p'ye düşürüldü")
            return
        if self.a.mod == "orijinal":
            return
        if ort > aralik * 0.85 and self.oto_sutun > 60:
            self.oto_sutun = max(60, self.oto_sutun - 20)
            self.bilgi(f"Bilgisayar zorlanıyor: netlik {self.oto_sutun}")
            self.ciz = True
        elif ort < aralik * 0.35 and self.oto_sutun < self.sistem["sutun_max"]:
            self.oto_sutun = min(self.sistem["sutun_max"], self.oto_sutun + 20)
            self.ciz = True
        self._durum_yaz()

    def _kaliteyi_uygula(self):
        """Akis kalitesini hedefe getirir (gerekirse goruntu akisini yeni kaliteyle yeniden baslatir)."""
        if not self.k or self.k.yerel is not None or not self.k.info:
            self._durum_yaz()
            return False
        q = self.hedef_kalite()
        eski = self.k.kalite
        try:
            akis.kalite_degistir(self.k, q)
        except Exception:
            return False
        if self.k.kalite != eski or self.video.w != min(self.cozme_genisligi(), self.k.w) // 2 * 2:
            t = self.saat.zaman()
            self.video.kapat()
            self.video = akis.VideoAkisi(self.k, self.cozme_genisligi())
            self.video.baslat(t)
            self.son_yeniden = time.perf_counter()
        self._durum_yaz()
        return self.k.kalite != eski

    # ------------------------------------------------------------ oynatici arayuzu

    def _oynatici_sayfasi(self):
        self.sayfa_oynat = tk.Frame(self.govde, bg="black")
        self.ekran = tk.Canvas(self.sayfa_oynat, bg="black", highlightthickness=0, cursor="hand2")
        self.ekran.pack(fill="both", expand=True)
        self.ekran_resim = self.ekran.create_image(0, 0, anchor="center")
        self.ekran.bind("<Button-1>", lambda e: self.oynat_duraklat())
        self.ekran.bind("<Double-Button-1>", lambda e: self.tam_ekran_degis())
        self.ekran.bind("<Configure>", lambda e: setattr(self, "ciz", True))

        # kaldigin yerden devam bildirimi
        self.devam_kutu = tk.Frame(self.ekran, bg=PANEL, highlightthickness=1, highlightbackground=VURGU)
        self.lbl_devam = tk.Label(self.devam_kutu, text="", bg=PANEL, fg=YAZI, font=(FONT, 10))
        self.lbl_devam.pack(side="left", padx=(12, 8), pady=8)
        buton(self.devam_kutu, "↺ Baştan başla", self._bastan, pady=4).pack(side="left", padx=(0, 8), pady=6)

        k = self.kontroller = tk.Frame(self.sayfa_oynat, bg=PANEL)
        k.pack(fill="x", side="bottom")
        ilerleme = tk.Frame(k, bg=PANEL)
        ilerleme.pack(fill="x", padx=14, pady=(10, 2))
        self.lbl_zaman = tk.Label(ilerleme, text="0:00", bg=PANEL, fg=YAZI, font=(FONT, 10), width=8)
        self.lbl_zaman.pack(side="left")
        self.cubuk = Kaydirici(ilerleme, en=400, alt=0, ust=1000, deger=0,
                               degisti=self._cubuk_surukle, birakti=self._cubuk_birak)
        self.cubuk.pack(side="left", fill="x", expand=True, padx=6)
        self.lbl_sure = tk.Label(ilerleme, text="0:00", bg=PANEL, fg=SOLUK, font=(FONT, 10), width=8)
        self.lbl_sure.pack(side="left")

        alt = tk.Frame(k, bg=PANEL)
        alt.pack(fill="x", padx=12, pady=(2, 6))
        buton(alt, "« 10", lambda: self.sar(-10)).pack(side="left", padx=2)
        self.btn_oynat = buton(alt, "❚❚  Duraklat", self.oynat_duraklat, ana=True, padx=18)
        self.btn_oynat.pack(side="left", padx=4)
        buton(alt, "10 »", lambda: self.sar(10)).pack(side="left", padx=2)
        # width=1: uzun basliklar sagdaki dugmeleri sikistirmasin, kalan bosluga sigsin
        self.lbl_baslik = tk.Label(alt, text="", bg=PANEL, fg=SOLUK, font=(FONT, 10), anchor="w", width=1)
        self.lbl_baslik.pack(side="left", padx=14, fill="x", expand=True)

        buton(alt, "⛶", self.tam_ekran_degis, padx=10).pack(side="right", padx=2)
        ses_f = tk.Frame(alt, bg=PANEL)
        ses_f.pack(side="right", padx=8)
        tk.Label(ses_f, text="Ses", bg=PANEL, fg=SOLUK, font=(FONT, 9)).pack(side="left")
        self.ses_cubuk = Kaydirici(ses_f, en=90, alt=0, ust=150, deger=int(self.a.ses_seviyesi * 100),
                                   degisti=self._ses_degisti)
        self.ses_cubuk.pack(side="left", padx=4)
        self.btn_indir = buton(alt, "⬇ İndir", self.indir)
        self.btn_indir.pack(side="right", padx=2)
        # izlenmenin/begeninin video sahibine gitmesi icin asil sayfaya kolay gecis
        self.btn_yt = buton(alt, "YouTube'da aç", self.youtubeda_ac)
        self.btn_yt.pack(side="right", padx=2)
        self.var_altyazi = tk.BooleanVar(value=self.a.altyazi)
        self.chk_altyazi = tk.Checkbutton(alt, text="Altyazı", variable=self.var_altyazi, bg=PANEL, fg=YAZI,
                                          selectcolor=KART_UST, activebackground=PANEL, activeforeground=YAZI,
                                          font=(FONT, 10), bd=0, highlightthickness=0, cursor="hand2",
                                          disabledforeground=SOLUK, command=self._altyazi_degisti)
        self.chk_altyazi.pack(side="right", padx=8)
        self.btn_kalite, self.menu_kalite = secici(alt, "Kalite: Otomatik ▾")
        self.btn_kalite.pack(side="right", padx=2)
        self.btn_mod, self.menu_mod = secici(alt, "")
        self.btn_mod.pack(side="right", padx=2)
        self.var_mod = tk.StringVar(value=self.a.mod)
        for anahtar, ad, aciklama in av.MODLAR:
            self.menu_mod.add_radiobutton(label=f"{ad}  —  {aciklama.replace(' (sadece pencerede)', '')}",
                                          variable=self.var_mod, value=anahtar,
                                          command=lambda m=anahtar: self.mod_sec(m))
        self._mod_yazisi()

        ayar = tk.Frame(k, bg=PANEL)
        ayar.pack(fill="x", padx=12, pady=(0, 10))
        net = tk.Frame(ayar, bg=PANEL)
        net.pack(side="left", padx=(4, 10))
        tk.Label(net, text="Netlik", bg=PANEL, fg=SOLUK, font=(FONT, 9)).pack(side="left")
        self.net_cubuk = Kaydirici(net, en=130, alt=60, ust=360, deger=self.a.gui_sutun,
                                   degisti=self._netlik_degisti)
        self.net_cubuk.pack(side="left", padx=4)
        self.var_renkli = tk.BooleanVar(value=self.a.renkli)
        self.var_iyi = tk.BooleanVar(value=self.a.iyilestir)
        self.var_oto = tk.BooleanVar(value=self.a.otomatik)
        for metin, var, komut in (
                ("Renkli", self.var_renkli, lambda: self._ayar("renkli", self.var_renkli.get())),
                ("İyileştir", self.var_iyi, lambda: self._ayar("iyilestir", self.var_iyi.get())),
                ("Otomatik ayar", self.var_oto, self._otomatik_degisti)):
            tk.Checkbutton(ayar, text=metin, variable=var, bg=PANEL, fg=YAZI, selectcolor=KART_UST,
                           activebackground=PANEL, activeforeground=YAZI, font=(FONT, 9), bd=0,
                           highlightthickness=0, cursor="hand2", command=komut).pack(side="left", padx=6)
        self.lbl_durum = tk.Label(ayar, text="", bg=PANEL, fg=SOLUK, font=(FONT, 9), anchor="e")
        self.lbl_durum.pack(side="right", padx=6)
        self._durum_yaz()

    def _mod_yazisi(self):
        self.btn_mod.config(text=f"Görüntü: {av.MOD_ADI[self.a.mod]} ▾")
        self.var_mod.set(self.a.mod)

    def _kalite_menusu(self):
        m = self.menu_kalite
        m.delete(0, "end")
        m.add_command(label=("● " if self.a.otomatik else "    ") + "Otomatik (önerilen)",
                      command=lambda: self.kalite_sec(0))
        if self.k is None or self.k.yerel is not None or not self.k.info:
            m.add_command(label="    İndirilen videonun kalitesi sabittir", state="disabled")
            return
        for q in akis.mevcut_kaliteler(self.k.info):
            secili = not self.a.otomatik and self.a.kalite == q
            m.add_command(label=("● " if secili else "    ") + f"{q}p", command=lambda q=q: self.kalite_sec(q))

    # ------------------------------------------------------------ video acma

    def izle(self, url, baslik, vid=None):
        """YouTube videosu: indirildiyse dosyadan, degilse indirmeden (akis) oynatir."""
        yerel = akis.yerel_dosya(vid)
        if yerel:
            self.dosya_ac(yerel, baslik)
            return
        self.oynaticiyi_kapat()
        self.gorev += 1
        gorev = self.gorev
        self.baslik_gecici = baslik
        self.yukleniyor = ("Video açılıyor...", 0.0)
        self.sayfa_goster("oynatici")
        self.lbl_baslik.config(text=av.kisalt(baslik, 80))
        kalite = self.hedef_kalite()

        def isle():
            info = akis.bilgi_al(url)
            return akis.kaynak_youtube(info, kalite)

        def bitti(k):
            if gorev == self.gorev:
                self.oynat_kaynak(k)

        def hata(e):
            if gorev == self.gorev:
                if bot_engeli(e):
                    self.engellendi = True
                    self.yukleniyor = ("YouTube bu bağlantıyı geçici olarak engelledi.\n"
                                       "Birkaç saat bekle ya da modemi kapatıp aç.\n"
                                       "İndirdiğin videolar bu sırada izlenebilir.", -1)
                else:
                    self.yukleniyor = ("Video açılamadı. İnternet bağlantını kontrol et.\n" + av.kisalt(e, 160), -1)
                self.ciz = True
        self.arka(isle, bitti, hata)

    def dosya_ac(self, yol, baslik):
        try:
            k = akis.kaynak_dosya(yol, baslik)
        except Exception as e:
            self.oynaticiyi_kapat()
            self.yukleniyor = (f"Video açılamadı: {av.kisalt(e, 120)}", -1)
            self.sayfa_goster("oynatici")
            return
        self.oynat_kaynak(k)

    def oynat_kaynak(self, k):
        self.oynaticiyi_kapat()
        self.gorev += 1
        self.k = k
        self.video = akis.VideoAkisi(k, self.cozme_genisligi())
        self.ses = None
        if not self.a.sessiz and av.sd is not None and k.ses_src:
            try:
                self.ses = akis.SesAkisi(k, self.a.ses_seviyesi)
            except Exception:
                self.ses = None
        self.saat = av.Saat(self.ses)
        bas = akis.devam_noktasi(k.id, k.sure)
        self.video.baslat(bas)
        self.saat.git(bas)  # sesi de hemen tamponlamaya baslatir (calmadan)
        self.baslatma_bekliyor = True
        self.baslatma_t0 = self.son_yeniden = self.son_takilma = time.perf_counter()
        self.kare = None
        self.yukleniyor = None
        self.altyazi = None
        self.altyazi_ipucu = 0
        self.ag_dusus = 0
        self.lbl_baslik.config(text=av.kisalt(k.baslik, 80))
        self.lbl_sure.config(text=av.sure_yaz(k.sure))
        self.root.title(f"ASCII Video  ·  {av.kisalt(k.baslik, 60)}")
        self.btn_indir.config(text="⬇ İndir" if k.yerel is None else "✓ İndirildi",
                              state="normal" if k.yerel is None else "disabled")
        self._kalite_menusu()
        self._durum_yaz()
        self._altyazi_yukle()
        self.sayfa_goster("oynatici")
        self._oynat_butonu()
        if bas:
            self.lbl_devam.config(text=f"Kaldığın yerden devam ediliyor  ·  {av.sure_yaz(bas)}")
            self.devam_kutu.place(x=16, rely=1.0, y=-16, anchor="sw")
            self.root.after(9000, self.devam_kutu.place_forget)
        else:
            self.devam_kutu.place_forget()
        self.son_kayit = time.perf_counter()

    def _altyazi_yukle(self):
        k = self.k
        gorev = self.gorev
        self.chk_altyazi.config(text="Altyazı (aranıyor)", state="disabled")
        hazir = akis.altyazi_diskten(k.id) if k.id else None

        def koy(a):
            if gorev != self.gorev:
                return
            self.altyazi = a
            if a:
                self.chk_altyazi.config(text=f"Altyazı ({a[0]})", state="normal")
            else:
                self.chk_altyazi.config(text="Altyazı yok", state="disabled")
        if hazir:
            koy(hazir)
        elif k.info:
            self.arka(lambda: akis.altyazi_getir(k.info), koy, lambda e: koy(None))
        elif k.id and len(k.id) == 11:  # indirilmis ama altyazisi kaydedilmemis
            self.arka(lambda: akis.altyazi_getir(akis.bilgi_al(f"https://www.youtube.com/watch?v={k.id}")),
                      koy, lambda e: koy(None))
        else:
            koy(None)

    def oynaticiyi_kapat(self):
        if self.k is not None and self.saat is not None:
            akis.gecmis_kaydet(self.k, self.saat.zaman())
        for x in (self.video, self.ses):
            if x:
                x.kapat()
        self.k = self.video = self.ses = self.saat = self.kare = None
        self.devam_kutu.place_forget()
        self.root.title("ASCII Video")

    def indir(self):
        k = self.k
        if not k or k.yerel is not None or not k.url or self.indirme:
            return
        self.indirme = k.id
        kalite = max(480, min(720, k.kalite))

        def ilerleme(d):
            if d.get("status") == "downloading":
                toplam = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                oran = (d.get("downloaded_bytes") or 0) / toplam if toplam else 0
                self.q.put((self._indirme_yaz, (k.id, f"⬇ %{oran * 100:.0f}")))

        def bitti(_):
            self.indirme = None
            if self.k is k:
                self.btn_indir.config(text="✓ İndirildi", state="disabled")
            self.bilgi("İndirildi · 'İndirdiklerim'den internetsiz izlenebilir")

        def hata(e):
            self.indirme = None
            if self.k is k:
                self.btn_indir.config(text="⬇ İndir", state="normal")
            self.bilgi("İndirilemedi: " + av.kisalt(e, 80))
        self.btn_indir.config(text="⬇ %0", state="disabled")
        self.bilgi("İndirilen video sadece kişisel kullanım içindir, paylaşma")
        self.arka(lambda: av.youtube_indir(k.url, ilerleme=ilerleme, kalite=kalite), bitti, hata)

    def _indirme_yaz(self, vid, metin):
        if self.k is not None and self.k.id == vid:
            self.btn_indir.config(text=metin)

    # ------------------------------------------------------------ kontroller

    def oynat_duraklat(self):
        if not self.saat or self.baslatma_bekliyor:
            return
        if self.saat.durdu:
            if self.k.sure and self.saat.zaman() >= self.k.sure - 0.5:
                self._git(0)
            self.saat.oynat()
        else:
            self.saat.duraklat()
            akis.gecmis_kaydet(self.k, self.saat.zaman())
        self._oynat_butonu()
        self.ciz = True

    def _oynat_butonu(self):
        durdu = not self.saat or (self.saat.durdu and not self.baslatma_bekliyor)
        self.btn_oynat.config(text="▶  Oynat" if durdu else "❚❚  Duraklat")

    def _git(self, t):
        if not self.saat:
            return
        if self.k.sure:
            t = min(t, self.k.sure - 0.3)
        t = max(0.0, t)
        self.saat.git(t)
        self.video.baslat(t)
        self.kare_zamani = self.son_yeniden = time.perf_counter()
        self.altyazi_ipucu = 0
        self.ciz = True

    def _bastan(self):
        self.devam_kutu.place_forget()
        self._git(0)

    def sar(self, sn):
        if self.saat:
            self._git(self.saat.zaman() + sn)
            self.bilgi(f"{abs(sn)} sn {'ileri' if sn > 0 else 'geri'}")

    def _cubuk_surukle(self, v):
        if self.k and self.k.sure:
            self.lbl_zaman.config(text=av.sure_yaz(v / 1000 * self.k.sure))

    def _cubuk_birak(self, v):
        if self.k and self.k.sure:
            self._git(v / 1000 * self.k.sure)

    def _ses_degisti(self, v):
        self.a.ses_seviyesi = int(v) / 100
        if self.ses:
            self.ses.seviye = self.a.ses_seviyesi
        self.a.kaydet()

    def _netlik_degisti(self, v):
        self.a.gui_sutun = int(round(v / 10) * 10)
        if self.a.otomatik:
            self.a.otomatik = False
            self.var_oto.set(False)
            self.bilgi("Otomatik ayar kapatıldı (netliği elle değiştirdin)")
        self.a.kaydet()
        self._durum_yaz()
        self.ciz = True

    def _otomatik_degisti(self):
        self.a.otomatik = self.var_oto.get()
        if self.a.otomatik:
            self.oto_sutun = self.sistem["sutun"]
            self.bilgi(f"Otomatik ayar açık · sistem: {self.sistem['ad']}")
        self.a.kaydet()
        self._kalite_menusu()
        self._kaliteyi_uygula()
        self.ciz = True

    def kalite_sec(self, q):
        if q == 0:
            self.a.otomatik = True
            self.oto_sutun = self.sistem["sutun"]
        else:
            self.a.otomatik = False
            self.a.kalite = q
            self.a.gui_sutun = int(self.sutun())
            self.net_cubuk.ayarla(self.a.gui_sutun)
        self.var_oto.set(self.a.otomatik)
        self.a.kaydet()
        self._kaliteyi_uygula()
        self._kalite_menusu()
        if self.k:
            self.bilgi(f"Kalite: {self.k.kalite}p")

    def _ayar(self, alan, deger):
        setattr(self.a, alan, deger)
        self.a.kaydet()
        self.ciz = True

    def _altyazi_degisti(self):
        self._ayar("altyazi", self.var_altyazi.get())

    def mod_sec(self, m):
        onceki = self.a.mod
        self.a.mod = m
        self.a.kaydet()
        self._mod_yazisi()
        self.bilgi(av.MOD_ADI[m] + (" · yazılar okunur" if m == "orijinal" else ""))
        if (m == "orijinal") != (onceki == "orijinal"):  # orijinal mod daha yuksek kalite ister
            self._kaliteyi_uygula()
        self.ciz = True

    def tam_ekran_degis(self):
        self.tam_ekran = not self.tam_ekran
        self.root.attributes("-fullscreen", self.tam_ekran)
        if self.tam_ekran:
            self.ust.pack_forget()
            self.kontroller.pack_forget()
            self.bilgi("Çıkmak için Esc ya da çift tıkla")
        else:
            self.govde.pack_forget()
            self.ust.pack(fill="x")
            self.govde.pack(fill="both", expand=True)
            self.kontroller.pack(fill="x", side="bottom")
        self.ciz = True

    def bilgi(self, metin):
        self.bilgi_metni, self.bilgi_bitis, self.ciz = metin, time.perf_counter() + 2.2, True

    def _tus(self, e):
        if isinstance(self.root.focus_get(), tk.Entry):
            return
        if self.aktif != "oynatici":
            if e.char and e.char.isprintable() and e.char.strip():
                self._yer_tutucu_sil()
                self.arama.focus_set()
            return
        k = e.keysym
        if k == "space":
            self.oynat_duraklat()
        elif k == "Left":
            self.sar(-10)
        elif k == "Right":
            self.sar(10)
        elif k in ("Up", "Down"):
            yeni = min(150, max(0, int(self.ses_cubuk.deger) + (10 if k == "Up" else -10)))
            self.ses_cubuk.ayarla(yeni)
            self._ses_degisti(yeni)
            self.bilgi(f"Ses %{yeni}")
        elif k in ("f", "F", "F11"):
            self.tam_ekran_degis()
        elif k == "Escape":
            if self.tam_ekran:
                self.tam_ekran_degis()
            else:
                self.sayfa_goster("ana")
        elif k in ("g", "G"):
            sira = [m[0] for m in av.MODLAR]
            self.mod_sec(sira[(sira.index(self.a.mod) + 1) % len(sira)])
        elif k in ("r", "R"):
            self.var_renkli.set(not self.var_renkli.get())
            self._ayar("renkli", self.var_renkli.get())
            self.bilgi("Renkli" if self.a.renkli else "Siyah-beyaz")
        elif k in ("c", "C") and self.altyazi:
            self.var_altyazi.set(not self.var_altyazi.get())
            self._altyazi_degisti()
            self.bilgi("Altyazı açık" if self.a.altyazi else "Altyazı kapalı")
        elif k in ("m", "M") and self.ses:
            self.ses.seviye = 0 if self.ses.seviye else self.a.ses_seviyesi or 1.0
            self.bilgi("Ses kapalı" if not self.ses.seviye else "Ses açık")

    # ------------------------------------------------------------ cizim dongusu

    def _tik(self):
        bekle = 30
        try:
            if self.k is not None or self.aktif == "oynatici":
                bekle = self._kare_guncelle()
        except Exception as e:  # beklenmeyen bir hata dongu durmasin
            self.oynaticiyi_kapat()
            self.yukleniyor = (f"Hata: {av.kisalt(e, 150)}", -1)
            self.ciz = True
        self.root.after(bekle, self._tik)

    def _kare_guncelle(self):
        simdi = time.perf_counter()
        if self.bilgi_metni and simdi > self.bilgi_bitis:
            self.bilgi_metni, self.ciz = "", True
        tamponda = False
        if self.k is not None:
            v, s = self.video, self.ses
            if self.baslatma_bekliyor:
                # goruntu ve ses hazir olunca (en fazla 6 sn) baslat
                ses_hazir = s is None or s.parcalar or s.eof
                if ((not v.bos() or v.bitti) and ses_hazir) or simdi - self.baslatma_t0 > 6:
                    self.baslatma_bekliyor = False
                    self.saat.oynat()
                    self.kare_zamani = simdi
                    self._oynat_butonu()
                else:
                    tamponda = True
                if v.bitti and v.hata and v.bos():
                    self.yukleniyor = ("Video oynatılamadı.\n" + av.kisalt(v.hata, 160), -1)
            if not self.saat.durdu:
                t = self.saat.zaman()
                bitti = (self.k.sure and t >= self.k.sure - 0.15) or \
                        (v.bitti and v.bos() and (s is None or s.bitti()) and not v.hata)
                if bitti:
                    self.saat.duraklat()
                    akis.gecmis_kaydet(self.k, self.k.sure or t)
                    self._oynat_butonu()
                    self.bilgi("Video bitti · tekrar izlemek için Oynat'a bas")
                else:
                    kare = v.al(t)
                    if kare is not None:
                        self.kare, self.ciz, self.kare_zamani = kare, True, simdi
                    elif (v.bos() and not v.bitti and simdi - self.kare_zamani > 0.6) or (s and s.bekliyor()):
                        tamponda = True
                if simdi - self.son_kayit > 5:
                    akis.gecmis_kaydet(self.k, t)
                    self.son_kayit = simdi
            if tamponda and self.tampon_bas is None:
                self.tampon_bas = simdi
                # atlama/acilis/kalite degisimi sonrasi yuklenme normaldir; sadece gercek takilmalari say
                if not self.baslatma_bekliyor and simdi - self.son_yeniden > 4:
                    self.tamponlar.append(simdi)
                    self.son_takilma = simdi
            elif not tamponda and self.tampon_bas is not None:
                self.tampon_bas = None
                self.ciz = True
            t = self.saat.zaman()
            if not self.cubuk.surukleniyor:
                self.lbl_zaman.config(text=av.sure_yaz(t))
                if self.k.sure:
                    self.cubuk.ayarla(t / self.k.sure * 1000)
            if self.altyazi and self.a.altyazi:
                metin, self.altyazi_ipucu = akis.altyazi_metni(self.altyazi[1], t, self.altyazi_ipucu)
                if metin != getattr(self, "_son_altyazi", ""):
                    self._son_altyazi = metin
                    self.ciz = True
            elif getattr(self, "_son_altyazi", ""):
                self._son_altyazi = ""
                self.ciz = True
            self._otomatik_ayarla()

        uzun_tampon = self.tampon_bas is not None and simdi - self.tampon_bas > 0.35
        if (self.ciz or uzun_tampon) and self.aktif == "oynatici":
            t0 = time.perf_counter()
            self._ekrani_ciz(uzun_tampon)
            self.isler.append(time.perf_counter() - t0)
            if len(self.isler) > 120:
                del self.isler[:60]
            self.ciz = False
        if self.k is not None and not self.saat.durdu:
            return 4
        return 30

    def _ekrani_ciz(self, tampon=False):
        W = max(50, self.ekran.winfo_width())
        H = max(50, self.ekran.winfo_height())
        self.ekran.delete("ust")
        if self.kare is not None and self.yukleniyor is None:
            t = self.saat.zaman() if self.saat else 0
            rgb = kare_resmi(self.kare, self.sutun(), self.a, W, H, t)
            self.foto = ImageTk.PhotoImage(Image.fromarray(rgb))
            self.ekran.itemconfig(self.ekran_resim, image=self.foto, state="normal")
            self.ekran.coords(self.ekran_resim, W // 2, H // 2)
            alt_kenar = H // 2 + rgb.shape[0] // 2
        else:
            self.ekran.itemconfig(self.ekran_resim, state="hidden")
            alt_kenar = H
        if self.yukleniyor is not None:
            metin, oran = self.yukleniyor
            self.ekran.create_text(W // 2, H // 2 - 30, text=av.kisalt(getattr(self, "baslik_gecici", ""), 80),
                                   fill=SOLUK, font=(FONT, 12), tags="ust")
            self.ekran.create_text(W // 2, H // 2, text=metin, fill=UYARI if oran < 0 else YAZI,
                                   font=(FONT, 14, "bold"), tags="ust", justify="center", width=W - 80)
        elif tampon or (self.k is not None and self.kare is None):
            self._etiket(W // 2, H // 2, "Yükleniyor...", 13)
        sub = getattr(self, "_son_altyazi", "")
        if sub and self.a.altyazi:
            boy = max(13, min(26, H // 28))
            y = min(H - 20, alt_kenar - 14)
            tid = self.ekran.create_text(W // 2, y, text=sub, fill="white", font=(FONT, boy, "bold"),
                                         tags="ust", justify="center", width=int(W * 0.8), anchor="s")
            x0, y0, x1, y1 = self.ekran.bbox(tid)
            r = self.ekran.create_rectangle(x0 - 10, y0 - 4, x1 + 10, y1 + 4, fill="#000000", outline="",
                                            tags="ust")
            self.ekran.tag_raise(tid, r)
        if self.bilgi_metni:
            self._etiket(W // 2, 34, self.bilgi_metni, 12, VURGU)
        if (self.k is not None and self.saat.durdu and not self.baslatma_bekliyor and not self.bilgi_metni
                and self.yukleniyor is None):
            self.ekran.create_text(W // 2, H // 2, text="❚❚", fill="white", font=(FONT, 40, "bold"), tags="ust")

    def _etiket(self, x, y, metin, boy, cerceve=None):
        tid = self.ekran.create_text(x, y, text=metin, fill=YAZI, font=(FONT, boy, "bold"), tags="ust")
        x0, y0, x1, y1 = self.ekran.bbox(tid)
        r = self.ekran.create_rectangle(x0 - 14, y0 - 7, x1 + 14, y1 + 7, fill="#000000",
                                        outline=cerceve or CIZGI, tags="ust")
        self.ekran.tag_raise(tid, r)

    def kapat(self):
        self.a.kaydet()
        self.oynaticiyi_kapat()
        self.havuz.shutdown(wait=False, cancel_futures=True)
        self.resim_havuzu.shutdown(wait=False, cancel_futures=True)
        self.root.destroy()


ONBELLEK_SURESI = 24 * 3600  # ana sayfa bolumleri gunde bir yenilenir


def bot_engeli(e):
    return "not a bot" in str(e) or "Sign in to confirm" in str(e)


def akis_ara(sorgu, adet):
    return av.youtube_ara(sorgu, adet)


KOSULLAR = (
    "• ASCII Video bağımsız, kâr amacı gütmeyen bir hobi projesidir. YouTube veya Google ile "
    "bir bağlantısı yoktur, onlar tarafından onaylanmamıştır.\n\n"
    "• Videolar, resimler ve altyazılar sahiplerine aittir. Uygulama hiçbir içeriği kendisi "
    "barındırmaz, sadece senin isteğinle oynatır.\n\n"
    "• Sadece kişisel izleme içindir. İndirdiğin videoları paylaşma, yeniden yükleme, satma.\n\n"
    "• Bu şekilde izlemek YouTube'un kullanım şartlarına aykırı olabilir. Kullanım sorumluluğu "
    "kullanıcıya aittir.\n\n"
    "• Video sahiplerini desteklemek için beğendiğin videoları 'YouTube'da aç' düğmesiyle "
    "asıl sayfasında izle, abone ol.\n\n"
    "• İzleme geçmişin ve profilin sadece bu bilgisayarda tutulur, hiçbir yere gönderilmez."
)

HATA_DOSYASI =os.path.join(av.CACHE, "hata.log")


def hata_kaydet(*bilgi):
    """Pencereli surumde (pythonw) hatalar gorunmez; dosyaya yazar ki sorun bulunabilsin."""
    import traceback
    metin = "".join(traceback.format_exception(*bilgi)) if bilgi else traceback.format_exc()
    try:
        os.makedirs(av.CACHE, exist_ok=True)
        with open(HATA_DOSYASI, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + metin + "\n")
    except Exception:
        pass
    return metin


def main():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)  # yuksek DPI ekranlarda bulanik olmasin
    except Exception:
        pass
    root = tk.Tk()
    app = Uygulama(root)

    def tk_hatasi(*bilgi):
        metin = hata_kaydet(*bilgi)
        try:
            app.bilgi("Bir hata oldu: " + av.kisalt(str(bilgi[1]), 70))
        except Exception:
            pass
        sys.__stderr__ and sys.__stderr__.write(metin)
    root.report_callback_exception = tk_hatasi
    threading.excepthook = lambda a: hata_kaydet(a.exc_type, a.exc_value, a.exc_traceback)
    root.mainloop()


if __name__ == "__main__":
    main()
