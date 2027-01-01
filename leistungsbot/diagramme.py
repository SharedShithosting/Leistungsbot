# #############################################################################
#  "THE BEER-WARE LICENSE" (Revision 42):                                     #
#  @eckphi wrote this file. As long as you retain this notice you             #
#  can do whatever you want with this stuff. If we meet some day, and you think
#  this stuff is worth it, you can buy me a beer in return Poul-Henning Kamp  #
# #############################################################################
"""The numbers of `leistungs_statistik` as pictures, each a png.

One series each, so one color. Whoever uses them next to text has that text
carry the numbers as well.
"""

from __future__ import annotations

import io
import logging

#: Text, secondary text, the line the bars stand on, grid, and the marks
INK = "#191919"
SOFT = "#666666"
BASELINE = "#c2c2c2"
GRID = "#e7e7e7"
MARK = "#257de0"
SURFACE = "#ffffff"

#: A name longer than this does not fit next to its bar
MAX_NAME = 32


def new_figure(title: str, height: float = 5):
    """! An empty figure with one pair of axes

    Without pyplot, which keeps its figures in one place for all threads.
    """
    # a second of importing that the start of the bot does not have to wait
    import matplotlib
    from matplotlib.figure import Figure

    # a pub may well have a $ in its name
    matplotlib.rcParams["text.parse_math"] = False
    figure = Figure(
        figsize=(8, height),
        dpi=150,
        facecolor=SURFACE,
        layout="constrained",
    )
    axes = figure.add_subplot()
    axes.set_title(title, loc="left", color=INK, fontsize=15, pad=14)
    axes.spines[:].set_visible(False)
    axes.tick_params(length=0, colors=SOFT, labelsize=11)
    return figure


def png(figure) -> bytes:
    buffer = io.BytesIO()
    figure.savefig(buffer, format="png")
    return buffer.getvalue()


def per_year_figure(by_year: dict[int, int]):
    figure = new_figure("Leistungstage pro Joahr")
    (axes,) = figure.axes
    # a year without any is a gap worth seeing
    years = list(range(min(by_year), max(by_year) + 1))
    bars = axes.bar(
        years,
        [by_year.get(year, 0) for year in years],
        width=min(0.6, 0.06 * len(years)),
        color=MARK,
    )
    axes.bar_label(bars, padding=4, color=INK, fontsize=12)
    axes.set_xticks(years, [str(year) for year in years])
    axes.set_xlim(years[0] - 0.7, years[-1] + 0.7)
    axes.set_yticks([])
    axes.spines["bottom"].set(visible=True, color=BASELINE)
    return figure


def per_year(by_year: dict[int, int]) -> bytes:
    return png(per_year_figure(by_year))


def short(name: str) -> str:
    # the font has no emoji, it would draw boxes
    name = "".join(c for c in name if ord(c) < 0x10000).strip()
    return name if len(name) <= MAX_NAME else f"{name[:MAX_NAME - 1]}…"


def top_rated(locations: list) -> bytes:
    """! @param locations `RatedLocation`s, best first"""
    figure = new_figure(
        "Am besten bewertet, in Monden",
        height=1.5 + 0.6 * len(locations),
    )
    (axes,) = figure.axes
    places = range(len(locations))
    bars = axes.barh(
        places,
        [location.rating for location in locations],
        height=0.45,
        color=MARK,
    )
    axes.bar_label(bars, fmt="{:.2f}", padding=5, color=INK, fontsize=12)
    axes.set_yticks(
        places,
        [short(location.name) for location in locations],
        color=INK,
    )
    axes.invert_yaxis()
    # the whole scale, or a 4.1 would look half as good as a 4.2
    axes.set_xlim(0, 5.5)
    axes.set_xticks([])
    axes.spines["left"].set(visible=True, color=BASELINE)
    return png(figure)


def pub_map(visits: list, google) -> bytes:
    """! Where the group has been

    @param visits `Visit`s
    @param google The `Places`. Without an answer from there, the pubs are
                  drawn where they are, just without any streets.
    """
    pubs: dict[tuple, list] = {}
    for visit in visits:
        pubs.setdefault((visit.lat, visit.lng), []).append(visit)
    try:
        return google.staticMap(list(pubs))
    except Exception:
        logging.info("no map from google, drawing one", exc_info=True)
        return png(drawn_map(pubs))


def drawn_map(pubs: dict[tuple, list]):
    from math import cos
    from math import radians

    from matplotlib.transforms import Bbox

    figure = new_figure("Wo ma scho woan", height=6.5)
    (axes,) = figure.axes
    axes.scatter(
        [lng for _, lng in pubs],
        [lat for lat, _ in pubs],
        s=70,
        color=MARK,
        edgecolors=SURFACE,
        linewidths=1.5,
        zorder=2,
    )
    middle = sum(lat for lat, _ in pubs) / len(pubs)
    # a degree of longitude is shorter the further north it is
    axes.set_aspect(1 / cos(radians(middle)), adjustable="datalim")
    axes.margins(0.15)
    axes.ticklabel_format(useOffset=False)
    axes.grid(color=GRID, linewidth=0.8)
    axes.set_axisbelow(True)
    axes.set_xticklabels([])
    axes.set_yticklabels([])

    # the most visited first, a name that would cover another one is left out
    figure.draw_without_rendering()
    dots = axes.transData.transform([(lng, lat) for lat, lng in pubs])
    taken = [Bbox.from_bounds(x - 8, y - 8, 16, 16) for x, y in dots]
    for (lat, lng), visits in sorted(
        pubs.items(),
        key=lambda pub: -len(pub[1]),
    ):
        label = axes.annotate(
            short(visits[0].name),
            (lng, lat),
            xytext=(8, 0),
            textcoords="offset points",
            va="center",
            color=INK,
            fontsize=10,
        )
        box = label.get_window_extent()
        if any(box.overlaps(other) for other in taken):
            label.remove()
        else:
            taken.append(box)
    return figure
