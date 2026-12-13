import asyncio
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import quote
from urllib.request import Request, urlopen
import edge_tts

MALZEME_KLASORU = Path("malzemeler")
EFEKT_KLASORU = MALZEME_KLASORU / "efektler"
MUZIK_KLASORU = MALZEME_KLASORU / "muzikler"
CIKTI_KLASORU = Path("cikti")
INDIRILEN_KLASOR = CIKTI_KLASORU / "indirilen_sesler"
PARCA_KLASORU = CIKTI_KLASORU / "parcalar"

for k in (CIKTI_KLASORU, INDIRILEN_KLASOR, PARCA_KLASORU):
    k.mkdir(parents=True, exist_ok=True)


def log(mesaj: str) -> None:
    print(mesaj, flush=True)


# 1) Gizem belgeseli anlatım stili için İngilizce ses ayarları
SES_TONU = "en-US-ChristopherNeural"
HIZ_AYARI = "+2%"
TON_AYARI = "-2Hz"

# 2) Video boyutu (16:9 yatay belgesel)
GENISLIK = 1920
YUKSEKLIK = 1080
FPS = 25

# 3) Ses seviyeleri
MUZIK_SES_SEVIYESI = 0.13
EFEKT_SES_SEVIYESI = 0.30

# 4) Yavaş zoom ve geçiş efekti ayarları
ZOOM_HIZI = 0.0006
GECIS_SURESI = 0.5
GECIS_EFEKTI = "fade"

# 5) Çoklu anlatıcı klipleri ayarları
ANLATICI_KESIT_SURESI = 5.0
ANLATICI_SONDA_KULLAN = True

# 6) Cümledeki kelimeler -> efekt dosya adı eşleşmesi
OLAY_EFEKTLERI: dict[str, list[str]] = {
    "kapi": ["door", "latch", "knock", "creak", "handle", "lock", "chamber", "gate"],
    "adim": ["footsteps", "step", "walk", "run", "running", "sneak", "expedition", "march"],
    "ruzgar": ["wind", "breeze", "howl", "cold air", "gust", "ice", "storm", "freezing"],
    "simsek": ["thunder", "lightning", "storm", "rain", "impact", "cataclysm"],
    "kalp": ["heartbeat", "breath", "breathing", "panic", "fear", "whisper", "signal", "pulse"],
    "vurgu": ["suddenly", "shock", "twist", "silence", "scream", "crash", "secret", "mystery", "anomaly"],
}

EFEKT_ARAMA_TERIMLERI: dict[str, str] = {
    "kapi": "heavy door creak latch sound effect",
    "adim": "footsteps snow stone sound effect",
    "ruzgar": "cold wind howl ambience sound effect",
    "simsek": "deep thunder rumble sound effect",
    "kalp": "low heartbeat pulse tension sound effect",
    "vurgu": "deep cinematic whoosh hit sound effect",
}

# 7) Hikâyenin genel havası -> fon müziği adı eşleşmesi
RUH_HALI_KELIMELERI: dict[str, list[str]] = {
    "gizem": ["mystery", "dark", "shadow", "secret", "hallway", "forest", "night", "strange", "ancient", "hidden", "signal", "antarctica"],
    "gerilim": ["suddenly", "danger", "chase", "run", "fear", "panic", "blood", "scream", "threat", "attack", "warning", "cataclysm"],
    "sakin": ["morning", "peaceful", "quiet", "remember", "warm", "home", "gentle", "soft", "history", "nature"],
}

MUZIK_ARAMA_TERIMLERI: dict[str, str] = {
    "gizem": "dark mystery documentary ambient music",
    "gerilim": "suspense tension mystery background music",
    "sakin": "calm atmospheric documentary music",
    "genel": "cinematic mystery background music",
}

FREESOUND_API_KEY = os.environ.get("FREESOUND_API_KEY", "").strip()

metin_dosyasi = MALZEME_KLASORU / "metin.txt"
metin = metin_dosyasi.read_text(encoding="utf-8").strip() if metin_dosyasi.exists() else ""
if not metin:
    raise ValueError("malzemeler/metin.txt bos!")

ses_dosyasi = CIKTI_KLASORU / "ses.mp3"


