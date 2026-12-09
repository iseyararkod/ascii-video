"""Akis motoru: YouTube'u indirmeden oynatma, altyazi, izleme gecmisi, ana sayfa verisi.

Goruntu ve ses ayri ffmpeg surecleriyle okunur. Sesin calinan konumu saattir;
goruntu kareleri bu saate gore secilir. Ses gelmezse (ag yavas) saat bekler, goruntu de bekler.
"""
import collections
import json
import os
import subprocess
import threading
import time
import urllib.request

import cv2
import numpy as np

import ascii_video as av

KALITELER = [144, 240, 360, 480, 720, 1080]
GECMIS_DOSYASI = os.path.join(av.CACHE, "izleme_gecmisi.json")
ANASAYFA_DOSYASI = os.path.join(av.CACHE, "anasayfa.json")
ALTYAZI_DIR = os.path.join(av.CACHE, "altyazilar")
SR = 44100
PENCERESIZ = 0x08000000 if os.name == "nt" else 0  # ffmpeg icin konsol penceresi acma


def ffmpeg():
    return av.ffmpeg_yolu()


def _basliklar(h):
    if not h:
        return []
    return ["-headers", "".join(f"{k}: {v}\r\n" for k, v in h.items())]


def _ag_ayarlari(src):
    if src.startswith("http"):
        return ["-reconnect", "1", "-reconnect_streamed", "1", "-reconnect_delay_max", "4"]
    return []


# ---------------------------------------------------------------- kaynak


class Kaynak:
    """Oynatilacak sey: yerel dosya ya da YouTube akisi."""

    def __init__(self):
        self.id = ""
        self.baslik = ""
        self.kanal = ""
        self.yerel = None  # dosya yolu
        self.info = None  # yt-dlp bilgisi (kalite degistirmek icin)
        self.url = ""
        self.video_src = self.ses_src = ""
        self.video_h = self.ses_h = None
        self.w, self.h, self.fps, self.sure = 640, 360, 30.0, 0.0
        self.kalite = 0


def bilgi_al(url):
    import yt_dlp

    if not url.startswith("http"):
        url = "https://" + url
    with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "noplaylist": True}) as y:
        return y.extract_info(url, download=False)


def _video_formatlari(info):
    return [f for f in info.get("formats") or []
            if f.get("vcodec") not in (None, "none") and f.get("url") and f.get("height")]


def format_sec(info, kalite):
    """Istenen kaliteye en uygun goruntu (tercihen HLS + avc1: hizli atlama, kolay cozme) ve ses."""
    fm = info.get("formats") or []
    vids = _video_formatlari(info)
    hls = [f for f in vids if (f.get("protocol") or "").startswith("m3u8")]
    https = [f for f in vids if f.get("protocol") in ("https", "http")]
    havuz = hls or https or vids

    def puan(f):
        h = f["height"]
        return (h <= kalite, (f.get("vcodec") or "").startswith("avc1"), h if h <= kalite else -h,
                -(f.get("tbr") or 0))
    video = max(havuz, key=puan) if havuz else None
    sesler = [f for f in fm if f.get("acodec") not in (None, "none") and f.get("vcodec") in (None, "none")
              and f.get("url") and f.get("protocol") in ("https", "http")]
    ses = max(sesler, key=lambda f: (f.get("ext") == "m4a", -abs((f.get("abr") or 128) - 128))) if sesler else None
    if video is None and info.get("url"):  # tek parca (baska siteler)
        video = ses = info
    if ses is None and video is not None and video.get("acodec") not in (None, "none"):
        ses = video
    return video, ses


def kaynak_youtube(info, kalite):
    k = Kaynak()
    k.info = info
    k.id = info.get("id") or ""
    k.url = info.get("webpage_url") or ""
    k.baslik = info.get("title") or ""
    k.kanal = info.get("uploader") or info.get("channel") or ""
    k.sure = float(info.get("duration") or 0)
    kalite_degistir(k, kalite)
    s = format_sec(info, kalite)[1]
    if s:
        k.ses_src, k.ses_h = s["url"], s.get("http_headers") or info.get("http_headers")
    return k


def kalite_degistir(k, kalite):
    v = format_sec(k.info, kalite)[0]
    if not v:
        raise RuntimeError("Bu videonun oynatılabilir bir biçimi bulunamadı.")
    k.video_src, k.video_h = v["url"], v.get("http_headers") or k.info.get("http_headers")
    k.w, k.h = int(v.get("width") or 640), int(v.get("height") or 360)
    k.fps = float(v.get("fps") or 30) or 30.0
    k.kalite = int(v.get("height") or kalite)


