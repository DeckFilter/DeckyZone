import asyncio
import ctypes
import ctypes.util
import errno
import json
import os
import select
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import decky
import controller_targets
import controller_mappings
from controller_mapping_runtime import MappingRuntime
import firmware_info
from cpu_boost import CpuBoost
from fan_control import FanControl
import gamescope_display_profiles as gamescope_display_profiles_module
import inputplumber_device_profile
import inputplumber_update
import inputplumber_target_sync
import native_performance
from native_performance_events import EVENT as NATIVE_PERFORMANCE_STATUS_EVENT, NativePerformanceEvents
import os_release
import plugin_lifecycle
import plugin_update
import plugin_settings
import remaining_battery_time
import runtime_profile_utils
import support_report
import system_memory
import trackpad_modes
import vram_control

gamescope_display_profiles = gamescope_display_profiles_module


SUPPORTED_BOARDS = {"G0A1W", "G1A1W"}
INPUTPLUMBER_DBUS_PATH = "/org/shadowblip/InputPlumber/CompositeDevice0"
DMI_SYS_VENDOR_PATH = "/sys/devices/virtual/dmi/id/sys_vendor"
DMI_PRODUCT_NAME_PATH = "/sys/devices/virtual/dmi/id/product_name"
DMI_BOARD_NAME_PATH = "/sys/devices/virtual/dmi/id/board_name"
DMI_BOARD_VENDOR_PATH = "/sys/devices/virtual/dmi/id/board_vendor"
OS_RELEASE_CANDIDATE_PATHS = ("/etc/os-release", "/usr/lib/os-release")
ZOTAC_ZONE_HID_MODULE_PATH = "/sys/module/zotac_zone_hid"
ZOTAC_HID_CONFIG_SEARCH_ROOT = "/sys/class/hidraw/hidraw*/device"
ZOTAC_HID_CONFIG_MATCH_MARKER = "save_config"
ZOTAC_CONTROLLER_VENDOR_IDS = {"1ee9", "1e19"}
ZOTAC_CONTROLLER_PRODUCT_ID = "1590"
ZOTAC_CONTROLLER_INTERFACE_NUM = "03"
ZOTAC_RAW_REPORT_SIZE = 64
ZOTAC_RAW_HEADER_TAG = 0xE1
ZOTAC_RAW_PAYLOAD_SIZE = 0x3C
ZOTAC_RAW_CMD_SET_BUTTON_MAPPING = 0xA1
ZOTAC_RAW_CMD_GET_BUTTON_MAPPING = 0xA2
ZOTAC_RAW_CMD_SET_PROFILE = 0xB1
ZOTAC_RAW_CMD_GET_PROFILE = 0xB2
ZOTAC_CONTROLLER_MODE_GAMEPAD = "gamepad"
ZOTAC_CONTROLLER_MODE_DESKTOP = "desktop"
ZOTAC_CONTROLLER_MODE_TO_PROFILE = {
    ZOTAC_CONTROLLER_MODE_GAMEPAD: 0,
    ZOTAC_CONTROLLER_MODE_DESKTOP: 1,
}
ZOTAC_PROFILE_TO_CONTROLLER_MODE = {
    0: ZOTAC_CONTROLLER_MODE_GAMEPAD,
    1: ZOTAC_CONTROLLER_MODE_DESKTOP,
}
ZOTAC_RAW_REPLY_TIMEOUT_SECONDS = 1.0
DBUS_READY_MESSAGE = "Waiting to apply startup mode."
UNSUPPORTED_MESSAGE = "Unsupported device: startup mode only applies on Zotac Zone."
DISABLED_MESSAGE = "Controller runtime is inactive."
GAMEPAD_MODE_REQUIRED_MESSAGE = "Gamepad mode is required for controller features."
CONTROLLER_RUNTIME_RECOVERED_MESSAGE = "Controller runtime recovered."
RECOVERABLE_CONTROLLER_STATUS_FAILURE_DETAILS = (
    "InputPlumber target devices did not settle",
    "InputPlumber target gamepad device did not appear",
    "Startup runtime did not reach keyboard/profile-ready state.",
    "Home button runtime profile did not activate.",
)
READY_TIMEOUT_SECONDS = 5.0
READY_POLL_INTERVAL_SECONDS = 0.5
STARTUP_APPLY_ATTEMPTS = 3
STARTUP_APPLY_BACKOFF_SECONDS = 2.0
STARTUP_RUNTIME_READY_TIMEOUT_SECONDS = 4.0
STARTUP_RUNTIME_READY_POLL_INTERVAL_SECONDS = 0.25
CONTROLLER_MODE_MONITOR_INTERVAL_SECONDS = 2.0
DEFAULT_APP_ID = "0"
STARTUP_MODE = "deck-uhid"
STARTUP_MODE_APPLIED_MESSAGE = f"Startup mode re-applied: {STARTUP_MODE}."
MISSING_GLYPH_FIX_TARGET = "xbox-elite"
PER_GAME_REMAP_NONE = "none"
PER_GAME_REMAP_SOURCE_BUTTON_M1 = "LeftPaddle1"
PER_GAME_REMAP_SOURCE_BUTTON_M2 = "RightPaddle1"
PER_GAME_REMAP_TARGET_TO_INPUTPLUMBER_BUTTON = {
    "a": "South",
    "b": "East",
    "x": "West",
    "y": "North",
    "select": "Select",
    "start": "Start",
    "lb": "LeftBumper",
    "rb": "RightBumper",
    "lt": "LeftTrigger",
    "rt": "RightTrigger",
    "ls": "LeftStick",
    "rs": "RightStick",
    "dpad_up": "DPadUp",
    "dpad_down": "DPadDown",
    "dpad_left": "DPadLeft",
    "dpad_right": "DPadRight",
}
RUNTIME_PROFILE_HOME_BUTTON_MAPPING_NAME = "DeckyZone Home Button"
RUNTIME_PROFILE_M1_MAPPING_NAME = "DeckyZone M1 Remap"
RUNTIME_PROFILE_M2_MAPPING_NAME = "DeckyZone M2 Remap"
DEFAULT_INPUTPLUMBER_PROFILE_PATH = "/usr/share/inputplumber/profiles/default.yaml"
SYSTEM_ZOTAC_INPUTPLUMBER_DEVICE_PROFILE_PATH = Path(
    "/usr/share/inputplumber/devices/50-zotac-zone.yaml"
)
RUNTIME_INPUTPLUMBER_PROFILE_FILENAME = "inputplumber-runtime-profile.yaml"
HOME_BUTTON_OVERRIDE_PROFILE_FILENAME = "inputplumber-home-button-profile.yaml"
MANAGED_INPUTPLUMBER_CAPABILITY_MAPS_DIR = Path("/etc/inputplumber/capability_maps.d")
MANAGED_INPUTPLUMBER_DEVICES_DIR = Path("/etc/inputplumber/devices.d")
MANAGED_DIRECTIONAL_TRACKPAD_CAPABILITY_MAP_FILENAME = (
    "50-deckyzone-zone-trackpad-directional.yaml"
)
MANAGED_DIRECTIONAL_TRACKPAD_DEVICE_OVERRIDE_FILENAME = "50-zotac-zone.yaml"
MANAGED_GYRO_MOUNT_MATRIX_DEVICE_PROFILE_FILENAME = "50-zotac-zone.yaml"
DIRECTIONAL_TRACKPAD_BACKUP_FILENAME = "directional-trackpad-backup.json"
GYRO_MOUNT_MATRIX_EXTERNAL_OVERRIDE_MESSAGE = "Custom InputPlumber override present."
GYRO_MOUNT_MATRIX_UNAVAILABLE_MESSAGE = "Zotac InputPlumber profile is unavailable."
GYRO_MOUNT_MATRIX_LEGACY_ONLY_MESSAGE = "Requires InputPlumber older than 0.77."
ZOTAC_MOUSE_DEVICE_NAME = "ZOTAC Gaming Zone Mouse"
ZOTAC_KEYBOARD_DEVICE_NAME = "ZOTAC Gaming Zone Keyboard"
ZOTAC_DIALS_DEVICE_NAME = "ZOTAC Gaming Zone Dials"
DEFAULT_RUMBLE_REAPPLY_INTERVAL_SECONDS = 2
DEFAULT_BRIGHTNESS_DIAL_RETRY_INTERVAL_SECONDS = 1
DEFAULT_BRIGHTNESS_DIAL_POLL_INTERVAL_SECONDS = 0.1
DEFAULT_HOME_BUTTON_RETRY_INTERVAL_SECONDS = 1
DEFAULT_HOME_BUTTON_POLL_INTERVAL_SECONDS = 0.1
REMAINING_BATTERY_TIME_OWNERSHIP_DIRECTORY = Path("/run/deckyzone")
REMAINING_BATTERY_TIME_OWNERSHIP_FILENAME = (
    "remaining-battery-time-ownership.json"
)
REMAINING_BATTERY_TIME_AUTO_DISABLED_EVENT = (
    "remaining_battery_time_fix_disabled"
)
VPOWER_SERVICE_NAME = "vpower.service"
RUMBLE_PREVIEW_DURATION_MS = 180
INPUTPLUMBER_KEYBOARD_DEVICE_NAME = "InputPlumber Keyboard"
EV_KEY = 0x01
EV_REL = 0x02
EV_FF = 0x15
FF_RUMBLE = 0x50
FF_GAIN = 0x60
REL_HWHEEL = 0x06
REL_WHEEL = 0x08
KEY_BRIGHTNESSDOWN = 224
KEY_BRIGHTNESSUP = 225
KEY_ZOTAC_SHORT_PRESS = 186
KEY_MORE_BUTTON = 187
KEY_HOME_SHORT_PRESS = 188
KEY_HOME_LONG_PRESS = 189


def _log_cleanup_step(logger, step):
    elapsed = step.get("elapsedSeconds")
    elapsed_text = ""
    if isinstance(elapsed, (int, float)):
        elapsed_text = f" elapsed={elapsed:.3f}s"

    message = step.get("message") or ""
    message_text = f" message={message}" if message else ""
    status = "ok=True" if step.get("ok") else "ok=False"
    changed = step.get("changed")
    log_message = (
        f"DeckyZone cleanup step {step.get('name')} finished: "
        f"{status} changed={changed}{elapsed_text}{message_text}"
    )

    if step.get("ok"):
        logger.info(log_message)
    else:
        logger.warning(log_message)


class _TimeVal(ctypes.Structure):
    _fields_ = [("tv_sec", ctypes.c_long), ("tv_usec", ctypes.c_long)]


class _InputEvent(ctypes.Structure):
    _fields_ = [
        ("time", _TimeVal),
        ("type", ctypes.c_ushort),
        ("code", ctypes.c_ushort),
        ("value", ctypes.c_int),
    ]


class _FFTrigger(ctypes.Structure):
    _fields_ = [("button", ctypes.c_ushort), ("interval", ctypes.c_ushort)]


class _FFReplay(ctypes.Structure):
    _fields_ = [("length", ctypes.c_ushort), ("delay", ctypes.c_ushort)]


class _FFRumbleEffect(ctypes.Structure):
    _fields_ = [
        ("strong_magnitude", ctypes.c_ushort),
        ("weak_magnitude", ctypes.c_ushort),
    ]


class _FFEffectUnion(ctypes.Union):
    _fields_ = [("rumble", _FFRumbleEffect)]


class _FFEffect(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_ushort),
        ("id", ctypes.c_short),
        ("direction", ctypes.c_ushort),
        ("trigger", _FFTrigger),
        ("replay", _FFReplay),
        ("u", _FFEffectUnion),
    ]


def _ioc(direction, ioctl_type, number, size):
    return (
        (direction << 30)
        | (ioctl_type << 8)
        | number
        | (size << 16)
    )


def _iow(ioctl_type, number, data_type):
    return _ioc(1, ioctl_type, number, ctypes.sizeof(data_type))


EVIOCSFF = _iow(ord("E"), 0x80, _FFEffect)
EVIOCRMFF = _iow(ord("E"), 0x81, ctypes.c_int)
EVIOCGRAB = _iow(ord("E"), 0x90, ctypes.c_int)