def komut_calistir(komut: list[str], zaman_asimi: int = 600) -> None:
    subprocess.run(komut, check=True, timeout=zaman_asimi)


def ses_suresini_bul(dosya_yolu: Path) -> float:
    komut = [
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", str(dosya_yolu)
    ]
    cikti = subprocess.check_output(komut, timeout=30).decode().strip()
    sure = float(cikti)
    return max(0.5, sure)


def dosya_bul(klasor: Path, temel_ad: str) -> Path | None:
    if not klasor.exists():
        return None
    for uzanti in (".mp3", ".wav", ".m4a", ".ogg"):
        aday = klasor / f"{temel_ad}{uzanti}"
        if aday.exists():
            return aday
    return None


def anlatici_kliplerini_bul() -> list[Path]:
    adaylar: list[Path] = []
    if MALZEME_KLASORU.exists():
        sabit_klasor = MALZEME_KLASORU / "anlatici"
        if sabit_klasor.exists():
            adaylar.extend(sorted(sabit_klasor.glob("*.mp4")))
        adaylar.extend(sorted(MALZEME_KLASORU.glob("anlatici*.mp4")))

    benzersiz: list[Path] = []
    gorulen: set[Path] = set()
    for p in adaylar:
        cozulmus = p.resolve()
        if cozulmus not in gorulen:
            gorulen.add(cozulmus)
            benzersiz.append(p)
    return benzersiz


def freesound_ses_indir(arama_metni: str, kayit_adi: str, max_sure: float = 12.0) -> Path | None:
    if not FREESOUND_API_KEY:
        return None

    hedef_dosya = INDIRILEN_KLASOR / f"{kayit_adi}.mp3"
    if hedef_dosya.exists() and hedef_dosya.stat().st_size > 500:
        return hedef_dosya

    try:
        sorgu = quote(arama_metni)
        url = (
            f"https://freesound.org/apiv2/search/text/"
            f"?query={sorgu}&fields=id,name,duration,previews&page_size=5&token={FREESOUND_API_KEY}"
        )
        req = Request(url, headers={"User-Agent": "VideoRobot/1.0"})
        with urlopen(req, timeout=15) as resp:
            veri = json.loads(resp.read().decode("utf-8"))

        sonuclar = veri.get("results", [])
        if not sonuclar:
            return None

        secilen_kayit = None
        for kayit in sonuclar:
            sure = float(kayit.get("duration", 999))
            if sure <= max_sure:
                secilen_kayit = kayit
                break
        if not secilen_kayit:
            secilen_kayit = sonuclar[0]

        onizlemeler = secilen_kayit.get("previews", {})
        ses_url = (
            onizlemeler.get("preview-hq-mp3")
            or onizlemeler.get("preview-lq-mp3")
            or onizlemeler.get("preview-hq-ogg")
            or onizlemeler.get("preview-lq-ogg")
        )
        if not ses_url:
            return None

        ses_req = Request(ses_url, headers={"User-Agent": "VideoRobot/1.0"})
        with urlopen(ses_req, timeout=20) as ses_resp:
            hedef_dosya.write_bytes(ses_resp.read())

        if hedef_dosya.exists() and hedef_dosya.stat().st_size > 500:
            return hedef_dosya
    except Exception as exc:
        log(f"Freesound indirme atlandi ({arama_metni}): {exc}")

    return None


def uygun_muzigi_sec(tam_metin: str) -> Path | None:
    kucuk = tam_metin.lower()
    puanlar = {ruh: 0 for ruh in RUH_HALI_KELIMELERI}

    for ruh, kelimeler in RUH_HALI_KELIMELERI.items():
        for kelime in kelimeler:
            if re.search(rf"\b{re.escape(kelime)}\b", kucuk):
                puanlar[ruh] += 1

    en_yuksek_ruh = max(puanlar, key=puanlar.get)
    secilen_ruh = en_yuksek_ruh if puanlar[en_yuksek_ruh] > 0 else "gizem"

    yerel_muzik = dosya_bul(MUZIK_KLASORU, secilen_ruh)
    if yerel_muzik:
        return yerel_muzik

    genel_yerel = dosya_bul(MUZIK_KLASORU, "genel")
    if genel_yerel:
        return genel_yerel

    if MUZIK_KLASORU.exists():
        tum_muzikler = sorted(
            [p for p in MUZIK_KLASORU.iterdir() if p.suffix.lower() in {".mp3", ".wav", ".m4a", ".ogg"}]
        )
        if tum_muzikler:
            return tum_muzikler[0]

    eski_muzik = MALZEME_KLASORU / "muzik.mp3"
    if eski_muzik.exists():
        return eski_muzik

    arama = MUZIK_ARAMA_TERIMLERI.get(secilen_ruh, "dark mystery documentary ambient music")
    return freesound_ses_indir(arama, f"muzik_{secilen_ruh}", max_sure=120.0)