def mevcut_kaliteler(info):
    return sorted({f["height"] for f in _video_formatlari(info) if f["height"] in KALITELER})


def kaynak_dosya(yol, baslik=""):
    k = Kaynak()
    k.yerel = yol
    k.video_src = k.ses_src = yol
    k.id = os.path.splitext(os.path.basename(yol))[0]
    k.baslik = baslik or k.id
    cap = cv2.VideoCapture(yol)
    if not cap.isOpened():
        raise RuntimeError("Video açılamadı.")
    k.w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 640)
    k.h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 360)
    k.fps = float(cap.get(cv2.CAP_PROP_FPS) or 30) or 30.0
    n = cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0
    k.sure = n / k.fps if n else 0
    k.kalite = k.h
    cap.release()
    bilgi = av.liste_oku().get(os.path.basename(yol), {})
    k.kanal = bilgi.get("kanal", "")
    return k


def yerel_dosya(vid):
    """Bu video daha once indirildiyse yolunu dondurur."""
    if not vid:
        return None
    for ext in (".mp4", ".webm", ".mkv"):
        yol = os.path.join(av.CACHE, vid + ext)
        if os.path.exists(yol):
            return yol
    return None


# ---------------------------------------------------------------- goruntu akisi


class VideoAkisi:
    """ffmpeg ile kareleri arka planda cozer; al(t) o ana uyan kareyi verir."""

    ONBELLEK = 24

    def __init__(self, k, genislik=854):
        self.k = k
        self.w = max(2, min(genislik, k.w) // 2 * 2)
        self.h = max(2, int(round(k.h * self.w / k.w / 2)) * 2)
        self.fps = min(k.fps, 30.0)  # ASCII icin 30 kare yeterli; 60 fps videolarda yuk yariya iner
        self.kareler = collections.deque()
        self.kilit = threading.Lock()
        self.nesil = 0
        self.p = None
        self.bitti = False
        self.hata = ""

    def baslat(self, t):
        with self.kilit:
            self.nesil += 1
            n = self.nesil
            self.kareler.clear()
            self.bitti = False
            self.hata = ""
            eski, self.p = self.p, None
        if eski:
            _oldur(eski)
        threading.Thread(target=self._oku, args=(n, t), daemon=True).start()

    def _oku(self, n, t):
        src = self.k.video_src
        cmd = [ffmpeg(), "-loglevel", "error", "-nostdin", *_ag_ayarlari(src), *_basliklar(self.k.video_h)]
        if t > 0.05:
            cmd += ["-ss", f"{t:.3f}"]
        cmd += ["-i", src, "-an", "-sn", "-dn", "-vf", f"scale={self.w}:{self.h}", "-r", f"{self.fps:.3f}",
                "-pix_fmt", "bgr24", "-f", "rawvideo", "pipe:1"]
        try:
            p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=PENCERESIZ)
        except Exception as e:
            self.hata, self.bitti = str(e), True
            return
        with self.kilit:
            if n != self.nesil:
                _oldur(p)
                return
            self.p = p
        boy = self.w * self.h * 3
        i = 0
        while n == self.nesil:
            b = p.stdout.read(boy)
            if len(b) < boy:
                break
            kare = np.frombuffer(b, np.uint8).reshape(self.h, self.w, 3)
            while n == self.nesil and len(self.kareler) >= self.ONBELLEK:
                time.sleep(0.004)
            with self.kilit:
                if n != self.nesil:
                    break
                self.kareler.append((t + i / self.fps, kare))
            i += 1
        if n == self.nesil:
            if i == 0:
                try:
                    self.hata = p.stderr.read(400).decode(errors="replace").strip()
                except Exception:
                    pass
            self.bitti = True
        _oldur(p)

    def al(self, t):
        """t anina kadar olan en son kareyi dondurur (eskileri atar)."""
        kare = None
        with self.kilit:
            yarim = 0.5 / self.fps
            while self.kareler and self.kareler[0][0] <= t + yarim:
                kare = self.kareler.popleft()[1]
        return kare

    def bos(self):
        return not self.kareler

    def kapat(self):
        with self.kilit:
            self.nesil += 1
            eski, self.p = self.p, None
            self.kareler.clear()
        if eski:
            _oldur(eski)


def _oldur(p):
    try:
        p.kill()
    except Exception:
        pass


# ---------------------------------------------------------------- ses akisi


