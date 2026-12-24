"""TED (AB ihale) duyurularını ham haliyle veri/ted.jsonl.gz dosyasında saklar."""
import datetime as dt
import json
import os
import sys
import time
import urllib.error
import urllib.request

import sam

ADRES = "https://api.ted.europa.eu/v3/notices/search"
DOSYA = "veri/ted.jsonl.gz"
EN_COK_ISTEK = 60
BEKLEME = 6          # iki istek arası saniye
# İletişim bilgisi içeren alan istenmez.
ALANLAR = [
    "publication-number", "publication-date", "notice-type", "notice-title",
    "buyer-name", "buyer-country", "classification-cpv", "place-of-performance",
    "deadline-receipt-tender-date-lot",
]


def tek_dil(deger):
    """Çok dilli alandan İngilizceyi, yoksa ilk dili alır."""
    if isinstance(deger, dict):
        deger = deger.get("eng") or next(iter(deger.values()), None)
    if isinstance(deger, list) and len(deger) == 1:
        deger = deger[0]
    return deger


def ham_alanlar(k):
    ham = {}
    for a in ALANLAR:
        d = k.get(a)
        if a in ("notice-title", "buyer-name"):
            d = tek_dil(d)
        if isinstance(d, list):
            d = list(dict.fromkeys(d))
        if d not in (None, "", []):
            ham[a] = sam.temizle(d)
    for a in ("notice-title", "buyer-name"):
        if isinstance(ham.get(a), str):
            ham[a] = sam.TELEFON.sub("[silindi]", ham[a])
    return ham


def sayfa_cek(sorgu, isaret):
    govde = {"query": sorgu, "fields": ALANLAR, "limit": 250, "scope": "ALL",
             "paginationMode": "ITERATION"}
    if isaret:
        govde["iterationNextToken"] = isaret
    istek = urllib.request.Request(ADRES, data=json.dumps(govde).encode(), headers={
        "Content-Type": "application/json", "Accept": "application/json",
        "User-Agent": "tender (github.com/Fatih771/tender)"})
    for deneme in range(3):
        try:
            with urllib.request.urlopen(istek, timeout=60) as cevap:
                return json.load(cevap)
        except urllib.error.HTTPError as h:
            print(f"TED hata kodu {h.code} (deneme {deneme + 1})")
            if h.code != 429 or deneme == 2:
                return None
            sure = h.headers.get("Retry-After") or ""
            time.sleep(min(int(sure), 180) if sure.isdigit() else 60)
        except Exception as h:
            print(f"Bağlantı hatası: {type(h).__name__}")
            return None
    return None


def main():
    en_cok = max(1, min(int(os.environ.get("SAYFA") or EN_COK_ISTEK), EN_COK_ISTEK))
    simdi = dt.datetime.now(dt.timezone.utc)
    sorgu = f"publication-date>={(simdi - dt.timedelta(days=1)):%Y%m%d}"

    sam.DOSYA = DOSYA
    kayitlar = sam.oku()
    sinir = (simdi - dt.timedelta(days=sam.GUN_SINIRI)).isoformat(timespec="seconds")
    eski = [k for k, v in kayitlar.items() if v["cekilme"] < sinir]
    for k in eski:
        del kayitlar[k]

    yeni = degisen = alinan = 0
    isaret = None
    for sayfa in range(en_cok):
        if sayfa:
            time.sleep(BEKLEME)
        cevap = sayfa_cek(sorgu, isaret)
        if cevap is None:
            if sayfa == 0:
                sys.exit(1)
            break
        liste = cevap.get("notices") or []
        alinan += len(liste)
        for k in liste:
            kimlik = k.get("publication-number")
            if not kimlik:
                continue
            ham = ham_alanlar(k)
            onceki = kayitlar.get(kimlik)
            if onceki and onceki["ham"] == ham:
                continue
            degisen += bool(onceki)
            yeni += not onceki
            kayitlar[kimlik] = {"kaynak": "ted.europa.eu", "kimlik": kimlik,
                                "cekilme": simdi.isoformat(timespec="seconds"),
                                "baglanti": f"https://ted.europa.eu/en/notice/-/detail/{kimlik}",
                                "ham": ham}
        print(f"İstek {sayfa + 1}: {len(liste)} kayıt (toplam {cevap.get('totalNoticeCount')})")
        isaret = cevap.get("iterationNextToken")
        if not isaret or len(liste) < 250:
            break

    sam.yaz(kayitlar)
    print(f"Alınan {alinan}, yeni {yeni}, değişen {degisen}, silinen {len(eski)}, dosyada {len(kayitlar)}")


if __name__ == "__main__":
    main()
