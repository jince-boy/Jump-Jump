# -*- coding: utf-8 -*-
"""
微信跳一跳 - 棋子 / 目标平台识别 & 按压时间计算

算法要点:
  1. 棋子: numpy 颜色匹配 → 底座最底行取均值 → 向上偏移半个底座高度
  2. 目标: 白点优先; 否则从顶向下扫描与背景色差 → 最宽行 = 菱形顶面中心
  3. 距离: 欧几里得 √(Δx² + Δy²)
  4. 系数: press_ms = dist × PRESS_COEFF × (1080 / 截图宽度)
"""

import math
import numpy as np
from PIL import Image
from typing import Tuple

# ── 按压系数 ─────────────────────────────────────────────
# 基准值: 1080 像素宽截图下 press_ms ≈ euclidean_dist × PRESS_COEFF
# 跳远了就调大, 跳近了就调小; 一般在 1.35 ~ 1.45 之间
PRESS_COEFF = 1.333
REFERENCE_WIDTH = 1080

# ── 棋子颜色范围 (RGB) ───────────────────────────────────
# 深蓝紫色的身体 + 底座, 涵盖不同亮度/对比度下的容差
PIECE_COLOR_LO = np.array([35, 35, 70])
PIECE_COLOR_HI = np.array([90, 90, 145])


# ═════════════════════════════════════════════════════════
#  公开接口
# ═════════════════════════════════════════════════════════

def find_piece_and_board(im: Image.Image) -> Tuple[float, float, float, float]:
    """
    识别棋子和目标平台的中心坐标
    返回 (piece_x, piece_y, board_x, board_y); 识别失败返回全 0
    """
    px = np.array(im)
    w, h = im.size

    piece_x, piece_y = _find_piece(px, w, h)
    if piece_x == 0:
        return 0, 0, 0, 0

    board_x, board_y = _find_board(px, w, h, piece_x, piece_y)
    if board_x == 0:
        return 0, 0, 0, 0

    return piece_x, piece_y, board_x, board_y


def calculate_press_time(
    piece_x: float, piece_y: float,
    board_x: float, board_y: float,
    width: int, height: int,
    coeff: float = PRESS_COEFF,
) -> int:
    """
    按压时间 (毫秒) = 欧几里得距离 × coeff × (1080 / 截图宽度)
    """
    dist = math.sqrt((board_x - piece_x) ** 2 + (board_y - piece_y) ** 2)
    if dist < 10:
        return 200
    k = coeff * (REFERENCE_WIDTH / width)
    ms = int(dist * k)
    return max(min(ms, 2500), 200)


# ═════════════════════════════════════════════════════════
#  棋子识别
# ═════════════════════════════════════════════════════════

def _find_piece(px: np.ndarray, w: int, h: int) -> Tuple[float, float]:
    """
    用颜色范围匹配棋子像素, 取底座最底行的 x 均值作为水平中心,
    y 从底部向上偏移半个底座高度作为落点中心.
    """
    y_lo = int(h * 0.2)
    y_hi = int(h * 0.85)
    region = px[y_lo:y_hi]

    mask = np.all((region >= PIECE_COLOR_LO) & (region <= PIECE_COLOR_HI), axis=2)
    ys, xs = np.where(mask)
    if len(ys) < 10:
        return 0.0, 0.0

    ys_abs = ys + y_lo
    y_bottom = int(np.max(ys_abs))

    bottom_xs = xs[ys_abs >= y_bottom - 3]
    if len(bottom_xs) == 0:
        return 0.0, 0.0

    piece_x = float(np.mean(bottom_xs))
    base_half = max(w // 80, 8)
    piece_y = float(y_bottom - base_half)
    return piece_x, piece_y


# ═════════════════════════════════════════════════════════
#  目标平台识别
# ═════════════════════════════════════════════════════════

def _sample_background(px: np.ndarray, w: int, h: int) -> np.ndarray:
    """从截图最顶部多点采样背景色 (取中位数, 抗干扰)"""
    y = max(int(h * 0.05), 0)
    cols = [3, w // 4, w // 2, w * 3 // 4, min(w - 4, w - 1)]
    samples = np.array([px[y, c] for c in cols], dtype=float)
    return np.median(samples, axis=0)


def _find_board(
    px: np.ndarray, w: int, h: int,
    piece_x: float, piece_y: float,
) -> Tuple[float, float]:
    """
    先试白色中心点 (上次跳到正中会出现), 再用顶边 + 最宽行定位平台中心.
    只在棋子对侧扫描, 避免误检当前平台.
    """
    piece_hw = max(w // 18, 20)

    y_lo = int(h * 0.15)
    y_hi = int(h * 0.65)

    if piece_x < w / 2:
        sx, ex = int(w * 0.3), w
    else:
        sx, ex = 0, int(w * 0.7)

    # ── 方法 1: 白色中心圆点 ──
    bx, by = _try_white_dot(px, w, h, y_lo, y_hi, sx, ex, piece_x, piece_hw)
    if bx > 0:
        return bx, by

    # ── 方法 2: 与背景色差 → 顶边 → 最宽行 ──
    bg = _sample_background(px, w, h)
    region = px[y_lo:y_hi, sx:ex].astype(float)
    rh, rw = region.shape[:2]

    diff = np.sum(np.abs(region - bg), axis=2)

    col_idx = np.arange(rw) + sx
    diff[:, np.abs(col_idx - piece_x) < piece_hw] = 0

    threshold = 25
    sig = diff > threshold
    row_counts = np.sum(sig, axis=1)
    candidates = np.where(row_counts >= 3)[0]
    if len(candidates) == 0:
        return 0.0, 0.0

    first = candidates[0]
    board_y_top = y_lo + first

    max_span = 0
    best_x = 0.0
    best_y = float(board_y_top)
    limit = min(first + int(h * 0.25), rh)

    for dy in range(limit - first):
        row = sig[first + dy]
        xs_arr = np.where(row)[0]
        if len(xs_arr) < 3:
            if dy > 10 and max_span > 0:
                break
            continue
        span = int(xs_arr[-1] - xs_arr[0])
        if span > max_span:
            max_span = span
            best_x = float((xs_arr[0] + xs_arr[-1]) / 2) + sx
            best_y = float(board_y_top + dy)
        elif max_span > 10 and span < max_span * 0.5:
            break

    return best_x, best_y


def _try_white_dot(
    px: np.ndarray, w: int, h: int,
    y_lo: int, y_hi: int,
    sx: int, ex: int,
    piece_x: float, piece_hw: int,
) -> Tuple[float, float]:
    """
    检测完美落点后出现的白色小圆点 (RGB > 240).
    它精确标记了目标平台的正中心.
    """
    for y in range(y_lo, y_hi, 2):
        row = px[y, sx:ex]
        white_mask = np.all(row > 240, axis=1)
        cnt = int(np.sum(white_mask))
        if cnt < 2 or cnt > 25:
            continue
        wxs = np.where(white_mask)[0] + sx
        wxs = wxs[np.abs(wxs - piece_x) > piece_hw * 1.5]
        if len(wxs) < 2:
            continue
        span = int(wxs[-1] - wxs[0])
        if span > w * 0.12 or span < 2:
            continue
        return float(np.mean(wxs)), float(y)
    return 0.0, 0.0
