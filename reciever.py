"""
Pyrolert Bluetooth Receiver (Windows)
Connects to ESP32 via Classic Bluetooth SPP, logs CSV, supports live labeling.

Output folder is hardcoded to:
    C:\\Users\\gabri\\OneDrive\\Desktop\\PyroLert Data Gathering\\data

Usage:
    python pyrolert_receiver.py --port COM5

Find COM port:
    1. Pair "Pyrolert_Node" in Windows Bluetooth settings
    2. Control Panel -> Devices and Printers -> Right-click Pyrolert_Node -> Properties
    3. Hardware tab -> note the "Standard Serial over Bluetooth link (COMxx)"
       Use the OUTGOING port (Services tab shows direction).

Hotkeys while running:
    0 = none (baseline / no burning)
    1 = class_a (wood, paper, cloth, plastics)
    2 = class_c (electrical)
    3 = class_k (cooking oil, grease)
    s = print stats
    q = quit and save
"""

import argparse
import csv
import os
import re
import shutil
import sys
import time
import threading
from datetime import datetime
from pathlib import Path

import serial  # pip install pyserial

# Enable ANSI escape codes on Windows consoles (cmd.exe / older terminals)
os.system("")

try:
    import msvcrt  # Windows-only, for non-blocking key reads
except ImportError:
    print("This script is configured for Windows.")
    sys.exit(1)


# ===== HARDCODED OUTPUT FOLDER =====
OUTPUT_DIR = Path(r"C:\Users\gabri\OneDrive\Desktop\PyroLert Data Gathering\data")
# ====================================


SENSOR_HEADER = [
    "timestamp_iso",
    "esp_millis",
    "esp_uptime_s",
    "warmed_up",
    "mq135", "mq4", "mq5", "mq6", "mq7", "mq8",
    "temperature_c", "humidity_pct",
    "pm1_0_cf1", "pm2_5_cf1", "pm10_cf1",
    "pm1_0_atm", "pm2_5_atm", "pm10_atm",
    "pcnt_0_3um", "pcnt_0_5um", "pcnt_1_0um",
    "pcnt_2_5um", "pcnt_5_0um", "pcnt_10um",
    "pms_valid",
    "fire_class",      # none / class_a / class_c / class_k
    "material",        # free-text e.g. "newspaper", "vegetable oil"
    "session_id",      # same value across whole run
]

LABEL_MAP = {
    "0": "none",
    "1": "class_a",
    "2": "class_c",
    "3": "class_k",
}

LABEL_DESCRIPTIONS = {
    "none":    "baseline / no burning",
    "class_a": "ordinary combustibles (wood, paper, cloth, plastics)",
    "class_c": "electrical (wiring, appliances, electronics)",
    "class_k": "cooking oils and fats",
}

current_label = "none"
sample_count = 0
label_counts = {v: 0 for v in LABEL_MAP.values()}
stop_flag = False


def sanitize_filename(s: str) -> str:
    """Make a string safe for use in a Windows filename."""
    s = s.strip().lower()
    s = re.sub(r"[^a-z0-9]+", "_", s)
    s = s.strip("_")
    return s or "sample"


def prompt_session_metadata():
    """Interactive prompt at startup to capture fire class + material."""
    print("=" * 70)
    print("  PYROLERT DATA COLLECTION - SESSION SETUP")
    print("=" * 70)
    print()
    print("What will you be burning in this session?")
    print()
    print("  [0] None       - baseline / no burning / ambient air")
    print("  [1] Class A    - wood, paper, cardboard, cloth, plastics")
    print("  [2] Class C    - electrical (wiring, appliances, electronics)")
    print("  [3] Class K    - cooking oils, grease, fats")
    print()

    while True:
        choice = input("Select fire class [0-3]: ").strip()
        if choice in LABEL_MAP:
            fire_class = LABEL_MAP[choice]
            break
        print("  Invalid choice. Enter 0, 1, 2, or 3.")

    print(f"  -> {fire_class}: {LABEL_DESCRIPTIONS[fire_class]}")
    print()

    if fire_class == "none":
        material = input("Material description (optional, press Enter to skip): ").strip()
        if not material:
            material = "ambient"
    else:
        while True:
            material = input("What specific material? (e.g. 'newspaper', 'PVC wire', 'vegetable oil'): ").strip()
            if material:
                break
            print("  Material is required for fire-class sessions. Please describe it.")

    print()
    print(f"Session configured:")
    print(f"  Fire class : {fire_class}")
    print(f"  Material   : {material}")
    print()
    confirm = input("Start collection? [Y/n]: ").strip().lower()
    if confirm and confirm != "y":
        print("Cancelled.")
        sys.exit(0)

    return fire_class, material


def keyboard_listener():
    """Reads single keypresses without blocking."""
    global current_label, stop_flag
    while not stop_flag:
        if msvcrt.kbhit():
            ch = msvcrt.getch().decode(errors="ignore").lower()
            if ch == "q":
                print("\n[exit] Stopping...")
                stop_flag = True
                break
            elif ch == "s":
                print(f"\n[stats] samples={sample_count} current_label='{current_label}'")
                for lbl, n in label_counts.items():
                    if n > 0:
                        print(f"   {lbl}: {n}")
            elif ch in LABEL_MAP:
                current_label = LABEL_MAP[ch]
                print(f"\n[label] -> {current_label} ({LABEL_DESCRIPTIONS[current_label]})")
        time.sleep(0.05)


