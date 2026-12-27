// The board's code as a library that Python can load. The tests use it as a simulated board.
#include <vector>

#include "board.h"

namespace {

struct Host : ropaca::Hardware {
  ropaca::Board board{*this};
  uint16_t pulses[ropaca::kOutputs] = {};
  std::vector<uint8_t> sent;
  bool channels[ropaca::kOutputs] = {};
  bool servo_board = true;  // whether a PCA9685 is there

  bool prepare(const ropaca::Output* outputs, size_t count) override {
    for (uint16_t& each : pulses) each = 0;
    for (size_t i = 0; i < count; ++i) {
      channels[i] = outputs[i].channel;
      if (channels[i] && !servo_board) return false;
    }
    return true;
  }
  bool pulse(size_t output, uint16_t microseconds) override {
    if (channels[output] && !servo_board) return false;
    pulses[output] = microseconds;
    return true;
  }
  void send(const uint8_t* bytes, size_t count) override {
    sent.insert(sent.end(), bytes, bytes + count);
  }
  void own_number(uint8_t* six_bytes) override {
    const uint8_t mine[] = {0x24, 0x6F, 0x28, 0x00, 0xA1, 0xB2};
    for (int i = 0; i < 6; ++i) six_bytes[i] = mine[i];
  }
};

}  // namespace

extern "C" {
Host* board_new() { return new Host; }
void board_delete(Host* host) { delete host; }
void board_connect_servo_board(Host* host, bool there) { host->servo_board = there; }
void board_receive(Host* host, const uint8_t* bytes, size_t count, uint32_t now) {
  for (size_t i = 0; i < count; ++i) host->board.receive(bytes[i], now);
}
void board_tick(Host* host, uint32_t now) { host->board.tick(now); }
uint16_t board_pulse(Host* host, size_t output) { return host->pulses[output]; }
// What it sent since the last time, at most `most` bytes.
size_t board_sent(Host* host, uint8_t* bytes, size_t most) {
  const size_t count = host->sent.size() < most ? host->sent.size() : most;
  for (size_t i = 0; i < count; ++i) bytes[i] = host->sent[i];
  host->sent.erase(host->sent.begin(), host->sent.begin() + static_cast<long>(count));
  return count;
}
}
