# -*- coding: utf-8 -*-
"""
提供一个中心化的服务层(AppServices)，将后端逻辑与UI解耦。
增加了优雅退出逻辑，在程序关闭时将风扇交还BIOS控制，并为崩溃安全机制记录当前风扇模式。
"""

import os
import sys
import threading
import time
from typing import Optional, List, Any, Callable, Dict, Tuple

from gui.qt import QObject, Signal, Slot, QTimer

from .wmi_interface import WMIInterface, WMIError
from .auto_temp_controller import AutoTemperatureController
from .state import AppState, ProfileState
from .fan_duty import percent_to_raw, effective_percent
from .fan_ramp import UP_STEP_PERCENT, next_fan_percent, next_target
from .fan_trace import ChannelTrace, FanCycleTrace
from .fan_target import (
    FAULT_TARGET_BOTH, FAULT_TARGET_ONE, GuardInputMedian, guard_floor,
    select_fan_target, select_per_fan_targets,
)
from .thermal_guard import ThermalGuardWatchdog
from .gpu_power import feedforward_offset
from .noise_shaping import anti_beat_detune, fan_load_assist, twin_wake
from .ssd_health import SsdHealthSampler
from .gpu_supervisor import (
    GpuKeeperSupervisor, keeper_task_state, read_gpu_nvml, start_keeper_task,
)
from tools.localization import tr
from config.settings import (
    FAN_MODE_BIOS, FAN_MODE_AUTO, FAN_MODE_CUSTOM, FAN_MODE_UNKNOWN,
    SSD_HEALTH_POLL_INTERVAL_S,
    GPU_KEEPER_WATCH_INTERVAL_MS, GPU_KEEPER_WATCH_FIRST_DELAY_MS,
    GPU_KEEPER_WATCH_COOLDOWN_S,
    CHARGE_POLICY_CUSTOM, BATTERY_POLICY_CODES, BATTERY_CODE_POLICIES,
    CHARGE_POLICY_READ_ERROR_VALUE, CHARGE_THRESHOLD_READ_ERROR_VALUE,
    CHARGE_WATCH_INTERVAL_MS,
    INIT_APPLIED_PERCENTAGE, TEMP_READ_ERROR_VALUE, RPM_READ_ERROR_VALUE,
    SET_AUTO_FAN_STATUS, SET_CUSTOM_FAN_STATUS, SET_CHARGE_STOP,
    DEFAULT_TARGET_HYSTERESIS_PERCENT, FAN_STALL_CYCLES, TEMP_SMOOTH_ALPHA,
    NVML_FF_IDLE_W, NVML_FF_K_C_PER_W,
    HOT_ALERT_TEMP_C, HOT_ALERT_RESET_C, HOT_ALERT_SUSTAINED_CYCLES,
    LAST_MODE_FILENAME, HEARTBEAT_FILENAME, WMIInternalSignal,
    GET_DYNAMIC_BOOST_STATUS, SET_DYNAMIC_BOOST_STATUS,
)

# H4 keepalive: reassert the software-control EC flags at least this often (cycles).
FLAG_REASSERT_EVERY_CYCLES = 8
# H3 safety: a control cycle that takes longer than this means the worker is hung.
CYCLE_WATCHDOG_MS = 8000

_MODE_LABEL_KEYS = {
    FAN_MODE_AUTO: "mode_auto", FAN_MODE_CUSTOM: "mode_custom", FAN_MODE_BIOS: "mode_bios",
}


def _mode_label(mode: str) -> str:
    key = _MODE_LABEL_KEYS.get(mode)
    return tr(key) if key else mode

FanTable = List[List[int]]