def cumle_icin_efekt_sec(cumle: str) -> Path | None:
    kucuk = cumle.lower()
    for efekt_adi, anahtar_kelimeler in OLAY_EFEKTLERI.items():
        for kelime in anahtar_kelimeler:
            if re.search(rf"\b{re.escape(kelime)}\b", kucuk):
                yerel_efekt = dosya_bul(EFEKT_KLASORU, efekt_adi)
                if yerel_efekt:
                    return yerel_efekt

                arama = EFEKT_ARAMA_TERIMLERI.get(efekt_adi, f"{kelime} sound effect")
                return freesound_ses_indir(arama, f"efekt_{efekt_adi}", max_sure=8.0)
    return None


async def seslendir(yazi: str, cikti_yolu: Path, ses: str, hiz: str, ton: str) -> None:
    ileti = edge_tts.Communicate(yazi, ses, rate=hiz, pitch=ton)
    await asyncio.wait_for(ileti.save(str(cikti_yolu)), timeout=45)


def anlatici_klibi_hazirla(kaynak: Path, hedef: Path, sure_sn: float) -> Path:
    vf = (
        f"scale={GENISLIK}:{YUKSEKLIK}:force_original_aspect_ratio=decrease,"
        f"pad={GENISLIK}:{YUKSEKLIK}:(ow-iw)/2:(oh-ih)/2:black,"
        f"fps={FPS},format=yuv420p"
    )
    komut_calistir([
        "ffmpeg", "-y", "-loglevel", "warning",
        "-stream_loop", "-1",
        "-i", str(kaynak),
        "-t", f"{sure_sn:.2f}",
        "-vf", vf,
        "-an",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
        str(hedef)
    ], zaman_asimi=300)
    return hedef


def klipleri_gecis_ile_birlestir(klipler: list[Path], cikti_yolu: Path, gecis_sn: float, efekt: str) -> None:
    if not klipler:
        raise ValueError("Birlestirilecek klip listesi bos!")

    if len(klipler) == 1:
        komut_calistir([
            "ffmpeg", "-y", "-loglevel", "warning",
            "-i", str(klipler[0]),
            "-c:v", "copy", str(cikti_yolu)
        ], zaman_asimi=180)
        return

    GRUP_BOYUTU = 10
    if len(klipler) > GRUP_BOYUTU:
        ara_klipler: list[Path] = []
        for idx in range(0, len(klipler), GRUP_BOYUTU):
            grup = klipler[idx:idx + GRUP_BOYUTU]
            ara_cikti = PARCA_KLASORU / f"ara_grup_{idx // GRUP_BOYUTU}.mp4"
            log(f"Ara grup birlestiriliyor ({idx + 1}-{min(idx + GRUP_BOYUTU, len(klipler))}/{len(klipler)})...")
            klipleri_gecis_ile_birlestir(grup, ara_cikti, gecis_sn, efekt)
            ara_klipler.append(ara_cikti)
        klipleri_gecis_ile_birlestir(ara_klipler, cikti_yolu, gecis_sn, efekt)
        return

    girisler: list[str] = []
    for k in klipler:
        girisler += ["-i", str(k)]

    filtre_parcalari: list[str] = []
    onceki_etiket = "[0:v]"
    sureler = [ses_suresini_bul(k) for k in klipler]

    efektif_gecis = min(gecis_sn, 0.5)
    mevcut_sure = sureler[0]

    for idx in range(1, len(klipler)):
        gecis_bu_adim = min(efektif_gecis, max(0.1, sureler[idx - 1] * 0.25), max(0.1, sureler[idx] * 0.25))
        offset = max(0.1, mevcut_sure - gecis_bu_adim)
        sonraki_etiket = f"[v{idx}]"
        filtre_parcalari.append(
            f"{onceki_etiket}[{idx}:v]xfade=transition={efekt}:duration={gecis_bu_adim:.2f}:offset={offset:.2f}{sonraki_etiket}"
        )
        onceki_etiket = sonraki_etiket
        mevcut_sure = offset + sureler[idx]

    komut_calistir([
        "ffmpeg", "-y", "-loglevel", "warning",
        *girisler,
        "-filter_complex", ";".join(filtre_parcalari),
        "-map", onceki_etiket,
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
        str(cikti_yolu)
    ], zaman_asimi=600)


