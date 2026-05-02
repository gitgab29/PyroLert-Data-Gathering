/*
 * Pyrolert Sensor Node
 * ESP32 + 6x MQ + DHT22 + PMS7003 -> Bluetooth Classic (SPP)
 *
 * Streams 1 sample/sec as CSV line over Bluetooth after warmup.
 * Pair with: "Pyrolert_Node"
 *
 * CSV format (24 fields):
 *   millis, uptime_s, warmed,
 *   mq135, mq4, mq5, mq6, mq7, mq8,
 *   temp_c, hum_pct,
 *   pm1_0_cf1, pm2_5_cf1, pm10_cf1,
 *   pm1_0_atm, pm2_5_atm, pm10_atm,
 *   pcnt_0_3um, pcnt_0_5um, pcnt_1_0um, pcnt_2_5um, pcnt_5_0um, pcnt_10um,
 *   pms_valid
 */

#include "BluetoothSerial.h"
#include <DHT.h>

// ---------- Config ----------
#define BT_DEVICE_NAME    "Pyrolert_Node"
#define SAMPLE_INTERVAL   1000        // ms
#define WARMUP_SECONDS    180         // 3 min. Bump to 600+ for production data
#define DHT_PIN           19
#define DHT_TYPE          DHT22

// MQ analog pins
#define PIN_MQ135  36
#define PIN_MQ4    39
#define PIN_MQ5    34
#define PIN_MQ6    35
#define PIN_MQ7    32
#define PIN_MQ8    33

// PMS7003 on UART2
#define PMS_RX  16   // ESP32 RX2 <- PMS TX
#define PMS_TX  17   // ESP32 TX2 -> PMS RX
HardwareSerial PMSSerial(2);

// ---------- Globals ----------
BluetoothSerial SerialBT;
DHT dht(DHT_PIN, DHT_TYPE);

struct PMSData {
  // CF=1 factory standard (more sensitive, better for indoor air)
  uint16_t pm1_0_cf1 = 0;
  uint16_t pm2_5_cf1 = 0;
  uint16_t pm10_cf1  = 0;
  // Atmospheric environment (calibrated for outdoor)
  uint16_t pm1_0_atm = 0;
  uint16_t pm2_5_atm = 0;
  uint16_t pm10_atm  = 0;
  // Particle counts per 0.1L of air, by size bin
  uint16_t pcnt_0_3um = 0;
  uint16_t pcnt_0_5um = 0;
  uint16_t pcnt_1_0um = 0;
  uint16_t pcnt_2_5um = 0;
  uint16_t pcnt_5_0um = 0;
  uint16_t pcnt_10um  = 0;
  bool valid = false;
};

unsigned long bootMillis = 0;
unsigned long lastSampleMillis = 0;
PMSData latestPMS;

// ---------- PMS7003 parser ----------
// Frame: 32 bytes, starts with 0x42 0x4D
bool readPMS(PMSData &out) {
  static uint8_t buf[32];
  static uint8_t idx = 0;

  while (PMSSerial.available()) {
    uint8_t b = PMSSerial.read();
    if (idx == 0 && b != 0x42) continue;
    if (idx == 1 && b != 0x4D) { idx = 0; continue; }
    buf[idx++] = b;

    if (idx == 32) {
      idx = 0;
      // Verify checksum
      uint16_t checksum = 0;
      for (int i = 0; i < 30; i++) checksum += buf[i];
      uint16_t frameChecksum = (buf[30] << 8) | buf[31];
      if (checksum != frameChecksum) return false;

      // CF=1 readings (bytes 4-9) - more sensitive in clean air
      out.pm1_0_cf1 = (buf[4]  << 8) | buf[5];
      out.pm2_5_cf1 = (buf[6]  << 8) | buf[7];
      out.pm10_cf1  = (buf[8]  << 8) | buf[9];
      // Atmospheric readings (bytes 10-15)
      out.pm1_0_atm = (buf[10] << 8) | buf[11];
      out.pm2_5_atm = (buf[12] << 8) | buf[13];
      out.pm10_atm  = (buf[14] << 8) | buf[15];
      // Particle counts (bytes 16-27)
      out.pcnt_0_3um = (buf[16] << 8) | buf[17];
      out.pcnt_0_5um = (buf[18] << 8) | buf[19];
      out.pcnt_1_0um = (buf[20] << 8) | buf[21];
      out.pcnt_2_5um = (buf[22] << 8) | buf[23];
      out.pcnt_5_0um = (buf[24] << 8) | buf[25];
      out.pcnt_10um  = (buf[26] << 8) | buf[27];

      out.valid = true;
      return true;
    }
  }
  return false;
}

// ---------- Setup ----------
void setup() {
  Serial.begin(115200);
  delay(200);
  Serial.println("\n[Pyrolert] Booting...");

  // ADC config: 12-bit, 0-3.3V
  analogReadResolution(12);
  analogSetAttenuation(ADC_11db);

  dht.begin();
  PMSSerial.begin(9600, SERIAL_8N1, PMS_RX, PMS_TX);

  if (!SerialBT.begin(BT_DEVICE_NAME)) {
    Serial.println("[Pyrolert] BT init failed!");
    while (true) delay(1000);
  }
  Serial.printf("[Pyrolert] BT ready. Pair with: %s\n", BT_DEVICE_NAME);

  bootMillis = millis();
  Serial.printf("[Pyrolert] Warming up sensors for %d seconds...\n", WARMUP_SECONDS);
}

// ---------- Loop ----------
void loop() {
  // Continuously drain PMS UART so we always have a fresh frame
  readPMS(latestPMS);

  unsigned long now = millis();
  if (now - lastSampleMillis < SAMPLE_INTERVAL) return;
  lastSampleMillis = now;

  unsigned long uptimeSec = (now - bootMillis) / 1000;
  bool warmedUp = uptimeSec >= WARMUP_SECONDS;

  // Read MQ analogs
  int mq135 = analogRead(PIN_MQ135);
  int mq4   = analogRead(PIN_MQ4);
  int mq5   = analogRead(PIN_MQ5);
  int mq6   = analogRead(PIN_MQ6);
  int mq7   = analogRead(PIN_MQ7);
  int mq8   = analogRead(PIN_MQ8);

  // Read DHT22
  float temp = dht.readTemperature();
  float hum  = dht.readHumidity();
  if (isnan(temp)) temp = -999.0;
  if (isnan(hum))  hum  = -999.0;

  // Build CSV line
  char line[512];
  snprintf(line, sizeof(line),
    "%lu,%lu,%d,"
    "%d,%d,%d,%d,%d,%d,"
    "%.2f,%.2f,"
    "%u,%u,%u,"
    "%u,%u,%u,"
    "%u,%u,%u,%u,%u,%u,"
    "%d\n",
    now, uptimeSec, warmedUp ? 1 : 0,
    mq135, mq4, mq5, mq6, mq7, mq8,
    temp, hum,
    latestPMS.pm1_0_cf1, latestPMS.pm2_5_cf1, latestPMS.pm10_cf1,
    latestPMS.pm1_0_atm, latestPMS.pm2_5_atm, latestPMS.pm10_atm,
    latestPMS.pcnt_0_3um, latestPMS.pcnt_0_5um, latestPMS.pcnt_1_0um,
    latestPMS.pcnt_2_5um, latestPMS.pcnt_5_0um, latestPMS.pcnt_10um,
    latestPMS.valid ? 1 : 0
  );

  // Send over BT (only if a client is connected)
  if (SerialBT.hasClient()) {
    SerialBT.print(line);
  }

  // Also echo on USB serial for debugging
  Serial.print(line);
}
