# -*- coding: utf-8 -*-
"""
微信跳一跳 PC 端辅助 - 手动点击模式

F2 连续  F3 单次  F4 暂停
长按 Space 放大镜跟随光标
PageUp/Down 调系数  右键/ESC 停止
"""

import ctypes
import math
import sys
import time

import pyautogui
from PyQt5.QtCore import Qt, QPoint, QTimer
from PyQt5.QtGui import QPainter, QColor, QPen, QFont, QPixmap, QCursor
from PyQt5.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QPushButton, QMainWindow,
)

from game_detector import PRESS_COEFF, REFERENCE_WIDTH

pyautogui.FAILSAFE = True
pyautogui.PAUSE = 0.05


# ═══════════════════════════════════════════════════════════
#  瞄准镜光标
# ═══════════════════════════════════════════════════════════

def _create_target_cursor() -> QCursor:
    s = 48
    c = s // 2
    r = 15
    gap = 4

    pm = QPixmap(s, s)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)

    for color, w in [(QColor(255, 255, 255, 200), 3), (QColor(255, 80, 0, 230), 2)]:
        p.setPen(QPen(color, w))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(c - r, c - r, r * 2, r * 2)
        p.drawLine(1, c, c - gap, c)
        p.drawLine(c + gap, c, s - 2, c)
        p.drawLine(c, 1, c, c - gap)
        p.drawLine(c, c + gap, c, s - 2)

    p.setPen(Qt.NoPen)
    p.setBrush(QColor(255, 0, 0))
    p.drawEllipse(c - 2, c - 2, 5, 5)
    p.end()
    return QCursor(pm, c, c)


_TARGET_CURSOR = None


def _get_target_cursor():
    global _TARGET_CURSOR
    if _TARGET_CURSOR is None:
        _TARGET_CURSOR = _create_target_cursor()
    return _TARGET_CURSOR


# ═══════════════════════════════════════════════════════════
#  放大镜 — 长按 Space 实时跟随光标, 鼠标穿透
# ═══════════════════════════════════════════════════════════

class MagnifierPopup(QWidget):
    ZOOM = 4
    CAP_R = 45
    FPS_MS = 50

    def __init__(self):
        super().__init__()
        self.setWindowFlags(
            Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
        )
        self._pixmap = None
        ds = self.CAP_R * 2 * self.ZOOM + 4
        self.setFixedSize(ds, ds)

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._click_through_done = False

    def _ensure_click_through(self):
        if self._click_through_done:
            return
        try:
            hwnd = int(self.winId())
            ex = ctypes.windll.user32.GetWindowLongW(hwnd, -20)
            ctypes.windll.user32.SetWindowLongW(hwnd, -20, ex | 0x20)
            self._click_through_done = True
        except Exception:
            pass

    def start_follow(self):
        self._tick()
        self._timer.start(self.FPS_MS)

    def stop_follow(self):
        self._timer.stop()
        self.hide()

    def is_active(self):
        return self._timer.isActive()

    def _tick(self):
        pos = QCursor.pos()
        sx, sy = pos.x(), pos.y()
        r = self.CAP_R

        screen = QApplication.primaryScreen()
        if not screen:
            return

        raw = screen.grabWindow(0, sx - r, sy - r, r * 2, r * 2)
        ds = self.CAP_R * 2 * self.ZOOM
        self._pixmap = raw.scaled(
            ds, ds, Qt.IgnoreAspectRatio, Qt.FastTransformation
        )

        geo = screen.availableGeometry()
        x = sx + 55
        y = sy - self.height() // 2
        if x + self.width() > geo.right():
            x = sx - self.width() - 55
        if y < geo.top():
            y = geo.top() + 5
        if y + self.height() > geo.bottom():
            y = geo.bottom() - self.height() - 5
        self.move(x, y)

        if not self.isVisible():
            self.show()
            self._ensure_click_through()
            self.raise_()
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor(20, 20, 20))

        if self._pixmap:
            p.drawPixmap(2, 2, self._pixmap)

        cx = self.width() // 2
        cy = self.height() // 2

        p.setPen(QPen(QColor(255, 0, 0, 140), 1))
        p.drawLine(2, cy, self.width() - 3, cy)
        p.drawLine(cx, 2, cx, self.height() - 3)

        p.setPen(QPen(QColor(255, 0, 0, 200), 1))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(cx - 8, cy - 8, 16, 16)

        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 0, 0))
        p.drawEllipse(cx - 2, cy - 2, 5, 5)

        p.setPen(QPen(QColor(200, 200, 200), 2))
        p.setBrush(Qt.NoBrush)
        p.drawRect(0, 0, self.width() - 1, self.height() - 1)


