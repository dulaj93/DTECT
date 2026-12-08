// =============================================================================
// D-TECT relay controller - Arduino Mega 2560
// After-Assembling Test Bench (TA-27-003)
//
// Serial: 115200 baud, newline-terminated ASCII commands (\n or \r\n,
// case-insensitive). Every reply is exactly one line starting with "OK" or
// "ERR <reason>". Full protocol: docs/firmware-protocol.md
//
// Safety model:
//   - At most ONE measurement route is active (max 4 of the 40 relays on).
//   - ROUTE always opens everything first (break-before-make).
//   - A and B routes are never on together.
//   - At most ONE supply (input-voltage) relay is on, break-before-make.
//   - Boot: all outputs OFF; D-TECT enables A14 and A15 with STARTUP.
//   - Watchdog: no valid command for WATCHDOG_MS while a test output or
//     result indicator is on -> those outputs OFF and "ERR WATCHDOG" is printed.
// =============================================================================

#include <stdlib.h>
#include <string.h>
#include <ctype.h>

#define FW_ID "DTECT-CTRL v5"

// -----------------------------------------------------------------------------
// Measurement relay pin map (verified on the bench; copied from
// 02_Design/AAAT_MCU_Relay_Test_2026). HIGH = relay ON.
// -----------------------------------------------------------------------------
const int r1 = A0;
const int r2 = A1;
const int r3 = A2;
const int r4 = A3;
const int r5 = A4;
const int r6 = A5;
const int r7 = A6;
const int r8 = A7;
const int r9 = 12;
const int r10 = 11;
const int r11 = 10;
const int r12 = 9;
const int r13 = 8;
const int r14 = 7;
const int r15 = 6;
const int r16 = 5;
const int PH_Test = 3;  // Phase-test input
const int r17 = 14;
const int r18 = 15;
const int r19 = 16;
const int r20 = 17;
const int r21 = 18;
const int r22 = 19;
const int r23 = 20;
const int r24 = 21;
const int r25 = 23;
const int r26 = 25;
const int r27 = 27;
const int r28 = 29;
const int r29 = 31;
const int r30 = 33;
const int r31 = 35;
const int r32 = 37;
const int r33 = 39;
const int r34 = 41;
const int r35 = 43;
const int r36 = 45;
const int r37 = 47;
const int r38 = 49;
const int r39 = 51;
const int r40 = 53;

// Index 0 = RL1 ... index 39 = RL40
const uint8_t RELAY_PINS[40] = {
  r1, r2, r3, r4, r5, r6, r7, r8, r9, r10,
  r11, r12, r13, r14, r15, r16, r17, r18, r19, r20,
  r21, r22, r23, r24, r25, r26, r27, r28, r29, r30,
  r31, r32, r33, r34, r35, r36, r37, r38, r39, r40
};
const uint8_t RELAY_COUNT = 40;

// Relay roles
//   RL1-16  A1: secondary winding START (voltmeter +)
//   RL17-32 A2: secondary END/tap (voltmeter -)
//   RL33/34 gates for A routes (secondary voltmeter + phase)
//   RL35/36 gates for B routes (primary voltmeter + phase)
//   RL37-40 B: primary/energizing winding taps
const uint8_t A1_MIN = 1, A1_MAX = 16;
const uint8_t A2_MIN = 17, A2_MAX = 32;
const uint8_t A_GATE_1 = 33, A_GATE_2 = 34;
const uint8_t B_GATE_1 = 35, B_GATE_2 = 36;
const uint8_t B_MIN = 37, B_MAX = 40;

// =============================================================================
// SUPPLY and indicators on the active-LOW 16-channel relay card
// -----------------------------------------------------------------------------
// D38..D48 (even pins) select one tap of the supply transformer.
// A10 follows the selected supply relay. A8 and A9 display the test result.
// =============================================================================
const bool SUPPLY_ENABLED = true;
const uint8_t ENERGIZED_PIN = A10;
const uint8_t PASS_PIN = A8;
const uint8_t FAIL_PIN = A9;
const uint8_t STARTUP_RELAY_PIN = A15;  // Channel 16 on the active-low card.
const uint8_t SYSTEM_RELAY_PIN = A14;   // Active-low external relay.

