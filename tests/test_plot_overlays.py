# -*- coding: utf-8 -*-
"""Plot-first dashboard: the plot is the page, its corners carry the panels.

The fan controls float in the plot's upper-left corner and the live readout in
its lower-right. Both are children of the canvas, both stay inside the plot,
and neither covers the other; a dragged point hides them until release.
"""
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from gui.qt import QApplication, QRectF  # noqa: E402

_APP = QApplication.instance() or QApplication([])

from core.path_manager import PathManager  # noqa: E402
from core.state import AppState  # noqa: E402
from core.profile_manager import ProfileManager  # noqa: E402
from core.settings_manager import SettingsManager  # noqa: E402
from gui.theme import ThemeManager  # noqa: E402
from gui.dashboard import Dashboard  # noqa: E402
from config.settings import FAN_MODE_AUTO, FAN_MODE_BIOS  # noqa: E402
from tools.localization import tr  # noqa: E402


def make_dashboard():
    state = AppState(path_manager=PathManager(
        base_dir=tempfile.mkdtemp(prefix="gigahelm-overlays-"),
        executable_path="python.exe", main_script_path=""))
    manager = ProfileManager(state)
    manager.load_config()
    settings = SettingsManager(state, manager)
    return Dashboard(state, manager, settings, ThemeManager(state, settings))


class OverlayLayoutTests(unittest.TestCase):
    def setUp(self):
        self.dashboard = make_dashboard()
        self.state = self.dashboard.state
        self.card = self.dashboard.curve_card
        self.canvas = self.card.canvas
        self.dashboard.resize(1140, 700)
        # Force a real layout pass: geometries only exist after one.
        self.dashboard.grab()

    def test_panels_are_children_of_the_canvas(self):
        self.assertIs(self.card.controls_panel.parentWidget(), self.canvas)
        self.assertIs(self.card.readout.parentWidget(), self.canvas)

    def test_panels_sit_inside_the_plot(self):
        plot = self.canvas.plot_rect()
        for panel in (self.card.controls_panel, self.card.readout):
            with self.subTest(panel=panel.objectName()):
                self.assertTrue(plot.adjusted(-2, -2, 2, 2).contains(
                    QRectF(panel.geometry())), (plot, panel.geometry()))

    def test_panels_do_not_overlap(self):
        controls = QRectF(self.card.controls_panel.geometry())
        readout = QRectF(self.card.readout.geometry())
        self.assertFalse(controls.intersects(readout), (controls, readout))

    def test_plot_took_back_the_rail_and_gutter_width(self):
        # The old plot rectangle was 434 px wide inside the 340 px control
        # column and the 200 px rail; the corners free all of it.
        self.assertGreater(self.canvas.plot_rect().width(), 900)

    def test_controls_panel_hugs_its_content(self):
        # The custom-speed row is hidden in Auto, so the panel must not keep
        # the height it would need in Custom.
        self.assertTrue(self.card.fan_control.slider_row_widget.isHidden())
        self.assertLess(self.card.controls_panel.height(),
                        self.canvas.plot_rect().height() / 2)

    def test_short_canvas_drops_the_readout_caption_and_legend(self):
        self.dashboard.resize(1140, 430)
        self.dashboard.grab()
        self.assertLess(self.canvas.height(), 380)
        self.assertTrue(self.card.readout.legend_host.isHidden())
        self.assertFalse(self.card.readout.cpu_row.isHidden())

    def test_hint_follows_the_fan_mode(self):
        self.state.set_applied_fan_mode(FAN_MODE_BIOS)
        self.assertEqual(self.card.hint_label.text(), tr("canvas_bios_banner"))
        self.state.set_applied_fan_mode(FAN_MODE_AUTO)
        self.assertEqual(self.card.hint_label.text(), tr("canvas_hint"))

    def test_annotation_rect_avoids_the_panels(self):
        readout = QRectF(self.card.readout.geometry())
        rect = self.canvas._annotation_rect(120, 16, readout.center().y())
        self.assertIsNotNone(rect)
        self.assertTrue(self.canvas.plot_rect().contains(rect), rect)
        for area in self.canvas._reserved_rects():
            self.assertFalse(rect.intersects(QRectF(area)), (rect, area))

    def test_header_controls_share_one_height(self):
        self.assertEqual(self.card.undo_curve_button.height(),
                         self.card.curve_switch.height())
        self.assertEqual(self.card.reset_curve_button.height(),
                         self.card.curve_switch.height())

    def test_point_under_a_panel_is_clamped_out_of_it(self):
        controls = QRectF(self.card.controls_panel.geometry())
        clamped = self.canvas._clamp_outside_panels(controls.center())
        self.assertFalse(controls.contains(clamped), clamped)

    def test_clamp_keeps_the_point_inside_the_plot(self):
        plot = self.canvas.plot_rect()
        clamped = self.canvas._clamp_outside_panels(plot.bottomRight())
        self.assertTrue(plot.adjusted(-1, -1, 1, 1).contains(clamped), clamped)


if __name__ == "__main__":
    unittest.main()