def parse_line(raw: str):
    """Parse one CSV line from ESP32. Returns dict or None."""
    parts = raw.strip().split(",")
    if len(parts) != 24:
        return None
    try:
        return {
            "esp_millis":      int(parts[0]),
            "esp_uptime_s":    int(parts[1]),
            "warmed_up":       int(parts[2]),
            "mq135":           int(parts[3]),
            "mq4":             int(parts[4]),
            "mq5":             int(parts[5]),
            "mq6":             int(parts[6]),
            "mq7":             int(parts[7]),
            "mq8":             int(parts[8]),
            "temperature_c":   float(parts[9]),
            "humidity_pct":    float(parts[10]),
            "pm1_0_cf1":       int(parts[11]),
            "pm2_5_cf1":       int(parts[12]),
            "pm10_cf1":        int(parts[13]),
            "pm1_0_atm":       int(parts[14]),
            "pm2_5_atm":       int(parts[15]),
            "pm10_atm":        int(parts[16]),
            "pcnt_0_3um":      int(parts[17]),
            "pcnt_0_5um":      int(parts[18]),
            "pcnt_1_0um":      int(parts[19]),
            "pcnt_2_5um":      int(parts[20]),
            "pcnt_5_0um":      int(parts[21]),
            "pcnt_10um":       int(parts[22]),
            "pms_valid":       int(parts[23]),
        }
    except ValueError:
        return None


def main():
    global sample_count, stop_flag, current_label

    parser = argparse.ArgumentParser()
    parser.add_argument("--port", required=True, help="COM port, e.g. COM5")
    parser.add_argument("--baud", type=int, default=115200)
    args = parser.parse_args()

    # Ensure output dir exists
    try:
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    except Exception as e:
        print(f"[error] Could not create output folder: {OUTPUT_DIR}")
        print(f"        {e}")
        sys.exit(1)

    # ---- Startup prompt ----
    fire_class, material = prompt_session_metadata()
    current_label = fire_class

    # Build filename: pyrolert_<class>_<material>_<timestamp>.csv
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    session_id = ts
    safe_material = sanitize_filename(material)
    filename = f"pyrolert_{fire_class}_{safe_material}_{ts}.csv"
    out_path = OUTPUT_DIR / filename

    print("=" * 70)
    print(f"[init] Output folder : {OUTPUT_DIR}")
    print(f"[init] CSV file      : {filename}")
    print(f"[init] Connecting to {args.port}...")

    try:
        ser = serial.Serial(args.port, args.baud, timeout=2)
    except serial.SerialException as e:
        print(f"[error] Could not open port: {e}")
        print("Tips: ensure device is paired, and use the OUTGOING COM port.")
        sys.exit(1)

    print(f"[init] Connected. Starting label: {current_label}")
    print(f"[init] Hotkeys: 0=none 1=class_a 2=class_c 3=class_k s=stats q=quit")
    print("-" * 120)

    # Start keyboard thread
    t = threading.Thread(target=keyboard_listener, daemon=True)
    t.start()

    file_exists = out_path.exists()
    csvfile = open(out_path, "a", newline="", encoding="utf-8")
    writer = csv.DictWriter(csvfile, fieldnames=SENSOR_HEADER)
    if not file_exists:
        writer.writeheader()
        csvfile.flush()

    try:
        while not stop_flag:
            try:
                raw = ser.readline().decode("utf-8", errors="ignore")
            except serial.SerialException as e:
                print(f"\n[error] Serial read failed: {e}")
                break

            if not raw:
                continue  # timeout

            parsed = parse_line(raw)
            if parsed is None:
                continue  # boot text or partial line

            row = {
                "timestamp_iso": datetime.now().isoformat(timespec="milliseconds"),
                **parsed,
                "fire_class":  current_label,
                "material":    material,
                "session_id":  session_id,
            }
            writer.writerow(row)
            csvfile.flush()

            sample_count += 1
            label_counts[current_label] = label_counts.get(current_label, 0) + 1

            # Single-line status that updates in place (using CF=1 PM values).
            # Compact so it fits on one terminal line; truncate to terminal width
            # so it never wraps (wrapping would defeat \r overwriting).
            warm = "WARM" if parsed["warmed_up"] else f"W{parsed['esp_uptime_s']:>3d}s"
            pms_ok = "OK" if parsed["pms_valid"] else "BAD"

            status = (
                f"[{warm}] #{sample_count:05d} | "
                f"MQ135={parsed['mq135']:4d} "
                f"MQ4={parsed['mq4']:4d} "
                f"MQ5={parsed['mq5']:4d} "
                f"MQ6={parsed['mq6']:4d} "
                f"MQ7={parsed['mq7']:4d} "
                f"MQ8={parsed['mq8']:4d} | "
                f"T={parsed['temperature_c']:5.1f}C "
                f"H={parsed['humidity_pct']:5.1f}% | "
                f"PM1={parsed['pm1_0_cf1']:4d} "
                f"PM2.5={parsed['pm2_5_cf1']:4d} "
                f"PM10={parsed['pm10_cf1']:4d} "
                f"p0.3={parsed['pcnt_0_3um']:5d} "
                f"[{pms_ok}] | {current_label}"
            )
            term_width = shutil.get_terminal_size((120, 20)).columns
            status = status[: max(1, term_width - 1)]
            # \r returns cursor to col 0; \033[2K clears the entire line
            sys.stdout.write("\r\033[2K" + status)
            sys.stdout.flush()

    except KeyboardInterrupt:
        print("\n[exit] Interrupted.")
    finally:
        stop_flag = True
        csvfile.close()
        ser.close()
        print(f"\n{'-' * 120}")
        print(f"[done] Wrote {sample_count} samples")
        print(f"[done] Saved to: {out_path}")
        print(f"[done] Material: {material}")
        print(f"[done] Per-class counts:")
        for lbl, n in label_counts.items():
            if n > 0:
                print(f"   {lbl}: {n}")


if __name__ == "__main__":
    main()