# ═══════════════════════════════════════════════════════════
#  覆盖边框
# ═══════════════════════════════════════════════════════════

class BorderOverlay(QWidget):

    def __init__(self, control_panel):
        super().__init__()
        self.control_panel = control_panel
        self.setWindowTitle("框选区域")
        self.setWindowFlags(
            Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
        )
        self.setAttribute(Qt.WA_TranslucentBackground)

        self.drag_start = QPoint()
        self.resize_handle_size = 15
        self.is_dragging = False
        self.is_resizing = False
        self.resize_corner = None
        self.border_color = QColor(0, 200, 100)
        self.border_width = 3

        self.click_mode = False
        self.click_step = 0
        self.piece_click = None
        self.target_click = None

        self.setGeometry(100, 100, 360, 640)

    def enter_click_mode(self):
        self.click_mode = True
        self.click_step = 1
        self.piece_click = None
        self.target_click = None
        self.setCursor(_get_target_cursor())
        self.update()

    def exit_click_mode(self):
        self.click_mode = False
        self.click_step = 0
        self.setCursor(Qt.ArrowCursor)
        self.update()

    # ── 绘制 ──

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        if self.click_mode:
            painter.fillRect(self.rect(), QColor(0, 15, 50, 25))

        painter.setPen(QPen(self.border_color, self.border_width))
        painter.setBrush(Qt.NoBrush)
        bw = self.border_width // 2
        painter.drawRect(self.rect().adjusted(bw, bw, -bw, -bw))

        cross = 18
        if self.piece_click:
            px, py = self.piece_click
            painter.setPen(QPen(QColor(0, 255, 0), 2))
            painter.drawLine(px - cross, py, px + cross, py)
            painter.drawLine(px, py - cross, px, py + cross)

        if self.target_click:
            bx, by = self.target_click
            painter.setPen(QPen(QColor(255, 50, 50), 2))
            painter.drawLine(bx - cross, by, bx + cross, by)
            painter.drawLine(bx, by - cross, bx, by + cross)

        if self.piece_click and self.target_click:
            px, py = self.piece_click
            bx, by = self.target_click
            painter.setPen(QPen(QColor(255, 255, 0, 180), 1, Qt.DashLine))
            painter.drawLine(px, py, bx, by)

    # ── 鼠标 ──

    def mousePressEvent(self, event):
        if self.click_mode:
            if event.button() == Qt.LeftButton:
                x, y = event.pos().x(), event.pos().y()
                if self.click_step == 1:
                    self.piece_click = (x, y)
                    self.click_step = 2
                    self.update()
                    if self.control_panel:
                        self.control_panel._on_piece_clicked()
                elif self.click_step == 2:
                    self.target_click = (x, y)
                    self.update()
                    if self.control_panel:
                        self.control_panel._on_target_clicked()
                return
            if event.button() == Qt.RightButton:
                self._cancel()
                return
            return

        if event.button() == Qt.LeftButton:
            self.drag_start = event.pos()
            corner = self._get_corner_at(event.pos())
            if corner:
                self.is_resizing = True
                self.resize_corner = corner
            else:
                self.is_dragging = True

    def mouseMoveEvent(self, event):
        if self.click_mode:
            return
        if self.is_dragging:
            self.move(self.mapToGlobal(event.pos() - self.drag_start))
        elif self.is_resizing and self.resize_corner:
            delta = event.pos() - self.drag_start
            dx, dy = delta.x(), delta.y()
            geo = self.geometry()
            x, y, w, h = geo.x(), geo.y(), geo.width(), geo.height()
            if "e" in self.resize_corner:
                w = max(150, w + dx)
            if "w" in self.resize_corner:
                w = max(150, w - dx)
                x += dx
            if "s" in self.resize_corner:
                h = max(250, h + dy)
            if "n" in self.resize_corner:
                h = max(250, h - dy)
                y += dy
            self.setGeometry(x, y, w, h)
            self.drag_start = event.pos()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.is_dragging = False
            self.is_resizing = False
            self.resize_corner = None

    def _get_corner_at(self, pos):
        w, h = self.width(), self.height()
        x, y = pos.x(), pos.y()
        s = self.resize_handle_size
        if x >= w - s and y >= h - s:
            return "se"
        if x <= s and y >= h - s:
            return "sw"
        if x >= w - s and y <= s:
            return "ne"
        if x <= s and y <= s:
            return "nw"
        return None

    def keyPressEvent(self, event):
        key = event.key()
        if key == Qt.Key_Escape:
            if self.click_mode:
                self._cancel()
            else:
                QApplication.quit()
                sys.exit(0)
        elif key == Qt.Key_Space and not event.isAutoRepeat():
            if self.click_mode and self.control_panel:
                self.control_panel._on_space_press()

    def keyReleaseEvent(self, event):
        if event.key() == Qt.Key_Space and not event.isAutoRepeat():
            if self.control_panel:
                self.control_panel._on_space_release()
        else:
            super().keyReleaseEvent(event)

    def _cancel(self):
        self.exit_click_mode()
        if self.control_panel:
            self.control_panel._on_cancelled()


