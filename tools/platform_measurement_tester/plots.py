"""Lightweight Qt scrolling plots, no plotting dependency."""
from collections import deque
import math
from PyQt5 import QtCore, QtGui, QtWidgets as Q


class Plot(Q.QWidget):
    def __init__(self, title, unit, series):
        super().__init__()
        self.title, self.unit, self.series = title, unit, series
        self.enabled = [True]*len(series)
        self.setMinimumHeight(135)
        self.setSizePolicy(Q.QSizePolicy.Expanding, Q.QSizePolicy.Expanding)
        self.samples = deque(maxlen=5000)
        self.end = 0.0
        self.span = 30
        self.fixed = None

    def clear(self):
        self.samples.clear()
        self.update()

    def add(self, now, values):
        self.end = now
        self.samples.append((now, tuple(values)))
        while self.samples and self.samples[0][0] < now - 120.5:
            self.samples.popleft()
        self.update()

    def paintEvent(self, event):
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        palette = self.palette()
        ink = palette.color(QtGui.QPalette.Text)
        p.fillRect(self.rect(), palette.color(QtGui.QPalette.Base))
        p.setPen(ink)
        p.drawText(9, 16, self.title + " (" + self.unit + ")")
        x = 9
        for active,(name,color) in zip(self.enabled,self.series):
            if not active: continue
            p.setPen(QtGui.QPen(QtGui.QColor(color), 2))
            p.drawLine(x, 28, x + 15, 28)
            p.setPen(ink)
            p.drawText(x+19, 32, name)
            x += 27 + p.fontMetrics().horizontalAdvance(name)
        r = QtCore.QRectF(66, 42, max(1,self.width()-83), max(1,self.height()-66))
        visible = [(t, vals) for t, vals in self.samples if t >= self.end-self.span]
        vals = [v for _,vs in visible for active,v in zip(self.enabled,vs) if active and v is not None and math.isfinite(v)]
        if self.fixed:
            low, high = self.fixed
        elif vals:
            lo, hi = min(vals), max(vals)
            pad = max((hi-lo)*.10, .05 if self.unit=="deg" else .5)
            low, high = lo-pad, hi+pad
        else:
            low, high = (-1,1)
        grid = palette.color(QtGui.QPalette.Midlight)
        for k in range(5):
            y = r.top()+r.height()*k/4
            p.setPen(grid); p.drawLine(QtCore.QPointF(r.left(),y),QtCore.QPointF(r.right(),y))
            p.setPen(ink)
            v=high-(high-low)*k/4
            p.drawText(QtCore.QRectF(0,y-9,r.left()-5,18),QtCore.Qt.AlignRight|QtCore.Qt.AlignVCenter,f"{v:.2f}")
            gx=r.left()+r.width()*k/4
            p.setPen(grid); p.drawLine(QtCore.QPointF(gx,r.top()),QtCore.QPointF(gx,r.bottom()))
            p.setPen(ink)
            p.drawText(QtCore.QRectF(gx-24,r.bottom()+3,48,18),QtCore.Qt.AlignHCenter,f"{-self.span*(4-k)/4:g}s")
        p.save()
        p.setClipRect(r)
        for n,(_,color) in enumerate(self.series):
            if not self.enabled[n]: continue
            path=QtGui.QPainterPath()
            previous=None
            p.setPen(QtGui.QPen(QtGui.QColor(color),1.7))
            for t,vs in visible:
                v=vs[n]
                if v is None or not math.isfinite(v):
                    previous=None
                    continue
                pt=QtCore.QPointF(r.right()-(self.end-t)*r.width()/self.span,
                                  r.bottom()-(v-low)*r.height()/(high-low))
                if previous is None or t-previous>0.8:
                    path.moveTo(pt)
                    p.drawPoint(pt)
                else:
                    path.lineTo(pt)
                previous=t
            p.drawPath(path)
        p.restore()
        if not vals:
            p.setPen(ink)
            p.drawText(r,QtCore.Qt.AlignCenter,"Waiting for fresh readings")
        p.end()
