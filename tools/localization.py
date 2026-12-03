# -*- coding: utf-8 -*-
"""
处理应用的国际化(i18n)。

这里就是唯一的字符串来源：没有 JSON 语言文件，没有磁盘 IO。
新增字符串只需要同时添加到下面两个字典里，`tests.test_localization`
会强制两个字典的键集合完全一致。
"""

from typing import Dict
from config.settings import DEFAULT_LANGUAGE, KNOWN_LANGUAGES

# ==============================================================================
# 默认翻译字典
# ==============================================================================

# --- 默认英文翻译 ---
DEFAULT_ENGLISH_TRANSLATIONS: Dict[str, str] = {
    # 窗口和UI元素
    "window_title": "Gigahelm",
    "mode_bios": "BIOS",
    "mode_auto": "Auto",
    "mode_custom": "Custom",
    "custom_speed_label": "Custom speed",
    "charge_threshold_label": "Charge limit",
    "cpu_curve_button": "CPU",
    "gpu_curve_button": "GPU",
    "reset_curve_button": "Reset curve",
    "advanced_options_button": "Advanced…",
    "readout_caption": "LIVE READOUT",
    "controller_notice_title": "Controller notice",
    "start_on_boot_label": "Start on Boot",
    "notifications_label": "Action notifications",
    "notifications_tooltip": "Balloon confirmations when switching profiles or charge limits. Fault and thermal alerts always show.",
    "percent_unit": "%",
    "rpm_unit": " RPM",
    "celsius_unit": "°C",
    "rename_button": "Rename",
    "delete_button": "Delete",

    # 仪表盘卡片
    "curve_card_title": "Fan curves",
    "stat_battery_caption": "Battery",
    "stat_gpu_asleep": "asleep",

    # 工具提示
    "curve_point_badge_format": "Temp {temp}°C · Speed {speed}%",
    "canvas_accessible_name": "Fan curve editor",
    # Plot glyphs only: the interactions live in the inline hint above the plot.
    "canvas_tooltip": "Dashed stair: safety floor (raised automatically with temperature).\nHollow ring: EMA-smoothed operating point.\nDotted crosshairs: live CPU/GPU sensor position.\nFilled dots: draggable curve points.\nPale band: duties the EC rewrites to its 25% minimum.",
    "legend_cpu_curve": "CPU curve",
    "legend_gpu_curve": "GPU curve",
    "legend_ema_point": "EMA operating point",
    "legend_safety_floor": "Safety floor",
    "legend_envelope": "Mirrored output",
    "legend_fixed_duty": "Fixed duty",
    "rail_mode_split": "Split",
    "rail_mode_mirrored": "Mirrored",
    "rail_cpu_fan": "CPU fan",
    "rail_gpu_fan": "GPU fan",
    "rail_pipeline_format": "{raw}→{ctrl}°C · curve {curve}% · floor {floor}%",
    "rail_fixed_line": "fixed {speed}% · floor {floor}%",
    "rail_sensor_error_line": "sensor error · floor {floor}%",
    "rail_no_cycle": "waiting for control cycle",
    "rail_bios_line": "firmware controls both fans",
    "rail_twin_wake_pill": "twin +{pct}%",
    "rail_detune_pill": "detune +{pct}%",
    "rail_assist_pill": "assist +{pct}%",
    "rail_ff_pill": "power FF +{c}°C",
    "rail_gpu_asleep_pill": "GPU asleep",
    "canvas_ec_band_label": "EC min-spin 25%",
    "canvas_probe_format": "{temp}°C · CPU {cpu}% · GPU {gpu}% · floor {floor}%",
    "canvas_envelope_label": "Mirrored output",
    "canvas_fixed_duty_label": "Fixed {speed}%",
    "canvas_bios_banner": "BIOS controls the fans — edits are saved and apply in Auto",
    "canvas_unknown_banner": "Fan control unavailable — values may be stale",
    "curve_no_room_for_point": "No free temperature slot left for another point",
    "profile_chip_tooltip": "Click to activate. Right-click for more actions.",
    "profile_actions_tooltip": "Actions for the active profile",
    "add_profile_tooltip": "Add a new profile",
    "start_on_boot_tooltip": "Automatically start with Windows via Task Scheduler.",
    "ff_checkbox_label": "GPU power feed-forward",
    "ff_checkbox_tooltip": "Auto mode only: lift the GPU fan curve by predicted GPU heat (NVML power) so fans react before the heatsink warms up.",
    "split_fan_checkbox_label": "Independent CPU / GPU fan control",
    "split_fan_checkbox_tooltip": "Each fan follows its own die's curve; the GPU fan stays off while the GPU is cool or asleep",
    "detune_checkbox_label": "Anti-beat detune (whistle smoothing)",
    "detune_checkbox_tooltip": "Lifts the GPU fan slightly above the CPU fan when both park at the same speed, so the two fans' blade-pass tones stop beating into a rough whistle",
    "assist_checkbox_label": "Fan load assist (burst smoothing)",
    "assist_checkbox_tooltip": "Lifts the already-spinning cooler fan partway toward the hot one (shared heatsink), spreading bursts across both fans instead of one fan sweeping alone",
    "twin_wake_checkbox_label": "Twin-fan park (no lone spinners)",
    "twin_wake_checkbox_tooltip": "Keeps both fans spinning together on the shared heatsink: when one fan runs and its sibling is stopped (GPU asleep or its curve at 0), the stopped fan is parked at the 25 % minimum-spin duty - two slow fans are quieter than one faster fan dragging air past a stalled sibling",
    "shaping_disabled_not_split": "Requires Independent CPU / GPU fan control (auto mode)",
    "fan_mode_tooltip": "Select the fan control mode.\nBIOS: Control by hardware\nAuto: Control by temperature curve\nCustom: Fixed fan speed",
    "custom_fan_speed_tooltip": "Set a fixed fan speed for Custom mode.\nThe EC idles the fans below raw duty 57 (25%): requests of 1-24% all drive 25%, and the display shows the effective duty.",
    "charge_policy_tooltip": "Select the battery charging policy.\nBIOS: Default hardware behavior\nCustom: Limit charging to a specific threshold",
    "charge_mode_bios": "Firmware default",
    "charge_mode_custom": "Custom cap",
    "charge_threshold_tooltip": "Set the maximum charge level for Custom policy.",
    "reset_curve_tooltip": "Reset the currently active curve to its default points.",
    "undo_curve_tooltip": "Undo the last curve edit (Ctrl+Z)",
    "redo_curve_tooltip": "Re-apply the last undone curve edit (Ctrl+Shift+Z)",
    "editable_label_tooltip": "Double-click to enter a value manually.",
    "maximize_button_tooltip": "Maximize",
    "restore_button_tooltip": "Restore",

    # 配置文件菜单
    "profile_menu_activate": "Activate",
    "profile_menu_save": "Save current settings here",
    "profile_menu_manage": "Rename or delete…",
    "profile_overwrite_confirm_title": "Overwrite profile",
    "profile_overwrite_confirm_msg": "Replace the saved settings of '{name}' with the current settings?",

    # 主题
    "theme_mode_system": "System",
    "theme_mode_dark": "Dark",
    "theme_mode_light": "Light",

    # 状态消息
    "initializing": "Initializing...",
    "paused": "Paused (Hidden)",
    "saving_config": "Config saved.",
    "saving_in_progress": "Saving…",
    "shutting_down": "Shutting down...",
    "profile_saved_message": "Settings saved to '{profile_name}'.",
    "value_not_available": "—",
    "fan_label_cpu": "CPU fan",
    "fan_label_gpu": "GPU fan",
    "fan_stall_warning": "Fan stall: {fans} reports 0 RPM at {duty}% duty.",
    "emergency_recovered": "Emergency fan speed (80%) is still latched. Select a fan mode to take control.",
    "config_save_error": "Could not save the config: {error}",
    "config_corrupt_recovered": "The config was corrupt; defaults were loaded. A copy was kept at {path}.",
    "curve_shared_duty_tooltip": "CPU and GPU curves share one duty: the higher target wins.",
    "battery_health_format": "Health {health}",
    "battery_cycles_format": "{cycles} cycles",
    "battery_bar_tooltip": "Charge level; the tick marks the charge limit.",
    "battery_bar_tooltip_cap": "Charge level; the tick marks the charge limit ({limit}%).",
    "drive_wear_format": "wear {value}",
    "drive_temp_format": "temp {value}",
    "charge_readback_mismatch": "Charge limit readback {actual}% != requested {requested}%",
    "charge_watch_reapplied": "Battery charge setting drifted from profile; reapplied",
    "sustained_hot_alert": "Sustained high temperature ({temps}) - check airflow and cooling",
    "tray_menu_profiles": "Profiles",
    "tray_menu_charge_limit": "Charge limit",
    "power_source_off": "Off",
    "power_source_ac_label": "On AC use",
    "power_source_battery_label": "On battery use",

    # 状态卡片页脚
    "stat_gpu_util_format": "util {util}%",

    # 错误和对话框
    "wmi_init_error_title": "WMI Error",
    "wmi_init_error_msg": "Failed to initialize WMI.\nEnsure Gigabyte drivers are installed.\n\nError: {error}",
    "wmi_error": "WMI Error",
    "temp_error": "ERR",
    "rpm_error": "ERR",
    "rename_profile_title": "Manage Profile",
    "rename_profile_label": "Enter a new name for '{old_name}':",
    "delete_profile_title": "Delete Profile",
    "delete_profile_confirm_msg": "Are you sure you want to permanently delete the profile '{name}'?",
    "add_profile_title": "Add New Profile",
    "add_profile_label": "Enter name for the new profile:",
    "add_profile_error_title": "Invalid Name",
    "add_profile_empty_name_error": "Profile name cannot be empty.",
    "add_profile_duplicate_name_error": "A profile named '{name}' already exists.",
    "elevation_error_title": "Elevation Error",
    "elevation_error_msg": "Failed to elevate privileges. Please run as administrator.",
    "task_scheduler_error_msg": "Task Scheduler failed.\nCommand: {command}\n\nError: {error}",
    "start_on_boot_error_title": "Start on Boot failed",
    "start_on_boot_error_msg": "The scheduled task could not be changed:\n{error}",
    "unhandled_exception_title": "Unhandled Exception",
    "single_instance_error_title": "Application Already Running",
    "single_instance_error_msg": "Another instance of {app_name} is already running.\nActivating the existing window.",
    "cli_action_done_title": "Command Applied",
    "cli_action_failed_title": "Command Failed",
    "cli_profile_not_found": "Profile '{profile}' was not found. Please create it first.",
    "cli_profile_applied": "Activated profile '{profile}'.",
    "cli_policy_applied": "Applied charge policy '{policy}'.",
    "cli_profile_and_policy_applied": "Activated '{profile}' and applied charge policy '{policy}'.",
    "cli_no_action": "No command action was provided.",

    # 托盘菜单
    "tray_menu_show_hide": "Show / Hide",
    "tray_menu_settings": "Settings…",
    "tray_menu_quit": "Quit",
    "tray_still_running_title": "Still running",
    "tray_still_running_msg": "Closed to the tray - fan control keeps running. Click the tray icon to reopen the window.",

    # 语言显示名称
    "lang_display_name_en": "English",
    "lang_display_name_zh": "中文",

    # UX pass: minimum-curve notice, disabled-FF reason, apply failures,
    # unit strings that were previously hardcoded
    "curve_min_points_reached": "A curve needs at least {n} points",
    "ff_disabled_not_auto": "Only available in Auto mode",
    "split_disabled_not_auto": "Only applies in auto mode",
    "fan_mode_apply_failed": "Fan mode '{mode}' rejected; previous mode kept",
    "refresh_ms": "{ms} ms",
    "refresh_speed_format": "{name} ({ms} ms)",
    "refresh_speed_fast": "Fast",
    "refresh_speed_normal": "Normal",
    "refresh_speed_relaxed": "Relaxed",
    "refresh_speed_saver": "Power saver",
    "tray_charge_percent": "{n}%",

    # Settings surface
    "settings_title": "Settings",
    "settings_apply_hint": "Changes are saved immediately.",
    "settings_tooltip": "Language, theme, startup, notifications, display refresh and power-source profiles.",
    "settings_section_appearance": "Appearance",
    "settings_section_behavior": "Behavior",
    "settings_section_profiles": "Power-source profiles",
    "settings_section_battery": "Battery",
    "usb_charge_sleep_label": "Keep USB ports powered while the laptop sleeps",
    "usb_charge_sleep_tooltip": "The EC can keep USB devices charging in sleep (S3). This drains the battery while the machine is asleep.",
    "usb_charge_hibernate_label": "Keep USB ports powered while the laptop is hibernated",
    "usb_charge_hibernate_tooltip": "Same as the sleep setting, for hibernation (S4). Newer models report that they do not support it.",
    "usb_charge_unsupported": "This model does not report USB charging settings.",
    "usb_charge_apply_failed": "Could not change the USB power setting.",
    "gpu_boost_checkbox_label": "Allow GPU Dynamic Boost in this profile",
    "gpu_boost_checkbox_tooltip": "Off writes the EC boost-off mode; On restores the firmware mode captured when Gigahelm started. Restored on exit.",
    "gpu_boost_unsupported": "This model does not report a GPU boost mode.",
    "gpu_boost_apply_failed": "Could not change the GPU boost mode.",
    "language_label": "Language",
    "theme_label": "Theme",
    "display_refresh_label": "Display refresh",
    "display_refresh_tooltip": "How often the dashboard repaints sensor values.",
    "power_source_hint": "Switches the active profile automatically when the power source changes.",
    "close_button": "Close",

    # Fan card advanced options (stored per profile)
    "advanced_options_label": "Advanced (per profile)",
    "advanced_hint_auto_only": "Only available in Auto mode.",
    "advanced_hint_split_only": "Needs independent CPU / GPU fan control.",

    # Curve canvas interactions
    "canvas_hint": "Drag a point · double-click to add · right-click for actions",
    "canvas_delete_point": "Delete point",

    # Drive health card (core/ssd_health.py)
    "stat_ssd_caption": "Drives",
    "ssd_health_tooltip": "Drive health from Windows (HealthStatus) plus NVMe wear and temperature when Gigahelm runs elevated. Threshold-based, not trend-based: a controller or firmware that dies suddenly gives no SMART warning, so backups remain the real protection.",
}

