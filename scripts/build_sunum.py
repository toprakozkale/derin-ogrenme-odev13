"""10 dakikalık sunumu üretir: rapor/sunum.pptx (düzenlenebilir PowerPoint, konuşmacı notlarıyla).

İki raporu birlikte anlatır (sınıflandırma + bölütleme), ağırlık bölütlemededir. Sunumdaki HER SAYI raporlarla aynı
kaynaklardan (runs/cls, runs/seg, data/derived/summary.json, docs/roboflow) okunur — elle sayı yazılmaz.
Sunuma özel şekiller rapor/figures/sunum/ altına çizilir; rapordaki şekillerden bazıları kırpılarak büyütülür.

    .venv/bin/python scripts/build_sunum.py          # → rapor/sunum.pptx
    .venv/bin/python scripts/build_sunum.py --pdf    # + PowerPoint ile rapor/sunum.pdf (macOS, PowerPoint gerekir)
                                                     #   ve konuşmacı notları rapor/sunum_notlar.pdf (build_sunum_notlar.py)

Örnek tahmin slaytı yalnız val ile seçilen iki koşunun test tahminleri (runs/seg/preds/*_test.json.gz, Drive'dan) yerelde
varsa eklenir.
"""
from __future__ import annotations

import json
import math
import re
import subprocess
import sys
import time
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib import font_manager  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402
from pptx import Presentation  # noqa: E402
from pptx.dml.color import RGBColor  # noqa: E402
from pptx.enum.shapes import MSO_SHAPE  # noqa: E402
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN  # noqa: E402
from pptx.oxml.ns import qn  # noqa: E402
from pptx.util import Inches, Pt  # noqa: E402
from scipy.stats import wilcoxon  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src import config as C  # noqa: E402
from src import seg  # noqa: E402
from src.dataset import load_record  # noqa: E402

FIG = ROOT / "rapor" / "figures"
SFIG = FIG / "sunum"
SFIG.mkdir(parents=True, exist_ok=True)
OUT = ROOT / "rapor" / "sunum.pptx"

YAZAR, OGRENCI_NO = "Toprak Özkale", "250401006"
KURUM = "Iğdır Üniversitesi, Lisansüstü Eğitim Enstitüsü"
DERS = "Derin Öğrenme-Sinir Ağları"
HOCA = "Doç. Dr. Gültekin Işık"
KISA_BASLIK = "Çilek Hastalığı: Sınıflandırma ve Bölütleme"

# ---------------------------------------------------------------- biçim
BG, NAVY, TEXT, MUTED = "F6F7F4", "14233F", "3D4A5C", "7A8597"
ACC, ACC_D, ACC_Z = "D2473A", "A8322A", "FBE4E0"      # çilek kırmızısı
BLUE, GRI_Z, BEYAZ = "2F6FB0", "ECEFF3", "FFFFFF"
FONT = "Aptos"
COL = {"yolo26n-seg": "#2a78d6", "yolo26s-seg": "#eb6834", "rfdetr-seg-small": "#1f9e6e"}
AD = {"yolo26n-seg": "YOLO26n-seg", "yolo26s-seg": "YOLO26s-seg", "rfdetr-seg-small": "RF-DETR Seg S"}
KISA = {"yolo26n-seg": "YOLO26n", "yolo26s-seg": "YOLO26s", "rfdetr-seg-small": "RF-DETR"}
SHORT = {"Angular Leafspot": "Ang. Leafspot", "Anthracnose Fruit Rot": "Anthracnose", "Blossom Blight": "Blossom Bl.",
         "Gray Mold": "Gray Mold", "Leaf Spot": "Leaf Spot", "Powdery Mildew Fruit": "PM Fruit", "Powdery Mildew Leaf": "PM Leaf"}
UZUN = {v: k for k, v in SHORT.items()}
SOZ = {"Angular Leafspot": "köşeli yaprak lekesi", "Anthracnose Fruit Rot": "antraknoz", "Blossom Blight": "çiçek yanıklığı",
       "Gray Mold": "kurşuni küf", "Leaf Spot": "yaprak lekesi", "Powdery Mildew Fruit": "meyve küllemesi",
       "Powdery Mildew Leaf": "yaprak küllemesi"}   # konuşmacı notlarında sesli okunacak adlar
PAL = np.array([[230, 159, 0], [86, 180, 233], [0, 158, 115], [117, 72, 178], [0, 114, 178], [213, 94, 0], [204, 121, 167]])

# Matplotlib: sunumla aynı yazı tipi (PowerPoint'in kendi Aptos'u varsa)
_DF = Path("/Applications/Microsoft PowerPoint.app/Contents/Resources/DFonts")
if (_DF / "Aptos.ttf").exists():
    for f in ("Aptos.ttf", "Aptos-Bold.ttf", "Aptos-SemiBold.ttf"):
        font_manager.fontManager.addfont(str(_DF / f))
    plt.rcParams["font.family"] = "Aptos"
plt.rcParams.update({"font.size": 12, "axes.titlesize": 13, "axes.titleweight": "bold", "axes.edgecolor": "#9aa3b0",
                     "axes.labelcolor": "#3D4A5C", "xtick.color": "#3D4A5C", "ytick.color": "#3D4A5C",
                     "text.color": "#14233F", "savefig.facecolor": "white"})


def f(x: float, d: int = 3) -> str:
    return f"{x:.{d}f}".replace(".", ",")


def pct(x: float, d: int = 1) -> str:
    return "%" + f(100 * x, d)


def yuzde(x: float, d: int = 1) -> str:
    return "yüzde " + f(100 * x, d)


def n(x) -> str:
    return f"{int(x):,}".replace(",", ".")


def ms(m: float, s: float, d: int = 3) -> str:
    return f"{f(m, d)} ± {f(s, d)}"


def ust10(p: float) -> str:
    k = int(np.floor(np.log10(p))) + 1
    return "10" + str(k).translate(str.maketrans("-0123456789", "⁻⁰¹²³⁴⁵⁶⁷⁸⁹"))


# ---------------------------------------------------------------- veriler
S = json.load(open(ROOT / "data/derived/summary.json"))
RF = json.load(open(ROOT / "docs/roboflow/roboflow_summary.json"))
st, dup, rt = S["stats"], S["duplicates"], S["roundtrip"]

cres = pd.read_csv(ROOT / "runs/cls/results.csv")
cpc = pd.read_csv(ROOT / "runs/cls/per_class.csv").merge(cres[["kosu", "model", "imgsz"]].drop_duplicates(), on="kosu")
ceff = pd.read_csv(ROOT / "runs/cls/efficiency.csv")
mcn = pd.read_csv(ROOT / "runs/cls/mcnemar.csv")
cgk = pd.read_csv(ROOT / "runs/cls/grup_karisma.csv", index_col=0)
cw10 = pd.read_csv(ROOT / "runs/cls/worst10.csv")
CLS_KOSUL = [("yolo26n-cls", 224, "YOLO26n-cls · 224"), ("yolo26s-cls", 224, "YOLO26s-cls · 224"),
             ("yolo26n-cls", 384, "YOLO26n-cls · 384")]


def cagg(model, imgsz, col, alt="tum_test"):
    v = cres[(cres.model == model) & (cres.imgsz == imgsz) & (cres.alt_kume == alt)][col]
    assert len(v) == 3, (model, imgsz, col)
    return float(v.mean()), float(v.std(ddof=1))


def cf1(model, imgsz, sinif):
    v = cpc[(cpc.model == model) & (cpc.imgsz == imgsz) & (cpc.alt_kume == "tum_test") & (cpc.sinif == sinif)].f1
    assert len(v) == 3
    return float(v.mean())


def cparam(model):
    return float(ceff[ceff.model == model].parametre.iloc[0])


cls_epoch_m = {m: [len(pd.read_csv(p)) for p in sorted((ROOT / "runs/cls/train").glob(f"*_{m}_*/results.csv"))]
               for m in ("yolo26n-cls", "yolo26s-cls")}
assert len(cls_epoch_m["yolo26n-cls"]) == 6 and len(cls_epoch_m["yolo26s-cls"]) == 3

# CLS karmaşıklık (nano-224, 3 tohum toplamı) → PM Fruit satırı
cm_cls = np.zeros((7, 7), int)
for p in sorted((ROOT / "runs/cls/preds").glob("ana_yolo26n-cls_im224_s*_test.csv")):
    d = pd.read_csv(p)
    np.add.at(cm_cls, (d.y_true.to_numpy(), d.y_pred.to_numpy()), 1)
i_pmf, i_gm = C.CLASSES.index("Powdery Mildew Fruit"), C.CLASSES.index("Gray Mold")
pmf_gm = cm_cls[i_pmf, i_gm] / cm_cls[i_pmf].sum()

sres = pd.read_csv(ROOT / "runs/seg/results.csv")
spc = pd.read_csv(ROOT / "runs/seg/per_class.csv").merge(sres[["kosu", "model"]].drop_duplicates(), on="kosu")
seff = pd.read_csv(ROOT / "runs/seg/efficiency.csv").set_index("model")
sgk = pd.read_csv(ROOT / "runs/seg/grup_karisma.csv", index_col=0)
sw10 = pd.read_csv(ROOT / "runs/seg/worst10.csv")
SS = json.load(open(ROOT / "runs/seg/summary.json"))
MODELLER = ["yolo26n-seg", "yolo26s-seg", "rfdetr-seg-small"]
YN, YS, RD = MODELLER
RUNS = {m: [s for s in seg.MAIN_RUNS if s.model == m] for m in MODELLER}


def sagg(m, col, alt="tum_test"):
    v = sres[(sres.model == m) & (sres.alt_kume == alt)][col]
    assert len(v) == 3, (m, col)
    return float(v.mean()), float(v.std(ddof=1))


def spcm(m, sinif, col):
    v = spc[(spc.model == m) & (spc.alt_kume == "tum_test") & (spc.sinif == sinif)][col]
    assert len(v) == 3
    return float(v.mean())


seg_epoch = {m: [len(seg.train_log(s)) for s in RUNS[m]] for m in MODELLER}
eslik = []
for sd in (0, 1, 2):
    y = seg.load_per_image(next(s for s in RUNS[YS] if s.seed == sd))
    r = seg.load_per_image(next(s for s in RUNS[RD] if s.seed == sd))
    mm = y.merge(r, on="image_id", suffixes=("_y", "_r"))
    eslik.append(dict(r_iyi=int((mm.iou_goruntu_r > mm.iou_goruntu_y).sum()),
                      y_iyi=int((mm.iou_goruntu_y > mm.iou_goruntu_r).sum()), p=wilcoxon(mm.iou_goruntu_r, mm.iou_goruntu_y).pvalue))
eslik = pd.DataFrame(eslik)
ins = {}
for m in MODELLER:
    cm = sum(seg.load_instance_confusion(s) for s in RUNS[m])
    es = cm[:7, :7].sum()
    ins[m] = dict(gercek=int(cm[:7].sum()), eslesen=int(es), kacirilan=int(cm[:7, 7].sum()), fazladan=int(cm[7, :7].sum()),
                  dogru=float(np.trace(cm[:7, :7]) / es))
per_img = {m: pd.concat([seg.load_per_image(s) for s in RUNS[m]]) for m in MODELLER}
SEC_Y, SEC_R = SS["secilen_yolo_val"], SS["secilen_rfdetr_val"]

