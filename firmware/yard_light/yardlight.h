// yardlight.h - the decisions of one outdoor light node, with no Arduino calls in it.
//
// The sketch reads the PIR and the light sensor, works out whether the sun is down,
// and calls update() every pass of loop(). update() says how bright the lamp should be
// and raises events (motion, dusk, dawn, alarm...). Because nothing in here touches a
// pin, the same file is compiled on a PC and tested there (test/test_yardlight.cpp),
// and yard_sim.py is a line-for-line Python copy of it.
//
// Times are milliseconds from millis(). Differences are taken as uint32_t, so the
// 49-day millis() wrap does no harm.
#pragma once
#include <stdint.h>

namespace yard {

enum Mode : uint8_t { MODE_OFF = 0, MODE_HOME = 1, MODE_AWAY = 2 };
enum Manual : uint8_t { MAN_AUTO = 0, MAN_ON = 1, MAN_OFF = 2 };

// Event bits, collected by update() and read with takeEvents().
enum : uint16_t {
  EV_MOTION       = 1 << 0,  // the PIR went from quiet to motion
  EV_DUSK         = 1 << 1,  // it got dark
  EV_DAWN         = 1 << 2,  // it got light (confirmed with the lamp off)
  EV_ALARM        = 1 << 3,  // motion while armed AWAY
  EV_SENSOR_FAULT = 1 << 4,  // the light sensor stopped making sense
  EV_SENSOR_OK    = 1 << 5,  // ...and came back
  EV_SELF_LIGHT   = 1 << 6,  // the sensor was reading our own lamp, not daylight
  EV_MANUAL_END   = 1 << 7,  // a manual ON/OFF ran out and went back to AUTO
};

struct Config {
  uint8_t  glow       = 15;    // % brightness all night with nobody about (0 = dark until motion)
  uint32_t hold_s     = 180;   // stay at full this long after the last motion
  float    dark_on    = 10;    // below this it's dark (lux with a BH1750, % with an LDR)
  float    dark_off   = 30;    // above this it's light again; the gap is the hysteresis
  uint32_t settle_s   = 120;   // a reading must stay past a threshold this long (clouds, headlights)
  uint32_t test_s     = 5;     // lamp off this long to check a dawn is real daylight
  uint32_t retest_s   = 900;   // after the lamp fooled us, wait this long before testing again
  bool     flash      = true;  // flash the lamp when an alarm starts
  uint32_t flash_s    = 30;    // ...for this long, then steady full
  uint32_t alarm_s    = 600;   // an alarm keeps the lamp at full this long unless disarmed
  uint32_t warmup_s   = 60;    // ignore the PIR this long after power-up (they false-trigger)
  uint32_t override_s = 3600;  // a manual ON/OFF goes back to AUTO after this long
};

struct Inputs {
  uint32_t now;       // millis()
  bool motion;        // PIR output
  float light;        // light sensor reading
  bool light_ok;      // false: sensor missing, shorted or open
  bool sun_known;     // the clock is set, so sun_down means something
  bool sun_down;      // the sun is below the horizon (computed, see sun.h)
};

class Light {
 public:
  Config cfg;

  void begin(uint32_t now, bool dark_at_start) {
    boot_ = now; dark_ = dark_at_start; level_ = 0; events_ = 0;
    cross_since_ = 0; crossing_ = false; testing_ = false; fooled_at_ = 0; no_test_ = false;
    motion_prev_ = false; last_motion_ = 0; ever_motion_ = false;
    alarm_ = false; manual_ = MAN_AUTO; mode_ = MODE_OFF; sensor_ok_ = true;
  }

  // ---- commands from MQTT ---------------------------------------------------------
  void setMode(Mode m, uint32_t now) {
    (void)now;
    if (m != MODE_AWAY) alarm_ = false;      // disarming (or HOME) ends an alarm
    mode_ = m;
  }
  void setManual(Manual m, uint32_t now) { manual_ = m; manual_at_ = now; }