class AppServices(QObject):
    """中心化服务层，管理所有后端控制器并响应应用状态的变化。"""

    # Drive health is a slow, GUI-irrelevant read: the worker thread emits the
    # finished reading and whoever owns the card decides how to show it. Kept
    # out of AppState because nothing else keys off it (no fan/charge policy
    # consumes drive health) and the sampler must not run on the GUI thread.
    ssd_sample_ready = Signal(object)   # list[dict] from SsdHealthSampler
    ssd_warning = Signal(str)           # one-shot degradation message

    def __init__(self, state: AppState, parent: Optional[QObject] = None):
        super().__init__(parent)
        self._is_shutting_down = False
        self._emergency_latched = False
        self.state = state
        self._current_profile: Optional[ProfileState] = None
        self.wmi_interface = WMIInterface()
        self.auto_temp_controller = AutoTemperatureController()
        # Static setter map for _update_state_from_sensor_data: replaces the
        # per-tick hasattr/getattr reflection walk. Keys without a matching
        # AppState setter (gpu_power_w, raw EC status getters) were skipped
        # before and stay absent here.
        self._sensor_setters = {
            'cpu_temp': state.set_cpu_temp, 'gpu_temp': state.set_gpu_temp,
            'gpu_asleep': state.set_gpu_asleep, 'gpu_util': state.set_gpu_util,
            'fan1_rpm': state.set_fan1_rpm, 'fan2_rpm': state.set_fan2_rpm,
            'ec_fixed_fan_speed_raw': state.set_ec_fixed_fan_speed_raw,
            'battery_health': state.set_battery_health, 'battery_cycles': state.set_battery_cycles,
            'battery_percent': state.set_battery_percent,
            'charge_policy': state.set_applied_charge_policy,
            'charge_threshold': state.set_applied_charge_threshold,
        }

        self.controller_timer = QTimer(self)
        self.controller_timer.timeout.connect(self._perform_control_cycle)
        self._last_wmi_recovery_attempt: float = 0.0
        self._cycle_in_flight = False
        self._cycles_since_flag_reassert = 0
        self._pending_cycle: Optional[Dict[str, Any]] = None
        self._mode_generation = 0
        self._cycle_generation = 0
        self._auto_target: Optional[int] = None
        # GPU channel's own auto target / zero-release streak (split mode).
        self._gpu_auto_target: Optional[int] = None
        # Consecutive zero raw targets (fan_ramp.next_target zero-release
        # debounce); EMA-smoothed control temps; engaged thermal-guard floors
        # per sensor (fan_target.guard_floor engage/release hysteresis).
        self._zero_streak = 0
        self._gpu_zero_streak = 0
        self._cpu_ctrl_temp: Optional[float] = None
        self._gpu_ctrl_temp: Optional[float] = None
        self._cpu_guard_floor = 0
        self._gpu_guard_floor = 0
        # Median-of-3 over the RAW temps that feed the guard floors: the EC's
        # CPU reading spikes ~30 degC between ticks at idle on this chassis,
        # and the floor anchors turn a single spike into 20-30 % of duty
        # hunting (see fan_target.GuardInputMedian).  Raw-with-median, not
        # EMA, keeps the floor's fast attack on a real rise.
        self._cpu_guard_input = GuardInputMedian()
        self._gpu_guard_input = GuardInputMedian()
        # Drive health: daily tick plus one read a few seconds after launch, in
        # its own daemon thread (the probe opens its own COM apartment, see
        # ssd_health._open_storage_namespace). One read at a time; the sampler
        # itself also refuses early calls, so a timer drift cannot stack reads.
        self._ssd_sampler = SsdHealthSampler()
        self._ssd_poll_running = False
        self._ssd_timer = QTimer(self)
        self._ssd_timer.setInterval(max(1, int(SSD_HEALTH_POLL_INTERVAL_S * 1000)))
        self._ssd_timer.timeout.connect(self._schedule_ssd_poll)
        self._ssd_timer.start()
        # First read shortly after launch; parented single-shot timer rather
        # than QTimer.singleShot so a destroyed AppServices cannot leave a
        # dangling callback behind (that crashed the offscreen test teardown).
        self._ssd_first_timer = QTimer(self)
        self._ssd_first_timer.setSingleShot(True)
        self._ssd_first_timer.timeout.connect(self._schedule_ssd_poll)
        self._ssd_first_timer.start(8000)
        # GPU keeper supervision: the keeper holds the dGPU at P8 and nothing
        # restarts it if it dies (Task Scheduler restart-on-failure did not
        # fire, measured 2026-11-30). Watches the latch signature, not the
        # process, so a keeper that never got a context is caught too.
        self._gpu_supervisor = GpuKeeperSupervisor(
            read_gpu=read_gpu_nvml,
            start_task=start_keeper_task,
            task_state=keeper_task_state,
            log=self._log_control_event,
            cooldown_s=GPU_KEEPER_WATCH_COOLDOWN_S,
        )
        self._gpu_supervisor_running = False
        self._gpu_supervisor_timer = QTimer(self)
        self._gpu_supervisor_timer.setInterval(GPU_KEEPER_WATCH_INTERVAL_MS)
        self._gpu_supervisor_timer.timeout.connect(self._schedule_gpu_supervisor_check)
        self._gpu_supervisor_timer.start()
        self._gpu_supervisor_first_timer = QTimer(self)
        self._gpu_supervisor_first_timer.setSingleShot(True)
        self._gpu_supervisor_first_timer.timeout.connect(
            self._schedule_gpu_supervisor_check)
        self._gpu_supervisor_first_timer.start(GPU_KEEPER_WATCH_FIRST_DELAY_MS)
        # Monotonic timestamp of the last successful control cycle; read by
        # the thermal-guard thread (via _loop_alive_age_s) to stand down
        # while the loop itself is applying the guard floors.
        self._loop_alive_mono: float = 0.0
        self._fan1_stall_cycles = 0
        self._fan2_stall_cycles = 0
        self._fan_stall_reported = False
        self._last_stall_message = ""
        self._cycle_watchdog = QTimer(self)
        self._cycle_watchdog.setSingleShot(True)
        self._cycle_watchdog.timeout.connect(self._on_cycle_watchdog)
        self._resume_timer = QTimer(self)
        self._resume_timer.setSingleShot(True)
        self._resume_timer.timeout.connect(self.recover_after_resume)
        # Charge watch: periodically re-read the EC's charge policy/threshold
        # and rewrite the profile's values when firmware drifted (sleep, EC
        # reset, battery pull). Without this, a dropped charge limit silently
        # lets the battery charge to 100 %.
        self._charge_watch_timer = QTimer(self)
        self._charge_watch_timer.timeout.connect(self._verify_charge_state)
        self._charge_watch_timer.start(CHARGE_WATCH_INTERVAL_MS)
        self._charge_verify_in_flight = False
        self._last_charge_write_ms = 0.0
        # Visibility-independent WMI watchdog: on_gui_tick is the other recovery
        # driver and it stops while the window is hidden, so a failed
        # recover_after_resume() would leave the control loop dead in the tray
        # (fans latched at the last duty) until the window is shown.
        self._recovery_timer = QTimer(self)
        self._recovery_timer.setInterval(15000)
        self._recovery_timer.timeout.connect(self._recover_if_dead)
        self._recovery_timer.start()
        # Sustained-hot balloon state (see _update_hot_alert).
        self._hot_alert_cycles = 0
        self._hot_alert_active = False
        # USB charge-while-asleep/off: one-shot EC reads/writes, one request
        # in flight at a time, latest user intent queued behind it.
        self._usb_charge_in_flight = False
        self._usb_charge_pending: Optional[Tuple[str, bool]] = None
        # GPU Dynamic Boost: same one-shot discipline, plus the last target
        # actually written so an unchanged profile never re-writes the EC.
        self._gpu_boost_in_flight = False
        self._gpu_boost_pending_sync = False
        self._last_gpu_boost_target: Optional[int] = None

        self.state.set_controller_status_message(tr("initializing"))
        self._is_ui_visible: bool = False

        # 为崩溃安全机制/外部看门狗定义状态文件路径
        self._last_mode_file_path = os.path.join(self.state.paths.base_dir, LAST_MODE_FILENAME)
        self._heartbeat_file_path = os.path.join(self.state.paths.base_dir, HEARTBEAT_FILENAME)
        # A crash leaves last_mode=emergency and the EC at 80%.  Do not
        # auto-apply the profile's quiet curve if Task Scheduler relaunched us.
        self._suppress_profile_fan_mode = self._read_last_mode_file() == "emergency"
        self._last_heartbeat_ms: float = 0.0
        self._write_heartbeat(force=True)

        # Independent EC-level fail-safe: bridges control-loop stalls by
        # forcing the guard floor from its own EC polls - but stands down
        # while the loop is cycling (see core/thermal_guard).
        self._thermal_guard = ThermalGuardWatchdog(
            self.state.paths.base_dir, loop_alive=self._loop_alive_age_s)
        self._thermal_guard.start()

        self._connect_to_state_signals()

    def _connect_to_state_signals(self):
        self.state.active_profile_changed.connect(self._on_active_profile_changed)

    @Slot(ProfileState)
    def _on_active_profile_changed(self, profile: Optional[ProfileState]):
        if self._current_profile:
            try:
                self._current_profile.fan_mode_changed.disconnect(self.set_fan_mode)
                self._current_profile.custom_fan_speed_changed.disconnect(self.set_custom_fan_speed)
                self._current_profile.battery_charge_policy_changed.disconnect(self.set_battery_charge_policy)
                self._current_profile.battery_charge_threshold_changed.disconnect(self.set_battery_charge_threshold)
                self._current_profile.cpu_fan_table_changed.disconnect(self._update_controller_curves)
                self._current_profile.gpu_fan_table_changed.disconnect(self._update_controller_curves)
                self._current_profile.appearance_changed.disconnect(self._update_controller_settings)
            except (AttributeError, RuntimeError): pass

        self._current_profile = profile
        self._reset_auto_state()
        self._reset_stall_state()
        if not profile:
            self.controller_timer.stop()
            return

        profile.fan_mode_changed.connect(self.set_fan_mode)
        profile.custom_fan_speed_changed.connect(self.set_custom_fan_speed)
        profile.battery_charge_policy_changed.connect(self.set_battery_charge_policy)
        profile.battery_charge_threshold_changed.connect(self.set_battery_charge_threshold)
        profile.cpu_fan_table_changed.connect(self._update_controller_curves)
        profile.gpu_fan_table_changed.connect(self._update_controller_curves)
        profile.appearance_changed.connect(self._update_controller_settings)

        self._update_controller_curves()
        self._update_controller_settings()
        if self._suppress_profile_fan_mode:
            self._suppress_profile_fan_mode = False
            self.state.set_applied_fan_mode(FAN_MODE_UNKNOWN)
            self.state.set_is_fan_control_panel_enabled(True)
            self.state.set_controller_status_message(tr("emergency_recovered"))
        else:
            self.set_fan_mode(profile.get_fan_mode())
        self.set_battery_charge_policy(profile.get_battery_charge_policy())

    def _update_controller_curves(self):
        if self._current_profile:
            self.auto_temp_controller.update_curves(
                self._current_profile.get_cpu_fan_table(),
                self._current_profile.get_gpu_fan_table()
            )
            self._reset_auto_state()

    def _update_controller_settings(self):
        if self._current_profile:
            controller_interval = self._current_profile.get_value('controller_update_interval_ms')
            if self.controller_timer.interval() != controller_interval:
                self.controller_timer.setInterval(controller_interval)
            # Mirror the NVML poll gate outside control cycles: this runs on
            # profile activation and appearance_changed, so BIOS mode and
            # pre-first-cycle states also drop a stale/default poll gate.
            self.wmi_interface.set_nvml_poll_enabled(
                bool(self._current_profile.get_value("gpu_power_feedforward", True)))
            # Profile activation and appearance_changed both land here, so
            # unchecking the boost box in the active profile applies at once.
            self._sync_gpu_boost()

    def initialize_wmi(self) -> bool:
        if not self.wmi_interface.start():
            init_error = self.wmi_interface.get_initialization_error()
            error_msg = tr("wmi_init_error_msg", error=str(init_error))
            self.state.set_controller_status_message(error_msg)
            return False
        self.state.set_controller_status_message("")
        self.refresh_usb_charge_settings()
        self.refresh_gpu_boost_state()
        return True

    # ----------------------------------------------------------- drive health ---
    def _schedule_ssd_poll(self) -> None:
        """Kick one drive-health read on its own thread."""
        if self._ssd_poll_running or self._is_shutting_down:
            return
        threading.Thread(target=self._poll_ssd_health, daemon=True,
                         name="SsdHealthProbe").start()

    def _poll_ssd_health(self) -> None:
        self._ssd_poll_running = True
        try:
            sample = self._ssd_sampler.sample()
        except Exception as error:  # the one place a probe bug must not escape
            print(f"SSD health sample failed: {error}", file=sys.stderr)
            sample = None
        finally:
            self._ssd_poll_running = False
        if sample is None:
            return  # not due: keep whatever the card already shows
        self.ssd_sample_ready.emit(sample.drives)
        if sample.warning:
            self.ssd_warning.emit(sample.warning)

    # --------------------------------------------------------- gpu keeper ---
    def _schedule_gpu_supervisor_check(self) -> None:
        """Run one supervision pass off the GUI thread (NVML + schtasks I/O)."""
        if self._gpu_supervisor_running or self._is_shutting_down:
            return
        threading.Thread(target=self._run_gpu_supervisor_check, daemon=True,
                         name="GpuKeeperSupervisor").start()

    def _run_gpu_supervisor_check(self) -> None:
        self._gpu_supervisor_running = True
        try:
            self._gpu_supervisor.check()
        except Exception as error:  # never let supervision break the loop
            print(f"GPU keeper supervision failed: {error}", file=sys.stderr)
        finally:
            self._gpu_supervisor_running = False

    def shutdown(self):
        """执行优雅关机程序。崩溃紧急锁存后不再把风扇交还 BIOS。"""
        if self._is_shutting_down:
            return
        self._is_shutting_down = True
        self.controller_timer.stop()
        self._cycle_watchdog.stop()
        self._thermal_guard.stop(join_s=3.0)
        self._cycle_in_flight = False
        self._cycle_generation += 1
        self._pending_cycle = None
        if self._resume_timer.isActive():
            self._resume_timer.stop()
        self._charge_watch_timer.stop()
        self._recovery_timer.stop()
        self._ssd_timer.stop()
        self._gpu_supervisor_timer.stop()
        if self.state.get_applied_fan_mode() != FAN_MODE_BIOS and not self._fan_emergency_latched():
            print("Graceful exit: handing fan control back to BIOS...")
            try:
                self._configure_bios_fan_control()
                self._write_last_mode_state(FAN_MODE_BIOS)
                print("Graceful exit: fan mode set to BIOS.")
            except WMIError as e:
                # Leave last_mode as auto/custom: the external watchdog will
                # retry once this process is gone.
                print(f"Graceful exit: failed to set BIOS fan mode: {e}", file=sys.stderr)
        # Restore the firmware's own Dynamic Boost mode if a profile turned it
        # off. Runs even when the emergency latch skipped the fan handback.
        stock = self.state.get_gpu_boost_firmware_mode()
        if stock in (1, 2):
            try:
                if int(self.wmi_interface.execute_method(GET_DYNAMIC_BOOST_STATUS)) == 0:
                    self.wmi_interface.execute_method(
                        SET_DYNAMIC_BOOST_STATUS, Data=float(stock))
            except Exception as error:
                print(f"Graceful exit: failed to restore GPU boost mode: {error}",
                      file=sys.stderr)
        if self.wmi_interface:
            self.wmi_interface.stop(join_timeout=2.0)

    def _configure_bios_fan_control(self):
        """阻塞式 BIOS 移交，仅在退出路径使用。"""
        self.wmi_interface.execute_method(SET_AUTO_FAN_STATUS, Data=1.0)
        self.wmi_interface.execute_method(SET_CUSTOM_FAN_STATUS, Data=0.0)

    def _request_bios_control(self, generation: Optional[int] = None,
                              on_done: Optional[Callable[[bool], None]] = None,
                              fallback_mode: Optional[str] = None):
        """异步 BIOS 移交；成功后才写 last_mode=bios。"""
        def _finished(result: Any, exc: Optional[Exception]):
            if generation is not None and generation != self._mode_generation:
                return  # a newer mode request superseded this one
            if exc is not None:
                print(f"WMI operation failed while handing fans to BIOS: {exc}", file=sys.stderr)
                self.state.set_controller_status_message(
                    tr("fan_mode_apply_failed", mode=_mode_label(FAN_MODE_BIOS)))
                if fallback_mode in (FAN_MODE_AUTO, FAN_MODE_CUSTOM):
                    # Keep the EC under the previous curve instead of leaving
                    # it untouched until the external watchdog fires.
                    self.state.set_applied_fan_mode(fallback_mode)
                    self.state.set_is_fan_control_panel_enabled(True)
                    if not self.controller_timer.isActive():
                        self.controller_timer.start()
                    self._perform_control_cycle()
                else:
                    self.state.set_applied_fan_mode(FAN_MODE_UNKNOWN)
                    self.state.set_applied_fan_speed_percent(INIT_APPLIED_PERCENTAGE)
                    self.state.set_applied_gpu_fan_percent(INIT_APPLIED_PERCENTAGE)
                    self.state.set_fan_cycle_trace(None)
                if on_done:
                    on_done(False)
                return
            self.state.set_applied_fan_mode(FAN_MODE_BIOS)
            self.state.set_is_fan_control_panel_enabled(False)
            self.state.set_applied_fan_speed_percent(INIT_APPLIED_PERCENTAGE)
            self.state.set_applied_gpu_fan_percent(INIT_APPLIED_PERCENTAGE)
            self.state.set_fan_cycle_trace(None)
            self._write_last_mode_state(FAN_MODE_BIOS)
            if on_done:
                on_done(True)

        self.wmi_interface.submit_async(WMIInternalSignal.APPLY_BIOS_CONTROL, on_done=_finished)

    def mark_emergency_latched(self):
        self._emergency_latched = True

    def _fan_emergency_latched(self) -> bool:
        if self._emergency_latched:
            return True
        for name in ("__main__", "main"):
            mod = sys.modules.get(name)
            if mod is not None and getattr(mod, "_emergency_latched", False):
                return True
        return False

    def _reset_auto_state(self):
        """Reset both channels' auto targets and zero-release streaks."""
        self._auto_target = None
        self._gpu_auto_target = None
        self._zero_streak = 0
        self._gpu_zero_streak = 0

    def _reset_stall_state(self):
        self._fan1_stall_cycles = 0
        self._fan2_stall_cycles = 0
        if self._fan_stall_reported and self.state.get_controller_status_message() == self._last_stall_message:
            self.state.set_controller_status_message("")
        self._fan_stall_reported = False
        self._last_stall_message = ""

    def note_resume(self):
        """把连续的唤醒广播折叠成一次恢复。"""
        if self._is_shutting_down:
            return
        self._resume_timer.start(1500)

    def _recover_wmi_if_due(self):
        """Worker线程死亡时尝试重建WMI；30秒节流，失败时上报wmi_error。"""
        now = time.monotonic()
        if now - self._last_wmi_recovery_attempt < 30.0:
            return
        self._last_wmi_recovery_attempt = now
        self._log_control_event("wmi recovery attempt")
        try:
            self.wmi_interface.stop(join_timeout=1.0)
        except Exception:
            pass
        if self.wmi_interface.start(init_timeout=3.0):
            self._log_control_event("wmi recovery ok")
            self.state.set_controller_status_message("")
            self._reset_auto_state()
            profile = self._current_profile
            if profile and self.state.get_applied_fan_mode() in (FAN_MODE_AUTO, FAN_MODE_CUSTOM):
                # recover_after_resume() stops the timer and returns early when
                # the first rebuild after wake fails; this recovery is then the
                # only chance to bring the loop back, so the timer must be
                # restarted here too - otherwise the EC sits at the last duty
                # until the user touches fan mode.
                if not self.controller_timer.isActive():
                    self.controller_timer.start()
                self._perform_control_cycle()
        else:
            self._log_control_event("wmi recovery failed")
            self.state.set_controller_status_message(tr("wmi_error"))

    @Slot()
    def _recover_if_dead(self):
        if self._is_shutting_down or self.wmi_interface.is_running:
            return
        self._recover_wmi_if_due()

    def recover_after_resume(self):
        """重建 WMI。自动模式在恢复后立刻写一次风扇速度。"""
        if self._is_shutting_down:
            return
        self.controller_timer.stop()
        self.wmi_interface.stop(join_timeout=2.0)
        if not self.wmi_interface.start(init_timeout=5.0):
            self.state.set_controller_status_message(tr("wmi_error"))
            return
        profile = self._current_profile
        if not profile:
            return
        self._reset_auto_state()
        mode = profile.get_fan_mode()
        self.set_fan_mode(mode)
        if mode == FAN_MODE_AUTO:
            self._perform_control_cycle()
        # The EC can drop its charge policy/threshold across sleep (or the
        # battery was pulled): verify and rewrite on drift.
        self._verify_charge_state()
        # The EC may also have reset the Dynamic Boost mode across sleep.
        self.refresh_gpu_boost_state()

    @Slot(bool)
    def on_power_source_changed(self, on_ac: bool):
        """AC attach/detach: switch profiles when the user bound one to this
        power source, and re-verify the charge state either way (the EC can
        drop its charge setting across power transitions)."""
        if self._is_shutting_down:
            return
        binding = self.state.get_profile_on_ac() if on_ac else self.state.get_profile_on_battery()
        if binding and binding != self.state.get_active_profile_name() and binding in self.state.profile_order:
            self.state.set_active_profile_name(binding)
        self._verify_charge_state()

    def _read_last_mode_file(self) -> str:
        try:
            with open(self._last_mode_file_path, "r", encoding="utf-8", errors="replace") as f:
                return f.read().strip()
        except OSError:
            return ""

    def _write_last_mode_state(self, mode: str):
        """将当前风扇模式写入状态文件，用于崩溃恢复。"""
        try:
            with open(self._last_mode_file_path, 'w', encoding='ascii') as f:
                f.write(mode)
                f.flush()
                os.fsync(f.fileno())
        except OSError as e:
            print(f"Warning: could not write {LAST_MODE_FILENAME}: {e}", file=sys.stderr)

    #: Rotate control_loop.log to .old once it exceeds this size.
    CONTROL_LOG_MAX_BYTES = 262144

    def _log_control_event(self, message: str) -> None:
        """Cycle-failure / recovery trace in the data home.

        Healthy loops never write here: an empty or missing control_loop.log
        means the WMI path has been clean since install. Written from GUI-
        thread slots only (single writer, no lock needed).
        """
        try:
            path = os.path.join(self.state.paths.base_dir, "control_loop.log")
            try:
                if os.path.exists(path) and os.path.getsize(path) > self.CONTROL_LOG_MAX_BYTES:
                    os.replace(path, path + ".old")
            except OSError:
                pass
            with open(path, "a", encoding="utf-8") as fh:
                fh.write(f"[{time.strftime('%Y-%m-%dT%H:%M:%S')}] {message}\n")
        except OSError:
            pass

    def _write_heartbeat(self, force: bool = False):
        """Mtime is the liveness signal read by the external watchdog.
        Cycle-path writes are batched to at most one per 5 s — still an
        order of magnitude under WATCHDOG_HEARTBEAT_STALE_S (45 s)."""
        now = time.monotonic()
        if not force and now - self._last_heartbeat_ms < 5.0:
            return
        self._last_heartbeat_ms = now
        try:
            if not os.path.exists(self._heartbeat_file_path):
                with open(self._heartbeat_file_path, 'w', encoding='ascii') as f:
                    f.write(f"{os.getpid()}\n")
            else:
                os.utime(self._heartbeat_file_path, None)
        except OSError as e:
            print(f"Warning: could not update {HEARTBEAT_FILENAME}: {e}", file=sys.stderr)

    @Slot(str)
    def set_fan_mode(self, mode: str):
        """设置风扇控制模式。自动模式的第一次写入留给控制节拍。"""
        if not self._current_profile:
            return
        previous_mode = self.state.get_applied_fan_mode()
        self._mode_generation += 1
        generation = self._mode_generation
        try:
            if mode == FAN_MODE_AUTO:
                self._reset_auto_state()
                self._reset_stall_state()
                self.auto_temp_controller.reset_state()
                self.state.set_applied_fan_speed_percent(INIT_APPLIED_PERCENTAGE)
                self.state.set_applied_gpu_fan_percent(INIT_APPLIED_PERCENTAGE)
                self.state.set_fan_cycle_trace(None)
                if not self.controller_timer.isActive():
                    self.controller_timer.start()
                self.state.set_applied_fan_mode(FAN_MODE_AUTO)
                self.state.set_is_fan_control_panel_enabled(True)
                self._write_last_mode_state(FAN_MODE_AUTO)
                self._write_heartbeat(force=True)
                self._perform_control_cycle()
            elif mode == FAN_MODE_CUSTOM:
                self._reset_auto_state()
                self._reset_stall_state()
                if not self.controller_timer.isActive():
                    self.controller_timer.start()
                self.state.set_applied_fan_mode(FAN_MODE_CUSTOM)
                self.state.set_is_fan_control_panel_enabled(True)
                self._write_last_mode_state(FAN_MODE_CUSTOM)
                self._write_heartbeat(force=True)
                self._perform_control_cycle()
            elif mode == FAN_MODE_BIOS:
                if self.controller_timer.isActive():
                    self.controller_timer.stop()
                self._reset_auto_state()
                self._reset_stall_state()
                self._request_bios_control(generation=generation, fallback_mode=previous_mode)
            else:
                if self.controller_timer.isActive():
                    self.controller_timer.stop()
                self.state.set_applied_fan_mode(mode)
        except WMIError as e:
            print(f"WMI operation failed in 'set_fan_mode': {e}", file=sys.stderr)
            self.state.set_controller_status_message(
                tr("fan_mode_apply_failed", mode=_mode_label(mode)))
            self.state.set_applied_fan_mode(FAN_MODE_UNKNOWN)
            self.state.set_applied_fan_speed_percent(INIT_APPLIED_PERCENTAGE)
            self.state.set_applied_gpu_fan_percent(INIT_APPLIED_PERCENTAGE)
            self.state.set_fan_cycle_trace(None)

    @Slot(int)
    def set_custom_fan_speed(self, speed: int):
        """自定义滑块变化走同一条斜坡写入路径。"""
        if not self._current_profile or self.state.get_applied_fan_mode() != FAN_MODE_CUSTOM:
            return
        try:
            self._perform_control_cycle()
        except WMIError as e:
            print(f"WMI operation failed in 'set_custom_fan_speed': {e}", file=sys.stderr)
            self.state.set_controller_status_message(tr("wmi_error"))

    def _verify_charge_state(self):
        """Async EC read of the applied charge policy/threshold; rewrites the
        profile's values when firmware drifted (sleep, EC reset, battery pull).
        Cheap enough (2 getters) for the watch timer and resume recovery."""
        if self._is_shutting_down or self._charge_verify_in_flight:
            return
        if not self._current_profile or not self.wmi_interface.is_running:
            return
        if time.monotonic() - self._last_charge_write_ms < 5.0:
            return  # a charge write just landed; its readback covers this window
        self._charge_verify_in_flight = True
        self.wmi_interface.submit_async(
            "_get_charge_status",
            on_done=lambda data, exc: self._on_charge_status(data, exc),
        )

    def _on_charge_status(self, data: Any, exc: Optional[Exception]):
        self._charge_verify_in_flight = False
        if self._is_shutting_down:
            return
        if exc is not None:
            print(f"WMI operation failed in charge watch: {exc}", file=sys.stderr)
            return
        if not self._current_profile:
            return
        data = data or {}
        applied_code = data.get("charge_policy", CHARGE_POLICY_READ_ERROR_VALUE)
        applied_threshold = data.get("charge_threshold", CHARGE_THRESHOLD_READ_ERROR_VALUE)
        try:
            applied_code = int(applied_code)
        except (TypeError, ValueError):
            applied_code = CHARGE_POLICY_READ_ERROR_VALUE
        try:
            applied_threshold = int(applied_threshold)
        except (TypeError, ValueError):
            applied_threshold = CHARGE_THRESHOLD_READ_ERROR_VALUE
        if applied_code >= 0:
            # Reflect EC truth in the UI regardless of whether we rewrite.
            self._update_state_from_sensor_data({"charge_policy": applied_code})
        desired = self._current_profile.get_battery_charge_policy()
        if desired is None or desired not in BATTERY_POLICY_CODES or applied_code < 0:
            return
        applied_name = BATTERY_CODE_POLICIES.get(applied_code)
        drifted = applied_name != desired
        if not drifted and desired == CHARGE_POLICY_CUSTOM:
            try:
                wanted_threshold = int(self._current_profile.get_battery_charge_threshold())
            except (TypeError, ValueError):
                return
            drifted = applied_threshold >= 0 and applied_threshold != wanted_threshold
        if drifted:
            print(f"Charge watch: EC reports {applied_name}/{applied_threshold}%, "
                  f"profile wants {desired}; reapplying.", file=sys.stderr)
            self.state.set_controller_status_message(tr("charge_watch_reapplied"))
            self.set_battery_charge_policy(desired)

    def _schedule_charge_readback(self, requested: Optional[int] = None):
        def _readback():
            self.wmi_interface.submit_async(
                "_get_all_sensors",
                on_done=lambda data, exc: self._on_charge_readback(data, exc, requested),
            )

        QTimer.singleShot(500, _readback)

    def _on_charge_readback(self, sensor_data: Any, exc: Optional[Exception], requested: Optional[int]):
        if exc is not None:
            print(f"WMI operation failed in charge readback: {exc}", file=sys.stderr)
            self.state.set_controller_status_message(tr("wmi_error"))
            return
        self._update_state_from_sensor_data(sensor_data)
        if not sensor_data or requested is None:
            return
        actual = sensor_data.get("charge_threshold", -1)
        try:
            actual = int(actual)
        except (TypeError, ValueError):
            actual = -1
        if actual >= 0 and actual != requested:
            self.state.set_controller_status_message(
                tr("charge_readback_mismatch", actual=actual, requested=requested)
            )

    @Slot(str)
    def set_battery_charge_policy(self, policy_name: str):
        """设置电池充电策略。不写入策略码 1。"""
        if not self._current_profile:
            return
        policy_code = BATTERY_POLICY_CODES.get(policy_name)
        if policy_code is None:
            return
        requested = None
        if policy_name == CHARGE_POLICY_CUSTOM:
            requested = int(self._current_profile.get_battery_charge_threshold())
        self.wmi_interface.submit_async(
            WMIInternalSignal.APPLY_CHARGE_POLICY,
            {
                "policy": float(policy_code),
                "threshold": float(requested) if requested is not None else None,
            },
            on_done=lambda result, exc: self._on_charge_policy_applied(result, exc, requested),
        )

    def _on_charge_policy_applied(self, result: Any, exc: Optional[Exception], requested: Optional[int]):
        if exc is not None:
            print(f"WMI operation failed in 'set_battery_charge_policy': {exc}", file=sys.stderr)
            self.state.set_controller_status_message(tr("wmi_error"))
            return
        self._last_charge_write_ms = time.monotonic()
        self._schedule_charge_readback(requested)

    @Slot(int)
    def set_battery_charge_threshold(self, threshold: int, force_apply: bool = False):
        """设置电池充电阈值，延迟回读，不阻塞 UI 线程。"""
        if not force_apply and (not self._current_profile or self.state.get_applied_charge_policy() != CHARGE_POLICY_CUSTOM):
            return
        self.wmi_interface.submit_async(
            SET_CHARGE_STOP,
            {"Data": float(threshold)},
            on_done=lambda result, exc: self._on_charge_threshold_applied(result, exc, int(threshold)),
        )

    def _on_charge_threshold_applied(self, result: Any, exc: Optional[Exception], threshold: int):
        if exc is not None:
            print(f"WMI operation failed in 'set_battery_charge_threshold': {exc}", file=sys.stderr)
            self.state.set_controller_status_message(tr("wmi_error"))
            return
        self._last_charge_write_ms = time.monotonic()
        self._schedule_charge_readback(threshold)

    # ------------------------------------------------- USB charge (S3/S4) ---
    def refresh_usb_charge_settings(self) -> None:
        """One-shot EC read of both USB charge flags (never polled)."""
        if self._is_shutting_down or self._usb_charge_in_flight:
            return
        if not self.wmi_interface.is_running:
            return
        self._usb_charge_in_flight = True
        self.wmi_interface.submit_async(
            "_get_usb_charge", on_done=self._on_usb_charge_state)

    def _on_usb_charge_state(self, data: Any, exc: Optional[Exception]) -> None:
        self._usb_charge_in_flight = False
        if self._is_shutting_down:
            return
        if exc is not None or not isinstance(data, dict):
            if exc is not None:
                print(f"WMI operation failed reading USB charge state: {exc}",
                      file=sys.stderr)
            self.state.set_usb_charge_sleep(-1)
            self.state.set_usb_charge_hibernate(-1)
        else:
            self.state.set_usb_charge_sleep(
                self._usb_charge_flag(data.get("usb_charge_sleep")))
            self.state.set_usb_charge_hibernate(
                self._usb_charge_flag(data.get("usb_charge_hibernate")))
        pending = self._usb_charge_pending
        if pending is not None:
            self._usb_charge_pending = None
            self.set_usb_charge(*pending)

    @staticmethod
    def _usb_charge_flag(value: Any) -> int:
        """EC flag as 0/1; anything else is unknown (-1), never a guess."""
        try:
            flag = int(value)
        except (TypeError, ValueError):
            return -1
        return flag if flag in (0, 1) else -1

    def set_usb_charge(self, kind: str, enabled: bool) -> None:
        """Write one USB charge flag; the worker's read-back is the result."""
        if kind not in ("sleep", "hibernate"):
            return
        if self._is_shutting_down:
            return
        if self._usb_charge_in_flight:
            # Latest intent wins; the in-flight read-back drains first.
            self._usb_charge_pending = (kind, bool(enabled))
            return
        self._usb_charge_in_flight = True
        self.wmi_interface.submit_async(
            WMIInternalSignal.APPLY_USB_CHARGE,
            {"kind": kind, "enabled": bool(enabled)},
            on_done=lambda readback, exc: self._on_usb_charge_applied(
                kind, bool(enabled), readback, exc),
        )

    def _on_usb_charge_applied(self, kind: str, enabled: bool, readback: Any,
                               exc: Optional[Exception]) -> None:
        self._usb_charge_in_flight = False
        if self._is_shutting_down:
            return
        if exc is not None:
            print(f"WMI operation failed applying USB charge setting: {exc}",
                  file=sys.stderr)
            self.state.set_controller_status_message(tr("usb_charge_apply_failed"))
            self.refresh_usb_charge_settings()
        else:
            self._on_usb_charge_state(readback, None)
            key = "usb_charge_sleep" if kind == "sleep" else "usb_charge_hibernate"
            actual = self._usb_charge_flag(
                readback.get(key) if isinstance(readback, dict) else None)
            if actual != (1 if enabled else 0):
                self.state.set_controller_status_message(tr("usb_charge_apply_failed"))
        pending = self._usb_charge_pending
        if pending is not None:
            self._usb_charge_pending = None
            self.set_usb_charge(*pending)

    # ------------------------------------------------- GPU Dynamic Boost ---
    def refresh_gpu_boost_state(self) -> None:
        """One-shot EC read of the Dynamic Boost mode (never polled)."""
        if self._is_shutting_down or self._gpu_boost_in_flight:
            return
        if not self.wmi_interface.is_running:
            return
        self._gpu_boost_in_flight = True
        self.wmi_interface.submit_async(
            "_get_gpu_boost_mode", on_done=self._on_gpu_boost_state)

    def _on_gpu_boost_state(self, mode: Any, exc: Optional[Exception]) -> None:
        self._gpu_boost_in_flight = False
        if self._is_shutting_down:
            return
        try:
            current = int(mode)
        except (TypeError, ValueError):
            current = -1
        if exc is not None or current not in (0, 1, 2, 3):
            if exc is not None:
                print(f"WMI operation failed reading GPU boost mode: {exc}",
                      file=sys.stderr)
            self.state.set_gpu_boost_supported(False)
            self._finish_gpu_boost_op()
            return
        if current in (1, 2) and current != self.state.get_gpu_boost_firmware_mode():
            # Capture the firmware's own on-mode; ProfileManager persists it.
            # A stored 1/2 is never overwritten by 0/3/-1.
            self.state.set_gpu_boost_firmware_mode(current)
        supported = current in (1, 2) or (
            current == 0 and self.state.get_gpu_boost_firmware_mode() in (1, 2))
        self.state.set_gpu_boost_supported(supported)
        if supported:
            self._sync_gpu_boost(current_mode=current)
        else:
            self._finish_gpu_boost_op()

    def _sync_gpu_boost(self, current_mode: Optional[int] = None) -> None:
        """Drive the EC boost mode toward the active profile's switch."""
        if self._is_shutting_down or not self.wmi_interface.is_running:
            return
        profile = self._current_profile
        if not profile or not self.state.get_gpu_boost_supported():
            return
        stored = self.state.get_gpu_boost_firmware_mode()
        if profile.get_value("gpu_boost_enabled", True):
            if stored not in (1, 2):
                return  # cannot know the on value: never write blind
            target = stored
        else:
            target = 0
        if current_mode is None and target == self._last_gpu_boost_target:
            return
        if self._gpu_boost_in_flight:
            self._gpu_boost_pending_sync = True
            return
        if current_mode is None:
            self._gpu_boost_in_flight = True
            self.wmi_interface.submit_async(
                "_get_gpu_boost_mode",
                on_done=lambda mode, exc: self._on_gpu_boost_sync_read(mode, exc),
            )
            return
        if current_mode == target:
            self._last_gpu_boost_target = target
            self._finish_gpu_boost_op()
            return
        self._gpu_boost_in_flight = True
        self.wmi_interface.submit_async(
            WMIInternalSignal.APPLY_GPU_BOOST,
            {"mode": target},
            on_done=lambda readback, exc: self._on_gpu_boost_applied(
                target, readback, exc),
        )

    def _on_gpu_boost_sync_read(self, mode: Any, exc: Optional[Exception]) -> None:
        self._gpu_boost_in_flight = False
        if self._is_shutting_down:
            return
        if exc is not None:
            print(f"WMI operation failed reading GPU boost mode: {exc}",
                  file=sys.stderr)
            self._finish_gpu_boost_op()
            return
        try:
            current = int(mode)
        except (TypeError, ValueError):
            current = -1
        if current not in (0, 1, 2, 3):
            self._finish_gpu_boost_op()
            return
        self._sync_gpu_boost(current_mode=current)

    def _on_gpu_boost_applied(self, target: int, readback: Any,
                              exc: Optional[Exception]) -> None:
        self._gpu_boost_in_flight = False
        if self._is_shutting_down:
            return
        try:
            actual = int(readback)
        except (TypeError, ValueError):
            actual = -1
        if exc is not None or actual != target:
            if exc is not None:
                print(f"WMI operation failed applying GPU boost mode: {exc}",
                      file=sys.stderr)
            self.state.set_controller_status_message(tr("gpu_boost_apply_failed"))
        else:
            self._last_gpu_boost_target = target
        self._finish_gpu_boost_op()

    def _finish_gpu_boost_op(self) -> None:
        if self._gpu_boost_pending_sync:
            self._gpu_boost_pending_sync = False
            self._sync_gpu_boost()

    def _smooth_control_temp(self, state: Optional[float], raw: float) -> float:
        """EMA for the control path only (alpha TEMP_SMOOTH_ALPHA).

        Error values pass through untouched so fault detection keeps its exact
        contract; the first valid reading after an error re-seeds instead of
        easing in from stale state.
        """
        if raw == TEMP_READ_ERROR_VALUE:
            return raw
        if state is None or state == TEMP_READ_ERROR_VALUE:
            return raw
        return state + TEMP_SMOOTH_ALPHA * (raw - state)

    @Slot()
    def _perform_control_cycle(self):
        """心跳（非阻塞）：向 WMI worker 提交一次温度/转速读取，回调里决定目标并异步写入。"""
        if self._is_shutting_down:
            return
        if not self.wmi_interface.is_running:
            self._recover_wmi_if_due()
            return
        mode = self.state.get_applied_fan_mode()
        if mode not in (FAN_MODE_AUTO, FAN_MODE_CUSTOM) or not self._current_profile:
            return
        if self._cycle_in_flight:
            return
        self._cycle_in_flight = True
        self._cycle_generation += 1
        cycle_id = self._cycle_generation
        self._cycle_watchdog.start(CYCLE_WATCHDOG_MS)
        self.wmi_interface.submit_async(
            "_get_core_sensors",
            on_done=lambda result, exc: self._on_cycle_temps(result, exc, cycle_id),
        )

    def _on_cycle_temps(self, temps: Any, exc: Optional[Exception], cycle_id: int):
        if cycle_id != self._cycle_generation:
            return  # stale callback from a cycle the watchdog already retired
        try:
            if exc is not None:
                raise exc
            mode = self.state.get_applied_fan_mode()
            if self._is_shutting_down or mode not in (FAN_MODE_AUTO, FAN_MODE_CUSTOM) or not self._current_profile:
                self._cycle_watchdog.stop()
                self._cycle_in_flight = False
                return
            data = temps or {}
            cpu_temp = data.get("cpu_temp", TEMP_READ_ERROR_VALUE)
            gpu_temp = data.get("gpu_temp", TEMP_READ_ERROR_VALUE)
            gpu_asleep = bool(data.get("gpu_asleep", False))
            fan1_rpm = data.get("fan1_rpm", RPM_READ_ERROR_VALUE)
            fan2_rpm = data.get("fan2_rpm", RPM_READ_ERROR_VALUE)
            gpu_power_w = data.get("gpu_power_w")
            gpu_util = data.get("gpu_util")
            # Keep the worker's NVML gate in sync with the active profile's
            # feed-forward flag: profiles with it disabled make no NVML
            # calls at all, so the dGPU is free to enter D3cold.
            self.wmi_interface.set_nvml_poll_enabled(
                bool(self._current_profile.get_value("gpu_power_feedforward", True)))
            if self._is_ui_visible:
                self.state.set_cpu_temp(cpu_temp)
                self.state.set_gpu_temp(gpu_temp)
                self.state.set_fan1_rpm(fan1_rpm)
                self.state.set_fan2_rpm(fan2_rpm)
            self.state.set_gpu_asleep(gpu_asleep)
            # Utilization is display-only; keep it fresh while hidden so the
            # dashboard is current on show (footer dedupes identical text).
            self.state.set_gpu_util(gpu_util if gpu_util is not None else -1)

            # Control path runs on EMA-smoothed temps: integer EC temps
            # through the curve slopes would otherwise wobble the target
            # every tick. Raw temps still feed the UI, hot-alert, and fault
            # detection (the EMA passes error values through untouched, so
            # fault semantics are unchanged).
            cpu_ctrl = self._smooth_control_temp(self._cpu_ctrl_temp, cpu_temp)
            gpu_ctrl = self._smooth_control_temp(self._gpu_ctrl_temp, gpu_temp)
            self._cpu_ctrl_temp = cpu_ctrl
            self._gpu_ctrl_temp = gpu_ctrl
            # Mirror the smoothed control temps for the curve canvas: raw
            # temps drive the dotted crosshairs, the EMA ring shows the
            # operating point the controller actually acts on. Same
            # UI-visibility gate as the raw-temps block above.
            if self._is_ui_visible:
                self.state.set_cpu_ctrl_temp(cpu_ctrl)
                self.state.set_gpu_ctrl_temp(gpu_ctrl)

            if mode == FAN_MODE_CUSTOM:
                cpu_base = gpu_base = 0
                custom_speed = int(self._current_profile.get_custom_fan_speed())
                ff_offset_c = 0.0
            else:
                # NVML feed-forward: lift the GPU curve input by a power-based
                # offset so the fan reacts while heat is still travelling to
                # the heatsink. Unknown power / asleep dGPU -> no offset. The
                # offset cap eases in after an NVML idle-skip resume so the
                # fans don't step off the floor duty in one write.
                gpu_ff_temp = gpu_ctrl
                if (gpu_ctrl != TEMP_READ_ERROR_VALUE
                        and self._current_profile.get_value("gpu_power_feedforward", True)):
                    gpu_ff_temp = gpu_ctrl + feedforward_offset(
                        gpu_power_w, NVML_FF_IDLE_W, NVML_FF_K_C_PER_W,
                        self.wmi_interface.ff_max_boost_cap())
                cpu_base = self.auto_temp_controller.cpu_curve_target(cpu_ctrl)
                gpu_base = self.auto_temp_controller.gpu_curve_target(gpu_ff_temp)
                custom_speed = 0
                ff_offset_c = (float(gpu_ff_temp - gpu_ctrl)
                               if gpu_ctrl != TEMP_READ_ERROR_VALUE else 0.0)

            # Guard floors key on RAW temps: the EMA lags load onset by a few
            # ticks, and a lagging floor let an under-floor duty through at
            # load onset (bench 2026-11-16: 26 % written at raw cpu 90 °C).
            # The floor curve is continuous (core/fan_target.guard_floor), so
            # integer sensor noise becomes a +-4 % duty wiggle that the 2 %
            # target hysteresis absorbs - no engage/release state to carry.
            # The raw sample goes through a median-of-3 first: on this chassis
            # the EC CPU reading steps 57 <-> 87 degC at idle (2026-11-30,
            # <=25 % per-core load), and the 30 degC swing straight into the
            # anchors hunted the CPU channel 36-68 % (see GuardInputMedian).
            self._cpu_guard_floor = guard_floor(self._cpu_guard_input.push(cpu_temp))
            self._gpu_guard_floor = guard_floor(self._gpu_guard_input.push(gpu_temp))
            # Split fan control: each EC channel follows its own die's curve.
            # Auto-mode only (the UI toggle is disabled outside auto); custom
            # mode keeps one slider driving both channels.
            split = (mode == FAN_MODE_AUTO) and bool(
                self._current_profile.get_value("split_fan_control", True))
            # Per-stage deltas for the UI pipeline trace: (0, 0) outside the
            # stage's branch, and each stage is upward-only so the deltas are
            # never negative. Capture only; nothing below reads them.
            twin_delta = detune_delta = assist_delta = (0, 0)
            if split:
                cpu_target, gpu_target = select_per_fan_targets(
                    mode, custom_speed, cpu_base, gpu_base,
                    cpu_temp, gpu_temp, gpu_asleep,
                    self._cpu_guard_floor, self._gpu_guard_floor)
                # Acoustic shaping (auto/split only), upward-only; the
                # guard/fault overlays above are final. twin_wake parks a
                # stopped sibling at the spin floor so no fan spins alone
                # on the shared heatsink; detune splits identical spinning
                # parks past the blade-pass beat band; assist spreads
                # one-sided bursts across both fans.
                if self._current_profile.get_value("fan_twin_wake", True):
                    before_cpu, before_gpu = cpu_target, gpu_target
                    cpu_target, gpu_target = twin_wake(cpu_target, gpu_target)
                    twin_delta = (cpu_target - before_cpu, gpu_target - before_gpu)
                if self._current_profile.get_value("anti_beat_detune", True):
                    before_cpu, before_gpu = cpu_target, gpu_target
                    cpu_target, gpu_target = anti_beat_detune(cpu_target, gpu_target)
                    detune_delta = (cpu_target - before_cpu, gpu_target - before_gpu)
                if self._current_profile.get_value("fan_load_assist", True):
                    before_cpu, before_gpu = cpu_target, gpu_target
                    cpu_target, gpu_target = fan_load_assist(cpu_target, gpu_target)
                    assist_delta = (cpu_target - before_cpu, gpu_target - before_gpu)
                shaped = (cpu_target, gpu_target)
                cpu_target, self._zero_streak = next_target(
                    self._auto_target, cpu_target,
                    DEFAULT_TARGET_HYSTERESIS_PERCENT, self._zero_streak)
                gpu_target, self._gpu_zero_streak = next_target(
                    self._gpu_auto_target, gpu_target,
                    DEFAULT_TARGET_HYSTERESIS_PERCENT, self._gpu_zero_streak)
                self._auto_target = cpu_target
                self._gpu_auto_target = gpu_target
                target = cpu_target  # UI target display stays CPU-channel
            else:
                raw_target = select_fan_target(
                    mode, custom_speed, max(cpu_base, gpu_base),
                    cpu_temp, gpu_temp, gpu_asleep,
                    self._cpu_guard_floor, self._gpu_guard_floor,
                )
                shaped = (raw_target, raw_target)
                if mode == FAN_MODE_AUTO:
                    target, self._zero_streak = next_target(
                        self._auto_target, raw_target,
                        DEFAULT_TARGET_HYSTERESIS_PERCENT, self._zero_streak)
                    self._auto_target = target
                else:
                    target = raw_target
                gpu_target = target

            # Ramp shaping (auto mode): curve-driven rises glide instead of
            # jumping, and same-tick start surges are staggered one channel
            # apart, so a burst reads as a ramp instead of two fans spinning
            # up in lockstep.  Custom mode always jumps.
            prev_cpu = self.state.get_applied_fan_speed_percent()
            prev_gpu = self.state.get_applied_gpu_fan_percent()
            cpu_bad = cpu_temp == TEMP_READ_ERROR_VALUE
            gpu_bad = gpu_temp == TEMP_READ_ERROR_VALUE and not gpu_asleep
            cpu_safety = max(self._cpu_guard_floor,
                             FAULT_TARGET_BOTH if cpu_bad else 0)
            gpu_safety = (0 if gpu_asleep else
                          max(self._gpu_guard_floor,
                              FAULT_TARGET_ONE if gpu_bad else 0))
            # applied == -1 marks a fresh session (mode/profile switch,
            # resume): the first cycle jumps fully.  Afterwards curve rises
            # glide; guard/fault floors bypass the glide in every case, and
            # the independent thermal-guard thread still owns EC floors.
            cpu_up = (UP_STEP_PERCENT if mode == FAN_MODE_AUTO
                      and prev_cpu >= 0 else None)
            gpu_up = (UP_STEP_PERCENT if mode == FAN_MODE_AUTO
                      and prev_gpu >= 0 else None)
            if split:
                percent = next_fan_percent(prev_cpu, target,
                                           cpu_safety, cpu_up)
                gpu_percent = next_fan_percent(prev_gpu, gpu_target,
                                               gpu_safety, gpu_up)
            else:
                # One shared duty in mirrored mode: fold both channels'
                # safety floors, matching select_fan_target's overlay.
                mirror_safety = max(cpu_safety, gpu_safety)
                percent = next_fan_percent(prev_cpu, target,
                                           mirror_safety, cpu_up)
                gpu_percent = next_fan_percent(prev_gpu, gpu_target,
                                               mirror_safety, gpu_up)
            if (cpu_up is not None and gpu_up is not None
                    and prev_cpu <= 0 and prev_gpu <= 0
                    and percent > 0 and gpu_percent > 0):
                # Both channels would fire the 57-raw minimum-spin start
                # surge in the same tick; hold the smaller starter one tick
                # so the inrush and its noise arrive separately.  The held
                # channel's target state is already positive, so it starts
                # on the next cycle untouched.
                if percent >= gpu_percent:
                    gpu_percent = 0
                else:
                    percent = 0
            self._update_fan_stall(percent, gpu_percent, fan1_rpm, fan2_rpm, gpu_asleep)
            self._update_hot_alert(cpu_temp, gpu_temp, gpu_asleep)

            changed = (percent != self.state.get_applied_fan_speed_percent()
                       or gpu_percent != self.state.get_applied_gpu_fan_percent())
            self._cycles_since_flag_reassert += 1
            will_write = (changed
                          or self._cycles_since_flag_reassert >= FLAG_REASSERT_EVERY_CYCLES)
            # The trace reports the applied duty, so on the skip path it
            # carries what the EC is still running (identical to percent/
            # gpu_percent there anyway) instead of a duty nobody wrote.
            applied_cpu = (percent if will_write
                           else self.state.get_applied_fan_speed_percent())
            applied_gpu = (gpu_percent if will_write
                           else self.state.get_applied_gpu_fan_percent())
            trace = FanCycleTrace(
                mode=mode, split=split, gpu_asleep=gpu_asleep,
                ff_offset_c=ff_offset_c,
                custom_speed_pct=custom_speed if mode == FAN_MODE_CUSTOM else None,
                cpu=ChannelTrace(
                    raw_temp=float(cpu_temp),
                    ctrl_temp=None if mode == FAN_MODE_CUSTOM or cpu_bad else float(cpu_ctrl),
                    curve_pct=None if mode == FAN_MODE_CUSTOM or cpu_bad else int(cpu_base),
                    guard_pct=int(self._cpu_guard_floor),
                    shaped_pct=int(shaped[0]),
                    target_pct=int(target),
                    applied_pct=int(applied_cpu),
                    twin_wake_delta=int(twin_delta[0]),
                    detune_delta=int(detune_delta[0]),
                    assist_delta=int(assist_delta[0]),
                ),
                gpu=ChannelTrace(
                    raw_temp=float(gpu_temp),
                    ctrl_temp=None if mode == FAN_MODE_CUSTOM or gpu_bad else float(gpu_ctrl),
                    curve_pct=None if mode == FAN_MODE_CUSTOM or gpu_bad else int(gpu_base),
                    guard_pct=int(self._gpu_guard_floor),
                    shaped_pct=int(shaped[1]),
                    target_pct=int(gpu_target),
                    applied_pct=int(applied_gpu),
                    twin_wake_delta=int(twin_delta[1]),
                    detune_delta=int(detune_delta[1]),
                    assist_delta=int(assist_delta[1]),
                ),
            )
            if will_write:
                # H4：仅在占空比变化或 keepalive 到期时写 EC（reassert 同时重写占空比，双保险）。
                self._pending_cycle = {"target": target, "percent": percent,
                                       "gpu_target": gpu_target, "gpu_percent": gpu_percent,
                                       "trace": trace}
                self.wmi_interface.submit_async(
                    WMIInternalSignal.APPLY_FAN_CONTROL,
                    {"cpu_duty_raw": float(percent_to_raw(percent)),
                     "gpu_duty_raw": float(percent_to_raw(gpu_percent)),
                     "reassert_flags": True},
                    on_done=lambda result, exc: self._on_cycle_applied(result, exc, cycle_id),
                )
                return  # in_flight 保持 True，watchdog 继续看护
            self._cycle_watchdog.stop()
            self._cycle_in_flight = False
            self._write_heartbeat()
            self._mark_loop_alive()
            self.state.set_auto_fan_target_speed_percent(target)
            self.state.set_fan_cycle_trace(trace)
        except Exception as e:
            self._cycle_watchdog.stop()
            self._cycle_in_flight = False
            self._on_cycle_failed(e)

    def _update_hot_alert(self, cpu_temp: float, gpu_temp: float, gpu_asleep: bool):
        """Balloon once after HOT_ALERT_SUSTAINED_CYCLES consecutive cycles at
        or above HOT_ALERT_TEMP_C (ignoring a sleeping dGPU's error value);
        re-arms once every readable sensor is below HOT_ALERT_RESET_C, so the
        next excursion alerts again instead of being suppressed forever."""
        sensors = [cpu_temp]
        if not gpu_asleep:
            sensors.append(gpu_temp)
        readable = [t for t in sensors
                    if t is not None and t != TEMP_READ_ERROR_VALUE]
        hot = any(t >= HOT_ALERT_TEMP_C for t in readable)
        if hot:
            self._hot_alert_cycles += 1
            if self._hot_alert_cycles >= HOT_ALERT_SUSTAINED_CYCLES and not self._hot_alert_active:
                self._hot_alert_active = True
                detail = " / ".join(f"{t:.0f} °C" for t in readable)
                self.state.set_controller_status_message(
                    tr("sustained_hot_alert", temps=detail))
            return
        self._hot_alert_cycles = 0
        if not readable or all(t < HOT_ALERT_RESET_C for t in readable):
            self._hot_alert_active = False

    def _update_fan_stall(self, cpu_percent: int, gpu_percent: int,
                          fan1_rpm: Any, fan2_rpm: Any, gpu_asleep: bool):
        """Stall detection per channel: a channel with a zero commanded duty
        resets its own counter (a sleeping dGPU's stopped fan is not a stall)."""
        cpu_duty_raw = percent_to_raw(cpu_percent)
        gpu_duty_raw = percent_to_raw(gpu_percent)

        stalled_fans = []
        if cpu_duty_raw <= 0:
            self._fan1_stall_cycles = 0
        elif fan1_rpm == 0:
            self._fan1_stall_cycles += 1
            if self._fan1_stall_cycles >= FAN_STALL_CYCLES:
                stalled_fans.append(tr("fan_label_cpu"))
        else:
            self._fan1_stall_cycles = 0

        if gpu_asleep or gpu_duty_raw <= 0:
            self._fan2_stall_cycles = 0
        elif fan2_rpm == 0:
            self._fan2_stall_cycles += 1
            if self._fan2_stall_cycles >= FAN_STALL_CYCLES:
                stalled_fans.append(tr("fan_label_gpu"))
        else:
            self._fan2_stall_cycles = 0

        if stalled_fans:
            if not self._fan_stall_reported:
                self._fan_stall_reported = True
                # Report the stalled channel's own duty: in split mode the
                # two channels run different duties, and the old shared
                # `percent` name does not exist in this scope at all.
                stalled_duty = (cpu_percent if self._fan1_stall_cycles >= FAN_STALL_CYCLES
                                else gpu_percent)
                self._last_stall_message = tr(
                    "fan_stall_warning",
                    fans=", ".join(stalled_fans),
                    duty=effective_percent(stalled_duty),
                )
                self.state.set_controller_status_message(self._last_stall_message)
        elif self._fan1_stall_cycles == 0 and self._fan2_stall_cycles == 0:
            if self._fan_stall_reported and self.state.get_controller_status_message() == self._last_stall_message:
                self.state.set_controller_status_message("")
            self._fan_stall_reported = False
            self._last_stall_message = ""

    def _on_cycle_applied(self, result: Any, exc: Optional[Exception], cycle_id: int):
        if cycle_id != self._cycle_generation:
            return  # stale callback from a cycle the watchdog already retired
        self._cycle_watchdog.stop()
        self._cycle_in_flight = False
        if exc is not None:
            self._on_cycle_failed(exc)
            return
        pending, self._pending_cycle = self._pending_cycle, None
        if not pending:
            return
        self._cycles_since_flag_reassert = 0
        self._write_heartbeat()
        self._mark_loop_alive()
        # 飞行中用户切到 BIOS：异步纠正刚写入的软件标志。
        if self.state.get_applied_fan_mode() == FAN_MODE_BIOS:
            self._request_bios_control(generation=self._mode_generation)
            return
        self.state.set_auto_fan_target_speed_percent(pending["target"])
        self.state.set_applied_fan_speed_percent(pending["percent"])
        self.state.set_applied_gpu_fan_percent(pending["gpu_percent"])
        self.state.set_fan_cycle_trace(pending["trace"])

    def _on_cycle_failed(self, error: Exception):
        print(f"WMI operation failed in control cycle: {error}", file=sys.stderr)
        self._log_control_event(f"cycle failed: {error!r}")
        self.state.set_controller_status_message(tr("wmi_error"))
        self._reset_auto_state()
        self._reset_stall_state()
        # A failed cycle produced no applied duty; do not leave stale numbers.
        self.state.set_fan_cycle_trace(None)
        if self._is_ui_visible:
            self.state.set_cpu_temp(TEMP_READ_ERROR_VALUE)
            self.state.set_gpu_temp(TEMP_READ_ERROR_VALUE)
        self.state.set_gpu_asleep(False)

    def _mark_loop_alive(self) -> None:
        """Successful control cycle: the loop owns the EC until this mark
        goes stale (monotonic write is GIL-atomic for the guard thread)."""
        self._loop_alive_mono = time.monotonic()
        # A transient EC stall (one 5 s timeout, a busy worker) used to latch
        # the error banner until the next worker rebuild, so a single hiccup
        # showed "WMI Error" for hours. A cycle that just completed is the
        # proof the path recovered; only our own banner is cleared, never a
        # stall/thermal/charge message.
        if self.state.get_controller_status_message() == tr("wmi_error"):
            self.state.set_controller_status_message("")

    def _loop_alive_age_s(self) -> Optional[float]:
        """Seconds since the last successful cycle, or None before the
        first one (None keeps the thermal guard armed)."""
        if self._loop_alive_mono <= 0.0:
            return None
        return time.monotonic() - self._loop_alive_mono

    def _on_cycle_watchdog(self):
        """周期超过 CYCLE_WATCHDOG_MS：worker 多半卡死在 COM 调用里。重建接口而不是冻结。"""
        if self._is_shutting_down or not self._cycle_in_flight:
            return
        self._cycle_in_flight = False
        self._cycle_generation += 1
        self._pending_cycle = None
        self._reset_auto_state()
        self._log_control_event("cycle watchdog fired: rebuilding worker")
        try:
            self.wmi_interface.stop(join_timeout=1.0)
        except Exception:
            pass
        if not self.wmi_interface.start(init_timeout=3.0):
            self.state.set_controller_status_message(tr("wmi_error"))
            return
        # The rebuild is done; drive the next cycle now instead of waiting for
        # the 15 s recovery timer. Without this the EC sits at the last duty
        # for up to 15 s after every watchdog rebuild (control_loop.log shows
        # rebuilds on 11-20, 11-29, 11-30, 12-02, 12-03).
        if self.state.get_applied_fan_mode() in (FAN_MODE_AUTO, FAN_MODE_CUSTOM):
            if not self.controller_timer.isActive():
                self.controller_timer.start()
            self._perform_control_cycle()

    @Slot()
    def on_gui_tick(self):
        """由UI定时器触发，用于刷新UI显示的传感器数据。"""
        if self._is_shutting_down:
            return
        if not self.wmi_interface.is_running:
            self._recover_wmi_if_due()
            return
        if not self._is_ui_visible:
            return

        # The control cycle decides at controller_update_interval_ms (1.5 s
        # default) and does NOT feed the display cache — without a poll here
        # the footer's UI refresh only re-pushed stale data in auto/custom.
        # In BIOS/UNKNOWN this tick is the only poller. In auto/custom,
        # request a read-only sweep only when the cache is older than the UI
        # cadence: the visible refresh honours the footer setting, EC control
        # decisions keep their own slower cadence, and NVML stays behind its
        # usual gates (asleep latch + idle skip) inside _get_core_sensors.
        if self.state.get_applied_fan_mode() not in (FAN_MODE_AUTO, FAN_MODE_CUSTOM):
            self.wmi_interface.request_core_sensor_poll()
        elif self.wmi_interface.get_core_sensor_age_ms() >= self.state.get_gui_update_interval_ms():
            self.wmi_interface.request_core_sensor_poll()
        sensor_data = self.wmi_interface.get_latest_core_sensor_data()
        self._update_state_from_sensor_data(sensor_data)

    def request_full_status_update(self):
        """非阻塞的完整传感器刷新。"""
        if self._is_shutting_down:
            return
        self.wmi_interface.submit_async("_get_all_sensors", on_done=self._on_full_status)

    def _on_full_status(self, sensor_data: Any, exc: Optional[Exception]):
        if exc is not None:
            print(f"WMI operation failed in full status update: {exc}", file=sys.stderr)
            self.state.set_controller_status_message(tr("wmi_error"))
            return
        self._update_state_from_sensor_data(sensor_data)

    @Slot()
    def perform_full_status_update(self):
        """执行一次全局的、阻塞式的WMI查询。成功时返回传感器字典。"""
        try:
            sensor_data = self.wmi_interface.get_all_sensors_sync()
            self._update_state_from_sensor_data(sensor_data)
            return sensor_data
        except WMIError as e:
            print(f"WMI operation failed in 'perform_full_status_update': {e}", file=sys.stderr)
            self.state.set_controller_status_message(tr("wmi_error"))
            return None

    def _update_state_from_sensor_data(self, sensor_data: dict):
        """Push sensor values into AppState via the static setter map
        (change-gated setters keep the old dedup semantics)."""
        if not sensor_data:
            return
        if 'charge_policy' in sensor_data:
            sensor_data['charge_policy'] = BATTERY_CODE_POLICIES.get(sensor_data['charge_policy'], "err")
        for key, setter in self._sensor_setters.items():
            if key in sensor_data:
                setter(sensor_data[key])

    def set_ui_visibility(self, is_visible: bool):
        """当UI可见性变化时调用。"""
        self._is_ui_visible = is_visible
        self.wmi_interface.set_nvml_util_enabled(bool(is_visible))
        if is_visible:
            self.request_full_status_update()
