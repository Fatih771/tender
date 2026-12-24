"""SAM.gov ihale duyurularını ham haliyle veri/sam.jsonl.gz dosyasında saklar."""
import datetime as dt
import gzip
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

ADRES = "https://api.sam.gov/opportunities/v2/search"
DOSYA = "veri/sam.jsonl.gz"
SAYFA_BOYU = 1000
GUN_SINIRI = 30      # bundan eski çekilen kayıtlar silinir
BEKLEME = 5          # iki istek arası saniye
EPOSTA = re.compile(r"(mailto:)?[\w.+-]+@[\w-]+(\.[\w-]+)+")
TELEFON = re.compile(r"(?<![\w-])(\+?1[\s.-]?)?(\(\d{3}\)\s?|\d{3}[\s.-])\d{3}[\s.-]\d{4}(?![\w-])")
ALANLAR = [
    "noticeId", "solicitationNumber", "title", "type", "baseType", "postedDate",
    "responseDeadLine", "reponseDeadLine", "active", "fullParentPathName",
    "naicsCode", "classificationCode", "typeOfSetAside", "typeOfSetAsideDescription",
    "uiLink", "resourceLinks", "additionalInfoLink", "description",
]


def anahtarsiz(link):
    """Bağlantıdaki api_key parametresini kaldırır."""
    p = urllib.parse.urlsplit(link)
    sorgu = [(a, d) for a, d in urllib.parse.parse_qsl(p.query, keep_blank_values=True) if a.lower() != "api_key"]
    return urllib.parse.urlunsplit(p._replace(query=urllib.parse.urlencode(sorgu)))


def temizle(deger):
    if isinstance(deger, str):
        if deger.startswith("http"):
            deger = anahtarsiz(deger)
        return EPOSTA.sub("[silindi]", deger)
    if isinstance(deger, list):
        return [temizle(d) for d in deger]
    return deger


def ham_alanlar(k):
    ham = {a: temizle(k[a]) for a in ALANLAR if k.get(a) not in (None, "", [])}
    if "title" in ham:
        ham["title"] = TELEFON.sub("[silindi]", ham["title"])
    yer = k.get("placeOfPerformance") or {}
    ozet = {}
    for a in ("city", "state", "country"):
        d = yer.get(a)
        ad = (d.get("name") or d.get("code")) if isinstance(d, dict) else d
        if ad:
            ozet[a] = temizle(ad)
    if ozet:
        ham["placeOfPerformance"] = ozet
    return ham


def sayfa_cek(anahtar, bas, bit, offset):
    sorgu = urllib.parse.urlencode({"api_key": anahtar, "postedFrom": bas, "postedTo": bit,
                                    "limit": SAYFA_BOYU, "offset": offset})
    try:
        with urllib.request.urlopen(f"{ADRES}?{sorgu}", timeout=60) as cevap:
            return json.load(cevap)
    except urllib.error.HTTPError as h:
        govde = h.read().decode("utf-8", "replace")[:300].replace(anahtar, "***")
        print(f"SAM.gov hata kodu {h.code}: {govde}")
    except Exception as h:  # adres anahtar içerdiği için hata metni yazdırılmaz
        print(f"Bağlantı hatası: {type(h).__name__}")
    return None


def oku():
    if not os.path.exists(DOSYA):
        return {}
    with gzip.open(DOSYA, "rt", encoding="utf-8") as f:
        kayitlar = [json.loads(s) for s in f if s.strip()]
    return {k["kimlik"]: k for k in kayitlar}


def yaz(kayitlar):
    os.makedirs("veri", exist_ok=True)
    with gzip.open(DOSYA, "wt", encoding="utf-8") as f:
        for k in kayitlar.values():
            f.write(json.dumps(k, ensure_ascii=False, separators=(",", ":")) + "\n")


def main():
    anahtar = os.environ.get("SAM_API_KEY", "").strip()
    if not anahtar:
        sys.exit("SAM_API_KEY yok. Settings > Secrets and variables > Actions bölümüne ekleyin.")
    en_cok = max(1, min(int(os.environ.get("SAYFA") or 3), 3))
    simdi = dt.datetime.now(dt.timezone.utc)
    bas = (simdi - dt.timedelta(days=1)).strftime("%m/%d/%Y")
    bit = simdi.strftime("%m/%d/%Y")

    kayitlar = oku()
    sinir = (simdi - dt.timedelta(days=GUN_SINIRI)).isoformat(timespec="seconds")
    eski = [k for k, v in kayitlar.items() if v["cekilme"] < sinir]
    for k in eski:
        del kayitlar[k]

    yeni = degisen = alinan = 0
    gorulen, carpan = set(), 1
    for sayfa in range(en_cok):
        if sayfa:
            time.sleep(BEKLEME)
        cevap = sayfa_cek(anahtar, bas, bit, sayfa * carpan)
        if cevap is None:
            if sayfa == 0:
                sys.exit(1)
            break
        liste = cevap.get("opportunitiesData") or []
        kimlikler = {k.get("noticeId") for k in liste}
        # offset sayfa numarası değil kayıt sırasıysa sonraki isteklerde düzelt
        if sayfa == 1 and len(kimlikler & gorulen) > len(kimlikler) / 2:
            carpan = SAYFA_BOYU
        gorulen |= kimlikler
        alinan += len(liste)
        for k in liste:
            kimlik = k.get("noticeId")
            if not kimlik:
                continue
            ham = ham_alanlar(k)
            onceki = kayitlar.get(kimlik)
            if onceki and onceki["ham"] == ham:
                continue
            degisen += bool(onceki)
            yeni += not onceki
            kayitlar[kimlik] = {"kaynak": "sam.gov", "kimlik": kimlik,
                                "cekilme": simdi.isoformat(timespec="seconds"),
                                "baglanti": ham.get("uiLink", ""), "ham": ham}
        toplam = cevap.get("totalRecords", 0)
        print(f"Sayfa {sayfa + 1}: {len(liste)} kayıt (toplam {toplam})")
        if len(liste) < SAYFA_BOYU or len(gorulen) >= toplam:
            break

    yaz(kayitlar)
    print(f"Alınan {alinan}, yeni {yeni}, değişen {degisen}, silinen {len(eski)}, dosyada {len(kayitlar)}")


if __name__ == "__main__":
    main()