mN, mS, mR = (sagg(m, "mask_map50_95") for m in MODELLER)
iN, iS, iR = (sagg(m, "miou") for m in MODELLER)
dN, dS, dR = (sagg(m, "mdice") for m in MODELLER)
hiz_kat = seff.loc[RD, "ms_uctan_uca"] / seff.loc[YS, "ms_uctan_uca"]
par_kat = seff.loc[RD, "parametre"] / seff.loc[YS, "parametre"]
nN, nS, nR = (cagg(*k[:2], "accuracy") for k in CLS_KOSUL)
kacir_r, kacir_n = ins[RD]["kacirilan"] / ins[RD]["gercek"], ins[YN]["kacirilan"] / ins[YN]["gercek"]

# Rapor metinleriyle tutarlılık (rapor betiklerindeki iddialar)
assert mR[0] > mS[0] > mN[0] and iR[0] > iS[0] > iN[0] and (eslik.p < 1e-13).all()
assert nR[0] > nN[0] > nS[0] and mcn.p_degeri.min() < 0.01 and sorted(mcn.p_degeri)[1] == 1.0


# ================================================================ şekiller
def _kaydet(fig, ad, foto=False):
    """Grafikler PNG; fotoğraf ağırlıklı şekiller JPEG (sunum ve PDF küçük kalsın)."""
    p = SFIG / f"{ad}.{'jpg' if foto else 'png'}"
    fig.savefig(p, dpi=220, bbox_inches="tight", **({"pil_kwargs": {"quality": 88}} if foto else {}))
    plt.close(fig)
    return p


def _virgul(ax, d=1, x=False):
    ax.yaxis.set_major_formatter(lambda v, _: f"{v:.{d}f}".replace(".", ","))
    if x:
        ax.xaxis.set_major_formatter(lambda v, _: f"{v:.0f}")


def _eksen(ax):
    _virgul(ax)
    ax.spines[["top", "right"]].set_visible(False)
    ax.grid(axis="y", alpha=.25)


def sekil_cls_f1():
    fig, ax = plt.subplots(figsize=(11.2, 3.6))
    renk = ["#2a78d6", "#eb6834", "#14233F"]
    w = 0.26
    for j, (m, im, ad) in enumerate(CLS_KOSUL):
        v = [cf1(m, im, c) for c in C.CLASSES]
        b = ax.bar(np.arange(7) + (j - 1) * w, v, w, color=renk[j], label=ad)
        if j == 2:
            ax.bar_label(b, labels=[f(x, 2) for x in v], fontsize=9, padding=2, color="#14233F")
    ax.set_xticks(range(7), [SHORT[c] for c in C.CLASSES])
    ax.set_ylim(0, 1.1); ax.set_ylabel("F1 (tüm test, 3 tohum ort.)")
    ax.legend(frameon=False, ncol=3, loc="upper center", bbox_to_anchor=(0.5, 1.15), fontsize=11)
    _eksen(ax)
    return _kaydet(fig, "cls_sinif_f1")


def sekil_seg_olcutler():
    fig, ax = plt.subplots(figsize=(6.6, 4.0))
    olc = [("mask_map50", "mAP50"), ("mask_map50_95", "mAP50-95"), ("miou", "mIoU"), ("mdice", "Dice")]
    w = 0.26
    for j, m in enumerate(MODELLER):
        mu = [sagg(m, c)[0] for c, _ in olc]
        sd = [sagg(m, c)[1] for c, _ in olc]
        b = ax.bar(np.arange(4) + (j - 1) * w, mu, w, yerr=sd, capsize=3, color=COL[m], label=AD[m],
                   error_kw=dict(ecolor="#14233F", lw=1))
        ax.bar_label(b, labels=[f(x, 2) for x in mu], fontsize=8.5, padding=3)
    ax.set_xticks(range(4), [a for _, a in olc]); ax.set_ylim(0, 1.05)
    ax.set_ylabel("test skoru (3 tohum ort. ± std)")
    ax.legend(frameon=False, fontsize=10, ncol=3, loc="upper center", bbox_to_anchor=(0.5, 1.13))
    _eksen(ax)
    return _kaydet(fig, "seg_olcutler")


DILIM = [(0, 0, "0\n(hiç)"), (0, .5, "0–0,5"), (.5, .75, "0,5–0,75"), (.75, .9, "0,75–0,9"), (.9, 1.01, "≥ 0,9")]


def iou_dilim(m):
    v = per_img[m].iou_goruntu.to_numpy()
    out = [(v == 0).mean()]
    out += [((v > lo) & (v < hi)).mean() if lo == 0 else ((v >= lo) & (v < hi)).mean() for lo, hi, _ in DILIM[1:]]
    return out


def sekil_seg_iou_dagilim():
    fig, ax = plt.subplots(figsize=(6.6, 4.0))
    w = 0.26
    for j, m in enumerate(MODELLER):
        v = iou_dilim(m)
        b = ax.bar(np.arange(5) + (j - 1) * w, v, w, color=COL[m], label=AD[m])
        ax.bar_label(b, labels=[f"%{100 * x:.0f}" for x in v], fontsize=8.5, padding=2)
    ax.set_xticks(range(5), [a for *_, a in DILIM]); ax.set_xlabel("görüntü başına IoU")
    ax.legend(frameon=False, fontsize=10, ncol=3, loc="upper center", bbox_to_anchor=(0.5, 1.13))
    _eksen(ax)
    ax.set_ylabel("test görüntülerinin payı"); ax.yaxis.set_major_formatter(lambda x, _: f"%{100 * x:.0f}")
    return _kaydet(fig, "seg_iou_dagilim")


def sekil_seg_hiz():
    t = sres[sres.alt_kume == "tum_test"].groupby("model")["mask_map50_95"].agg(["mean", "std"]).join(
        seff[["ms_uctan_uca", "parametre", "gpu_bellek_mb"]])
    fig, ax = plt.subplots(figsize=(5.6, 4.0))
    for m, r in t.loc[MODELLER].iterrows():
        ax.errorbar(r.ms_uctan_uca, r["mean"], yerr=r["std"], fmt="o", ms=6 + r.parametre / 2.5e6, color=COL[m],
                    capsize=3, mec="#14233F", mew=.6)
        ax.annotate(f"{AD[m]}\n{f(r.parametre / 1e6, 1)} M param. · {r.gpu_bellek_mb:.0f} MB",
                    (r.ms_uctan_uca, r["mean"]), textcoords="offset points",
                    xytext=(-150, -6) if m == RD else (14, -8 if m == YN else 4), fontsize=10)
    ax.set_xlim(0, t.ms_uctan_uca.max() * 1.15); ax.set_ylim(.57, .72)
    ax.set_xlabel("uçtan uca süre (ms/görüntü, T4, batch 1)"); ax.set_ylabel("maske mAP50-95 (tüm test)"); _virgul(ax, 2)
    ax.grid(alpha=.25); ax.spines[["top", "right"]].set_visible(False)
    return _kaydet(fig, "seg_dogruluk_hiz")


def sekil_seg_egri():
    fig, ax = plt.subplots(figsize=(5.6, 4.0))
    for m in MODELLER:
        for k, s in enumerate(RUNS[m]):
            log = seg.train_log(s)
            ax.plot(log["epoch"], log["val_mask_map50_95"], color=COL[m], lw=1.5, alpha=.85, label=AD[m] if k == 0 else None)
    ax.set_xlabel("epoch"); ax.set_ylabel("doğrulama maske mAP50-95"); _virgul(ax)
    ax.legend(frameon=False, fontsize=10, loc="lower right")
    ax.grid(alpha=.25); ax.spines[["top", "right"]].set_visible(False)
    return _kaydet(fig, "seg_val_egri")


def sekil_seg_sinif():
    fig, ax = plt.subplots(figsize=(11.2, 3.5))
    w = 0.26
    for j, m in enumerate(MODELLER):
        v = [spcm(m, c, "iou") for c in C.CLASSES]
        b = ax.bar(np.arange(7) + (j - 1) * w, v, w, color=COL[m], label=AD[m])
        if m == RD:
            ax.bar_label(b, labels=[f(x, 2) for x in v], fontsize=9, padding=2)
    ax.set_xticks(range(7), [SHORT[c] for c in C.CLASSES]); ax.set_ylim(0, 1.05)
    ax.set_ylabel("piksel IoU (tüm test)")
    ax.legend(frameon=False, ncol=3, loc="upper center", bbox_to_anchor=(0.5, 1.15), fontsize=11)
    _eksen(ax)
    return _kaydet(fig, "seg_sinif_iou")


def sekil_matris(cm, ad, baslik, ek_satir=None, ek_sutun=None):
    """Sunum için büyük yazılı, satır normalize karmaşıklık matrisi (yalnız oranlar, sıfırlar boş)."""
    from matplotlib.colors import LinearSegmentedColormap
    mavi = LinearSegmentedColormap.from_list("seq", ["#f7f6f2", "#cde2fb", "#86b6ef", "#3987e5", "#1c5cab", "#0d366b"])
    cmn = cm / np.clip(cm.sum(1, keepdims=True), 1, None)
    fig, ax = plt.subplots(figsize=(4.7, 4.3))
    ax.imshow(cmn, cmap=mavi, vmin=0, vmax=1)
    for i in range(cm.shape[0]):
        for j in range(cm.shape[1]):
            if cm[i, j] and cmn[i, j] >= .005:
                ax.text(j, i, f(cmn[i, j], 2), ha="center", va="center", fontsize=9,
                        color="white" if cmn[i, j] > .55 else "#14233F")
    et = [SHORT[c] for c in C.CLASSES]
    ax.set_xticks(range(cm.shape[1]), et + ([ek_sutun] if ek_sutun else []), rotation=45, ha="right", fontsize=10)
    ax.set_yticks(range(cm.shape[0]), et + ([ek_satir] if ek_satir else []), fontsize=10)
    ax.set_xlabel("tahmin"); ax.set_ylabel("gerçek"); ax.set_title(baslik, fontsize=12)
    for sp in ax.spines.values():
        sp.set_visible(False)
    return _kaydet(fig, ad)


def _kirp(png, satirlar, sutunlar, ad):
    """Rapor şeklindeki ızgaradan tek tek görüntü karelerini keser (başlıklar sunumda yeniden yazılır)."""
    a = Image.open(FIG / png).convert("RGB")
    out = {}
    for i, (y0, y1) in enumerate(satirlar):
        for j, (x0, x1) in enumerate(sutunlar):
            p = SFIG / f"{ad}_{i}_{j}.jpg"
            a.crop((x0, y0, x1, y1)).save(p, quality=90)
            out[i, j] = p
    return out


def _bantlar(png, eksen, esik, alt=None):
    a = np.asarray(Image.open(FIG / png).convert("RGB")).astype(int)
    nw = np.abs(a - 255).sum(2) > 30
    if alt is not None:
        nw = nw[alt[0]:alt[1]]
    on = nw.mean(axis=eksen) > esik
    out, s = [], None
    for i, v in enumerate(on):
        if v and s is None:
            s = i
        if not v and s is not None:
            out.append((s, i)); s = None
    if s is not None:
        out.append((s, len(on)))
    return [b for b in out if b[1] - b[0] > 20]


def kareler(png, ad, n_sat, n_sut):
    sat = _bantlar(png, 1, .3)
    sut = _bantlar(png, 0, .6, alt=sat[0])
    boy = sat[0][1] - sat[0][0]
    sut = [(x0, x0 + boy) for x0, _ in sut][:n_sut]          # kareler kare (aynı en-boy)
    assert len(sat) == n_sat and len(sut) == n_sut, (png, sat, sut)
    return _kirp(png, sat, sut, ad)


