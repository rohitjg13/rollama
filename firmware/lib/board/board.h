// What the board of a homemade arm does, without anything that only an ESP32 has. So the tests can run
// this same code on any computer. docs/firmware.md describes the messages.
#pragma once

#include <cstddef>
#include <cstdint>

namespace ropaca {

constexpr uint8_t kFormat = 1;
constexpr uint8_t kFirmware[3] = {0, 4, 0};
constexpr uint8_t kEsp32 = 1;

constexpr size_t kOutputs = 16;
constexpr size_t kContent = 1 + 8 * kOutputs;         // the longest message configures all outputs
constexpr size_t kInside = 3 + kContent + 2;          // with the header and the checksum
constexpr size_t kPacked = kInside + 1;               // COBS adds one byte to something this short
constexpr uint32_t kPatience = 250'000;               // microseconds without a word from the computer
constexpr uint32_t kLongestTick = 20'000;             // microseconds
constexpr uint8_t kSda = 21, kScl = 22;               // where a PCA9685 is connected

struct Output {
  bool channel = false;  // on a PCA9685, or else a pin
  uint8_t number = 0;
  uint16_t shortest = 0, longest = 0;  // microseconds
  uint16_t fastest = 0;                // microseconds a second
  bool on = false;
  float pulse = 0, target = 0;

  bool same_settings(const Output& other) const {
    return channel == other.channel && number == other.number && shortest == other.shortest &&
           longest == other.longest && fastest == other.fastest;
  }
};

// What the board needs from the chip, or from a test.
class Hardware {
 public:
  virtual ~Hardware() = default;
  // Get these outputs ready, all off. False if the PCA9685 doesn't answer.
  virtual bool prepare(const Output* outputs, size_t count) = 0;
  // Make pulses of this length from now on. 0 switches the output off. False if the PCA9685 doesn't
  // answer. Then the servos on it get the pulses that it had before.
  virtual bool pulse(size_t output, uint16_t microseconds) = 0;
  virtual void send(const uint8_t* bytes, size_t count) = 0;
  virtual void own_number(uint8_t* six_bytes) = 0;
};

class Board {
 public:
  explicit Board(Hardware& hardware) : hardware_(hardware) {}

  // One byte from the computer. `now` is in microseconds, and may start from 0 again.
  void receive(uint8_t byte, uint32_t now);
  // Call this every few milliseconds, whether something was received or not.
  void tick(uint32_t now);

 private:
  enum class Phase : uint8_t { kNew, kConfigured, kMoving, kStopped };
  enum class Why : uint8_t { kNone, kAsked, kLost, kNoAnswer };
  enum class Error : uint8_t {
    kNone,
    kKind,
    kLength,
    kNotConfigured,
    kOutputsOn,
    kPin,
    kTwice,
    kLimits,
    kNoOutput,
    kPulse,
    kStopped,
    kNoAnswer,
  };
  static constexpr uint8_t kNowhere = 255;

  struct Problem {
    Error error = Error::kNone;
    uint8_t output = kNowhere;
  };

  void read(const uint8_t* packed, size_t size, uint32_t now);
  Problem obey(uint8_t kind, const uint8_t* content, size_t size);
  Problem configure(const uint8_t* content, size_t size);
  Problem enable(const uint8_t* content, size_t size);
  Problem set_targets(const uint8_t* content, size_t size);
  Problem stop(const uint8_t* content, size_t size);
  void hold(Why why);
  void hello(uint8_t kind, uint8_t number);
  void state(uint8_t kind, uint8_t number);
  void send(uint8_t kind, uint8_t number, const uint8_t* content, size_t size);

  Hardware& hardware_;
  Output outputs_[kOutputs];
  size_t count_ = 0;
  Phase phase_ = Phase::kNew;
  Why why_ = Why::kNone;
  uint32_t heard_ = 0, ticked_ = 0;
  uint8_t packed_[kPacked];
  size_t received_ = 0;
  bool too_long_ = false;
};

}  // namespace ropaca
