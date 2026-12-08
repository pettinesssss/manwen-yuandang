"""拿广禄本书前的原档书影，去 1969 版切好的单页图里找是哪一页（ORB 特征点匹配）。

用法：uv run python scripts/match_plates.py <广禄PDF> <页号,页号,...> <单页图目录> [<单页图目录> ...]
输出：每张书影匹配得分最高的前 5 张单页图。
"""
import sys
from pathlib import Path

import cv2
import numpy as np
import pymupdf as fitz

SIZE = 900  # 比较前统一缩到这个高度


def prep(gray: np.ndarray) -> np.ndarray:
    s = SIZE / gray.shape[0]
    g = cv2.resize(gray, (int(gray.shape[1] * s), SIZE), interpolation=cv2.INTER_AREA)
    return cv2.adaptiveThreshold(g, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY, 31, 15)


def plate_image(doc, pno: int) -> np.ndarray:
    pix = doc[pno - 1].get_pixmap(dpi=150, colorspace=fitz.csGRAY)
    g = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width)
    h, w = g.shape
    return g[int(h * 0.08): int(h * 0.90), int(w * 0.05): int(w * 0.95)]  # 去掉书眉和图注


def main():
    doc = fitz.open(sys.argv[1])
    pnos = [int(x) for x in sys.argv[2].split(",")]
    files = [f for d in sys.argv[3:] for f in sorted(Path(d).glob("*.png"))]
    orb = cv2.ORB_create(3000)
    bf = cv2.BFMatcher(cv2.NORM_HAMMING)
    cand = []
    for f in files:
        g = cv2.imread(str(f), cv2.IMREAD_GRAYSCALE)
        kp, des = orb.detectAndCompute(prep(g), None)
        if des is not None:
            cand.append((f.name, kp, des))
    for pno in pnos:
        kp1, des1 = orb.detectAndCompute(prep(plate_image(doc, pno)), None)
        scores = []
        for name, kp2, des2 in cand:
            ms = bf.knnMatch(des1, des2, k=2)
            good = [m for m, n in (p for p in ms if len(p) == 2) if m.distance < 0.75 * n.distance]
            inl = 0
            if len(good) >= 8:
                src = np.float32([kp1[m.queryIdx].pt for m in good])
                dst = np.float32([kp2[m.trainIdx].pt for m in good])
                _, mask = cv2.findHomography(src, dst, cv2.RANSAC, 8.0)
                inl = int(mask.sum()) if mask is not None else 0
            scores.append((inl, name))
        scores.sort(reverse=True)
        print("plate p%d:" % pno, scores[:5])


if __name__ == "__main__":
    main()
