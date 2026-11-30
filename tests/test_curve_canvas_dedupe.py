# -*- coding: utf-8 -*-
"""Curve canvas duplicate-point regression.

Boundary drags and double-click adds used to create same-temperature
points: two stacked dots on the canvas plus a zero-x-gap PCHIP failure
(ZeroDivisionError -> silent piecewise-linear fallback for the curve).
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from gui.qt import QApplication, QPointF, QRectF  # noqa: E402

# Widget construction needs an event dispatcher; CI runs offscreen.
_APP = QApplication.instance() or QApplication([])

from core.state import AppState  # noqa: E402
from core.path_manager import PathManager  # noqa: E402
from core.fan_trace import ChannelTrace, FanCycleTrace  # noqa: E402
from gui.theme import ThemeManager  # noqa: E402
from gui.lightweight_curve_canvas import LightweightCurveCanvas  # noqa: E402
from config.settings import (  # noqa: E402
    MAX_TEMP_C, DEFAULT_MIN_DISPLAY_TEMP_C, TEMP_READ_ERROR_VALUE,
    FAN_MODE_AUTO, FAN_MODE_BIOS,
)
from tools.localization import tr  # noqa: E402


class _StubProfileManager:
    """Canvas persistence sink; no disk, no timers. set_curve_data loops back
    through the canvas handler exactly like ProfileManager does in
    production (profile signal -> _on_*_curve_data_changed -> revalidate)."""

    def __init__(self):
        self.saved = []
        self.canvas = None

    def set_curve_data(self, curve_type, data):
        self.saved.append((curve_type, [list(p) for p in data]))
        if self.canvas is not None:
            handler = (self.canvas._on_cpu_curve_data_changed if curve_type == 'cpu'
                       else self.canvas._on_gpu_curve_data_changed)
            handler(data)


def _make_canvas(min_temp: int = DEFAULT_MIN_DISPLAY_TEMP_C):
    state = AppState(path_manager=PathManager(
        base_dir=".", executable_path="x", main_script_path=""))
    theme = ThemeManager(state, None)
    stub = _StubProfileManager()
    canvas = LightweightCurveCanvas(state, stub, theme)
    stub.canvas = canvas
    canvas._appearance_settings = {"min_display_temp_c": min_temp}
    return canvas


def _strictly_increasing(table):
    temps = [p[0] for p in table]
    return all(a < b for a, b in zip(temps, temps[1:]))


class ValidateDedupeTests(unittest.TestCase):
    def test_merges_duplicate_temps_keeping_higher_speed(self):
        canvas = _make_canvas()
        merged = canvas._validate_and_sort([[60, 20], [60, 35], [70, 50]])
        self.assertEqual(merged, [[60, 35], [70, 50]])

    def test_merges_boundary_collapse_pair(self):
        # The old drag chain clamped two points onto min_temp.
        canvas = _make_canvas()
        merged = canvas._validate_and_sort([[40, 0], [40, 15], [55, 30]])
        self.assertEqual(merged, [[40, 15], [55, 30]])

    def test_merges_max_boundary_pair(self):
        canvas = _make_canvas()
        merged = canvas._validate_and_sort([[90, 60], [100, 80], [100, 100]])
        self.assertEqual(merged, [[90, 60], [100, 100]])

    def test_result_always_strictly_increasing(self):
        canvas = _make_canvas()
        for table in ([[50, 0], [50, 10], [50, 20]],
                      [[40, 0], [40, 0], [100, 100], [100, 50]],
                      [[60, 10], [60, 10]]):
            self.assertTrue(_strictly_increasing(canvas._validate_and_sort(table)))


class DragClampTests(unittest.TestCase):
    def setUp(self):
        self.canvas = _make_canvas()
        self.canvas.active_curve_type = 'cpu'
        self.canvas._plot_area = QRectF(0, 0, 600, 300)
        self.canvas._update_plot_area = lambda: None  # keep the fixed rect

    def _drag_to_temp(self, table, index, target_temp, target_speed=50):
        self.canvas.cpu_curve_data = [list(p) for p in table]
        self.canvas._dragging_point_index = index
        self.canvas._drag_point(self.canvas._data_to_widget_coords(target_temp, target_speed))
        self.canvas._dragging_point_index = None
        return self.canvas.cpu_curve_data

    def test_drag_into_left_boundary_does_not_stack_points(self):
        # Old behaviour: dragging 60 -> 40 pushed the pinned 40 °C neighbour
        # nowhere and left BOTH points at 40 °C.
        result = self._drag_to_temp([[40, 0], [60, 25], [80, 50]], 1, 40)
        self.assertTrue(_strictly_increasing(result), result)
        self.assertEqual(result[0][0], DEFAULT_MIN_DISPLAY_TEMP_C)
        self.assertEqual(result[1][0], DEFAULT_MIN_DISPLAY_TEMP_C + 1)

    def test_drag_into_right_boundary_does_not_stack_points(self):
        result = self._drag_to_temp([[50, 0], [100, 100]], 0, MAX_TEMP_C)
        self.assertTrue(_strictly_increasing(result), result)
        self.assertEqual(result[0][0], MAX_TEMP_C - 1)
        self.assertEqual(result[1][0], MAX_TEMP_C)

    def test_drag_overtake_stops_at_neighbour(self):
        # The old push chain teleported the overtaken 70 °C point onto 71 °C.
        result = self._drag_to_temp([[50, 0], [70, 30], [90, 60]], 0, 71)
        self.assertEqual([p[0] for p in result], [69, 70, 90])
        self.assertTrue(_strictly_increasing(result), result)

    def test_free_drag_still_works(self):
        result = self._drag_to_temp([[50, 0], [70, 30], [90, 60]], 1, 60)
        self.assertEqual([p[0] for p in result], [50, 60, 90])


class AddPointSnapTests(unittest.TestCase):
    def setUp(self):
        self.canvas = _make_canvas()
        self.canvas.active_curve_type = 'cpu'
        self.canvas._plot_area = QRectF(0, 0, 600, 300)
        self.canvas._update_plot_area = lambda: None

    def _add_at_temp(self, table, target_temp, target_speed=40):
        self.canvas.cpu_curve_data = [list(p) for p in table]
        self.canvas._add_point(self.canvas._data_to_widget_coords(target_temp, target_speed))
        return self.canvas.cpu_curve_data

    def test_add_onto_existing_temp_snaps_to_free_slot(self):
        result = self._add_at_temp([[60, 20], [80, 50]], 60)
        temps = sorted(p[0] for p in result)
        self.assertEqual(temps, [59, 60, 80])  # nearest free slot wins

    def test_add_at_free_temp_is_exact(self):
        result = self._add_at_temp([[60, 20], [80, 50]], 70)
        self.assertEqual(sorted(p[0] for p in result), [60, 70, 80])

    def test_added_points_are_strictly_increasing(self):
        result = self._add_at_temp([[40, 0], [41, 5], [42, 10]], 41)
        self.assertTrue(_strictly_increasing(result), result)

    def test_interpolator_survives_after_edits(self):
        # The exact regression: same-temperature points made PchipInterpolator
        # raise and silently degraded the curve to piecewise linear.
        canvas = _make_canvas()
        canvas.cpu_curve_data = canvas._validate_and_sort([[60, 20], [60, 35], [80, 50]])
        interpolator = canvas._get_cached_interpolator('cpu')
        self.assertIsNotNone(interpolator)
        self.assertAlmostEqual(interpolator(60), 35)


class IndicatorChipTests(unittest.TestCase):
    def setUp(self):
        self.canvas = _make_canvas()
        self.canvas.active_curve_type = 'cpu'
        self.canvas.cpu_curve_data = [[50, 0], [60, 25], [80, 50]]
        self.canvas.state.set_cpu_temp(53)

    def test_chip_includes_ema_temperature(self):
        self.canvas._cpu_ema_temp = 52.3
        text = self.canvas._indicator_entries()[0][0]
        self.assertIn("53", text)
        self.assertIn("EMA 52", text)

    def test_chip_omits_ema_when_unavailable(self):
        text = self.canvas._indicator_entries()[0][0]
        self.assertNotIn("EMA", text)

    def test_chip_omits_ema_when_error_value(self):
        self.canvas._cpu_ema_temp = TEMP_READ_ERROR_VALUE
        text = self.canvas._indicator_entries()[0][0]
        self.assertNotIn("EMA", text)


class OverlayTests(unittest.TestCase):
    """Applied-duty markers, hover probe and the full-axis curve preview."""

    def setUp(self):
        self.canvas = _make_canvas()
        self.canvas.resize(600, 400)
        self.canvas._update_plot_area()
        self.canvas.state.set_applied_fan_mode(FAN_MODE_AUTO)

    def _set_trace(self, cpu_applied, gpu_applied):
        trace = FanCycleTrace(
            mode=FAN_MODE_AUTO, split=True, gpu_asleep=False, ff_offset_c=0.0,
            custom_speed_pct=None,
            cpu=ChannelTrace(raw_temp=75.0, ctrl_temp=74.0, curve_pct=45,
                             guard_pct=40, shaped_pct=45, target_pct=45,
                             applied_pct=cpu_applied),
            gpu=ChannelTrace(raw_temp=60.0, ctrl_temp=59.0, curve_pct=20,
                             guard_pct=0, shaped_pct=20, target_pct=20,
                             applied_pct=gpu_applied),
        )
        self.canvas.state.set_fan_cycle_trace(trace)

    def test_applied_markers_use_the_effective_duty(self):
        self._set_trace(cpu_applied=3, gpu_applied=30)
        entries = self.canvas._applied_marker_entries()
        self.assertEqual(len(entries), 2)
        y_percent, text, color = entries[0]
        self.assertEqual(y_percent, 25.0)  # 3 % reaches the EC as 25 %
        self.assertEqual(text, f"CPU 25{tr('percent_unit')}")
        self.assertEqual(entries[1][1], f"GPU 30{tr('percent_unit')}")

    def test_markers_vanish_when_bios_owns_the_fans(self):
        self._set_trace(cpu_applied=55, gpu_applied=44)
        self.assertEqual(len(self.canvas._applied_marker_entries()), 2)
        self.canvas.state.set_applied_fan_mode(FAN_MODE_BIOS)
        self.assertEqual(self.canvas._applied_marker_entries(), [])

    def test_probe_reports_both_channels_and_the_floor(self):
        self.canvas.cpu_curve_data = [[40, 0], [70, 50]]
        self.canvas.gpu_curve_data = [[40, 0], [70, 50]]
        self.canvas._cpu_interpolator = None
        self.canvas._gpu_interpolator = None
        text = self.canvas._probe_text(60)
        self.assertIn(f"CPU 33{tr('percent_unit')}", text)
        self.assertIn(f"GPU 33{tr('percent_unit')}", text)
        self.assertIn("floor 0", text)

    def test_probe_is_silent_in_bios_mode(self):
        self.canvas.state.set_applied_fan_mode(FAN_MODE_BIOS)
        self.assertIsNone(self.canvas._probe_text(60))

    def test_curve_polygon_spans_the_whole_axis(self):
        # The preview line must reach both plot edges (PCHIP clamps flat
        # outside the table), matching the controller's lookup.
        self.canvas.cpu_curve_data = [[50, 0], [60, 25], [80, 50], [95, 80]]
        self.canvas._cpu_interpolator = None
        poly = self.canvas._create_curve_polygon(self.canvas.cpu_curve_data, 'cpu')
        self.assertIsNotNone(poly)
        plot = self.canvas._plot_area
        self.assertAlmostEqual(poly.at(0).x(), plot.left(), places=3)
        self.assertAlmostEqual(poly.at(poly.count() - 1).x(), plot.right(), places=3)


if __name__ == "__main__":
    unittest.main()