# 1. Cümleleri seslendir ve olaylara göre efekt zamanlamasını çıkar
ham_cumleler = [c.strip() for c in re.split(r"(?<=[.!?])\s+|\n+", metin) if c.strip()]
log(f"Toplam cumle sayisi: {len(ham_cumleler)}")

ses_parcalari_klasoru = CIKTI_KLASORU / "ses_parcalari"
ses_parcalari_klasoru.mkdir(exist_ok=True)

biriken_ses_dosyalari: list[Path] = []
tetiklenecek_efektler: list[tuple[float, Path]] = []
gecerli_zaman = 0.0
son_efekt_zamani = -999.0

for idx, cumle in enumerate(ham_cumleler):
    p_dosya = ses_parcalari_klasoru / f"cumle_{idx}.mp3"
    if not p_dosya.exists() or p_dosya.stat().st_size == 0:
        asyncio.run(seslendir(cumle, p_dosya, SES_TONU, HIZ_AYARI, TON_AYARI))
    biriken_ses_dosyalari.append(p_dosya)

    efekt_yolu = cumle_icin_efekt_sec(cumle)
    cumle_suresi = ses_suresini_bul(p_dosya)
    if efekt_yolu:
        efekt_zamani = gecerli_zaman + max(0.25, cumle_suresi * 0.45)
        if efekt_zamani - son_efekt_zamani >= 2.2:
            tetiklenecek_efektler.append((efekt_zamani, efekt_yolu))
            son_efekt_zamani = efekt_zamani

    gecerli_zaman += cumle_suresi
    if (idx + 1) % 10 == 0 or (idx + 1) == len(ham_cumleler):
        log(f"Seslendirme ilerlemesi: {idx + 1}/{len(ham_cumleler)}")

ses_liste = CIKTI_KLASORU / "ses_liste.txt"
with ses_liste.open("w", encoding="utf-8") as f:
    for p in biriken_ses_dosyalari:
        f.write(f"file '{p.resolve()}'\n")

komut_calistir([
    "ffmpeg", "-y", "-loglevel", "warning",
    "-f", "concat", "-safe", "0",
    "-i", str(ses_liste), "-c:a", "libmp3lame", "-q:a", "2",
    str(ses_dosyasi)
], zaman_asimi=240)

toplam_sure = ses_suresini_bul(ses_dosyasi)
log(f"Toplam seslendirme suresi: {toplam_sure:.2f} sn")
secilen_muzik = uygun_muzigi_sec(metin)

# 2. Görselleri bul
gorseller = sorted(MALZEME_KLASORU.glob("*.jpg")) + sorted(MALZEME_KLASORU.glob("*.png"))
if not gorseller:
    raise FileNotFoundError("malzemeler klasorunde .jpg veya .png gorsel bulunamadi!")

log(f"Toplam gorsel sayisi: {len(gorseller)}")

anlatici_klipleri = anlatici_kliplerini_bul()
anlatici_sayisi = len(anlatici_klipleri)

kesit_sayisi_toplam = 0
if anlatici_sayisi > 0:
    kesit_sayisi_toplam += anlatici_sayisi
    if ANLATICI_SONDA_KULLAN:
        kesit_sayisi_toplam += 1

