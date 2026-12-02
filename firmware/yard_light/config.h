// config.h - everything you change for your own yard. Wi-Fi and broker passwords go in
// secrets.h (copy secrets.example.h), so this file can be shared.
#pragma once

// ---- Which node is this? ---------------------------------------------------------------
// One node per area. Its MQTT topics are home/yard/<NODE_NAME>/...
#define NODE_NAME "driveway"

// ---- Light sensor: pick one -----------------------------------------------------------
// #define SENSOR_LDR     // an LDR (CdS cell) module on an analog pin. Reads 0-100 %, not lux.
// #define SENSOR_BH1750  // a BH1750 on I2C. Reads real lux; also tells us when it's missing.
#if !defined(SENSOR_LDR) && !defined(SENSOR_BH1750)
  #define SENSOR_LDR      // the default
#endif

// ---- Lamp: pick one ------------------------------------------------------------------
// #define LAMP_PIXELS 30  // WS2812 / NeoPixel LEDs: how many (1 = a dev board's onboard RGB LED)
// #define LAMP_PWM        // a 12 V LED lamp through a logic-level MOSFET (see the wiring diagram)
#if !defined(LAMP_PIXELS) && !defined(LAMP_PWM)
  #define LAMP_PIXELS 1   // the default: the board's own RGB LED, for a bench test
#endif

// Warm white for pixels (R, G, B at full). Pure white on cheap strips looks blue outdoors.
#define PIXEL_R 255
#define PIXEL_G 150
#define PIXEL_B 60

// ---- Pins ------------------------------------------------------------------------------
#if defined(BOARD_AXIOMETA)                 // Axiometa Genesis Mini (ESP32-S3)
  #define PIN_PIR     16                    // a module port's IO1 (P3, in place of the DHT11)
  #define PIN_LDR     1                     // CDS light sensor module in P4, IO0 (ADC1)
  #define PIN_SDA     8
  #define PIN_SCL     9
  #define PIN_PIXELS  21                    // onboard RGB LED
  #define PIN_LAMP    5
#elif defined(CONFIG_IDF_TARGET_ESP32S3)    // ESP32-S3-DevKitC and similar
  #define PIN_PIR     4
  #define PIN_LDR     1                     // ADC1 (ADC2 can't be read with Wi-Fi on)
  #define PIN_SDA     8
  #define PIN_SCL     9
  #define PIN_PIXELS  48                    // onboard RGB LED (38 on some v1.1 boards)
  #define PIN_LAMP    5
#else                                       // classic ESP32 DevKit (WROOM-32)
  #define PIN_PIR     27
  #define PIN_LDR     34                    // ADC1, input only
  #define PIN_SDA     21
  #define PIN_SCL     22
  #define PIN_PIXELS  26
  #define PIN_LAMP    25
#endif

// ---- Where you are (for the sunrise/sunset back-up) -------------------------------------
// Degrees; north and east are positive. These are Celina, Tennessee.
#define SITE_LAT   36.55
#define SITE_LON  -85.505
// Local time for the log and the panel, as a POSIX TZ string:
//   US Central "CST6CDT,M3.2.0,M11.1.0"   US Eastern "EST5EDT,M3.2.0,M11.1.0"
//   UK "GMT0BST,M3.5.0/1,M10.5.0"         Iraq "<+03>-3"
#define SITE_TZ   "CST6CDT,M3.2.0,M11.1.0"

// ---- Starting settings (all can be changed later over MQTT: home/yard/<node>/config/set) --
#if defined(SENSOR_BH1750)
  #define DEFAULT_DARK_ON   10.0   // lux: below this it's dusk
  #define DEFAULT_DARK_OFF  30.0   // lux: above this it's day
#else
  #define DEFAULT_DARK_ON   15.0   // % of the LDR's range
  #define DEFAULT_DARK_OFF  25.0
#endif
