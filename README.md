# Gigahelm

Fan and battery control for Gigabyte/Aorus laptops — actively maintained, and a
drop-in replacement for the retired Gigabyte Control Center panels.

> Gigahelm 是一个面向技嘉笔记本的风扇与电池控制工具，持续维护中，可替代已废弃的技嘉控制中心面板。

### Highlights & Features
- **Lightweight & Efficient:** A minimal footprint application with extremely low CPU usage. In BIOS mode it is near-idle when hidden; Auto and Custom keep a 1.5 s safety poll running so the fans cannot be left unattended.
- **Advanced Fan Control:** Go beyond stock settings. Create multiple profiles with custom, smooth fan curves for both CPU and GPU, or set a fixed fan speed for specific tasks. The two fans share the higher of the CPU/GPU targets.
- **Intelligent Curve Editing:** The interactive curve canvas features **smart cascading adjustments**. Drag any point freely, and the rest of the curve will intelligently adjust to maintain a logical, monotonic profile, providing a seamless editing experience.
- **GPU Power Feed-Forward:** when `pynvml` is available, the dGPU's real power draw lifts the GPU fan curve input (30 W idle floor, 10 °C cap) so fans pre-spin during load ramps while heat is still travelling to the heatsink. The power reading is EMA-smoothed and, after an idle-skip resume, the offset eases in under a 3 °C cap for a few cycles so the fans never step off the floor duty in one write. No NVML / sleeping dGPU / transient read error → the EC temperature heuristic drives alone. Per-profile toggle `gpu_power_feedforward` (default on).
- **Thermal Guardrails:** Even a deliberately quiet curve cannot drop below 40% at 80 °C, 60% at 85 °C, or 80% at 90 °C. RPM is watched for stalls and reported in the status bar.
- **Battery Health Protection:** Extend your battery's lifespan by setting a custom charge limit (e.g., 80%). Ideal for users who are frequently plugged in. Health is computed from Windows full-charge / design capacity; the EC health value is a status code, not a percentage, and is never rendered as one.
- **Charge Watch & Power-Source Automation:** a 60 s watch re-reads the EC's applied charge policy/limit and reapplies the profile's values when firmware drifts (sleep, EC reset, battery pull) — a dropped limit can no longer silently charge to 100 %. On AC attach/detach the app can switch to a bound profile automatically (Settings → "Power-source profiles" → "On AC use:" / "On battery use:"), and every resume re-verifies the charge state.
- **Tray Quick Actions & Thermal Alert:** the tray menu carries a Profiles submenu (switch with one click, checkmark on the active one) and a Charge limit submenu (BIOS / 60–100 %) using the same validate-notify path as the CLI. A sustained ≥95 °C excursion (12 s) raises a balloon once and re-arms after cooling below 90 °C.
- **dGPU Sleep Guard:** the NVML power poll (feed-forward) never keeps the dedicated GPU out of D3cold. Measured on the reference machine: any NVML client activity pins an idle RTX 3080 at P0 (~31–34 W); with the app stopped the EC reports it powered down within 100 s. Three gates enforce this — no NVML calls while the EC reports the dGPU asleep, none while the active profile has feed-forward off, and an idle skip (stop polling once power sits at/below 40 W; resume on real load ≥65 °C die temp or a sleep/wake cycle). Profiles with feed-forward disabled therefore let the GPU sleep at idle by default. While the EC reports the dGPU asleep, the GPU temperature getters are re-probed every 3rd sweep (EC register reads never touch NVML), so a real wake is reflected within seconds instead of the previous ~12–20 s blind window.
- **Curve Editor Undo/Redo:** ↶/↷ buttons on the curves card plus Ctrl+Z / Ctrl+Shift+Z. Every committed edit (drag, add, delete, reset) is undoable across interleaved CPU/GPU edits; history clears on profile switches.
- **Robust & Safe:** A crash latches an 80 % emergency fan speed in-process and appends to `crash.log`; a scheduled watchdog reverts to BIOS if the app is killed or stops updating its heartbeat. Graceful exit hands the fans back to BIOS.
- **Clean & Modern UI:** A responsive, intuitive interface that provides all necessary information and controls without unnecessary clutter.