# ═══════════════════════════════════════════════════════════
#  控制面板
# ═══════════════════════════════════════════════════════════

class ControlPanel(QMainWindow):

    def __init__(self, overlay: BorderOverlay):
        super().__init__()
        self.overlay = overlay
        self.magnifier = MagnifierPopup()
        self.setWindowTitle("跳一跳辅助")
        self.setWindowFlags(Qt.WindowStaysOnTopHint)
        self.setFixedSize(360, 180)

        self.coeff = PRESS_COEFF
        self._jumping = False
        self._auto_continue = False
        self._space_held = False

        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setSpacing(6)

        layout.addWidget(QLabel(
            "1. 绿色边框对齐游戏画面 (拖边框移动, 拖角缩放)\n"
            "2. 点击棋子中心 → 点击目标中心 → 自动跳\n"
            "3. 长按Space放大  PageUp/Down调系数  右键/ESC停止"
        ))

        btn_layout = QHBoxLayout()

        self.auto_btn = QPushButton("连续 (F2)")
        self.auto_btn.clicked.connect(self._on_auto_click)
        btn_layout.addWidget(self.auto_btn)

        self.single_btn = QPushButton("单次 (F3)")
        self.single_btn.clicked.connect(self._on_single_click)
        btn_layout.addWidget(self.single_btn)

        self.pause_btn = QPushButton("暂停 (F4)")
        self.pause_btn.clicked.connect(self._on_pause)
        btn_layout.addWidget(self.pause_btn)

        layout.addLayout(btn_layout)

        self.status_label = QLabel(f"就绪  k={self.coeff:.3f}")
        self.status_label.setFont(QFont("Consolas", 9))
        layout.addWidget(self.status_label)

    def closeEvent(self, event):
        QApplication.quit()
        sys.exit(0)

    # ── 键盘 ──

    def keyPressEvent(self, event):
        key = event.key()
        if key == Qt.Key_Escape:
            if self._auto_continue or self.overlay.click_mode:
                self._on_pause()
            else:
                QApplication.quit()
                sys.exit(0)
        elif key == Qt.Key_PageUp:
            self.coeff = round(self.coeff + 0.02, 3)
            self.status_label.setText(f"系数 → {self.coeff:.3f}")
        elif key == Qt.Key_PageDown:
            self.coeff = round(max(0.5, self.coeff - 0.02), 3)
            self.status_label.setText(f"系数 → {self.coeff:.3f}")

    # ── 放大镜: 长按 Space ──

    def _on_space_press(self):
        if self._space_held:
            return
        self._space_held = True
        if not self.overlay.click_mode or self._jumping:
            return
        self.magnifier.start_follow()

    def _on_space_release(self):
        self._space_held = False
        self.magnifier.stop_follow()

    # ── 启动 / 暂停 ──

    def _on_auto_click(self):
        if self.overlay.click_mode or self._jumping:
            return
        self._auto_continue = True
        self.overlay.enter_click_mode()
        self.status_label.setText("① 点击棋子中心  (连续)")

    def _on_single_click(self):
        if self.overlay.click_mode or self._jumping:
            return
        self._auto_continue = False
        self.overlay.enter_click_mode()
        self.status_label.setText("① 点击棋子中心  (单次)")

    def _on_pause(self):
        self.magnifier.stop_follow()
        self._space_held = False
        self._auto_continue = False
        if self.overlay.click_mode:
            self.overlay.exit_click_mode()
        self.status_label.setText(f"已暂停  k={self.coeff:.3f}")

    def _on_piece_clicked(self):
        self.status_label.setText("② 点击目标方块中心")

    def _on_target_clicked(self):
        self.magnifier.stop_follow()
        px, py = self.overlay.piece_click
        bx, by = self.overlay.target_click

        dist = math.sqrt((bx - px) ** 2 + (by - py) ** 2)
        press_time = self._calc_press_time(dist)

        self.status_label.setText(
            f"距{dist:.0f}px  按{press_time}ms  k={self.coeff:.3f}"
        )

        self.overlay.exit_click_mode()
        self._jumping = True
        QTimer.singleShot(120, lambda: self._execute_jump(press_time))

    def _on_cancelled(self):
        self.magnifier.stop_follow()
        self._space_held = False
        self._auto_continue = False
        self.status_label.setText(f"已暂停  k={self.coeff:.3f}")

    # ── 计算 & 跳跃 ──

    def _calc_press_time(self, dist):
        if dist < 10:
            return 200
        k = self.coeff * (REFERENCE_WIDTH / self.overlay.width())
        ms = int(dist * k)
        return max(min(ms, 2500), 200)

    def _execute_jump(self, press_time):
        geo = self.overlay.geometry()
        cx = geo.x() + geo.width() // 2
        cy = geo.y() + geo.height() // 2

        self.overlay.hide()
        QTimer.singleShot(80, lambda: self._do_jump(press_time, cx, cy))

    def _do_jump(self, press_time, cx, cy):
        pyautogui.moveTo(cx, cy, duration=0.05)
        pyautogui.mouseDown()
        time.sleep(press_time / 1000.0)
        pyautogui.mouseUp()

        QTimer.singleShot(600, self._restore_overlay)

    def _restore_overlay(self):
        self._jumping = False
        self.overlay.show()
        self.overlay.raise_()

        if self._auto_continue:
            self.overlay.enter_click_mode()
            self.status_label.setText("① 点击棋子中心")
        else:
            self.status_label.setText(f"完成  k={self.coeff:.3f}")