her_kesit_sure = min(ANLATICI_KESIT_SURESI, max(2.5, (toplam_sure * 0.18) / max(1, kesit_sayisi_toplam)))
anlatici_toplam_sure = her_kesit_sure * kesit_sayisi_toplam

gorsel_toplam_hedef = max(3.0, toplam_sure - anlatici_toplam_sure)
n = len(gorseller)
efektif_gecis = min(GECIS_SURESI, 0.5) if n > 1 else 0.0
her_gorsel_sure = max(2.0, (gorsel_toplam_hedef + (n - 1) * efektif_gecis) / n)
kare_sayisi = max(25, int(her_gorsel_sure * FPS))

gorsel_klipleri: list[Path] = []
for i, gorsel in enumerate(gorseller):
    parca = PARCA_KLASORU / f"gorsel_{i:03d}.mp4"
    vf = (
        f"scale={GENISLIK}:{YUKSEKLIK}:force_original_aspect_ratio=decrease,"
        f"pad={GENISLIK}:{YUKSEKLIK}:(ow-iw)/2:(oh-ih)/2:black,"
        f"zoompan=z='min(zoom+{ZOOM_HIZI},1.20)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={kare_sayisi}:s={GENISLIK}x{YUKSEKLIK}:fps={FPS},"
        f"format=yuv420p"
    )
    komut_calistir([
        "ffmpeg", "-y", "-loglevel", "warning",
        "-loop", "1", "-t", f"{her_gorsel_sure:.2f}", "-i", str(gorsel),
        "-vf", vf,
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
        str(parca)
    ], zaman_asimi=300)
    gorsel_klipleri.append(parca)
    log(f"Gorsel klibi hazirlandi: {i + 1}/{n} ({gorsel.name})")

# 3. Görselleri ve çoklu anlatıcı kliplerini birleştir
sahne_bloklari: list[Path] = []

if anlatici_sayisi == 0:
    gorsel_birlesik = CIKTI_KLASORU / "gorseller_birlesik.mp4"
    klipleri_gecis_ile_birlestir(gorsel_klipleri, gorsel_birlesik, GECIS_SURESI, GECIS_EFEKTI)
    sahne_bloklari.append(gorsel_birlesik)
elif anlatici_sayisi == 1:
    giris_klibi = anlatici_klibi_hazirla(anlatici_klipleri[0], PARCA_KLASORU / "anlatici_giris.mp4", her_kesit_sure)
    gorsel_birlesik = CIKTI_KLASORU / "gorseller_birlesik.mp4"
    klipleri_gecis_ile_birlestir(gorsel_klipleri, gorsel_birlesik, GECIS_SURESI, GECIS_EFEKTI)
    sahne_bloklari.extend([giris_klibi, gorsel_birlesik])
    if ANLATICI_SONDA_KULLAN:
        son_klibi = anlatici_klibi_hazirla(anlatici_klipleri[0], PARCA_KLASORU / "anlatici_son.mp4", her_kesit_sure)
        sahne_bloklari.append(son_klibi)