struct SupplyEntry {
  uint16_t volts;    // level as typed in "SUPPLY <level>"
  uint8_t pin;
};
const SupplyEntry SUPPLY_TABLE[] = {
  { 115, 38 },
  { 230, 40 },
  { 300, 42 },
  { 400, 44 },
  { 500, 46 },
  { 600, 48 },
};
const uint8_t SUPPLY_LEVELS = sizeof(SUPPLY_TABLE) / sizeof(SUPPLY_TABLE[0]);
// =============================================================================

// Timing
const unsigned long WATCHDOG_MS = 3000;
const unsigned int BREAK_GAP_MS = 50;    // all-off -> first close (routes)
const unsigned int SUPPLY_GAP_MS = 100;  // supply tap change: old off -> new on
const unsigned int STEP_GAP_MS = 20;     // between successive relay closes

// PHASE: the detector output can dip LOW near AC zero crossings even when the
// windings are in phase, so one digitalRead is not trusted. PHASE samples the
// input over whole mains cycles and reports the share of HIGH samples.
const unsigned long PHASE_WINDOW_US = 100000UL;  // 100 ms = 5 cycles @ 50 Hz, 6 @ 60 Hz
const unsigned long PHASE_SAMPLE_US = 500UL;     // 200 samples per window
const uint8_t PHASE_HIGH_PERCENT = 50;           // >= this share HIGH -> "1"

// State
enum RouteType : uint8_t { ROUTE_NONE, ROUTE_A, ROUTE_B };
enum ResultLight : uint8_t { RESULT_NONE, RESULT_PASS, RESULT_FAIL };
RouteType routeType = ROUTE_NONE;
uint8_t routeA1 = 0, routeA2 = 0, routeB = 0;
int8_t supplyIdx = -1;  // index into SUPPLY_TABLE, -1 = OFF
ResultLight lastResult = RESULT_NONE;
unsigned long lastCmdMs = 0;

// Line buffer (no String / heap use)
const uint8_t LINE_MAX = 48;
char lineBuf[LINE_MAX + 1];
uint8_t lineLen = 0;
bool lineOverflow = false;

// -----------------------------------------------------------------------------
// Low-level outputs
// -----------------------------------------------------------------------------
void relayWrite(uint8_t relay, bool on) {
  digitalWrite(RELAY_PINS[relay - 1], on ? HIGH : LOW);
}

void openAllRelays() {
  for (uint8_t i = 0; i < RELAY_COUNT; i++) {
    digitalWrite(RELAY_PINS[i], LOW);
  }
  routeType = ROUTE_NONE;
  routeA1 = routeA2 = routeB = 0;
}

void cardWrite(uint8_t pin, bool on) {
  digitalWrite(pin, on ? LOW : HIGH);
}

void showResult(ResultLight result) {
  cardWrite(PASS_PIN, false);
  cardWrite(FAIL_PIN, false);
  if (result == RESULT_PASS) cardWrite(PASS_PIN, true);
  if (result == RESULT_FAIL) cardWrite(FAIL_PIN, true);
  lastResult = result;
}

void supplyAllOff() {
  for (uint8_t i = 0; i < SUPPLY_LEVELS; i++) {
    cardWrite(SUPPLY_TABLE[i].pin, false);
  }
  cardWrite(ENERGIZED_PIN, false);
  supplyIdx = -1;
}

void allOff() {
  openAllRelays();
  supplyAllOff();
  showResult(RESULT_NONE);
}

bool testOutputsOn() {
  return routeType != ROUTE_NONE || supplyIdx >= 0;
}

// Close relays one at a time with STEP_GAP_MS between them.
void closeSequence(const uint8_t *relays, uint8_t n) {
  for (uint8_t i = 0; i < n; i++) {
    if (i > 0) delay(STEP_GAP_MS);
    relayWrite(relays[i], true);
  }
}

// -----------------------------------------------------------------------------
// Parsing helpers
// -----------------------------------------------------------------------------
// Next space-separated token of the line being handled (NULL when none left).
char *nextTok() {
  return strtok(NULL, " ");
}