  // ---- the decision, every loop() ----------------------------------------------------
  uint8_t update(const Inputs& in) {
    const uint32_t now = in.now;

    // Manual ON/OFF runs out.
    if (manual_ != MAN_AUTO && since(manual_at_, now) >= cfg.override_s * 1000UL) {
      manual_ = MAN_AUTO; events_ |= EV_MANUAL_END;
    }

    // Light sensor health.
    if (in.light_ok != sensor_ok_) {
      sensor_ok_ = in.light_ok;
      events_ |= sensor_ok_ ? EV_SENSOR_OK : EV_SENSOR_FAULT;
      crossing_ = false; testing_ = false;
    }

    // Is it dark?
    if (!sensor_ok_) {
      // No sensor: the sun decides, if we know the time. If not, keep the last answer.
      if (in.sun_known && in.sun_down != dark_) { dark_ = in.sun_down; events_ |= dark_ ? EV_DUSK : EV_DAWN; }
    } else if (testing_) {
      // The lamp is off for a dawn test. When the test time is up, believe the sensor.
      if (since(test_at_, now) >= cfg.test_s * 1000UL) {
        testing_ = false; crossing_ = false;
        if (in.light > cfg.dark_on) { dark_ = false; events_ |= EV_DAWN; }
        else { events_ |= EV_SELF_LIGHT; no_test_ = true; fooled_at_ = now; }
      }
    } else {
      // Hysteresis: dark below dark_on, light above dark_off, and it must stay there settle_s.
      bool past = dark_ ? (in.light > cfg.dark_off) : (in.light < cfg.dark_on);
      if (!past) {
        crossing_ = false;
      } else if (!crossing_) {
        crossing_ = true; cross_since_ = now;
      } else if (since(cross_since_, now) >= cfg.settle_s * 1000UL) {
        crossing_ = false;
        if (!dark_) {
          dark_ = true; events_ |= EV_DUSK;
        } else if (no_test_ && since(fooled_at_, now) < cfg.retest_s * 1000UL) {
          // the lamp fooled us a moment ago; wait before trying again
        } else {
          no_test_ = false;
          if (level_ == 0) { dark_ = false; events_ |= EV_DAWN; }   // lamp already off: it's daylight
          else { testing_ = true; test_at_ = now; }                // lamp on: switch it off and look
        }
      }
    }

    // Motion. The PIR is ignored while it warms up.
    bool warm = since(boot_, now) >= cfg.warmup_s * 1000UL;
    bool motion = warm && in.motion;
    if (motion && !motion_prev_) {
      events_ |= EV_MOTION;
      if (mode_ == MODE_AWAY && !alarm_) { alarm_ = true; alarm_at_ = now; events_ |= EV_ALARM; }
    }
    if (motion) { last_motion_ = now; ever_motion_ = true; }
    motion_prev_ = motion;
    if (alarm_ && since(alarm_at_, now) >= cfg.alarm_s * 1000UL) alarm_ = false;
    bool busy = motion || (ever_motion_ && since(last_motion_, now) < cfg.hold_s * 1000UL);

    // The level.
    uint8_t lvl;
    flashing_ = false;
    if (testing_) lvl = 0;
    else if (alarm_ && dark_) {
      if (cfg.flash && since(alarm_at_, now) < cfg.flash_s * 1000UL) {
        flashing_ = true;
        lvl = ((since(alarm_at_, now) / 500) % 2 == 0) ? 100 : 0;   // 1 Hz
      } else lvl = 100;
    }
    else if (manual_ == MAN_ON) lvl = 100;
    else if (manual_ == MAN_OFF) lvl = 0;
    else if (dark_) lvl = busy ? 100 : cfg.glow;
    else lvl = 0;
    level_ = lvl;
    return lvl;
  }

  uint16_t takeEvents() { uint16_t e = events_; events_ = 0; return e; }

  // ---- state, for the MQTT state message -------------------------------------------
  bool dark() const { return dark_; }
  bool alarm() const { return alarm_; }
  bool testing() const { return testing_; }
  bool flashing() const { return flashing_; }   // no fades while flashing
  bool sensorOk() const { return sensor_ok_; }
  Mode mode() const { return mode_; }
  Manual manual() const { return manual_; }
  uint8_t level() const { return level_; }

 private:
  static uint32_t since(uint32_t then, uint32_t now) { return now - then; }

  uint32_t boot_ = 0;
  bool dark_ = false;
  uint8_t level_ = 0;
  uint16_t events_ = 0;
  bool crossing_ = false; uint32_t cross_since_ = 0;
  bool testing_ = false;  uint32_t test_at_ = 0;
  bool no_test_ = false;  uint32_t fooled_at_ = 0;   // when the lamp last fooled the sensor
  bool motion_prev_ = false, ever_motion_ = false; uint32_t last_motion_ = 0;
  bool alarm_ = false; uint32_t alarm_at_ = 0;
  bool flashing_ = false;
  Manual manual_ = MAN_AUTO; uint32_t manual_at_ = 0;
  Mode mode_ = MODE_OFF;
  bool sensor_ok_ = true;
};

inline const char* modeName(Mode m) { return m == MODE_AWAY ? "AWAY" : m == MODE_HOME ? "HOME" : "OFF"; }
inline const char* manualName(Manual m) { return m == MAN_ON ? "ON" : m == MAN_OFF ? "OFF" : "AUTO"; }

}  // namespace yard
