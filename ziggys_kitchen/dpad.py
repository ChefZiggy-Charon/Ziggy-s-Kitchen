"""A game-controller style D-pad drawn over the 3D viewport.

Reusable widget: a tool creates a DPad, calls draw() from a POST_PIXEL
draw handler and feeds mouse events to event() from a modal operator.
The pad can be dragged by its top bar; until it is dragged it sits at a
default spot the tool supplies each time it draws.

Buttons (keys returned to the tool):
    UP / DOWN / LEFT / RIGHT   the four arms of the cross
    CENTER                     the round button in the middle
    FACE_TOP / FACE_BOTTOM     two round face buttons beside the cross
    VIEW                       the small pill at the right of the top bar
    FILL                       a second pill left of VIEW (only drawn when
                               the tool gives it a label)
    COMMIT                     a wide pill centred under the cross and face
                               buttons (only when labelled; the pad grows by
                               COMMIT_ROW to make room for it)
"""

import math

# Base layout (pixels at UI scale 1). Origin is the pad's lower-left corner.
W, H = 232.0, 170.0
BAR = 22.0                       # top bar (drag handle)
CROSS_C = (72.0, 72.0)           # cross centre
ARM = 50.0                       # centre to arm tip
HALF = 19.0                      # half arm width
CENTER_R = 14.0
FACE = ((180.0, 104.0), (180.0, 44.0))   # top, bottom face buttons
FACE_R = 18.0
PILL_W = 42.0                    # top-bar pills, right to left: VIEW, FILL
PILL_GAP = 4.0
COMMIT_ROW = 30.0                # extra height at the bottom for the COMMIT pill
COMMIT_W, COMMIT_H = 104.0, 20.0
COL_COMMIT = (0.20, 0.50, 0.30, 1.0)
COL_COMMIT_HI = (0.28, 0.66, 0.40, 1.0)

COL_PLATE = (0.06, 0.065, 0.075, 0.88)
COL_BAR = (0.12, 0.13, 0.15, 0.95)
COL_CROSS = (0.20, 0.21, 0.23, 1.0)
COL_CROSS_HI = (0.33, 0.34, 0.37, 1.0)
COL_EDGE = (0.0, 0.0, 0.0, 0.55)
COL_ARROW = (0.86, 0.87, 0.9, 1.0)
COL_FACE_TOP = (0.86, 0.68, 0.16, 1.0)     # yellow, like a Y button
COL_FACE_BOTTOM = (0.24, 0.66, 0.32, 1.0)  # green, like an A button
COL_TEXT = (0.9, 0.9, 0.92, 1.0)
COL_DIM = (0.65, 0.66, 0.7, 1.0)


# --- geometry helpers (2D triangles) -----------------------------------------

def _circle(cx, cy, r, n=28):
    pts = [(cx + r * math.cos(2 * math.pi * i / n), cy + r * math.sin(2 * math.pi * i / n)) for i in range(n)]
    return [p for i in range(n) for p in ((cx, cy), pts[i], pts[(i + 1) % n])]


def _rect(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y0), (x1, y1), (x0, y1)]


def _rrect(x0, y0, x1, y1, r):
    r = min(r, (x1 - x0) / 2, (y1 - y0) / 2)
    tris = _rect(x0 + r, y0, x1 - r, y1) + _rect(x0, y0 + r, x0 + r, y1 - r) + _rect(x1 - r, y0 + r, x1, y1 - r)
    for cx, cy, a0 in ((x1 - r, y1 - r, 0), (x0 + r, y1 - r, 90), (x0 + r, y0 + r, 180), (x1 - r, y0 + r, 270)):
        n = 6
        for i in range(n):
            a = math.radians(a0 + 90 * i / n)
            b = math.radians(a0 + 90 * (i + 1) / n)
            tris += [(cx, cy), (cx + r * math.cos(a), cy + r * math.sin(a)), (cx + r * math.cos(b), cy + r * math.sin(b))]
    return tris


def _arrow(cx, cy, direction, size):
    dx, dy = {'UP': (0, 1), 'DOWN': (0, -1), 'LEFT': (-1, 0), 'RIGHT': (1, 0)}[direction]
    px, py = -dy, dx
    tip = (cx + dx * size, cy + dy * size)
    b1 = (cx - dx * size * 0.6 + px * size, cy - dy * size * 0.6 + py * size)
    b2 = (cx - dx * size * 0.6 - px * size, cy - dy * size * 0.6 - py * size)
    return [tip, b1, b2]


def _fill(tris, colour):
    if not tris:
        return
    import gpu
    from gpu_extras.batch import batch_for_shader
    shader = gpu.shader.from_builtin('UNIFORM_COLOR')
    gpu.state.blend_set('ALPHA')
    shader.bind()
    shader.uniform_float("color", colour)
    batch_for_shader(shader, 'TRIS', {"pos": tris}).draw(shader)
    gpu.state.blend_set('NONE')