// Strict decimal integer: whole token must be digits, value <= maxVal.
bool parseUint(const char *tok, long maxVal, long *out) {
  if (tok == NULL || *tok == '\0') return false;
  for (const char *p = tok; *p; p++) {
    if (!isdigit((unsigned char)*p)) return false;
  }
  if (strlen(tok) > 5) return false;
  long v = atol(tok);
  if (v > maxVal) return false;
  *out = v;
  return true;
}

// -----------------------------------------------------------------------------
// Command handlers. Each prints exactly one line and returns true if the
// command was valid (valid commands feed the watchdog).
// Arguments are fully validated before any output is changed.
// -----------------------------------------------------------------------------
bool cmdPing() {
  if (nextTok() != NULL) { Serial.println(F("ERR BAD_ARGS")); return false; }
  Serial.println(F("OK " FW_ID));
  return true;
}

bool cmdStartup() {
  if (nextTok() != NULL) { Serial.println(F("ERR BAD_ARGS")); return false; }
  if (testOutputsOn()) { Serial.println(F("ERR OUTPUTS_ACTIVE")); return false; }
  cardWrite(STARTUP_RELAY_PIN, true);
  cardWrite(SYSTEM_RELAY_PIN, true);
  Serial.println(F("OK STARTUP"));
  return true;
}

bool cmdPowerdown() {
  if (nextTok() != NULL) { Serial.println(F("ERR BAD_ARGS")); return false; }
  allOff();
  cardWrite(SYSTEM_RELAY_PIN, false);
  Serial.println(F("OK POWERDOWN"));
  return true;
}

bool cmdOpen() {
  if (nextTok() != NULL) { Serial.println(F("ERR BAD_ARGS")); return false; }
  openAllRelays();
  Serial.println(F("OK OPEN"));
  return true;
}

bool cmdRoute() {
  char *kind = nextTok();
  if (kind == NULL) { Serial.println(F("ERR BAD_ARGS")); return false; }

  if (strcmp(kind, "A") == 0) {
    char *t1 = nextTok();
    char *t2 = nextTok();
    if (t1 == NULL || t2 == NULL || nextTok() != NULL) {
      Serial.println(F("ERR BAD_ARGS"));
      return false;
    }
    long a1, a2;
    if (!parseUint(t1, 255, &a1) || a1 < A1_MIN || a1 > A1_MAX) {
      Serial.println(F("ERR A1_RANGE 1-16"));
      return false;
    }
    if (!parseUint(t2, 255, &a2) || a2 < A2_MIN || a2 > A2_MAX) {
      Serial.println(F("ERR A2_RANGE 17-32"));
      return false;
    }
    openAllRelays();
    delay(BREAK_GAP_MS);
    const uint8_t seq[4] = { (uint8_t)a1, (uint8_t)a2, A_GATE_1, A_GATE_2 };
    closeSequence(seq, 4);
    routeType = ROUTE_A;
    routeA1 = (uint8_t)a1;
    routeA2 = (uint8_t)a2;
    Serial.print(F("OK ROUTE A "));
    Serial.print(routeA1);
    Serial.print(' ');
    Serial.println(routeA2);
    return true;
  }

  if (strcmp(kind, "B") == 0) {
    char *t1 = nextTok();
    if (t1 == NULL || nextTok() != NULL) {
      Serial.println(F("ERR BAD_ARGS"));
      return false;
    }
    long b;
    if (!parseUint(t1, 255, &b) || b < B_MIN || b > B_MAX) {
      Serial.println(F("ERR B_RANGE 37-40"));
      return false;
    }
    openAllRelays();
    delay(BREAK_GAP_MS);
    const uint8_t seq[3] = { (uint8_t)b, B_GATE_1, B_GATE_2 };
    closeSequence(seq, 3);
    routeType = ROUTE_B;
    routeB = (uint8_t)b;
    Serial.print(F("OK ROUTE B "));
    Serial.println(routeB);
    return true;
  }

  Serial.println(F("ERR BAD_ROUTE"));
  return false;
}

