"""Measure rendered artists at final physical size. Never shrink text or crop the page."""
from matplotlib.colors import to_rgb


def luminance(color):
    rgb = (v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4 for v in to_rgb(color))
    return sum(component * weight for component, weight in zip(rgb, (.2126, .7152, .0722)))


def intersections(boxes):
    # Sweep in x, avoiding comparisons across distant panels on dense plots.
    active = []
    for name, box in sorted(boxes, key=lambda item: item[1].x0):
        active = [(key, other) for key, other in active if other.x1 > box.x0 + .5]
        for key, other in active:
            if min(box.y1, other.y1) - max(box.y0, other.y0) > .5:
                yield [key, name]
        active.append((name, box))


def text_artists(ax):
    for which, axis in (("x", ax.xaxis), ("y", ax.yaxis)):
        yield which + "-label", axis.label
        yield which + "-offset", axis.get_offset_text()
        low, high = sorted(axis.get_view_interval())
        for i, tick in enumerate(axis.get_major_ticks()):
            if low <= tick.get_loc() <= high:
                yield f"{which}-tick{i}", tick.label1
    yield "title", ax.title
    for i, text in enumerate(ax.texts):
        yield f"text{i}", text
    if ax.legend_ is not None:
        for i, text in enumerate(ax.legend_.get_texts()):
            yield f"legend{i}", text


def x_collisions(ax, renderer):
    boxes = [(key, t.get_window_extent(renderer)) for key, t in text_artists(ax)
             if key.startswith("x-tick") and t.get_visible() and t.get_text()]
    return sum(1 for _ in intersections(boxes))


def wrap_category(label):
    # Change only a single existing word boundary, never abbreviate a source term.
    boundaries = [i for i, c in enumerate(label) if c == " " and 0 < i < len(label)-1
                  and not label[i-1].isspace() and not label[i+1].isspace()]
    if not boundaries or "\n" in label:
        return label
    cut = min(boundaries, key=lambda i: abs(2*i-len(label)))
    return label[:cut] + "\n" + label[cut+1:]


def fit_and_check(fig, axes, panels, ledger, style):
    """Honor explicit rotations. Otherwise try two lines and fall back to vertical labels."""
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    before = [x_collisions(ax, renderer) for ax in axes]
    actions = []
    candidates = {}
    for i, (ax, panel) in enumerate(zip(axes, panels)):
        categorical = panel["kind"] in ("bar", "heatmap") or panel.get("categorical_x")
        if categorical and "rotation" not in panel and before[i]:
            names = [tick.get_text() for tick in ax.get_xticklabels()]
            candidates[i] = names
            ax.set_xticklabels([wrap_category(s) for s in names])
        elif not categorical and before[i] and ax.get_xscale() == "linear":
            ax.locator_params(axis="x", nbins=max(2, len(ax.get_xticks()) // 2))
            actions.append(dict(panel=i+1, reason="overlapping numeric ticks", axis="x"))
    if actions or candidates:
        fig.canvas.draw()
        renderer = fig.canvas.get_renderer()
    rotate = False
    for i, names in candidates.items():
        ax = axes[i]
        if x_collisions(ax, renderer) or any(not fig.bbox.contains(*corner)
                                              for tick in ax.get_xticklabels()
                                              for corner in tick.get_window_extent(renderer).get_points()):
            ax.set_xticklabels(names, rotation=90)
            actions.append(dict(panel=i+1, rotation=90, reason="overlapping categories"))
            rotate = True
        else:
            for tick in ax.get_xticklabels():
                ledger[i]["svg_labels"][tick.get_gid()] = tick.get_text()
            actions.append(dict(panel=i+1, wrap="two lines", reason="overlapping categories"))
    if rotate:
        fig.canvas.draw()
        renderer = fig.canvas.get_renderer()
    issues, boxes, sizes = [], [], []
    minimum = float(style.get("min_font_pt", 7))
    for i, ax in enumerate(fig.axes, 1):
        for key, artist in text_artists(ax):
            if not artist.get_visible() or not artist.get_text():
                continue
            name = artist.get_gid() or f"axes{i}-{key}"
            size = artist.get_fontsize()
            sizes.append(size)
            box = artist.get_window_extent(renderer)
            boxes.append((name, box))
            if size < minimum:
                issues.append(dict(code="font_size", id=name, pt=size, minimum=minimum))
            if (box.x0 < -.5 or box.y0 < -.5 or box.x1 > fig.bbox.x1+.5 or box.y1 > fig.bbox.y1+.5):
                issues.append(dict(code="overflow", id=name, text=artist.get_text()))
        if ax.bbox.width < 20 or ax.bbox.height < 20:
            issues.append(dict(code="plot_area", axes=i))
    for pair in intersections(boxes):
        issues.append(dict(code="collision", ids=pair))
    for i, panel in enumerate(ledger, 1):
        for series in panel.get("svg_series", []):
            ratio = 1.05 / (.05 + luminance(series["color"]))
            if ratio < 3:
                issues.append(dict(code="contrast", panel=i, series=series["name"],
                                   color=series["color"], against="white", ratio=round(ratio, 2)))
    return dict(initial_x_collisions=before, adjustments=actions, text_count=len(boxes),
                smallest_font_pt=min(sizes, default=None), issues=issues,
                method="Agg 72 dpi text bounds, major ticks, series against white; inspect final exports")
