# ASCII Video

YouTube'u tarayıcı açmadan, ASCII karakterlerle izlemek için yaptığım bir uygulama.

Bilgisayarı zayıf olan, tarayıcıda YouTube'u kasmadan izleyemeyen biri için başladı, sonra büyüdü.

## Neler var

- YouTube'da arama, ana sayfada kategoriler
- İndirmeden izleme (akış)
- Kaldığın yerden devam etme
- Türkçe altyazı
- Kalite seçimi, bilgisayarına göre otomatik ayar
- Görüntü modları: Gerçekçi, Braille, Matrix, Kenar, Orijinal...
- İstersen videoyu indirip internetsiz izleme
- Profiller ve izlediklerine göre öneriler

## Kurulum

Hiç bilmiyorsan adım adım anlattım: **[NASIL_KULLANILIR.md](NASIL_KULLANILIR.md)**

Biliyorsan kısaca:

Python 3.10 veya üstü lazım.

```
pip install -r requirements.txt
```

Sonra:

- Pencereli hali: `ASCII Video.bat` dosyasına çift tıkla ya da `python ascii_video_gui.py`
- Terminal hali: `python ascii_video.py`

Eksik paket varsa ilk açılışta kendisi kurmaya çalışır.

## Kısayollar

`Boşluk` durdur/oynat · `← →` 10 sn sar · `↑ ↓` ses · `F` tam ekran · `G` mod değiştir · `C` altyazı

## Yasal

> **Kişisel kullanım için yapılmış, kâr amacı gütmeyen bir hobi projesi. YouTube veya Google ile hiçbir bağlantısı yoktur.**

- Bu depo hiçbir video veya içerik barındırmaz. İçerikler sahiplerine aittir.
- YouTube'u resmi oynatıcı dışında izlemek YouTube Hizmet Şartları'na aykırı olabilir. Kullanım sorumluluğu tamamen kullanıcıya aittir.
- İndirdiğin videoları paylaşma, yeniden yükleme, satma.
- Yazılım "olduğu gibi" sunulur, hiçbir garanti verilmez.
- Hiçbir kişisel veri toplanmaz, her şey kendi bilgisayarında kalır.
- Beğendiğin videoları YouTube'da izleyip kanalları destekle.

Ayrıntılar: [YASAL_UYARI.md](YASAL_UYARI.md) · Lisans: [MIT](LICENSE)

Bir hata görürseniz ya da fikriniz varsa issue açın.