class SesAkisi:
    """av.Saat ile uyumlu ses: git(t), calis, zaman(), bitti(), seviye."""

    ILERI = 15.0  # en fazla kac saniye onceden cozulsun

    def __init__(self, k, seviye=1.0):
        import sounddevice as sd

        self.k = k
        self.seviye = seviye
        self.calis = False
        self.parcalar = collections.deque()
        self.bekleyen = 0  # tampondaki ornek sayisi
        self.kilit = threading.Lock()
        self.nesil = 0
        self.p = None
        self.bas_t = 0.0
        self.calinan = 0
        self.eof = False
        self.akis = sd.OutputStream(samplerate=SR, channels=2, dtype="float32", callback=self._cb,
                                    blocksize=1024)
        self.gecikme = float(self.akis.latency or 0)
        self.akis.start()

    def git(self, t):
        if self.p is not None and not self.eof and abs(t - self.zaman()) < 0.08:
            return  # zaten orada
        with self.kilit:
            self.nesil += 1
            n = self.nesil
            self.parcalar.clear()
            self.bekleyen = 0
            self.calinan = 0
            self.bas_t = max(0.0, t)
            self.eof = False
            eski, self.p = self.p, None
        if eski:
            _oldur(eski)
        threading.Thread(target=self._oku, args=(n, max(0.0, t)), daemon=True).start()

    def _oku(self, n, t):
        src = self.k.ses_src
        cmd = [ffmpeg(), "-loglevel", "error", "-nostdin", *_ag_ayarlari(src), *_basliklar(self.k.ses_h)]
        if t > 0.05:
            cmd += ["-ss", f"{t:.3f}"]
        cmd += ["-i", src, "-vn", "-sn", "-dn", "-ac", "2", "-ar", str(SR), "-f", "s16le", "pipe:1"]
        try:
            p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                 creationflags=PENCERESIZ)
        except Exception:
            self.eof = True
            return
        with self.kilit:
            if n != self.nesil:
                _oldur(p)
                return
            self.p = p
        while n == self.nesil:
            b = p.stdout.read(4096 * 4)
            if not b:
                break
            veri = np.frombuffer(b[: len(b) // 4 * 4], np.int16).reshape(-1, 2).astype(np.float32) / 32768.0
            while n == self.nesil and self.bekleyen > SR * self.ILERI:
                time.sleep(0.02)
            with self.kilit:
                if n != self.nesil:
                    break
                self.parcalar.append(veri)
                self.bekleyen += len(veri)
        if n == self.nesil:
            self.eof = True
        _oldur(p)

    def _cb(self, out, frames, _t, _s):
        out.fill(0)
        if not self.calis:
            return
        i = 0
        with self.kilit:
            while i < frames and self.parcalar:
                p = self.parcalar[0]
                k = min(frames - i, len(p))
                out[i:i + k] = p[:k]
                if k == len(p):
                    self.parcalar.popleft()
                else:
                    self.parcalar[0] = p[k:]
                i += k
            self.bekleyen -= i
            self.calinan += i
        if self.seviye != 1.0:
            out *= self.seviye

    def zaman(self):
        return self.bas_t + max(0.0, self.calinan / SR - (self.gecikme if self.calinan else 0))

    def bitti(self):
        return self.eof and not self.parcalar

    def bekliyor(self):
        return self.calis and not self.parcalar and not self.eof

    def kapat(self):
        self.calis = False
        with self.kilit:
            self.nesil += 1
            eski, self.p = self.p, None
        if eski:
            _oldur(eski)
        try:
            self.akis.stop()
            self.akis.close()
        except Exception:
            pass


# ---------------------------------------------------------------- altyazi

DIL_ADI = {"tr": "Türkçe", "en": "İngilizce", "de": "Almanca", "fr": "Fransızca", "es": "İspanyolca",
           "ar": "Arapça", "ru": "Rusça", "ja": "Japonca", "ko": "Korece", "it": "İtalyanca", "az": "Azerbaycanca"}


def _dil_sec(info):
    """Once Turkce, sonra videonun kendi dili, sonra Ingilizce. (etiket, url) dondurur."""
    elle = info.get("subtitles") or {}
    oto = info.get("automatic_captions") or {}
    asil = (info.get("language") or "").split("-")[0]

    def json3(liste):
        for f in liste or []:
            if f.get("ext") == "json3" and f.get("url"):
                return f["url"]
        return None

    def bul(sozluk, dil):
        for anahtar in (dil, f"{dil}-orig", f"{dil}-TR"):
            if anahtar in sozluk and json3(sozluk[anahtar]):
                return json3(sozluk[anahtar])
        for anahtar, liste in sozluk.items():
            if anahtar.split("-")[0] == dil and json3(liste):
                return json3(liste)
        return None

    sira = [(elle, "tr", ""), (oto, "tr", " (otomatik)")]
    if asil and asil != "tr":
        sira += [(elle, asil, ""), (oto, asil, " (otomatik)")]
    sira += [(elle, "en", ""), (oto, "en", " (otomatik)")]
    for sozluk, dil, ek in sira:
        url = bul(sozluk, dil)
        if url:
            return DIL_ADI.get(dil, dil) + ek, url
    for dil, liste in elle.items():
        if json3(liste):
            return DIL_ADI.get(dil.split("-")[0], dil) + "", json3(liste)
    return None


def _json3_coz(veri):
    satirlar = []
    for ev in veri.get("events") or []:
        segs = ev.get("segs")
        if not segs or "tStartMs" not in ev:
            continue
        metin = "".join(s.get("utf8", "") for s in segs).replace("\n", " ").strip()
        if not metin:
            continue
        bas = ev["tStartMs"] / 1000
        son = bas + (ev.get("dDurationMs") or 2000) / 1000
        satirlar.append([round(bas, 3), round(son, 3), metin])
    satirlar.sort(key=lambda s: s[0])
    return satirlar


def altyazi_getir(info):
    """(etiket, satirlar) ya da None. Indirilenleri sonra internetsiz kullanmak icin diske de yazar."""
    sec = _dil_sec(info)
    if not sec:
        return None
    etiket, url = sec
    with urllib.request.urlopen(url, timeout=10) as r:
        veri = json.loads(r.read().decode("utf-8"))
    satirlar = _json3_coz(veri)
    if not satirlar:
        return None
    if info.get("id"):
        try:
            os.makedirs(ALTYAZI_DIR, exist_ok=True)
            with open(os.path.join(ALTYAZI_DIR, info["id"] + ".json"), "w", encoding="utf-8") as f:
                json.dump({"etiket": etiket, "satirlar": satirlar}, f, ensure_ascii=False)
        except Exception:
            pass
    return etiket, satirlar


def altyazi_diskten(vid):
    try:
        with open(os.path.join(ALTYAZI_DIR, vid + ".json"), encoding="utf-8") as f:
            d = json.load(f)
        return d["etiket"], d["satirlar"]
    except Exception:
        return None


def altyazi_metni(satirlar, t, ipucu=0):
    """t anindaki altyazi (en fazla 2 satir). (metin, yeni_ipucu)."""
    if not satirlar:
        return "", 0
    i = min(max(0, ipucu), len(satirlar) - 1)
    while i > 0 and satirlar[i][0] > t:
        i -= 1
    while i + 1 < len(satirlar) and satirlar[i + 1][0] <= t:
        i += 1
    aktif = []
    j = i
    while j >= 0 and len(aktif) < 2 and satirlar[j][0] > t - 12:
        if satirlar[j][0] <= t < satirlar[j][1]:
            aktif.append(satirlar[j][2])
        j -= 1
    return "\n".join(reversed(aktif)), i


# ---------------------------------------------------------------- izleme gecmisi


def gecmis_oku():
    try:
        with open(GECMIS_DOSYASI, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def gecmis_kaydet(k, t):
    if not k or not k.id:
        return
    g = gecmis_oku()
    g[k.id] = {"t": round(float(t), 1), "sure": round(float(k.sure or 0), 1), "baslik": k.baslik,
               "kanal": k.kanal, "url": k.url or (f"https://www.youtube.com/watch?v={k.id}" if len(k.id) == 11 else ""),
               "zaman": time.time()}
    if len(g) > 300:
        for eski in sorted(g, key=lambda x: g[x].get("zaman", 0))[: len(g) - 300]:
            g.pop(eski, None)
    try:
        os.makedirs(av.CACHE, exist_ok=True)
        gecici = GECMIS_DOSYASI + ".tmp"
        with open(gecici, "w", encoding="utf-8") as f:
            json.dump(g, f, ensure_ascii=False)
        os.replace(gecici, GECMIS_DOSYASI)
    except Exception:
        pass


def devam_noktasi(vid, sure=0):
    """Kaldigi yer: anlamli bir noktadaysa saniye, degilse 0."""
    e = gecmis_oku().get(vid)
    if not e:
        return 0.0
    t = e.get("t", 0)
    sure = sure or e.get("sure", 0)
    if t < 15 or (sure and t > sure - 20):
        return 0.0
    return float(t)


def devam_listesi(adet=12):
    g = gecmis_oku()
    out = []
    for vid, e in sorted(g.items(), key=lambda x: -x[1].get("zaman", 0)):
        sure = e.get("sure", 0)
        if e.get("t", 0) >= 15 and (not sure or e["t"] < sure - 20):
            out.append(dict(e, id=vid))
        if len(out) >= adet:
            break
    return out


# ---------------------------------------------------------------- ana sayfa

# ---------------------------------------------------------------- profiller ve oneriler

PROFIL_DOSYASI = os.path.join(av.CACHE, "profiller.json")


def profiller_oku():
    try:
        with open(PROFIL_DOSYASI, encoding="utf-8") as f:
            p = json.load(f)
        if isinstance(p.get("liste"), list):
            return p
    except Exception:
        pass
    return {"aktif": None, "liste": []}


def profiller_yaz(p):
    os.makedirs(av.CACHE, exist_ok=True)
    with open(PROFIL_DOSYASI, "w", encoding="utf-8") as f:
        json.dump(p, f, ensure_ascii=False)


def profil_sec(ad):
    """Aktif profili degistirir; izleme gecmisi profile ozel dosyaya yazilir."""
    global GECMIS_DOSYASI
    p = profiller_oku()
    if ad not in p["liste"]:
        p["liste"].append(ad)
    ilk = not os.path.exists(os.path.join(av.CACHE, "izleme_gecmisi_" + _dosya_adi(ad) + ".json"))
    eski = os.path.join(av.CACHE, "izleme_gecmisi.json")
    GECMIS_DOSYASI = os.path.join(av.CACHE, "izleme_gecmisi_" + _dosya_adi(ad) + ".json")
    if ilk and len(p["liste"]) == 1 and os.path.exists(eski):  # ilk profil eski gecmisi devralir
        import shutil
        shutil.copy(eski, GECMIS_DOSYASI)
    p["aktif"] = ad
    profiller_yaz(p)


def _dosya_adi(ad):
    return "".join(c if c.isalnum() else "_" for c in ad)[:40] or "profil"


_DURAK = set("ve ile için bir bu şu en çok da de mi mu ne the and for with official video music klip "
             "full hd 4k part bölüm tam türkçe dublaj izle new yeni 2024 2025 2026 ft feat prod by".split())


def oneri_sorgulari(adet=4):
    """Izleme gecmisinden arama sorgulari cikarir: en cok izlenen kanallar + sik gecen kelimeler."""
    import collections
    import re
    g = sorted(gecmis_oku().values(), key=lambda e: -e.get("zaman", 0))[:25]
    if not g:
        return []
    kanal, kelime = collections.Counter(), collections.Counter()
    for i, e in enumerate(g):
        agirlik = 1.0 / (1 + i * 0.15)  # yeni izlenenler daha onemli
        if e.get("kanal"):
            kanal[e["kanal"]] += agirlik
        for k in set(re.findall(r"[\wçğıöşüÇĞİÖŞÜ]{4,}", (e.get("baslik") or "").lower())):
            if k not in _DURAK and not k.isdigit():
                kelime[k] += agirlik
    sorgular = [k for k, _ in kanal.most_common(2)]
    kelimeler = [k for k, _ in kelime.most_common(6)]
    for i in range(0, len(kelimeler) - 1, 2):
        sorgular.append(kelimeler[i] + " " + kelimeler[i + 1])
    return sorgular[:adet]


def izlenenler():
    return set(gecmis_oku())


KATEGORILER = [
    ("Popüler", "gündem haber"),
    ("Müzik", "official video türkçe şarkı"),
    ("Komedi", "stand up türkçe"),
    ("Oyun", "oyun incelemesi türkçe"),
    ("Belgesel", "belgesel türkçe dublaj"),
    ("Spor", "maç özeti"),
    ("Bilim", "bilim belgeseli türkçe"),
    ("Yemek", "yemek tarifi"),
    ("Çocuk", "çocuk çizgi film türkçe"),
]


def anasayfa_onbellek():
    try:
        with open(ANASAYFA_DOSYASI, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"zaman": 0, "bolumler": {}}


def anasayfa_kaydet(veri):
    try:
        os.makedirs(av.CACHE, exist_ok=True)
        with open(ANASAYFA_DOSYASI, "w", encoding="utf-8") as f:
            json.dump(veri, f, ensure_ascii=False)
    except Exception:
        pass
