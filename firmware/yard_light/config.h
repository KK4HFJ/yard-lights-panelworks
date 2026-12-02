// config.h - everything you change for your own yard. Wi-Fi and broker passwords go in
// secrets.h (copy secrets.example.h), so this file can be shared.
#pragma once

// ---- Which node is this? ---------------------------------------------------------------
// One node per area. Its MQTT topics are home/yard/<NODE_NAME>/...
#ifndef NODE_NAME                           // or build with -DNODE_NAME=\"backdoor\"
  #define NODE_NAME "driveway"
#endif

// ---- Light sensor: pick one -----------------------------------------------------------
// #define SENSOR_LDR     // an LDR (CdS cell) module on an analog pin. Reads 0-100 %, not lux.
// #define SENSOR_BH1750  // a BH1750 on I2C. Reads real lux; also tells us when it's missing.
#if !defined(SENSOR_LDR) && !defined(SENSOR_BH1750)
  #define SENSOR_LDR      // the default
#endif
// Some LDR modules (the KY-018 type: pins S, +, -) read LOWER in brighter light. Cover the
// LDR: if the "light" % goes UP, uncomment this (or swap the module's + and - wires).
// #define LDR_INVERT

// ---- Lamp: pick one ------------------------------------------------------------------
// #define LAMP_BUILTIN    // the board's own LED on GPIO 2 (classic ESP32 DevKit), dimmed by PWM
// #define LAMP_PIXELS 30  // WS2812 / NeoPixel LEDs: how many (1 = an S3 board's onboard RGB LED)
// #define LAMP_PWM        // a 12 V LED lamp through a logic-level MOSFET (see the wiring diagram)
#if !defined(LAMP_PIXELS) && !defined(LAMP_PWM) && !defined(LAMP_BUILTIN) && defined(BOARD_AXIOMETA)
  #define LAMP_PIXELS 25  // the Axiometa's 5x5 matrix module
#endif
#if !defined(LAMP_PIXELS) && !defined(LAMP_PWM) && !defined(LAMP_BUILTIN)
  #if defined(CONFIG_IDF_TARGET_ESP32S3)
    #define LAMP_PIXELS 1 // the default on an S3: its onboard RGB LED, for a bench test
  #else
    #define LAMP_BUILTIN  // the default on a classic ESP32: its onboard LED
  #endif
#endif
#if defined(LAMP_BUILTIN)
  #define LAMP_PWM        // the onboard LED is driven like the MOSFET lamp, on its own pin
#endif

// Warm white for pixels (R, G, B at full). Pure white on cheap strips looks blue outdoors.
#define PIXEL_R 255
#define PIXEL_G 150
#define PIXEL_B 60

// ---- Pins ------------------------------------------------------------------------------
#if defined(BOARD_AXIOMETA)                 // Axiometa Genesis Mini (ESP32-S3)
  #define PIN_PIR     7                     // a PIR on P2 IO0 (in place of the buzzer)
  #define PIN_LDR     1                     // CDS light sensor module in P4, IO0 (ADC1)
  #define PIN_SDA     8
  #define PIN_SCL     9
  #define PIN_PIXELS  16                    // the 5x5 LED matrix module in P3 (data on IO1)
  #define PIN_LAMP    5
#elif defined(CONFIG_IDF_TARGET_ESP32S3)    // ESP32-S3-DevKitC and similar
  #define PIN_PIR     4
  #define PIN_LDR     1                     // ADC1 (ADC2 can't be read with Wi-Fi on)
  #define PIN_SDA     8
  #define PIN_SCL     9
  #define PIN_PIXELS  48                    // onboard RGB LED (38 on some v1.1 boards)
  #define PIN_LAMP    5
#else                                       // classic ESP32 DevKit (WROOM-32)
  #define PIN_PIR     25
  #define PIN_LDR     34                    // ADC1, input only
  #define PIN_SDA     21
  #define PIN_SCL     22
  #define PIN_PIXELS  26
  #define PIN_LAMP    32
#endif

#if defined(LAMP_BUILTIN)
  #undef PIN_LAMP
  #define PIN_LAMP    2                     // the classic DevKit's onboard LED (blue on most)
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
  #if defined(LDR_INVERT)
    #define DEFAULT_DARK_ON   45.0   // the KY-018 type has a narrow range: measured 68-70 % lit,
    #define DEFAULT_DARK_OFF  55.0   // 39-43 % covered (after inverting)
  #else
    #define DEFAULT_DARK_ON   15.0   // % of the LDR's range (the Axiometa CDS module reads ~70 %
    #define DEFAULT_DARK_OFF  25.0   // in room light, ~11 % covered)
  #endif
#endif