def _text(x, y, msg, colour, size, centre=False):
    import blf
    blf.size(0, size)
    if centre:
        w, h = blf.dimensions(0, msg)
        x, y = x - w / 2, y - h / 2
    blf.color(0, *colour)
    blf.position(0, x, y, 0)
    blf.draw(0, msg)


# --- the widget ------------------------------------------------------------------

class DPad:
    def __init__(self, labels=None):
        self.pos = None          # (x, y) once dragged; None = use the default spot
        self.last = None         # (x, y, scale) used by the last draw (for hit tests)
        self.hover = None
        self.pressed = None
        self.dragging = None     # (grab dx, grab dy)
        self.labels = labels or {}

    @property
    def lift(self):
        """How far the pad's contents sit above its lower edge (room for COMMIT)."""
        return COMMIT_ROW if 'COMMIT' in self.labels else 0.0

    @property
    def height(self):
        return H + self.lift

    # where the pad is drawn
    def origin(self, default, bounds, scale):
        """Where to draw: the dragged spot or the default, kept inside
        bounds = (x0, y0, x1, y1), the part of the view no panel covers."""
        x, y = self.pos if self.pos is not None else default
        x0, y0, x1, y1 = bounds
        w, h = W * scale, self.height * scale
        x = min(max(x, x0), max(x1 - w, x0))
        y = min(max(y, y0), max(y1 - h, y0))
        return x, y

    def draw(self, default, bounds, scale, step_text=""):
        x, y = self.origin(default, bounds, scale)
        self.last = (x, y, scale)
        s = scale
        X = lambda v: x + v * s     # noqa: E731
        Y = lambda v: y + (v + self.lift) * s     # noqa: E731

        # plate and bar
        _fill(_rrect(x - 2, y - 2, X(W) + 2, Y(H) + 2, 14 * s), COL_EDGE)
        _fill(_rrect(x, y, X(W), Y(H), 12 * s), COL_PLATE)
        _fill(_rrect(x, Y(H - BAR), X(W), Y(H), 10 * s), COL_BAR)
        _text(X(10), Y(H - BAR + 7), "D-PAD", COL_TEXT, int(11 * s))
        _text(X(58), Y(H - BAR + 7), step_text, COL_DIM, int(10 * s))
        # top-bar pills (VIEW, then FILL to its left), grip dots left of them
        pills = self._pills()
        left = min(p[1] for p in pills)
        for i in range(3):
            for j in range(2):
                _fill(_circle(X(left - 16 + i * 5), Y(H - BAR + 8 + j * 6), 1.3 * s, 8), COL_DIM)
        for key, px0, px1 in pills:
            vx0, vy0, vx1, vy1 = X(px0), Y(H - BAR + 4), X(px1), Y(H - 4)
            _fill(_rrect(vx0, vy0, vx1, vy1, 7 * s), COL_CROSS_HI if self.hover == key else COL_CROSS)
            _text((vx0 + vx1) / 2, (vy0 + vy1) / 2, self.labels.get(key, key), COL_TEXT, int(9 * s), centre=True)

        # cross
        cx, cy = X(CROSS_C[0]), Y(CROSS_C[1])
        a, hw = ARM * s, HALF * s
        _fill(_rrect(cx - a - 2, cy - hw - 2, cx + a + 2, cy + hw + 2, 7 * s), COL_EDGE)
        _fill(_rrect(cx - hw - 2, cy - a - 2, cx + hw + 2, cy + a + 2, 7 * s), COL_EDGE)
        for key, rect in self._arm_rects(cx, cy, a, hw).items():
            colour = COL_CROSS_HI if key in (self.hover, self.pressed) else COL_CROSS
            if key == self.pressed:
                colour = (0.45, 0.47, 0.52, 1.0)
            _fill(_rrect(*rect, 6 * s), colour)
        _fill(_rect(cx - hw, cy - hw, cx + hw, cy + hw), COL_CROSS)
        for key in ('UP', 'DOWN', 'LEFT', 'RIGHT'):
            dx, dy = {'UP': (0, 1), 'DOWN': (0, -1), 'LEFT': (-1, 0), 'RIGHT': (1, 0)}[key]
            _fill(_arrow(cx + dx * a * 0.62, cy + dy * a * 0.62, key, 8 * s), COL_ARROW)
        # centre button
        cr = CENTER_R * s
        _fill(_circle(cx, cy, cr + 2 * s), COL_EDGE)
        _fill(_circle(cx, cy, cr), COL_CROSS_HI if 'CENTER' in (self.hover, self.pressed) else (0.13, 0.135, 0.15, 1.0))
        _text(cx, cy, self.labels.get('CENTER', "R"), COL_TEXT, int(10 * s), centre=True)
        # arm captions
        for key, (ox, oy) in {'UP': (0, a + 9 * s), 'DOWN': (0, -a - 9 * s)}.items():
            if key in self.labels:
                _text(cx + ox, cy + oy, self.labels[key], COL_DIM, int(9 * s), centre=True)

        # face buttons
        for key, (fx, fy), colour in (('FACE_TOP', FACE[0], COL_FACE_TOP), ('FACE_BOTTOM', FACE[1], COL_FACE_BOTTOM)):
            px, py, r = X(fx), Y(fy), FACE_R * s
            _fill(_circle(px, py, r + 2 * s), COL_EDGE)
            c = colour if key not in (self.hover, self.pressed) else tuple(min(1.0, v * 1.25) for v in colour[:3]) + (1.0,)
            _fill(_circle(px, py, r), c)
            arrow = 'UP' if key == 'FACE_TOP' else 'DOWN'
            _fill(_arrow(px, py + (2 if arrow == 'UP' else -2) * s, arrow, 7 * s), (0.08, 0.08, 0.09, 1.0))
            if key in self.labels:
                ly = py + r + 9 * s if key == 'FACE_TOP' else py - r - 9 * s
                _text(px, ly, self.labels[key], COL_DIM, int(9 * s), centre=True)

        # commit pill, centred along the bottom
        if 'COMMIT' in self.labels:
            cx0, cy0, cx1, cy1 = self._commit_rect(x, y, s)
            _fill(_rrect(cx0 - 2, cy0 - 2, cx1 + 2, cy1 + 2, 10 * s), COL_EDGE)
            hot = 'COMMIT' in (self.hover, self.pressed)
            _fill(_rrect(cx0, cy0, cx1, cy1, 9 * s), COL_COMMIT_HI if hot else COL_COMMIT)
            _text((cx0 + cx1) / 2, (cy0 + cy1) / 2, self.labels['COMMIT'], COL_TEXT, int(10 * s), centre=True)

    @staticmethod
    def _commit_rect(x, y, s):
        """(x0, y0, x1, y1) of the COMMIT pill in region pixels."""
        x0 = x + (W - COMMIT_W) / 2 * s
        y0 = y + (COMMIT_ROW - COMMIT_H) / 2 * s
        return x0, y0, x0 + COMMIT_W * s, y0 + COMMIT_H * s

    def _pills(self):
        """[(key, x0, x1)] of the top-bar pills in pad units, right to left."""
        out = [('VIEW', W - 6 - PILL_W, W - 6)]
        if 'FILL' in self.labels:
            x1 = out[-1][1] - PILL_GAP
            out.append(('FILL', x1 - PILL_W, x1))
        return out

    @staticmethod
    def _arm_rects(cx, cy, a, hw):
        return {'UP': (cx - hw, cy + hw * 0.6, cx + hw, cy + a),
                'DOWN': (cx - hw, cy - a, cx + hw, cy - hw * 0.6),
                'LEFT': (cx - a, cy - hw, cx - hw * 0.6, cy + hw),
                'RIGHT': (cx + hw * 0.6, cy - hw, cx + a, cy + hw)}

    # hit testing (region coordinates)
    def hit(self, mx, my):
        """Key under the mouse, 'BAR' for the drag handle, 'PLATE' for the
        rest of the pad, or None outside it."""
        if self.last is None:
            return None
        x, y, s = self.last
        if not (x <= mx <= x + W * s and y <= my <= y + self.height * s):
            return None
        if 'COMMIT' in self.labels:
            cx0, cy0, cx1, cy1 = self._commit_rect(x, y, s)
            if cx0 <= mx <= cx1 and cy0 <= my <= cy1:
                return 'COMMIT'
        y += self.lift * s          # the rest of the layout sits above the commit row
        if my >= y + (H - BAR + 4) * s:
            for key, px0, px1 in self._pills():
                if x + px0 * s <= mx <= x + px1 * s:
                    return key
        if my >= y + (H - BAR) * s:
            return 'BAR'
        cx, cy = x + CROSS_C[0] * s, y + CROSS_C[1] * s
        if math.hypot(mx - cx, my - cy) <= CENTER_R * s:
            return 'CENTER'
        for key, (x0, y0, x1, y1) in self._arm_rects(cx, cy, ARM * s, HALF * s).items():
            if x0 <= mx <= x1 and y0 <= my <= y1:
                return key
        for key, (fx, fy) in zip(('FACE_TOP', 'FACE_BOTTOM'), FACE):
            if math.hypot(mx - (x + fx * s), my - (y + fy * s)) <= FACE_R * s:
                return key
        return 'PLATE'

    def start_drag(self, mx, my):
        x, y, _s = self.last
        self.dragging = (mx - x, my - y)

    def drag_to(self, mx, my):
        gx, gy = self.dragging
        self.pos = (mx - gx, my - gy)