bool cmdSupply() {
  char *t = nextTok();
  if (t == NULL || nextTok() != NULL) {
    Serial.println(F("ERR BAD_ARGS"));
    return false;
  }
  if (!SUPPLY_ENABLED) {
    Serial.println(F("ERR SUPPLY_NOT_CONFIGURED"));
    return false;
  }

  if (strcmp(t, "OFF") == 0) {
    supplyAllOff();
    Serial.println(F("OK SUPPLY OFF"));
    return true;
  }

  long volts;
  int8_t idx = -1;
  if (parseUint(t, 65535L, &volts)) {
    for (uint8_t i = 0; i < SUPPLY_LEVELS; i++) {
      if (SUPPLY_TABLE[i].volts == volts) { idx = (int8_t)i; break; }
    }
  }
  if (idx < 0) {
    Serial.println(F("ERR BAD_LEVEL"));
    return false;
  }
  // Re-selecting the active level leaves it on (no dropout / re-inrush).
  if (idx != supplyIdx) {
    supplyAllOff();
    delay(SUPPLY_GAP_MS);
    cardWrite(SUPPLY_TABLE[idx].pin, true);
    supplyIdx = idx;
    cardWrite(ENERGIZED_PIN, true);
  }
  Serial.print(F("OK SUPPLY "));
  Serial.println(SUPPLY_TABLE[idx].volts);
  return true;
}

bool cmdResult() {
  char *t = nextTok();
  if (t == NULL || nextTok() != NULL) {
    Serial.println(F("ERR BAD_ARGS"));
    return false;
  }
  ResultLight result;
  if (strcmp(t, "NONE") == 0) result = RESULT_NONE;
  else if (strcmp(t, "PASS") == 0) result = RESULT_PASS;
  else if (strcmp(t, "FAIL") == 0) result = RESULT_FAIL;
  else {
    Serial.println(F("ERR BAD_RESULT"));
    return false;
  }
  if (result != RESULT_NONE && testOutputsOn()) {
    Serial.println(F("ERR OUTPUTS_ACTIVE"));
    return false;
  }
  if (result != lastResult) showResult(result);
  Serial.print(F("OK RESULT "));
  Serial.println(t);
  return true;
}

// Percentage (0-100) of HIGH samples on PH_Test over PHASE_WINDOW_US.
uint8_t samplePhasePercent() {
  unsigned int total = 0, high = 0;
  unsigned long start = micros();
  unsigned long next = start;
  while (micros() - start < PHASE_WINDOW_US) {
    if ((long)(micros() - next) >= 0) {
      next += PHASE_SAMPLE_US;
      total++;
      if (digitalRead(PH_Test) == HIGH) high++;
    }
  }
  return total ? (uint8_t)((high * 100UL + total / 2) / total) : 0;
}

bool cmdPhase() {
  if (nextTok() != NULL) { Serial.println(F("ERR BAD_ARGS")); return false; }
  uint8_t pct = samplePhasePercent();
  Serial.print(F("OK PHASE "));
  Serial.print(pct >= PHASE_HIGH_PERCENT ? 1 : 0);
  Serial.print(' ');
  Serial.println(pct);
  return true;
}

bool cmdStatus() {
  if (nextTok() != NULL) { Serial.println(F("ERR BAD_ARGS")); return false; }
  // wd is reported before this command resets the timer.
  unsigned long wd = millis() - lastCmdMs;
  Serial.print(F("OK STATUS route="));
  if (routeType == ROUTE_A) {
    Serial.print(F("A "));
    Serial.print(routeA1);
    Serial.print(' ');
    Serial.print(routeA2);
  } else if (routeType == ROUTE_B) {
    Serial.print(F("B "));
    Serial.print(routeB);
  } else {
    Serial.print(F("NONE"));
  }
  Serial.print(F(" supply="));
  if (supplyIdx >= 0) Serial.print(SUPPLY_TABLE[supplyIdx].volts);
  else Serial.print(F("OFF"));
  Serial.print(F(" phase="));
  Serial.print(digitalRead(PH_Test) == HIGH ? 1 : 0);
  Serial.print(F(" wd="));
  Serial.print(wd);
  Serial.print(F(" result="));
  if (lastResult == RESULT_PASS) Serial.print(F("PASS"));
  else if (lastResult == RESULT_FAIL) Serial.print(F("FAIL"));
  else Serial.print(F("NONE"));
  const bool systemRelayOn = digitalRead(SYSTEM_RELAY_PIN) == LOW;
  Serial.print(F(" system_relay="));
  Serial.print(systemRelayOn ? F("ON") : F("OFF"));
  Serial.print(F(" a14="));
  Serial.println(systemRelayOn ? F("LOW") : F("HIGH"));
  return true;
}