def baslik_goruntusu(stem="gray_mold406", split="test", size=900):
    rec = load_record(C.RAW / split / f"{stem}.json", split)
    img = Image.open(rec.image_path).convert("RGB")
    sc = size / img.width
    img = img.resize((size, size))
    katman = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(katman)
    for inst in rec.instances:
        xy = [(x * sc, y * sc) for x, y in inst.points]
        d.polygon(xy, fill=(210, 71, 58, 95), outline=(255, 255, 255, 255), width=5)
    maskeli = Image.alpha_composite(img.convert("RGBA"), katman).convert("RGB")
    p1, p2 = SFIG / f"ornek_{stem}.jpg", SFIG / f"ornek_{stem}_maske.jpg"
    img.save(p1, quality=90); maskeli.save(p2, quality=90)
    return p1, p2, rec.instances[0].label


def sekil_ornek_tahminler():
    """Val ile seçilen YOLO26s ve RF-DETR'ın tipik test tahminleri (ham tahmin dosyaları yerelde varsa)."""
    ys, rs = seg.parse_run(SEC_Y), seg.parse_run(SEC_R)
    if not (seg.preds_path(ys, "test").exists() and seg.preds_path(rs, "test").exists()):
        return None
    thr = sres[sres.alt_kume == "tum_test"].set_index("kosu")["esik"].to_dict()
    py, pr = seg.load_per_image(ys).set_index("image_id"), seg.load_per_image(rs).set_index("image_id")
    gt = seg.load_gt("test")
    fn = {im["id"]: im["file_name"] for im in gt["images"]}
    secim = []
    for c in ["Angular Leafspot", "Leaf Spot", "Powdery Mildew Leaf", "Anthracnose Fruit Rot", "Gray Mold", "Powdery Mildew Fruit",
              "Blossom Blight"]:
        aday = pr[(pr.gercek_siniflar == c) & pr.temiz]
        aday = aday.assign(fark=(aday.iou_goruntu - aday.iou_goruntu.median()).abs()).sort_values("fark")
        secim.append(aday.index[0])                              # sınıfın medyan IoU'suna en yakın görüntü: "tipik" örnek
    fig, axes = plt.subplots(3, len(secim), figsize=(2.05 * len(secim), 6.6))

    def bindir(img, sem, a=.55):
        o = np.asarray(img, float) / 255
        for k in range(7):
            mk = sem == k
            o[mk] = (1 - a) * o[mk] + a * PAL[k] / 255
        return o

    for j, iid in enumerate(secim):
        img = Image.open(seg.COCO_DATA / "test" / fn[iid]).convert("RGB")
        panel = [("gerçek", seg.gt_semantic("test", iid)),
                 (f"YOLO26s · IoU {f(py.loc[iid].iou_goruntu, 2)}", seg.masks_for(ys, "test", iid, thr[ys.name])),
                 (f"RF-DETR · IoU {f(pr.loc[iid].iou_goruntu, 2)}", seg.masks_for(rs, "test", iid, thr[rs.name]))]
        for i, (t, sem) in enumerate(panel):
            ax = axes[i, j]
            ax.imshow(bindir(img, sem)); ax.set_xticks([]); ax.set_yticks([])
            ax.set_title(t, fontsize=10, fontweight="normal")
            for sp in ax.spines.values():
                sp.set_visible(False)
            if j == 0:
                ax.set_ylabel(["Gerçek", "YOLO26s", "RF-DETR"][i], fontsize=12, fontweight="bold")
        axes[0, j].set_title(f"{SHORT[pr.loc[iid].gercek_siniflar]}\ngerçek", fontsize=10, fontweight="normal")
    plt.tight_layout()
    iou = [(py.loc[i].iou_goruntu, pr.loc[i].iou_goruntu, SHORT[pr.loc[i].gercek_siniflar]) for i in secim]
    return _kaydet(fig, "seg_ornek_tahminler", foto=True), iou


# ================================================================ slayt araçları
prs = Presentation()
prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
BOS = prs.slide_layouts[6]
SLAYTLAR: list = []


def rgb(h):
    return RGBColor.from_string(h)


def _stilsiz(shape):
    st_ = shape._element.find(qn("p:style"))
    if st_ is not None:
        shape._element.remove(st_)


def kutu(sl, x, y, w, h, dolgu=None, cizgi=None, sekil=MSO_SHAPE.RECTANGLE):
    s = sl.shapes.add_shape(sekil, Inches(x), Inches(y), Inches(w), Inches(h))
    _stilsiz(s)
    if dolgu:
        s.fill.solid(); s.fill.fore_color.rgb = rgb(dolgu)
    else:
        s.fill.background()
    if cizgi:
        s.line.color.rgb = rgb(cizgi); s.line.width = Pt(1)
    else:
        s.line.fill.background()
    return s


def _runlar(p, metin, size, renk, kalin=False, aralik=None):
    """'**kalın**' işaretli metni parçalara ayırıp paragrafa yazar."""
    for k, parca in enumerate(re.split(r"\*\*", metin)):
        if not parca:
            continue
        r = p.add_run()
        r.text = parca
        r.font.size = Pt(size); r.font.name = FONT
        r.font.bold = kalin or (k % 2 == 1)
        r.font.color.rgb = rgb(renk)
        if aralik:
            r.font._element.set("spc", str(aralik))


def yazi(sl, x, y, w, h, satirlar, size=12, renk=TEXT, kalin=False, hiza=PP_ALIGN.LEFT, dikey=MSO_ANCHOR.TOP,
         aralik=None, bosluk=4, madde=False, kenar=0.0):
    tb = sl.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = dikey
    for a in ("left", "right", "top", "bottom"):
        setattr(tf, f"margin_{a}", Inches(kenar))
    if isinstance(satirlar, str):
        satirlar = [satirlar]
    for i, s in enumerate(satirlar):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = hiza
        p.space_after = Pt(bosluk)
        if madde:
            pPr = p._p.get_or_add_pPr()
            pPr.set("marL", str(Inches(0.25))); pPr.set("indent", str(-Inches(0.25)))
            _runlar(p, "•\t", size, ACC, True)
        _runlar(p, s, size, renk, kalin, aralik)
    return tb


def kart(sl, x, y, w, h, baslik=None, govde=None, ust=None, cizgi=BLUE, koyu=False, buyuk=None, govde_size=12,
         baslik_size=15, buyuk_size=30):
    kutu(sl, x, y, w, h, NAVY if koyu else BEYAZ)
    kutu(sl, x, y, w, 0.05, cizgi)
    yy = y + 0.17
    if ust:
        yazi(sl, x + 0.18, yy, w - 0.36, 0.3, ust, 11, ACC if not koyu else "F4A89B", True, aralik=150)
        yy += 0.3
    if buyuk:
        yazi(sl, x + 0.18, yy - 0.04, w - 0.36, 0.6, buyuk, buyuk_size, "F4A89B" if koyu else NAVY, True)
        yy += 0.62 * buyuk_size / 30
    if baslik:
        yazi(sl, x + 0.18, yy, w - 0.36, 0.35, baslik, baslik_size, BEYAZ if koyu else NAVY, True)
        yy += 0.34 * baslik_size / 15
    if govde:
        yazi(sl, x + 0.18, yy, w - 0.36, y + h - yy - 0.1, govde, govde_size, "D6DCE6" if koyu else TEXT, bosluk=3)


def yan_not(sl, x, y, w, h, metin, size=12):
    """Şekil altı yorum kartı: solda renkli çubuk."""
    kutu(sl, x, y, w, h, BEYAZ)
    kutu(sl, x, y, 0.05, h, ACC)
    yazi(sl, x + 0.18, y + 0.1, w - 0.3, h - 0.15, metin, size, TEXT)


def resim(sl, yol, x, y, w, h, hiza="orta", cerceve=True):
    im = Image.open(yol)
    oran = im.width / im.height
    if w / h > oran:
        ww, hh = h * oran, h
    else:
        ww, hh = w, w / oran
    xx = x + (w - ww) / 2 if hiza == "orta" else x
    yy = y + (h - hh) / 2 if hiza == "orta" else y
    if cerceve:
        kutu(sl, xx - 0.06, yy - 0.06, ww + 0.12, hh + 0.12, BEYAZ)
    sl.shapes.add_picture(str(yol), Inches(xx), Inches(yy), Inches(ww), Inches(hh))
    return xx, yy, ww, hh


def tablo(sl, x, y, w, basliklar, satirlar, genislik, vurgu=(), kalin_hucre=(), satir_h=0.36, size=12, hiza=None):
    nr, nc = len(satirlar) + 1, len(basliklar)
    gs = sl.shapes.add_table(nr, nc, Inches(x), Inches(y), Inches(w), Inches(satir_h * nr))
    t = gs.table
    tot = sum(genislik)
    for j, g in enumerate(genislik):
        t.columns[j].width = Inches(w * g / tot)
    hiza = hiza or ["l"] + ["r"] * (nc - 1)
    for i in range(nr):
        t.rows[i].height = Inches(satir_h)
        for j in range(nc):
            c = t.cell(i, j)
            c.margin_left = c.margin_right = Inches(0.1)
            c.margin_top = c.margin_bottom = Inches(0.03)
            c.vertical_anchor = MSO_ANCHOR.MIDDLE
            metin = basliklar[j] if i == 0 else satirlar[i - 1][j]
            c.fill.solid()
            c.fill.fore_color.rgb = rgb(NAVY if i == 0 else (ACC_Z if (i - 1) in vurgu else (BEYAZ if i % 2 else GRI_Z)))
            p = c.text_frame.paragraphs[0]
            p.alignment = {"l": PP_ALIGN.LEFT, "r": PP_ALIGN.RIGHT, "c": PP_ALIGN.CENTER}[hiza[j]]
            _runlar(p, str(metin), size, BEYAZ if i == 0 else TEXT, i == 0 or (i - 1, j) in kalin_hucre)
    return gs


def renk_cipleri(sl, x, y, siniflar, size=11):
    for c in siniflar:
        k = C.CLASSES.index(c)
        kutu(sl, x, y + 0.06, 0.16, 0.16, "%02X%02X%02X" % tuple(PAL[k]))
        yazi(sl, x + 0.2, y, 1.6, 0.3, SHORT[c], size, TEXT)
        x += 0.32 + 0.075 * len(SHORT[c])


def tr_upper(t: str) -> str:
    return t.replace("i", "İ").replace("ı", "I").upper()


def slayt(bolum=None, baslik=None, not_=""):
    sl = prs.slides.add_slide(BOS)
    sl.background.fill.solid(); sl.background.fill.fore_color.rgb = rgb(BG)
    if bolum:
        yazi(sl, 0.9, 0.55, 11.5, 0.3, tr_upper(bolum), 12, ACC_D, True, aralik=200)
    if baslik:
        yazi(sl, 0.9, 0.82, 11.6, 0.6, baslik, 29, NAVY, True)
        kutu(sl, 0.9, 1.5, 0.7, 0.05, ACC)
    sl.notes_slide.notes_text_frame.text = not_
    SLAYTLAR.append(sl)
    return sl