# --- 默认中文翻译 ---
DEFAULT_CHINESE_TRANSLATIONS: Dict[str, str] = {
    # 窗口和UI元素
    "window_title": "Gigahelm",
    "mode_bios": "BIOS",
    "mode_auto": "自动",
    "mode_custom": "自定义",
    "custom_speed_label": "自定义速度",
    "charge_threshold_label": "充电上限",
    "cpu_curve_button": "CPU",
    "gpu_curve_button": "GPU",
    "reset_curve_button": "重置曲线",
    "advanced_options_button": "高级…",
    "readout_caption": "实时读数",
    "controller_notice_title": "控制器通知",
    "start_on_boot_label": "开机启动",
    "notifications_label": "操作通知",
    "notifications_tooltip": "切换配置方案或充电上限时的气泡确认。故障与高温警报始终显示。",
    "percent_unit": "%",
    "rpm_unit": " RPM",
    "celsius_unit": "°C",
    "rename_button": "重命名",
    "delete_button": "删除",

    # 仪表盘卡片
    "curve_card_title": "风扇曲线",
    "stat_battery_caption": "电池",
    "stat_gpu_asleep": "休眠中",

    # 工具提示
    "curve_point_badge_format": "温度 {temp}°C · 速度 {speed}%",
    "canvas_accessible_name": "风扇曲线编辑器",
    # 仅描述图元含义；交互提示显示在图表上方的提示行。
    "canvas_tooltip": "虚线阶梯：安全下限（随温度自动抬高）。\n空心圆环：EMA 平滑后的工作点。\n虚线十字线：CPU/GPU 实时传感器位置。\n实心圆点：可拖动的曲线点。\n浅色区域：EC 会改写为 25% 最低转速的占空比。",
    "legend_cpu_curve": "CPU 曲线",
    "legend_gpu_curve": "GPU 曲线",
    "legend_ema_point": "EMA 工作点",
    "legend_safety_floor": "安全下限",
    "legend_envelope": "镜像输出",
    "legend_fixed_duty": "固定转速",
    "rail_mode_split": "独立",
    "rail_mode_mirrored": "镜像",
    "rail_cpu_fan": "CPU 风扇",
    "rail_gpu_fan": "GPU 风扇",
    "rail_pipeline_format": "{raw}→{ctrl}°C · 曲线 {curve}% · 下限 {floor}%",
    "rail_fixed_line": "固定 {speed}% · 下限 {floor}%",
    "rail_sensor_error_line": "传感器错误 · 下限 {floor}%",
    "rail_no_cycle": "等待控制周期",
    "rail_bios_line": "固件控制两个风扇",
    "rail_twin_wake_pill": "孪生 +{pct}%",
    "rail_detune_pill": "失谐 +{pct}%",
    "rail_assist_pill": "协助 +{pct}%",
    "rail_ff_pill": "功率前馈 +{c}°C",
    "rail_gpu_asleep_pill": "GPU 休眠",
    "canvas_ec_band_label": "EC 最低转速 25%",
    "canvas_probe_format": "{temp}°C · CPU {cpu}% · GPU {gpu}% · 下限 {floor}%",
    "canvas_envelope_label": "镜像输出",
    "canvas_fixed_duty_label": "固定 {speed}%",
    "canvas_bios_banner": "BIOS 控制风扇 — 修改会保存，切换到自动档后生效",
    "canvas_unknown_banner": "风扇控制不可用 — 数值可能已过期",
    "curve_no_room_for_point": "已无可用于新点的空闲温度",
    "profile_chip_tooltip": "左键启用，右键更多操作。",
    "profile_actions_tooltip": "当前配置方案的操作",
    "add_profile_tooltip": "添加新配置文件",
    "start_on_boot_tooltip": "通过任务计划程序随 Windows 自动启动。",
    "ff_checkbox_label": "GPU 功率前馈",
    "ff_checkbox_tooltip": "仅自动模式：根据 GPU 功率预测发热并提前抬高 GPU 风扇曲线，让风扇在散热器变热之前响应。",
    "split_fan_checkbox_label": "CPU / GPU 独立风扇控制",
    "split_fan_checkbox_tooltip": "每个风扇按各自芯片的曲线调速；GPU 低温或休眠时 GPU 风扇停转",
    "detune_checkbox_label": "抗拍频微调（哨音平滑）",
    "detune_checkbox_tooltip": "当两个风扇停在同一转速时，把 GPU 风扇略微抬高，使两把风扇的叶片通过音错开，不再叠加成粗糙的高频哨音",
    "assist_checkbox_label": "风扇负载辅助（突发平滑）",
    "assist_checkbox_tooltip": "单侧负载突增时，把已在旋转的另一侧风扇部分抬向热侧（共用热管散热器），让两个风扇分摊突发，而不是一个风扇独自扫过哨音频段",
    "twin_wake_checkbox_label": "双风扇驻留（防单扇旋转）",
    "twin_wake_checkbox_tooltip": "共用散热器上保持两个风扇同转：一侧风扇旋转而另一侧停转（GPU 休眠或曲线为 0）时，把停转一侧驻留在 25% 起转下限——两把低速风扇比一把高速风扇拖着停滞叶片更安静",
    "shaping_disabled_not_split": "需要先启用 CPU / GPU 独立风扇控制（自动模式）",
    "fan_mode_tooltip": "选择风扇控制模式。\nBIOS: 由硬件控制\n自动: 根据温度曲线控制\n自定义: 固定风扇速度",
    "custom_fan_speed_tooltip": "为自定义模式设置一个固定的风扇速度。\nEC 在原始占空比 57（25%）以下无法维持风扇：1-24% 的请求都会以 25% 运行，显示值为实际生效的占空比。",
    "charge_policy_tooltip": "选择电池充电策略。\nBIOS: 默认硬件行为\n自定义: 将充电限制在特定阈值",
    "charge_mode_bios": "固件默认",
    "charge_mode_custom": "自定义上限",
    "charge_threshold_tooltip": "为自定义策略设置最大充电水平。",
    "reset_curve_tooltip": "将当前活动的曲线重置为其默认点。",
    "undo_curve_tooltip": "撤销上一次曲线编辑（Ctrl+Z）",
    "redo_curve_tooltip": "重新应用已撤销的曲线编辑（Ctrl+Shift+Z）",
    "editable_label_tooltip": "双击以手动输入数值。",
    "maximize_button_tooltip": "最大化",
    "restore_button_tooltip": "还原",

    # 配置文件菜单
    "profile_menu_activate": "启用",
    "profile_menu_save": "保存当前设置到此处",
    "profile_menu_manage": "重命名或删除…",
    "profile_overwrite_confirm_title": "覆盖配置方案",
    "profile_overwrite_confirm_msg": "用当前设置替换 '{name}' 的已保存设置吗？",

    # 主题
    "theme_mode_system": "跟随系统",
    "theme_mode_dark": "深色",
    "theme_mode_light": "浅色",

    # 状态消息
    "initializing": "正在初始化...",
    "paused": "已暂停 (最小化)",
    "saving_config": "配置已保存。",
    "saving_in_progress": "正在保存…",
    "shutting_down": "正在关闭...",
    "profile_saved_message": "设置已保存至 '{profile_name}'。",
    "value_not_available": "—",
    "fan_label_cpu": "CPU 风扇",
    "fan_label_gpu": "GPU 风扇",
    "fan_stall_warning": "风扇停转：{fans} 在 {duty}% 占空比下报告 0 RPM。",
    "emergency_recovered": "紧急风扇转速（80%）仍保持锁定。请选择风扇模式以重新接管。",
    "config_save_error": "无法保存配置：{error}",
    "config_corrupt_recovered": "配置文件损坏，已加载默认值。副本保存在 {path}。",
    "curve_shared_duty_tooltip": "CPU 与 GPU 曲线共用一个占空比：取较高的目标值。",
    "battery_health_format": "健康 {health}",
    "battery_cycles_format": "{cycles} 次循环",
    "battery_bar_tooltip": "电量条；刻度标记充电上限。",
    "battery_bar_tooltip_cap": "电量条；刻度标记充电上限（{limit}%）。",
    "drive_wear_format": "磨损 {value}",
    "drive_temp_format": "温度 {value}",
    "charge_readback_mismatch": "充电上限回读 {actual}% 与请求 {requested}% 不一致",
    "charge_watch_reapplied": "电池充电设置与配置不一致，已重新应用",
    "sustained_hot_alert": "持续高温（{temps}）—— 请检查散热与风道",
    "tray_menu_profiles": "配置方案",
    "tray_menu_charge_limit": "充电上限",
    "power_source_off": "关闭",
    "power_source_ac_label": "接电源时使用",
    "power_source_battery_label": "用电池时使用",

    # 状态卡片页脚
    "stat_gpu_util_format": "占用 {util}%",

    # 错误和对话框
    "wmi_init_error_title": "WMI 错误",
    "wmi_init_error_msg": "WMI 初始化失败。\n请确保已安装技嘉驱动程序。\n\n错误: {error}",
    "wmi_error": "WMI 错误",
    "temp_error": "错误",
    "rpm_error": "错误",
    "rename_profile_title": "管理配置文件",
    "rename_profile_label": "为 '{old_name}' 输入新名称:",
    "delete_profile_title": "删除配置文件",
    "delete_profile_confirm_msg": "您确定要永久删除配置文件 '{name}' 吗？",
    "add_profile_title": "添加新配置文件",
    "add_profile_label": "为新配置文件输入名称:",
    "add_profile_error_title": "无效名称",
    "add_profile_empty_name_error": "配置文件名称不能为空。",
    "add_profile_duplicate_name_error": "名为 '{name}' 的配置文件已存在。",
    "elevation_error_title": "提权失败",
    "elevation_error_msg": "无法提升权限。请以管理员身份运行。",
    "task_scheduler_error_msg": "任务计划程序失败。\n命令: {command}\n\n错误: {error}",
    "start_on_boot_error_title": "开机启动设置失败",
    "start_on_boot_error_msg": "无法更改计划任务：\n{error}",
    "unhandled_exception_title": "未处理的异常",
    "single_instance_error_title": "应用程序已在运行",
    "single_instance_error_msg": "{app_name} 的另一个实例已在运行。\n正在激活现有窗口。",
    "cli_action_done_title": "命令已应用",
    "cli_action_failed_title": "命令失败",
    "cli_profile_not_found": "未找到配置文件 '{profile}'。请先创建它。",
    "cli_profile_applied": "已激活配置文件 '{profile}'。",
    "cli_policy_applied": "已应用充电策略 '{policy}'。",
    "cli_profile_and_policy_applied": "已激活 '{profile}' 并应用充电策略 '{policy}'。",
    "cli_no_action": "未提供可执行的命令动作。",

    # 托盘菜单
    "tray_menu_show_hide": "显示 / 隐藏",
    "tray_menu_settings": "设置…",
    "tray_menu_quit": "退出",
    "tray_still_running_title": "仍在运行",
    "tray_still_running_msg": "已最小化到托盘——风扇控制仍在运行。点击托盘图标可重新打开窗口。",

    # 语言显示名称
    "lang_display_name_en": "English",
    "lang_display_name_zh": "中文",

    # UX pass additions
    "curve_min_points_reached": "曲线至少需要 {n} 个点",
    "ff_disabled_not_auto": "仅在自动模式下可用",
    "split_disabled_not_auto": "仅在自动模式下生效",
    "fan_mode_apply_failed": "风扇模式 '{mode}' 被拒绝；已保持原模式",
    "refresh_ms": "{ms} ms",
    "refresh_speed_format": "{name}（{ms} ms）",
    "refresh_speed_fast": "快速",
    "refresh_speed_normal": "标准",
    "refresh_speed_relaxed": "舒缓",
    "refresh_speed_saver": "省电",
    "tray_charge_percent": "{n}%",

    # 设置界面
    "settings_title": "设置",
    "settings_apply_hint": "更改会立即保存。",
    "settings_tooltip": "语言、主题、开机启动、通知、界面刷新与电源配置方案。",
    "settings_section_appearance": "外观",
    "settings_section_behavior": "行为",
    "settings_section_profiles": "电源配置方案",
    "settings_section_battery": "电池",
    "usb_charge_sleep_label": "睡眠时保持 USB 端口供电",
    "usb_charge_sleep_tooltip": "EC 可在睡眠（S3）期间继续为 USB 设备供电，但会消耗电池。",
    "usb_charge_hibernate_label": "休眠时保持 USB 端口供电",
    "usb_charge_hibernate_tooltip": "与睡眠设置相同，作用于休眠（S4）。较新的型号会报告不支持。",
    "usb_charge_unsupported": "此型号未提供 USB 充电设置。",
    "usb_charge_apply_failed": "无法更改 USB 供电设置。",
    "gpu_boost_checkbox_label": "在此配置文件中允许 GPU 动态加速",
    "gpu_boost_checkbox_tooltip": "关闭会写入 EC 的加速关闭模式；开启会恢复 Gigahelm 启动时记录的固件模式。退出时自动恢复。",
    "gpu_boost_unsupported": "此型号未提供 GPU 加速模式。",
    "gpu_boost_apply_failed": "无法更改 GPU 加速模式。",
    "language_label": "语言",
    "theme_label": "主题",
    "display_refresh_label": "界面刷新",
    "display_refresh_tooltip": "仪表盘重绘传感器数值的频率。",
    "power_source_hint": "电源变化时自动切换当前配置方案。",
    "close_button": "关闭",

    # 风扇卡片高级选项（按配置文件保存）
    "advanced_options_label": "高级（按配置文件）",
    "advanced_hint_auto_only": "仅在自动模式下可用。",
    "advanced_hint_split_only": "需要开启 CPU / GPU 独立风扇控制。",

    # 曲线图交互
    "canvas_hint": "拖动点 · 双击添加 · 右键操作",
    "canvas_delete_point": "删除该点",

    # 磁盘健康卡片 (core/ssd_health.py)
    "stat_ssd_caption": "硬盘",
    "ssd_health_tooltip": "来自 Windows 的磁盘健康状态（HealthStatus）；Gigahelm 以管理员权限运行时另显示 NVMe 磨损与温度。该检测基于阈值而非趋势：控制器或固件突然失效不会有 SMART 预警，备份仍是根本保障。",
}

