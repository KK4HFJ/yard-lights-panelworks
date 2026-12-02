// PC tests for yardlight.h and sun.h.  Build and run:
//
//   g++ -std=c++17 -Wall -Wextra -I firmware/yard_light test/test_yardlight.cpp -o test_yardlight && ./test_yardlight
//
// "./test_yardlight --cli" reads input lines from stdin and prints the level and events
// for each one. test/parity_test.py feeds the same lines to it and to yard_sim.py's Python
// copy of the logic and checks they agree, step by step.

// Arduino.h defines these as function-like macros; define them here too, so a clash with a
// name in the shared headers shows up on the PC and not on the first real build.
#define degrees(rad) ((rad) * 57.295779513082320876798154814105)
#define radians(deg) ((deg) * 0.017453292519943295769236907684886)
#define min(a, b) ((a) < (b) ? (a) : (b))
#define max(a, b) ((a) > (b) ? (a) : (b))
#define constrain(amt, low, high) ((amt) < (low) ? (low) : ((amt) > (high) ? (high) : (amt)))

#include "yardlight.h"
#include "sun.h"

#include <cmath>
#include <cstdio>
#include <cstring>
#include <iostream>
#include <sstream>
#include <string>

static int fails = 0, checks = 0;
#define CHECK(cond, msg) do { checks++; if (!(cond)) { fails++; std::printf("FAIL: %s (line %d)\n", msg, __LINE__); } } while (0)

using namespace yard;

// A small rig: one Light, a clock in seconds, and the inputs we change between steps.
struct Rig {
  Light L;
  uint32_t t = 0;              // ms
  Inputs in{0, false, 500, true, false, false};
  uint16_t ev = 0;             // events since the last clear
  Rig(bool dark = false) { L.begin(0, dark); }
  uint8_t step(uint32_t ms = 1000) {      // advance and update, 100 ms at a time
    uint8_t lvl = L.level();
    for (uint32_t done = 0; done < ms; done += 100) {
      t += 100; in.now = t; lvl = L.update(in); ev |= L.takeEvents();
    }
    return lvl;
  }
  uint8_t secs(uint32_t s) { return step(s * 1000); }
  bool got(uint16_t bit) { bool b = ev & bit; ev &= ~bit; return b; }
};

static void test_dusk_and_dawn() {
  Rig r;                                   // daytime, bright
  r.secs(5);
  CHECK(!r.L.dark() && r.L.level() == 0, "daylight: lamp off");
  r.in.light = 5; r.secs(60);
  CHECK(!r.L.dark(), "dark for 60 s isn't dusk yet (settle 120 s)");
  r.in.light = 50; r.secs(10);             // a cloud passed
  r.in.light = 5; r.secs(100);
  CHECK(!r.L.dark(), "the settle timer restarts after the reading comes back");
  r.secs(30);
  CHECK(r.L.dark() && r.got(EV_DUSK), "dark for 120 s: dusk");
  CHECK(r.L.level() == 15, "dusk: glow 15 %");
  r.in.light = 20; r.secs(300);
  CHECK(r.L.dark(), "between the thresholds (hysteresis): stays dark");
  r.in.light = 40; r.secs(121);
  CHECK(r.L.testing() && r.L.level() == 0, "light for 120 s with the lamp on: lamp off for a dawn test");
  r.secs(5);
  CHECK(!r.L.dark() && r.got(EV_DAWN), "still light with the lamp off: dawn");
  CHECK(r.L.level() == 0, "after dawn: lamp off");
}

static void test_self_light() {
  Rig r(true);                             // start dark
  r.in.light = 3; r.secs(2);
  CHECK(r.L.level() == 15, "starts dark, glowing");
  // The sensor can see the lamp: it reads 40 while the lamp is on, 3 when it's off.
  for (int i = 0; i < 122; i++) { r.in.light = r.L.level() > 0 ? 40 : 3; r.secs(1); }
  CHECK(r.L.testing() && r.L.level() == 0, "fooled: a dawn test starts, lamp off");
  for (int i = 0; i < 10; i++) { r.in.light = r.L.level() > 0 ? 40 : 3; r.secs(1); }
  CHECK(r.got(EV_SELF_LIGHT) && r.L.dark(), "lamp-off reading still dark: SELF_LIGHT, stays dark");
  CHECK(r.L.level() == 15, "lamp back on after the test");
  int tests = 0;
  for (int i = 0; i < 800; i++) { r.in.light = r.L.level() > 0 ? 40 : 3; r.secs(1); if (r.L.testing()) tests++; }
  CHECK(tests == 0, "no new dawn test for 15 minutes after being fooled");
  for (int i = 0; i < 300; i++) { r.in.light = r.L.level() > 0 ? 40 : 3; r.secs(1); if (r.L.testing()) tests++; }
  CHECK(tests > 0, "then it tries again");
}

