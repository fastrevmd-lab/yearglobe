"""The drawing: everything stays inside the glass, and the SVG stands alone."""

import re
import unittest
import xml.etree.ElementTree as ET

import yearglobe

SVG = "{http://www.w3.org/2000/svg}"
NASTY = '</script><img src=x onerror=alert(1)>'


def repos(count, name="repo"):
    return [yearglobe.Repo(f"{name}{index}", "Rust", (count - index) ** 2, [(count - index) ** 2] + [0] * 11,
                           (index % 5) / 4) for index in range(count)]


def points(element):
    """Every coordinate of the shapes under element, in the element's own frame."""
    for shape in element.iter():
        get = lambda name: float(shape.get(name, 0))
        if shape.tag == SVG + "rect":
            yield get("x"), get("y")
            yield get("x") + get("width"), get("y") + get("height")
        elif shape.tag == SVG + "path":
            values = [float(value) for value in re.findall(r"-?\d+(?:\.\d+)?", shape.get("d"))]
            yield from zip(values[::2], values[1::2])


def placed_points(figure):
    x, y = (float(value) for value in re.findall(r"-?\d+(?:\.\d+)?", figure.get("transform")))
    use = figure.find(f".//{SVG}use")
    if use is None:
        for px, py in points(figure):
            yield x + px, y + py
        return
    scale = float(re.search(r"scale\(([\d.]+)\)", use.get("transform")).group(1))
    half = yearglobe.PINE / 2 * scale
    yield from ((x - half, y), (x + half, y), (x, y - yearglobe.PINE * 1.5 * scale))


class SceneTest(unittest.TestCase):
    def figures(self, count):
        root = ET.fromstring(yearglobe.scene(repos(count), "2026", False))
        return {int(g.get("data-i")): g for g in root.iter(SVG + "g") if g.get("data-i") is not None}

    def test_every_repo_is_drawn_inside_the_glass(self):
        for count in (1, 2, 4, 5, 9, 10, 15, 21, 22, 60, 300):
            figures = self.figures(count)
            self.assertEqual(sorted(figures), list(range(count)), count)
            kinds = [figures[index].get("class") for index in range(count)]
            self.assertEqual(kinds.count("house"), min(count, 21), count)
            self.assertEqual(kinds.count("tree"), max(0, count - 21), count)
            for index, figure in figures.items():
                for x, y in placed_points(figure):
                    distance = ((x - yearglobe.CENTRE_X) ** 2 + (y - yearglobe.CENTRE_Y) ** 2) ** 0.5
                    self.assertLess(distance, yearglobe.RADIUS, (count, index, x, y))
                    self.assertLess(y, yearglobe.COLLAR_Y, (count, index, x, y))

    def test_houses_grow_with_commits_and_windows_show_the_after_dark_share(self):
        spots = yearglobe.layout([400, 100, 1])
        self.assertGreater(spots[0].height, spots[1].height)
        self.assertGreater(spots[1].height, spots[2].height)
        for dark, expected in ((0, 0), (0.5, 0.5), (1, 1)):
            art = yearglobe.house_art(spots[0], "Rust", dark, 0)
            lit, unlit = art.count("url(#warm)"), art.count('height="') - art.count('rx="2"')
            self.assertEqual(lit, art.count("url(#glow)"))
            panes = len(re.findall(r'rx="1\.5"', art))
            self.assertEqual(lit, round(panes * expected), (dark, unlit))

    def test_keyboard_one_stop_per_house_and_one_for_all_trees(self):
        figures = self.figures(30)
        stops = [figures[index].get("tabindex") for index in range(30)]
        self.assertEqual(stops, ["0"] * 22 + ["-1"] * 8)
        self.assertEqual(figures[0].get("aria-label"), "repo0: 900 commits, Rust")

    def test_standalone_svg_is_small_animated_and_nameless(self):
        for count in (1, 60, 500):
            text = yearglobe.scene(repos(count, NASTY), "</title><script>", True)
            root = ET.fromstring(text)
            self.assertLess(len(text.encode()), 150_000, count)
        self.assertIn("prefers-reduced-motion", text)
        self.assertNotIn("<script", text)
        self.assertNotIn("onerror", text)
        self.assertEqual(len(list(root.iter(SVG + "title"))), 1)
        self.assertNotIn("aria-label", text.partition(">")[2])


if __name__ == "__main__":
    unittest.main()