def altbilgiler():
    N = len(SLAYTLAR)
    for i, sl in enumerate(SLAYTLAR[1:], start=2):
        yazi(sl, 0.9, 6.92, 9.0, 0.3, f"{YAZAR} · {KISA_BASLIK}", 11, MUTED)
        yazi(sl, 11.4, 6.92, 1.03, 0.3, f"{i} / {N}", 11, NAVY, True, hiza=PP_ALIGN.RIGHT)


# ================================================================ SLAYTLAR
BOLUM = ["Giriş", "Veri ve Etiket Dönüşümü", "Yöntem", "Sonuçlar", "Hata Analizi", "Sonuç"]


def B(k, alt=None):
    return f"{k + 1:02d} · {BOLUM[k]}" + (f" · {alt}" if alt else "")


p_ham, p_maske, ornek_sinif = baslik_goruntusu()

# 1 — Kapak
sl = slayt(not_="(≈0:15) Herkese merhaba, ben Toprak Özkale. Bu sunumda bilgisayara çilek hastalıklarını fotoğraftan tanımayı nasıl "
               "öğrettiğimi anlatacağım. İki iş yaptım: önce fotoğrafta hangi hastalık olduğunu söyletmek, sonra hastalıklı "
               "yerin tam olarak neresi olduğunu çizdirmek.")
sl.background.fill.fore_color.rgb = rgb(NAVY)
yazi(sl, 0.9, 0.85, 7.6, 0.3, "ÇİLEK HASTALIĞI · SINIFLANDIRMA VE BÖLÜTLEME", 12, "F08A7E", True, aralik=200)
yazi(sl, 0.9, 1.2, 7.4, 1.9, "Çilek Bitkisinde Hastalık Tespiti", 48, BEYAZ, True)
kutu(sl, 0.9, 3.05, 0.7, 0.05, ACC)
yazi(sl, 0.9, 3.3, 7.2, 1.1, "YOLO26-cls ile görüntü sınıflandırma, YOLO26-seg ve RF-DETR Seg ile hastalıklı "
                            "bölgelerin piksel düzeyinde bölütlenmesi", 19, "D6DCE6")
for k, (ust, alt) in enumerate([("Hazırlayan", f"{YAZAR} ({OGRENCI_NO})"), ("Ders", DERS), ("Ders Sorumlusu", HOCA)]):
    xx = [0.9, 3.85, 6.35][k]
    yazi(sl, xx, 5.75, 2.9, 0.3, ust, 13, BEYAZ, True)
    yazi(sl, xx, 6.05, 2.9, 0.3, alt, 13, "D6DCE6")
yazi(sl, 0.9, 6.45, 7.0, 0.3, KURUM, 12, "9AA6B8")
resim(sl, p_maske, 8.75, 1.0, 3.75, 3.75, cerceve=False)
yazi(sl, 8.75, 4.85, 3.75, 0.5, f"Test görüntüsü: {C.CLASS_TR[ornek_sinif].lower()} ({ornek_sinif}) ve elle çizilmiş etiket",
     11, "9AA6B8", hiza=PP_ALIGN.CENTER)

# 2 — İçindekiler
sl = slayt(baslik="İçindekiler", not_="(≈0:10) Önce problemi tanıtacağım. Sonra kullandığım fotoğrafları ve onları nasıl hazırladığımı, modelleri nasıl "
                                       "eğittiğimi ve sonuçları anlatacağım. En sonda modellerin nerede yanıldığına bakıp toparlayacağım.")
ICERIK = [("Giriş", "Aynı fotoğraf, iki soru: sınıflandırma ve bölütleme"),
          ("Veri ve Etiket Dönüşümü", "Veri kümesi, çokgen dönüşümü, Roboflow kontrolü, sızıntı"),
          ("Yöntem", "Beş model, ortak eğitim bütçesi ve tek değerlendirme kodu"),
          ("Sonuçlar", "Sınıflandırma ve bölütleme: skor, hız, bellek, anlamlılık"),
          ("Hata Analizi", "Sınıf bazında başarı, meyve/yaprak karışması, en kötü 10"),
          ("Sonuç", "Bulgular, öneri, sınırlılıklar")]