static void test_motion() {
  Rig r(true);
  r.in.light = 2;
  r.in.motion = true; r.secs(5);
  CHECK(r.L.level() == 15 && !r.got(EV_MOTION), "PIR ignored for 60 s after power-up");
  r.in.motion = false; r.secs(60);
  r.in.motion = true; r.secs(1);
  CHECK(r.L.level() == 100 && r.got(EV_MOTION), "motion at night: full");
  r.in.motion = false; r.secs(170);
  CHECK(r.L.level() == 100, "held at full for 3 minutes after the last motion");
  r.secs(11);
  CHECK(r.L.level() == 15, "then back to glow");
  CHECK(!r.got(EV_ALARM), "no alarm when disarmed");
}

static void test_daytime_motion() {
  Rig r;
  r.secs(61);
  r.in.motion = true; r.secs(1);
  CHECK(r.L.level() == 0 && r.got(EV_MOTION), "daytime motion: event, lamp stays off");
}

static void test_alarm() {
  Rig r(true);
  r.in.light = 2; r.secs(61);
  r.L.setMode(MODE_AWAY, r.t);
  r.in.motion = true; r.step(100);
  CHECK(r.got(EV_ALARM) && r.L.alarm(), "AWAY + motion: alarm");
  CHECK(r.L.flashing(), "flashing");
  int ons = 0, offs = 0;
  for (int i = 0; i < 40; i++) { r.step(100); (r.L.level() == 100 ? ons : offs)++; }
  CHECK(ons > 10 && offs > 10, "it really flashes (on and off)");
  r.in.motion = false; r.secs(30);
  CHECK(!r.L.flashing() && r.L.level() == 100, "after 30 s: steady full");
  r.secs(400);
  CHECK(r.L.level() == 100, "still full: the alarm outlasts the 3-minute hold");
  r.in.motion = true; r.secs(1); r.in.motion = false;
  CHECK(!r.got(EV_ALARM), "more motion during an alarm: no second alarm event");
  r.L.setMode(MODE_OFF, r.t); r.secs(1);
  CHECK(!r.L.alarm(), "disarm ends the alarm");
  r.secs(200);
  CHECK(r.L.level() == 15, "back to glow");
}

static void test_alarm_timeout_and_home() {
  Rig r(true);
  r.in.light = 2; r.secs(61);
  r.L.setMode(MODE_AWAY, r.t);
  r.in.motion = true; r.secs(1); r.in.motion = false;
  r.secs(610);
  CHECK(!r.L.alarm() && r.L.level() == 15, "alarm ends by itself after 10 minutes");
  r.L.setMode(MODE_HOME, r.t);
  r.ev = 0;
  r.in.motion = true; r.secs(1); r.in.motion = false;
  CHECK(!r.got(EV_ALARM) && r.got(EV_MOTION), "HOME: motion, no alarm");
}

static void test_manual() {
  Rig r;
  r.secs(2);
  r.L.setManual(MAN_ON, r.t); r.secs(1);
  CHECK(r.L.level() == 100, "manual ON in daylight");
  r.secs(3600);
  CHECK(r.L.manual() == MAN_AUTO && r.got(EV_MANUAL_END) && r.L.level() == 0, "manual ON runs out after an hour");
  Rig n(true);
  n.in.light = 2; n.secs(61);
  n.L.setManual(MAN_OFF, n.t);
  n.L.setMode(MODE_AWAY, n.t);
  n.in.motion = true; n.secs(31);
  CHECK(n.L.level() == 100, "an alarm overrides manual OFF");
}

static void test_sensor_fault() {
  Rig r;
  r.in.light = 500; r.secs(2);
  r.in.light_ok = false; r.in.sun_known = true; r.in.sun_down = true; r.secs(1);
  CHECK(r.got(EV_SENSOR_FAULT) && r.L.dark() && r.L.level() == 15, "sensor fault after sunset: the sun decides, lamp glows");
  r.in.sun_down = false; r.secs(1);
  CHECK(!r.L.dark() && r.got(EV_DAWN), "sun up: lamp off");
  r.in.sun_known = false; r.in.sun_down = true; r.secs(1);
  CHECK(!r.L.dark(), "no clock: keeps the last answer");
  r.in.light_ok = true; r.secs(1);
  CHECK(r.got(EV_SENSOR_OK), "sensor back");
}

static void test_millis_wrap() {
  Rig r(true);
  r.L.begin(0xFFFFFFFFu - 30000, true);    // 30 s before millis() wraps
  r.t = 0xFFFFFFFFu - 30000;
  r.in.light = 2; r.secs(61);              // crosses the wrap
  r.in.motion = true; r.secs(1); r.in.motion = false;
  CHECK(r.L.level() == 100, "motion just after the millis() wrap");
  r.secs(181);
  CHECK(r.L.level() == 15, "hold timer works across the wrap");
}