else:
    giris_klibi = anlatici_klibi_hazirla(anlatici_klipleri[0], PARCA_KLASORU / "anlatici_0.mp4", her_kesit_sure)
    sahne_bloklari.append(giris_klibi)

    ara_anlaticilar = anlatici_klipleri[1:]
    bolum_sayisi = len(ara_anlaticilar) + 1
    blok_boyutu = max(1, len(gorseller) // bolum_sayisi)

    for b_idx in range(bolum_sayisi):
        basla = b_idx * blok_boyutu
        bitir = len(gorseller) if b_idx == bolum_sayisi - 1 else (b_idx + 1) * blok_boyutu
        alt_gorseller = gorsel_klipleri[basla:bitir]
        if alt_gorseller:
            alt_birlesik = PARCA_KLASORU / f"gorsel_blok_{b_idx}.mp4"
            klipleri_gecis_ile_birlestir(alt_gorseller, alt_birlesik, GECIS_SURESI, GECIS_EFEKTI)
            sahne_bloklari.append(alt_birlesik)

        if b_idx < len(ara_anlaticilar):
            ara_klibi = anlatici_klibi_hazirla(
                ara_anlaticilar[b_idx],
                PARCA_KLASORU / f"anlatici_ara_{b_idx + 1}.mp4",
                her_kesit_sure
            )
            sahne_bloklari.append(ara_klibi)

    if ANLATICI_SONDA_KULLAN:
        son_klibi = anlatici_klibi_hazirla(
            anlatici_klipleri[-1],
            PARCA_KLASORU / "anlatici_son.mp4",
            her_kesit_sure
        )
        sahne_bloklari.append(son_klibi)

birlesik_video = CIKTI_KLASORU / "sessiz_video.mp4"
log("Tum sahne bloklari birlestiriliyor...")
klipleri_gecis_ile_birlestir(sahne_bloklari, birlesik_video, GECIS_SURESI, GECIS_EFEKTI)

# 4. Seslendirme + efektler + kısık fon müziğini birleştir
final_video = CIKTI_KLASORU / "hazir_video.mp4"
log("Seslendirme, efektler ve muzik birlestiriliyor...")

komut_ses = [
    "ffmpeg", "-y", "-loglevel", "warning",
    "-i", str(birlesik_video),
    "-i", str(ses_dosyasi),
]

giris_indeksi = 2
karisacak_kanallar = ["[ses_ana]"]
filtre_satirlari = ["[1:a]volume=1.0[ses_ana]"]

for zamani_sn, efekt_yolu in tetiklenecek_efektler:
    komut_ses += ["-i", str(efekt_yolu)]
    gecikme_ms = int(zamani_sn * 1000)
    etiket_adi = f"[efk_{giris_indeksi}]"
    filtre_satirlari.append(
        f"[{giris_indeksi}:a]volume={EFEKT_SES_SEVIYESI},adelay={gecikme_ms}|{gecikme_ms}{etiket_adi}"
    )
    karisacak_kanallar.append(etiket_adi)
    giris_indeksi += 1

if secilen_muzik and secilen_muzik.exists():
    komut_ses += ["-stream_loop", "-1", "-i", str(secilen_muzik)]
    filtre_satirlari.append(f"[{giris_indeksi}:a]volume={MUZIK_SES_SEVIYESI}[muzik]")
    karisacak_kanallar.append("[muzik]")

kanal_sayisi = len(karisacak_kanallar)
filtre_satirlari.append(
    f"{''.join(karisacak_kanallar)}amix=inputs={kanal_sayisi}:duration=first:dropout_transition=2[final_ses]"
)

komut_ses += [
    "-filter_complex", ";".join(filtre_satirlari),
    "-map", "0:v:0",
    "-map", "[final_ses]",
    "-c:v", "copy",
    "-c:a", "aac",
    "-b:a", "192k",
    "-shortest",
    str(final_video)
]

komut_calistir(komut_ses, zaman_asimi=300)

# 5. Beğenip listelediğin indirilen sesleri kalıcı klasörlere taşı
kalici_liste_dosyasi = MALZEME_KLASORU / "kalici_sesler.txt"
if kalici_liste_dosyasi.exists():
    istenen_adlar = {
        satir.strip().lower()
        for satir in kalici_liste_dosyasi.read_text(encoding="utf-8").splitlines()
        if satir.strip() and not satir.strip().startswith("#")
    }

    for indirilen in INDIRILEN_KLASOR.glob("*.mp3"):
        kisa_ad = indirilen.stem.lower()
        if kisa_ad in istenen_adlar:
            if kisa_ad.startswith("muzik_"):
                temiz_ad = kisa_ad.removeprefix("muzik_")
                hedef_klasor = MUZIK_KLASORU
            elif kisa_ad.startswith("efekt_"):
                temiz_ad = kisa_ad.removeprefix("efekt_")
                hedef_klasor = EFEKT_KLASORU
            else:
                temiz_ad = kisa_ad
                hedef_klasor = EFEKT_KLASORU

            hedef_klasor.mkdir(parents=True, exist_ok=True)
            hedef_dosya = hedef_klasor / f"{temiz_ad}.mp3"
            if not hedef_dosya.exists():
                hedef_dosya.write_bytes(indirilen.read_bytes())
                log(f"Kalici klasore tasindi: {hedef_dosya}")

log(f"Video hazir: {final_video}")
