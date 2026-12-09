# Nasıl kullanılır?

Hiç Python bilmesen de kurabilirsin, adım adım anlattım.

## 1. Python'u kur

1. [python.org/downloads](https://www.python.org/downloads/) adresine gir, **Download Python** butonuna bas.
2. İndirdiğin dosyayı aç.
3. **Önemli:** en alttaki **"Add python.exe to PATH"** kutusunu işaretle. Bunu unutursan program çalışmaz.
4. **Install Now** de, bitmesini bekle.

## 2. Projeyi indir

1. Bu sayfanın üstündeki yeşil **Code** butonuna bas.
2. **Download ZIP** de.
3. İnen ZIP dosyasına sağ tıkla → **Tümünü ayıkla**.

## 3. Çalıştır

Ayıkladığın klasörde **ASCII Video.bat** dosyasına çift tıkla.

İlk açılış biraz uzun sürebilir, gerekli paketleri kendisi kuruyor. Sonraki açılışlar hızlı.

> Windows "bilinmeyen yayımcı" uyarısı verirse **Ek bilgi → Yine de çalıştır** de. Kod açık, içinde ne olduğunu görebilirsin.

## 4. İlk açılış

1. Kullanım koşullarını oku, kabul et.
2. Profil adını yaz (şifre yok, sadece bu bilgisayarda tutuluyor).
3. Ana sayfadan bir video seç ya da üstteki kutuya ara/link yapıştır.

## Oynatıcıda

| Ne yapmak istiyorsun | Ne yapacaksın |
|---|---|
| Durdur / oynat | `Boşluk` ya da ekrana tıkla |
| 10 sn ileri / geri | `→` / `←` |
| Ses aç / kıs | `↑` / `↓` |
| Tam ekran | `F` ya da çift tıkla |
| Görüntü modunu değiştir | `G` ya da **Görüntü** menüsü |
| Altyazı aç / kapat | `C` |
| Renkli / siyah-beyaz | `R` |
| Geri dön | `Esc` |

## Görüntü modları

- **Gerçekçi:** en net ASCII görünüm
- **Braille:** noktalarla, çok ince detay
- **Matrix:** yeşil kod yağmuru
- **Kenar:** sadece çizgiler, karakalem gibi
- **Orijinal:** gerçek video. Ekrandaki yazıları okuman gerekiyorsa bunu seç

## Kalite

**Otomatik** açık bırak. Uygulama bilgisayarını ölçüp zorlamayacak kaliteyi kendisi seçiyor, izlerken takılırsa düşürüyor.

## İnternetsiz izlemek

Video açıkken **⬇ İndir** de. Sonra **İndirdiklerim** sayfasından internet olmadan izleyebilirsin.

## Sorun çıkarsa

**"Video açılamadı" / "bot olmadığını doğrula" hatası**
YouTube çok istek görünce geçici olarak engelliyor. Birkaç saat bekle ya da modemi kapatıp aç.

**Hiçbir video açılmıyor**
YouTube bazen sitesini değiştiriyor. Şu komutu çalıştır, düzelir:

```
python -m pip install -U yt-dlp
```

**Ses yok**
Ses seviyesi 0'da olabilir, `↑` tuşuna bas.

**Başka bir şey**
Sayfanın üstündeki **Issues** sekmesinden yaz, bakarım.

## Terminalden kullanmak istersen

**ASCII Video (Terminal).bat** dosyasını aç. Okla gezilen menüler var, aynı özellikler terminalde de çalışıyor.