### Special Thanks
[The alfc project by s-h-a-d-o-w](https://github.com/s-h-a-d-o-w/alfc) for its support and assistance.

## Compatibility

| Model | System | 
|--------------|---------------|
| Aorus 15P XD | Windows 10/11 | 

### What is this project for? What problems does it solve?
Gigahelm is a lightweight yet powerful utility designed for Gigabyte laptops, offering granular control over fan behavior and battery charging. It serves as a high-performance alternative to manufacturer software, addressing key user needs:
- **Limited Fan Control:** Default fan curves are often a one-size-fits-all solution. This tool empowers you to create unlimited profiles with distinct fan curves, perfectly tailored for silent work, balanced daily use, or maximum cooling during intense gaming sessions.
- **Battery Longevity:** Constant charging to 100% degrades battery health over time. This application allows you to set a custom charge limit, significantly prolonging your battery's lifespan.
- **Bloatware Replacement:** It provides a streamlined, resource-friendly alternative to bulky pre-installed software, freeing up system resources while offering superior control.
- **Real-time System Monitoring:** The UI offers an at-a-glance view of critical system metrics, including CPU/GPU temperatures, fan RPMs, and detailed battery status.

### How to Use
1.  **Download & Run:** Download the latest release from the Releases page. No installation is required.
2.  **Administrator Privileges:** The application needs administrator rights to communicate with the hardware via WMI. It will automatically request elevation on startup if needed.
3.  **User Interface:**
    *   **Status cards:** A live row showing CPU/GPU temperature, fan duty (CPU channel, with the GPU channel in the detail line) and the battery charge (the applied charge cap is a tick on the level bar and the detail line), each with a level bar.
    *   **Fan control card:**
        *   **BIOS:** Returns all fan control to the system's hardware/BIOS. Curve editing stays available — edits are saved and take over as soon as you switch to Auto.
        *   **Auto:** Automatically adjusts fan speeds based on the active temperature curves.
        *   **Custom:** Locks the fans to a fixed speed percentage set by the slider. The Custom speed row always shows the value saved in the active profile, and explains inline when the slider is inactive.
    *   **Battery care card:**
        *   **BIOS:** Uses the manufacturer's default charging behavior (typically charges to 100%).
        *   **Custom:** Enforces the custom maximum charge threshold set by the slider (e.g., 60-100%).
    *   **Fan curves card:**
        *   **CPU/GPU switch:** Toggle between viewing and editing the fan curve for each component.
        *   **Profile chips:** Manage your settings profiles.
            *   **Left-Click:** Activate a profile.
            *   **Right-Click / ⋯ button:** Open the actions menu — activate, save the current settings into that profile, or rename/delete it. The ⋯ button does the same for the active profile.
        *   **"+" Button:** Create a new profile based on the currently active one.
        *   **Reset:** Resets the currently selected fan curve (CPU or GPU) to its default points.
        *   **Curve Canvas:** The interactive graph for editing fan curves. Drag points to adjust the temperature-to-fan-speed mapping (points keep a 1 °C distance from their neighbours and stay inside the plot edges, so overlapping points can no longer occur). Double-click empty space to add a point; right-click a point to delete it. The hint under the plot spells these gestures out.
        *   **Legend:** In the live readout panel, lower-right of the plot, and only for the glyphs in force: CPU curve (blue) and GPU curve (green) lines each end in their draggable control point, EMA operating point (hollow ring), safety floor (red dashes); mirrored Auto adds the envelope line and Custom replaces the curves with the fixed duty. The hollow ring marks the EMA-smoothed temperature the controller actually acts on; the dotted crosshairs show the raw sensor reading and the "EC min-spin 25%" caption names the band the EC rewrites to its minimum duty.
    *   **Settings (⚙ in the title bar, or the tray menu):** one dialog for language, theme (System / Dark / Light, chosen directly), Start on Boot, action notifications, display refresh (Fast / Normal / Relaxed / Power saver) and the power-source profile bindings.
    *   **Action notifications (Settings):** turns the profile/charge balloon confirmations on or off; fault and thermal alerts always show.
    *   **Display refresh (Settings):** sets how often the dashboard repaints temperatures and fan speeds (250 ms – 2 s).
    *   **GPU power feed-forward:** The checkbox on the fan card (Auto mode) enables the NVML power-based early fan response; stored per profile.
    *   **Language (Settings):** change the application's display language on the fly.
4.  **Tray Icon:** The application minimizes to the system tray to run unobtrusively in the background.
    *   **Left-Click/Double-Click:** Show or hide the main window.
    *   **Right-Click:** Access a context menu to show/hide, open Settings or quit the application.

### Safety model and limits
- **Control loop:** 1.5 s. Curve-driven speed-ups glide at 10 percentage points per tick, and if both channels would fire the 25 % minimum-spin start surge in the same tick the smaller starter is held back one tick — a burst reads as a ramp instead of two fans jumping in lockstep. Speed-downs are capped at 2 percentage points per tick (a 72 % guard-floor burst glides back over ~30 s instead of 12 s, so a short spike no longer reads as a full whoosh cycle). Thermal-guard and sensor-fault floors bypass the glide (headroom is never queued), and a channel's first cycle after a profile/mode switch or resume applies immediately; custom mode always jumps. Control decisions run on EMA-smoothed temperatures (raw values still feed the UI, hot-alert, and fault detection). A 2-point target hysteresis suppresses 1% sensor wobble; a raw target of 0 must persist 3 consecutive ticks before a running fan is released to off, so integer sensor noise at a curve knee cannot cycle the fans between full stop and the minimum-spin duty.
- **EC spin floor:** duty below raw 57 (25 %) stalls the fans, and every 1–24 % request maps onto that same 25 % duty. Curve points between 0 and 25 % are therefore fiction — shipped curves use only 0 or ≥ 25 %, and the UI displays the effective duty (a 15 % request shows as 25 %).
- **Thermal guards:** at 80 °C the minimum duty is 40%, at 85 °C it is 60%, at 90 °C it is 80% — regardless of the curve. Engaged floors release only 3 °C below their engage threshold, so sensor noise at 80/85/90 °C cannot pump the fans; the independent watchdog thread mirrors the same rule.
- **Watchdog:** `Gigahelm BIOS Revert Watchdog` is registered automatically and runs every minute. It reverts to BIOS when no instance is running or the app's `heartbeat.state` is older than 45 s. It skips `bios` and `emergency` states. Legacy `GFBC` watchdog tasks are removed on startup.
- **Crash path:** the 80% emergency setter runs in a separate process, then `last_mode.state` is set to `emergency`. The startup task no longer restarts after a crash, and a manual relaunch keeps the 80% target until a fan mode is selected.
- **Graceful exit:** the app confirms the BIOS handback before writing `last_mode=bios`; if the handback fails, the watchdog retries after the process exits.
- **Known limits:** in split fan control (default, auto mode) each channel follows its own die's curve; the mirrored fallback gives both fans the higher CPU/GPU target. RPM is monitored for alerts but is not a closed loop; the raw duty constants are validated on the Aorus 15P family, not every Gigabyte model.

### Command Line Automation (Profiles and Battery Policy)

You can launch the EXE with command-line flags to quickly apply a profile and/or battery policy from shortcuts (`.lnk`), Start menu entries, or PowerToys Command Palette.

Supported flags:

- `--profile "<name>"`: Activate a specific profile by name.
- `--show-mode <show|notify|silent>`:
  - `show`: apply action and bring window to front.
  - `notify`: apply action in background and show tray notification.
  - `silent`: apply action in background without popups.
- `--charge-policy <bios|custom>`: Set battery charging policy.
- `--charge-threshold <60-100>`: Optional, only valid with `--charge-policy custom`.

Notes:

- If profile does not exist, the app always shows an error notification.
- If `--show-mode` is omitted when using action flags, it defaults to `notify`.
- Existing `--minimized` startup behavior remains supported.

Examples:

- `Gigahelm.exe --profile "Gaming" --show-mode notify`
- `Gigahelm.exe --profile "Quiet" --show-mode silent`
- `Gigahelm.exe --charge-policy bios --show-mode notify`
- `Gigahelm.exe --profile "PluggedIn" --charge-policy custom --charge-threshold 80 --show-mode silent`

Power-user shortcut workflow:

1. Create multiple `.lnk` shortcuts with different arguments.
2. Place them in Start Menu folders.
3. Launch by name from PowerToys Command Palette for fast profile switching.

### GPU idle helper (`--gpu-keeper`)

`Gigahelm.exe --gpu-keeper` is a standalone, GUI-less mode: it holds one idle CUDA context so an Optimus dGPU stays in its low-power P8 state. It runs until the process is ended (no tray icon, no EC access, no GUI), and exits non-zero if the NVIDIA driver refuses the context.

It is a *polite* client: every 10 s it asks NVML which other processes hold a GPU context and drops its own the moment one appears — while a model, a training run or a game is using the card the helper owns 0 MiB and is invisible to the driver — then re-creates the context ~10 s after the last real client exits. Measured with a 9 TFLOPS workload: helper idle at P8 12.7 W / 141 MiB → workload alone at P0 129 W → back to P8 13.3 W after it exits. A context killed by a driver restart (`nvidia-smi -r`), a TDR or a driver install is detected on the next poll and re-created. If NVML is unavailable it degrades to always-hold.

Why it exists: on NVIDIA 621.x, when an Optimus dGPU drives no display and **no** client exists, the card never demotes — it sits at P0 with the memory clock at maximum (~32 W at 0 % utilisation, 0 MiB VRAM) instead of P8 / 210 MHz (~12.5 W). A live but idle client holds P8 indefinitely; the card snaps back to P0 within ~3 s of the last client exiting. NVML and `nvidia-smi` are not clients. Measured on an AORUS 15P YD (i7-11800H, RTX 3080 Laptop, driver 621.40).

Trade-off: the card stays powered (D0) while the helper runs, so D3cold is impossible. That is only acceptable while the platform refuses D3cold anyway — measured on the reference machine, it never reaches P8 or D3 by itself, on AC *or* battery (AC: P0 / 1545 MHz / 7001 MHz, 32.7 W, 130 W limit; DC: P3 / 6001 MHz, ~20 W, 55 W limit), and the helper brings both rails to P8 (≈12.3 W AC, ≈11.8 W DC). Remove the helper once a driver demotes in the zero-client state on its own. Costs ~140 MiB VRAM and no CPU.

Register the logon task with the shipped installer (windowed build, so no console flashes; no elevation prompt because the task itself runs with highest privileges):

```powershell
tools\install_gpu_keeper_task.ps1 -InstallDir C:\Tools\Gigahelm   # elevated, idempotent
```

It registers `GpuKeeper` with `RestartCount 999` / 1-minute interval, `IgnoreNew` instances, unlimited run time, and "start on battery allowed".

**Task Scheduler's restart-on-failure is not sufficient on this platform** — measured 2026-11-30: the keeper was force-killed, the task went `Ready` and stayed there for three minutes with `RestartCount 999`; nothing came back and the dGPU sat at P0 ~32 W. The real watchdog is therefore in the app: `core/gpu_supervisor.py` runs every 60 s from `AppServices`, reads NVML, and when it sees the latch signature (**P0/P3, ≤ 8 MiB VRAM, no compute or graphics client**) it starts the `GpuKeeper` task — once per 120 s at most, and never when the task is disabled or missing. Watching the symptom instead of the process also catches the "keeper alive but it never got a CUDA context" case. Restarts are logged to `control_loop.log` as `GPU keeper restart #n: dGPU latched P0 0 MiB, no client`.

If your machine does reach D3cold on battery, also enable Task Scheduler's *"Stop if the computer switches to battery power"* so the helper stays off on DC.

### GPU battery mode (`--gpu-battery`)

`Gigahelm.exe --gpu-battery` is a second GUI-less mode: it follows the power source and disables the dGPU PCI device while the machine runs on battery, so the card costs **0 W** instead of the 11-17 W it draws in P8 (30-33 W when the P0 latch is active). Plugging back in re-enables the device, then starts the `GpuKeeper` task and waits for `P8` before logging success; the keeper is stopped before the device disappears and only started after it is back, because a keeper started while the device is absent never creates a CUDA context.

Guard: while a second desktop-attached display exists the device stays enabled - its HDMI/mini-DP connectors are wired to the dGPU and cannot report a hot-plug once the device is off the bus. Consequence: plugging a monitor in *while* on battery does nothing. `Gigahelm.exe --gpu-on` forces the enabled state once (device + keeper) and is the escape hatch for that case; unplugging afterwards disables it again on the next power transition.

The power source is debounced over 3 samples (2 s apart) because the EC reports spurious transitions; a flapping source never thrashes the device. Needs elevation (`Disable-PnpDevice` level), which the logon task below provides. Leaves the device enabled when the loop stops.

Suggested logon task with the battery settings that schtasks' CLI cannot set:

```powershell
$action  = New-ScheduledTaskAction -Execute 'C:\Tools\Gigahelm\Gigahelm.exe' -Argument '--gpu-battery'
$trigger = New-ScheduledTaskTrigger -AtLogOn
$set     = New-ScheduledTaskSettingsSet -DisallowStartIfOnBatteries:$false -StopIfGoingOnBatteries:$false -ExecutionTimeLimit 0 -AllowStartIfOnBatteries
Register-ScheduledTask -TaskName 'GpuBattery' -Action $action -Trigger $trigger -Settings $set -RunLevel Highest -Force
```

### Scope of Application
This application is primarily designed for **Gigabyte laptops** that expose fan and battery controls through their WMI interface. While it may work on other brands or models with similar WMI implementations, compatibility is not guaranteed. It is built for **Windows operating systems**.

### Target Audience
-   **Gigabyte Laptop Owners:** Seeking a more powerful, efficient, and reliable alternative to the stock control software.
-   **Power Users & Gamers:** Who demand precise control over their system's thermal performance and acoustics.
-   **Users Concerned with Battery Health:** Who want to proactively manage and extend their laptop's battery lifespan.
-   **Minimalists:** Who prefer clean, focused, and resource-friendly utilities.

---

### Advanced Setup: Using Without Gigabyte Control Center

This section is for advanced users who wish to completely uninstall the official Gigabyte Control Center (GCC) but still use this application. The official software is responsible for registering the necessary WMI provider (`acpimof.dll`) with Windows. Without it, this tool cannot communicate with the hardware. The following steps manually register this provider.

**DISCLAIMER: Modifying the Windows Registry is risky and can cause system instability if done incorrectly. It is highly recommended to back up your registry before proceeding.**

1.  **Obtain WMI Provider:** Find the Gigabyte Control Center installer package and extract its contents. Locate the `acpimof.dll` file within the extracted files.
2.  **Place the DLL:** Copy the `acpimof.dll` file to the `C:\Windows\SysWOW64` directory.
3.  **Open Registry Editor:** Press `Win + R`, type `regedit`, and press Enter.
4.  **Navigate to the Key:** In the Registry Editor, navigate to the following path:
    `Computer\HKEY_LOCAL_MACHINE\SYSTEM\CurrentControlSet\Services\WmiAcpi`
5.  **Create String Value:** In the right-hand pane, right-click on an empty space, select `New` -> `String Value`.
6.  **Name the Value:** Name the new value exactly `MofImagePath`.
7.  **Set the Value Data:** Double-click `MofImagePath` and set its value data to the full path of the DLL: `C:\Windows\SysWOW64\acpimof.dll`.
8.  **Reboot:** Restart your computer for the changes to take effect.
9.  **Verify:** After rebooting, run Gigahelm. If it starts without any WMI initialization errors, the configuration was successful.

---

# Gigahelm

### 亮点与特性
- **轻量高效:** 一个占用极小的应用程序，拥有极低的CPU使用率。BIOS 模式下最小化后接近空闲；自动与自定义模式会保留 1.5 秒的安全轮询，避免风扇无人监管。
- **高级风扇控制:** 超越原生设置。为CPU和GPU创建多个配置文件和自定义的平滑风扇曲线，或为特定任务设置固定的风扇转速。两个风扇共用 CPU/GPU 目标中的较高值。
- **智能曲线编辑:** 交互式曲线画布拥有 **“智能联动调整”** 特性。您可以自由拖动任何一个点，曲线上的其他点会自动智能调整，以始终维持逻辑正确的单调曲线，提供无与伦比的流畅编辑体验。
- **温度安全下限:** 即使曲线设置得很安静，80°C 时也不会低于 40%，85°C 时不低于 60%，90°C 时不低于 80%。程序还会监测风扇转速并在状态栏报告停转。
- **电池健康保护:** 通过设置自定义充电上限（例如，80%）来延长电池的生命周期，尤其适用于经常连接电源使用的用户。健康度由 Windows 满电容量/设计容量计算；EC 的健康值是状态码而非百分比，不会被显示成百分比。
- **健壮与安全:** 崩溃时会在**独立进程**中设置 80% 紧急转速；计划任务看门狗会在程序被强杀或心跳停止时把风扇交还 BIOS。正常退出也会交还 BIOS。
- **简洁的现代界面:** 界面响应迅速、直观，提供所有必要的信息和控制选项，没有任何多余的元素。

### 特别感谢
[s-h-a-d-o-w 的 alfc 项目](https://github.com/s-h-a-d-o-w/alfc) 提供的支持与帮助。  

## 兼容性

| 型号 | 系统 | 
|--------------|---------------|
| Aorus 15P XD | Windows 10/11 | 

### 这个项目有什么用？解决什么问题？
Gigahelm 是一个为技嘉笔记本设计的轻量而强大的工具，提供对风扇行为和电池充电的精细化控制。它是一个高性能的官方软件替代品，旨在解决用户的核心痛点：
- **风扇控制受限:** 默认的风扇策略往往是“一刀切”的方案。本工具让您能创建不限数量的配置文件，每个文件都可以有独特的风扇曲线，完美适应静音办公、均衡日用或高强度游戏下的最大散热需求。
- **延长电池寿命:** 长期将电池充电到100%会随时间推移损害电池健康。本应用允许您设定一个自定义的充电上限，从而显著延长电池的生命周期。
- **替代臃肿软件:** 它提供了一个精简、资源友好的替代方案，取代了臃肿的预装软件，在提供更强控制力的同时，释放宝贵的系统资源。
- **实时系统监控:** UI界面让您能一目了然地看到关键系统指标，包括CPU/GPU温度、风扇RPM转速以及详细的电池策略状态。

### 如何使用
1.  **下载与运行:** 从 Releases 页面 下载最新版本的程序。无需安装，直接运行。
2.  **管理员权限:** 本程序需要管理员权限才能通过WMI与硬件通信。如果需要，它会在启动时自动请求提权。
3.  **用户界面:**
    *   **状态卡片:** 顶部一排实时显示CPU/GPU温度、风扇输出与电池充电上限，每张卡片带有进度条和详情行（风扇转速、曲线目标、电池健康）。
    *   **风扇控制卡片:**
        *   **BIOS:** 将所有风扇控制权交还给系统硬件/BIOS。
        *   **自动:** 根据当前激活的温度曲线自动调节风扇转速。
        *   **自定义:** 将风扇锁定在滑块设定的固定转速百分比。
    *   **电池养护卡片:**
        *   **BIOS:** 使用制造商默认的充电行为（通常会充到100%）。
        *   **自定义:** 强制执行由滑块设定的自定义充电上限（例如 60-100%）。
    *   **风扇曲线卡片:**
        *   **CPU/GPU 切换:** 切换查看和编辑对应组件的风扇曲线。
        *   **配置文件标签:** 管理您的配置方案。
            *   **左键单击:** 激活一个配置文件。
            *   **右键单击:** 打开操作菜单 —— 启用、把当前设置保存到该配置，或重命名/删除它。
        *   **“+” 按钮:** 基于当前配置创建一个新的配置文件。
        *   **重置:** 将当前选中的曲线（CPU或GPU）恢复为默认设定。
        *   **曲线画布:** 用于编辑风扇曲线的交互式图表。拖动控制点即可调整温度与转速的对应关系，曲线会自动联动以保持逻辑正确；在空白处双击添加点，右键单击控制点删除。
    *   **主题切换:** 语言选择器旁的按钮按 跟随系统 → 深色 → 浅色 循环，选择会被记住。
    *   **开机启动:** 页脚的复选框通过“任务计划程序”实现开机自启。
    *   **语言选择器:** 在标题栏可以随时切换程序的显示语言。
4.  **托盘图标:** 程序会最小化到系统托盘，在后台安静运行。
    *   **左键单击/双击:** 显示或隐藏主窗口。
    *   **右键单击:** 访问上下文菜单，以显示/隐藏窗口或退出程序。

### 安全模型与限制
- **控制周期:** 1.5 秒。升速立即生效；降速每个周期最多 5 个百分点。2 个百分点的目标迟滞用于抑制 1% 的传感器抖动，但不会让风扇永久停在曲线之上。
- **温度下限:** 80°C 时最低 40%，85°C 时最低 60%，90°C 时最低 80%，与曲线设置无关。
- **看门狗:** 自动注册 `Gigahelm BIOS Revert Watchdog`，每分钟运行一次。没有实例运行，或 `heartbeat.state` 超过 45 秒未更新时，把风扇交还 BIOS；`bios` 与 `emergency` 状态会跳过。启动时会删除旧的 `GFBC` 看门狗任务。
- **崩溃路径:** 80% 紧急设置器在独立进程中运行，成功后把 `last_mode.state` 写为 `emergency`。启动任务不再在崩溃后自动重启；手动重新启动后也会保持 80% 转速，直到用户选择风扇模式。
- **正常退出:** 确认 BIOS 移交成功后才写入 `last_mode=bios`；如果移交失败，进程退出后由看门狗重试。
- **已知限制:** 两个风扇使用同一个占空比（取 CPU/GPU 较高目标）；转速只用于告警，不构成闭环；原始占空比常量在 Aorus 15P 系列上验证，不保证所有技嘉型号。

### 适用范围
此应用程序主要为支持通过WMI接口进行风扇和电池控制的**技嘉笔记本电脑**设计。尽管它可能也适用于具有相似WMI实现的其他品牌或型号，但这并非官方支持或保证。本程序仅在**Windows操作系统**上运行。

### 适用人群
-   **技嘉笔记本用户:** 正在寻找比官方控制软件更强大、高效、可靠的替代方案的用户。
-   **高级用户和游戏玩家:** 渴望对系统的散热性能和噪音水平进行精确控制的用户。
-   **关注电池健康的用户:** 希望主动管理并延长其笔记本电池寿命的用户。
-   **极简主义者:** 偏爱功能专注、资源友好型工具的用户。

---

### 高级设置：在无官方软件环境下使用

本节适用于希望**完全卸载**技嘉官方控制中心（GCC）但仍要使用本程序的高级用户。官方软件负责向Windows系统注册必要的WMI硬件接口库（`acpimof.dll`）。如果缺少这一步，本工具将无法与硬件通信。以下步骤将手动完成此注册过程。

**免责声明：修改Windows注册表存在风险，操作不当可能导致系统不稳定。强烈建议在继续操作前备份您的注册表。**

1.  **获取WMI接口库：** 找到技嘉控制中心的安装包并解压其内容。在解压出的文件中找到 `acpimof.dll`。
2.  **放置DLL文件：** 将 `acpimof.dll` 文件复制到 `C:\Windows\SysWOW64` 目录下。
3.  **打开注册表编辑器：** 按下 `Win + R` 键，输入 `regedit`，然后按回车。
4.  **导航到指定路径：** 在注册表编辑器中，定位到以下路径：
    `计算机\HKEY_LOCAL_MACHINE\SYSTEM\CurrentControlSet\Services\WmiAcpi`
5.  **创建字符串值：** 在右侧窗格的空白处单击右键，选择 `新建` -> `字符串值`。
6.  **命名键值：** 将新创建的值精确命名为 `MofImagePath`。
7.  **设置键值数据：** 双击 `MofImagePath`，并将其“数值数据”设置为DLL文件的完整路径：`C:\Windows\SysWOW64\acpimof.dll`。
8.  **重启电脑：** 重启计算机以使更改生效。
9.  **验证：** 重启后，运行 Gigahelm。如果程序启动时没有出现任何WMI初始化错误，则代表配置成功。