# ═══════════════════════════════════════════════════════════
#  入口
# ═══════════════════════════════════════════════════════════

def main():
    if sys.platform != "win32":
        print("当前仅支持 Windows 平台")
        return

    app = QApplication(sys.argv)
    app.setStyle("Fusion")

    overlay = BorderOverlay(None)
    panel = ControlPanel(overlay)
    overlay.control_panel = panel

    overlay.show()
    panel.show()

    try:
        import keyboard
        keyboard.add_hotkey("f2", lambda: QTimer.singleShot(0, panel._on_auto_click))
        keyboard.add_hotkey("f3", lambda: QTimer.singleShot(0, panel._on_single_click))
        keyboard.add_hotkey("f4", lambda: QTimer.singleShot(0, panel._on_pause))
        keyboard.on_press_key(
            "space",
            lambda e: QTimer.singleShot(0, panel._on_space_press),
        )
        keyboard.on_release_key(
            "space",
            lambda e: QTimer.singleShot(0, panel._on_space_release),
        )
        keyboard.add_hotkey(
            "page up",
            lambda: QTimer.singleShot(0, lambda: _adjust(panel, 0.02)),
        )
        keyboard.add_hotkey(
            "page down",
            lambda: QTimer.singleShot(0, lambda: _adjust(panel, -0.02)),
        )
    except Exception as e:
        print(f"全局热键注册失败 (需管理员权限): {e}")
        print("可用按钮操作; 覆盖框获得焦点时长按 Space 也可用放大镜")

    sys.exit(app.exec_())


def _adjust(panel: ControlPanel, delta: float):
    panel.coeff = round(max(0.5, panel.coeff + delta), 3)
    panel.status_label.setText(f"系数 → {panel.coeff:.3f}")


if __name__ == "__main__":
    main()
