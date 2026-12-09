"""ASCII Video - tarayici olmadan, terminalde YouTube izle.

Calistirmak icin:  python ascii_video.py          (menu acilir)
Dogrudan izlemek:  python ascii_video.py <link veya video dosyasi>

Menulerde: Yukari/Asagi oklar + Enter, geri donmek icin Esc.
Izlerken:  Bosluk duraklat, Sol/Sag 10 sn sar, Yukari/Asagi ses, G goruntu modu, Q cikis.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time

# ---------------------------------------------------------------- kurulum


def bagimliliklari_kontrol():
    """Eksik paketleri ilk acilista kendisi kurar."""
    gerekli = [("cv2", "opencv-python"), ("numpy", "numpy"), ("yt_dlp", "yt-dlp"),
               ("imageio_ffmpeg", "imageio-ffmpeg"), ("sounddevice", "sounddevice")]
    eksik = []
    for modul, paket in gerekli:
        try:
            __import__(modul)
        except ImportError:
            eksik.append(paket)
    if eksik:
        print("Ilk kurulum: gerekli paketler indiriliyor (" + ", ".join(eksik) + ")...")
        subprocess.call([sys.executable, "-m", "pip", "install", "--quiet",
                         "--disable-pip-version-check", *eksik])


bagimliliklari_kontrol()

import cv2  # noqa: E402
import numpy as np  # noqa: E402

try:
    import sounddevice as sd
except Exception:  # ses karti yoksa vb.
    sd = None

CACHE = os.path.join(os.path.expanduser("~"), ".ascii_video_cache")
AYAR_DOSYASI = os.path.join(CACHE, "ayarlar.json")
LISTE_DOSYASI = os.path.join(CACHE, "videolar.json")
CHAR_ORANI = 0.5  # terminal karakter genisligi / yuksekligi

# ---------------------------------------------------------------- ayarlar

MODLAR = [
    ("gercekci", "Gerçekçi", "videonun gerçek renkleri, en doğal görüntü"),
    ("braille", "Braille", "çok ince noktalar, en fazla detay"),
    ("detayli", "ASCII detaylı", "70 farklı karakter"),
    ("klasik", "ASCII klasik", " .:-=+*#%@"),
    ("bloklar", "Bloklar", " ░▒▓█"),
    ("noktalar", "Noktalar", " .oO@"),
    ("ikili", "İkili", " 01"),
    ("matrix", "Matrix", "yeşil kod yağmuru"),
    ("kenar", "Kenar", "sadece çizgiler, karakalem gibi"),
    ("orijinal", "Orijinal", "gerçek video, yazılar okunur (sadece pencerede)"),
]
MOD_ADI = {k: ad for k, ad, _ in MODLAR}
KARAKTERLER = {
    "detayli": " .'`^\",:;Il!i><~+_-?][}{1)(|\\/tfjrxnuvczXYUJCLQ0OZmwqpdbkhao*#MW&8%B@$",
    "klasik": " .:-=+*#%@",
    "bloklar": " ░▒▓█",
    "noktalar": " .oO@",
    "ikili": " 01",
    "matrix": "0123456789ZXKHMNPRSTVWY:.=*+-<>|",
    "kenar": " .|-/\\",
}
GENISLIKLER = [0, 80, 120, 160, 200, 240, 300]
KONTRASTLAR = [0.8, 1.0, 1.2, 1.4, 1.6, 1.8, 2.0]
VARSAYILAN = {"mod": "gercekci", "renkli": True, "iyilestir": True, "genislik": 0,
              "kontrast": 1.0, "ters": False, "sessiz": False, "ses_seviyesi": 1.0,
              "gui_sutun": 160, "kalite": 0, "altyazi": True, "otomatik": True,
              "yasal_onay": False}
# kalite 0 = otomatik (sistem analizine gore)


class Ayarlar:
    def __init__(self):
        self.__dict__.update(VARSAYILAN)
        try:
            with open(AYAR_DOSYASI, encoding="utf-8") as f:
                kayit = json.load(f)
            if "karakter" in kayit and "mod" not in kayit:  # eski surumden gelen ayar
                kayit["mod"] = kayit["karakter"]
            for k in VARSAYILAN:
                if k in kayit:
                    setattr(self, k, kayit[k])
        except Exception:
            pass
        if self.mod not in MOD_ADI:
            self.mod = "gercekci"

    def kaydet(self):
        try:
            os.makedirs(CACHE, exist_ok=True)
            with open(AYAR_DOSYASI, "w", encoding="utf-8") as f:
                json.dump({k: getattr(self, k) for k in VARSAYILAN}, f)
        except Exception:
            pass


# ---------------------------------------------------------------- klavye

if os.name == "nt":
    import msvcrt

    _OK = {"H": "YUKARI", "P": "ASAGI", "K": "SOL", "M": "SAG", "S": "SIL", "G": "HOME", "O": "END"}

    def tus_oku(bekle=False):
        if not bekle and not msvcrt.kbhit():
            return None
        ch = msvcrt.getwch()
        if ch in ("\x00", "\xe0"):
            return _OK.get(msvcrt.getwch())
        if ch == "\x03":
            raise KeyboardInterrupt
        return {"\r": "ENTER", "\x1b": "ESC", "\x08": "GERI"}.get(ch, ch)

    def tus_temizle():
        while msvcrt.kbhit():
            msvcrt.getwch()
else:
    import select
    import termios
    import tty

    def tus_oku(bekle=False):
        fd = sys.stdin.fileno()
        eski = termios.tcgetattr(fd)
        try:
            tty.setcbreak(fd)
            if not bekle and not select.select([sys.stdin], [], [], 0)[0]:
                return None
            ch = sys.stdin.read(1)
            if ch == "\x1b":
                if select.select([sys.stdin], [], [], 0.03)[0]:
                    seq = sys.stdin.read(2)
                    return {"[A": "YUKARI", "[B": "ASAGI", "[D": "SOL", "[C": "SAG"}.get(seq, "ESC")
                return "ESC"
            return {"\n": "ENTER", "\r": "ENTER", "\x7f": "GERI"}.get(ch, ch)
        finally:
            termios.tcsetattr(fd, termios.TCSADRAIN, eski)

    def tus_temizle():
        pass

# ---------------------------------------------------------------- ekran yardimcilari

KALIN, SOLUK, TERS, SIFIR = "\x1b[1m", "\x1b[2m", "\x1b[7m", "\x1b[0m"
YESIL, KIRMIZI, SARI, MAVI = "\x1b[32m", "\x1b[31m", "\x1b[33m", "\x1b[36m"


def pencere_basligi(metin):
    temiz = "".join(c for c in metin if c.isprintable())
    sys.stdout.write(f"\x1b]0;{temiz}\x07")


def temizle():
    sys.stdout.write("\x1b[0m\x1b[2J\x1b[3J\x1b[H\x1b[?25h")
    sys.stdout.flush()


def kisalt(s, n):
    s = str(s)
    return s if len(s) <= n else s[: max(1, n - 1)] + "…"


def sure_yaz(s):
    s = int(s or 0)
    if s >= 3600:
        return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}"
    return f"{s // 60}:{s % 60:02d}"


def baslik_ciz(metin):
    w = min(70, shutil.get_terminal_size((80, 25)).columns - 2)
    print(f"{KALIN}{MAVI}{'━' * w}{SIFIR}")
    print(f"{KALIN}  {metin}{SIFIR}")
    print(f"{KALIN}{MAVI}{'━' * w}{SIFIR}\n")


def yazi_sor(soru):
    """Ekranin altinda metin ister. Bos birakilirsa None."""
    tus_temizle()
    sys.stdout.write("\x1b[?25h")
    try:
        cevap = input(f"\n{KALIN}{soru}{SIFIR}\n> ").strip("﻿ \t\"'")
    except (EOFError, KeyboardInterrupt):
        return None
    return cevap or None


def onay_sor(soru):
    print(f"\n{SARI}{soru}  (E: evet / H: hayır){SIFIR}")
    while True:
        k = tus_oku(bekle=True)
        if k in ("e", "E", "ENTER", "y", "Y"):
            return True
        if k in ("h", "H", "n", "N", "ESC"):
            return False


def bekle_mesaj(mesaj):
    print(f"\n{mesaj}\n{SOLUK}Devam etmek için bir tuşa bas...{SIFIR}")
    tus_temizle()
    tus_oku(bekle=True)


def liste_sec(baslik, maddeler, ipucu="", secili=0, ekstra=None):
    """Ok tuslariyla secim. maddeler: [(satir1, satir2 veya ''), ...]
    Doner: secilen index, ('SIL', index) gibi ekstra eylem, ya da None (geri)."""
    if not maddeler:
        return None
    ekstra = ekstra or {}
    ust = 0
    while True:
        temizle()
        baslik_ciz(baslik)
        tc, tl = shutil.get_terminal_size((80, 25))
        satir_basi = 2 if any(m[1] for m in maddeler) else 1
        sigan = max(3, (tl - 8) // satir_basi)
        if secili < ust:
            ust = secili
        elif secili >= ust + sigan:
            ust = secili - sigan + 1
        if ust > 0:
            print(f"   {SOLUK}▲ yukarıda {ust} tane daha{SIFIR}")
        for i in range(ust, min(len(maddeler), ust + sigan)):
            s1, s2 = maddeler[i]
            no = f"{i + 1:>2}" if len(maddeler) > 9 else f"{i + 1}"
            if i == secili:
                vurgulu = kisalt(s1, tc - 10).replace(SIFIR, SIFIR + TERS + KALIN)
                print(f" {KALIN}{YESIL}▶{SIFIR} {TERS}{KALIN} {no}) {vurgulu} {SIFIR}")
            else:
                print(f"    {no}) {kisalt(s1, tc - 10)}")
            if s2:
                print(f"       {SOLUK}{kisalt(s2, tc - 10)}{SIFIR}")
        kalan = len(maddeler) - (ust + sigan)
        if kalan > 0:
            print(f"   {SOLUK}▼ aşağıda {kalan} tane daha{SIFIR}")
        print(f"\n{SOLUK}↑↓ seç   Enter tamam   Esc geri{('   ' + ipucu) if ipucu else ''}{SIFIR}")
        k = tus_oku(bekle=True)
        if k == "YUKARI":
            secili = (secili - 1) % len(maddeler)
        elif k == "ASAGI":
            secili = (secili + 1) % len(maddeler)
        elif k == "HOME":
            secili = 0
        elif k == "END":
            secili = len(maddeler) - 1
        elif k == "ENTER":
            return secili
        elif k in ("ESC", "GERI", "q", "Q"):
            return None
        elif k in ekstra:
            return (ekstra[k], secili)
        elif isinstance(k, str) and k.isdigit() and len(maddeler) <= 9:
            n = int(k)
            if 1 <= n <= len(maddeler):
                return n - 1


# ---------------------------------------------------------------- youtube


def ffmpeg_yolu():
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return shutil.which("ffmpeg")


def link_mi(s):
    return s.startswith(("http://", "https://", "www.", "youtube.com", "youtu.be", "m.youtube.com"))


def _ilerleme(d):
    if d["status"] == "downloading":
        toplam = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
        inen = d.get("downloaded_bytes") or 0
        if toplam:
            oran = min(1.0, inen / toplam)
            dolu = int(oran * 30)
            hiz = d.get("speed") or 0
            hiz_s = f"  {hiz / 1024 / 1024:.1f} MB/sn" if hiz else ""
            sys.stdout.write(f"\r  [{YESIL}{'█' * dolu}{SOLUK}{'░' * (30 - dolu)}{SIFIR}] %{oran * 100:4.0f}  "
                             f"{inen / 1024 / 1024:.1f}/{toplam / 1024 / 1024:.1f} MB{hiz_s}   ")
        else:
            sys.stdout.write(f"\r  {inen / 1024 / 1024:.1f} MB indirildi...   ")
        sys.stdout.flush()


def youtube_indir(url, ilerleme=None, kalite=480):
    """ilerleme verilirse (pencereli arayuz) ekrana yazmak yerine onu cagirir."""
    import yt_dlp

    if not url.startswith("http"):
        url = "https://" + url
    os.makedirs(CACHE, exist_ok=True)
    if not ilerleme:
        print(f"\n{KALIN}Video hazırlanıyor...{SIFIR}")
    opts = {
        # tek dosya (goruntu+ses) 480p'ye kadar: terminal icin yeterli, zayif internette hizli
        "format": (f"bv*[height<={kalite}][vcodec^=avc1]+ba[ext=m4a]/b[height<={kalite}][ext=mp4]"
                   f"/bv*[height<={kalite}]+ba/b[height<={kalite}]/best"),
        "outtmpl": os.path.join(CACHE, "%(id)s.%(ext)s"),
        "merge_output_format": "mp4",
        "ffmpeg_location": ffmpeg_yolu(),
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "noplaylist": True,
        "progress_hooks": [ilerleme or _ilerleme],
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
        yol = ydl.prepare_filename(info)
        if not os.path.exists(yol):
            yol = os.path.splitext(yol)[0] + ".mp4"
    if not ilerleme:
        print()
    liste_kaydet(yol, info)
    return yol, info.get("title") or ""


def youtube_ara(sorgu, adet=15):
    import yt_dlp

    opts = {"quiet": True, "no_warnings": True, "extract_flat": True, "skip_download": True}
    with yt_dlp.YoutubeDL(opts) as ydl:
        sonuc = ydl.extract_info(f"ytsearch{adet}:{sorgu}", download=False)
    videolar = []
    for e in sonuc.get("entries") or []:
        if not e or not e.get("id"):
            continue
        videolar.append({
            "id": e["id"],
            "url": e.get("url") or f"https://www.youtube.com/watch?v={e['id']}",
            "baslik": e.get("title") or "(başlıksız)",
            "kanal": e.get("channel") or e.get("uploader") or "",
            "sure": e.get("duration") or 0,
            "izlenme": e.get("view_count") or 0,
        })
    return videolar


def liste_oku():
    try:
        with open(LISTE_DOSYASI, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def liste_yaz(liste):
    try:
        with open(LISTE_DOSYASI, "w", encoding="utf-8") as f:
            json.dump(liste, f, ensure_ascii=False, indent=1)
    except Exception:
        pass


def liste_kaydet(yol, info):
    liste = liste_oku()
    liste[os.path.basename(yol)] = {
        "baslik": info.get("title") or os.path.basename(yol),
        "kanal": info.get("uploader") or info.get("channel") or "",
        "sure": info.get("duration") or 0,
        "tarih": time.strftime("%Y-%m-%d %H:%M"),
    }
    liste_yaz(liste)


def indirilenler():
    if not os.path.isdir(CACHE):
        return []
    liste = liste_oku()
    dosyalar = [f for f in os.listdir(CACHE) if f.lower().endswith((".mp4", ".webm", ".mkv"))]
    dosyalar.sort(key=lambda f: os.path.getmtime(os.path.join(CACHE, f)), reverse=True)
    out = []
    for f in dosyalar:
        b = liste.get(f, {})
        yol = os.path.join(CACHE, f)
        out.append({"yol": yol, "baslik": b.get("baslik", f), "kanal": b.get("kanal", ""),
                    "sure": b.get("sure", 0), "boyut": os.path.getsize(yol)})
    return out


def wav_yolu(video):
    h = hashlib.md5(os.path.abspath(video).encode()).hexdigest()[:12]
    return os.path.join(CACHE, h + ".wav")


def video_sil(yol):
    for f in (yol, wav_yolu(yol)):
        try:
            os.remove(f)
        except OSError:
            pass
    liste = liste_oku()
    if liste.pop(os.path.basename(yol), None) is not None:
        liste_yaz(liste)


# ---------------------------------------------------------------- ses


def ses_cikar(video):
    ff = ffmpeg_yolu()
    if not ff:
        return None
    os.makedirs(CACHE, exist_ok=True)
    wav = wav_yolu(video)
    if not os.path.exists(wav):
        print(f"{SOLUK}Ses hazırlanıyor...{SIFIR}")
        gecici = wav + ".tmp.wav"
        r = subprocess.run([ff, "-y", "-loglevel", "error", "-i", video, "-vn", "-ac", "2",
                            "-ar", "44100", "-c:a", "pcm_s16le", gecici],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if r.returncode != 0 or not os.path.exists(gecici):
            return None
        os.replace(gecici, wav)
    return wav


def wav_ac(yol):
    """WAV dosyasini bellege yuklemeden (memmap) acar."""
    with open(yol, "rb") as f:
        if f.read(12)[:4] != b"RIFF":
            raise ValueError("WAV degil")
        kanal = sr = None
        while True:
            h = f.read(8)
            if len(h) < 8:
                raise ValueError("data yok")
            cid, boy = h[:4], int.from_bytes(h[4:], "little")
            if cid == b"fmt ":
                d = f.read(boy)
                kanal = int.from_bytes(d[2:4], "little")
                sr = int.from_bytes(d[4:8], "little")
                if boy % 2:
                    f.read(1)
            elif cid == b"data":
                ofset = f.tell()
                break
            else:
                f.seek(boy + boy % 2, 1)
    veri = np.memmap(yol, dtype=np.int16, mode="r", offset=ofset)
    n = len(veri) // kanal
    return veri[: n * kanal].reshape(n, kanal), sr, kanal


class Ses:
    """Duraklatilabilen, sarilabilen ses. Sesin calma konumu videonun saatidir."""

    def __init__(self, wav, seviye=1.0):
        self.veri, self.sr, kanal = wav_ac(wav)
        self.n = len(self.veri)
        self.pos = 0
        self.calis = False
        self.seviye = seviye
        self.akis = sd.OutputStream(samplerate=self.sr, channels=kanal, dtype="float32",
                                    callback=self._cb, blocksize=1024)
        self.akis.start()

    def _cb(self, out, frames, _t, _s):
        if not self.calis or self.pos >= self.n:
            out.fill(0)
            return
        p = self.pos
        parca = self.veri[p: p + frames]
        k = len(parca)
        out[:k] = parca * (self.seviye / 32768.0)
        out[k:] = 0
        self.pos = p + k

    def zaman(self):
        return self.pos / self.sr

    def bitti(self):
        return self.pos >= self.n

    def git(self, t):
        self.pos = int(min(max(0.0, t), self.n / self.sr) * self.sr)

    def kapat(self):
        self.calis = False
        try:
            self.akis.stop()
            self.akis.close()
        except Exception:
            pass


class Saat:
    """Ses varsa sesin konumunu, yoksa gercek zamani kullanir."""

    def __init__(self, ses):
        self.ses = ses
        self.durdu = True
        self.t_dur = 0.0
        self.bas = 0.0

    def zaman(self):
        if self.durdu:
            return self.t_dur
        if self.ses and not self.ses.bitti():
            return self.ses.zaman()
        return time.perf_counter() - self.bas

    def oynat(self):
        if not self.durdu:
            return
        self.bas = time.perf_counter() - self.t_dur
        self.durdu = False
        if self.ses:
            self.ses.git(self.t_dur)
            self.ses.calis = True

    def duraklat(self):
        if self.durdu:
            return
        self.t_dur = self.zaman()
        self.durdu = True
        if self.ses:
            self.ses.calis = False

    def git(self, t):
        t = max(0.0, t)
        if self.durdu:
            self.t_dur = t
        else:
            self.bas = time.perf_counter() - t
        if self.ses:
            self.ses.git(t)


# ---------------------------------------------------------------- goruntu

CLAHE = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(4, 4))
BRAILLE = np.array([chr(0x2800 + i) for i in range(256)])
BRAILLE_BIT = np.array([[0x01, 0x08], [0x02, 0x10], [0x04, 0x20], [0x40, 0x80]], dtype=np.int32)
BAYER = (np.array([[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]],
                  dtype=np.float32) + 0.5) / 16
YARIM = "▀"


def keskinlestir(img, guc=0.5):
    bulanik = cv2.GaussianBlur(img, (0, 0), 1.0)
    return cv2.addWeighted(img, 1 + guc, bulanik, -guc, 0)


def iyilestir_renkli(img):
    """Karanlik/soluk sahneleri dengeler, kenarlari belirginlestirir."""
    lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB)
    lab[:, :, 0] = CLAHE.apply(lab[:, :, 0])
    return keskinlestir(cv2.cvtColor(lab, cv2.COLOR_LAB2BGR), 0.4)


def kontrast(img, k):
    if abs(k - 1.0) < 1e-3:
        return img
    return cv2.addWeighted(img, k, img, 0, 128 * (1 - k))  # uint8'e doyurarak keser


def renk_satirlari(rgb_ust, rgb_alt, harfler):
    """Her hucreye on plan (ve istenirse arka plan) rengi verir; ayni renk tekrar yazilmaz."""
    U = rgb_ust.tolist()
    A = rgb_alt.tolist() if rgb_alt is not None else None
    H = harfler.tolist() if harfler is not None else None
    satirlar = []
    for y in range(len(U)):
        su, parca, onf, onb = U[y], [], None, None
        sa = A[y] if A else None
        sh = H[y] if H else None
        for x in range(len(su)):
            f = su[x]
            if f != onf:
                parca.append("\x1b[38;2;%d;%d;%dm" % (f[0], f[1], f[2]))
                onf = f
            if sa is not None:
                b = sa[x]
                if b != onb:
                    parca.append("\x1b[48;2;%d;%d;%dm" % (b[0], b[1], b[2]))
                    onb = b
                parca.append(YARIM)
            else:
                parca.append(sh[x])
        satirlar.append("".join(parca) + SIFIR)
    return "\n".join(satirlar)


def braille_kod(g, rows, cols):
    """g: (rows*4, cols*2) 0-1 parlaklik. Bayer titrestirme ile her 2x4 blogu 0-255 koda cevirir."""
    esik = np.tile(BAYER, (rows, (cols * 2 + 3) // 4))[:, : cols * 2]
    acik = (g > esik).reshape(rows, 4, cols, 2)
    return (acik * BRAILLE_BIT[None, :, None, :]).sum(axis=(1, 3))


def kenar_idx(gri, cols, rows):
    """Her hucredeki kenarin yonune gore KARAKTERLER['kenar'] indeksi: bos . | - / \\"""
    g = cv2.resize(gri, (cols * 4, rows * 8), interpolation=cv2.INTER_AREA).astype(np.float32)
    gx = cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=3)

    def blok(x):
        return x.reshape(rows, 8, cols, 4).sum(axis=(1, 3))
    gxx, gyy, gxy = blok(gx * gx), blok(gy * gy), blok(gx * gy)
    guc = np.sqrt((gxx + gyy) / 32)  # hucredeki ortalama kenar gucu
    aci = np.degrees(0.5 * np.arctan2(2 * gxy, gxx - gyy))  # gradyan yonu, -90..90 (y asagi)
    idx = np.where(np.abs(aci) < 22.5, 2, np.where(np.abs(aci) > 67.5, 3, np.where(aci > 0, 4, 5)))
    # duz alanlar (gokyuzu, duvar) cizgiyle dolmasin: hem mutlak hem goreli esik
    esik = max(60.0, float(np.percentile(guc, 80)))
    parlak = blok(g) / 32 / 255
    zemin = np.where(parlak > 0.55, 1, 0)
    return np.where(guc > esik, idx, zemin).astype(np.int32)


_MATRIX_FAZ = np.random.default_rng(7).random(2000)
_MATRIX_HIZ = 0.35 + np.random.default_rng(11).random(2000) * 0.7


def matrix_veri(gri_kucuk, t):
    """gri_kucuk: (rows, cols) 0-1. Dondurur: karakter indeksi, parlaklik (0-1), bas (yagmur ucu)."""
    rows, cols = gri_kucuk.shape
    n = len(KARAKTERLER["matrix"])
    y = (np.arange(rows) / max(1, rows))[:, None]
    faz = _MATRIX_FAZ[:cols][None, :]
    hiz = _MATRIX_HIZ[:cols][None, :]
    konum = (y - t * hiz * 0.45 + faz) % 1.0  # 0 = yagmur damlasinin ucu
    iz = (1.0 - konum) ** 4
    parlak = np.clip(gri_kucuk * (0.55 + 0.45 * iz) + iz * 0.10, 0, 1)
    xs = np.arange(cols)[None, :]
    ys = np.arange(rows)[:, None]
    idx = ((xs * 7 + ys * 13 + np.floor(t * 5 + faz * 40)).astype(np.int64) * 2654435761 >> 7) % n
    return idx.astype(np.int32), parlak, konum > 0.985


def kare_ciz(frame, cols, rows, a, t=0.0):
    if a.mod == "matrix":
        kucuk = cv2.resize(frame, (cols, rows), interpolation=cv2.INTER_AREA)
        g = cv2.cvtColor(kucuk, cv2.COLOR_BGR2GRAY)
        if a.iyilestir:
            g = CLAHE.apply(g)
        idx, parlak, bas = matrix_veri(kontrast(g, a.kontrast).astype(np.float32) / 255.0, t)
        harfler = np.array(list(KARAKTERLER["matrix"]))[idx]
        yesil = np.stack([parlak * 40, parlak * 255, parlak * 90], axis=-1)
        yesil[bas] = (200, 255, 210)
        rgb = (yesil // 16 * 16 + 8).astype(np.int32)
        return renk_satirlari(rgb, None, harfler)
    if a.mod == "kenar":
        kucuk = cv2.resize(frame, (cols, rows), interpolation=cv2.INTER_AREA)
        g = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        if a.iyilestir:
            g = CLAHE.apply(g)
        harfler = np.array(list(KARAKTERLER["kenar"]))[kenar_idx(g, cols, rows)]
        if not a.renkli:
            return "\n".join("".join(s) for s in harfler)
        rgb = np.minimum(255, (kucuk[:, :, ::-1] // 16 * 16 + 8).astype(np.int32) * 14 // 10 + 30)
        return renk_satirlari(rgb, None, harfler)
    if a.mod in ("gercekci", "orijinal"):  # terminal gercek goruntu gosteremez
        # her hucre = ust ve alt piksel; "▀" on plani ustu, arka plani altı boyar
        img = cv2.resize(frame, (cols, rows * 2), interpolation=cv2.INTER_AREA)
        if a.iyilestir:
            img = iyilestir_renkli(img)
        img = kontrast(img, a.kontrast)
        if a.ters:
            img = 255 - img
        rgb = (img[:, :, ::-1] // 8 * 8 + 4).astype(np.int32)
        return renk_satirlari(rgb[0::2], rgb[1::2], None)

    kucuk = cv2.resize(frame, (cols, rows), interpolation=cv2.INTER_AREA)
    if a.iyilestir:
        kucuk = iyilestir_renkli(kucuk)
    if a.mod == "braille":
        g = cv2.resize(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), (cols * 2, rows * 4),
                       interpolation=cv2.INTER_AREA)
        if a.iyilestir:
            g = keskinlestir(CLAHE.apply(g), 0.6)
        g = kontrast(g, a.kontrast).astype(np.float32) / 255.0
        if a.ters:
            g = 1 - g
        harfler = BRAILLE[braille_kod(g, rows, cols)]
    else:
        chars = np.array(list(KARAKTERLER[a.mod]))
        g = kontrast(cv2.cvtColor(kucuk, cv2.COLOR_BGR2GRAY), a.kontrast).astype(np.float32) / 255.0
        if a.ters:
            g = 1 - g
        harfler = chars[(g * (len(chars) - 1)).round().astype(np.int32)]
    if not a.renkli:
        return "\n".join("".join(s) for s in harfler)
    rgb = (kucuk[:, :, ::-1] // 16 * 16 + 8).astype(np.int32)
    if a.mod == "braille":  # noktalar ince; renkleri biraz parlat
        rgb = np.minimum(255, rgb * 1.3 + 20).astype(np.int32)
    return renk_satirlari(rgb, None, harfler)


def boyut_hesapla(vw, vh, istenen):
    tc, tl = shutil.get_terminal_size((120, 40))
    max_c, max_r = tc - 1, tl - 2
    cols = min(istenen or max_c, max_c)
    rows = int(cols * vh / vw * CHAR_ORANI)
    if rows > max_r:
        rows = max_r
        cols = int(rows * vw / vh / CHAR_ORANI)
    return max(cols, 10), max(rows, 4)


# ---------------------------------------------------------------- oynatici


def durum_cubugu(t, sure, durdu, a, ses_var, mesaj, gen):
    simge = f"{SARI}❚❚{SIFIR}" if durdu else f"{YESIL}▶{SIFIR}"
    zaman = f"{sure_yaz(t)} / {sure_yaz(sure)}" if sure else sure_yaz(t)
    ses = "Ses kapalı" if not ses_var else f"Ses %{int(a.ses_seviyesi * 100)}"
    yardim = "Boşluk duraklat  ←→ sar  ↑↓ ses  G mod  Q çık"
    sol = f" {simge} {zaman}  "
    sag = f"  {ses}  {MOD_ADI[a.mod]}"
    if mesaj:
        sag += f"  {SARI}{mesaj}{SIFIR}"
    # ilerleme cubugu kalan genislige gore
    gorunur = len(zaman) + 5 + len(sag) - (len(SARI) + len(SIFIR) if mesaj else 0)
    bar_g = max(0, min(40, gen - gorunur - len(yardim) - 6))
    if bar_g < 10:
        yardim = "Boşluk ←→ ↑↓ G Q" if gen - gorunur > 30 else ""
        bar_g = max(0, min(30, gen - gorunur - len(yardim) - 6))
    bar = ""
    if sure and bar_g >= 5:
        dolu = int(min(1, t / sure) * bar_g)
        bar = f"{YESIL}{'━' * dolu}{SOLUK}{'─' * (bar_g - dolu)}{SIFIR}"
    return f"{sol}{bar}{sag}   {SOLUK}{yardim}{SIFIR}\x1b[K"


def oynat(video, a, baslik=""):
    cap = cv2.VideoCapture(video)
    if not cap.isOpened():
        bekle_mesaj(f"{KIRMIZI}Video açılamadı.{SIFIR}")
        return
    fps = cap.get(cv2.CAP_PROP_FPS) or 30
    toplam = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    sure = toplam / fps if toplam else 0
    vw = cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 16
    vh = cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 9

    ses = None
    if not a.sessiz and sd is not None:
        wav = ses_cikar(video)
        try:
            ses = Ses(wav, a.ses_seviyesi) if wav else None
        except Exception:
            ses = None
    saat = Saat(ses)

    out = sys.stdout
    pencere_basligi("ASCII Video - " + kisalt(baslik, 60) if baslik else "ASCII Video")
    out.write("\x1b[?25l\x1b[2J")
    tus_temizle()
    son_boyut = None
    son_idx, kare = -1, None
    ciz = True
    mesaj, mesaj_bit = "", 0.0
    saat.oynat()

    def mesaj_ver(m):
        nonlocal mesaj, mesaj_bit, ciz
        mesaj, mesaj_bit, ciz = m, time.perf_counter() + 2.0, True

    try:
        while True:
            # --- tuslar
            k = tus_oku()
            while k:
                if k == " ":
                    if saat.durdu:
                        saat.oynat()
                    else:
                        saat.duraklat()
                    ciz = True
                elif k in ("SOL", "SAG"):
                    hedef_t = saat.zaman() + (10 if k == "SAG" else -10)
                    if sure:
                        hedef_t = min(hedef_t, sure - 0.5)
                    hedef_t = max(0.0, hedef_t)
                    saat.git(hedef_t)
                    cap.set(cv2.CAP_PROP_POS_MSEC, hedef_t * 1000)
                    son_idx = int(round(cap.get(cv2.CAP_PROP_POS_FRAMES))) - 1
                    ok, yeni = cap.read()
                    if ok:
                        kare, son_idx = yeni, son_idx + 1
                    mesaj_ver("10 sn ileri" if k == "SAG" else "10 sn geri")
                elif k in ("YUKARI", "ASAGI"):
                    a.ses_seviyesi = round(min(1.5, max(0.0, a.ses_seviyesi + (0.1 if k == "YUKARI" else -0.1))), 1)
                    if ses:
                        ses.seviye = a.ses_seviyesi
                    ciz = True
                elif k in ("m", "M"):
                    if ses:
                        ses.seviye = 0 if ses.seviye else (a.ses_seviyesi or 1.0)
                        mesaj_ver("Ses kapatıldı" if not ses.seviye else "Ses açıldı")
                elif k in ("g", "G"):
                    anahtarlar = [m[0] for m in MODLAR]
                    a.mod = anahtarlar[(anahtarlar.index(a.mod) + 1) % len(anahtarlar)]
                    out.write("\x1b[2J")
                    mesaj_ver(MOD_ADI[a.mod])
                elif k in ("r", "R"):
                    a.renkli = not a.renkli
                    mesaj_ver("Renkli" if a.renkli else "Siyah-beyaz")
                elif k in ("i", "I"):
                    a.iyilestir = not a.iyilestir
                    mesaj_ver("İyileştirme açık" if a.iyilestir else "İyileştirme kapalı")
                elif k in ("q", "Q", "ESC"):
                    return
                k = tus_oku()

            if mesaj and time.perf_counter() > mesaj_bit:
                mesaj, ciz = "", True

            # --- dogru kareyi bul
            t = saat.zaman()
            if not saat.durdu:
                if sure and t >= sure:
                    return
                hedef = int(t * fps)
                if hedef > son_idx:
                    if hedef - son_idx > fps * 3:  # cok geride: dogrudan atla
                        cap.set(cv2.CAP_PROP_POS_FRAMES, hedef)
                        son_idx = hedef - 1
                    while son_idx < hedef - 1:
                        if not cap.grab():
                            return
                        son_idx += 1
                    ok, yeni = cap.read()
                    if not ok:
                        if not sure or t >= sure - 1:
                            return
                    else:
                        kare, son_idx, ciz = yeni, son_idx + 1, True

            # --- ciz
            boyut = shutil.get_terminal_size()
            if boyut != son_boyut:
                son_boyut, ciz = boyut, True
                out.write("\x1b[2J")
            if ciz and kare is not None:
                cols, rows = boyut_hesapla(vw, vh, a.genislik)
                metin = kare_ciz(kare, cols, rows, a, t)
                cubuk = durum_cubugu(t, sure, saat.durdu, a, ses is not None, mesaj, boyut.columns)
                out.write("\x1b[H" + metin + "\x1b[0m\n" + cubuk)
                out.flush()
                ciz = False
            else:
                time.sleep(0.004)
    except KeyboardInterrupt:
        pass
    finally:
        if ses:
            ses.kapat()
        cap.release()
        a.kaydet()
        out.write("\x1b[0m\x1b[?25h\x1b[2J\x1b[H")
        out.flush()
        pencere_basligi("ASCII Video")


def izle(kaynak, a):
    baslik = ""
    try:
        if link_mi(kaynak):
            video, baslik = youtube_indir(kaynak)
        else:
            video = kaynak
    except KeyboardInterrupt:
        return
    except Exception as e:
        bekle_mesaj(f"\n{KIRMIZI}Video indirilemedi.{SIFIR}\n{SOLUK}{kisalt(e, 300)}{SIFIR}\n\n"
                    "İnternet bağlantını kontrol et. Sorun sürerse Ayarlar → "
                    "'YouTube bileşenini güncelle' seçeneğini dene.")
        return
    if not os.path.exists(video):
        bekle_mesaj(f"{KIRMIZI}Dosya bulunamadı: {video}{SIFIR}")
        return
    oynat(video, a, baslik)


# ---------------------------------------------------------------- ekranlar


def arama_ekrani(a):
    temizle()
    baslik_ciz("Video ara")
    sorgu = yazi_sor("Ne izlemek istiyorsun? Yaz ve Enter'a bas (geri dönmek için boş bırak):")
    if not sorgu:
        return
    if link_mi(sorgu):  # yanlislikla link yapistirildiysa dogrudan izle
        izle(sorgu, a)
        return
    print(f"\n{SOLUK}Aranıyor...{SIFIR}")
    try:
        sonuclar = youtube_ara(sorgu)
    except Exception as e:
        bekle_mesaj(f"{KIRMIZI}Arama yapılamadı.{SIFIR} İnternet bağlantını kontrol et.\n{SOLUK}{kisalt(e, 200)}{SIFIR}")
        return
    if not sonuclar:
        bekle_mesaj("Sonuç bulunamadı. Başka kelimelerle dene.")
        return
    secili = 0
    while True:
        maddeler = []
        for v in sonuclar:
            alt = [v["kanal"], sure_yaz(v["sure"]) if v["sure"] else "canlı/bilinmiyor"]
            if v["izlenme"]:
                alt.append(f"{v['izlenme']:,} izlenme".replace(",", "."))
            maddeler.append((v["baslik"], "  ·  ".join(x for x in alt if x)))
        s = liste_sec(f"Arama: {sorgu}", maddeler, secili=secili)
        if s is None:
            return
        secili = s
        v = sonuclar[s]
        if v["sure"] and v["sure"] > 30 * 60:
            temizle()
            if not onay_sor(f"Bu video {sure_yaz(v['sure'])} uzunluğunda; indirmesi biraz sürebilir. İzlensin mi?"):
                continue
        izle(v["url"], a)


def link_ekrani(a):
    temizle()
    baslik_ciz("Link ile izle")
    print("YouTube'da bir videonun linkini kopyala ve buraya yapıştır.")
    print(f"{SOLUK}Yapıştırmak için: farenin sağ tuşu ya da Ctrl+V{SIFIR}")
    print(f"{SOLUK}Bilgisayarındaki bir video dosyasının yolunu da yazabilirsin.{SIFIR}")
    kaynak = yazi_sor("Link (geri dönmek için boş bırak):")
    if kaynak:
        izle(kaynak, a)


def indirilenler_ekrani(a):
    secili = 0
    while True:
        videolar = indirilenler()
        if not videolar:
            temizle()
            bekle_mesaj("Henüz indirilmiş video yok. 'Video ara' ile bir video izlediğinde burada görünür.")
            return
        toplam = sum(v["boyut"] for v in videolar) / 1024 / 1024
        maddeler = []
        for v in videolar:
            alt = [v["kanal"], sure_yaz(v["sure"]) if v["sure"] else "", f"{v['boyut'] / 1024 / 1024:.1f} MB"]
            maddeler.append((v["baslik"], "  ·  ".join(x for x in alt if x)))
        secili = min(secili, len(videolar) - 1)
        s = liste_sec(f"İndirdiğim videolar  ({len(videolar)} video, {toplam:.0f} MB, internetsiz izlenir)",
                      maddeler, ipucu="Del sil", secili=secili, ekstra={"SIL": "SIL", "d": "SIL", "D": "SIL"})
        if s is None:
            return
        if isinstance(s, tuple):
            secili = s[1]
            v = videolar[secili]
            temizle()
            if onay_sor(f"'{kisalt(v['baslik'], 60)}' silinsin mi?"):
                video_sil(v["yol"])
            continue
        secili = s
        oynat(videolar[s]["yol"], a, videolar[s]["baslik"])


def ayarlar_ekrani(a):
    secili = 0
    mod_anahtar = [m[0] for m in MODLAR]
    while True:
        ak = lambda b: f"{YESIL}Açık{SIFIR}" if b else f"{KIRMIZI}Kapalı{SIFIR}"
        mod_aciklama = next(m[2] for m in MODLAR if m[0] == a.mod)
        maddeler = [
            (f"Görüntü modu      ◀ {KALIN}{MOD_ADI[a.mod]}{SIFIR} ▶", mod_aciklama),
            (f"Görüntü iyileştir   {ak(a.iyilestir)}", "karanlık sahneleri aydınlatır, kenarları keskinleştirir"),
            (f"Renkli              {ak(a.renkli)}", "Gerçekçi mod her zaman renklidir"),
            (f"Genişlik          ◀ {a.genislik or 'otomatik (pencere kadar)'} ▶", "sütun sayısı; otomatik en nettir"),
            (f"Kontrast          ◀ {a.kontrast} ▶", ""),
            (f"Ters çevir          {ak(a.ters)}", "aydınlık ve karanlığı değiştirir"),
            (f"Ses                 {ak(not a.sessiz)}", f"seviye %{int(a.ses_seviyesi * 100)}"),
            ("YouTube bileşenini güncelle", "videolar açılmıyorsa bunu dene"),
            ("Varsayılan ayarlara dön", ""),
        ]
        s = liste_sec("Ayarlar", maddeler, ipucu="←→ değiştir", secili=secili,
                      ekstra={"SOL": "SOL", "SAG": "SAG"})
        if s is None:
            a.kaydet()
            return
        yon, enter = 1, True
        if isinstance(s, tuple):
            yon, enter = (-1 if s[0] == "SOL" else 1), False
            s = s[1]
        secili = s
        if s == 0:
            a.mod = mod_anahtar[(mod_anahtar.index(a.mod) + yon) % len(mod_anahtar)]
        elif s == 1:
            a.iyilestir = not a.iyilestir
        elif s == 2:
            a.renkli = not a.renkli
        elif s == 3:
            i = GENISLIKLER.index(a.genislik) if a.genislik in GENISLIKLER else 0
            a.genislik = GENISLIKLER[(i + yon) % len(GENISLIKLER)]
        elif s == 4:
            i = KONTRASTLAR.index(a.kontrast) if a.kontrast in KONTRASTLAR else 1
            a.kontrast = KONTRASTLAR[(i + yon) % len(KONTRASTLAR)]
        elif s == 5:
            a.ters = not a.ters
        elif s == 6:
            a.sessiz = not a.sessiz
        elif s == 7 and enter:
            temizle()
            print("YouTube bileşeni (yt-dlp) güncelleniyor...\n")
            r = subprocess.call([sys.executable, "-m", "pip", "install", "-U", "--quiet",
                                 "--disable-pip-version-check", "yt-dlp"])
            bekle_mesaj(f"{YESIL}Güncellendi.{SIFIR} Programı kapatıp yeniden aç." if r == 0
                        else f"{KIRMIZI}Güncellenemedi.{SIFIR} İnternet bağlantını kontrol et.")
        elif s == 8 and enter:
            temizle()
            if onay_sor("Tüm ayarlar varsayılana dönsün mü?"):
                a.__dict__.update(VARSAYILAN)
        a.kaydet()


def yardim_ekrani():
    temizle()
    baslik_ciz("Nasıl kullanılır?")
    print(f"""{KALIN}Menülerde{SIFIR}
   ↑ ↓      seçenekler arasında gez
   Enter    seç
   Esc      geri dön