for k, (b, a) in enumerate(ICERIK):
    x, y = (0.9 if k % 2 == 0 else 6.95), 1.85 + (k // 2) * 1.35
    kutu(sl, x, y, 5.5, 1.1, BEYAZ)
    yazi(sl, x + 0.2, y + 0.18, 0.9, 0.7, f"{k + 1:02d}", 32, ACC, True)
    yazi(sl, x + 1.15, y + 0.2, 4.2, 0.35, b, 16, NAVY, True)
    yazi(sl, x + 1.15, y + 0.55, 4.2, 0.45, a, 12, TEXT)

# 3 — Giriş
sl = slayt(B(0), "Aynı fotoğraf, iki soru",
           not_="(≈0:35) Bir çiftçinin seradaki çileğin fotoğrafını telefonla çektiğini düşünün. Bilgisayara iki soru sorabiliriz. "
                "Birincisi: bu fotoğrafta hangi hastalık var? Buna sınıflandırma diyoruz; fotoğrafa tek bir etiket yapıştırmak gibi. "
                "İkincisi: hastalık tam olarak nerede? Buna bölütleme diyoruz; boyama kitabındaki gibi hastalıklı yerin üstünü "
                "renkle boyamak. Bilgisayara kural yazmadık; ona binlerce etiketli örnek gösterdik ve kendisi öğrendi.")
for k, (ust, bas, gov, img, etik) in enumerate([
        ("1. RAPOR · SINIFLANDIRMA", "“Bu fotoğrafta hangi hastalık var?”", "Görüntü başına tek etiket. Ultralytics YOLO26-cls, iki boy (nano, small).", p_ham, ornek_sinif),
        ("2. RAPOR · BÖLÜTLEME", "“Hastalıklı bölge tam olarak nerede?”", "Her lezyon için piksel maskesi. YOLO26-seg ↔ RF-DETR Seg, aynı bölme ve aynı test.", p_maske, None)]):
    x = 0.9 + k * 5.95
    kutu(sl, x, 1.85, 5.6, 4.75, BEYAZ)
    kutu(sl, x, 1.85, 5.6, 0.05, BLUE if k == 0 else ACC)
    yazi(sl, x + 0.2, 2.02, 5.2, 0.3, ust, 11, ACC_D, True, aralik=150)
    yazi(sl, x + 0.2, 2.32, 5.2, 0.35, bas, 16, NAVY, True)
    yazi(sl, x + 0.2, 2.72, 5.2, 0.6, gov, 12, TEXT)
    resim(sl, img, x + 0.2, 3.45, 2.95, 2.95, cerceve=False)
    if etik:
        kutu(sl, x + 3.45, 4.55, 1.95, 0.5, NAVY, sekil=MSO_SHAPE.ROUNDED_RECTANGLE)
        yazi(sl, x + 3.45, 4.55, 1.95, 0.5, etik, 14, BEYAZ, True, hiza=PP_ALIGN.CENTER, dikey=MSO_ANCHOR.MIDDLE)
        yazi(sl, x + 3.45, 5.1, 1.95, 0.6, "fotoğraf başına bir etiket", 11, MUTED, hiza=PP_ALIGN.CENTER)
    else:
        yazi(sl, x + 3.4, 4.2, 2.0, 1.2, "Kırmızı alan: elle çizilmiş lezyon çokgeni. Model aynı alanı kendisi çizmeyi öğrenir.", 11, MUTED)
kutu(sl, 6.6, 3.95, 0.35, 0.35, None)
yazi(sl, 6.48, 3.85, 0.6, 0.5, "→", 28, ACC, True, hiza=PP_ALIGN.CENTER)

# 4 — Veri seti
ip = st["train"]["images_per_label"]
en_az = min(ip, key=ip.get)
en_cok = max(ip, key=ip.get)
sl = slayt(B(1), "Veri kümesi: 2.500 görüntü, 7 hastalık, 3 organ",
           not_="(≈0:35) Elimizde 2.500 çilek fotoğrafı var. Yedi farklı hastalık var: üçü yaprakta, üçü meyvede, biri çiçekte "
                "görülüyor. Her fotoğrafta hastalıklı bölgeler elle çizilmiş. Fotoğraflar üçe ayrılmış: modelin çalıştığı ders kitabı "
                "yani eğitim kümesi, ara sınav yani doğrulama kümesi, ve en sonda bir kez yapılan final sınavı yani test kümesi. "
                f"Hastalıklar eşit dağılmamış: ders kitabında {SOZ[en_cok]} için {ip[en_cok]} fotoğraf varken "
                f"{SOZ[en_az]} için yalnız {ip[en_az]} fotoğraf var.")
tiles = kareler("ornekler.png", "ornek", 1, 7)
for j, c in enumerate(C.CLASSES):
    x = 0.9 + j * 1.66
    resim(sl, tiles[0, j], x, 1.85, 1.52, 1.52)
    yazi(sl, x - 0.05, 3.45, 1.62, 0.3, SHORT[c], 12, NAVY, True, hiza=PP_ALIGN.CENTER)
    yazi(sl, x - 0.05, 3.72, 1.62, 0.3, {"Angular Leafspot": "yaprak", "Leaf Spot": "yaprak", "Powdery Mildew Leaf": "yaprak",
                                       "Blossom Blight": "çiçek"}.get(c, "meyve"), 11, MUTED, hiza=PP_ALIGN.CENTER)
kart(sl, 0.9, 4.35, 3.65, 1.95, ust="KAYNAK", baslik="Afzaal ve ark., 2021",
     govde="Kaggle “Strawberry Disease Detection”. 419×419 piksel, LabelMe JSON çokgen etiketler.")
kart(sl, 4.85, 4.35, 3.65, 1.95, buyuk=f"{n(st['train']['n_images'])} / {n(st['val']['n_images'])} / {n(st['test']['n_images'])}",
     govde="Resmî bölme korundu: eğitim / doğrulama / test. Test yalnız en sonda, bir kez kullanıldı.")
kart(sl, 8.8, 4.35, 3.65, 1.95, buyuk=f"{ip[en_cok]} ↔ {ip[en_az]}", koyu=True, cizgi=ACC,
     govde=f"Dengesiz sınıflar: eğitimde {SHORT[en_cok]} ↔ {SHORT[en_az]} görüntü sayısı.")

# 5 — Etiket dönüşümü
issue = S["label_issue_counts"]
sl = slayt(B(1), "LabelMe çokgenlerinden YOLO-seg ve COCO'ya",
           not_="(≈0:30) Elle çizilen bölgeler bir dosya biçiminde kaydedilmiş, ama kullandığım modeller başka biçimler istiyor; "
                "bir Word belgesini PDF'e çevirmek gibi düşünebilirsiniz. Çevirmeden önce bozuk çizimleri onardık: "
                f"{issue['kendini_kesen:onarildi']} çizim kendi üstüne katlanıyordu, {issue['goruntu_disi:kirpildi']} çizim "
                "fotoğrafın dışına taşıyordu. Sonra işimizi denetledik: her çizimi geri çevirip aslıyla üst üste koyduk, neredeyse "
                "birebir tuttu. Aynı işi Roboflow adlı hazır bir araca da yaptırdık; sonuçlar yine neredeyse aynıydı.")
for k, (u, b, g) in enumerate([
        ("ADIM 1", "Oku ve onar", f"Kendini kesen {issue['kendini_kesen:onarildi']} çokgen düzeltildi, görüntü dışına taşan {issue['goruntu_disi:kirpildi']} çokgen kırpıldı."),
        ("ADIM 2", "İki biçime çevir", "YOLO-seg (YOLO26 için) ve COCO (RF-DETR için); sınıf sırası iki biçimde aynı."),
        ("ADIM 3", "Geri çevirip denetle", "Her çokgen yeniden maskeye çevrildi, özgün maskeyle IoU ölçüldü.")]):
    x = 0.9 + k * 4.0
    kart(sl, x, 1.85, 3.55, 1.55, ust=u, baslik=b, govde=g)
    if k < 2:
        yazi(sl, x + 3.52, 2.35, 0.5, 0.5, "→", 26, ACC, True, hiza=PP_ALIGN.CENTER)
kart(sl, 0.9, 3.75, 3.65, 1.85, buyuk=f(rt["iou_coco_mean"], 5),
     govde=f"Geri dönüşüm IoU ortalaması ({n(rt['n_instances'])} çokgen); 0,99'un altında kalan: {rt['n_iou_lt_0_99']}")
kart(sl, 4.85, 3.75, 3.65, 1.85, buyuk=f(RF["iou_ortalama"], 5), cizgi=ACC,
     govde=f"Roboflow'un bağımsız dışa aktarımıyla ortalama IoU ({n(RF['ornek_karsilastirilan'])} örnek)")
kart(sl, 8.8, 3.75, 3.65, 1.85, buyuk=str(RF["atlanan_goruntu"]), koyu=True, cizgi=ACC,
     govde=f"Roboflow'un atladığı görüntü: hepsi bölme içi bayt kopyası (eğitim {RF['atlanan_bolmeye_gore']['train']}, test {RF['atlanan_bolmeye_gore']['test']})")
yan_not(sl, 0.9, 5.85, 11.55, 0.7, "**Etiket hatası:** train/gray_mold1 “Blossom Blight” etiketli ama görsel olarak kurşuni küf. "
        "Resmî veri değiştirilmedi, raporda belirtildi.")

# 6 — Sızıntı
sl = slayt(B(1), "Kümeler arasında neredeyse aynı fotoğraflar var",
           not_="(≈0:35) Burada önemli bir sorun yakaladık: bazı fotoğrafların neredeyse aynısı hem ders kitabında hem sınavda var. "
                "Bu, sınav sorusunun kitapta birebir çıkması gibi; öğrenci anlamadan, ezberden doğru cevap verebilir. Her fotoğrafın "
                "bir tür parmak izini çıkarıp karşılaştırdık. Final sınavında her 100 fotoğraftan yaklaşık "
                f"{100 * dup['test_leaked'] / st['test']['n_images']:.0f} tanesinin, ara sınavda ise "
                f"{100 * dup['val_leaked'] / st['val']['n_images']:.0f} tanesinin kitapta neredeyse aynısı var. Kurala uyup bölmeyi "
                "değiştirmedik, ama bütün sonuçları bir de bu kopyalar çıkarılmış temiz sınavda hesapladık. Fark çok küçük çıktı; "
                "yani sonuçlar ezberle şişmemiş.")
tiles = kareler("sizinti_ornek.png", "sizinti", 2, 4)
for j in range(4):
    for i in range(2):
        resim(sl, tiles[i, j], 0.9 + j * 1.62, 1.95 + i * 1.62, 1.5, 1.5)
yazi(sl, 0.9, 5.25, 6.4, 0.5, "Üst sıra eğitim, alt sıra test kümesinden: her sütun neredeyse aynı fotoğraf (pHash uzaklığı 0).", 11, MUTED)
n_test, n_val = st["test"]["n_images"], st["val"]["n_images"]
kart(sl, 7.6, 1.85, 2.3, 1.6, buyuk=pct(dup["test_leaked"] / n_test), govde=f"test ({dup['test_leaked']} / {n_test})", cizgi=ACC)
kart(sl, 10.15, 1.85, 2.3, 1.6, buyuk=pct(dup["val_leaked"] / n_val), govde=f"doğrulama ({dup['val_leaked']} / {n_val})", cizgi=ACC)
kart(sl, 7.6, 3.7, 4.85, 1.45, baslik="Tespit: algısal özet (pHash)",
     govde=f"Hamming uzaklığı ≤ {dup['phash_threshold']}; eşik görsel olarak ayarlandı. Ölçülen oran bir alt sınır.")
kart(sl, 7.6, 5.35, 4.85, 1.25, koyu=True, cizgi=ACC, baslik=f"Çözüm: tüm test ({n_test}) + temiz test ({dup['test_clean']})",
     govde="Doğrulama skorları iyimser kabul edildi.")

# 7 — Modeller
ep_y = seg_epoch[YN] + seg_epoch[YS]
sl = slayt(B(2), "Beş model, aynı veri ve aynı GPU",
           not_="(≈0:35) Model, öğrenen yapay zekâ programının kendisi. Fotoğrafa etiket koymak için YOLO adlı model ailesinin "
                "küçük ve orta boyunu, hastalıklı yeri boyamak için yine YOLO'nun iki boyunu ve daha yeni bir yaklaşım olan RF-DETR'ı "
                "kullandım. Tablodaki parametre sütunu modelin büyüklüğü; kabaca içindeki ayar düğmelerinin sayısı. Modeller sıfırdan "
                "başlamadı: önce genel fotoğraflarla eğitilmiş hâllerini aldık. Bu, başka sebzeleri tanıyan birine çileği öğretmek "
                "gibi, çok daha hızlı. Eğitimde şans payı olduğu için her deneyi üç kez tekrarlayıp ortalamasını aldık.")
def ar(v):
    return f"{min(v)}–{max(v)}" if min(v) != max(v) else str(v[0])


satir = [["Sınıflandırma", "YOLO26n-cls", "Evrişimli (CNN)", f"{f(cparam('yolo26n-cls') / 1e6, 2)} M", "224 · 384", ar(cls_epoch_m['yolo26n-cls'])],
         ["Sınıflandırma", "YOLO26s-cls", "Evrişimli (CNN)", f"{f(cparam('yolo26s-cls') / 1e6, 2)} M", "224", ar(cls_epoch_m['yolo26s-cls'])],
         ["Bölütleme", "YOLO26n-seg", "Evrişimli (CNN)", f"{f(seff.loc[YN, 'parametre'] / 1e6, 2)} M", "480", ar(seg_epoch[YN])],
         ["Bölütleme", "YOLO26s-seg", "Evrişimli (CNN)", f"{f(seff.loc[YS, 'parametre'] / 1e6, 2)} M", "480", ar(seg_epoch[YS])],
         ["Bölütleme", "RF-DETR Seg Small", "Dönüştürücü, DINOv2 omurga", f"{f(seff.loc[RD, 'parametre'] / 1e6, 2)} M", "480",
          ar(seg_epoch[RD])]]
tablo(sl, 0.9, 1.85, 11.55, ["Görev", "Model", "Mimari", "Parametre", "Giriş (piksel)", "Durduğu epoch"], satir,
      [1.5, 2.0, 2.9, 1.3, 1.5, 1.6], vurgu=(4,), hiza=["l", "l", "l", "r", "c", "c"])
kart(sl, 0.9, 4.3, 3.65, 1.45, baslik="Ortak eğitim bütçesi",
     govde="En çok 100 epoch, doğrulama 20 epoch iyileşmezse erken durdurma, ön-eğitimli ağırlıklar, etkin batch 16 (SEG).")
kart(sl, 4.85, 4.3, 3.65, 1.45, baslik="3 tohum × her deney",
     govde="Tohum 0, 1, 2 → ortalama ± standart sapma. Toplam 9 sınıflandırma + 9 bölütleme koşusu.")
kart(sl, 8.8, 4.3, 3.65, 1.45, baslik="Aynı donanım", cizgi=ACC,
     govde="Bütün eğitim ve hız ölçümleri Google Colab, NVIDIA T4. Bölütlemede ortak çözünürlük 480 (iki ailenin de kabul ettiği).")

# 8 — Değerlendirme protokolü
thr = sres[sres.alt_kume == "tum_test"].esik
sl = slayt(B(2), "Ortak değerlendirme protokolü",
           not_="(≈0:30) Modelin iyi boyayıp boyamadığını nasıl ölçüyoruz? Alttaki iki daireye bakın: düz çizgi gerçek hastalıklı "
                "bölge, kesikli çizgi modelin boyadığı yer. Örtüşme puanı, ortak alanın toplam alana oranı: tam üst üste binerse 1, "
                "hiç değmezse 0. Buna IoU diyoruz. mAP ise daha sıkı bir not; sınırların ne kadar hassas çizildiğini de puanlıyor. "
                "Adil olsun diye üç modeli aynı kodla, aynı sınav kâğıdıyla ve aynı bilgisayarda ölçtük.")
kart(sl, 0.9, 1.85, 5.6, 1.3, baslik="Sınıflandırma ölçütleri",
     govde="Doğruluk · sınıf bazında kesinlik / duyarlılık / F1 · karmaşıklık matrisi. Modeller McNemar testiyle eşli karşılaştırıldı.")
kart(sl, 6.85, 1.85, 5.6, 1.3, baslik="Bölütleme ölçütleri", cizgi=ACC,
     govde="Maske mAP50 ve mAP50-95 (COCO aracı) · mIoU ve Dice (7 sınıf ortalaması) · sınıf bazında IoU. Eşli karşılaştırma: Wilcoxon.")
kart(sl, 0.9, 3.4, 5.6, 1.3, baslik="Tek kod, aynı test",
     govde=f"Üç modelin tahminleri COCO biçimine çevrilip aynı kodla ölçüldü. Piksel ölçütleri için güven eşiği doğrulamada seçildi "
           f"({f(thr.min(), 2)}–{f(thr.max(), 2)}).")
kart(sl, 6.85, 3.4, 5.6, 1.3, baslik="Hız ve bellek", cizgi=ACC,
     govde="T4, batch 1, 743 test görüntüsü. Süre uçtan uca (ön ve son işleme dahil); bellek en yüksek GPU kullanımı.")
# IoU çizimi
kutu(sl, 0.9, 5.0, 11.55, 1.6, "E7ECF3")
o1 = kutu(sl, 1.4, 5.15, 2.0, 1.3, None, NAVY, MSO_SHAPE.OVAL)
o2 = kutu(sl, 2.35, 5.15, 2.0, 1.3, None, ACC, MSO_SHAPE.OVAL)
o2.line.dash_style = 4
yazi(sl, 4.85, 5.15, 7.4, 1.3, ["**IoU = kesişim / birleşim**  (düz: gerçek leke, kesikli: tahmin)",
                                "Dice = 2 × kesişim / (gerçek + tahmin). Tam örtüşme 1, hiç örtüşmeme 0."], 13, NAVY, dikey=MSO_ANCHOR.MIDDLE)

# 9 — CLS sonuçları
sl = slayt(B(3, "Sınıflandırma"), "Küçük model yeterli; çözünürlük boyuttan önemli",
           not_="(≈0:40) İlk görevin, yani fotoğrafa etiket koymanın sonuçları. Doğruluk, modelin kaç fotoğrafı doğru bildiği. "
                f"Küçük model test fotoğraflarının {yuzde(nN[0], 1)}'ini doğru biliyor. İlginç olan şu: "
                f"{f(cparam('yolo26s-cls') / cparam('yolo26n-cls'), 1)} kat büyük model daha iyi değil. Bunun şans olup olmadığını "
                "bir istatistik testiyle sınadık; büyük model hiçbir denemede öne geçmedi. Asıl farkı fotoğrafı daha net, yani daha "
                f"yüksek çözünürlükte vermek yarattı: doğruluk {yuzde(nR[0], 1)}'e çıktı. Kopyaların çıkarıldığı temiz sınavda da "
                "sonuçlar neredeyse aynı.")
satir, kalin = [], []
best = {c: max(range(3), key=lambda i: cagg(*CLS_KOSUL[i][:2], c)[0]) for c in ("accuracy", "macro_f1")}
for i, (m, im, ad) in enumerate(CLS_KOSUL):
    e = ceff[(ceff.model == m) & (ceff.imgsz == im)].iloc[0]
    satir.append([ad, f"{f(cparam(m) / 1e6, 2)} M", ms(*cagg(m, im, "accuracy")), ms(*cagg(m, im, "accuracy", "temiz_test")),
                  ms(*cagg(m, im, "macro_f1")), f(e.ms_toplam_duvar, 1)])
kalin = [(2, j) for j in (2, 3, 4)]
tablo(sl, 0.9, 1.85, 11.55, ["Model · giriş", "Parametre", "Doğruluk (tüm test)", "Doğruluk (temiz test)", "Makro F1", "ms/görüntü"],
      satir, [2.4, 1.3, 2.1, 2.1, 1.8, 1.3], vurgu=(2,), kalin_hucre=kalin)
yazi(sl, 0.9, 3.35, 11.5, 0.3, f"Üç tohum ortalaması ± std. Tüm test {n_test}, temiz test {dup['test_clean']} görüntü. Kalın: sütundaki en iyi değer. "
     "Süre T4'te, batch 1, ön ve son işleme dahil.", 11, MUTED)
mc = mcn.sort_values("seed")
kart(sl, 0.9, 3.9, 2.7, 1.65, buyuk=f"{f(cparam('yolo26s-cls') / cparam('yolo26n-cls'), 1)} kat",
     govde="büyük small model daha iyi **değil**")
kart(sl, 3.85, 3.9, 2.7, 1.65, buyuk=f"p = {f(mc.p_degeri.min(), 3)}",
     govde=f"McNemar: tohum {int(mc.loc[mc.p_degeri.idxmin(), 'seed'])}'de nano lehine; diğer iki tohumda p = 1,0")
kart(sl, 6.8, 3.9, 2.7, 1.65, buyuk=f"+{f(100 * (nR[0] - nN[0]), 1)} puan", cizgi=ACC,
     govde="çözünürlük 224 → 384: doğrulukta kazanç, süre neredeyse aynı")
sec_acc = float(cres[(cres.kosu == "ana_yolo26n-cls_im224_s1") & (cres.alt_kume == "tum_test")].accuracy.iloc[0])
kart(sl, 9.75, 3.9, 2.7, 1.65, buyuk=f(sec_acc, 3), koyu=True, cizgi=ACC,
     govde="Doğrulamayla seçilen model (nano-224, tohum 1) test doğruluğu")

# 10 — CLS sınıf bazında + karmaşıklık
sl = slayt(B(3, "Sınıflandırma"), "Zorluk meyve hastalıklarında",
           not_="(≈0:30) Hangi hastalıklar kolay, hangileri zor? Grafikte her hastalığın başarı puanı var; 1'e yakınsa iyi. Çiçek "
                "yanıklığı ve yaprak küllemesi neredeyse hiç karıştırılmıyor. En zorları meyve hastalıkları. Örneğin meyve küllemesi "
                f"fotoğraflarının yaklaşık {yuzde(pmf_gm, 0)}'sı kurşuni küf sanılıyor. Bu anlaşılır bir hata: meyvedeki beyaz toz "
                "tabakası, küfün grimsi tüylerine gerçekten çok benziyor. Fotoğrafı daha net vermek en çok bu hastalığa yaradı.")
resim(sl, sekil_cls_f1(), 0.9, 1.75, 11.55, 3.75)
pmf = C.CLASSES[i_pmf]
yan_not(sl, 0.9, 5.7, 3.7, 0.9, f"**En kolay:** Blossom Blight ve PM Leaf (F1 ≥ {f(min(cf1('yolo26n-cls', 224, 'Blossom Blight'), cf1('yolo26n-cls', 224, 'Powdery Mildew Leaf')), 2)})")
yan_not(sl, 4.83, 5.7, 3.7, 0.9, f"**En zor:** PM Fruit (F1 {f(cf1('yolo26n-cls', 224, pmf), 2)}); {pct(pmf_gm, 0)}'sı Gray Mold sanılıyor")
yan_not(sl, 8.76, 5.7, 3.7, 0.9, f"**384 piksel:** PM Fruit F1 {f(cf1('yolo26n-cls', 224, pmf), 2)} → {f(cf1('yolo26n-cls', 384, pmf), 2)}; "
        "ince toz ayrıntısı düşük çözünürlükte kayboluyor")

# 11 — SEG sonuç tablosu
sl = slayt(B(3, "Bölütleme"), "RF-DETR her ölçütte önde, bedeli hız",
           not_="(≈0:40) Şimdi ikinci görev: hastalıklı yeri boyamak. Tablodaki ilk dört sütun farklı başarı notları; hepsinde 1 en iyi. "
                "RF-DETR dört notta da birinci ve üç denemede de en istikrarlı model. Bunun şans olmadığını, her fotoğrafta iki modeli "
                "yan yana karşılaştıran bir istatistik testiyle gösterdik. Bedeli ise hız: RF-DETR orta boy YOLO'dan yaklaşık "
                f"{f(hiz_kat, 1)} kat yavaş ve {f(par_kat, 1)} kat büyük. Yine de saniyede yaklaşık "
                f"{1000 / seff.loc[RD, 'ms_uctan_uca']:.0f} fotoğraf işleyebiliyor. İki YOLO boyu arasındaki fark ise çok küçük.")
satir = []
for m in MODELLER:
    satir.append([AD[m], ms(*sagg(m, "mask_map50")), ms(*sagg(m, "mask_map50_95")), ms(*sagg(m, "miou")), ms(*sagg(m, "mdice")),
                  f(seff.loc[m, "ms_uctan_uca"], 1), f"{f(seff.loc[m, 'parametre'] / 1e6, 2)} M", f"{seff.loc[m, 'gpu_bellek_mb']:.0f} MB"])
kalin = [(2, j) for j in (1, 2, 3, 4)] + [(0, j) for j in (5, 6, 7)]
tablo(sl, 0.9, 1.85, 11.55, ["Model", "mAP50", "mAP50-95", "mIoU", "Dice", "ms", "Parametre", "Bellek"], satir,
      [1.9, 1.55, 1.55, 1.55, 1.55, 0.8, 1.15, 1.0], vurgu=(2,), kalin_hucre=kalin, size=12)
yazi(sl, 0.9, 3.35, 11.5, 0.3, f"Tüm test ({n_test} görüntü), üç tohum ortalaması ± std. Süre uçtan uca, T4, batch 1. "
     "Kalın: sütundaki en iyi değer.", 11, MUTED)
kart(sl, 0.9, 3.9, 2.7, 1.65, buyuk=f"+{f(100 * (mR[0] - mS[0]), 1)} puan", cizgi=ACC,
     govde="mAP50-95 farkı RF-DETR lehine (YOLO26s'e göre)")
kart(sl, 3.85, 3.9, 2.7, 1.65, buyuk=f"p < {ust10(eslik.p.max())}",
     govde=f"Wilcoxon, 3 tohumda da anlamlı: RF-DETR {eslik.r_iyi.min()}–{eslik.r_iyi.max()} görüntüde, YOLO {eslik.y_iyi.min()}–{eslik.y_iyi.max()} görüntüde daha iyi")
kart(sl, 6.8, 3.9, 2.7, 1.65, buyuk=f"{f(hiz_kat, 1)} kat",
     govde=f"daha yavaş ({f(seff.loc[RD, 'ms_uctan_uca'], 0)} ↔ {f(seff.loc[YS, 'ms_uctan_uca'], 0)} ms); yine de saniyede ~{1000 / seff.loc[RD, 'ms_uctan_uca']:.0f} görüntü")
kart(sl, 9.75, 3.9, 2.7, 1.65, buyuk="n ≈ s", koyu=True, cizgi=ACC,
     govde=f"YOLO26s, YOLO26n'den yalnız +{f(100 * (mS[0] - mN[0]), 1)} puan; hız farkı yok denecek kadar az")

# 12 — SEG grafikler: ölçütler + IoU dağılımı
dz = {m: iou_dilim(m) for m in MODELLER}
sl = slayt(B(3, "Bölütleme"), "Ölçütler ve görüntü başına başarı",
           not_="(≈0:35) Soldaki grafik aynı notları çubuklarla gösteriyor; çubuğun üstündeki ince çizgi üç deneme arasındaki oynama, "
                "kısaysa model istikrarlı. Sağdaki grafik test fotoğraflarını örtüşme puanına göre gruplara ayırıyor. En sağdaki grup "
                f"neredeyse kusursuz boyamalar: RF-DETR'da her 100 fotoğraftan {100 * dz[RD][4]:.0f} tanesi burada, orta boy YOLO'da "
                f"{100 * dz[YS][4]:.0f} tanesi. En soldaki grup ise hastalığın hiç bulunamadığı fotoğraflar: 100 fotoğrafta "
                f"RF-DETR'da {100 * dz[RD][0]:.0f}, küçük YOLO'da {100 * dz[YN][0]:.0f} tane.")
resim(sl, sekil_seg_olcutler(), 0.9, 1.75, 5.65, 3.75)
resim(sl, sekil_seg_iou_dagilim(), 6.8, 1.75, 5.65, 3.75)
yan_not(sl, 0.9, 5.75, 5.65, 0.85, "**(a)** Test ölçütleri, 3 tohum ortalaması ± std. RF-DETR dört ölçütte de önde ve en kararlı model.")
yan_not(sl, 6.8, 5.75, 5.65, 0.85, f"**(b)** Görüntü başına IoU. IoU ≥ 0,9 olan görüntü: RF-DETR {pct(dz[RD][4], 0)}, "
        f"YOLO26s {pct(dz[YS][4], 0)}, YOLO26n {pct(dz[YN][4], 0)}.")

# 13 — Hız-doğruluk + eğitim eğrileri
sl = slayt(B(3, "Bölütleme"), "Hız–doğruluk dengesi ve eğitim seyri",
           not_="(≈0:30) Sol grafikte yukarı çıktıkça model daha doğru, sağa gittikçe daha yavaş; noktanın büyüklüğü modelin büyüklüğü. "
                "Hiçbiri sol üst köşede değil: ya hızı ya doğruluğu seçiyoruz. Sağdaki eğriler eğitim boyunca ara sınav notunun nasıl "
                "yükseldiğini gösteriyor; her adım, modelin bütün eğitim fotoğraflarını bir kez baştan sona görmesi. RF-DETR "
                f"{min(seg_epoch[RD])}–{max(seg_epoch[RD])}. turda kendiliğinden duruyor, çünkü notu artık yükselmiyor. Altı YOLO "
                f"eğitiminin {sum(e >= 100 for e in ep_y)} tanesi ise koyduğumuz 100 tur sınırına kadar yükselmeye devam ediyor.")
resim(sl, sekil_seg_hiz(), 0.9, 1.75, 5.65, 3.75)
resim(sl, sekil_seg_egri(), 6.8, 1.75, 5.65, 3.75)
yan_not(sl, 0.9, 5.75, 5.65, 0.85, f"**(a)** Sunucuda en doğru sonuç için RF-DETR ({f(seff.loc[RD, 'ms_uctan_uca'], 0)} ms); "
        f"cihazda anlık çalışma için YOLO26s ({f(seff.loc[YS, 'ms_uctan_uca'], 0)} ms, {seff.loc[YS, 'gpu_bellek_mb']:.0f} MB).")
yan_not(sl, 6.8, 5.75, 5.65, 0.85, f"**(b)** RF-DETR {min(seg_epoch[RD])}–{max(seg_epoch[RD])}. epoch'ta erken durdu; "
        f"6 YOLO koşusunun {sum(e >= 100 for e in ep_y)}'i 100 epoch sınırına ulaştı.")

# 14 — Örnek tahminler (ham tahminler varsa)
ornek = sekil_ornek_tahminler()
if ornek:
    p, iou = ornek
    rf_iyi = [c for y, r, c in iou if r > y + 0.02]
    yolo_iyi = [c for y, r, c in iou if y > r + 0.02]
    en_fark = max(iou, key=lambda t: t[1] - t[0])
    sl = slayt(B(3, "Bölütleme"), "Örnek tahminler: tipik test görüntüleri",
               not_="(≈0:30) Şimdi sayılar yerine gözle bakalım. Her sütun bir hastalık. En üstte doğru cevap, yani elle çizilen bölge; "
                    "altında YOLO'nun, en altta RF-DETR'ın boyaması. Bu fotoğrafları en iyiler arasından seçmedim; her hastalık için "
                    f"ortalama zorlukta bir fotoğraf aldım. Yedi örnekten {len(rf_iyi)} tanesinde RF-DETR açıkça daha iyi; en "
                    f"çarpıcısı {SOZ[UZUN[en_fark[2]]]}: YOLO boyayı yandaki yaprağa da taşırıyor. "
                    + (f"{' ve '.join(SOZ[UZUN[c]] for c in yolo_iyi).capitalize()} örnek{'ler' if len(yolo_iyi) > 1 else ''}inde "
                       "ise YOLO biraz daha iyi. Yani tek tek fotoğraflarda sıra değişebiliyor, ama bütün sınavın ortalamasında "
                       "RF-DETR önde." if yolo_iyi else ""))
    resim(sl, p, 0.9, 1.98, 11.55, 4.42)
    yazi(sl, 0.9, 1.62, 11.55, 0.3, "Seçim: her sınıftan, temiz testte RF-DETR IoU'su sınıf ortancasına en yakın görüntü (en iyi/en kötü değil). "
         "Satırlar: gerçek · YOLO26s · RF-DETR.", 11, renk=TEXT)
    renk_cipleri(sl, 0.9, 6.5, C.CLASSES)

# 15 — Sınıf bazında IoU
pcl = {c: (spcm(YS, c, "iou"), spcm(RD, c, "iou")) for c in C.CLASSES}
kaz = sorted(C.CLASSES, key=lambda c: pcl[c][1] - pcl[c][0], reverse=True)
zor = min(C.CLASSES, key=lambda c: spcm(RD, c, "ap50_95"))
kolay = sorted(C.CLASSES, key=lambda c: spcm(RD, c, "iou"), reverse=True)[:2]
sl = slayt(B(4), "Sınıf bazında bölütleme başarısı",
           not_="(≈0:30) Bu grafik her hastalık için örtüşme puanını ayrı gösteriyor. "
                f"{SOZ[kolay[0]].capitalize()} ve {SOZ[kolay[1]]} en kolayları. "
                f"RF-DETR en çok {SOZ[kaz[0]]} ve {SOZ[kaz[1]]} hastalıklarında fark yaratıyor. Sınırları hassas çizmeyi ölçen en "
                f"sıkı notta ise en zoru {SOZ[zor]}"
                + (": ders kitabında en az fotoğrafı olan hastalık bu. Az örnekle öğrenmek insan için de, model için de zor."
                   if zor == en_az else "."))
resim(sl, sekil_seg_sinif(), 0.9, 1.75, 11.55, 3.75)
yan_not(sl, 0.9, 5.7, 3.7, 0.9, f"**RF-DETR'ın en büyük kazancı:** {SHORT[kaz[0]]} (IoU {f(pcl[kaz[0]][0], 2)} → {f(pcl[kaz[0]][1], 2)}) "
        f"ve {SHORT[kaz[1]]} ({f(pcl[kaz[1]][0], 2)} → {f(pcl[kaz[1]][1], 2)})")
yan_not(sl, 4.83, 5.7, 3.7, 0.9, f"**En zor:** {SHORT[zor]}; üç modelde de maske AP50-95 ≈ {f(spcm(RD, zor, 'ap50_95'), 2)}, en az eğitim örneği")
yan_not(sl, 8.76, 5.7, 3.7, 0.9, f"**PM Fruit:** YOLO26n IoU {f(spcm(YN, 'Powdery Mildew Fruit', 'iou'), 2)}, belirgin biçimde geride; "
        "small boy ve RF-DETR çok daha iyi")

# 16 — Dikkat maddesi: meyve/yaprak karışması
sl = slayt(B(4, "Dikkat maddesi"), "Meyve ↔ yaprak karışması iki görevde de düşük",
           not_="(≈0:45) Hocamızın özellikle sorduğu bir konu vardı: model meyve hastalığını yaprak hastalığıyla karıştırıyor mu? "
                "Kareli tablolar bunu gösteriyor: satırlar gerçek hastalık, sütunlar modelin tahmini; çapraz çizgideki koyu kareler "
                "doğru cevaplar. Hastalıkları yaprak, meyve ve çiçek diye üç gruba topladık. Etiket koyma görevinde gruplar arası "
                f"karışma yalnız {yuzde(cgk.loc['gruplar_arasi_toplam', 'yolo26n-cls'], 1)}; o da çoğunlukla yaprakla meyvenin "
                "aynı karede olduğu fotoğraflarda. Boyama görevinde her leke kendi yerinde değerlendirildiği için bu oran RF-DETR'da "
                f"{yuzde(sgk.loc['gruplar_arasi_toplam', RD], 2)}'e iniyor; en kötü modelde bile her bin lekeden en çok "
                f"{math.ceil(1000 * sgk.loc['gruplar_arasi_toplam'].max())} tanesi. Yani model yaprakla meyveyi ayırabiliyor; asıl zorluk aynı "
                "organdaki birbirine benzeyen hastalıklar.")
cm_seg = sum(seg.load_instance_confusion(s_) for s_ in RUNS[RD])
resim(sl, sekil_matris(cm_cls, "cls_matris", "(a) Sınıflandırma · YOLO26n-cls"), 0.9, 1.72, 3.95, 3.75, cerceve=True)
resim(sl, sekil_matris(cm_seg, "seg_matris", "(b) Bölütleme · RF-DETR", "fazladan", "kaçırıldı"), 5.0, 1.72, 3.95, 3.75)
yazi(sl, 0.9, 5.5, 8.05, 0.3, "Üç tohum toplamı, satır normalize. Bölütlemede lezyonlar IoU ≥ 0,5 ile eşleştirildi; "
     "son sütun kaçırılan, son satır fazladan çizilen lezyon.", 10.5, MUTED)
satir = [["YOLO26n-cls", pct(cgk.loc["yaprak->meyve", "yolo26n-cls"]), pct(cgk.loc["meyve->yaprak", "yolo26n-cls"]), pct(cgk.loc["gruplar_arasi_toplam", "yolo26n-cls"])],
         ["YOLO26s-cls", pct(cgk.loc["yaprak->meyve", "yolo26s-cls"]), pct(cgk.loc["meyve->yaprak", "yolo26s-cls"]), pct(cgk.loc["gruplar_arasi_toplam", "yolo26s-cls"])]]
satir += [[f"{KISA[m]} (seg)", pct(sgk.loc["yaprak->meyve", m], 2), pct(sgk.loc["meyve->yaprak", m], 2), pct(sgk.loc["gruplar_arasi_toplam", m], 2)]
          for m in MODELLER]
tablo(sl, 9.15, 1.85, 3.3, ["Model", "Y→M", "M→Y", "Top."], satir, [1.4, 0.7, 0.7, 0.65], vurgu=(4,), size=10,
      satir_h=0.34)
yazi(sl, 9.15, 3.95, 3.3, 0.3, "Y→M: yaprak hastalığı meyve sanıldı.", 10, MUTED)
kart(sl, 9.15, 4.35, 3.3, 1.1, buyuk=f"{pct(cgk.loc['gruplar_arasi_toplam', 'yolo26n-cls'])} → {pct(sgk.loc['gruplar_arasi_toplam', RD], 2)}",
     buyuk_size=22, cizgi=ACC, govde="gruplar arası karışma: CLS → SEG")
yan_not(sl, 0.9, 5.95, 11.55, 0.75, "Model organı doğru ayırıyor; asıl karışma **aynı organdaki benzer hastalıklar** arasında: "
        "PM Fruit → Gray Mold, Anthracnose → Gray Mold, Leaf Spot → Angular Leafspot.")

# 17 — CLS en kötü 10
sl = slayt(B(4, "Sınıflandırma"), "Sınıflandırma: en kötü 10 tahmin",
           not_="(≈0:30) Modelin en çok yanıldığı on fotoğrafa baktık; öğretmenin sınavda en çok yanlış yapılan soruları incelemesi "
                "gibi. Yanlışların çoğu benzer meyve hastalıklarında: beyaz toz tabakası kurşuni küfe benziyor ve model bunda çok "
                "emin bir şekilde yanılıyor. Bir de olgunlaşmamış yeşil meyvedeki hastalık var; eğitimde böyle örnek azdı. Biri iki "
                "yaprak lekesinin karışması, biri de elde tutulan, arkası kalabalık bir yaprak. İlginç bir ayrıntı: bu on fotoğrafın "
                "dördü aslında neredeyse aynı iki fotoğraf çifti.")
tiles = kareler("cls_en_kotu10.png", "cls_kotu", 2, 5)
for k, (_, r) in enumerate(cw10.iterrows()):
    i, j = divmod(k, 5)
    x, y = 0.9 + j * 1.5, 1.8 + i * 2.35
    resim(sl, tiles[i, j], x, y, 1.38, 1.38)
    yazi(sl, x - 0.04, y + 1.45, 1.46, 0.8, [f"**{SHORT[r.gercek]}**", f"→ {SHORT[r.tahmin]} ({f(r.tahmin_guveni, 2)})"], 10,
         ACC_D if r.gruplar_arasi else TEXT, hiza=PP_ALIGN.CENTER, bosluk=0)
for k, (b, g) in enumerate([("Benzer meyve hastalıkları (8/10)", "Beyaz toz örtüsü ↔ kurşuni küf tüyleri; model ≥ 0,97 güvenle yanılıyor."),
                            ("Ham meyvede antraknoz", "Eğitimde az görülen görünüm; soluk doku kurşuni küfe benziyor."),
                            ("Yaprak lekeleri arası", "Küçük, dağınık lekeler: Leaf Spot → Angular Leafspot."),
                            ("Alışılmadık kadraj (tek grup hatası)", "Elde tutulan, kalabalık arka planlı yaprak.")]):
    kart(sl, 8.6, 1.8 + k * 1.17, 3.85, 1.05, baslik=b, govde=g, baslik_size=13, govde_size=11, cizgi=ACC if k == 0 else BLUE)

# 18 — SEG en kötü 10
tiles = kareler("seg_en_kotu10.png", "seg_kotu", 5, 6)
w10_idx = {r.stem: k for k, r in sw10.iterrows()}
sifir = {k: int((seg.load_per_image(seg.parse_run(k)).iou_goruntu == 0).sum()) for k in (SEC_Y, SEC_R)}
sl = slayt(B(4, "Bölütleme"), "Bölütleme: en kötü 10 tahminde dört hata türü",
           not_="(≈0:40) Boyama görevinde de en kötü on fotoğrafa baktık; bunlarda iki model de hastalıklı yeri tutturamamış. Dört tür "
                "hata var, her birinden bir örnek koydum. Birincisi: soluk, renksiz yapraktaki lekeler hiç fark edilmiyor. İkincisi: "
                "doğru yer bulunuyor ama yanlış hastalık adıyla boyanıyor; ilk görevdeki karışmanın aynısı. Üçüncüsü: nadiren bir "
                "yaprak meyve küfü diye boyanıyor. Dördüncüsü modelin değil, verinin sorunu: kimi fotoğrafta lekeler tek tek, kimisinde "
                "bütün yaprak tek parça çizilmiş; hatta burada modelin bulduğu küf çizilmemiş olduğu için hata sayılıyor.")
ornekler = [("Kaçırılan lezyon", "angular_leafspot397", "Soluk, düşük kontrastlı yaprakta iki model de hiçbir şey çizmedi."),
            ("Doğru bölge, yanlış yaprak lekesi", "leaf_spot497", "Leaf Spot → Angular Leafspot: sınıflandırmadaki karışmanın aynısı."),
            ("Organ dışı yanlış sınıf", "angular_leafspot355", "YOLO yaprağı Gray Mold diye boyadı (az görülen yaprak → meyve hatası)."),
            ("Etiket tutarsızlığı", "gray_mold517", "Modeller etiketlenmemiş başka bir küf buldu, etiketli küçük bölgeyi kaçırdı.")]
for k, (b, stem, g) in enumerate(ornekler):
    i = w10_idx[stem]
    row, col0 = i // 2, (i % 2) * 3
    x, y = 0.9 + (k % 2) * 5.85, 1.78 + (k // 2) * 2.45
    yazi(sl, x, y, 5.6, 0.3, f"**{b}** · {stem}", 12, NAVY)
    for j, et in enumerate(["gerçek", "YOLO26s", "RF-DETR"]):
        resim(sl, tiles[row, col0 + j], x + j * 1.37, y + 0.33, 1.3, 1.3, cerceve=False)
        yazi(sl, x + j * 1.37, y + 1.65, 1.3, 0.25, et, 10, MUTED, hiza=PP_ALIGN.CENTER)
    yazi(sl, x + 4.15, y + 0.33, 1.55, 1.6, g, 10.5, TEXT)
renk_cipleri(sl, 0.9, 6.62, [c for c in C.CLASSES], size=10)
yazi(sl, 6.4, 6.62, 6.05, 0.3, f"IoU = 0 olan test görüntüsü: YOLO26s {sifir[SEC_Y]}, RF-DETR {sifir[SEC_R]} / {n_test}",
     10, MUTED, hiza=PP_ALIGN.RIGHT)
ACIKLAMA_SEG_KOTU = (f"Örnek düzeyinde asıl hata kaçırma: RF-DETR gerçek lezyonların {pct(kacir_r)}'ünü, "
                     f"YOLO26n {pct(kacir_n)}'ini hiç bulamadı.")

# 19 — Sonuç
sl = slayt(B(5), "Bulgular, öneri ve sınırlılıklar",
           not_="(≈0:35) Toparlayalım. Fotoğrafa etiket koymak için küçük model yeterli; modeli büyütmek yerine fotoğrafı daha net "
                "vermek daha çok işe yarıyor. Hastalıklı yeri boyamakta RF-DETR daha başarılı ama daha yavaş ve büyük; YOLO ise hızlı "
                "ve hafif. Bu yüzden öneri kullanım yerine göre değişiyor: fotoğraflar güçlü bir bilgisayarda incelenecekse RF-DETR, "
                "telefonda anında sonuç gerekiyorsa YOLO. Meyve ve yaprak hastalıkları nadiren karışıyor. Çalışmanın sınırlarını da "
                "açıkça yazdık; özellikle daha tutarlı etiketler sonuçları iyileştirebilir. Dinlediğiniz için teşekkür ederim.")
bul = [f"**Sınıflandırma:** nano model small'dan kötü değil; 384 piksel doğruluğu {f(nN[0], 3)} → {f(nR[0], 3)} çıkardı.",
       f"**Bölütleme:** RF-DETR mAP50-95 {f(mR[0], 3)} ↔ YOLO26s {f(mS[0], 3)}; anlamlı fark (Wilcoxon), {f(hiz_kat, 1)} kat yavaş.",
       f"**Dikkat maddesi:** meyve ↔ yaprak karışması CLS'de {pct(cgk.loc['gruplar_arasi_toplam', 'yolo26n-cls'])}, SEG'de ≤ {pct(sgk.loc['gruplar_arasi_toplam'].max(), 2)}.",
       f"**Asıl hata:** benzer meyve hastalıkları (CLS) ve kaçırılan küçük/soluk lezyonlar (SEG). {ACIKLAMA_SEG_KOTU}"]
kutu(sl, 0.9, 1.85, 7.4, 3.0, BEYAZ)
kutu(sl, 0.9, 1.85, 7.4, 0.05, ACC)
yazi(sl, 1.1, 2.0, 7.0, 2.8, bul, 13, TEXT, bosluk=8, madde=True)
kart(sl, 8.6, 1.85, 3.85, 3.0, koyu=True, cizgi=ACC, baslik="Öneri",
     govde=["Fotoğraf sunucuda incelenecekse → **RF-DETR Seg**", "", "Telefonda anlık çalışacaksa → **YOLO26s-seg**", "",
            "Sınıflandırma için → **YOLO26n-cls, 384 piksel**"])
yazi(sl, 0.9, 5.05, 11.5, 0.3, "SINIRLILIKLAR", 12, ACC_D, True, aralik=200)
for k, (b, g) in enumerate([("Sızıntılı doğrulama", f"Doğrulamanın en az {pct(dup['val_leaked'] / n_val, 0)}'i sızıntılı → val skorları iyimser."),
                            ("Hiperparametre araması yok", "Her aile kendi varsayılan ayarlarıyla; YOLO-seg çoğu koşuda 100 epoch sınırında."),
                            ("Etiket stili tutarsız", "Kimi görüntüde tek tek leke, kimisinde bütün yaprak; en az bir yanlış etiket.")]):
    kart(sl, 0.9 + k * 3.95, 5.4, 3.6, 1.3, baslik=b, govde=g, cizgi=ACC, baslik_size=14, govde_size=11)

# 20 — Kaynakça
sl = slayt(B(5), "Kaynakça", not_="(Gerekirse) Bu sayfada kullandığım veri kümesinin, modellerin ve yöntemlerin kaynakları var. Kodların ve "
                         "çalıştırılabilir defterlerin hepsi GitHub'da herkese açık.")
KAY = ["Afzaal, U., Bhattarai, B., Pandeya, Y. R., Lee, J. (2021). An instance segmentation model for strawberry diseases based on Mask R-CNN. Sensors, 21(19), 6565.",
       "Afzaal, U. (2021). Strawberry Disease Detection Dataset [Veri kümesi]. Kaggle.",
       "Jocher, G., Qiu, J., Chaurasia, A. Ultralytics YOLO (YOLO26), sürüm 8.4 [Yazılım]. github.com/ultralytics/ultralytics",
       "Roboflow. RF-DETR: Real-time detection transformer, sürüm 1.12 [Yazılım]. github.com/roboflow/rf-detr",
       "Carion, N. vd. (2020). End-to-end object detection with transformers. ECCV.",
       "Oquab, M. vd. (2024). DINOv2: Learning robust visual features without supervision. TMLR.",
       "He, K., Gkioxari, G., Dollár, P., Girshick, R. (2017). Mask R-CNN. ICCV.",
       "Lin, T.-Y. vd. (2014). Microsoft COCO: Common objects in context. ECCV.",
       "Russell, B. C. vd. (2008). LabelMe: A database and web-based tool for image annotation. IJCV, 77.",
       "Roboflow, Inc. (2026). Roboflow [Yazılım]. roboflow.com",
       "Zauner, C. (2010). Implementation and benchmarking of perceptual image hash functions. Yüksek lisans tezi, Hagenberg.",
       "McNemar, Q. (1947). Note on the sampling error of the difference between correlated proportions. Psychometrika, 12(2).",
       "Wilcoxon, F. (1945). Individual comparisons by ranking methods. Biometrics Bulletin, 1(6).",
       "Dice, L. R. (1945). Measures of the amount of ecologic association between species. Ecology, 26(3).",
       "Efron, B., Tibshirani, R. J. (1993). An Introduction to the Bootstrap. Chapman & Hall/CRC."]
yari = (len(KAY) + 1) // 2
for s_, grup in enumerate((KAY[:yari], KAY[yari:])):
    yazi(sl, 0.9 + s_ * 5.9, 1.8, 5.6, 4.15, [f"**[{k + 1 + s_ * yari}]** {t}" for k, t in enumerate(grup)], 11, TEXT, bosluk=5)

REPO = "github.com/toprakozkale/derin-ogrenme-odev13"
yan_not(sl, 0.9, 6.05, 11.55, 0.65, f"**Kod ve çalıştırılabilir Colab defterleri:** {REPO} (notebooks/01–03)", 12)

altbilgiler()
OUT.parent.mkdir(exist_ok=True)
prs.save(OUT)
toplam = 0
for sl in SLAYTLAR:
    m_ = re.match(r"\(≈(\d+):(\d+)\)", sl.notes_slide.notes_text_frame.text)
    toplam += int(m_.group(1)) * 60 + int(m_.group(2)) if m_ else 0
print(f"✓ {OUT.relative_to(ROOT)}: {len(SLAYTLAR)} slayt, notlara göre ≈ {toplam // 60}:{toplam % 60:02d} dk"
      + ("" if ornek else " (örnek tahmin slaytı yok: ham tahminler yerelde değil)"))

if "--pdf" in sys.argv:
    pdf = OUT.with_suffix(".pdf")
    pdf.unlink(missing_ok=True)
    subprocess.run(["open", "-a", "Microsoft PowerPoint", str(OUT)], check=True)
    for _ in range(60):  # PowerPoint dosyayı açana kadar bekle (en çok ~2 dk)
        time.sleep(2)
        r = subprocess.run(["osascript", "-e", 'tell application "Microsoft PowerPoint" to count presentations'],
                           capture_output=True, text=True)
        if r.stdout.strip() not in ("", "0"):
            break
    time.sleep(3)
    # Büyük görseller dışa aktarımı uzatabiliyor: AppleScript'in varsayılan 2 dk sınırı yerine 10 dk.
    subprocess.run(["osascript", "-e", "with timeout of 600 seconds",
                    "-e", f'tell application "Microsoft PowerPoint" to save active presentation in (POSIX file "{pdf}") as save as PDF',
                    "-e", 'tell application "Microsoft PowerPoint" to close active presentation saving no',
                    "-e", "end timeout"], check=True)
    print(f"✓ {pdf.relative_to(ROOT)}")
    subprocess.run([sys.executable, str(ROOT / "scripts/build_sunum_notlar.py")], check=True)  # → rapor/sunum_notlar.pdf