# ==============================================================================
# 核心翻译逻辑
# ==============================================================================

_translations: Dict[str, Dict[str, str]] = {
    "en": DEFAULT_ENGLISH_TRANSLATIONS,
    "zh": DEFAULT_CHINESE_TRANSLATIONS,
}
_current_language: str = DEFAULT_LANGUAGE


def set_language(lang_code: str):
    global _current_language
    if lang_code in _translations:
        _current_language = lang_code
    else:
        _current_language = DEFAULT_LANGUAGE


def tr(key: str, **kwargs) -> str:
    # 首先尝试获取当前语言的翻译
    lang_dict = _translations.get(_current_language, {})
    translation = lang_dict.get(key)

    # 如果当前语言没有，则回退到硬编码的英文
    if translation is None:
        translation = DEFAULT_ENGLISH_TRANSLATIONS.get(key, key)

    try:
        return translation.format(**kwargs)
    except (KeyError, ValueError):
        return translation


def get_available_languages() -> Dict[str, str]:
    available = {}
    for code in sorted(_translations.keys()):
        display_name_key = f"lang_display_name_{code}"
        display_name = _translations[code].get(display_name_key, KNOWN_LANGUAGES.get(code, code.upper()))
        available[code] = display_name
    return available


def get_current_language() -> str:
    return _current_language