{KALIN}Video izlerken{SIFIR}
   Boşluk   duraklat / devam
   ← →      10 saniye geri / ileri
   ↑ ↓      sesi aç / kıs        M  sessize al
   G        görüntü modunu değiştir
   R        renkli / siyah-beyaz  I  iyileştirme aç/kapa
   Q / Esc  videodan çık

{KALIN}Daha net görüntü için{SIFIR}
   • Pencereyi büyüt ya da tam ekran yap (Alt+Enter veya F11).
   • Ctrl + fare tekerleği ile yazıyı küçült: harf küçüldükçe görüntü netleşir.
   • En doğal görüntü "Gerçekçi", en fazla detay "Braille" modundadır.
   • Görüntü takılırsa yazıyı biraz büyüt; ses ve görüntü yine de uyumlu kalır.

{KALIN}İnternet{SIFIR}
   Videolar indirildikten sonra "İndirdiğim videolar" bölümünden
   internetsiz izlenebilir.""")
    bekle_mesaj("")


def ana_menu(a):
    secili = 0
    while True:
        n = len(indirilenler())
        maddeler = [
            ("Video ara", "YouTube'da ara, listeden seç, izle"),
            ("Link ile izle", "YouTube linkini yapıştır"),
            (f"İndirdiğim videolar", f"{n} video · internetsiz izlenir"),
            ("Ayarlar", f"görüntü modu: {MOD_ADI[a.mod]}"),
            ("Nasıl kullanılır?", "tuşlar ve netlik ipuçları"),
            ("Çıkış", ""),
        ]
        s = liste_sec("ASCII VIDEO  ·  tarayıcısız YouTube", maddeler, secili=secili)
        if s is None or s == 5:
            return
        secili = s
        [arama_ekrani, link_ekrani, indirilenler_ekrani, ayarlar_ekrani,
         lambda _a: yardim_ekrani()][s](a)


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    if os.name == "nt":
        os.system("")  # ANSI renk kodlarini ac
    pencere_basligi("ASCII Video")
    a = Ayarlar()
    try:
        if len(sys.argv) > 1 and not sys.argv[1].startswith("-"):
            izle(sys.argv[1], a)
        else:
            ana_menu(a)
    except KeyboardInterrupt:
        pass
    finally:
        a.kaydet()
        sys.stdout.write("\x1b[0m\x1b[?25h")
        temizle()
        print("Görüşürüz!")


if __name__ == "__main__":
    main()