struct SunCase { const char* name; double lat, lon; int y, m, d; double rise, set; };
static void test_sun() {
  // Reference times: astral 3.2 (UTC minutes after midnight). We must agree within 2 minutes.
  SunCase cases[] = {
    {"Celina TN", 36.55, -85.505, 2026, 12, 21, 770.6, 1349.8},
    {"Celina TN", 36.55, -85.505, 2027, 6, 21, 624.2, 63.2},
    {"Celina TN", 36.55, -85.505, 2027, 3, 20, 706.0, 1433.5},
    {"Balad Iraq", 33.94, 44.36, 2026, 12, 21, 244.0, 837.1},
    {"Balad Iraq", 33.94, 44.36, 2027, 6, 21, 112.0, 976.6},
    {"Balad Iraq", 33.94, 44.36, 2027, 3, 20, 187.1, 913.6},
    {"Massena NY", 44.93, -74.89, 2026, 12, 21, 754.8, 1280.7},
    {"Massena NY", 44.93, -74.89, 2027, 6, 21, 553.4, 49.1},
    {"Massena NY", 44.93, -74.89, 2027, 3, 20, 663.2, 1391.5},
  };
  auto diff = [](double a, double b) { double d = std::fmod(std::fabs(a - b), 1440.0); return d > 720 ? 1440 - d : d; };
  for (auto& c : cases) {
    double r, s;
    bool ok = sun::riseSet(c.y, c.m, c.d, c.lat, c.lon, &r, &s);
    char msg[160];
    std::snprintf(msg, sizeof msg, "%s %d-%02d-%02d: rise %.1f (want %.1f), set %.1f (want %.1f)",
                  c.name, c.y, c.m, c.d, r, c.rise, s, c.set);
    CHECK(ok && diff(r, c.rise) < 2.0 && diff(s, c.set) < 2.0, msg);
  }
  double r, s;
  CHECK(!sun::riseSet(2026, 12, 21, 78.2, 15.6, &r, &s), "Svalbard in December: no sunrise");
  sun::riseSet(2026, 12, 21, 36.55, -85.505, &r, &s);   // Celina: rise 12:51 UTC, set 22:30 UTC
  CHECK(sun::isDown(12 * 60, r, s) && !sun::isDown(18 * 60, r, s) && sun::isDown(23 * 60, r, s), "Celina isDown()");
  sun::riseSet(2027, 6, 21, 36.55, -85.505, &r, &s);    // set falls after midnight UTC
  CHECK(!sun::isDown(0 * 60 + 30, r, s) && sun::isDown(3 * 60, r, s) && !sun::isDown(20 * 60, r, s), "isDown() across midnight UTC");
  CHECK(sun::dayOfYear(2028, 3, 1) == 61 && sun::dayOfYear(2027, 3, 1) == 60, "leap years");
}

// ---- --cli: one line in, one line out -----------------------------------------------
// in:  "<ms> <motion 0/1> <light> <light_ok 0/1> <sun_known 0/1> <sun_down 0/1>"
//      or "mode OFF|HOME|AWAY <ms>", "manual AUTO|ON|OFF <ms>", "begin <ms> <dark 0/1>"
// out: "<level> <events> <dark> <alarm> <testing>" after update lines, "ok" otherwise
static int cli() {
  Light L; L.begin(0, false);
  std::string line;
  while (std::getline(std::cin, line)) {
    std::istringstream s(line);
    std::string w; s >> w;
    if (w == "begin") { unsigned long ms; int d; s >> ms >> d; L.begin(ms, d); std::cout << "ok\n"; }
    else if (w == "mode") { std::string m; unsigned long ms; s >> m >> ms;
      L.setMode(m == "AWAY" ? MODE_AWAY : m == "HOME" ? MODE_HOME : MODE_OFF, ms); std::cout << "ok\n"; }
    else if (w == "manual") { std::string m; unsigned long ms; s >> m >> ms;
      L.setManual(m == "ON" ? MAN_ON : m == "OFF" ? MAN_OFF : MAN_AUTO, ms); std::cout << "ok\n"; }
    else {
      Inputs in; int mo, ok, sk, sd;
      in.now = std::stoul(w); s >> mo >> in.light >> ok >> sk >> sd;
      in.motion = mo; in.light_ok = ok; in.sun_known = sk; in.sun_down = sd;
      int lvl = L.update(in);
      std::cout << lvl << " " << L.takeEvents() << " " << L.dark() << " " << L.alarm() << " " << L.testing() << "\n";
    }
    std::cout.flush();
  }
  return 0;
}

int main(int argc, char** argv) {
  if (argc > 1 && std::strcmp(argv[1], "--cli") == 0) return cli();
  test_dusk_and_dawn();
  test_self_light();
  test_motion();
  test_daytime_motion();
  test_alarm();
  test_alarm_timeout_and_home();
  test_manual();
  test_sensor_fault();
  test_millis_wrap();
  test_sun();
  std::printf("%d checks, %d failed\n", checks, fails);
  return fails ? 1 : 0;
}