class DeckyZoneService:
    def __init__(
        self,
        command_runner=subprocess.run,
        sleep=asyncio.sleep,
        logger=decky.logger,
        read_text=None,
        settings_store=plugin_settings,
        gamescope_display_profiles=None,
        remaining_battery_time_bridge=None,
    ):
        self.command_runner = command_runner
        self.sleep = sleep
        self.logger = logger
        self.read_text = read_text or self._read_text
        self.settings_store = settings_store
        self._plugin_update_lock = asyncio.Lock()
        self.gamescope_display_profiles = (
            gamescope_display_profiles
            or gamescope_display_profiles_module.GamescopeDisplayProfiles(
                user_home=decky.DECKY_USER_HOME,
                plugin_dir=decky.DECKY_PLUGIN_DIR,
            )
        )
        self.remaining_battery_time_bridge = (
            remaining_battery_time_bridge
            or remaining_battery_time.RemainingBatteryTimeBridge(
                command_runner=command_runner,
                ownership_path=(
                    REMAINING_BATTERY_TIME_OWNERSHIP_DIRECTORY
                    / REMAINING_BATTERY_TIME_OWNERSHIP_FILENAME
                ),
                command_env=self.get_env(),
            )
        )
        self._remaining_battery_time_transition_lock = asyncio.Lock()
        self._remaining_battery_time_accepting_changes = True
        self.remaining_battery_time_controller = (
            remaining_battery_time.RemainingBatteryTimeController(
                bridge=self.remaining_battery_time_bridge,
                ensure_vpower_running=self._ensure_vpower_service_running,
                on_native_support=(
                    self._disable_remaining_battery_time_fix_for_native_support
                ),
                native_support_available=(
                    remaining_battery_time.vpower_has_native_battery_estimates
                ),
                sleep=sleep,
                logger=logger,
            )
        )
        self._status = {"state": "idle", "message": DBUS_READY_MESSAGE}
        self._privilege_context_logged = False
        self._inputplumber_available = False
        self._startup_applied_this_session = False
        self._startup_target_active = False
        self._temporary_target_mode = None
        self._active_per_game_app_id = DEFAULT_APP_ID
        self._zotac_mouse_device_fd = None
        self._zotac_mouse_device_path = None
        self._trackpad_latch_process = None
        self._trackpad_latch_suppress_wheel = False
        self._trackpad_latch_retry_after = 0
        self._brightness_dial_device_path = None
        self._brightness_dial_task = None
        self._brightness_dial_running = False
        self._home_button_device_path = None
        self._home_button_task = None
        self._home_button_running = False
        self._home_button_override_active = False
        self._home_button_original_profile_path = None
        self._home_button_original_profile_yaml = None
        self._runtime_input_profile_active = False
        self._runtime_input_profile_original_profile_path = None
        self._runtime_input_profile_original_profile_yaml = None
        self._rumble_available = False
        self._rumble_device_path = None
        self._rumble_task = None
        self._rumble_running = False
        self._rumble_gain_lock = asyncio.Lock()
        self._rumble_gain_by_path = {}
        self._controller_mode_monitor_task = None
        self._controller_mode_monitor_running = False
        self._directional_trackpad_backup = None
        self._mapping_runtime = MappingRuntime(decky.DECKY_PLUGIN_RUNTIME_DIR, self.logger, lambda direction: decky.emit("controller_mapping_brightness", direction))
        self._mapping_sync_lock = asyncio.Lock()
        self._mapping_save_lock = asyncio.Lock()
        self.inputplumber_updater = inputplumber_update.InputPlumberUpdater(
            command_runner=command_runner,
            read_text=self.read_text,
            command_env=self.get_env(),
        )
        self._zotac_raw_command_seq = 0
        self._libc = ctypes.CDLL(ctypes.util.find_library("c") or None, use_errno=True)

    def get_status(self):
        self._clear_recovered_controller_status()
        return dict(self._status)

    def _is_recoverable_controller_status_failure(self):
        if self._status.get("state") != "failed":
            return False

        message = str(self._status.get("message") or "")
        if message.startswith("InputPlumber D-Bus was not ready within "):
            return True

        prefix = "Failed to apply startup mode: "
        if not message.startswith(prefix):
            return False

        detail = message[len(prefix) :]
        return any(
            detail.startswith(recoverable_detail)
            for recoverable_detail in RECOVERABLE_CONTROLLER_STATUS_FAILURE_DETAILS
        )

    def _is_active_button_prompt_fix_enabled(self):
        app_id = str(self._active_per_game_app_id or DEFAULT_APP_ID)
        return bool(
            app_id != DEFAULT_APP_ID
            and self.settings_store.get_per_game_settings_enabled(app_id)
            and self.settings_store.get_button_prompt_fix_enabled(app_id)
        )

    def _get_current_controller_target_mode(self):
        if self._is_active_button_prompt_fix_enabled():
            return MISSING_GLYPH_FIX_TARGET

        return STARTUP_MODE

    def _resolve_controller_target_gamepad_device_path(self, target_mode):
        try:
            target_paths = self._get_inputplumber_target_device_paths()
        except Exception:
            self._inputplumber_available = False
            return None
        attached = False
        for target_path in target_paths:
            try:
                if self._get_inputplumber_target_device_type(target_path) == target_mode:
                    attached = True
                    break
            except Exception:
                continue
        if not attached:
            return None

        for device_path in self._get_zotac_mouse_candidate_paths():
            if not controller_targets.is_virtual_gamepad_event_device(device_path):
                continue
            try:
                name = self._read_input_device_name(device_path)
            except Exception:
                continue
            if controller_targets.is_target_gamepad_device_name(target_mode, name):
                return device_path

        if target_mode == controller_targets.STEAM_UHID_TARGET_MODE:
            return controller_targets.resolve_steam_uhid_device_path()
        return None

    def _is_current_controller_runtime_healthy(self):
        if not self._is_controller_runtime_required():
            return False

        if not self.probe_inputplumber_available():
            return False

        controller_mode_snapshot = self._get_controller_mode_snapshot()
        if not self._is_controller_mode_snapshot_safe(controller_mode_snapshot):
            return False

        target_mode = self._get_current_controller_target_mode()
        target_paths = self._get_inputplumber_target_device_paths()
        expected_target_count = len(
            controller_targets.build_target_devices(
                target_mode,
                include_mouse=self._should_include_mouse_target(),
            )
        )
        if len(target_paths) < expected_target_count:
            return False

        if not self._resolve_controller_target_gamepad_device_path(target_mode):
            return False

        if not self._resolve_inputplumber_keyboard_device_path():
            return False

        if self._should_enable_home_button_navigation():
            return self._get_inputplumber_profile_path() == str(
                self._get_home_button_override_profile_path()
            )

        if self._should_enable_runtime_input_profile(self._active_per_game_app_id):
            return self._get_inputplumber_profile_path() == str(
                self._get_runtime_inputplumber_profile_path()
            )

        return True

    def _clear_recovered_controller_status(self):
        if not self._is_recoverable_controller_status_failure():
            return

        previous_message = str(self._status.get("message") or "")
        try:
            if not self._is_current_controller_runtime_healthy():
                return
        except Exception as error:
            self.logger.warning(f"Failed to check recovered controller runtime: {error}")
            return

        self._set_status("applied", CONTROLLER_RUNTIME_RECOVERED_MESSAGE)
        self.logger.info(
            f"Cleared recovered controller startup failure: {previous_message}"
        )

    def get_settings(self):
        self._inputplumber_available = bool(self.probe_inputplumber_available())
        self._rumble_available = bool(self.probe_rumble_available())
        return self._current_settings()

    def _get_debug_runtime_snapshot(self):
        # HID commands and display migration share loop-owned mutable state.
        status = self.get_status()
        inputplumber_available = bool(self.probe_inputplumber_available())
        controller_mode_snapshot = self._get_controller_mode_snapshot()
        profile_name = None
        profile_path = None
        target_gamepad_path = None
        keyboard_path = None
        display_profile_settings = self._get_display_profile_settings()

        if inputplumber_available:
            try:
                profile_name = self._get_inputplumber_profile_name() or None
            except Exception:
                profile_name = None

            try:
                profile_path = self._get_inputplumber_profile_path() or None
            except Exception:
                profile_path = None

            try:
                target_gamepad_path = self._resolve_controller_target_gamepad_device_path(
                    self._get_current_controller_target_mode()
                ) or None
            except Exception:
                target_gamepad_path = None

            try:
                keyboard_path = self._resolve_inputplumber_keyboard_device_path() or None
            except Exception:
                keyboard_path = None

        controller_runtime_state = self._get_controller_runtime_state(
            inputplumber_available=inputplumber_available,
            controller_mode_snapshot=controller_mode_snapshot,
            target_gamepad_path=target_gamepad_path,
            keyboard_path=keyboard_path,
        )

        return {
            "inputPlumber": {
                "available": inputplumber_available,
                "profileName": profile_name,
                "profilePath": profile_path,
                "controllerMode": controller_mode_snapshot["mode"],
                "controllerModeAvailable": controller_mode_snapshot["available"],
                "targetGamepadPresent": target_gamepad_path is not None,
                "targetGamepadPath": target_gamepad_path,
                "keyboardPresent": keyboard_path is not None,
                "keyboardPath": keyboard_path,
                "controllerRuntimeState": controller_runtime_state,
                "gyroMountMatrixFix": self._get_gyro_mount_matrix_fix_state(),
            },
            "zotacZoneKernelDrivers": {
                "zotacZoneHidLoaded": self._path_exists(ZOTAC_ZONE_HID_MODULE_PATH),
            },
            "gamescope": {
                "builtInAvailable": bool(display_profile_settings["gamescopeZotacProfileBuiltIn"]),
                "managedProfileInstalled": bool(display_profile_settings["gamescopeZotacProfileInstalled"]),
                "greenTintFixEnabled": bool(display_profile_settings["gamescopeGreenTintFixEnabled"]),
                "verificationState": display_profile_settings["gamescopeZotacProfileVerificationState"],
                "baseAssetAvailable": bool(display_profile_settings["gamescopeZotacProfileBaseAssetAvailable"]),
                "greenTintAssetAvailable": bool(display_profile_settings["gamescopeZotacProfileGreenAssetAvailable"]),
            },
            "deckyZoneStatus": {
                "message": status["message"],
            },
        }

    def get_debug_info(self, runtime_snapshot=None):
        if runtime_snapshot is None:
            runtime_snapshot = self._get_debug_runtime_snapshot()
        inputplumber_version = self._get_binary_version("inputplumber")
        gamescope_version = self._get_binary_version("gamescope")
        firmware_versions = firmware_info.read_firmware_versions(
            self.read_text, supported_device=self.is_supported_device(),
        )
        system_ram_gb = None
        active_vram_gb = None
        try:
            system_ram_gb = system_memory.read_system_ram_gb()
        except Exception as error:
            self.logger.warning(f"Failed to read system RAM: {error}")
        try:
            active_vram_gb = vram_control.read_active_vram_gb()
        except Exception as error:
            self.logger.warning(f"Failed to read active VRAM: {error}")

        return {
            **runtime_snapshot,
            "deviceIdentity": {
                "vendorName": self._read_optional_text(DMI_SYS_VENDOR_PATH),
                "productName": self._read_optional_text(DMI_PRODUCT_NAME_PATH),
                "boardName": self._read_optional_text(DMI_BOARD_NAME_PATH),
                "boardVendor": self._read_optional_text(DMI_BOARD_VENDOR_PATH),
            },
            "osContext": {
                "prettyName": self._get_os_pretty_name(),
                "kernelRelease": self._get_kernel_release(),
            },
            "firmware": firmware_versions,
            "memory": {"systemRamGb": system_ram_gb, "activeVramGb": active_vram_gb},
            "inputPlumber": {**runtime_snapshot["inputPlumber"], "version": inputplumber_version},
            "gamescope": {**runtime_snapshot["gamescope"], "version": gamescope_version},
        }

    def get_support_report(self, *, runtime_snapshot=None, native_status=None, boost_status=None, fan_status=None):
        debug_snapshot = self.get_debug_info(runtime_snapshot)

        return support_report.build_support_report(
            plugin_version=decky.DECKY_PLUGIN_VERSION,
            decky_version=decky.DECKY_VERSION,
            debug_snapshot=debug_snapshot,
            supported_device=self.is_supported_device(),
            remaining_battery_enabled=(
                self.settings_store.get_remaining_battery_time_fix_enabled()
            ),
            native_status=native_status,
            boost_status=boost_status,
            fan_status=fan_status,
            logger=self.logger,
            log_path=decky.DECKY_PLUGIN_LOG,
            command_runner=self.command_runner,
            command_env=self.get_env(),
            read_text=self.read_text,
            path_exists=self._path_exists,
            pending_vram_reader=vram_control.read_pending_vram_gb,
            redaction_paths=(
                decky.DECKY_USER_HOME,
                decky.DECKY_HOME,
            ),
        )

    def save_support_report(self, report_text):
        return support_report.save_report_to_desktop(
            report_text,
            user_home=decky.DECKY_USER_HOME,
            user_name=decky.DECKY_USER,
        )

    async def get_latest_version_num(self):
        target = await self.get_update_release("stable")
        if target is None:
            raise RuntimeError("No published stable DeckyZone release was found.")
        return target["version"]

    async def get_update_release(self, channel, force=False):
        plugin_update.validate_channel(channel)
        if type(force) is not bool:
            raise ValueError("Refresh must be a boolean.")
        try:
            return await asyncio.to_thread(plugin_update.get_update_release, channel, force)
        except plugin_update.ReleaseCheckError as error:
            self.logger.warning(f"Could not check for DeckyZone updates: {error}")
            raise RuntimeError(str(error)) from error
        except Exception as error:
            self.logger.error(f"Failed to fetch DeckyZone update: {error}")
            raise RuntimeError("Failed to check for updates. Try again.") from error

    async def set_update_channel(self, channel):
        plugin_update.validate_channel(channel)
        if self._plugin_update_lock.locked():
            raise RuntimeError("Wait for the update operation to finish.")
        async with self._plugin_update_lock:
            if self.settings_store.get_update_channel() != channel:
                status = await asyncio.to_thread(plugin_update.discard_update)
                try:
                    await decky.emit("plugin_update_status", status)
                except Exception as error:
                    self.logger.warning(f"Could not publish update progress: {error}")
            self.settings_store.set_update_channel(channel)
            return self._current_settings()

    async def get_release_notes(self, channel="stable"):
        plugin_update.validate_channel(channel)
        try:
            return await asyncio.to_thread(plugin_update.get_release_notes, channel)
        except plugin_update.ReleaseCheckError as error:
            self.logger.warning(f"Could not fetch DeckyZone release notes: {error}")
            raise RuntimeError(str(error)) from error
        except Exception as error:
            self.logger.error(f"Failed to fetch DeckyZone release notes: {error}")
            raise RuntimeError("Failed to fetch DeckyZone release notes.") from error

    async def get_plugin_update_status(self):
        return await asyncio.to_thread(plugin_update.get_update_status)

    async def _run_plugin_update(self, operation, *args):
        if self._plugin_update_lock.locked():
            raise RuntimeError("Wait for the update operation to finish.")
        async with self._plugin_update_lock:
            loop = asyncio.get_running_loop()

            def publish_progress(status):
                async def emit_progress():
                    try:
                        await decky.emit("plugin_update_status", status)
                    except Exception as error:
                        self.logger.warning(f"Could not publish update progress: {error}")

                asyncio.run_coroutine_threadsafe(emit_progress(), loop)

            task = asyncio.create_task(asyncio.to_thread(
                operation, *args,
                get_saved_channel=self.settings_store.get_update_channel,
                on_progress=publish_progress,
            ))
            try:
                return await asyncio.shield(task)
            except asyncio.CancelledError:
                # Keep the gate held until the installer thread has stopped.
                try:
                    await asyncio.shield(task)
                except Exception:
                    pass
                raise
            except Exception as error:
                self.logger.error(f"Failed to update DeckyZone: {error}")
                raise RuntimeError(str(error)) from error

    async def prepare_plugin_update(self, channel, target):
        plugin_update.validate_channel(channel)
        return await self._run_plugin_update(plugin_update.prepare_update, channel, target)

    async def activate_plugin_update(self):
        return await self._run_plugin_update(plugin_update.activate_update)

    async def ota_update(self, channel, target):
        plugin_update.validate_channel(channel)
        return bool(await self._run_plugin_update(plugin_update.ota_update, channel, target))

    def _set_status(self, state, message):
        self._status = {"state": state, "message": message}

    def _read_text(self, path):
        with open(path, "r", encoding="utf-8") as handle:
            return handle.read().strip()

    def _read_optional_text(self, path):
        try:
            value = self.read_text(path)
        except Exception:
            return None
        return value or None

    def _path_exists(self, path):
        return Path(path).exists()

    def _extract_version_from_output(self, binary_name, output):
        binary_prefix = f"{binary_name.lower()} "
        version_prefix = f"{binary_name.lower()} version "

        for raw_line in (output or "").splitlines():
            line = raw_line.strip()
            if not line:
                continue

            normalized_line = line.lower()
            if normalized_line.startswith(version_prefix):
                version = line[len(binary_name) + len(" version ") :].strip()
                return version or line

            if normalized_line.startswith(binary_prefix):
                version = line[len(binary_name) + 1 :].strip()
                return version or line

            version_marker_index = normalized_line.find(" version ")
            if version_marker_index != -1:
                version = line[version_marker_index + len(" version ") :].strip()
                return version or line

            return line

        return None

    def _get_binary_version(self, binary_name):
        try:
            executable = (
                str(self.inputplumber_updater.active_binary_path())
                if binary_name == "inputplumber"
                else binary_name
            )
            result = self.command_runner(
                [executable, "--version"],
                check=True,
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=self.get_env(),
            )
        except Exception:
            return None

        output = "\n".join(
            part.strip()
            for part in (result.stdout, result.stderr)
            if isinstance(part, str) and part.strip()
        )
        return self._extract_version_from_output(binary_name, output)

    def _get_controller_runtime_state(
        self,
        *,
        inputplumber_available,
        controller_mode_snapshot,
        target_gamepad_path,
        keyboard_path,
    ):
        if not inputplumber_available:
            return "InputPlumber unavailable"

        if not self._path_exists(ZOTAC_ZONE_HID_MODULE_PATH):
            return "Zotac HID driver missing"

        if not controller_mode_snapshot["available"]:
            return "Controller mode interface unavailable"

        if controller_mode_snapshot["mode"] == ZOTAC_CONTROLLER_MODE_DESKTOP:
            return "Desktop mode"

        if controller_mode_snapshot["mode"] is None:
            return "Controller mode read failed"

        if not target_gamepad_path:
            return "Target gamepad missing"

        if not keyboard_path:
            return "InputPlumber keyboard missing"

        return "Healthy"

    def _get_kernel_release(self):
        try:
            return os.uname().release
        except Exception:
            return None

    def _get_os_pretty_name(self):
        return os_release.read_value(
            self.read_text,
            "PRETTY_NAME",
            OS_RELEASE_CANDIDATE_PATHS,
        )

    def _is_steamos(self):
        return os_release.is_steamos(
            self.read_text,
            OS_RELEASE_CANDIDATE_PATHS,
        )

    def _get_display_profile_settings(self):
        try:
            return self.gamescope_display_profiles.get_state()
        except Exception as error:
            self.logger.warning(f"Failed to read Gamescope display profile state: {error}")
            built_in_candidate_paths = []
            try:
                built_in_candidate_paths = list(
                    self.gamescope_display_profiles.system_profile_paths
                )
            except Exception:
                built_in_candidate_paths = list(
                    gamescope_display_profiles_module.DEFAULT_SYSTEM_PROFILE_PATHS
                )

            managed_profile_path = Path(decky.DECKY_USER_HOME) / ".config" / "gamescope" / "scripts" / "zotac.zone.oled.lua"
            base_asset_path = Path(decky.DECKY_PLUGIN_DIR) / "assets" / "gamescope" / "zotac.zone.oled.lua"
            green_asset_path = Path(decky.DECKY_PLUGIN_DIR) / "assets" / "gamescope" / "zotac.zone.green-tint.lua"
            return {
                "gamescopeZotacProfileBuiltIn": any(path.is_file() for path in built_in_candidate_paths),
                "gamescopeZotacProfileInstalled": managed_profile_path.is_file(),
                "gamescopeGreenTintFixEnabled": False,
                "gamescopeDisplayRestartRequired": False,
                "gamescopeZotacProfileTargetPath": str(managed_profile_path),
                "gamescopeZotacProfileVerificationState": "error",
                "gamescopeZotacProfileBaseAssetAvailable": base_asset_path.is_file(),
                "gamescopeZotacProfileGreenAssetAvailable": green_asset_path.is_file(),
                "gamescopeZotacProfileAssetsAvailable": base_asset_path.is_file() and green_asset_path.is_file(),
            }

    def _get_gamescope_support_path(self, attribute_name, fallback):
        try:
            return str(getattr(self.gamescope_display_profiles, attribute_name))
        except Exception:
            return fallback

    def _get_gamescope_support_paths(self):
        try:
            built_in_candidate_paths = [
                str(path)
                for path in self.gamescope_display_profiles.system_profile_paths
            ]
        except Exception:
            built_in_candidate_paths = [
                str(path)
                for path in gamescope_display_profiles_module.DEFAULT_SYSTEM_PROFILE_PATHS
            ]

        return {
            "builtInCandidatePaths": built_in_candidate_paths,
            "managedProfilePath": self._get_gamescope_support_path(
                "managed_profile_path",
                str(
                    Path(decky.DECKY_USER_HOME)
                    / ".config"
                    / "gamescope"
                    / "scripts"
                    / "zotac.zone.oled.lua"
                ),
            ),
            "baseAssetPath": self._get_gamescope_support_path(
                "base_profile_asset_path",
                str(
                    Path(decky.DECKY_PLUGIN_DIR)
                    / "assets"
                    / "gamescope"
                    / "zotac.zone.oled.lua"
                ),
            ),
            "greenTintAssetPath": self._get_gamescope_support_path(
                "green_profile_asset_path",
                str(
                    Path(decky.DECKY_PLUGIN_DIR)
                    / "assets"
                    / "gamescope"
                    / "zotac.zone.green-tint.lua"
                ),
            ),
        }

    def _get_controller_mode_snapshot(self):
        controller_mode_device_path = self._resolve_zotac_controller_hidraw_path()
        return {
            "available": controller_mode_device_path is not None,
            "mode": self._get_controller_mode(controller_mode_device_path),
        }

    def _is_controller_mode_snapshot_safe(self, controller_mode_snapshot):
        return bool(
            controller_mode_snapshot["available"]
            and controller_mode_snapshot["mode"] == ZOTAC_CONTROLLER_MODE_GAMEPAD
        )

    def _current_settings(self):
        display_profile_settings = self._get_display_profile_settings()
        controller_mode_snapshot = self._get_controller_mode_snapshot()
        remaining_battery_time_fix_available = (
            self._is_steamos()
            and not remaining_battery_time.vpower_has_native_battery_estimates()
        )
        return {
            "legacyLayoutEnabled": self.settings_store.get_legacy_layout_enabled(),
            "controllerMode": controller_mode_snapshot["mode"],
            "controllerModeAvailable": controller_mode_snapshot["available"],
            "homeButtonEnabled": self.settings_store.get_home_button_enabled(),
            "brightnessDialFixEnabled": self.settings_store.get_brightness_dial_fix_enabled(),
            "gyroMountMatrixFix": self._get_gyro_mount_matrix_fix_state(),
            "trackpadMode": self.settings_store.get_trackpad_mode(),
            "zotacGlyphsEnabled": self.settings_store.get_zotac_glyphs_enabled(),
            "zotacLaunchAnimationsEnabled": (
                self.settings_store.get_zotac_launch_animations_enabled()
            ),
            "zotacDeviceArtworkEnabled": (
                self.settings_store.get_zotac_device_artwork_enabled()
            ),
            "hideUnsupportedButtonsEnabled": (
                self.settings_store.get_hide_unsupported_buttons_enabled()
            ),
            "remainingBatteryTimeFixEnabled": (
                remaining_battery_time_fix_available
                and self.settings_store.get_remaining_battery_time_fix_enabled()
            ),
            "remainingBatteryTimeFixAvailable": (
                remaining_battery_time_fix_available
            ),
            "gamescopeZotacProfileBuiltIn": display_profile_settings["gamescopeZotacProfileBuiltIn"],
            "gamescopeZotacProfileInstalled": display_profile_settings["gamescopeZotacProfileInstalled"],
            "gamescopeGreenTintFixEnabled": display_profile_settings["gamescopeGreenTintFixEnabled"],
            "gamescopeDisplayRestartRequired": display_profile_settings["gamescopeDisplayRestartRequired"],
            "gamescopeZotacProfileTargetPath": display_profile_settings["gamescopeZotacProfileTargetPath"],
            "gamescopeZotacProfileVerificationState": display_profile_settings["gamescopeZotacProfileVerificationState"],
            "inputplumberAvailable": self._inputplumber_available,
            "pluginVersionNum": decky.DECKY_PLUGIN_VERSION,
            "updateChannel": self.settings_store.get_update_channel(),
            "rumbleEnabled": self.settings_store.get_rumble_enabled(),
            "rumbleIntensity": self.settings_store.get_rumble_intensity(),
            "rumbleAvailable": self._rumble_available,
            "perGameSettings": self.settings_store.get_per_game_settings(),
            "vram": self._get_vram_state(),
        }

    def get_env(self):
        env = os.environ.copy()
        env["LD_LIBRARY_PATH"] = ""
        return env

    def _busctl_args(self, *args):
        return ["busctl", *args]

    def _systemctl_args(self, *args):
        return ["systemctl", *args]

    def _ensure_vpower_service_running(self):
        self.command_runner(
            self._systemctl_args("start", VPOWER_SERVICE_NAME),
            check=True,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=5,
            env=self.get_env(),
        )
        return True

    def _get_ids(self):
        return os.getuid(), os.geteuid()

    def log_privilege_context(self):
        if self._privilege_context_logged:
            return

        uid, euid = self._get_ids()
        elevated = uid == 0 or euid == 0
        self.logger.info(
            f"DeckyZone privilege context: uid={uid} euid={euid} elevated={elevated}"
        )
        self._privilege_context_logged = True

    def is_supported_device(self):
        try:
            vendor = self.read_text(DMI_SYS_VENDOR_PATH)
            board = self.read_text(DMI_BOARD_NAME_PATH)
        except Exception:
            return False
        return vendor == "ZOTAC" and board in SUPPORTED_BOARDS

    def _probe_inputplumber_profile_name(self):
        result = self.command_runner(
            self._busctl_args(
                "get-property",
                "org.shadowblip.InputPlumber",
                INPUTPLUMBER_DBUS_PATH,
                "org.shadowblip.Input.CompositeDevice",
                "ProfileName",
            ),
            check=True,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=self.get_env(),
        )
        self._inputplumber_available = result.returncode == 0
        return self._inputplumber_available

    def _get_inputplumber_profile_name(self):
        result = self.command_runner(
            self._busctl_args(
                "get-property",
                "org.shadowblip.InputPlumber",
                INPUTPLUMBER_DBUS_PATH,
                "org.shadowblip.Input.CompositeDevice",
                "ProfileName",
            ),
            check=True,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=self.get_env(),
        )
        self._inputplumber_available = result.returncode == 0
        if not self._inputplumber_available:
            return ""
        return inputplumber_target_sync.parse_busctl_string_output(result.stdout)

    def probe_inputplumber_available(self):
        try:
            return self._probe_inputplumber_profile_name()
        except Exception:
            self._inputplumber_available = False
            return False

    def _apply_target_devices(self, target_mode, include_keyboard=True, include_mouse=True):
        self.command_runner(
            self._busctl_args(
                "call",
                "org.shadowblip.InputPlumber",
                INPUTPLUMBER_DBUS_PATH,
                "org.shadowblip.Input.CompositeDevice",
                "SetTargetDevices",
                "as",
                *controller_targets.build_target_devices_busctl_args(
                    target_mode,
                    include_keyboard=include_keyboard,
                    include_mouse=include_mouse,
                ),
            ),
            check=True,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=self.get_env(),
        )
        self._inputplumber_available = True

    def _get_inputplumber_profile_path(self):
        result = self.command_runner(
            self._busctl_args(
                "get-property",
                "org.shadowblip.InputPlumber",
                INPUTPLUMBER_DBUS_PATH,
                "org.shadowblip.Input.CompositeDevice",
                "ProfilePath",
            ),
            check=True,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=self.get_env(),
        )
        self._inputplumber_available = True
        return inputplumber_target_sync.parse_busctl_string_output(result.stdout)

    def _get_inputplumber_target_device_paths(self):
        result = self.command_runner(
            self._busctl_args(
                "get-property",
                "org.shadowblip.InputPlumber",
                INPUTPLUMBER_DBUS_PATH,
                "org.shadowblip.Input.CompositeDevice",
                "TargetDevices",
            ),
            check=True,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=self.get_env(),
        )
        self._inputplumber_available = True
        return inputplumber_target_sync.parse_busctl_array_output(result.stdout)

    def _get_inputplumber_target_device_type(self, target_path):
        result = self.command_runner(
            self._busctl_args(
                "get-property",
                "org.shadowblip.InputPlumber",
                target_path,
                "org.shadowblip.Input.Target",
                "DeviceType",
            ),
            check=True,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=self.get_env(),
        )
        return inputplumber_target_sync.parse_busctl_string_output(result.stdout)

    def _get_inputplumber_profile_yaml(self):
        result = self.command_runner(
            self._busctl_args(
                "call",
                "org.shadowblip.InputPlumber",
                INPUTPLUMBER_DBUS_PATH,
                "org.shadowblip.Input.CompositeDevice",
                "GetProfileYaml",
            ),
            check=True,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=self.get_env(),
        )
        self._inputplumber_available = True
        return inputplumber_target_sync.parse_busctl_string_output(result.stdout)

    def _load_inputplumber_profile_path(self, profile_path):
        self.command_runner(
            self._busctl_args(
                "call",
                "org.shadowblip.InputPlumber",
                INPUTPLUMBER_DBUS_PATH,
                "org.shadowblip.Input.CompositeDevice",
                "LoadProfilePath",
                "s",
                profile_path,
            ),
            check=True,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=self.get_env(),
        )
        self._inputplumber_available = True

    def _load_inputplumber_profile_from_yaml(self, profile_yaml):
        self.command_runner(
            self._busctl_args(
                "call",
                "org.shadowblip.InputPlumber",
                INPUTPLUMBER_DBUS_PATH,
                "org.shadowblip.Input.CompositeDevice",
                "LoadProfileFromYaml",
                "s",
                profile_yaml,
            ),
            check=True,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=self.get_env(),
        )
        self._inputplumber_available = True

    def _write_inputplumber_profile_file(self, filename, profile_yaml):
        profile_path = Path(decky.DECKY_PLUGIN_RUNTIME_DIR) / filename
        profile_path.parent.mkdir(parents=True, exist_ok=True)
        profile_path.write_text(profile_yaml, encoding="utf-8")
        return str(profile_path)

    def _write_managed_inputplumber_file(self, directory_path, filename, content):
        path = Path(directory_path) / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        current_content = None
        try:
            current_content = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            current_content = None

        if current_content == content:
            return False

        path.write_text(content, encoding="utf-8")
        return True

    def _remove_managed_inputplumber_file(self, directory_path, filename):
        path = Path(directory_path) / filename
        if not path.exists():
            return False

        path.unlink()
        return True

    def _get_managed_gyro_mount_matrix_profile_path(self):
        return (
            MANAGED_INPUTPLUMBER_DEVICES_DIR
            / MANAGED_GYRO_MOUNT_MATRIX_DEVICE_PROFILE_FILENAME
        )

    def _read_optional_file_text(self, path):
        try:
            return Path(path).read_text(encoding="utf-8")
        except (FileNotFoundError, PermissionError, OSError, UnicodeDecodeError):
            return None

    def _get_default_inputplumber_profile_path(self):
        return self.inputplumber_updater.data_path("profiles/default.yaml")

    def _get_gyro_mount_matrix_fix_state(self):
        system_path = self.inputplumber_updater.data_path("devices/50-zotac-zone.yaml")
        managed_path = self._get_managed_gyro_mount_matrix_profile_path()
        system_profile_yaml = self._read_optional_file_text(system_path)
        managed_profile_yaml = self._read_optional_file_text(managed_path)

        system_profile_available = system_profile_yaml is not None
        built_in = bool(
            system_profile_yaml
            and inputplumber_device_profile.has_desired_mount_matrix(
                system_profile_yaml
            )
        )
        legacy_fix_supported = False
        if system_profile_available and not built_in:
            version_parts = (self._get_binary_version("inputplumber") or "").split(".")
            if len(version_parts) == 3 and all(part.isascii() and part.isdigit() for part in version_parts):
                legacy_fix_supported = tuple(int(part) for part in version_parts) < (0, 77, 0)
        managed_override_exists = managed_profile_yaml is not None or managed_path.is_symlink()
        managed_override_owned = bool(
            managed_profile_yaml
            and not managed_path.is_symlink()
            and inputplumber_device_profile.is_deckyzone_managed_profile(
                managed_profile_yaml
            )
        )
        managed_override_has_matrix = bool(
            managed_profile_yaml
            and inputplumber_device_profile.has_desired_mount_matrix(
                managed_profile_yaml
            )
        )
        enabled = bool(managed_override_owned)
        external_override = bool(
            managed_override_exists and not managed_override_owned
        )

        blocked_reason = None
        if external_override:
            blocked_reason = GYRO_MOUNT_MATRIX_EXTERNAL_OVERRIDE_MESSAGE
        elif not system_profile_available and not enabled:
            blocked_reason = GYRO_MOUNT_MATRIX_UNAVAILABLE_MESSAGE
        elif not built_in and not legacy_fix_supported:
            blocked_reason = GYRO_MOUNT_MATRIX_LEGACY_ONLY_MESSAGE

        visible = bool(
            (external_override and not built_in)
            or enabled
            or (system_profile_available and not built_in and legacy_fix_supported)
        )
        available = bool(
            system_profile_available and not built_in and legacy_fix_supported and not external_override
        )

        return {
            "visible": visible,
            "enabled": enabled,
            "available": available,
            "builtIn": built_in,
            "blockedReason": blocked_reason,
            "systemPath": str(system_path),
            "managedPath": str(managed_path),
            "managedOverrideExists": managed_override_exists,
            "managedOverrideOwned": managed_override_owned,
            "managedOverrideHasMatrix": managed_override_has_matrix,
        }

    def _write_gyro_mount_matrix_override(self):
        managed_path = self._get_managed_gyro_mount_matrix_profile_path()
        if managed_path.is_symlink():
            raise RuntimeError(GYRO_MOUNT_MATRIX_EXTERNAL_OVERRIDE_MESSAGE)
        managed_profile_yaml = self._read_optional_file_text(managed_path)
        if (
            managed_profile_yaml is not None
            and not inputplumber_device_profile.is_deckyzone_managed_profile(
                managed_profile_yaml
            )
        ):
            raise RuntimeError(GYRO_MOUNT_MATRIX_EXTERNAL_OVERRIDE_MESSAGE)

        system_profile_yaml = self._read_optional_file_text(
            self.inputplumber_updater.data_path("devices/50-zotac-zone.yaml")
        )
        if system_profile_yaml is None:
            raise RuntimeError(GYRO_MOUNT_MATRIX_UNAVAILABLE_MESSAGE)

        override_yaml = inputplumber_device_profile.build_managed_mount_matrix_profile(
            system_profile_yaml
        )
        return self._write_managed_inputplumber_file(
            MANAGED_INPUTPLUMBER_DEVICES_DIR,
            MANAGED_GYRO_MOUNT_MATRIX_DEVICE_PROFILE_FILENAME,
            override_yaml,
        )

    def _remove_gyro_mount_matrix_override(self, skip_external=False):
        managed_path = self._get_managed_gyro_mount_matrix_profile_path()
        if managed_path.is_symlink():
            if skip_external:
                return False
            raise RuntimeError(GYRO_MOUNT_MATRIX_EXTERNAL_OVERRIDE_MESSAGE)
        managed_profile_yaml = self._read_optional_file_text(managed_path)
        if managed_profile_yaml is None:
            return False

        if not inputplumber_device_profile.is_deckyzone_managed_profile(
            managed_profile_yaml
        ):
            if skip_external:
                return False
            raise RuntimeError(GYRO_MOUNT_MATRIX_EXTERNAL_OVERRIDE_MESSAGE)

        managed_path.unlink()
        return True

    def _remove_obsolete_gyro_mount_matrix_override(self):
        if not self._get_gyro_mount_matrix_fix_state()["builtIn"]:
            return False
        return self._remove_gyro_mount_matrix_override(skip_external=True)

    def _get_effective_trackpad_mode(self, app_id=None):
        app_id = str(app_id or self._active_per_game_app_id or DEFAULT_APP_ID)
        return self.settings_store.get_effective_trackpad_mode(app_id)

    def _is_startup_controller_runtime_required(self, app_id=None):
        app_id = str(app_id or self._active_per_game_app_id or DEFAULT_APP_ID)
        return self.settings_store.is_startup_controller_runtime_required(app_id)

    def _is_controller_runtime_required(self):
        return self.settings_store.is_controller_runtime_required(
            self._active_per_game_app_id
        )

    def _should_disable_trackpads(self, app_id=None):
        if (
            self.settings_store.get_effective_controller_mapping(
                app_id or self._active_per_game_app_id
            )
            is not None
        ):
            return False
        return trackpad_modes.is_trackpad_mode_disabled(
            self._get_effective_trackpad_mode(app_id)
        )

    def _should_enable_directional_trackpads(self, app_id=None):
        if (
            self.settings_store.get_effective_controller_mapping(
                app_id or self._active_per_game_app_id
            )
            is not None
        ):
            return False
        return trackpad_modes.is_trackpad_mode_directional(
            self._get_effective_trackpad_mode(app_id)
        )

    def _should_enable_mouse_drag_fix_trackpads(self, app_id=None):
        profile = self.settings_store.get_effective_controller_mapping(
            app_id or self._active_per_game_app_id
        )
        if profile is not None:
            return trackpad_modes.is_trackpad_mode_mouse_drag_fix(
                profile["behaviors"]["right"]
            )
        return trackpad_modes.is_trackpad_mode_mouse_drag_fix(
            self._get_effective_trackpad_mode(app_id)
        )

    def _should_suppress_trackpad_latch_wheel(self, app_id=None):
        profile = self.settings_store.get_effective_controller_mapping(
            app_id or self._active_per_game_app_id
        )
        return bool(profile is not None and profile["behaviors"]["left"] != "default")

    def _is_controller_target_runtime_active(self):
        return bool(
            self._startup_target_active
            or self._temporary_target_mode == MISSING_GLYPH_FIX_TARGET
        )

    def _defer_trackpad_latch_recovery(self):
        self._trackpad_latch_retry_after = time.monotonic() + 5

    def _trackpad_latch_remapper_needs_recovery(
        self, app_id=None, ignore_backoff=False
    ):
        if not ignore_backoff and time.monotonic() < max(
            self._trackpad_latch_retry_after,
            getattr(self._mapping_runtime, "retry_after", 0),
        ):
            return False
        if not self._is_controller_target_runtime_active():
            return self._is_trackpad_latch_remapper_running()
        if self._should_enable_mouse_drag_fix_trackpads(app_id):
            return (
                not self._is_trackpad_latch_remapper_running()
                or self._trackpad_latch_suppress_wheel
                != self._should_suppress_trackpad_latch_wheel(app_id)
            )
        return self._is_trackpad_latch_remapper_running()

    def _get_trackpad_latch_remapper_script_path(self):
        return Path(decky.DECKY_PLUGIN_DIR) / "py_modules" / "zonepad_latch_remapper.py"

    def _is_trackpad_latch_remapper_running(self):
        return (
            self._trackpad_latch_process is not None
            and self._trackpad_latch_process.poll() is None
        )

    def _close_trackpad_latch_process_streams(self, process):
        for stream in (getattr(process, "stdout", None), getattr(process, "stderr", None)):
            if stream is not None:
                try:
                    stream.close()
                except Exception:
                    pass

    def _start_trackpad_latch_stream_drainers(self, process):
        def drain(stream, is_stderr=False):
            if stream is None:
                return
            fd = None
            try:
                fd = stream.fileno()
            except Exception:
                fd = None
            pending = ""
            try:
                if fd is not None:
                    while True:
                        try:
                            chunk = os.read(fd, 4096)
                        except OSError:
                            break
                        if not chunk:
                            break
                        if is_stderr:
                            pending += chunk.decode("utf-8", errors="ignore")
                            while "\n" in pending:
                                line, pending = pending.split("\n", 1)
                                text = line.strip()
                                if text:
                                    self.logger.warning(f"Trackpad latch remapper: {text}")
                else:
                    for line in stream:
                        if is_stderr:
                            text = line.strip()
                            if text:
                                self.logger.warning(f"Trackpad latch remapper: {text}")
                if is_stderr and pending.strip():
                    self.logger.warning(f"Trackpad latch remapper: {pending.strip()}")
            except Exception:
                pass
            finally:
                try:
                    stream.close()
                except Exception:
                    pass

        for stream, is_stderr in (
            (getattr(process, "stdout", None), False),
            (getattr(process, "stderr", None), True),
        ):
            if stream is not None:
                threading.Thread(
                    target=drain,
                    args=(stream, is_stderr),
                    daemon=True,
                ).start()
        try:
            process._deckyzone_drainers_started = True
        except Exception:
            pass

    def _wait_for_trackpad_latch_remapper_ready(self, process, timeout=1.5):
        stdout = getattr(process, "stdout", None)
        deadline = time.monotonic() + timeout
        fd = None
        if stdout is not None:
            try:
                fd = stdout.fileno()
            except Exception:
                fd = None

        if fd is None:
            time.sleep(0.05)
            return process.poll() is None

        buffer = ""
        while time.monotonic() < deadline:
            if process.poll() is not None:
                return False
            remaining = max(0.0, deadline - time.monotonic())
            ready, _, _ = select.select([fd], [], [], min(0.05, remaining))
            if not ready:
                continue
            try:
                chunk = os.read(fd, 4096)
            except OSError:
                return False
            if not chunk:
                return False
            buffer += chunk.decode("utf-8", errors="ignore")
            if "ready" in (line.strip() for line in buffer.splitlines()):
                return process.poll() is None

        return False

    def _is_stale_remapper_pid_alive(self, proc_root, pid):
        try:
            waited_pid, _ = os.waitpid(pid, os.WNOHANG)
            if waited_pid == pid:
                return False
        except ChildProcessError:
            pass
        except OSError:
            return False

        proc_entry = proc_root / str(pid)
        if not proc_entry.exists():
            return False
        try:
            cmdline = (proc_entry / "cmdline").read_bytes()
        except OSError:
            return False
        return bool(cmdline)

    def _terminate_stale_trackpad_latch_remappers(self, timeout=0.6):
        active_pid = (
            getattr(self._trackpad_latch_process, "pid", None)
            if self._is_trackpad_latch_remapper_running()
            else None
        )
        proc_root = Path("/proc")
        if not proc_root.is_dir():
            return False

        stale_pids = []
        for entry in proc_root.iterdir():
            if not entry.name.isdigit():
                continue
            pid = int(entry.name)
            if pid in (active_pid, os.getpid()):
                continue
            try:
                cmdline = (entry / "cmdline").read_bytes().decode("utf-8", errors="ignore")
            except OSError:
                continue
            if "zonepad_latch_remapper.py" not in cmdline:
                continue
            try:
                os.kill(pid, signal.SIGTERM)
                stale_pids.append(pid)
            except OSError:
                pass

        if not stale_pids:
            return False

        deadline = time.monotonic() + timeout
        remaining = list(stale_pids)
        while remaining and time.monotonic() < deadline:
            remaining = [
                pid for pid in remaining if self._is_stale_remapper_pid_alive(proc_root, pid)
            ]
            if remaining:
                time.sleep(0.02)

        for pid in remaining:
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
        if remaining:
            kill_deadline = time.monotonic() + 0.2
            while remaining and time.monotonic() < kill_deadline:
                remaining = [
                    pid
                    for pid in remaining
                    if self._is_stale_remapper_pid_alive(proc_root, pid)
                ]
                if remaining:
                    time.sleep(0.02)

        return True

    def _terminate_process_safely(self, process, timeout=1.0):
        if process is None or process.poll() is not None:
            return True
        try:
            process.terminate()
            try:
                process.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=timeout)
            return True
        except Exception as error:
            self.logger.warning(f"Failed to stop trackpad latch remapper: {error}")
            return process.poll() is not None

    def _start_trackpad_latch_remapper(self, suppress_wheel=False):
        suppress_wheel = bool(suppress_wheel)
        if self._is_trackpad_latch_remapper_running():
            if self._trackpad_latch_suppress_wheel == suppress_wheel:
                return True
            if not self._stop_trackpad_latch_remapper()["ok"]:
                return False

        self._terminate_stale_trackpad_latch_remappers()
        if not self._release_zotac_mouse_device():
            return False

        script_path = self._get_trackpad_latch_remapper_script_path()
        if not script_path.is_file():
            self.logger.warning(f"Trackpad latch remapper script missing: {script_path}")
            return False

        command = [
            "/usr/bin/python3",
            str(script_path),
            "--release-delay-ms",
            "400",
            "--long-press-ms",
            "650",
            "--drag-threshold",
            "12",
            "--right-click-ms",
            "70",
        ]
        if suppress_wheel:
            command.append("--suppress-wheel")

        try:
            process = subprocess.Popen(
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
        except Exception as error:
            self.logger.warning(f"Failed to start trackpad latch remapper: {error}")
            self._trackpad_latch_process = None
            self._trackpad_latch_suppress_wheel = False
            return False

        if not self._wait_for_trackpad_latch_remapper_ready(process):
            self._terminate_process_safely(process, timeout=0.5)
            stderr_output = ""
            if getattr(process, "stderr", None) is not None and process.poll() is not None:
                try:
                    stderr_output = (process.stderr.read() or "").strip()
                except Exception:
                    stderr_output = ""
            self._close_trackpad_latch_process_streams(process)
            detail = f": {stderr_output}" if stderr_output else ""
            self.logger.warning(
                f"Trackpad latch remapper failed to become ready (code {process.returncode}){detail}"
            )
            self._trackpad_latch_process = None
            self._trackpad_latch_suppress_wheel = False
            return False

        self._start_trackpad_latch_stream_drainers(process)
        self._trackpad_latch_process = process
        self._trackpad_latch_suppress_wheel = suppress_wheel
        return True

    def _stop_trackpad_latch_remapper(self):
        process = self._trackpad_latch_process
        if process is None:
            stale_cleaned = self._terminate_stale_trackpad_latch_remappers()
            return self._cleanup_step_result(changed=stale_cleaned)

        changed = process.poll() is None
        ok = True
        message = ""
        if changed:
            ok = self._terminate_process_safely(process, timeout=1.0)
            if not ok:
                message = "Failed to stop trackpad latch remapper."

        if ok or process.poll() is not None:
            if not getattr(process, "_deckyzone_drainers_started", False):
                self._close_trackpad_latch_process_streams(process)
            self._trackpad_latch_process = None
            self._trackpad_latch_suppress_wheel = False

        return self._cleanup_step_result(ok=ok, changed=changed, message=message)

    def _sync_trackpad_latch_remapper_state(self, app_id=None):
        if self._should_enable_mouse_drag_fix_trackpads(app_id):
            ok = self._start_trackpad_latch_remapper(
                suppress_wheel=self._should_suppress_trackpad_latch_wheel(app_id)
            )
        else:
            ok = self._stop_trackpad_latch_remapper()["ok"]
        if ok:
            self._trackpad_latch_retry_after = 0
        else:
            self._defer_trackpad_latch_recovery()
        return ok

    def _get_effective_rumble_enabled(self, app_id=None):
        app_id = str(app_id or self._active_per_game_app_id or DEFAULT_APP_ID)
        global_enabled = self.settings_store.get_rumble_enabled()

        if app_id == DEFAULT_APP_ID:
            return global_enabled

        if not self.settings_store.get_per_game_settings_enabled(app_id):
            return global_enabled

        return self.settings_store.get_per_game_rumble_enabled(app_id)

    def _get_effective_rumble_intensity(self, app_id=None):
        app_id = str(app_id or self._active_per_game_app_id or DEFAULT_APP_ID)
        global_intensity = self.settings_store.get_rumble_intensity()

        if app_id == DEFAULT_APP_ID:
            return global_intensity

        if not self.settings_store.get_per_game_settings_enabled(app_id):
            return global_intensity

        return self.settings_store.get_per_game_rumble_intensity(app_id)

    def _should_include_mouse_target(self, app_id=None):
        if self.settings_store.get_effective_controller_mapping(app_id or self._active_per_game_app_id) is not None:
            return True
        return not self._should_enable_directional_trackpads(app_id)

    def _remove_directional_trackpad_capability_map(self):
        return self._remove_managed_inputplumber_file(
            MANAGED_INPUTPLUMBER_CAPABILITY_MAPS_DIR,
            MANAGED_DIRECTIONAL_TRACKPAD_CAPABILITY_MAP_FILENAME,
        )

    def _remove_directional_trackpad_device_override(self):
        path = (
            MANAGED_INPUTPLUMBER_DEVICES_DIR
            / MANAGED_DIRECTIONAL_TRACKPAD_DEVICE_OVERRIDE_FILENAME
        )
        profile_yaml = self._read_optional_file_text(path)
        if profile_yaml is None:
            return False

        if inputplumber_device_profile.is_deckyzone_managed_profile(profile_yaml):
            return False

        if trackpad_modes.DIRECTIONAL_CAPABILITY_MAP_ID not in profile_yaml:
            return False

        path.unlink()
        return True

    def _sync_directional_trackpad_source_files(self, app_id=None):
        del app_id
        gyro_changed = self._remove_obsolete_gyro_mount_matrix_override()
        changed = self._disable_directional_trackpad_source_files(keep_mapping_source=True)
        mapping_changed = controller_mappings.sync_source_file(
            MANAGED_INPUTPLUMBER_DEVICES_DIR,
            self.inputplumber_updater.data_path("devices/50-zotac-zone.yaml"),
            self.settings_store.has_custom_controller_mappings(),
            allow_default_filter_fix=True,
        )
        return mapping_changed or changed or gyro_changed

    def _disable_directional_trackpad_source_files(self, keep_mapping_source=False):
        device_override_changed = self._remove_directional_trackpad_device_override()
        capability_map_changed = self._remove_directional_trackpad_capability_map()
        mapping_source_changed = False if keep_mapping_source else controller_mappings.sync_source_file(
            MANAGED_INPUTPLUMBER_DEVICES_DIR,
            self.inputplumber_updater.data_path("devices/50-zotac-zone.yaml"),
            False,
        )
        return mapping_source_changed or capability_map_changed or device_override_changed

    def _has_directional_trackpad_source_files(self):
        return (
            (MANAGED_INPUTPLUMBER_DEVICES_DIR / controller_mappings.SOURCE_FILENAME).exists()
            or (MANAGED_INPUTPLUMBER_CAPABILITY_MAPS_DIR / controller_mappings.SOURCE_FILENAME).exists()
            or (MANAGED_INPUTPLUMBER_CAPABILITY_MAPS_DIR / controller_mappings.OUTPUT_MAP_FILENAME).exists()
            or (
                MANAGED_INPUTPLUMBER_DEVICES_DIR
                / MANAGED_DIRECTIONAL_TRACKPAD_DEVICE_OVERRIDE_FILENAME
            ).exists()
            or (
                MANAGED_INPUTPLUMBER_CAPABILITY_MAPS_DIR
                / MANAGED_DIRECTIONAL_TRACKPAD_CAPABILITY_MAP_FILENAME
            ).exists()
        )

    def _get_directional_trackpad_backup_path(self):
        return Path(decky.DECKY_PLUGIN_RUNTIME_DIR) / DIRECTIONAL_TRACKPAD_BACKUP_FILENAME

    def _has_directional_trackpad_backup(self):
        if self._directional_trackpad_backup is not None:
            return True

        return self._get_directional_trackpad_backup_path().is_file()

    def _has_directional_trackpad_runtime_state(self):
        return (
            self._has_directional_trackpad_backup()
            or self._has_directional_trackpad_source_files()
        )

    def _load_directional_trackpad_backup(self):
        if self._directional_trackpad_backup is not None:
            return dict(self._directional_trackpad_backup)

        backup_path = self._get_directional_trackpad_backup_path()
        if not backup_path.is_file():
            return None

        try:
            payload = json.loads(backup_path.read_text(encoding="utf-8"))
            mappings = {}
            for entry in payload.get("mappings", []):
                button_id = int(entry["buttonId"])
                mapping_payload = bytes(entry["payload"])
                if (
                    len(mapping_payload)
                    != trackpad_modes.ZOTAC_BUTTON_MAPPING_PAYLOAD_SIZE
                ):
                    raise ValueError(
                        f"Unexpected mapping payload length for button 0x{button_id:02x}"
                    )
                mappings[button_id] = mapping_payload
        except Exception as error:
            self.logger.warning(
                f"Failed to load directional trackpad backup mappings: {error}"
            )
            return None

        self._directional_trackpad_backup = dict(mappings)
        return dict(mappings)

    def _store_directional_trackpad_backup(self, mappings):
        serializable = {
            "mappings": [
                {
                    "buttonId": button_id,
                    "payload": list(mapping_payload),
                }
                for button_id, mapping_payload in sorted(mappings.items())
            ]
        }
        backup_path = self._get_directional_trackpad_backup_path()
        backup_path.parent.mkdir(parents=True, exist_ok=True)
        backup_path.write_text(
            json.dumps(serializable, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        self._directional_trackpad_backup = dict(mappings)

    def _clear_directional_trackpad_backup(self):
        backup_path = self._get_directional_trackpad_backup_path()
        if backup_path.exists():
            backup_path.unlink()
        self._directional_trackpad_backup = None

    def _get_runtime_inputplumber_profile_path(self):
        return Path(decky.DECKY_PLUGIN_RUNTIME_DIR) / RUNTIME_INPUTPLUMBER_PROFILE_FILENAME

    def _get_home_button_override_profile_path(self):
        return Path(decky.DECKY_PLUGIN_RUNTIME_DIR) / HOME_BUTTON_OVERRIDE_PROFILE_FILENAME

    def _write_runtime_inputplumber_profile_file(self, profile_yaml):
        return self._write_inputplumber_profile_file(
            RUNTIME_INPUTPLUMBER_PROFILE_FILENAME,
            profile_yaml,
        )

    def _write_home_button_override_profile_file(self, profile_yaml):
        return self._write_inputplumber_profile_file(
            HOME_BUTTON_OVERRIDE_PROFILE_FILENAME,
            profile_yaml,
        )

    def _build_keyboard_mapping_lines(self, indent, name, source_button, target_key):
        return [
            f"{indent}- name: {name}",
            f"{indent}  source_event:",
            f"{indent}    gamepad:",
            f"{indent}      button: {source_button}",
            f"{indent}  target_events:",
            f"{indent}    - keyboard: {target_key}",
        ]

    def _build_gamepad_button_mapping_lines(self, indent, name, source_button, target_button):
        return [
            f"{indent}- name: {name}",
            f"{indent}  source_event:",
            f"{indent}    gamepad:",
            f"{indent}      button: {source_button}",
            f"{indent}  target_events:",
            f"{indent}    - gamepad:",
            f"{indent}        button: {target_button}",
        ]

    def _build_home_button_override_profile_yaml(self, profile_yaml):
        profile_yaml = runtime_profile_utils.remove_gamepad_button_source_mappings(
            profile_yaml,
            {"QuickAccess2", "Keyboard"},
        )

        lines = profile_yaml.splitlines()
        trailing_newline = profile_yaml.endswith("\n")
        mapping_indent = ""
        insert_index = len(lines)

        for index, line in enumerate(lines):
            if line.strip() != "mapping:":
                continue

            mapping_indent = line[: len(line) - len(line.lstrip())]
            insert_index = len(lines)
            for candidate_index in range(index + 1, len(lines)):
                stripped = lines[candidate_index].lstrip()
                indent = lines[candidate_index][: len(lines[candidate_index]) - len(stripped)]
                if (
                    stripped
                    and not stripped.startswith("#")
                    and indent == mapping_indent
                    and not stripped.startswith("-")
                ):
                    insert_index = candidate_index
                    break
            break
        else:
            lines.append("mapping:")
            insert_index = len(lines)

        mapping_lines = self._build_keyboard_mapping_lines(
            runtime_profile_utils.mapping_entry_indent(profile_yaml),
            RUNTIME_PROFILE_HOME_BUTTON_MAPPING_NAME,
            "QuickAccess2",
            "KeyF18",
        )
        lines = lines[:insert_index] + mapping_lines + lines[insert_index:]

        override_yaml = "\n".join(lines)
        if trailing_newline or not override_yaml.endswith("\n"):
            override_yaml = f"{override_yaml}\n"
        return override_yaml

    def _reset_home_button_override_state(self):
        self._home_button_override_active = False
        self._home_button_original_profile_path = None
        self._home_button_original_profile_yaml = None

    def _is_home_button_override_profile_active(self):
        try:
            return self._get_inputplumber_profile_path() == str(
                self._get_home_button_override_profile_path()
            )
        except Exception:
            self._inputplumber_available = False
            return False

    def _ensure_home_button_original_profile(self):
        if self._home_button_original_profile_yaml is not None:
            return True

        profile_path = self._get_inputplumber_profile_path() or None
        if profile_path == str(self._get_home_button_override_profile_path()):
            profile_path = str(self._get_default_inputplumber_profile_path())
            profile_yaml = self.read_text(profile_path)
        else:
            profile_yaml = self._get_inputplumber_profile_yaml()
        self._home_button_original_profile_path = profile_path
        self._home_button_original_profile_yaml = profile_yaml
        return True

    def _load_home_button_override_profile(self):
        if (
            self._home_button_override_active
            and self._is_home_button_override_profile_active()
        ):
            return True

        self._reset_home_button_override_state()
        self._ensure_home_button_original_profile()
        base_profile_yaml = self._home_button_original_profile_yaml or ""
        override_profile_yaml = self._build_home_button_override_profile_yaml(
            base_profile_yaml
        )
        override_profile_path = self._write_home_button_override_profile_file(
            override_profile_yaml
        )
        self._load_inputplumber_profile_path(override_profile_path)
        self._home_button_override_active = True
        return True

    def _restore_home_button_profile(self):
        if not self._home_button_override_active:
            self._reset_home_button_override_state()
            return True

        if self._home_button_original_profile_path:
            self._load_inputplumber_profile_path(
                self._home_button_original_profile_path
            )
        elif self._home_button_original_profile_yaml:
            original_profile_path = self._write_home_button_override_profile_file(
                self._home_button_original_profile_yaml
            )
            self._load_inputplumber_profile_path(original_profile_path)
        else:
            self._load_inputplumber_profile_path(str(self._get_default_inputplumber_profile_path()))

        self._reset_home_button_override_state()
        return True

    def _get_active_per_game_runtime_mappings(self, app_id=None):
        active_app_id = str(app_id or self._active_per_game_app_id or DEFAULT_APP_ID)
        if (
            active_app_id == DEFAULT_APP_ID
            or self._temporary_target_mode != MISSING_GLYPH_FIX_TARGET
            or not self.settings_store.get_per_game_settings_enabled(active_app_id)
            or not self.settings_store.get_button_prompt_fix_enabled(active_app_id)
        ):
            return []

        mappings = []
        m1_target = self.settings_store.get_per_game_m1_remap_target(active_app_id)
        if m1_target != PER_GAME_REMAP_NONE:
            target_button = PER_GAME_REMAP_TARGET_TO_INPUTPLUMBER_BUTTON.get(m1_target)
            if target_button:
                mappings.append(
                    (
                        RUNTIME_PROFILE_M1_MAPPING_NAME,
                        PER_GAME_REMAP_SOURCE_BUTTON_M1,
                        target_button,
                    )
                )

        m2_target = self.settings_store.get_per_game_m2_remap_target(active_app_id)
        if m2_target != PER_GAME_REMAP_NONE:
            target_button = PER_GAME_REMAP_TARGET_TO_INPUTPLUMBER_BUTTON.get(m2_target)
            if target_button:
                mappings.append(
                    (
                        RUNTIME_PROFILE_M2_MAPPING_NAME,
                        PER_GAME_REMAP_SOURCE_BUTTON_M2,
                        target_button,
                    )
                )

        return mappings

    def _build_runtime_input_profile_mapping_lines(self, indent, app_id=None):
        mapping_lines = []

        for name, source_button, target_button in self._get_active_per_game_runtime_mappings(
            app_id
        ):
            mapping_lines.extend(
                self._build_gamepad_button_mapping_lines(
                    indent,
                    name,
                    source_button,
                    target_button,
                )
            )

        return mapping_lines

    def _build_runtime_input_profile_yaml(self, profile_yaml, app_id=None):
        custom_mapping = self.settings_store.get_effective_controller_mapping(app_id or self._active_per_game_app_id)
        if custom_mapping is not None:
            profile_yaml = controller_mappings.input_profile(profile_yaml, custom_mapping)
        lines = profile_yaml.splitlines()
        trailing_newline = profile_yaml.endswith("\n")
        mapping_indent = ""
        insert_index = len(lines)

        for index, line in enumerate(lines):
            if line.strip() != "mapping:":
                continue

            mapping_indent = line[: len(line) - len(line.lstrip())]
            insert_index = len(lines)
            for candidate_index in range(index + 1, len(lines)):
                stripped = lines[candidate_index].lstrip()
                indent = lines[candidate_index][: len(lines[candidate_index]) - len(stripped)]
                if (
                    stripped
                    and not stripped.startswith("#")
                    and indent == mapping_indent
                    and not stripped.startswith("-")
                ):
                    insert_index = candidate_index
                    break
            break
        else:
            lines.append("mapping:")
            insert_index = len(lines)

        mapping_lines = self._build_runtime_input_profile_mapping_lines(
            runtime_profile_utils.mapping_entry_indent(profile_yaml),
            app_id,
        )
        lines = lines[:insert_index] + mapping_lines + lines[insert_index:]

        override_yaml = "\n".join(lines)
        if trailing_newline or not override_yaml.endswith("\n"):
            override_yaml = f"{override_yaml}\n"
        return override_yaml

    def _reset_runtime_input_profile_state(self):
        self._runtime_input_profile_active = False
        self._runtime_input_profile_original_profile_path = None
        self._runtime_input_profile_original_profile_yaml = None

    def _reset_inputplumber_profile_state(self):
        self._reset_home_button_override_state()
        self._reset_runtime_input_profile_state()

    async def _restart_inputplumber_after_managed_device_update(self, reason):
        await self._mapping_runtime.stop()
        try:
            self._stop_trackpad_latch_remapper()
            self._release_zotac_mouse_device()
            self._startup_target_active = False
            self._temporary_target_mode = None
            self._reset_inputplumber_profile_state()
            self._restart_inputplumber()
        except subprocess.CalledProcessError as error:
            detail = (error.stderr or error.stdout or str(error)).strip()
            self.logger.warning(
                f"Failed to restart InputPlumber after {reason}: {detail}"
            )
            return False
        except Exception as error:
            self.logger.warning(
                f"Failed to restart InputPlumber after {reason}: {error}"
            )
            return False

        return await self.wait_for_inputplumber_dbus_silently()

    async def _restart_inputplumber_after_trackpad_source_update(self):
        return await self._restart_inputplumber_after_managed_device_update(
            "trackpad source update"
        )

    async def _restore_deckyzone_runtime_after_inputplumber_restart(self):
        controller_mode_snapshot = await self._reconcile_controller_mode_runtime(
            update_status=True
        )
        if not self._is_controller_mode_snapshot_safe(controller_mode_snapshot):
            return True

        return await self.sync_per_game_target(self._active_per_game_app_id)

    async def _restart_inputplumber_after_gyro_mount_matrix_update(self):
        restarted = await self._restart_inputplumber_after_managed_device_update(
            "gyro mount matrix update"
        )
        if not restarted:
            return False

        return await self._restore_deckyzone_runtime_after_inputplumber_restart()

    async def _sync_directional_trackpad_source_runtime(self, app_id=None):
        try:
            changed = self._sync_directional_trackpad_source_files(app_id)
        except Exception as error:
            self.logger.warning(
                f"Failed to update directional trackpad source files: {error}"
            )
            return False

        if not changed:
            return self._sync_directional_trackpad_button_runtime(app_id)

        if not await self._restart_inputplumber_after_trackpad_source_update():
            return False

        return self._sync_directional_trackpad_button_runtime(app_id)

    async def _disable_directional_trackpad_source_runtime_result(
        self,
        force_restart=False,
        restore_only_with_runtime_state=False,
    ):
        had_runtime_state = False
        try:
            had_runtime_state = self._has_directional_trackpad_runtime_state()
            changed = self._disable_directional_trackpad_source_files()
        except Exception as error:
            message = f"Failed to remove directional trackpad source files: {error}"
            self.logger.warning(
                message
            )
            return self._cleanup_step_result(ok=False, message=message)

        if not changed and not force_restart:
            if restore_only_with_runtime_state and not had_runtime_state:
                return self._cleanup_step_result(
                    ok=True,
                    changed=False,
                    message="No directional trackpad runtime state; skipped HID restore.",
                )
            restored = self._restore_directional_trackpad_button_mappings()
            return self._cleanup_step_result(
                ok=restored,
                changed=False,
                message="" if restored else "Failed to restore trackpad mappings.",
            )

        if not await self._restart_inputplumber_after_trackpad_source_update():
            return self._cleanup_step_result(
                ok=False,
                changed=changed or force_restart,
                message="Failed to restart InputPlumber after trackpad cleanup.",
            )

        restored = self._restore_directional_trackpad_button_mappings()
        return self._cleanup_step_result(
            ok=restored,
            changed=changed or force_restart,
            message="" if restored else "Failed to restore trackpad mappings.",
        )

    async def _disable_directional_trackpad_source_runtime(self, force_restart=False):
        result = await self._disable_directional_trackpad_source_runtime_result(
            force_restart=force_restart
        )
        return result["ok"]

    def _sync_directional_trackpad_button_runtime(self, app_id=None):
        if self.settings_store.get_effective_controller_mapping(app_id or self._active_per_game_app_id) is not None:
            return True
        if self._should_enable_directional_trackpads(app_id):
            return self._apply_directional_trackpad_button_mappings()

        if self._should_enable_mouse_drag_fix_trackpads(app_id):
            return self._apply_mouse_drag_fix_trackpad_button_mappings()

        return self._restore_directional_trackpad_button_mappings()

    def _should_enable_runtime_input_profile(self, app_id=None):
        return bool(self._get_active_per_game_runtime_mappings(app_id)) or self.settings_store.get_effective_controller_mapping(app_id or self._active_per_game_app_id) is not None

    def _ensure_runtime_input_profile_original_profile(self):
        if self._runtime_input_profile_original_profile_yaml is not None:
            return True

        profile_path = self._get_inputplumber_profile_path() or None
        if profile_path in {
            str(self._get_runtime_inputplumber_profile_path()),
            str(self._get_home_button_override_profile_path()),
        }:
            profile_path = str(self._get_default_inputplumber_profile_path())
            profile_yaml = self.read_text(profile_path)
        else:
            profile_yaml = self._get_inputplumber_profile_yaml()
        self._runtime_input_profile_original_profile_path = profile_path
        self._runtime_input_profile_original_profile_yaml = profile_yaml
        return True

    def _load_runtime_input_profile(self, app_id=None):
        self._ensure_runtime_input_profile_original_profile()
        base_profile_yaml = self._runtime_input_profile_original_profile_yaml or ""
        override_profile_yaml = self._build_runtime_input_profile_yaml(
            base_profile_yaml,
            app_id,
        )
        override_profile_path = self._write_runtime_inputplumber_profile_file(
            override_profile_yaml
        )
        self._load_inputplumber_profile_path(override_profile_path)
        self._runtime_input_profile_active = True
        return True

    def _restore_runtime_input_profile(self):
        if not self._runtime_input_profile_active:
            self._reset_runtime_input_profile_state()
            return True

        if self._runtime_input_profile_original_profile_path:
            self._load_inputplumber_profile_path(
                self._runtime_input_profile_original_profile_path
            )
        elif self._runtime_input_profile_original_profile_yaml:
            original_profile_path = self._write_runtime_inputplumber_profile_file(
                self._runtime_input_profile_original_profile_yaml
            )
            self._load_inputplumber_profile_path(original_profile_path)
        else:
            self._load_inputplumber_profile_path(str(self._get_default_inputplumber_profile_path()))

        self._reset_runtime_input_profile_state()
        return True

    def _sync_runtime_input_profile_state(self, app_id=None):
        try:
            if self._should_enable_runtime_input_profile(app_id):
                return self._load_runtime_input_profile(app_id)

            return self._restore_runtime_input_profile()
        except Exception as error:
            self.logger.warning(f"Failed to sync runtime InputPlumber profile: {error}")
            try:
                self._restore_runtime_input_profile()
            except Exception as restore_error:
                self.logger.warning(
                    f"Failed to restore runtime InputPlumber profile after error: {restore_error}"
                )
            return False

    def _sanitize_deckyzone_inputplumber_profile_yaml(self, profile_yaml):
        return runtime_profile_utils.remove_mapping_names(
            profile_yaml,
            {
                RUNTIME_PROFILE_HOME_BUTTON_MAPPING_NAME,
                RUNTIME_PROFILE_M1_MAPPING_NAME,
                RUNTIME_PROFILE_M2_MAPPING_NAME,
            },
        )

    def _restore_or_sanitize_inputplumber_profiles_for_reset(self):
        if not self.probe_inputplumber_available():
            return {
                "ok": True,
                "changed": False,
                "message": "InputPlumber unavailable; skipped live profile restore.",
            }

        changed = False
        if self._home_button_override_active:
            self._restore_home_button_profile()
            changed = True

        if self._runtime_input_profile_active:
            self._restore_runtime_input_profile()
            changed = True

        current_profile_path = self._get_inputplumber_profile_path() or ""
        managed_profile_paths = {
            str(self._get_runtime_inputplumber_profile_path()),
            str(self._get_home_button_override_profile_path()),
        }

        if current_profile_path in managed_profile_paths:
            self._load_inputplumber_profile_path(str(self._get_default_inputplumber_profile_path()))
            changed = True
        else:
            current_profile_yaml = self._get_inputplumber_profile_yaml()
            sanitized_profile_yaml = self._sanitize_deckyzone_inputplumber_profile_yaml(
                current_profile_yaml
            )
            if sanitized_profile_yaml != current_profile_yaml:
                self._load_inputplumber_profile_from_yaml(sanitized_profile_yaml)
                changed = True

        self._reset_inputplumber_profile_state()
        return {"ok": True, "changed": changed, "message": ""}

    def set_per_game_m1_remap_target(self, app_id, target):
        if app_id in (None, "", DEFAULT_APP_ID):
            return self._current_settings()

        if target != PER_GAME_REMAP_NONE and not self.probe_inputplumber_available():
            return self._current_settings()

        self.settings_store.set_per_game_m1_remap_target(app_id, target)
        return self._current_settings()

    def set_per_game_m2_remap_target(self, app_id, target):
        if app_id in (None, "", DEFAULT_APP_ID):
            return self._current_settings()

        if target != PER_GAME_REMAP_NONE and not self.probe_inputplumber_available():
            return self._current_settings()

        self.settings_store.set_per_game_m2_remap_target(app_id, target)
        return self._current_settings()

    def _get_zotac_mouse_candidate_paths(self):
        input_class_path = Path("/sys/class/input")
        if not input_class_path.exists():
            return []

        return sorted(
            f"/dev/input/{path.name}"
            for path in input_class_path.glob("event*")
        )

    def _read_input_device_name(self, device_path):
        event_name = Path(device_path).name
        return self.read_text(f"/sys/class/input/{event_name}/device/name")

    def _resolve_input_device_path_by_name(self, target_device_name):
        for candidate_path in self._get_zotac_mouse_candidate_paths():
            try:
                device_name = self._read_input_device_name(candidate_path)
            except Exception:
                continue

            if device_name == target_device_name:
                return candidate_path

        return None

    def _resolve_input_device_path_by_match(self, match_device_name):
        for candidate_path in self._get_zotac_mouse_candidate_paths():
            try:
                device_name = self._read_input_device_name(candidate_path)
            except Exception:
                continue

            if match_device_name(device_name):
                return candidate_path

        return None

    def _resolve_zotac_mouse_device_path(self):
        return self._resolve_input_device_path_by_name(ZOTAC_MOUSE_DEVICE_NAME)

    def _resolve_zotac_keyboard_device_path(self):
        return self._resolve_input_device_path_by_name(ZOTAC_KEYBOARD_DEVICE_NAME)

    def _resolve_zotac_dials_device_path(self):
        return self._resolve_input_device_path_by_name(ZOTAC_DIALS_DEVICE_NAME)

    def _open_event_device(self, device_path):
        return os.open(device_path, os.O_RDONLY)

    def _open_nonblocking_event_device(self, device_path):
        return os.open(device_path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0))

    def _close_event_device(self, fd):
        os.close(fd)

    def _resolve_inputplumber_keyboard_device_path(self):
        return self._resolve_input_device_path_by_name(INPUTPLUMBER_KEYBOARD_DEVICE_NAME)

    def _resolve_startup_gamepad_device_path(self):
        return self._resolve_controller_target_gamepad_device_path(STARTUP_MODE)

    async def _wait_for_resolved_input_device_path(
        self,
        resolve_device_path,
        timeout=inputplumber_target_sync.TARGET_SETTLE_TIMEOUT_SECONDS,
        interval=inputplumber_target_sync.TARGET_SETTLE_POLL_INTERVAL_SECONDS,
    ):
        elapsed = 0.0

        while elapsed < timeout:
            try:
                if resolve_device_path():
                    return True
            except Exception:
                pass

            await self.sleep(interval)
            elapsed += interval

        return False

    async def _wait_for_inputplumber_target_devices(
        self,
        expected_count,
        require_keyboard_device=True,
        timeout=inputplumber_target_sync.TARGET_SETTLE_TIMEOUT_SECONDS,
        interval=inputplumber_target_sync.TARGET_SETTLE_POLL_INTERVAL_SECONDS,
    ):
        return await inputplumber_target_sync.wait_for_target_devices(
            get_target_device_paths=self._get_inputplumber_target_device_paths,
            resolve_keyboard_device_path=self._resolve_inputplumber_keyboard_device_path,
            mark_unavailable=lambda: setattr(self, "_inputplumber_available", False),
            sleep=self.sleep,
            expected_count=expected_count,
            require_keyboard_device=require_keyboard_device,
            timeout=timeout,
            interval=interval,
        )

    async def _apply_target_devices_with_retries(
        self,
        target_mode,
        include_keyboard=True,
        include_mouse=True,
    ):
        return await inputplumber_target_sync.apply_target_devices_with_retries(
            apply_target_devices=self._apply_target_devices,
            wait_for_target_devices_fn=self._wait_for_inputplumber_target_devices,
            sleep=self.sleep,
            target_mode=target_mode,
            include_keyboard=include_keyboard,
            include_mouse=include_mouse,
        )

    async def _apply_verified_startup_target(self):
        if not await self._apply_target_devices_with_retries(
            STARTUP_MODE,
            include_mouse=self._should_include_mouse_target(),
        ):
            self._restart_inputplumber()
            self._startup_target_active = False
            return "InputPlumber target devices did not settle after retries."

        # The D-Bus object may precede the kernel device, including UHID targets
        # that Steam reads through hidraw without creating an evdev gamepad.
        if not await self._wait_for_resolved_input_device_path(
            self._resolve_startup_gamepad_device_path
        ):
            self._restart_inputplumber()
            self._startup_target_active = False
            return (
                "InputPlumber target gamepad device did not appear. "
                "Accepted names: "
                f"{controller_targets.describe_startup_target_gamepad_names()}."
            )

        self._startup_target_active = True
        return None

    def _is_runtime_input_profile_active(self):
        try:
            return self._get_inputplumber_profile_path() == str(
                self._get_runtime_inputplumber_profile_path()
            )
        except Exception:
            self._inputplumber_available = False
            return False

    def _is_runtime_input_profile_effective(self):
        if not self._should_enable_runtime_input_profile(self._active_per_game_app_id):
            return True

        if self._is_runtime_input_profile_active():
            return True

        return (
            self._is_home_button_override_profile_active()
            and self._home_button_original_profile_path
            == str(self._get_runtime_inputplumber_profile_path())
        )

    def _is_startup_runtime_ready(self):
        try:
            target_paths = self._get_inputplumber_target_device_paths()
        except Exception:
            self._inputplumber_available = False
            return False

        if len(target_paths) < len(
            controller_targets.build_target_devices(
                STARTUP_MODE,
                include_mouse=self._should_include_mouse_target(),
            )
        ):
            return False

        if not self._resolve_startup_gamepad_device_path():
            return False

        if not self._resolve_inputplumber_keyboard_device_path():
            return False

        if not self._is_runtime_input_profile_effective():
            return False

        if (
            self._should_enable_home_button_navigation()
            and not self._is_home_button_override_profile_active()
        ):
            return False

        return True

    async def _wait_for_startup_runtime_ready(
        self,
        timeout=STARTUP_RUNTIME_READY_TIMEOUT_SECONDS,
        interval=STARTUP_RUNTIME_READY_POLL_INTERVAL_SECONDS,
    ):
        elapsed = 0.0

        while elapsed < timeout:
            if self._is_startup_runtime_ready():
                return True

            await self.sleep(interval)
            elapsed += interval

        return False

    async def _reset_startup_runtime_attempt(self):
        self._startup_target_active = False
        self._temporary_target_mode = None
        self._stop_trackpad_latch_remapper()
        self._release_zotac_mouse_device()
        await self._sync_brightness_dial_fixer_state()
        await self._sync_home_button_navigation_state()

    async def _apply_startup_runtime_once(self, sync_mappings=True):
        await self._mapping_runtime.stop()
        if self.settings_store.get_effective_controller_mapping(self._active_per_game_app_id) is not None and self._has_directional_trackpad_backup():
            if not self._restore_directional_trackpad_button_mappings():
                return "Previous trackpad mappings could not be restored."
        if not await self._sync_directional_trackpad_source_runtime(
            self._active_per_game_app_id
        ):
            return "Directional trackpad source state did not apply."

        detail = await self._apply_verified_startup_target()
        if detail is not None:
            return detail

        self._temporary_target_mode = None
        trackpad_result = self._sync_trackpad_suppression_state()
        brightness_result = await self._sync_brightness_dial_fixer_state()
        rumble_result = await self._sync_rumble_state(self._active_per_game_app_id)
        profile_result = await self._sync_home_button_navigation_state()

        if not trackpad_result:
            return "Trackpad suppression state did not apply."

        if not brightness_result:
            return "Brightness dial listener did not activate."

        if not rumble_result:
            return "Rumble state did not apply."

        if not profile_result:
            return "Home button runtime profile did not activate."

        if not await self._wait_for_startup_runtime_ready():
            return "Startup runtime did not reach keyboard/profile-ready state."

        if sync_mappings:
            await self._sync_controller_mapping_runtime(
                self.settings_store.get_effective_controller_mapping(
                    self._active_per_game_app_id
                )
            )
            if not self._sync_trackpad_latch_remapper_state(self._active_per_game_app_id):
                return "Trackpad latch remapper did not activate."
        return None

    async def _apply_startup_runtime_with_retries(self, sync_mappings=True):
        async def run_attempt():
            detail = await self._apply_startup_runtime_once(
                sync_mappings=sync_mappings
            )
            if detail is not None:
                await self._reset_startup_runtime_attempt()
            return detail

        return await inputplumber_target_sync.retry_detail_until_clear(
            run_attempt,
            self.sleep,
            attempts=STARTUP_APPLY_ATTEMPTS,
            backoff=STARTUP_APPLY_BACKOFF_SECONDS,
        )

    def _read_input_event_from_fd(self, fd):
        raw_event = os.read(fd, ctypes.sizeof(_InputEvent))
        if len(raw_event) != ctypes.sizeof(_InputEvent):
            raise OSError("Incomplete input event read.")
        return _InputEvent.from_buffer_copy(raw_event)

    async def _cancel_task(self, task, timeout=None):
        if task is None or task.done():
            return True

        task.cancel()
        if timeout is None:
            try:
                await task
            except asyncio.CancelledError:
                pass
            except Exception as error:
                self.logger.warning(f"Task cleanup failed: {error}")
                return False
            return True

        done, pending = await asyncio.wait({task}, timeout=timeout)
        if pending:
            return False

        completed_task = next(iter(done))
        try:
            completed_task.result()
        except asyncio.CancelledError:
            pass
        except Exception as error:
            self.logger.warning(f"Task cleanup failed: {error}")
            return False
        return True

    def _get_brightness_dial_direction(self, event):
        if event.type == EV_REL:
            # The Zotac source dials device emits the right dial as REL_WHEEL
            # and the left dial as REL_HWHEEL. Only the right dial drives
            # brightness changes in DeckyZone.
            if event.code != REL_WHEEL or event.value == 0:
                return None
            return "up" if event.value > 0 else "down"

        if event.type != EV_KEY or event.value != 1:
            return None

        if event.code == KEY_BRIGHTNESSUP:
            return "up"
        if event.code == KEY_BRIGHTNESSDOWN:
            return "down"
        return None

    async def _handle_brightness_dial_input_event(self, event):
        direction = self._get_brightness_dial_direction(event)
        if not direction:
            return False

        try:
            await decky.emit("brightness_dial_input", direction)
            return True
        except Exception as error:
            self.logger.warning(f"Failed to emit brightness dial input: {error}")
            return False

    def _is_home_short_press(self, event):
        return (
            event.type == EV_KEY
            and event.value == 1
            and event.code == KEY_HOME_SHORT_PRESS
        )

    async def _handle_home_button_input_event(self, event):
        if not self._is_home_short_press(event):
            return False

        try:
            await decky.emit("zotac_home_short_pressed")
            return True
        except Exception as error:
            self.logger.warning(f"Failed to emit Home short press: {error}")
            return False

    async def _home_button_loop(self):
        while self._home_button_running:
            device_path = self._resolve_inputplumber_keyboard_device_path()
            self._home_button_device_path = device_path

            if not device_path:
                await self.sleep(DEFAULT_HOME_BUTTON_RETRY_INTERVAL_SECONDS)
                continue

            fd = None
            try:
                fd = self._open_nonblocking_event_device(device_path)
                while self._home_button_running:
                    try:
                        event = self._read_input_event_from_fd(fd)
                    except BlockingIOError:
                        await self.sleep(DEFAULT_HOME_BUTTON_POLL_INTERVAL_SECONDS)
                        continue
                    except OSError as error:
                        if error.errno in (errno.EAGAIN, errno.EWOULDBLOCK):
                            await self.sleep(DEFAULT_HOME_BUTTON_POLL_INTERVAL_SECONDS)
                            continue
                        raise

                    await self._handle_home_button_input_event(event)
            except asyncio.CancelledError:
                raise
            except Exception as error:
                self.logger.warning(
                    f"Home button listener lost InputPlumber Keyboard device: {error}"
                )
            finally:
                if fd is not None:
                    try:
                        self._close_event_device(fd)
                    except Exception:
                        pass
                self._home_button_device_path = None

            if self._home_button_running:
                await self.sleep(DEFAULT_HOME_BUTTON_RETRY_INTERVAL_SECONDS)

    async def start_home_button_listener(self):
        if not self._is_linux_platform():
            return False

        if self._home_button_task and not self._home_button_task.done():
            return True

        self._home_button_running = True
        self._home_button_task = asyncio.create_task(self._home_button_loop())
        return True

    async def _stop_home_button_listener(self, timeout=None):
        self._home_button_running = False

        if self._home_button_task and not self._home_button_task.done():
            stopped = await self._cancel_task(self._home_button_task, timeout=timeout)
            if not stopped:
                return False

        self._home_button_task = None
        self._home_button_device_path = None
        return True

    async def stop_home_button_listener(self):
        return await self._stop_home_button_listener()

    async def stop_home_button_listener_for_unload(self):
        changed = self._home_button_task is not None and not self._home_button_task.done()
        self._home_button_running = False
        self._home_button_task = None
        self._home_button_device_path = None
        return self._cleanup_step_result(
            ok=True,
            changed=changed,
            message=(
                ""
                if not changed
                else "Home button listener stop requested without waiting."
            ),
        )

    async def _enable_home_button_navigation(self):
        try:
            await self.start_home_button_listener()
            return True
        except Exception as error:
            self.logger.warning(f"Failed to enable Home button navigation: {error}")
            try:
                await self.stop_home_button_listener()
            except Exception:
                pass
            return False

    async def _disable_home_button_navigation(self):
        try:
            await self.stop_home_button_listener()
            return True
        except Exception as error:
            self.logger.warning(f"Failed to disable Home button navigation: {error}")
            return False

    def _should_enable_home_button_navigation(self):
        action = self.settings_store.get_home_button_action(self._active_per_game_app_id)
        return action == "steam_home" and (
            self._startup_target_active
            or self._temporary_target_mode == MISSING_GLYPH_FIX_TARGET
        )

    async def _sync_home_button_navigation_state(self):
        try:
            self._restore_home_button_profile()
        except Exception as error:
            self.logger.warning(f"Failed to restore Home button profile: {error}")
            return False
        base_profile_result = self._sync_runtime_input_profile_state(
            self._active_per_game_app_id
        )
        if not base_profile_result:
            return False

        if self._should_enable_home_button_navigation():
            listener_result = await self._enable_home_button_navigation()
            if not listener_result:
                return False

            try:
                return self._load_home_button_override_profile()
            except Exception as error:
                self.logger.warning(
                    f"Failed to activate Home button override profile: {error}"
                )
                try:
                    await self.stop_home_button_listener()
                except Exception:
                    pass
                try:
                    self._restore_home_button_profile()
                except Exception as restore_error:
                    self.logger.warning(
                        "Failed to restore Home button override profile after error: "
                        f"{restore_error}"
                    )
                return False

        listener_result = await self._disable_home_button_navigation()
        if not listener_result:
            return False

        try:
            return self._restore_home_button_profile()
        except Exception as error:
            self.logger.warning(
                f"Failed to restore Home button override profile: {error}"
            )
            return False

    async def sync_home_button_navigation_state(self):
        return await self._sync_home_button_navigation_state()

    def _should_enable_brightness_dial_fixer(self):
        profile = self.settings_store.get_effective_controller_mapping(self._active_per_game_app_id)
        return profile is None and (
            self._startup_target_active
            or self._temporary_target_mode == MISSING_GLYPH_FIX_TARGET
        )

    async def _sync_brightness_dial_fixer_state(self):
        if self._should_enable_brightness_dial_fixer():
            return await self.start_brightness_dial_fixer()

        return await self.stop_brightness_dial_fixer()

    async def sync_brightness_dial_fixer_state(self):
        return await self._sync_brightness_dial_fixer_state()

    async def _sync_rumble_state(self, app_id=None):
        effective_enabled = self._get_effective_rumble_enabled(app_id)

        if not effective_enabled:
            await self.stop_rumble_fixer()
            self._rumble_available = bool(self.probe_rumble_available())
            return True

        device_path = self._resolve_rumble_device_path()
        if not self._validate_rumble_device_path(device_path):
            self._rumble_device_path = None
            self._rumble_available = False
            await self.stop_rumble_fixer()
            return True

        self._rumble_device_path = device_path
        self._rumble_available = True

        if self._rumble_task and not self._rumble_task.done():
            return bool(await self._apply_rumble_gain_once(device_path, app_id=app_id))

        return bool(await self.start_rumble_fixer(app_id))

    def _sync_trackpad_suppression_state(self, app_id=None):
        if self.settings_store.get_effective_controller_mapping(app_id or self._active_per_game_app_id) is not None:
            return self._release_zotac_mouse_device()
        if self._should_disable_trackpads(app_id) or self._should_enable_directional_trackpads(app_id):
            if not self._stop_trackpad_latch_remapper()["ok"]:
                return False
            return self._grab_zotac_mouse_device()

        return self._release_zotac_mouse_device()

    def _set_event_device_grab(self, fd, grabbed):
        self._ioctl(fd, EVIOCGRAB, ctypes.c_int(1 if grabbed else 0))

    def _grab_zotac_mouse_device(self):
        if self._zotac_mouse_device_fd is not None:
            return True

        device_path = self._resolve_zotac_mouse_device_path()
        if not device_path:
            self.logger.warning("Unable to locate Zotac mouse input device for trackpad suppression.")
            return False

        fd = None
        try:
            fd = self._open_event_device(device_path)
            for attempt in range(20):
                try:
                    self._set_event_device_grab(fd, True)
                    break
                except OSError as error:
                    if error.errno != errno.EBUSY or attempt == 19:
                        raise
                    time.sleep(0.03)
            self._zotac_mouse_device_fd = fd
            self._zotac_mouse_device_path = device_path
            return True
        except Exception as error:
            if fd is not None:
                try:
                    self._close_event_device(fd)
                except Exception:
                    pass
            self.logger.warning(f"Failed to grab Zotac mouse input device: {error}")
            return False

    def _release_zotac_mouse_device(self):
        fd = self._zotac_mouse_device_fd
        if fd is None:
            return True

        released = True
        try:
            self._set_event_device_grab(fd, False)
        except Exception as error:
            self.logger.warning(f"Failed to release Zotac mouse input device: {error}")
            released = False
        finally:
            try:
                self._close_event_device(fd)
            except Exception:
                pass
            self._zotac_mouse_device_fd = None
            self._zotac_mouse_device_path = None

        return released

    def _restart_inputplumber(self):
        self.command_runner(
            self._systemctl_args("restart", "inputplumber"),
            check=True,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=self.get_env(),
        )
        self._inputplumber_available = True

    def get_controller_mapping(self, app_id="0"):
        return self.settings_store.get_controller_mapping(app_id)

    async def set_controller_mapping(self, app_id, profile, enabled=True):
        app_id = controller_mappings.app_id(app_id)
        profile = controller_mappings.validate(profile) if profile is not None else None
        async with self._mapping_save_lock:
            if app_id == DEFAULT_APP_ID and profile is not None and "buttons" not in profile:
                profile["buttons"] = self.get_controller_mapping(app_id)["profile"]["buttons"]
            if not self.is_supported_device() or not self.probe_inputplumber_available():
                raise RuntimeError("Controller mappings require a ZONE with InputPlumber.")
            if not self._is_controller_mode_snapshot_safe(self._get_controller_mode_snapshot()):
                raise RuntimeError("Switch the controller to Gamepad mode first.")
            previous = (
                self.settings_store._read_settings().get("controllerMapping")
                if app_id == DEFAULT_APP_ID
                else self.settings_store.snapshot_game_settings(app_id)
            )
            try:
                self.settings_store.set_controller_mapping(app_id, profile, enabled)
                if not await self.sync_per_game_target(None, settings_app_id=app_id):
                    raise RuntimeError("Controller mappings did not apply.")
            except (Exception, asyncio.CancelledError):
                if app_id == DEFAULT_APP_ID:
                    self.settings_store.set_controller_mapping(app_id, previous)
                else:
                    self.settings_store.restore_game_settings(app_id, previous)
                try:
                    await self.sync_per_game_target(None, settings_app_id=app_id)
                except Exception as error:
                    self.logger.error(f"Mapping rollback failed: {error}")
                raise
            return {**self.get_controller_mapping(app_id), "settings": self._current_settings()}

    async def _save_game_controller_settings(self, app_id, save):
        async with self._mapping_save_lock:
            previous = self.settings_store.snapshot_game_settings(app_id)
            try:
                save()
                if (
                    self.settings_store.snapshot_game_settings(app_id) == previous
                    and not self._trackpad_latch_remapper_needs_recovery(
                        app_id, ignore_backoff=True
                    )
                ):
                    return self._current_settings()
                if not await self.sync_per_game_target(None, settings_app_id=app_id):
                    raise RuntimeError("Game controller settings did not apply.")
            except (Exception, asyncio.CancelledError):
                self.settings_store.restore_game_settings(app_id, previous)
                try:
                    if not await self.sync_per_game_target(None, settings_app_id=app_id):
                        self.logger.error("Game settings rollback did not apply.")
                except Exception as error:
                    self.logger.error(f"Game settings rollback failed: {error}")
                raise
            return self._current_settings()

    async def update_game_controller_settings(self, app_id, patch):
        app_id = self.settings_store.validate_game_settings_app_id(app_id)
        patch = self.settings_store.validate_game_controller_settings_patch(patch)
        return await self._save_game_controller_settings(
            app_id,
            lambda: self.settings_store.update_game_controller_settings(app_id, patch),
        )

    async def remove_game_settings(self, app_id):
        app_id = self.settings_store.validate_game_settings_app_id(app_id)
        return await self._save_game_controller_settings(
            app_id, lambda: self.settings_store.remove_game_settings(app_id)
        )

    def set_per_game_settings_enabled(self, app_id, enabled):
        if app_id in (None, "", DEFAULT_APP_ID):
            return self._current_settings()

        if enabled and not self.probe_inputplumber_available():
            return self._current_settings()

        self.settings_store.set_per_game_settings_enabled(app_id, enabled)
        return self._current_settings()

    def set_button_prompt_fix_enabled(self, app_id, enabled):
        if app_id in (None, "", DEFAULT_APP_ID):
            return self._current_settings()

        if enabled and not self.probe_inputplumber_available():
            return self._current_settings()

        self.settings_store.set_button_prompt_fix_enabled(app_id, enabled)
        return self._current_settings()

    def set_per_game_trackpads_disabled(self, app_id, disabled):
        if app_id in (None, "", DEFAULT_APP_ID):
            return self._current_settings()

        if disabled and not self.probe_inputplumber_available():
            return self._current_settings()

        self.settings_store.set_per_game_trackpads_disabled(app_id, disabled)
        return self._current_settings()

    async def _save_per_game_trackpad_mode(self, app_id, mode):
        if app_id in (None, "", DEFAULT_APP_ID):
            return self._current_settings()

        normalized_mode = trackpad_modes.normalize_trackpad_mode(mode)
        if (
            normalized_mode != trackpad_modes.TRACKPAD_MODE_DEFAULT
            and not self.probe_inputplumber_available()
        ):
            return self._current_settings()

        if not (
            self._startup_target_active
            or self._temporary_target_mode == MISSING_GLYPH_FIX_TARGET
        ):
            self.settings_store.set_per_game_trackpad_mode(app_id, normalized_mode)
            return self._current_settings()

        return await self._save_game_controller_settings(
            str(app_id),
            lambda: self.settings_store.set_per_game_trackpad_mode(
                app_id, normalized_mode
            ),
        )

    async def _save_global_trackpad_mode(self, mode):
        normalized_mode = trackpad_modes.normalize_trackpad_mode(mode)
        if (
            normalized_mode != trackpad_modes.TRACKPAD_MODE_DEFAULT
            and not self.probe_inputplumber_available()
        ):
            return self._current_settings()

        if not (
            self._startup_target_active
            or self._temporary_target_mode == MISSING_GLYPH_FIX_TARGET
        ):
            self.settings_store.set_trackpad_mode(normalized_mode)
            return self._current_settings()

        async with self._mapping_save_lock:
            previous_mode = self.settings_store.get_trackpad_mode()
            previous_mapping = controller_mappings.normalize(
                self.settings_store._read_settings().get("controllerMapping")
            )
            try:
                self.settings_store.set_trackpad_mode(normalized_mode)
                current_mapping = controller_mappings.normalize(
                    self.settings_store._read_settings().get("controllerMapping")
                )
                if (
                    self.settings_store.get_trackpad_mode() == previous_mode
                    and current_mapping == previous_mapping
                    and not self._trackpad_latch_remapper_needs_recovery(
                        DEFAULT_APP_ID, ignore_backoff=True
                    )
                ):
                    return self._current_settings()
                if not await self.sync_per_game_target(
                    None, settings_app_id=DEFAULT_APP_ID
                ):
                    raise RuntimeError("Trackpad mode did not apply.")
            except (Exception, asyncio.CancelledError):
                self.settings_store.set_trackpad_mode(previous_mode)
                self.settings_store.set_controller_mapping(
                    DEFAULT_APP_ID, previous_mapping
                )
                try:
                    await self.sync_per_game_target(
                        None, settings_app_id=DEFAULT_APP_ID
                    )
                except Exception as error:
                    self.logger.error(f"Trackpad mode rollback failed: {error}")
                raise
            return self._current_settings()

    def set_per_game_trackpad_mode(self, app_id, mode):
        if app_id in (None, "", DEFAULT_APP_ID):
            return self._current_settings()

        normalized_mode = trackpad_modes.normalize_trackpad_mode(mode)
        if (
            normalized_mode != trackpad_modes.TRACKPAD_MODE_DEFAULT
            and not self.probe_inputplumber_available()
        ):
            return self._current_settings()

        self.settings_store.set_per_game_trackpad_mode(app_id, normalized_mode)
        return self._current_settings()

    async def set_per_game_rumble_enabled(self, app_id, enabled):
        if app_id in (None, "", DEFAULT_APP_ID):
            return self._current_settings()

        self.settings_store.set_per_game_rumble_enabled(app_id, enabled)
        if str(app_id) == str(self._active_per_game_app_id):
            await self._sync_rumble_state(app_id)
        return self._current_settings()

    async def set_per_game_rumble_intensity(self, app_id, intensity):
        if app_id in (None, "", DEFAULT_APP_ID):
            return self._current_settings()

        intensity = max(0, min(100, int(intensity)))
        self.settings_store.set_per_game_rumble_intensity(app_id, intensity)
        if str(app_id) == str(self._active_per_game_app_id):
            await self._sync_rumble_state(app_id)
        return self._current_settings()

    async def _sync_controller_mapping_runtime(self, profile):
        try:
            return await self._mapping_runtime.sync(profile)
        except Exception:
            self._restore_runtime_input_profile()
            raise

    async def get_inputplumber_update_status(self, check_latest=False):
        if not isinstance(check_latest, bool):
            raise ValueError("The update check flag must be a boolean.")
        return await asyncio.to_thread(
            self.inputplumber_updater.get_status,
            check_latest=check_latest,
        )

    async def _pause_inputplumber_update_runtime(self, restore_profile=True):
        await self._mapping_runtime.stop()
        if restore_profile and self.probe_inputplumber_available():
            await self._prepare_controller_profile_reapply()
            return
        for stop in (
            self.stop_brightness_dial_fixer,
            self.stop_home_button_listener,
            self.stop_rumble_fixer,
        ):
            if not await stop():
                raise RuntimeError("Could not pause the controller listeners.")
        if not self._stop_trackpad_latch_remapper()["ok"] or not self._release_zotac_mouse_device():
            raise RuntimeError("Could not release the trackpad input device.")
        self._reset_inputplumber_profile_state()
        self._startup_target_active = False
        self._temporary_target_mode = None

    async def _recover_inputplumber_update_runtime(self):
        if not await self.wait_for_inputplumber_dbus_silently():
            raise RuntimeError("InputPlumber did not become available after restart.")
        snapshot = self._get_controller_mode_snapshot()
        if snapshot.get("mode") == ZOTAC_CONTROLLER_MODE_DESKTOP:
            await self._reconcile_controller_mode_runtime(snapshot)
            return
        if not await self.sync_per_game_target(
            None, settings_app_id=DEFAULT_APP_ID, force=True
        ):
            raise RuntimeError("Controller settings did not recover after restart.")

    async def prepare_inputplumber_update(self, restore=False, expected_version=None):
        if not isinstance(restore, bool):
            raise ValueError("The restore flag must be a boolean.")
        if not self.is_supported_device():
            raise RuntimeError("InputPlumber updates require a Zotac Zone.")
        before = await self.get_inputplumber_update_status()
        if not before["supported"]:
            raise RuntimeError("This updater is available only on SteamOS.")
        if restore:
            if not before["canRestore"]:
                raise RuntimeError("There is no DeckyZone InputPlumber update to restore.")
            version = None
        else:
            if not before["available"]:
                raise RuntimeError(before["message"] or "InputPlumber cannot be updated.")
            if not isinstance(expected_version, str) or not expected_version:
                raise ValueError("Check for an update before installing it.")
            # Download, validate and execute only --version before input is paused.
            version = await asyncio.to_thread(
                self.inputplumber_updater.prepare_latest, expected_version
            )

        return version

    async def apply_inputplumber_update(self, version, restore=False):
        monitor_was_running = self._controller_mode_monitor_running
        await self.stop_controller_mode_monitor()
        change = None
        operation_error = None
        try:
            async with self._mapping_save_lock:
                try:
                    async with self._mapping_sync_lock:
                        await self._pause_inputplumber_update_runtime()
                        change = await asyncio.to_thread(
                            self.inputplumber_updater.switch, version
                        )
                    await self._recover_inputplumber_update_runtime()
                except Exception as error:
                    operation_error = str(error).strip() or type(error).__name__
                    if change is not None:
                        try:
                            async with self._mapping_sync_lock:
                                await self._pause_inputplumber_update_runtime(
                                    restore_profile=False
                                )
                                await asyncio.to_thread(
                                    self.inputplumber_updater.rollback, change
                                )
                        except Exception as rollback_error:
                            operation_error += f" Rollback failed: {rollback_error}"
                    try:
                        await self._recover_inputplumber_update_runtime()
                    except Exception as recovery_error:
                        operation_error += f" Controller recovery failed: {recovery_error}"
        finally:
            if monitor_was_running:
                await self.start_controller_mode_monitor()

        if operation_error:
            self.logger.warning(f"InputPlumber update failed: {operation_error}")
            self._set_status("failed", f"InputPlumber update failed: {operation_error}")
        else:
            self._set_status(
                "applied",
                "SteamOS InputPlumber restored." if restore else "InputPlumber updated.",
            )
        return {
            "ok": operation_error is None,
            "status": self.get_status(),
            "settings": self.get_settings(),
            "update": await self.get_inputplumber_update_status(),
        }

    async def reapply_controller_profile(self):
        async with self._mapping_save_lock:
            try:
                applied = await self.sync_per_game_target(
                    None,
                    settings_app_id=DEFAULT_APP_ID,
                    force=True,
                )
                if not applied:
                    raise RuntimeError("Controller profile did not apply.")
            except Exception as error:
                detail = str(error).strip() or type(error).__name__
                self.logger.warning(f"Failed to reapply controller profile: {detail}")
                self._set_status("failed", f"Failed to reapply controller profile: {detail}")
                applied = False
            else:
                self._set_status("applied", "Controller profile reapplied.")

            return {
                "ok": applied,
                "status": self.get_status(),
                "settings": self.get_settings(),
            }

    async def _prepare_controller_profile_reapply(self):
        for stop, description in (
            (self.stop_brightness_dial_fixer, "brightness dial listener"),
            (self.stop_home_button_listener, "Home button listener"),
            (self.stop_rumble_fixer, "rumble service"),
        ):
            if not await stop():
                raise RuntimeError(f"Could not stop the {description}.")
        if not self._stop_trackpad_latch_remapper()["ok"] or not self._release_zotac_mouse_device():
            raise RuntimeError("Could not release the trackpad input device.")
        if not self._restore_home_button_profile():
            raise RuntimeError("Could not restore the base Home button profile.")
        if not self._restore_runtime_input_profile():
            raise RuntimeError("Could not restore the base controller profile.")

        profile_path = self._get_inputplumber_profile_path() or ""
        managed_paths = {
            str(self._get_runtime_inputplumber_profile_path()),
            str(self._get_home_button_override_profile_path()),
        }
        if profile_path in managed_paths:
            self._load_inputplumber_profile_path(str(self._get_default_inputplumber_profile_path()))
        elif profile_path and self._path_exists(profile_path):
            self._load_inputplumber_profile_path(profile_path)
        else:
            self._load_inputplumber_profile_from_yaml(self._get_inputplumber_profile_yaml())

        self._reset_inputplumber_profile_state()
        self._startup_target_active = False
        self._temporary_target_mode = None

    async def sync_per_game_target(self, app_id, *, settings_app_id=None, force=False):
        async with self._mapping_sync_lock:
            if settings_app_id is not None:
                app_id = str(self._active_per_game_app_id or DEFAULT_APP_ID)
                if settings_app_id not in (DEFAULT_APP_ID, app_id):
                    return True
            else:
                app_id = str(app_id or DEFAULT_APP_ID)
                self._active_per_game_app_id = app_id
            if force:
                if not self.is_supported_device():
                    raise RuntimeError("Controller profiles require a Zotac Zone.")
                if not self._is_controller_mode_snapshot_safe(self._get_controller_mode_snapshot()):
                    raise RuntimeError("Switch the controller to Gamepad mode first.")
                if not await self.wait_for_inputplumber_dbus_silently():
                    raise RuntimeError("InputPlumber is unavailable.")
            try:
                profile = self.settings_store.get_effective_controller_mapping(app_id)
                await self._mapping_runtime.stop()
                if force:
                    await self._prepare_controller_profile_reapply()
                if profile is not None and self._has_directional_trackpad_backup():
                    if not self._restore_directional_trackpad_button_mappings():
                        raise RuntimeError("Could not restore the previous trackpad mode.")
                result = await self._sync_per_game_target(
                    app_id,
                    sync_startup_mappings=False,
                    sync_latch_remapper=False,
                )
                if not result:
                    self._mapping_runtime.defer_recovery()
                    return False
                await self._sync_controller_mapping_runtime(profile)
                latch_result = self._sync_trackpad_latch_remapper_state(app_id)
                if not latch_result:
                    return False
                if force:
                    target_mode = self._get_current_controller_target_mode()
                    if not await self._wait_for_resolved_input_device_path(
                        lambda: self._resolve_controller_target_gamepad_device_path(target_mode)
                    ) or not self._is_current_controller_runtime_healthy():
                        raise RuntimeError("Controller targets or profile did not become ready.")
                    if not await self._sync_rumble_state(app_id):
                        raise RuntimeError("Rumble settings did not apply.")
            except Exception:
                self._mapping_runtime.defer_recovery()
                raise
            return True

    async def _sync_per_game_target(
        self,
        app_id,
        sync_startup_mappings=True,
        sync_latch_remapper=True,
    ):
        per_game_settings_enabled = (
            app_id != DEFAULT_APP_ID
            and self.settings_store.get_per_game_settings_enabled(app_id)
        )
        controller_mode_snapshot = self._get_controller_mode_snapshot()
        if not self._is_controller_mode_snapshot_safe(controller_mode_snapshot):
            await self._reconcile_controller_mode_runtime(controller_mode_snapshot)
            return False
        if not self._should_enable_mouse_drag_fix_trackpads(app_id):
            if not self._stop_trackpad_latch_remapper()["ok"]:
                return False
        if not await self._sync_directional_trackpad_source_runtime(app_id):
            return False
        button_prompt_fix_enabled = (
            per_game_settings_enabled
            and self.settings_store.get_button_prompt_fix_enabled(app_id)
        )
        startup_runtime_required = self._is_startup_controller_runtime_required(app_id)
        include_mouse = self._should_include_mouse_target(app_id)

        if button_prompt_fix_enabled:
            try:
                if not await self.wait_for_inputplumber_dbus_silently():
                    return False
                if not await self._apply_target_devices_with_retries(
                    MISSING_GLYPH_FIX_TARGET,
                    include_mouse=include_mouse,
                ):
                    return False
                self._temporary_target_mode = MISSING_GLYPH_FIX_TARGET
                trackpad_result = self._sync_trackpad_suppression_state(app_id)
                latch_result = (
                    self._sync_trackpad_latch_remapper_state(app_id)
                    if sync_latch_remapper
                    else True
                )
                rumble_result = await self._sync_rumble_state(app_id)
                brightness_result = await self._sync_brightness_dial_fixer_state()
                profile_result = await self._sync_home_button_navigation_state()
                return (
                    trackpad_result
                    and latch_result
                    and rumble_result
                    and brightness_result
                    and profile_result
                )
            except subprocess.CalledProcessError as error:
                detail = (error.stderr or error.stdout or str(error)).strip()
                self.logger.warning(f"Failed to apply per-game controller override: {detail}")
                return False
            except Exception as error:
                self.logger.warning(f"Failed to apply per-game controller override: {error}")
                return False

        if self._temporary_target_mode != MISSING_GLYPH_FIX_TARGET:
            if startup_runtime_required and not self._startup_target_active:
                try:
                    if not await self.wait_for_inputplumber_dbus_silently():
                        return False
                    detail = await self._apply_startup_runtime_with_retries(
                        sync_mappings=sync_startup_mappings
                    )
                    if detail is not None:
                        self.logger.warning(
                            f"Failed to restore inherited controller target: {detail}"
                        )
                        return False
                    return (
                        self._sync_trackpad_latch_remapper_state(app_id)
                        if sync_latch_remapper and not sync_startup_mappings
                        else True
                    )
                except subprocess.CalledProcessError as error:
                    detail = (error.stderr or error.stdout or str(error)).strip()
                    self.logger.warning(
                        f"Failed to restore inherited controller target: {detail}"
                    )
                    return False
                except Exception as error:
                    self.logger.warning(
                        f"Failed to restore inherited controller target: {error}"
                    )
                    return False
            elif not startup_runtime_required and self._startup_target_active:
                if not await self.disable_startup_target_runtime():
                    return False

            trackpad_result = self._sync_trackpad_suppression_state(app_id)
            latch_result = (
                self._sync_trackpad_latch_remapper_state(app_id)
                if sync_latch_remapper
                else True
            )
            rumble_result = await self._sync_rumble_state(app_id)
            brightness_result = await self._sync_brightness_dial_fixer_state()
            profile_result = await self._sync_home_button_navigation_state()
            return (
                trackpad_result
                and latch_result
                and rumble_result
                and brightness_result
                and profile_result
            )

        try:
            if startup_runtime_required:
                if not await self.wait_for_inputplumber_dbus_silently():
                    return False
                detail = await self._apply_startup_runtime_with_retries(
                    sync_mappings=sync_startup_mappings
                )
                if detail is not None:
                    self.logger.warning(f"Failed to restore inherited controller target: {detail}")
                    return False
                return (
                    self._sync_trackpad_latch_remapper_state(app_id)
                    if sync_latch_remapper and not sync_startup_mappings
                    else True
                )
            else:
                self._stop_trackpad_latch_remapper()
                self._release_zotac_mouse_device()
                self._restart_inputplumber()
                self._startup_target_active = False
                self._temporary_target_mode = None
                trackpad_result = self._sync_trackpad_suppression_state(app_id)
                latch_result = (
                    self._sync_trackpad_latch_remapper_state(app_id)
                    if sync_latch_remapper
                    else True
                )
                brightness_result = await self._sync_brightness_dial_fixer_state()
                rumble_result = await self._sync_rumble_state(app_id)
                profile_result = await self._sync_home_button_navigation_state()
                return (
                    trackpad_result
                    and latch_result
                    and brightness_result
                    and rumble_result
                    and profile_result
                )
        except subprocess.CalledProcessError as error:
            detail = (error.stderr or error.stdout or str(error)).strip()
            self.logger.warning(f"Failed to restore inherited controller target: {detail}")
            return False
        except Exception as error:
            self.logger.warning(f"Failed to restore inherited controller target: {error}")
            return False

    def set_missing_glyph_fix_enabled(self, app_id, enabled):
        return self.set_button_prompt_fix_enabled(app_id, enabled)

    def set_missing_glyph_fix_trackpads_disabled(self, app_id, disabled):
        return self.set_per_game_trackpads_disabled(app_id, disabled)

    async def sync_missing_glyph_fix_target(self, app_id):
        return await self.sync_per_game_target(app_id)

    def _is_linux_platform(self):
        return sys.platform.startswith("linux")

    def _open_rumble_device(self, device_path):
        return os.open(device_path, os.O_RDWR)

    def _close_rumble_device(self, fd):
        os.close(fd)

    def _write_event_to_fd(self, fd, event):
        return os.write(fd, ctypes.string_at(ctypes.byref(event), ctypes.sizeof(event)))

    def _write_event_to_device(self, device_path, event):
        fd = self._open_rumble_device(device_path)
        try:
            self._write_event_to_fd(fd, event)
        finally:
            self._close_rumble_device(fd)

    def _ioctl(self, fd, request, arg):
        result = self._libc.ioctl(fd, request, arg)
        if result < 0:
            error = ctypes.get_errno()
            raise OSError(error, os.strerror(error))
        return result

    def _build_input_event(self, event_type, code, value):
        event = _InputEvent()
        event.time.tv_sec = 0
        event.time.tv_usec = 0
        event.type = event_type
        event.code = code
        event.value = value
        return event

    def _build_gain_event(self, gain_percent):
        gain_value = int((gain_percent / 100.0) * 0xFFFF)
        return self._build_input_event(EV_FF, FF_GAIN, gain_value)

    def _build_preview_effect(self):
        effect = _FFEffect()
        effect.type = FF_RUMBLE
        effect.id = -1
        effect.direction = 0
        effect.trigger.button = 0
        effect.trigger.interval = 0
        effect.replay.length = RUMBLE_PREVIEW_DURATION_MS
        effect.replay.delay = 0
        effect.u.rumble.strong_magnitude = 0xFFFF
        effect.u.rumble.weak_magnitude = 0xFFFF
        return effect

    def _get_rumble_candidate_paths(self):
        by_id_path = Path("/dev/input/by-id")
        if not by_id_path.exists():
            return []

        return sorted(
            str(device)
            for device in by_id_path.iterdir()
            if "event-joystick" in device.name
        )

    def _resolve_rumble_candidate_path(self, candidate_path):
        return str(Path(candidate_path).resolve())

    def _read_rumble_candidate_device_name(self, resolved_path):
        event_name = Path(resolved_path).name
        return self.read_text(f"/sys/class/input/{event_name}/device/name")

    def _get_zotac_hid_config_paths(self):
        hidraw_class_path = Path("/sys/class/hidraw")
        if not hidraw_class_path.exists():
            return []

        return sorted(str(path) for path in hidraw_class_path.glob("hidraw*/device"))

    def _is_zotac_hid_config_path(self, config_path):
        return Path(config_path, "save_config").is_file()

    def _resolve_zotac_hid_config_path(self):
        for config_path in self._get_zotac_hid_config_paths():
            if self._is_zotac_hid_config_path(config_path):
                return str(Path(config_path) / ZOTAC_HID_CONFIG_MATCH_MARKER)

        return None

    def _get_zotac_controller_hidraw_paths(self):
        hidraw_class_root = Path("/sys/class/hidraw")
        if not hidraw_class_root.exists():
            return []

        matching_device_paths = []
        for hidraw_class_path in sorted(hidraw_class_root.glob("hidraw*")):
            try:
                if self._is_zotac_controller_hidraw_path(hidraw_class_path):
                    matching_device_paths.append(str(Path("/dev") / hidraw_class_path.name))
            except Exception:
                continue

        return matching_device_paths

    def _read_sysfs_attribute_upwards(self, start_path, attribute_name):
        for candidate_path in [start_path, *start_path.parents]:
            attribute_path = candidate_path / attribute_name
            try:
                if attribute_path.is_file():
                    return self._read_text(attribute_path)
            except Exception:
                continue

        return None

    def _is_zotac_controller_hidraw_path(self, hidraw_class_path):
        device_path = Path(hidraw_class_path, "device").resolve()
        vendor_id = (self._read_sysfs_attribute_upwards(device_path, "idVendor") or "").lower()
        product_id = (self._read_sysfs_attribute_upwards(device_path, "idProduct") or "").lower()
        interface_num = (self._read_sysfs_attribute_upwards(device_path, "bInterfaceNumber") or "").lower()
        return (
            vendor_id in ZOTAC_CONTROLLER_VENDOR_IDS
            and product_id == ZOTAC_CONTROLLER_PRODUCT_ID
            and interface_num == ZOTAC_CONTROLLER_INTERFACE_NUM
        )

    def _resolve_zotac_controller_hidraw_path(self):
        candidate_paths = self._get_zotac_controller_hidraw_paths()
        if candidate_paths:
            return candidate_paths[0]

        return None

    def _resolve_zotac_command_hidraw_path(self):
        return self._resolve_zotac_controller_hidraw_path()

    def _zotac_calc_crc(self, buffer):
        crc = 0
        for value in buffer[4:0x3E]:
            h1 = (crc ^ value) & 0xFF
            h2 = h1 & 0x0F
            h3 = (h2 << 4) ^ h1
            h4 = h3 >> 4
            crc = (((((h3 << 1) ^ h4) << 4) ^ h2) << 3) ^ h4 ^ (crc >> 8)
            crc &= 0xFFFF
        return crc

    def _zotac_make_packet(self, seq, command, data=b""):
        buffer = bytearray(ZOTAC_RAW_REPORT_SIZE)
        buffer[0] = ZOTAC_RAW_HEADER_TAG
        buffer[1] = 0x00
        buffer[2] = seq & 0xFF
        buffer[3] = ZOTAC_RAW_PAYLOAD_SIZE
        buffer[4] = command
        if data:
            buffer[5:5 + len(data)] = data
        else:
            buffer[5] = 0x00
        crc = self._zotac_calc_crc(buffer)
        buffer[0x3E] = (crc >> 8) & 0xFF
        buffer[0x3F] = crc & 0xFF
        return bytes(buffer)

    def _normalize_zotac_reply(self, raw_reply):
        if len(raw_reply) >= 65 and raw_reply[0] == 0x00 and raw_reply[1] == ZOTAC_RAW_HEADER_TAG:
            return raw_reply[1:65]
        if len(raw_reply) >= ZOTAC_RAW_REPORT_SIZE and raw_reply[0] == ZOTAC_RAW_HEADER_TAG:
            return raw_reply[:ZOTAC_RAW_REPORT_SIZE]
        raise RuntimeError("Unexpected Zotac HID reply.")

    def _read_zotac_raw_reply(self, fd, seq, expected_command=None):
        deadline = time.monotonic() + ZOTAC_RAW_REPLY_TIMEOUT_SECONDS
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise RuntimeError("Timed out waiting for Zotac HID reply.")

            readable, _, _ = select.select([fd], [], [], remaining)
            if not readable:
                raise RuntimeError("Timed out waiting for Zotac HID reply.")

            reply = self._normalize_zotac_reply(os.read(fd, 65))
            if reply[2] != (seq & 0xFF):
                continue
            if expected_command is not None and reply[4] != expected_command:
                continue
            return reply

    def _send_zotac_raw_command(self, device_path, command, data=b"", expected_command=None):
        fd = os.open(device_path, os.O_RDWR)
        seq = self._zotac_raw_command_seq & 0xFF
        self._zotac_raw_command_seq = (self._zotac_raw_command_seq + 1) & 0xFF
        try:
            packet = self._zotac_make_packet(seq, command, data)
            os.write(fd, b"\x00" + packet)
            return self._read_zotac_raw_reply(
                fd,
                seq,
                expected_command=expected_command if expected_command is not None else command,
            )
        finally:
            os.close(fd)

    def _get_zotac_button_mapping(self, device_path, button_id):
        reply = self._send_zotac_raw_command(
            device_path,
            ZOTAC_RAW_CMD_GET_BUTTON_MAPPING,
            bytes([button_id]),
            expected_command=ZOTAC_RAW_CMD_GET_BUTTON_MAPPING,
        )
        mapping_payload = bytes(
            reply[5:5 + trackpad_modes.ZOTAC_BUTTON_MAPPING_PAYLOAD_SIZE]
        )
        if len(mapping_payload) != trackpad_modes.ZOTAC_BUTTON_MAPPING_PAYLOAD_SIZE:
            raise RuntimeError(
                f"Incomplete trackpad mapping reply for button 0x{button_id:02x}"
            )
        if mapping_payload[trackpad_modes.ZOTAC_BUTTON_MAPPING_SOURCE_INDEX] != button_id:
            raise RuntimeError(
                f"Unexpected trackpad mapping source id for button 0x{button_id:02x}"
            )
        return mapping_payload

    def _set_zotac_button_mapping(self, device_path, mapping_payload):
        if (
            len(mapping_payload)
            != trackpad_modes.ZOTAC_BUTTON_MAPPING_PAYLOAD_SIZE
        ):
            raise RuntimeError("Unexpected Zotac trackpad mapping payload size.")

        reply = self._send_zotac_raw_command(
            device_path,
            ZOTAC_RAW_CMD_SET_BUTTON_MAPPING,
            mapping_payload,
            expected_command=ZOTAC_RAW_CMD_SET_BUTTON_MAPPING,
        )
        if len(reply) <= 6:
            raise RuntimeError("Incomplete Zotac trackpad mapping set reply.")
        if reply[6] != 0:
            raise RuntimeError(
                f"Trackpad mapping update rejected: 0x{reply[6]:02x}"
            )

    def _get_touch_button_mappings(self, device_path):
        button_ids = trackpad_modes.build_directional_trackpad_button_payloads().keys()
        return {
            button_id: self._get_zotac_button_mapping(device_path, button_id)
            for button_id in button_ids
        }

    def _is_managed_non_default_trackpad_button_mappings(self, mappings):
        return mappings in (
            trackpad_modes.build_directional_trackpad_button_payloads(),
            trackpad_modes.build_mouse_drag_fix_trackpad_button_payloads(),
        )

    def _apply_directional_trackpad_button_mappings(self):
        device_path = self._resolve_zotac_command_hidraw_path()
        if not device_path:
            self.logger.warning(
                "Unable to locate Zotac command HID node for directional trackpad mode."
            )
            return False

        desired_mappings = trackpad_modes.build_directional_trackpad_button_payloads()

        try:
            current_mappings = self._get_touch_button_mappings(device_path)
        except Exception as error:
            self.logger.warning(
                f"Failed to read current directional trackpad mappings: {error}"
            )
            return False

        backup_mappings = self._load_directional_trackpad_backup()
        if backup_mappings is None:
            if self._is_managed_non_default_trackpad_button_mappings(current_mappings):
                backup_mappings = trackpad_modes.build_default_trackpad_button_payloads()
                self.logger.warning(
                    "Non-default trackpad mappings were already active without a backup; "
                    "using the observed Zotac defaults for restoration."
                )
            else:
                backup_mappings = current_mappings
            try:
                self._store_directional_trackpad_backup(backup_mappings)
            except Exception as error:
                self.logger.warning(
                    f"Failed to store directional trackpad backup mappings: {error}"
                )
                return False

        try:
            for button_id, mapping_payload in desired_mappings.items():
                if current_mappings.get(button_id) == mapping_payload:
                    continue
                self._set_zotac_button_mapping(device_path, mapping_payload)
        except Exception as error:
            self.logger.warning(
                f"Failed to apply directional trackpad mappings: {error}"
            )
            return False

        return True

    def _apply_mouse_drag_fix_trackpad_button_mappings(self):
        device_path = self._resolve_zotac_command_hidraw_path()
        if not device_path:
            self.logger.warning(
                "Unable to locate Zotac command HID node for mouse drag fix trackpad mode."
            )
            return False

        desired_mappings = trackpad_modes.build_mouse_drag_fix_trackpad_button_payloads()

        try:
            current_mappings = self._get_touch_button_mappings(device_path)
        except Exception as error:
            self.logger.warning(
                f"Failed to read current mouse drag fix trackpad mappings: {error}"
            )
            return False

        backup_mappings = self._load_directional_trackpad_backup()
        if backup_mappings is None:
            if self._is_managed_non_default_trackpad_button_mappings(current_mappings):
                backup_mappings = trackpad_modes.build_default_trackpad_button_payloads()
                self.logger.warning(
                    "Non-default trackpad mappings were already active without a backup; "
                    "using the observed Zotac defaults for restoration."
                )
            else:
                backup_mappings = current_mappings
            try:
                self._store_directional_trackpad_backup(backup_mappings)
            except Exception as error:
                self.logger.warning(
                    f"Failed to store mouse drag fix trackpad backup mappings: {error}"
                )
                return False

        try:
            for button_id, mapping_payload in desired_mappings.items():
                if current_mappings.get(button_id) == mapping_payload:
                    continue
                self._set_zotac_button_mapping(device_path, mapping_payload)
        except Exception as error:
            self.logger.warning(
                f"Failed to apply mouse drag fix trackpad mappings: {error}"
            )
            return False

        return True

    def _restore_directional_trackpad_button_mappings(self):
        backup_mappings = self._load_directional_trackpad_backup()
        desired_mappings = backup_mappings or trackpad_modes.build_default_trackpad_button_payloads()

        device_path = self._resolve_zotac_command_hidraw_path()
        if not device_path:
            self.logger.warning(
                "Unable to locate Zotac command HID node while restoring trackpad mappings."
            )
            return False

        try:
            current_mappings = self._get_touch_button_mappings(device_path)
            if not backup_mappings and current_mappings != desired_mappings:
                self.logger.warning(
                    "Directional trackpad backup is missing; restoring observed Zotac defaults."
                )
            for button_id, mapping_payload in desired_mappings.items():
                if current_mappings.get(button_id) == mapping_payload:
                    continue
                self._set_zotac_button_mapping(device_path, mapping_payload)
            if backup_mappings:
                self._clear_directional_trackpad_backup()
        except Exception as error:
            self.logger.warning(
                f"Failed to restore directional trackpad mappings: {error}"
            )
            return False

        return True

    def _get_controller_mode(self, device_path=None):
        if device_path is None:
            device_path = self._resolve_zotac_controller_hidraw_path()
        if not device_path:
            return None

        try:
            reply = self._send_zotac_raw_command(device_path, ZOTAC_RAW_CMD_GET_PROFILE)
            if reply[4] != ZOTAC_RAW_CMD_GET_PROFILE:
                return None
            return ZOTAC_PROFILE_TO_CONTROLLER_MODE.get(reply[5])
        except Exception as error:
            self.logger.warning(f"Failed to read controller mode: {error}")
            return None

    async def set_controller_mode(self, mode):
        normalized_mode = str(mode or "").strip().lower()
        raw_profile = ZOTAC_CONTROLLER_MODE_TO_PROFILE.get(normalized_mode)
        if raw_profile is None:
            return self._current_settings()

        device_path = self._resolve_zotac_controller_hidraw_path()
        if not device_path:
            raise RuntimeError("Controller mode interface unavailable.")

        await self._mapping_runtime.stop()
        try:
            reply = self._send_zotac_raw_command(
                device_path,
                ZOTAC_RAW_CMD_SET_PROFILE,
                bytes([raw_profile]),
            )
            if reply[4] != ZOTAC_RAW_CMD_SET_PROFILE:
                raise RuntimeError("Unexpected controller mode reply.")
            if reply[5] != 0:
                raise RuntimeError(f"Controller mode change rejected: 0x{reply[5]:02x}")
        except Exception as error:
            self.logger.warning(f"Failed to set controller mode: {error}")
            raise RuntimeError("Failed to set controller mode.")

        await self._reconcile_controller_mode_runtime(
            self._get_controller_mode_snapshot(),
            update_status=True,
        )
        return self._current_settings()

    async def _disable_effective_controller_runtime(self):
        await self._mapping_runtime.stop()
        had_active_controller_target = (
            self._startup_target_active
            or self._temporary_target_mode == MISSING_GLYPH_FIX_TARGET
        )

        self._startup_target_active = False
        self._temporary_target_mode = None
        self._stop_trackpad_latch_remapper()
        self._release_zotac_mouse_device()

        brightness_result = await self._sync_brightness_dial_fixer_state()
        profile_result = await self._sync_home_button_navigation_state()
        directional_result = await self._disable_directional_trackpad_source_runtime()

        if not had_active_controller_target:
            return brightness_result and profile_result and directional_result

        return brightness_result and profile_result and directional_result

    async def _reconcile_controller_mode_runtime(
        self,
        controller_mode_snapshot=None,
        update_status=False,
    ):
        controller_mode_snapshot = controller_mode_snapshot or self._get_controller_mode_snapshot()
        controller_mode_safe = self._is_controller_mode_snapshot_safe(
            controller_mode_snapshot
        )
        controller_runtime_required = self._is_controller_runtime_required()

        if not controller_mode_safe:
            # A missing HID reply during resume does not confirm a mode change.
            if (
                controller_mode_snapshot["available"]
                and controller_mode_snapshot["mode"] == ZOTAC_CONTROLLER_MODE_DESKTOP
            ):
                await self._disable_effective_controller_runtime()
                if update_status and controller_runtime_required:
                    self._set_status("idle", GAMEPAD_MODE_REQUIRED_MESSAGE)
            else:
                self._mapping_runtime.defer_recovery()
            return controller_mode_snapshot

        if (
            not controller_runtime_required
            or self._startup_target_active
            or self._temporary_target_mode == MISSING_GLYPH_FIX_TARGET
        ):
            return controller_mode_snapshot

        try:
            if not await self.wait_for_inputplumber_dbus_silently():
                if update_status:
                    self._set_status(
                        "failed",
                        f"InputPlumber D-Bus was not ready within {READY_TIMEOUT_SECONDS:.1f}s.",
                    )
                return controller_mode_snapshot

            if self._is_active_button_prompt_fix_enabled():
                detail = (
                    None
                    if await self.sync_per_game_target(self._active_per_game_app_id)
                    else "Per-game controller override did not apply."
                )
            else:
                detail = await self._apply_startup_runtime_with_retries()
            if detail is not None:
                if update_status:
                    self._set_status(
                        "failed",
                        f"Failed to apply startup mode: {detail}",
                    )
                else:
                    self.logger.warning(
                        f"Failed to apply startup mode after controller mode change: {detail}"
                    )
                return controller_mode_snapshot
        except subprocess.CalledProcessError as error:
            detail = (error.stderr or error.stdout or str(error)).strip()
            if update_status:
                self._set_status("failed", f"Failed to apply startup mode: {detail}")
            else:
                self.logger.warning(
                    f"Failed to apply startup mode after controller mode change: {detail}"
                )
            return controller_mode_snapshot
        except Exception as error:
            if update_status:
                self._set_status("failed", f"Failed to apply startup mode: {error}")
            else:
                self.logger.warning(
                    "Failed to apply startup mode after controller mode change: "
                    f"{error}"
                )
            return controller_mode_snapshot

        self._startup_applied_this_session = True
        if update_status:
            self._set_status("applied", CONTROLLER_RUNTIME_RECOVERED_MESSAGE)
        return controller_mode_snapshot

    async def _controller_mode_monitor_loop(self):
        last_controller_mode_signature = None

        while self._controller_mode_monitor_running:
            try:
                controller_mode_snapshot = self._get_controller_mode_snapshot()
                controller_mode_signature = (
                    controller_mode_snapshot["available"],
                    controller_mode_snapshot["mode"],
                )
                if (
                    last_controller_mode_signature is not None
                    and controller_mode_signature != last_controller_mode_signature
                ):
                    await self._reconcile_controller_mode_runtime(
                        controller_mode_snapshot
                    )
                if self._is_controller_mode_snapshot_safe(controller_mode_snapshot) and not self._mapping_sync_lock.locked():
                    profile = self.settings_store.get_effective_controller_mapping(self._active_per_game_app_id)
                    if self._mapping_runtime.needs_recovery(profile):
                        try:
                            if not await self.sync_per_game_target(self._active_per_game_app_id):
                                if self._mapping_runtime.recovery_pending:
                                    self._mapping_runtime.defer_recovery()
                        except Exception:
                            self._mapping_runtime.defer_recovery()
                            raise
                    elif self._trackpad_latch_remapper_needs_recovery(
                        self._active_per_game_app_id
                    ):
                        if not self._is_controller_target_runtime_active():
                            if not self._stop_trackpad_latch_remapper()["ok"]:
                                self._defer_trackpad_latch_recovery()
                        elif (
                            profile is None
                            and self._should_enable_mouse_drag_fix_trackpads(
                                self._active_per_game_app_id
                            )
                            and not self._sync_directional_trackpad_button_runtime(
                                self._active_per_game_app_id
                            )
                        ):
                            self._defer_trackpad_latch_recovery()
                        else:
                            self._sync_trackpad_latch_remapper_state(
                                self._active_per_game_app_id
                            )
                last_controller_mode_signature = controller_mode_signature
            except asyncio.CancelledError:
                raise
            except Exception as error:
                self.logger.warning(f"Controller mode monitor failed: {error}")

            await self.sleep(CONTROLLER_MODE_MONITOR_INTERVAL_SECONDS)

    async def start_controller_mode_monitor(self):
        if self._controller_mode_monitor_task and not self._controller_mode_monitor_task.done():
            return True

        self._controller_mode_monitor_running = True
        self._controller_mode_monitor_task = asyncio.create_task(
            self._controller_mode_monitor_loop()
        )
        return True

    async def stop_controller_mode_monitor(self):
        self._controller_mode_monitor_running = False

        if (
            self._controller_mode_monitor_task
            and not self._controller_mode_monitor_task.done()
        ):
            self._controller_mode_monitor_task.cancel()
            try:
                await self._controller_mode_monitor_task
            except asyncio.CancelledError:
                pass

        self._controller_mode_monitor_task = None
        return True

    def _has_zotac_hid_attribute(self, config_path, attribute_name):
        return Path(config_path, attribute_name).is_file()

    def _write_zotac_hid_value(self, path, value):
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(value)

    def _resolve_rumble_device_path(self):
        candidates = []
        seen_paths = set()

        for candidate_path in self._get_rumble_candidate_paths():
            resolved_path = self._resolve_rumble_candidate_path(candidate_path)
            if not resolved_path or resolved_path in seen_paths:
                continue

            seen_paths.add(resolved_path)
            try:
                device_name = self._read_rumble_candidate_device_name(resolved_path)
            except Exception:
                device_name = ""

            candidates.append(
                {
                    "candidate_path": candidate_path,
                    "resolved_path": resolved_path,
                    "device_name": device_name,
                }
            )

        if not candidates:
            return None

        exact_zotac = [
            candidate
            for candidate in candidates
            if candidate["device_name"] == "ZOTAC Gaming Zone"
        ]
        if exact_zotac:
            return exact_zotac[0]["resolved_path"]

        zotac_matches = [
            candidate
            for candidate in candidates
            if "ZOTAC" in candidate["device_name"].upper()
            or "ZOTAC" in candidate["candidate_path"].upper()
            or "ZOTAC" in candidate["resolved_path"].upper()
        ]
        if zotac_matches:
            return zotac_matches[0]["resolved_path"]

        if len(candidates) == 1:
            return candidates[0]["resolved_path"]

        return None

    def _validate_rumble_device_path(self, device_path):
        if not device_path:
            return False

        try:
            fd = self._open_rumble_device(device_path)
        except OSError:
            return False
        else:
            self._close_rumble_device(fd)
            return True

    def probe_rumble_available(self):
        if not self._is_linux_platform():
            self._rumble_device_path = None
            self._rumble_available = False
            return False

        self._rumble_device_path = self._resolve_rumble_device_path()

        if not self._validate_rumble_device_path(self._rumble_device_path):
            self._rumble_device_path = None
            self._rumble_available = False
            return False

        self._rumble_available = True
        return self._rumble_available

    def set_legacy_layout_enabled(self, enabled):
        self.settings_store.set_legacy_layout_enabled(enabled)
        return self._current_settings()

    async def disable_startup_target_runtime(self):
        await self._mapping_runtime.stop()
        self._startup_target_active = False

        if self._temporary_target_mode == MISSING_GLYPH_FIX_TARGET:
            await self._sync_brightness_dial_fixer_state()
            await self._sync_home_button_navigation_state()
            return False

        try:
            brightness_result = await self._sync_brightness_dial_fixer_state()
            profile_result = await self._sync_home_button_navigation_state()
            if not await self._disable_directional_trackpad_source_runtime():
                return False
            self._reset_inputplumber_profile_state()
            self._restart_inputplumber()
            if not await self.wait_for_inputplumber_dbus_silently():
                return False
            self._set_status("disabled", DISABLED_MESSAGE)
            return brightness_result and profile_result
        except subprocess.CalledProcessError as error:
            detail = (error.stderr or error.stdout or str(error)).strip()
            self.logger.warning(f"Failed to restore inherited controller target: {detail}")
            return False
        except Exception as error:
            self.logger.warning(f"Failed to restore inherited controller target: {error}")
            return False

    async def set_home_button_enabled(self, enabled):
        profile = self.get_controller_mapping(DEFAULT_APP_ID)["profile"]
        profile["buttons"]["home"] = "steam_home" if enabled else "screenshot"
        result = await self.set_controller_mapping(DEFAULT_APP_ID, profile)
        return result["settings"]

    async def _brightness_dial_loop(self):
        while self._brightness_dial_running:
            device_path = self._resolve_inputplumber_keyboard_device_path()
            self._brightness_dial_device_path = device_path

            if not device_path:
                await self.sleep(DEFAULT_BRIGHTNESS_DIAL_RETRY_INTERVAL_SECONDS)
                continue

            fd = None
            try:
                fd = self._open_nonblocking_event_device(device_path)
                while self._brightness_dial_running:
                    try:
                        event = self._read_input_event_from_fd(fd)
                    except BlockingIOError:
                        await self.sleep(DEFAULT_BRIGHTNESS_DIAL_POLL_INTERVAL_SECONDS)
                        continue
                    except OSError as error:
                        if error.errno in (errno.EAGAIN, errno.EWOULDBLOCK):
                            await self.sleep(DEFAULT_BRIGHTNESS_DIAL_POLL_INTERVAL_SECONDS)
                            continue
                        raise

                    await self._handle_brightness_dial_input_event(event)
            except asyncio.CancelledError:
                raise
            except Exception as error:
                self.logger.warning(
                    f"Brightness dial listener lost InputPlumber Keyboard device: {error}"
                )
            finally:
                if fd is not None:
                    try:
                        self._close_event_device(fd)
                    except Exception:
                        pass
                self._brightness_dial_device_path = None

            if self._brightness_dial_running:
                await self.sleep(DEFAULT_BRIGHTNESS_DIAL_RETRY_INTERVAL_SECONDS)

    async def start_brightness_dial_fixer(self):
        if self._brightness_dial_task and not self._brightness_dial_task.done():
            return True

        self._brightness_dial_running = True
        self._brightness_dial_task = asyncio.create_task(self._brightness_dial_loop())
        return True

    async def _stop_brightness_dial_fixer(self, timeout=None):
        self._brightness_dial_running = False

        if self._brightness_dial_task and not self._brightness_dial_task.done():
            stopped = await self._cancel_task(
                self._brightness_dial_task,
                timeout=timeout,
            )
            if not stopped:
                return False

        self._brightness_dial_task = None
        self._brightness_dial_device_path = None
        return True

    async def stop_brightness_dial_fixer(self):
        return await self._stop_brightness_dial_fixer()

    async def stop_brightness_dial_fixer_for_unload(self):
        changed = (
            self._brightness_dial_task is not None
            and not self._brightness_dial_task.done()
        )
        self._brightness_dial_running = False
        self._brightness_dial_task = None
        self._brightness_dial_device_path = None
        return self._cleanup_step_result(
            ok=True,
            changed=changed,
            message=(
                ""
                if not changed
                else "Brightness dial listener stop requested without waiting."
            ),
        )

    async def set_brightness_dial_fix_enabled(self, enabled):
        return self._current_settings()

    async def set_gyro_mount_matrix_fix_enabled(self, enabled):
        state = self._get_gyro_mount_matrix_fix_state()
        if enabled:
            if state["builtIn"]:
                changed = self._remove_gyro_mount_matrix_override(skip_external=True)
            elif not state["available"]:
                if state["blockedReason"]:
                    raise RuntimeError(state["blockedReason"])
                return self._current_settings()
            elif not self.probe_inputplumber_available():
                return self._current_settings()
            else:
                changed = self._write_gyro_mount_matrix_override()
        else:
            changed = self._remove_gyro_mount_matrix_override()

        if changed:
            self._sync_directional_trackpad_source_files()
            if not await self._restart_inputplumber_after_gyro_mount_matrix_update():
                raise RuntimeError(
                    "Failed to restart InputPlumber after updating gyro orientation fix."
                )

        return self._current_settings()

    def set_trackpad_mode(self, mode):
        normalized_mode = trackpad_modes.normalize_trackpad_mode(mode)
        if (
            normalized_mode != trackpad_modes.TRACKPAD_MODE_DEFAULT
            and not self.probe_inputplumber_available()
        ):
            return self._current_settings()

        self.settings_store.set_trackpad_mode(normalized_mode)
        return self._current_settings()

    def set_trackpads_disabled(self, disabled):
        return self.set_trackpad_mode(
            trackpad_modes.TRACKPAD_MODE_DISABLED
            if disabled
            else trackpad_modes.TRACKPAD_MODE_DEFAULT
        )

    async def set_zotac_glyphs_enabled(self, enabled):
        self.settings_store.set_zotac_glyphs_enabled(enabled)
        return self._current_settings()

    async def set_zotac_launch_animations_enabled(self, enabled):
        self.settings_store.set_zotac_launch_animations_enabled(enabled)
        return self._current_settings()

    async def set_zotac_device_artwork_enabled(self, enabled):
        self.settings_store.set_zotac_device_artwork_enabled(enabled)
        return self._current_settings()

    async def set_hide_unsupported_buttons_enabled(self, enabled):
        self.settings_store.set_hide_unsupported_buttons_enabled(enabled)
        return self._current_settings()

    async def _disable_remaining_battery_time_fix_for_native_support(self):
        self.settings_store.set_remaining_battery_time_fix_enabled(False)
        self.logger.info(
            "Disabled remaining battery time fix because vpower now provides "
            "native battery estimates."
        )
        try:
            await decky.emit(
                REMAINING_BATTERY_TIME_AUTO_DISABLED_EVENT,
                self._is_steamos()
                and not remaining_battery_time.vpower_has_native_battery_estimates(),
            )
        except Exception as error:
            self.logger.warning(
                "Failed to notify frontend about remaining battery time "
                f"auto-disable: {error}"
            )

    async def reconcile_remaining_battery_time_fix(self):
        if not remaining_battery_time.vpower_has_native_battery_estimates():
            return False

        async with self._remaining_battery_time_transition_lock:
            await self.stop_remaining_battery_time_bridge()
            if self.settings_store.get_remaining_battery_time_fix_enabled():
                await self._disable_remaining_battery_time_fix_for_native_support()
        return True

    async def start_remaining_battery_time_bridge(self, retry_on_error=False):
        if not self._is_steamos():
            return False

        return await self.remaining_battery_time_controller.start(
            retry_on_error=retry_on_error,
        )

    async def stop_remaining_battery_time_bridge(self, timeout=None):
        changed = await self.remaining_battery_time_controller.stop(timeout=timeout)
        return self._cleanup_step_result(changed=changed)

    async def set_remaining_battery_time_fix_enabled(self, enabled):
        async with self._remaining_battery_time_transition_lock:
            enabled = bool(enabled)
            if not enabled or not self._remaining_battery_time_accepting_changes:
                await self.stop_remaining_battery_time_bridge()
                self.settings_store.set_remaining_battery_time_fix_enabled(False)
                return self._current_settings()

            if not self._is_steamos():
                await self.stop_remaining_battery_time_bridge()
                return self._current_settings()

            try:
                started = await self.start_remaining_battery_time_bridge()
            except Exception as error:
                self.logger.warning(
                    "Failed to enable remaining battery time fix: "
                    f"{error}"
                )
                self.settings_store.set_remaining_battery_time_fix_enabled(False)
                await self.stop_remaining_battery_time_bridge()
                raise

            self.settings_store.set_remaining_battery_time_fix_enabled(started)
            return self._current_settings()

    async def set_gamescope_zotac_profile_enabled(self, enabled):
        self.gamescope_display_profiles.set_zotac_profile_enabled(enabled)
        return self._current_settings()

    async def set_gamescope_green_tint_fix_enabled(self, enabled):
        self.gamescope_display_profiles.set_green_tint_fix_enabled(enabled)
        return self._current_settings()

    def _get_vram_state(self):
        state = {
            "available": False,
            "pendingVramGb": None,
            "activeVramGb": None,
            "rebootRequired": False,
            "minVramGb": vram_control.MIN_VRAM_GB,
            "maxVramGb": vram_control.MAX_VRAM_GB,
        }

        if not self.is_supported_device():
            return state

        try:
            state["pendingVramGb"] = vram_control.read_pending_vram_gb()
            state["available"] = True
        except Exception as error:
            self.logger.warning(f"Failed to read pending VRAM size from CMOS: {error}")
            return state

        try:
            state["activeVramGb"] = vram_control.read_active_vram_gb()
        except Exception as error:
            self.logger.warning(f"Failed to read active VRAM size: {error}")

        if (
            state["pendingVramGb"] is not None
            and state["activeVramGb"] is not None
        ):
            state["rebootRequired"] = (
                abs(state["pendingVramGb"] - state["activeVramGb"]) >= 0.5
            )

        return state

    async def set_vram_size_gb(self, size_gb):
        if not self.is_supported_device():
            raise RuntimeError("VRAM size control only applies on Zotac Zone.")

        size_gb = int(size_gb)
        vram_control.write_vram_gb(size_gb)
        next_settings = self._current_settings()
        vram_state = next_settings["vram"]
        if vram_state["activeVramGb"] is None:
            result = "reboot requirement could not be determined"
        elif vram_state["rebootRequired"]:
            result = "reboot required to apply"
        else:
            result = "active VRAM already matches"
        self.logger.info(f"Stored VRAM size {size_gb}GB in CMOS; {result}.")
        return next_settings

    def remove_gamescope_display_profiles(self):
        try:
            self.gamescope_display_profiles.cleanup_managed_files()
        except Exception as error:
            self.logger.warning(f"Failed to remove Gamescope display profiles: {error}")
        return self._current_settings()

    def _rumble_device_identity(self, device_path):
        if not device_path:
            return None
        try:
            state = os.stat(device_path)
            return (state.st_dev, state.st_ino, state.st_rdev)
        except OSError:
            return None

    async def _apply_rumble_gain_once(self, device_path=None, app_id=None):
        device_path = device_path or self._rumble_device_path
        if not device_path:
            return False

        async with self._rumble_gain_lock:
            try:
                intensity = self._get_effective_rumble_intensity(app_id)
                self._write_event_to_device(device_path, self._build_gain_event(intensity))
                identity = self._rumble_device_identity(device_path)
                if identity is not None:
                    self._rumble_gain_by_path[device_path] = (identity, intensity)
                else:
                    self._rumble_gain_by_path.pop(device_path, None)
                return True
            except OSError as error:
                self.logger.warning(f"Failed to apply rumble intensity: {error}")
                return False

    async def _rumble_loop(self):
        while self._rumble_running:
            await self._apply_rumble_gain_once(self._rumble_device_path)
            await self.sleep(DEFAULT_RUMBLE_REAPPLY_INTERVAL_SECONDS)

    async def start_rumble_fixer(self, app_id=None):
        if self._rumble_task and not self._rumble_task.done():
            return True

        if not self.probe_rumble_available():
            return False

        self._rumble_running = True
        await self._apply_rumble_gain_once(self._rumble_device_path, app_id=app_id)
        self._rumble_task = asyncio.create_task(self._rumble_loop())
        return True

    async def _stop_rumble_fixer(self, timeout=None):
        self._rumble_running = False

        if self._rumble_task and not self._rumble_task.done():
            stopped = await self._cancel_task(self._rumble_task, timeout=timeout)
            if not stopped:
                return False

        self._rumble_task = None
        return True

    async def stop_rumble_fixer(self):
        return await self._stop_rumble_fixer()

    async def stop_rumble_fixer_for_unload(self):
        changed = self._rumble_task is not None and not self._rumble_task.done()
        self._rumble_running = False
        self._rumble_task = None
        return self._cleanup_step_result(
            ok=True,
            changed=changed,
            message=(
                ""
                if not changed
                else "Rumble fixer stop requested without waiting."
            ),
        )

    async def set_rumble_enabled(self, enabled):
        self.settings_store.set_rumble_enabled(enabled)
        await self._sync_rumble_state()
        return self._current_settings()

    async def set_rumble_intensity(self, intensity):
        intensity = max(0, min(100, int(intensity)))
        self.settings_store.set_rumble_intensity(intensity)
        await self._sync_rumble_state()
        return self._current_settings()

    def _send_rumble_preview_command(self, *args):
        try:
            self.command_runner(
                self._busctl_args(
                    "call",
                    "org.shadowblip.InputPlumber",
                    INPUTPLUMBER_DBUS_PATH,
                    "org.shadowblip.Output.ForceFeedback",
                    *args,
                ),
                check=True,
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=self.get_env(),
            )
            return True
        except subprocess.CalledProcessError as error:
            detail = (error.stderr or error.stdout or str(error)).strip()
            self.logger.warning(f"Failed to {args[0]} test rumble via InputPlumber: {detail}")
        except Exception as error:
            self.logger.warning(f"Failed to {args[0]} test rumble via InputPlumber: {error}")
        return False

    async def test_rumble(self, app_id=None):
        if app_id is not None:
            app_id = controller_mappings.app_id(app_id)
        async with self._mapping_save_lock, self._mapping_sync_lock, self._rumble_gain_lock:
            if app_id is None:
                intensity = self._get_effective_rumble_intensity()
            elif app_id == DEFAULT_APP_ID:
                intensity = self.settings_store.get_rumble_intensity()
            else:
                entry = self.settings_store.get_per_game_settings().get(app_id, {})
                intensity = entry.get("rumbleIntensity", self.settings_store.get_rumble_intensity())
            intensity = max(0.0, min(1.0, intensity / 100.0))
            device_path = self._rumble_device_path
            known_gain = self._rumble_gain_by_path.get(device_path) if app_id is not None else None
            previous_gain = None
            if known_gain is not None:
                if known_gain[0] == self._rumble_device_identity(device_path):
                    previous_gain = known_gain[1]
                else:
                    self._rumble_gain_by_path.pop(device_path, None)
            result = False
            gain_changed = False
            try:
                if previous_gain is not None:
                    self._write_event_to_device(device_path, self._build_gain_event(100))
                    gain_changed = True
                result = self._send_rumble_preview_command("Rumble", "d", str(intensity))
                if result:
                    await self.sleep(RUMBLE_PREVIEW_DURATION_MS / 1000.0)
            except OSError as error:
                self.logger.warning(f"Failed to set preview rumble gain: {error}")
            finally:
                stopped = self._send_rumble_preview_command("Stop")
                result = result and stopped
                if gain_changed:
                    if self._rumble_device_identity(device_path) != known_gain[0]:
                        self._rumble_gain_by_path.pop(device_path, None)
                        result = False
                    else:
                        try:
                            self._write_event_to_device(device_path, self._build_gain_event(previous_gain))
                        except OSError as error:
                            self.logger.warning(f"Failed to restore rumble gain after preview: {error}")
                            result = False
            return result

    async def wait_for_inputplumber_dbus(
        self,
        timeout=READY_TIMEOUT_SECONDS,
        interval=READY_POLL_INTERVAL_SECONDS,
    ):
        return await self._wait_for_inputplumber_dbus(
            timeout=timeout,
            interval=interval,
            update_status=True,
        )

    async def wait_for_inputplumber_dbus_silently(
        self,
        timeout=READY_TIMEOUT_SECONDS,
        interval=READY_POLL_INTERVAL_SECONDS,
    ):
        return await self._wait_for_inputplumber_dbus(
            timeout=timeout,
            interval=interval,
            update_status=False,
        )

    async def _wait_for_inputplumber_dbus(
        self,
        timeout=READY_TIMEOUT_SECONDS,
        interval=READY_POLL_INTERVAL_SECONDS,
        update_status=True,
    ):
        if update_status:
            self._set_status("waiting", "Waiting for InputPlumber D-Bus.")
        elapsed = 0.0

        while elapsed < timeout:
            try:
                if self._probe_inputplumber_profile_name():
                    return True
            except Exception:
                self._inputplumber_available = False

            await self.sleep(interval)
            elapsed += interval

        self._inputplumber_available = False
        if update_status:
            self._set_status(
                "failed",
                f"InputPlumber D-Bus was not ready within {timeout:.1f}s.",
            )
        return False

    async def apply_startup_mode(self):
        async with self._mapping_sync_lock:
            return await self._apply_startup_mode()

    async def _apply_startup_mode(self):
        if not self.is_supported_device():
            self._set_status("unsupported", UNSUPPORTED_MESSAGE)
            return self.get_status()

        controller_mode_snapshot = self._get_controller_mode_snapshot()
        if not self._is_controller_mode_snapshot_safe(controller_mode_snapshot):
            await self._reconcile_controller_mode_runtime(
                controller_mode_snapshot,
                update_status=True,
            )
            return self.get_status()

        if not await self.wait_for_inputplumber_dbus():
            return self.get_status()

        self.log_privilege_context()

        try:
            self._set_status("waiting", "Waiting for InputPlumber target attachment.")
            detail = await self._apply_startup_runtime_with_retries()
            if detail is not None:
                self._set_status(
                    "failed",
                    f"Failed to apply startup mode: {detail}",
                )
                return self.get_status()
        except subprocess.CalledProcessError as error:
            detail = (error.stderr or error.stdout or str(error)).strip()
            self._set_status("failed", f"Failed to apply startup mode: {detail}")
            return self.get_status()
        except Exception as error:
            self._set_status("failed", f"Failed to apply startup mode: {error}")
            return self.get_status()

        self._startup_applied_this_session = True
        self._temporary_target_mode = None
        self._set_status("applied", STARTUP_MODE_APPLIED_MESSAGE)
        return self.get_status()

    def _cleanup_step_result(self, ok=True, changed=False, message=""):
        return {
            "ok": bool(ok),
            "changed": bool(changed),
            "message": str(message or ""),
        }

    def _normalize_cleanup_step_result(self, name, result):
        if isinstance(result, dict):
            return {
                "name": name,
                "ok": bool(result.get("ok", True)),
                "changed": bool(result.get("changed", False)),
                "message": str(result.get("message") or ""),
            }

        if isinstance(result, bool):
            return {
                "name": name,
                "ok": result,
                "changed": False,
                "message": "" if result else "Action reported failure.",
            }

        return {
            "name": name,
            "ok": True,
            "changed": False,
            "message": "",
        }

    async def _run_cleanup_step(self, steps, name, action):
        self.logger.info(f"DeckyZone cleanup step {name} starting")
        started_at = time.monotonic()
        try:
            result = action()
            if asyncio.iscoroutine(result):
                result = await result
            step = self._normalize_cleanup_step_result(name, result)
        except subprocess.CalledProcessError as error:
            detail = (error.stderr or error.stdout or str(error)).strip()
            step = {
                "name": name,
                "ok": False,
                "changed": False,
                "message": detail,
            }
        except Exception as error:
            step = {
                "name": name,
                "ok": False,
                "changed": False,
                "message": str(error),
            }

        step["elapsedSeconds"] = time.monotonic() - started_at
        steps.append(step)
        _log_cleanup_step(self.logger, step)
        return step

    def _reset_runtime_flags_for_reset(self):
        changed = any(
            (
                self._startup_applied_this_session,
                self._startup_target_active,
                self._temporary_target_mode is not None,
                self._active_per_game_app_id != DEFAULT_APP_ID,
            )
        )
        self._startup_applied_this_session = False
        self._startup_target_active = False
        self._temporary_target_mode = None
        self._active_per_game_app_id = DEFAULT_APP_ID
        return self._cleanup_step_result(changed=changed)

    def _release_zotac_mouse_device_cleanup_result(self):
        changed = self._zotac_mouse_device_fd is not None
        released = self._release_zotac_mouse_device()
        return self._cleanup_step_result(
            ok=released,
            changed=changed,
            message="" if released else "Failed to release Zotac mouse input device.",
        )

    def _release_zotac_mouse_device_for_reset(self):
        return self._release_zotac_mouse_device_cleanup_result()

    def _reset_runtime_flags_for_unload(self):
        changed = any(
            (
                self._startup_target_active,
                self._temporary_target_mode is not None,
                self._active_per_game_app_id != DEFAULT_APP_ID,
            )
        )
        self._startup_target_active = False
        self._temporary_target_mode = None
        self._active_per_game_app_id = DEFAULT_APP_ID
        return self._cleanup_step_result(changed=changed)

    def _restore_inputplumber_profiles_for_unload(self):
        if not self.probe_inputplumber_available():
            return self._cleanup_step_result(
                ok=True,
                changed=False,
                message="InputPlumber unavailable; skipped live profile restore.",
            )

        changed = False
        if self._home_button_override_active:
            self._restore_home_button_profile()
            changed = True

        if self._runtime_input_profile_active:
            self._restore_runtime_input_profile()
            changed = True

        self._reset_inputplumber_profile_state()
        return self._cleanup_step_result(changed=changed)

    async def _remove_directional_trackpad_runtime_for_unload(self):
        result = await self._disable_directional_trackpad_source_runtime_result(
            restore_only_with_runtime_state=True
        )
        if not result["ok"] and not result["message"]:
            result["message"] = "Failed to restore directional trackpad runtime."
        return result

    async def _remove_directional_trackpad_runtime_for_reset(
        self,
        force_restart=False,
    ):
        result = await self._disable_directional_trackpad_source_runtime_result(
            force_restart=force_restart
        )
        if not result["ok"] and not result["message"]:
            result["message"] = "Failed to restore directional trackpad runtime."
        return result

    def _remove_gyro_mount_matrix_fix_for_reset(self):
        state = self._get_gyro_mount_matrix_fix_state()
        changed = self._remove_gyro_mount_matrix_override(skip_external=True)
        message = ""
        if (
            state["managedOverrideExists"]
            and not state["managedOverrideOwned"]
        ):
            message = "Custom InputPlumber override present; skipped."

        return self._cleanup_step_result(changed=changed, message=message)

    def _remove_plugin_runtime_files(self):
        changed = False
        runtime_dir = Path(decky.DECKY_PLUGIN_RUNTIME_DIR)
        for filename in (
            RUNTIME_INPUTPLUMBER_PROFILE_FILENAME,
            HOME_BUTTON_OVERRIDE_PROFILE_FILENAME,
            DIRECTIONAL_TRACKPAD_BACKUP_FILENAME,
        ):
            path = runtime_dir / filename
            if not path.exists():
                continue
            if path.is_dir():
                raise IsADirectoryError(str(path))
            path.unlink()
            changed = True

        self._directional_trackpad_backup = None

        try:
            runtime_dir.rmdir()
        except OSError:
            pass

        return self._cleanup_step_result(changed=changed)

    def _get_managed_gamescope_profile_paths(self):
        paths = []
        for attribute_name in (
            "managed_profile_path",
            "legacy_managed_green_tint_profile_path",
            "legacy_managed_base_profile_path",
        ):
            path = getattr(self.gamescope_display_profiles, attribute_name, None)
            if path is not None:
                paths.append(Path(path))
        return paths

    def _cleanup_gamescope_display_profiles_for_reset(self):
        changed = any(
            path.exists() for path in self._get_managed_gamescope_profile_paths()
        )
        self.gamescope_display_profiles.cleanup_managed_files()
        return self._cleanup_step_result(changed=changed)

    def _reset_settings_for_reset(self):
        self.settings_store.reset_settings()
        return self._cleanup_step_result(changed=True)

    async def reset_plugin_state(self):
        async with self._remaining_battery_time_transition_lock:
            return await self._reset_plugin_state_locked()

    async def _reset_plugin_state_locked(self):
        steps = []
        force_inputplumber_restart = bool(
            self._startup_target_active
            or self._temporary_target_mode is not None
        )

        await self._run_cleanup_step(
            steps,
            "stopControllerModeMonitor",
            self.stop_controller_mode_monitor,
        )
        await self._run_cleanup_step(steps, "stopControllerMappings", self._mapping_runtime.stop)
        await self._run_cleanup_step(
            steps,
            "stopRemainingBatteryTimeBridge",
            self.stop_remaining_battery_time_bridge,
        )
        await self._run_cleanup_step(
            steps,
            "resetRuntimeFlags",
            self._reset_runtime_flags_for_reset,
        )
        await self._run_cleanup_step(
            steps,
            "stopHomeButtonListener",
            self.stop_home_button_listener,
        )
        await self._run_cleanup_step(
            steps,
            "restoreInputPlumberProfile",
            self._restore_or_sanitize_inputplumber_profiles_for_reset,
        )
        await self._run_cleanup_step(
            steps,
            "stopBrightnessDialFixer",
            self.stop_brightness_dial_fixer,
        )
        await self._run_cleanup_step(
            steps,
            "releaseTrackpadMouseGrab",
            self._release_zotac_mouse_device_for_reset,
        )
        await self._run_cleanup_step(
            steps,
            "stopTrackpadLatchRemapper",
            self._stop_trackpad_latch_remapper,
        )
        gyro_mount_matrix_step = await self._run_cleanup_step(
            steps,
            "removeGyroMountMatrixFix",
            self._remove_gyro_mount_matrix_fix_for_reset,
        )
        force_inputplumber_restart = bool(
            force_inputplumber_restart or gyro_mount_matrix_step["changed"]
        )
        await self._run_cleanup_step(
            steps,
            "removeDirectionalTrackpadRuntime",
            lambda: self._remove_directional_trackpad_runtime_for_reset(
                force_restart=force_inputplumber_restart
            ),
        )
        await self._run_cleanup_step(
            steps,
            "stopRumbleFixer",
            self.stop_rumble_fixer,
        )
        await self._run_cleanup_step(
            steps,
            "removeRuntimeFiles",
            self._remove_plugin_runtime_files,
        )
        await self._run_cleanup_step(
            steps,
            "removeGamescopeDisplayProfiles",
            self._cleanup_gamescope_display_profiles_for_reset,
        )
        await self._run_cleanup_step(
            steps,
            "resetSettings",
            self._reset_settings_for_reset,
        )

        self._set_status("disabled", DISABLED_MESSAGE)
        ok = all(step["ok"] for step in steps)
        return {
            "ok": ok,
            "settings": self.get_settings(),
            "status": self.get_status(),
            "steps": steps,
        }

    async def cleanup_for_unload(self):
        async with self._remaining_battery_time_transition_lock:
            self._remaining_battery_time_accepting_changes = False
            return await self._cleanup_for_unload_locked()

    async def _cleanup_for_unload_locked(self):
        steps = []
        await self._run_cleanup_step(
            steps,
            "stopControllerModeMonitor",
            self.stop_controller_mode_monitor,
        )
        await self._run_cleanup_step(steps, "stopControllerMappings", self._mapping_runtime.stop)
        await self._run_cleanup_step(
            steps,
            "stopRemainingBatteryTimeBridge",
            lambda: self.stop_remaining_battery_time_bridge(timeout=1.0),
        )
        await self._run_cleanup_step(
            steps,
            "resetRuntimeFlags",
            self._reset_runtime_flags_for_unload,
        )
        await self._run_cleanup_step(
            steps,
            "stopHomeButtonListener",
            self.stop_home_button_listener_for_unload,
        )
        await self._run_cleanup_step(
            steps,
            "restoreInputPlumberProfile",
            self._restore_inputplumber_profiles_for_unload,
        )
        await self._run_cleanup_step(
            steps,
            "stopBrightnessDialFixer",
            self.stop_brightness_dial_fixer_for_unload,
        )
        await self._run_cleanup_step(
            steps,
            "releaseTrackpadMouseGrab",
            self._release_zotac_mouse_device_cleanup_result,
        )
        await self._run_cleanup_step(
            steps,
            "stopTrackpadLatchRemapper",
            self._stop_trackpad_latch_remapper,
        )
        await self._run_cleanup_step(
            steps,
            "removeDirectionalTrackpadRuntime",
            self._remove_directional_trackpad_runtime_for_unload,
        )
        await self._run_cleanup_step(
            steps,
            "stopRumbleFixer",
            self.stop_rumble_fixer_for_unload,
        )

        return {
            "ok": all(step["ok"] for step in steps),
            "steps": steps,
        }

    async def cleanup(self):
        return await self.cleanup_for_unload()


class Plugin:
    def __init__(self, service=None):
        self.loop = None
        self.startup_task = None
        self.service = service or DeckyZoneService()
        self.fan_control = FanControl(decky.DECKY_PLUGIN_SETTINGS_DIR, decky.DECKY_HOME)
        self.cpu_boost = CpuBoost(decky.DECKY_PLUGIN_SETTINGS_DIR, decky.DECKY_HOME, decky.DECKY_USER)
        self.native_performance_events = NativePerformanceEvents(
            decky.DECKY_HOME, lambda: decky.emit(NATIVE_PERFORMANCE_STATUS_EVENT), decky.logger
        )
        self._controller_operation_lock = asyncio.Lock()
        self._controller_initialized = asyncio.Event()
        self._controller_initializing = False
        self._inputplumber_update_requested = False
        self._inputplumber_update_task = None
        self._inputplumber_update_preparing = False
        self._closing = False
        self._controller_startup_deferred = False

    async def _controller_operation(self, action, *args, wait_for_update=False):
        if self._closing:
            raise RuntimeError("DeckyZone is stopping.")
        await self._controller_initialized.wait()
        if self._controller_startup_deferred:
            raise RuntimeError("InputPlumber recovery failed. Restore the SteamOS InputPlumber version first.")
        if self._inputplumber_update_requested and not wait_for_update:
            raise RuntimeError("Wait for the InputPlumber update to finish.")
        await self._wait_for_startup_task()
        async with self._controller_operation_lock:
            if self._closing:
                raise RuntimeError("DeckyZone is stopping.")
            if self._controller_startup_deferred:
                raise RuntimeError("InputPlumber recovery failed. Restore the SteamOS InputPlumber version first.")
            if self._inputplumber_update_requested and not wait_for_update:
                raise RuntimeError("Wait for the InputPlumber update to finish.")
            result = action(*args)
            return await result if asyncio.iscoroutine(result) else result

    async def get_inputplumber_update_status(self, check_latest=False):
        result = await self.service.get_inputplumber_update_status(check_latest)
        result["busy"] = self._inputplumber_update_requested
        return result

    async def update_inputplumber(self, restore=False, expected_version=None):
        if self._closing:
            raise RuntimeError("DeckyZone is stopping.")
        if self._inputplumber_update_requested:
            raise RuntimeError("An InputPlumber update is already running.")
        self._inputplumber_update_requested = True
        self._inputplumber_update_preparing = True

        async def run_update():
            try:
                async with self._controller_operation_lock:
                    await self._controller_initialized.wait()
                    await self._wait_for_startup_task()
                    try:
                        version = await self.service.prepare_inputplumber_update(
                            restore, expected_version
                        )
                        # Preparation only stages release files. Once listeners or
                        # the service can change, shutdown must await the transaction.
                        self._inputplumber_update_preparing = False
                        result = await self.service.apply_inputplumber_update(
                            version, restore=restore
                        )
                        if result["ok"] and self._controller_startup_deferred:
                            await self.service.start_controller_mode_monitor()
                            self._controller_startup_deferred = False
                        return result
                    except Exception as error:
                        message = f"InputPlumber update failed: {error}"
                        self.service.logger.warning(message)
                        self.service._set_status("failed", message)
                        return {
                            "ok": False,
                            "status": self.service.get_status(),
                            "settings": self.service.get_settings(),
                            "update": await self.service.get_inputplumber_update_status(),
                        }
            finally:
                self._inputplumber_update_requested = False
                self._inputplumber_update_preparing = False

        task = asyncio.create_task(run_update())
        self._inputplumber_update_task = task
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            # A cancelled RPC must not release the gate while a switch thread runs.
            try:
                await asyncio.shield(task)
            finally:
                raise
        finally:
            if self._inputplumber_update_task is task and task.done():
                self._inputplumber_update_task = None
                self._inputplumber_update_requested = False
                self._inputplumber_update_preparing = False

    async def _cancel_startup_task(self, timeout=None):
        step = {
            "name": "cancelStartupTask",
            "ok": True,
            "changed": False,
            "message": "",
        }
        if self.startup_task is None:
            return step

        if self.startup_task.done():
            self.startup_task = None
            return step

        step["changed"] = True
        self.startup_task.cancel()
        if timeout is None:
            try:
                await self.startup_task
            except asyncio.CancelledError:
                pass
            except Exception as error:
                step["ok"] = False
                step["message"] = str(error)
                decky.logger.warning(f"Failed to cancel startup apply task: {error}")
            finally:
                self.startup_task = None
            return step

        done, pending = await asyncio.wait({self.startup_task}, timeout=timeout)
        if pending:
            step["ok"] = False
            step["message"] = "Startup apply task did not stop before cleanup timeout."
            return step

        try:
            next(iter(done)).result()
        except asyncio.CancelledError:
            pass
        except Exception as error:
            step["ok"] = False
            step["message"] = str(error)
            decky.logger.warning(f"Failed to cancel startup apply task: {error}")

        self.startup_task = None

        return step

    def _request_startup_task_cancel_for_unload(self):
        step = {
            "name": "cancelStartupTask",
            "ok": True,
            "changed": False,
            "message": "",
        }
        if self.startup_task is None:
            return step

        if self.startup_task.done():
            self.startup_task = None
            return step

        self.startup_task.cancel()
        self.startup_task = None
        step["changed"] = True
        step["message"] = "Startup apply task cancel requested without waiting."
        return step

    def _normalize_cleanup_step_result(self, name, result):
        if hasattr(self.service, "_normalize_cleanup_step_result"):
            return self.service._normalize_cleanup_step_result(name, result)

        if isinstance(result, dict):
            return {
                "name": name,
                "ok": bool(result.get("ok", True)),
                "changed": bool(result.get("changed", False)),
                "message": str(result.get("message") or ""),
            }

        if isinstance(result, bool):
            return {
                "name": name,
                "ok": result,
                "changed": False,
                "message": "" if result else "Action reported failure.",
            }

        return {
            "name": name,
            "ok": True,
            "changed": False,
            "message": "",
        }

    async def _run_cleanup_step(self, steps, name, action):
        decky.logger.info(f"DeckyZone cleanup step {name} starting")
        started_at = time.monotonic()
        try:
            result = action()
            if asyncio.iscoroutine(result):
                result = await result
            step = self._normalize_cleanup_step_result(name, result)
        except subprocess.CalledProcessError as error:
            detail = (error.stderr or error.stdout or str(error)).strip()
            step = {
                "name": name,
                "ok": False,
                "changed": False,
                "message": detail,
            }
        except Exception as error:
            step = {
                "name": name,
                "ok": False,
                "changed": False,
                "message": str(error),
            }

        step["elapsedSeconds"] = time.monotonic() - started_at
        steps.append(step)
        _log_cleanup_step(decky.logger, step)
        return step

    async def _reset_plugin_cleanup(self):
        steps = []
        boost_step = await self._run_cleanup_step(steps, "stopCpuBoost", lambda: self.cpu_boost.shutdown(reset=True))
        fan_step = await self._run_cleanup_step(steps, "stopFanControl", lambda: self.fan_control.shutdown(reset=True))
        native_step = await self._run_cleanup_step(
            steps, "removeNativePerformance", lambda: asyncio.to_thread(native_performance.cleanup),
        )
        startup_step = await self._run_cleanup_step(
            steps,
            "cancelStartupTask",
            self._cancel_startup_task,
        )
        if hasattr(self.service, "reset_plugin_state"):
            result = await self.service.reset_plugin_state()
        else:
            if hasattr(self.service, "cleanup"):
                await self.service.cleanup()
            else:
                if hasattr(self.service, "stop_brightness_dial_fixer"):
                    await self.service.stop_brightness_dial_fixer()
                if hasattr(self.service, "stop_remaining_battery_time_bridge"):
                    await self.service.stop_remaining_battery_time_bridge()
                await self.service.stop_rumble_fixer()
            if hasattr(self.service, "remove_gamescope_display_profiles"):
                self.service.remove_gamescope_display_profiles()
            plugin_settings.reset_settings()
            result = {
                "ok": True,
                "settings": self.service.get_settings(),
                "status": self.service.get_status(),
                "steps": [],
            }

        steps = [boost_step, fan_step, native_step, startup_step, *result.get("steps", [])]
        result["steps"] = steps
        result["ok"] = bool(
            boost_step["ok"] and fan_step["ok"] and native_step["ok"]
            and startup_step["ok"] and result.get("ok", True)
        )
        return result

    def _log_cleanup_result(self, action_name, result):
        elapsed = sum(
            step.get("elapsedSeconds", 0)
            for step in result.get("steps", [])
            if isinstance(step.get("elapsedSeconds"), (int, float))
        )
        decky.logger.info(
            f"DeckyZone {action_name} cleanup finished: "
            f"ok={result.get('ok')} elapsed={elapsed:.3f}s"
        )

    async def get_status(self):
        return self.service.get_status()

    async def get_settings(self):
        return self.service.get_settings()

    async def get_fan_control_status(self):
        return await asyncio.to_thread(self.fan_control.status)

    async def _fan_control_result(self, operation):
        try:
            return {"ok": True, "state": await operation()}
        except Exception as error:
            # Decky's exception transport otherwise hides actionable validation
            # messages behind a generic "Python Exception".
            return {"ok": False, "error": str(error)}

    async def set_fan_control_mode(self, mode, revision=None):
        return await self._fan_control_result(lambda: self.fan_control.set_mode(mode, revision))

    async def set_manual_fan_speed(self, speed, revision):
        return await self._fan_control_result(lambda: self.fan_control.set_manual_speed(speed, revision))

    async def save_fan_curve(self, curve, revision):
        return await self._fan_control_result(lambda: self.fan_control.save_curve(curve, revision))

    async def get_powercontrol_fan_profiles(self):
        return await self.fan_control.imports()

    async def get_native_performance_status(self):
        return await asyncio.to_thread(native_performance.get_status)

    async def get_cpu_boost_status(self):
        return await self.cpu_boost.status()

    async def set_cpu_boost_enabled(self, enabled):
        try:
            return {"ok": True, "state": await self.cpu_boost.set_enabled(enabled)}
        except Exception as error:
            return {"ok": False, "error": str(error), "state": await self.cpu_boost.status()}

    async def set_native_performance_enabled(self, enabled):
        if self._closing:
            raise RuntimeError("DeckyZone is stopping.")
        await self._controller_initialized.wait()
        async with self._controller_operation_lock:
            if self._closing:
                raise RuntimeError("DeckyZone is stopping.")
            update = await self.service.get_plugin_update_status()
            if update.get("phase") == "restarting":
                raise RuntimeError("Wait for the plugin update to finish.")
            task = asyncio.create_task(asyncio.to_thread(native_performance.set_enabled, enabled))
            try:
                return await asyncio.shield(task)
            except asyncio.CancelledError:
                try:
                    await asyncio.shield(task)
                except Exception:
                    pass
                raise
            finally:
                self.native_performance_events.changed()

    async def get_debug_info(self):
        return self.service.get_debug_info()

    async def get_support_report(self):
        runtime_snapshot = self.service._get_debug_runtime_snapshot()
        statuses = await asyncio.gather(
            asyncio.to_thread(native_performance.get_report_status),
            self.cpu_boost.status(),
            asyncio.to_thread(self.fan_control.status),
            return_exceptions=True,
        )
        diagnostics = {
            name: {"error": str(value)} if isinstance(value, Exception) else value
            for name, value in zip(("native_status", "boost_status", "fan_status"), statuses)
        }
        return await asyncio.to_thread(
            self.service.get_support_report,
            runtime_snapshot=runtime_snapshot,
            **diagnostics,
        )

    async def save_support_report(self, report_text):
        return await asyncio.to_thread(
            self.service.save_support_report,
            report_text,
        )

    async def reset_plugin(self):
        result = await self._controller_operation(self._reset_plugin_cleanup)
        self._log_cleanup_result("reset", result)
        return result

    async def set_home_button_enabled(self, enabled):
        return await self._controller_operation(self.service.set_home_button_enabled, enabled)

    async def set_legacy_layout_enabled(self, enabled):
        return self.service.set_legacy_layout_enabled(enabled)

    async def set_controller_mode(self, mode):
        return await self._controller_operation(self.service.set_controller_mode, mode)

    async def set_rumble_enabled(self, enabled):
        return await self._controller_operation(self.service.set_rumble_enabled, enabled)

    async def set_rumble_intensity(self, intensity):
        return await self._controller_operation(self.service.set_rumble_intensity, intensity)

    async def set_brightness_dial_fix_enabled(self, enabled):
        return await self._controller_operation(self.service.set_brightness_dial_fix_enabled, enabled)

    async def set_gyro_mount_matrix_fix_enabled(self, enabled):
        return await self._controller_operation(self.service.set_gyro_mount_matrix_fix_enabled, enabled)

    async def set_trackpad_mode(self, mode):
        if hasattr(self.service, "_save_global_trackpad_mode"):
            return await self._controller_operation(
                self.service._save_global_trackpad_mode, mode
            )
        return await self._controller_operation(self.service.set_trackpad_mode, mode)

    async def set_trackpads_disabled(self, disabled):
        if hasattr(self.service, "_save_global_trackpad_mode"):
            mode = (
                trackpad_modes.TRACKPAD_MODE_DISABLED
                if disabled
                else trackpad_modes.TRACKPAD_MODE_DEFAULT
            )
            return await self._controller_operation(
                self.service._save_global_trackpad_mode, mode
            )
        return await self._controller_operation(
            self.service.set_trackpads_disabled, disabled
        )

    async def set_zotac_glyphs_enabled(self, enabled):
        return await self.service.set_zotac_glyphs_enabled(enabled)

    async def set_zotac_launch_animations_enabled(self, enabled):
        return await self.service.set_zotac_launch_animations_enabled(enabled)

    async def set_zotac_device_artwork_enabled(self, enabled):
        return await self.service.set_zotac_device_artwork_enabled(enabled)

    async def set_hide_unsupported_buttons_enabled(self, enabled):
        return await self.service.set_hide_unsupported_buttons_enabled(enabled)

    async def set_remaining_battery_time_fix_enabled(self, enabled):
        return await self.service.set_remaining_battery_time_fix_enabled(enabled)

    async def set_gamescope_zotac_profile_enabled(self, enabled):
        return await self.service.set_gamescope_zotac_profile_enabled(enabled)

    async def set_gamescope_green_tint_fix_enabled(self, enabled):
        return await self.service.set_gamescope_green_tint_fix_enabled(enabled)

    async def set_vram_size_gb(self, size_gb):
        return await self.service.set_vram_size_gb(size_gb)

    async def get_controller_mapping(self, app_id="0"):
        return self.service.get_controller_mapping(app_id)

    async def set_controller_mapping(self, app_id, profile, enabled=True):
        return await self._controller_operation(self.service.set_controller_mapping, app_id, profile, enabled)

    async def update_game_controller_settings(self, app_id, patch):
        return await self._controller_operation(self.service.update_game_controller_settings, app_id, patch)

    async def remove_game_settings(self, app_id):
        return await self._controller_operation(self.service.remove_game_settings, app_id)

    async def set_per_game_settings_enabled(self, app_id, enabled):
        return await self._controller_operation(self.service.set_per_game_settings_enabled, app_id, enabled)

    async def set_button_prompt_fix_enabled(self, app_id, enabled):
        return await self._controller_operation(self.service.set_button_prompt_fix_enabled, app_id, enabled)

    async def set_per_game_trackpad_mode(self, app_id, mode):
        if hasattr(self.service, "_save_per_game_trackpad_mode"):
            return await self._controller_operation(
                self.service._save_per_game_trackpad_mode, app_id, mode
            )
        return await self._controller_operation(
            self.service.set_per_game_trackpad_mode, app_id, mode
        )

    async def set_per_game_trackpads_disabled(self, app_id, disabled):
        if hasattr(self.service, "_save_per_game_trackpad_mode"):
            mode = (
                trackpad_modes.TRACKPAD_MODE_DISABLED
                if disabled
                else trackpad_modes.TRACKPAD_MODE_DEFAULT
            )
            return await self._controller_operation(
                self.service._save_per_game_trackpad_mode, app_id, mode
            )
        return await self._controller_operation(
            self.service.set_per_game_trackpads_disabled, app_id, disabled
        )

    async def set_per_game_rumble_enabled(self, app_id, enabled):
        return await self._controller_operation(self.service.set_per_game_rumble_enabled, app_id, enabled)

    async def set_per_game_rumble_intensity(self, app_id, intensity):
        return await self._controller_operation(self.service.set_per_game_rumble_intensity, app_id, intensity)

    async def set_per_game_m1_remap_target(self, app_id, target):
        return await self._controller_operation(self.service.set_per_game_m1_remap_target, app_id, target)

    async def set_per_game_m2_remap_target(self, app_id, target):
        return await self._controller_operation(self.service.set_per_game_m2_remap_target, app_id, target)

    async def _wait_for_startup_task(self):
        startup_task = self.startup_task
        if startup_task is None:
            return
        try:
            await asyncio.shield(startup_task)
        except asyncio.CancelledError:
            if asyncio.current_task().cancelling():
                raise
        finally:
            if self.startup_task is startup_task and startup_task.done():
                self.startup_task = None

    async def sync_per_game_target(self, app_id):
        if hasattr(self.service, "sync_per_game_target"):
            return await self._controller_operation(
                self.service.sync_per_game_target, app_id, wait_for_update=True
            )
        return await self._controller_operation(
            self.service.sync_missing_glyph_fix_target, app_id, wait_for_update=True
        )

    async def reapply_controller_profile(self):
        return await self._controller_operation(self.service.reapply_controller_profile)

    async def set_missing_glyph_fix_enabled(self, app_id, enabled):
        return await self.set_button_prompt_fix_enabled(app_id, enabled)

    async def set_missing_glyph_fix_trackpads_disabled(self, app_id, disabled):
        return await self.set_per_game_trackpads_disabled(app_id, disabled)

    async def sync_missing_glyph_fix_target(self, app_id):
        return await self.sync_per_game_target(app_id)

    async def test_rumble(self, app_id=None):
        return await self._controller_operation(self.service.test_rumble, app_id)

    async def get_latest_version_num(self):
        return await self.service.get_latest_version_num()

    async def get_update_release(self, channel, force=False):
        return await self.service.get_update_release(channel, force)

    async def set_update_channel(self, channel):
        return await self.service.set_update_channel(channel)

    async def get_release_notes(self, channel="stable"):
        return await self.service.get_release_notes(channel)

    async def _install_plugin_update(self, operation, *args):
        async def install():
            try:
                # The worker and its ExecStopPost use files in the plugin tree.
                # Stop them before the updater replaces that tree.
                await self.fan_control.shutdown()
                return await operation(*args)
            except BaseException:
                if not self._closing:
                    self.fan_control.closing = False
                    await self.fan_control.startup()
                raise

        return await self._controller_operation(install)

    async def ota_update(self, channel, target):
        return await self._install_plugin_update(self.service.ota_update, channel, target)

    async def get_plugin_update_status(self):
        return await self.service.get_plugin_update_status()

    async def prepare_plugin_update(self, channel, target):
        return await self._controller_operation(self.service.prepare_plugin_update, channel, target)

    async def activate_plugin_update(self):
        return await self._install_plugin_update(self.service.activate_plugin_update)

    async def _main(self):
        await self.native_performance_events.start()
        self._controller_initializing = True
        try:
            if self._closing:
                return
            await self._initialize_controller_runtime()
        except (Exception, asyncio.CancelledError):
            self._controller_startup_deferred = True
            raise
        finally:
            self._controller_initializing = False
            self._controller_initialized.set()

    async def _initialize_controller_runtime(self):
        self.loop = asyncio.get_event_loop()
        decky.logger.info("DeckyZone starting")
        if hasattr(self.service, "inputplumber_updater"):
            update_status = await self.service.get_inputplumber_update_status()
            if self._closing:
                return
            if update_status["supported"]:
                try:
                    recovered = await asyncio.to_thread(
                        self.service.inputplumber_updater.recover_pending
                    )
                    if recovered:
                        decky.logger.info("Recovered an interrupted InputPlumber change")
                    if self._closing:
                        return
                    repaired = await asyncio.to_thread(
                        self.service.inputplumber_updater.ensure_runtime_dependencies
                    )
                    if repaired:
                        decky.logger.info("Updated InputPlumber startup dependencies")
                except Exception as error:
                    message = f"InputPlumber recovery failed: {error}"
                    decky.logger.warning(message)
                    self.service._set_status("failed", message)
                    self._controller_startup_deferred = True
        if self._closing:
            return
        try:
            if await asyncio.to_thread(native_performance.restore_enabled):
                decky.logger.info("Updated enabled native performance bridge from bundled files")
        except Exception as error:
            decky.logger.warning(f"Could not restore native performance bridge: {error}")
        self.native_performance_events.changed()
        if self._closing:
            return
        await self.fan_control.startup()
        await self.cpu_boost.startup()
        await self.service.reconcile_remaining_battery_time_fix()
        settings = self.service.get_settings()
        if not self._controller_startup_deferred:
            await self.service.start_controller_mode_monitor()
            if settings["rumbleEnabled"]:
                await self.service.start_rumble_fixer()
        if (
            settings.get("remainingBatteryTimeFixEnabled", False)
            and hasattr(self.service, "start_remaining_battery_time_bridge")
        ):
            try:
                await self.service.start_remaining_battery_time_bridge(
                    retry_on_error=True,
                )
            except Exception as error:
                await self.service.stop_remaining_battery_time_bridge()
                decky.logger.warning(
                    "Failed to restore remaining battery time fix: "
                    f"{error}"
                )
        elif hasattr(self.service, "stop_remaining_battery_time_bridge"):
            await self.service.stop_remaining_battery_time_bridge()
        if (
            not self._closing
            and not self._controller_startup_deferred
            and self.service._is_startup_controller_runtime_required()
        ):
            self.startup_task = self.loop.create_task(self.service.apply_startup_mode())

    async def _begin_controller_cleanup(self):
        # Reject queued game switches before waiting for an in-flight update.
        self._closing = True
        await self.native_performance_events.close()
        update_task = self._inputplumber_update_task
        if update_task is not None and not update_task.done():
            if self._inputplumber_update_preparing:
                update_task.cancel()
            try:
                await asyncio.shield(update_task)
            except asyncio.CancelledError:
                if not update_task.cancelled():
                    raise
        if self._controller_initializing:
            await self._controller_initialized.wait()

    async def _unload(self):
        decky.logger.info("DeckyZone stopping")
        stopped = plugin_lifecycle.stop_method_listeners()
        decky.logger.info(f"Stopped {stopped} Decky method listener(s) before cleanup")
        await self._begin_controller_cleanup()
        async with self._controller_operation_lock:
            steps = []
            boost_step = await self._run_cleanup_step(steps, "stopCpuBoost", self.cpu_boost.shutdown)
            fan_step = await self._run_cleanup_step(steps, "stopFanControl", self.fan_control.shutdown)
            startup_step = await self._run_cleanup_step(
                steps,
                "cancelStartupTask",
                self._request_startup_task_cancel_for_unload,
            )

            if hasattr(self.service, "cleanup_for_unload"):
                result = await self.service.cleanup_for_unload()
            elif hasattr(self.service, "cleanup"):
                result = await self.service.cleanup()
            else:
                await self.service.stop_controller_mode_monitor()
                if hasattr(self.service, "stop_brightness_dial_fixer"):
                    await self.service.stop_brightness_dial_fixer()
                if hasattr(self.service, "stop_remaining_battery_time_bridge"):
                    await self.service.stop_remaining_battery_time_bridge()
                await self.service.stop_rumble_fixer()
                result = {
                    "ok": True,
                    "steps": [],
                }

            result["steps"] = [boost_step, fan_step, startup_step, *result.get("steps", [])]
            result["ok"] = bool(boost_step["ok"] and fan_step["ok"] and startup_step["ok"] and result.get("ok", True))
            self._log_cleanup_result("unload", result)

    async def _uninstall(self):
        decky.logger.info("DeckyZone uninstall")
        await self._begin_controller_cleanup()
        async with self._controller_operation_lock:
            result = await self._reset_plugin_cleanup()
            self._log_cleanup_result("uninstall", result)

    async def _migration(self):
        decky.logger.info("Migrating DeckyZone")
        decky.migrate_logs(
            os.path.join(
                decky.DECKY_USER_HOME,
                ".config",
                "deckyzone",
                "deckyzone.log",
            )
        )
        decky.migrate_settings(
            os.path.join(decky.DECKY_HOME, "settings", "deckyzone.json"),
            os.path.join(decky.DECKY_USER_HOME, ".config", "deckyzone"),
        )
        plugin_settings.migrate_startup_apply_setting()
        plugin_settings.migrate_hide_unsupported_buttons_setting()
        plugin_settings.migrate_zotac_artwork_settings()
        decky.migrate_runtime(
            os.path.join(decky.DECKY_HOME, "deckyzone"),
            os.path.join(decky.DECKY_USER_HOME, ".local", "share", "deckyzone"),
        )
