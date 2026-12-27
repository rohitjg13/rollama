#include "board.h"

#include <cmath>
#include <cstring>

namespace ropaca {
namespace {

enum Kind : uint8_t {
  kHello = 1,
  kConfigure,
  kEnable,
  kSetTargets,
  kGetState,
  kStop,
  kHeartbeat,
  kAnswer = 0x80,
  kError = 0xFF,
};
constexpr uint8_t kGoOn = 255;

// On the first kind of ESP32, the pins that can make pulses and that nothing else needs. The others
// decide how it starts, belong to its memory or its USB cable, can only listen, or don't exist.
constexpr uint8_t kPins[] = {4, 13, 14, 16, 17, 18, 19, 21, 22, 23, 25, 26, 27, 32, 33};

// No hobby servo wants less or more than this.
constexpr uint16_t kShortest = 400, kLongest = 2700;

uint16_t two(const uint8_t* bytes) { return static_cast<uint16_t>(bytes[0] | bytes[1] << 8); }

void put_two(uint8_t* bytes, uint16_t value) {
  bytes[0] = static_cast<uint8_t>(value & 0xFF);
  bytes[1] = static_cast<uint8_t>(value >> 8);
}

uint16_t checksum(const uint8_t* data, size_t size) {
  uint16_t crc = 0xFFFF;
  for (size_t i = 0; i < size; ++i) {
    crc = static_cast<uint16_t>(crc ^ data[i] << 8);
    for (int bit = 0; bit < 8; ++bit)
      crc = static_cast<uint16_t>(crc & 0x8000 ? crc << 1 ^ 0x1021 : crc << 1);
  }
  return crc;
}

bool usable(uint8_t pin) {
  for (uint8_t each : kPins)
    if (each == pin) return true;
  return false;
}

}  // namespace

void Board::receive(uint8_t byte, uint32_t now) {
  if (byte != 0) {
    if (received_ < sizeof packed_)
      packed_[received_++] = byte;
    else
      too_long_ = true;
    return;
  }
  if (received_ > 0 && !too_long_) read(packed_, received_, now);
  received_ = 0;
  too_long_ = false;
}

void Board::read(const uint8_t* packed, size_t size, uint32_t now) {
  uint8_t inside[kPacked];
  size_t length = 0;
  for (size_t at = 0; at < size;) {
    const size_t step = packed[at];  // never 0, because a zero ends a message
    if (at + step > size) return;
    if (at > 0) inside[length++] = 0;
    std::memcpy(inside + length, packed + at + 1, step - 1);
    length += step - 1;
    at += step;
  }
  if (length < 5 || checksum(inside, length - 2) != two(inside + length - 2)) return;
  const uint8_t kind = inside[1], number = inside[2];
  if (kind == kHello) {
    heard_ = now;
    return hello(kind | kAnswer, number);
  }
  if (inside[0] != kFormat) return;
  heard_ = now;
  const Problem problem = obey(kind, inside + 3, length - 5);
  if (problem.error != Error::kNone) {
    const uint8_t content[] = {static_cast<uint8_t>(problem.error), problem.output};
    return send(kError, number, content, sizeof content);
  }
  if (kind == kHeartbeat) return send(kind | kAnswer, number, nullptr, 0);
  state(kind | kAnswer, number);
}

Board::Problem Board::obey(uint8_t kind, const uint8_t* content, size_t size) {
  switch (kind) {
    case kConfigure:
      return configure(content, size);
    case kEnable:
      return enable(content, size);
    case kSetTargets:
      return set_targets(content, size);
    case kStop:
      return stop(content, size);
    case kGetState:
    case kHeartbeat:
      return {size == 0 ? Error::kNone : Error::kLength};
    default:
      return {Error::kKind};
  }
}

Board::Problem Board::configure(const uint8_t* content, size_t size) {
  if (size < 1 || size != 1 + 8 * static_cast<size_t>(content[0])) return {Error::kLength};
  const size_t count = content[0];
  if (count == 0 || count > kOutputs) return {Error::kLength};
  Output wanted[kOutputs];
  bool channels = false;
  for (size_t i = 0; i < count; ++i) {
    const uint8_t* from = content + 1 + 8 * i;
    wanted[i].channel = from[0] != 0;
    wanted[i].number = from[1];
    wanted[i].shortest = two(from + 2);
    wanted[i].longest = two(from + 4);
    wanted[i].fastest = two(from + 6);
    channels |= wanted[i].channel;
  }
  for (size_t i = 0; i < count; ++i) {
    const Output& each = wanted[i];
    const uint8_t here = static_cast<uint8_t>(i);
    if (each.channel && each.number >= 16) return {Error::kTwice, here};
    if (!each.channel && !usable(each.number)) return {Error::kPin, here};
    if (!each.channel && channels && (each.number == kSda || each.number == kScl))
      return {Error::kPin, here};
    for (size_t j = 0; j < i; ++j)
      if (wanted[j].channel == each.channel && wanted[j].number == each.number)
        return {Error::kTwice, here};
    if (each.shortest < kShortest || each.shortest >= each.longest || each.longest > kLongest ||
        each.fastest == 0)
      return {Error::kLimits, here};
  }
  bool same = count == count_;
  for (size_t i = 0; same && i < count; ++i) same = outputs_[i].same_settings(wanted[i]);
  for (size_t i = 0; i < count_; ++i) {
    if (!outputs_[i].on) continue;
    if (same) return {};  // the arm still holds itself since the last time, and goes on doing so
    return {Error::kOutputsOn, static_cast<uint8_t>(i)};
  }
  phase_ = Phase::kNew;
  count_ = 0;
  if (!hardware_.prepare(wanted, count)) return {Error::kNoAnswer};
  std::memcpy(outputs_, wanted, sizeof wanted);
  count_ = count;
  phase_ = Phase::kConfigured;
  why_ = Why::kNone;
  return {};
}

Board::Problem Board::enable(const uint8_t* content, size_t size) {
  if (size != 3) return {Error::kLength};
  if (phase_ == Phase::kNew) return {Error::kNotConfigured};
  if (content[0] == kGoOn) {
    if (phase_ == Phase::kStopped) {
      phase_ = Phase::kMoving;
      why_ = Why::kNone;
    }
    return {};
  }
  if (phase_ == Phase::kStopped) return {Error::kStopped};
  if (content[0] >= count_) return {Error::kNoOutput, content[0]};
  Output& output = outputs_[content[0]];
  const uint16_t pulse = two(content + 1);
  if (pulse < output.shortest || pulse > output.longest) return {Error::kPulse, content[0]};
  if (!output.on) {  // or else it goes there as fast as it may, like to any other target
    if (!hardware_.pulse(content[0], pulse)) return {Error::kNoAnswer, content[0]};
    output.on = true;
    output.pulse = pulse;
  }
  output.target = pulse;
  phase_ = Phase::kMoving;
  return {};
}

Board::Problem Board::set_targets(const uint8_t* content, size_t size) {
  if (phase_ == Phase::kNew) return {Error::kNotConfigured};
  if (size != 2 * count_) return {Error::kLength};
  if (phase_ == Phase::kStopped) return {Error::kStopped};
  for (size_t i = 0; i < count_; ++i) {
    const uint16_t pulse = two(content + 2 * i);
    if (pulse < outputs_[i].shortest || pulse > outputs_[i].longest)
      return {Error::kPulse, static_cast<uint8_t>(i)};
  }
  for (size_t i = 0; i < count_; ++i) outputs_[i].target = two(content + 2 * i);
  return {};
}

Board::Problem Board::stop(const uint8_t* content, size_t size) {
  if (size != 1 || content[0] > 1) return {Error::kLength};
  if (phase_ == Phase::kNew) return {};
  if (content[0] == 0) {
    if (phase_ != Phase::kConfigured) hold(Why::kAsked);
    return {};
  }
  Problem problem;
  for (size_t i = 0; i < count_; ++i) {
    if (!hardware_.pulse(i, 0)) {  // the others can still let go
      problem = {Error::kNoAnswer, static_cast<uint8_t>(i)};
      continue;
    }
    outputs_[i].on = false;
    outputs_[i].pulse = outputs_[i].target = 0;
  }
  if (problem.error != Error::kNone) {
    hold(Why::kNoAnswer);
    return problem;
  }
  phase_ = Phase::kConfigured;
  why_ = Why::kNone;
  return {};
}

void Board::hold(Why why) {
  for (Output& output : outputs_) output.target = output.pulse;
  phase_ = Phase::kStopped;
  why_ = why;
}

void Board::tick(uint32_t now) {
  // If the last time was long ago, nothing may jump to where it would be by now.
  const uint32_t passed = now - ticked_ < kLongestTick ? now - ticked_ : kLongestTick;
  const float seconds = static_cast<float>(passed) / 1e6f;
  ticked_ = now;
  if (phase_ != Phase::kMoving) return;
  if (now - heard_ > kPatience) return hold(Why::kLost);
  for (size_t i = 0; i < count_; ++i) {
    Output& output = outputs_[i];
    if (!output.on || output.pulse == output.target) continue;
    const float most = output.fastest * seconds, gap = output.target - output.pulse;
    const float next =
        std::fabs(gap) <= most ? output.target : output.pulse + std::copysign(most, gap);
    if (!hardware_.pulse(i, static_cast<uint16_t>(std::lround(next)))) return hold(Why::kNoAnswer);
    output.pulse = next;
  }
}

void Board::hello(uint8_t kind, uint8_t number) {
  uint8_t content[11] = {kFirmware[0], kFirmware[1], kFirmware[2], kEsp32, kOutputs};
  hardware_.own_number(content + 5);
  send(kind, number, content, sizeof content);
}

void Board::state(uint8_t kind, uint8_t number) {
  uint8_t content[5 + 2 * kOutputs] = {static_cast<uint8_t>(phase_), static_cast<uint8_t>(why_)};
  uint16_t on = 0;
  for (size_t i = 0; i < count_; ++i) {
    if (outputs_[i].on) on = static_cast<uint16_t>(on | 1 << i);
    put_two(content + 5 + 2 * i, static_cast<uint16_t>(std::lround(outputs_[i].pulse)));
  }
  put_two(content + 2, on);
  content[4] = static_cast<uint8_t>(count_);
  send(kind, number, content, 5 + 2 * count_);
}

void Board::send(uint8_t kind, uint8_t number, const uint8_t* content, size_t size) {
  uint8_t inside[kInside] = {kFormat, kind, number};
  if (size > 0) std::memcpy(inside + 3, content, size);
  put_two(inside + 3 + size, checksum(inside, 3 + size));

  uint8_t packed[kPacked + 1];
  size_t start = 0, at = 1;
  for (size_t i = 0; i < size + 5; ++i) {
    if (inside[i] != 0) {
      packed[at++] = inside[i];
      continue;
    }
    packed[start] = static_cast<uint8_t>(at - start);
    start = at++;
  }
  packed[start] = static_cast<uint8_t>(at - start);
  packed[at++] = 0;
  hardware_.send(packed, at);
}

}  // namespace ropaca
