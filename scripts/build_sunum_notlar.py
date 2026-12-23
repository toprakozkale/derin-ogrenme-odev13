"""Konuşmacı notları PDF'i: rapor/sunum_notlar.pdf (A4, sayfa başına iki slayt: slayt görüntüsü + notu + süre).

Kaynak: rapor/sunum.pptx (notlar, başlıklar) ve rapor/sunum.pdf (slayt görüntüleri). İkisi de scripts/build_sunum.py ile
üretilir; bu betik PowerPoint gerektirmez.

    .venv/bin/python scripts/build_sunum_notlar.py
"""
from __future__ import annotations

import re
import textwrap
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pypdfium2 as pdfium
from matplotlib import font_manager
from matplotlib.backends.backend_pdf import PdfPages
from pptx import Presentation

ROOT = Path(__file__).resolve().parents[1]
PPTX, PDF, OUT = ROOT / "rapor/sunum.pptx", ROOT / "rapor/sunum.pdf", ROOT / "rapor/sunum_notlar.pdf"
YAZAR = "Toprak Özkale"
NAVY, TEXT, ACC, SOLUK = "#14233F", "#3D4A5C", "#D2473A", "#8A94A3"

_DF = Path("/Applications/Microsoft PowerPoint.app/Contents/Resources/DFonts")
if (_DF / "Aptos.ttf").exists():
    for f in ("Aptos.ttf", "Aptos-Bold.ttf"):
        font_manager.fontManager.addfont(str(_DF / f))
    plt.rcParams["font.family"] = "Aptos"


def _baslik(sl, i: int) -> str:
    """Slaytın başlığı: bölüm etiketi (BÜYÜK HARF) ve sayfa numarası dışındaki ilk dolu metin."""
    for sh in sl.shapes:
        if not sh.has_text_frame:
            continue
        t = sh.text_frame.text.strip().replace("\n", " ")
        if not t or re.fullmatch(r"\d+ / \d+", t) or (t == t.upper() and "·" in t) or re.fullmatch(r"\d+", t):
            continue
        return t
    return f"Slayt {i}"


def _sure(s: int) -> str:
    return f"{s // 60}:{s % 60:02d}"


pr = Presentation(str(PPTX))
doc = pdfium.PdfDocument(str(PDF))
assert len(doc) == len(pr.slides), f"PDF {len(doc)} sayfa, pptx {len(pr.slides)} slayt: önce build_sunum.py --pdf"
N = len(pr.slides)

slaytlar, toplam = [], 0
for i, sl in enumerate(pr.slides, 1):
    metin = sl.notes_slide.notes_text_frame.text.strip() if sl.has_notes_slide else ""
    m = re.match(r"\(≈(\d+):(\d+)\)\s*", metin)
    sn = int(m.group(1)) * 60 + int(m.group(2)) if m else 0
    toplam += sn
    slaytlar.append(dict(no=i, baslik=_baslik(sl, i), not_=metin[m.end():] if m else metin, sure=sn, toplam=toplam,
                         img=np.asarray(doc[i - 1].render(scale=2.2).to_pil().convert("RGB"))))

# A4 dikey, inç cinsinden yerleşim
W, H, KENAR = 8.27, 11.69, 0.75
ORAN = slaytlar[0]["img"].shape[0] / slaytlar[0]["img"].shape[1]
SATIR, KAR = 0.205, 92                      # 11 pt satır aralığı (inç), satır başına yaklaşık karakter

with PdfPages(OUT) as pp:
    for s0 in range(0, N, 2):
        # Uzun notlu sayfalarda slayt görüntüsü küçülür (en çok 5,0 inç genişlik), iki slayt yine aynı sayfaya sığar
        cift = slaytlar[s0:s0 + 2]
        n_satir = sum(len(textwrap.wrap(s["not_"], KAR) or [""]) for s in cift)
        bos = H - KENAR - 0.45 - 0.75 - len(cift) * (0.3 + 0.18 + 0.38) - n_satir * SATIR
        IMG_H = min(5.0 * ORAN, bos / len(cift))
        IMG_W = IMG_H / ORAN
        fig = plt.figure(figsize=(W, H))
        y = H - KENAR                               # yukarıdan aşağı çizim imleci (inç)
        fig.text(KENAR / W, y / H, f"{YAZAR} · Konuşmacı notları", fontsize=9, color=SOLUK, va="top")
        fig.text(1 - KENAR / W, y / H, f"toplam ≈ {_sure(toplam)} dk", fontsize=9, color=SOLUK, va="top", ha="right")
        y -= 0.45
        for s in cift:
            fig.text(KENAR / W, y / H, f"{s['no']} / {N}", fontsize=12, color=ACC, weight="bold", va="top")
            fig.text((KENAR + 0.75) / W, y / H, s["baslik"], fontsize=12, color=NAVY, weight="bold", va="top")
            sag = f"≈ {_sure(s['sure'])}  ·  bitince {_sure(s['toplam'])}" if s["sure"] else "süre ayrılmadı"
            fig.text(1 - KENAR / W, y / H, sag, fontsize=10, color=TEXT, va="top", ha="right")
            y -= 0.3
            ax = fig.add_axes(((W - IMG_W) / 2 / W, (y - IMG_H) / H, IMG_W / W, IMG_H / H))
            ax.imshow(s["img"]); ax.set_xticks([]); ax.set_yticks([])
            for sp in ax.spines.values():
                sp.set_color("#C9CED6"); sp.set_linewidth(0.6)
            y -= IMG_H + 0.18
            satirlar = textwrap.wrap(s["not_"], KAR) or ["(Bu slayt için not yok.)"]
            fig.text(KENAR / W, y / H, "\n".join(satirlar), fontsize=11, color=TEXT, va="top", linespacing=1.35)
            y -= len(satirlar) * SATIR + 0.38
            assert y > 0.6, f"{s['no']}. slaytın notu sayfaya sığmıyor"
        fig.text(0.5, 0.45 / H, f"{s0 // 2 + 1} / {(N + 1) // 2}", fontsize=9, color=SOLUK, ha="center")
        pp.savefig(fig)
        plt.close(fig)
    d = pp.infodict()
    d["Title"], d["Author"] = "Çilek Hastalığı — konuşmacı notları", YAZAR

print(f"✓ {OUT.relative_to(ROOT)}: {N} slayt, {(N + 1) // 2} sayfa, notlara göre ≈ {_sure(toplam)} dk")
