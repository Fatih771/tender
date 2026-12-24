"""Grants.gov açık hibelerini günlük XML dökümünden alır, veri/grants.jsonl.gz dosyasında saklar."""
import datetime as dt
import sys
import tempfile
import urllib.request
import xml.etree.ElementTree as ET
import zipfile

import sam

ADRES = "https://prod-grants-gov-chatbot.s3.amazonaws.com/extracts/GrantsDBExtract{:%Y%m%d}v2.zip"
DOSYA = "veri/grants.jsonl.gz"
# İletişim alanları (GrantorContact...) alınmaz.
ALANLAR = [
    "OpportunityID", "OpportunityNumber", "OpportunityTitle", "OpportunityCategory",
    "FundingInstrumentType", "CategoryOfFundingActivity", "CFDANumbers", "EligibleApplicants",
    "AgencyCode", "AgencyName", "PostDate", "CloseDate", "LastUpdatedDate", "AwardCeiling",
    "AwardFloor", "EstimatedTotalProgramFunding", "ExpectedNumberOfAwards",
    "AdditionalInformationURL", "Description",
]
ACIKLAMA_SINIRI = 1500


def tarih(metin):
    try:
        return dt.datetime.strptime(metin, "%m%d%Y").date()
    except (TypeError, ValueError):
        return None


def acik_mi(ham, bugun):
    """Kapanış tarihi geçmemişse, tarihi yoksa son bir yılda güncellenmişse açık sayılır."""
    kapanis = tarih(ham.get("CloseDate"))
    if kapanis:
        return kapanis >= bugun
    guncel = tarih(ham.get("LastUpdatedDate"))
    return bool(guncel) and (bugun - guncel).days <= 365


def ham_alanlar(oge):
    ham = {}
    for alt in oge:
        ad = alt.tag.rsplit("}", 1)[-1]
        metin = (alt.text or "").strip()
        if ad not in ALANLAR or not metin:
            continue
        if ad in ("OpportunityTitle", "Description"):
            metin = sam.TELEFON.sub("[silindi]", metin)
        metin = sam.temizle(metin)
        if ad == "Description":
            metin = metin[:ACIKLAMA_SINIRI]
        if ad in ham:  # birden çok değer alan alanlar
            ham[ad] = (ham[ad] if isinstance(ham[ad], list) else [ham[ad]]) + [metin]
        else:
            ham[ad] = metin
    return ham


def oku_xml(dosya, bugun):
    olaylar = ET.iterparse(dosya, events=("start", "end"))
    _, kok = next(olaylar)
    for olay, oge in olaylar:
        if olay != "end" or not oge.tag.rsplit("}", 1)[-1].startswith("OpportunitySynopsisDetail"):
            continue
        ham = ham_alanlar(oge)
        kok.clear()
        if ham.get("OpportunityID") and acik_mi(ham, bugun):
            yield ham


def indir(bugun):
    for gun in range(3):  # bugünün dökümü henüz yoksa dünküne bak
        adres = ADRES.format(bugun - dt.timedelta(days=gun))
        try:
            istek = urllib.request.Request(adres, headers={"User-Agent": "tender (github.com/Fatih771/tender)"})
            with urllib.request.urlopen(istek, timeout=120) as cevap:
                gecici = tempfile.TemporaryFile()
                while parca := cevap.read(1 << 20):
                    gecici.write(parca)
                return gecici
        except Exception as h:
            print(f"Döküm alınamadı ({adres.rsplit('/', 1)[-1]}): {type(h).__name__}")
    return None


def main():
    simdi = dt.datetime.now(dt.timezone.utc)
    sam.DOSYA = DOSYA
    kayitlar = sam.oku()
    zip_dosyasi = indir(simdi.date())
    if zip_dosyasi is None:
        sys.exit(1)

    sinir = (simdi - dt.timedelta(days=sam.GUN_SINIRI)).isoformat(timespec="seconds")
    yeni_liste = {}
    with zipfile.ZipFile(zip_dosyasi) as z, z.open(z.namelist()[0]) as xml:
        for ham in oku_xml(xml, simdi.date()):
            kimlik = ham["OpportunityID"]
            onceki = kayitlar.get(kimlik)
            if onceki and onceki["ham"] == ham and onceki["cekilme"] >= sinir:
                yeni_liste[kimlik] = onceki
                continue
            yeni_liste[kimlik] = {"kaynak": "grants.gov", "kimlik": kimlik,
                                  "cekilme": simdi.isoformat(timespec="seconds"),
                                  "baglanti": f"https://www.grants.gov/search-results-detail/{kimlik}",
                                  "ham": ham}
    if not yeni_liste:
        sys.exit("Dökümde açık hibe bulunamadı; eski dosya korunuyor.")
    sam.yaz(yeni_liste)
    print(f"Açık hibe {len(yeni_liste)}, yeni {len(yeni_liste.keys() - kayitlar.keys())}, "
          f"çıkan {len(kayitlar.keys() - yeni_liste.keys())}")


if __name__ == "__main__":
    main()