// -----------------------------------------------------------------------------
// Line dispatch
// -----------------------------------------------------------------------------
void handleLine(char *line) {
  // Uppercase in place and turn tabs into spaces.
  for (char *p = line; *p; p++) {
    if (*p == '\t') *p = ' ';
    else *p = (char)toupper((unsigned char)*p);
  }

  // Handlers read their arguments with nextTok(), continuing this strtok().
  char *cmd = strtok(line, " ");
  if (cmd == NULL) return;  // blank line: ignore, no reply

  bool valid;
  if (strcmp(cmd, "PING") == 0)        valid = cmdPing();
  else if (strcmp(cmd, "STARTUP") == 0) valid = cmdStartup();
  else if (strcmp(cmd, "POWERDOWN") == 0) valid = cmdPowerdown();
  else if (strcmp(cmd, "OPEN") == 0)   valid = cmdOpen();
  else if (strcmp(cmd, "ROUTE") == 0)  valid = cmdRoute();
  else if (strcmp(cmd, "SUPPLY") == 0) valid = cmdSupply();
  else if (strcmp(cmd, "RESULT") == 0) valid = cmdResult();
  else if (strcmp(cmd, "PHASE") == 0)  valid = cmdPhase();
  else if (strcmp(cmd, "STATUS") == 0) valid = cmdStatus();
  else {
    Serial.println(F("ERR UNKNOWN_CMD"));
    valid = false;
  }

  if (valid) lastCmdMs = millis();
}

void pollSerial() {
  while (Serial.available() > 0) {
    char c = (char)Serial.read();
    if (c == '\n' || c == '\r') {
      if (lineOverflow) {
        Serial.println(F("ERR LINE_TOO_LONG"));
      } else if (lineLen > 0) {
        lineBuf[lineLen] = '\0';
        handleLine(lineBuf);
      }
      lineLen = 0;
      lineOverflow = false;
    } else if (lineLen < LINE_MAX) {
      lineBuf[lineLen++] = c;
    } else {
      lineOverflow = true;  // discard the rest of this line
    }
  }
}

void checkWatchdog() {
  if ((testOutputsOn() || lastResult != RESULT_NONE) && (millis() - lastCmdMs) >= WATCHDOG_MS) {
    allOff();
    Serial.println(F("ERR WATCHDOG"));
  }
}

// -----------------------------------------------------------------------------
void setup() {
  // Measurement relays: latch LOW before switching to OUTPUT (no glitch).
  for (uint8_t i = 0; i < RELAY_COUNT; i++) {
    digitalWrite(RELAY_PINS[i], LOW);
    pinMode(RELAY_PINS[i], OUTPUT);
  }
  // Latch the active-low card's OFF level before configuring its outputs.
  for (uint8_t i = 0; i < SUPPLY_LEVELS; i++) {
    cardWrite(SUPPLY_TABLE[i].pin, false);
    pinMode(SUPPLY_TABLE[i].pin, OUTPUT);
  }
  const uint8_t indicatorPins[] = { ENERGIZED_PIN, PASS_PIN, FAIL_PIN };
  for (uint8_t pin : indicatorPins) {
    cardWrite(pin, false);
    pinMode(pin, OUTPUT);
  }
  allOff();

  // Keep the startup relay independent of test routes, supply and indicators.
  cardWrite(STARTUP_RELAY_PIN, false);
  pinMode(STARTUP_RELAY_PIN, OUTPUT);
  cardWrite(SYSTEM_RELAY_PIN, false);
  pinMode(SYSTEM_RELAY_PIN, OUTPUT);

  pinMode(PH_Test, INPUT);

  Serial.begin(115200);
  lastCmdMs = millis();
  Serial.println(F("OK READY " FW_ID));
}

void loop() {
  pollSerial();
  checkWatchdog();
}
