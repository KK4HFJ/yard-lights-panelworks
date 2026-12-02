// sun.h - sunrise and sunset from latitude, longitude and the date (NOAA's equations).
//
// Used as the back-up "is it dark?" when the light sensor fails. Pure maths, no Arduino
// calls, so test/test_yardlight.cpp checks it on a PC against published times.
//
// Source: NOAA Global Monitoring Laboratory, "General Solar Position Calculations".
// Accurate to a minute or two away from the poles, which is plenty for a porch light.
#pragma once
#include <math.h>

namespace sun {

static const double PI_ = 3.14159265358979323846;
inline double rad(double d) { return d * PI_ / 180.0; }
inline double deg(double r) { return r * 180.0 / PI_; }

// Day of the year, 1 = 1 January.
inline int dayOfYear(int year, int month, int day) {
  static const int cum[12] = {0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334};
  bool leap = (year % 4 == 0 && year % 100 != 0) || year % 400 == 0;
  return cum[month - 1] + day + ((leap && month > 2) ? 1 : 0);
}

// Sunrise and sunset in minutes after midnight UTC (they can fall below 0 or past 1440;
// the caller wraps them into local time). lon is positive east, negative west.
// Returns false when the sun doesn't rise or doesn't set that day (polar day or night).
inline bool riseSet(int year, int month, int day, double lat, double lon,
                    double* rise_utc_min, double* set_utc_min) {
  int n = dayOfYear(year, month, day);
  bool leap = (year % 4 == 0 && year % 100 != 0) || year % 400 == 0;
  // The fractional year, in radians, taken at noon.
  double g = 2.0 * PI_ / (leap ? 366.0 : 365.0) * (n - 1);
  // Equation of time (minutes): how far the real sun runs ahead of or behind clock noon.
  double eqtime = 229.18 * (0.000075 + 0.001868 * cos(g) - 0.032077 * sin(g)
                            - 0.014615 * cos(2 * g) - 0.040849 * sin(2 * g));
  // Declination (radians): how far north or south of the equator the sun is today.
  double decl = 0.006918 - 0.399912 * cos(g) + 0.070257 * sin(g) - 0.006758 * cos(2 * g)
                + 0.000907 * sin(2 * g) - 0.002697 * cos(3 * g) + 0.00148 * sin(3 * g);
  // Hour angle of sunrise. 90.833 degrees is the zenith with refraction and the sun's radius.
  double c = cos(rad(90.833)) / (cos(rad(lat)) * cos(decl)) - tan(rad(lat)) * tan(decl);
  if (c > 1.0 || c < -1.0) return false;
  double ha = deg(acos(c));
  *rise_utc_min = 720.0 - 4.0 * (lon + ha) - eqtime;
  *set_utc_min  = 720.0 - 4.0 * (lon - ha) - eqtime;
  return true;
}

// Is the sun down at this UTC minute of the day? (Handles a sunset that falls after
// midnight UTC, which is normal in the Americas.)
inline bool isDown(double utc_min, double rise, double set) {
  auto wrap = [](double m) { m = fmod(m, 1440.0); return m < 0 ? m + 1440.0 : m; };
  double t = wrap(utc_min), r = wrap(rise), s = wrap(set);
  if (r < s) return t < r || t >= s;   // day lies between rise and set
  return t >= s && t < r;              // day wraps through midnight UTC
}

}  // namespace sun
