import sys
import os
import time
import math
import logging
import threading
import tkinter as tk
from tkinter import ttk, scrolledtext
import serial
import serial.tools.list_ports
from queue import Queue, Empty

# Ensure we can import smartknob_io and proto_gen
current_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.append(current_dir)

try:
    from smartknob_io import Smartknob, SMARTKNOB_BAUD
    from proto_gen import smartknob_pb2
except ImportError as e:
    print(f"Error importing SmartKnob libraries: {e}")
    print("Make sure you are running this from the software/python directory and have built the protos.")
    sys.exit(1)

# Try importing pycaw for Windows volume control
try:
    from comtypes import CLSCTX_ALL
    from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
    PYCAW_AVAILABLE = True
except ImportError:
    PYCAW_AVAILABLE = False
    print("Warning: 'pycaw' or 'comtypes' not found. Volume control will be simulated.")
    print("Install with: pip install pycaw comtypes")

try:
    import pyautogui
    PYAUTOGUI_AVAILABLE = True
except ImportError:
    PYAUTOGUI_AVAILABLE = False
    print("Warning: 'pyautogui' not found. Scroll/Zoom will be simulated.")
    print("Install with: pip install pyautogui")

class SmartKnobDemoApp:
    def __init__(self, root):
        self.root = root
        self.sk = None
        self.serial_connection = None
        self.root.title("SmartKnob Controller")
        self.root.geometry("800x700")
        
        # Configure Dark Theme
        style = ttk.Style()
        style.theme_use('clam')
        
        # Colors
        self.bg_color = "#2b2b2b"
        self.fg_color = "#ffffff"
        self.accent_color = "#007acc"
        
        self.root.configure(bg=self.bg_color)
        style.configure(".", background=self.bg_color, foreground=self.fg_color)
        style.configure("TLabel", background=self.bg_color, foreground=self.fg_color, font=("Segoe UI", 12))
        style.configure("Header.TLabel", font=("Segoe UI", 24, "bold"), foreground=self.accent_color)
        style.configure("Subheader.TLabel", font=("Segoe UI", 14), foreground="#aaaaaa")
        style.configure("TProgressbar", thickness=20, troughcolor="#404040", background=self.accent_color)
        
        self.mode = "MENU"  # MENU, VOLUME, HAPTIC_PLAYGROUND, SCROLL, ZOOM, CALIBRATION
        self.menu_items = ["Volume Control", "Scroll Control", "Zoom Control", "Haptic Playground", "Calibration"]
        self.current_menu_index = 0
        
        self.volume_level = 50
        self.volume_interface = self._setup_volume_control()
        
        # Haptic Playground State
        self.haptic_textures = ["Coarse", "Fine", "Frictionless", "Spring Return", "On/Off Switch"]
        self.selected_texture_index = 0
        self.testing_texture = False

        # Scroll/Zoom State
        self.last_scroll_position = 0

        self.last_press_nonce = -1
        self.last_known_position = 0
        self.last_sent_config = None

        # UI Layout
        self._setup_ui()

    def _setup_ui(self):
        # Top Connection Bar
        conn_frame = ttk.Frame(self.root, padding="10")
        conn_frame.pack(fill=tk.X)
        
        ttk.Label(conn_frame, text="Port:").pack(side=tk.LEFT, padx=(0, 5))
        
        self.port_combo = ttk.Combobox(conn_frame, width=30)
        self.port_combo.pack(side=tk.LEFT, padx=(0, 5))
        
        self.btn_refresh = ttk.Button(conn_frame, text="Refresh", command=self._refresh_ports)
        self.btn_refresh.pack(side=tk.LEFT, padx=(0, 5))
        
        self.btn_connect = ttk.Button(conn_frame, text="Connect", command=self._toggle_connection)
        self.btn_connect.pack(side=tk.LEFT)

        self.status_label = ttk.Label(conn_frame, text="Disconnected", foreground="#ff0000")
        self.status_label.pack(side=tk.LEFT, padx=10)

        self._refresh_ports()

        # Main Content Area
        main_frame = ttk.Frame(self.root, padding="40")
        main_frame.pack(fill=tk.BOTH, expand=True)

        # Header
        self.label_mode = ttk.Label(main_frame, text="Not Connected", style="Header.TLabel")
        self.label_mode.pack(pady=(0, 10))
        
        self.label_desc = ttk.Label(main_frame, text="Select a serial port to connect", style="Subheader.TLabel")
        self.label_desc.pack(pady=(0, 40))

        # Content Area
        self.content_frame = ttk.Frame(main_frame)
        self.content_frame.pack(fill=tk.BOTH, expand=True)
        
        self.label_value = ttk.Label(self.content_frame, text="", font=("Segoe UI", 36))
        self.label_value.pack(pady=20)

        self.progress = ttk.Progressbar(self.content_frame, orient="horizontal", length=400, mode="determinate")
        self.progress.pack(pady=30)

        # Log Area
        log_frame = ttk.LabelFrame(self.root, text="Device Logs", padding="5")
        log_frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)
        
        self.log_text = scrolledtext.ScrolledText(log_frame, height=8, bg="#1e1e1e", fg="#d4d4d4", font=("Consolas", 9))
        self.log_text.pack(fill=tk.BOTH, expand=True)

    def _refresh_ports(self):
        ports = [p.device for p in serial.tools.list_ports.comports()]
        self.port_combo['values'] = ports
        if ports:
            self.port_combo.current(0)

    def _toggle_connection(self):
        if self.sk:
            self._disconnect()
        else:
            self._connect()

    def _connect(self):
        port = self.port_combo.get()
        if not port:
            self._log("No port selected.")
            return

        try:
            self._log(f"Connecting to {port}...")
            self.serial_connection = serial.Serial(port, SMARTKNOB_BAUD, timeout=1.0)
            self.sk = Smartknob(self.serial_connection)
            self.sk.start()
            
            self.sk.add_handler('smartknob_state', self._handle_state)
            self.sk.add_handler('log', self._handle_log)
            
            # Wait for connection (request state)
            self.sk.request_state()
            
            self.btn_connect.config(text="Disconnect")
            self.status_label.config(text="Connected", foreground="#00ff00")
            self.port_combo.config(state="disabled")
            self.btn_refresh.config(state="disabled")
            
            self.mode = "MENU"
            self._update_ui()
            self._update_knob_config()
            self._log("Connected successfully.")
            
        except Exception as e:
            self._log(f"Connection failed: {e}")
            self._disconnect()

    def _disconnect(self):
        if self.sk:
            self.sk.shutdown()
            self.sk = None
        
        if self.serial_connection and self.serial_connection.is_open:
            self.serial_connection.close()
            self.serial_connection = None

        self.btn_connect.config(text="Connect")
        self.status_label.config(text="Disconnected", foreground="#ff0000")
        self.port_combo.config(state="normal")
        self.btn_refresh.config(state="normal")
        
        self.label_mode.config(text="Not Connected")
        self.label_desc.config(text="Select a serial port to connect")
        self.label_value.config(text="")
        self._log("Disconnected.")

    def _log(self, message):
        self.root.after(0, lambda: self._append_log(message))

    def _append_log(self, message):
        self.log_text.insert(tk.END, f"{message}\n")
        self.log_text.see(tk.END)


    def _setup_volume_control(self):
        if not PYCAW_AVAILABLE:
            return None
        try:
            devices = AudioUtilities.GetSpeakers()
            interface = devices.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
            volume = interface.QueryInterface(IAudioEndpointVolume)
            # Get current volume
            current_vol = volume.GetMasterVolumeLevelScalar()
            self.volume_level = int(current_vol * 100)
            return volume
        except Exception as e:
            print(f"Failed to initialize volume control: {e}")
            return None

    def _set_system_volume(self, val_0_100):
        if self.volume_interface:
            try:
                # Clamp between 0.0 and 1.0
                scalar = max(0.0, min(1.0, val_0_100 / 100.0))
                self.volume_interface.SetMasterVolumeLevelScalar(scalar, None)
            except Exception as e:
                print(f"Error setting volume: {e}")

    def _toggle_mute(self):
        if self.volume_interface:
            try:
                muted = self.volume_interface.GetMute()
                self.volume_interface.SetMute(not muted, None)
                print(f"Mute toggled: {not muted}")
            except Exception as e:
                print(f"Error toggling mute: {e}")

    def _handle_log(self, log_message):
        msg = log_message.msg
        self._log(f"Device: {msg}")
        if self.mode == "CALIBRATION" and "Success!" in msg:
            self._log("Calibration complete! Returning to menu.")
            self.mode = "MENU"
            self.current_menu_index = 0
            self._update_knob_config()
            self._update_ui()

    def _handle_state(self, state):
        self.last_known_position = state.current_position

        # Handle Press (Debounced / Logic)
        if state.press_nonce != self.last_press_nonce:
            self.last_press_nonce = state.press_nonce
            self._on_press()

        # Handle Rotation based on Mode
        if self.mode == "MENU":
            # In menu, position maps to menu index
            idx = state.current_position
            # Clamp to menu bounds (though knob config should enforce this)
            idx = max(0, min(len(self.menu_items) - 1, idx))
            
            if idx != self.current_menu_index:
                self.current_menu_index = idx
                self._update_ui()
                # Update knob text to reflect selection
                self._update_knob_config(current_pos=idx)

        elif self.mode == "VOLUME":
            # In volume mode, position is volume 0-100
            # Position -1 is "Back"
            current_pos = state.current_position
            
            if current_pos == -1:
                # "Back" selected - just update UI/Text, don't change volume
                pass
            else:
                vol = max(0, min(100, current_pos))
                if vol != self.volume_level:
                    self.volume_level = vol
                    self._set_system_volume(self.volume_level)
                    self._update_ui()
            
            self._update_knob_config(current_pos=current_pos)

        elif self.mode == "HAPTIC_PLAYGROUND":
            if not self.testing_texture:
                # Selection Menu
                current_pos = state.current_position
                if current_pos == -1:
                    # "Back" selected - just update UI/Text, don't change
                    pass
                else:
                    idx = max(0, min(len(self.haptic_textures) - 1, current_pos))
                    if idx != self.selected_texture_index:
                        self.selected_texture_index = idx
                        self._update_ui()
                
                self._update_knob_config(current_pos=current_pos)
            else:
                # Testing mode - just let it be
                pass

        elif self.mode == "SCROLL" or self.mode == "ZOOM":
            # Infinite scroll, no "Back" position
            current_pos = state.current_position
            
            # Calculate delta
            delta = current_pos - self.last_scroll_position
            if delta != 0:
                self._perform_scroll(delta, self.mode)
                self.last_scroll_position = current_pos
            
            self._update_knob_config(current_pos=current_pos)

    def _perform_scroll(self, delta, mode):
        if not PYAUTOGUI_AVAILABLE:
            print(f"Simulated {mode}: {delta}")
            return
            
        clicks = delta * 100 # Scale factor
        if mode == "SCROLL":
            pyautogui.scroll(int(clicks))
        else:
            pyautogui.keyDown('ctrl')
            pyautogui.scroll(int(clicks))
            pyautogui.keyUp('ctrl')

    def _on_press(self):
        if self.mode == "MENU":
            # Enter selected mode
            selected = self.menu_items[self.current_menu_index]
            if selected == "Volume Control":
                self.mode = "VOLUME"
                # Sync volume
                if self.volume_interface:
                    self.volume_level = int(self.volume_interface.GetMasterVolumeLevelScalar() * 100)
            elif selected == "Haptic Playground":
                self.mode = "HAPTIC_PLAYGROUND"
                self.testing_texture = False
                self.selected_texture_index = 0
            elif selected == "Scroll Control":
                self.mode = "SCROLL"
                self.last_scroll_position = 0
            elif selected == "Zoom Control":
                self.mode = "ZOOM"
                self.last_scroll_position = 0
            elif selected == "Calibration":
                self.mode = "CALIBRATION"
            
            self._update_knob_config()
            self._update_ui()

        elif self.mode == "VOLUME":
            # Check if we are in the "Back" position
            if self.last_known_position == -1:
                print("Returning to Menu")
                self.mode = "MENU"
                self._update_knob_config()
                self._update_ui()
            else:
                # Normal click in volume range -> Mute
                self._toggle_mute()

        elif self.mode == "HAPTIC_PLAYGROUND":
            if not self.testing_texture:
                if self.last_known_position == -1:
                    self.mode = "MENU"
                else:
                    # Enter Test Mode
                    self.testing_texture = True
            else:
                # Exit Test Mode
                self.testing_texture = False
            self._update_knob_config()
            self._update_ui()
            
        elif self.mode == "SCROLL" or self.mode == "ZOOM":
            # Press to Exit
            self.mode = "MENU"
            self._update_knob_config()
            self._update_ui()

    def _update_knob_config(self, current_pos=None):
        c = smartknob_pb2.SmartKnobConfig()
        
        if self.mode == "MENU":
            if current_pos is not None:
                c.position = current_pos
            else:
                c.position = self.current_menu_index
                
            c.min_position = 0
            c.max_position = len(self.menu_items) - 1
            c.position_width_radians = math.radians(60) # Wide detents for menu
            c.detent_strength_unit = 0.7
            c.endstop_strength_unit = 1.0
            c.snap_point = 1.1
            # Use newline for better formatting
            c.text = f"MAIN MENU\n{self.menu_items[self.current_menu_index]}"
            c.led_hue = 170 # Blue/Purple
            
        elif self.mode == "VOLUME":
            if current_pos is not None:
                c.position = current_pos
            else:
                c.position = self.volume_level

            # Allow going to -1 for "Back"
            c.min_position = -1
            c.max_position = 100
            c.position_width_radians = math.radians(10) # Finer control
            c.detent_strength_unit = 0.5 # Lighter detents
            c.endstop_strength_unit = 1.0
            c.snap_point = 1.1
            
            if current_pos == -1:
                c.text = "BACK\nReturn to Menu"
                c.led_hue = 0 # Red
            else:
                c.text = f"VOLUME\n{self.volume_level}%"
                c.led_hue = 140 # Cyan

        elif self.mode == "HAPTIC_PLAYGROUND":
            if not self.testing_texture:
                # Selection Menu Config
                if current_pos is not None:
                    c.position = current_pos
                else:
                    c.position = self.selected_texture_index
                c.min_position = -1
                c.max_position = len(self.haptic_textures) - 1
                c.position_width_radians = math.radians(60)
                c.detent_strength_unit = 1.0
                c.snap_point = 1.1
                
                if current_pos == -1:
                    c.text = "BACK\nReturn to Menu"
                    c.led_hue = 0 # Red
                else:
                    c.text = f"TEXTURE\n{self.haptic_textures[self.selected_texture_index]}"
                    c.led_hue = 20 # Orange
            else:
                # Apply selected texture
                texture = self.haptic_textures[self.selected_texture_index]
                c.text = f"FEELING\n{texture}"
                c.led_hue = 90 # Green
                c.position = 0
                c.snap_point = 1.1
                
                if texture == "Coarse":
                    c.min_position = 0
                    c.max_position = 10
                    c.position_width_radians = math.radians(45)
                    c.detent_strength_unit = 3.0
                elif texture == "Fine":
                    c.min_position = 0
                    c.max_position = 100
                    c.position_width_radians = math.radians(5)
                    c.detent_strength_unit = 0.5
                elif texture == "Frictionless":
                    c.min_position = 0
                    c.max_position = 100
                    c.detent_strength_unit = 0
                elif texture == "Spring Return":
                    c.min_position = 0
                    c.max_position = 0
                    c.endstop_strength_unit = 2.0
                elif texture == "On/Off Switch":
                    c.min_position = 0
                    c.max_position = 1
                    c.position_width_radians = math.radians(60)
                    c.detent_strength_unit = 2.0

        elif self.mode == "SCROLL" or self.mode == "ZOOM":
            if current_pos is not None:
                c.position = current_pos
            else:
                c.position = 0 # Reset to 0 when entering

            c.min_position = 0
            c.max_position = -1 # Unbounded
            c.position_width_radians = math.radians(5) # Very fine
            c.detent_strength_unit = 0.2 # Very light
            c.snap_point = 1.1
            
            c.text = f"MODE\n{self.mode}"
            c.led_hue = 200 # Magenta

        elif self.mode == "CALIBRATION":
            c.position = 0
            c.min_position = 0
            c.max_position = 0
            c.text = "CALIBRATE\nDo Not Touch"
            c.led_hue = 30 # Orange

        # Only send config if it has changed
        if self.last_sent_config and c.SerializeToString(deterministic=True) == self.last_sent_config.SerializeToString(deterministic=True):
            return

        self.sk.set_config(c)
        self.last_sent_config = c

    def _update_ui(self):
        # Schedule UI update on main thread
        self.root.after(0, self._update_ui_impl)

    def _update_ui_impl(self):
        if self.mode == "MENU":
            self.label_mode.config(text="Main Menu")
            self.label_desc.config(text="Select an option")
            self.label_value.config(text=self.menu_items[self.current_menu_index])
            self.progress['value'] = 0
        elif self.mode == "VOLUME":
            self.label_mode.config(text="Volume Control")
            self.label_desc.config(text="Rotate to adjust, Click to mute")
            self.label_value.config(text=f"{self.volume_level}%")
            self.progress['value'] = self.volume_level
        elif self.mode == "HAPTIC_PLAYGROUND":
            self.label_mode.config(text="Haptic Playground")
            if not self.testing_texture:
                self.label_desc.config(text="Select a texture to feel")
                self.label_value.config(text=self.haptic_textures[self.selected_texture_index])
            else:
                self.label_desc.config(text="Press to exit")
                self.label_value.config(text=f"Feeling: {self.haptic_textures[self.selected_texture_index]}")
            self.progress['value'] = 0
        elif self.mode == "SCROLL" or self.mode == "ZOOM":
            self.label_mode.config(text=f"{self.mode} Control")
            self.label_desc.config(text="Rotate to act, Press to exit")
            self.label_value.config(text="Active")
            self.progress['value'] = 50
        elif self.mode == "CALIBRATION":
            self.label_mode.config(text="Calibration")
            self.label_desc.config(text="Calibrating motor...")
            self.label_value.config(text="DO NOT TOUCH")
            self.progress['value'] = 0

def main():
    logging.basicConfig(level=logging.INFO)
    
    # Start App
    root = tk.Tk()
    app = SmartKnobDemoApp(root)
    
    print("App running. Close window to exit.")
    root.mainloop()

if __name__ == "__main__":
    main()
