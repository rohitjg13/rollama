// The board of a homemade arm, on the first kind of ESP32. What it does is in lib/board. This file
// has only what needs the chip: the USB cable, the pins, and the PCA9685 servo board.
#include <driver/i2c_master.h>
#include <driver/ledc.h>
#include <driver/uart.h>
#include <esp_mac.h>
#include <esp_timer.h>
#include <freertos/FreeRTOS.h>

#include <initializer_list>

#include "board.h"

namespace {

constexpr uint32_t kHertz = 50, kPeriod = 1'000'000 / kHertz;  // what every hobby servo understands
constexpr uint32_t kSteps = 1 << 16;                           // that the ESP32 divides a period into
constexpr int kPatienceMs = 5;                                 // for the PCA9685

// The PCA9685, as in its datasheet.
constexpr uint8_t kAddress = 0x40;
constexpr uint8_t kMode1 = 0x00, kFirstOutput = 0x06, kAllOff = 0xFD, kPrescale = 0xFE;
constexpr uint8_t kSleep = 0x10, kAutoIncrement = 0x20, kFullyOff = 0x10;
constexpr uint32_t kOscillator = 25'000'000, kCounts = 4096;

class Esp32 : public ropaca::Hardware {
 public:
  void begin() {
    // The first eight outputs use one half of the chip's pulse makers, and the others the other.
    for (ledc_mode_t half : {LEDC_HIGH_SPEED_MODE, LEDC_LOW_SPEED_MODE}) {
      ledc_timer_config_t timer = {};
      timer.speed_mode = half;
      timer.duty_resolution = LEDC_TIMER_16_BIT;
      timer.timer_num = LEDC_TIMER_0;
      timer.freq_hz = kHertz;
      timer.clk_cfg = LEDC_USE_APB_CLK;
      ESP_ERROR_CHECK(ledc_timer_config(&timer));
    }
  }

  bool prepare(const ropaca::Output* outputs, size_t count) override {
    bool channels = false;
    for (size_t i = 0; i < count; ++i) channels |= outputs[i].channel;
    if (channels && !(connect() && reset())) return false;
    for (size_t i = 0; i < count; ++i) {
      outputs_[i] = outputs[i];
      if (outputs[i].channel) continue;
      ledc_channel_config_t maker = {};
      maker.speed_mode = half(i);
      maker.channel = channel(i);
      maker.timer_sel = LEDC_TIMER_0;
      maker.gpio_num = outputs[i].number;
      maker.duty = 0;
      if (ledc_channel_config(&maker) != ESP_OK) return false;
    }
    return true;
  }

  bool pulse(size_t output, uint16_t microseconds) override {
    if (!outputs_[output].channel) {
      const uint32_t duty = microseconds * kSteps / kPeriod;
      return ledc_set_duty(half(output), channel(output), duty) == ESP_OK &&
             ledc_update_duty(half(output), channel(output)) == ESP_OK;
    }
    const uint32_t end = microseconds * kCounts / kPeriod;
    const uint8_t message[] = {
        static_cast<uint8_t>(kFirstOutput + 4 * outputs_[output].number),
        0,  // it begins at 0 of 4096
        0,
        static_cast<uint8_t>(end & 0xFF),  // and ends here
        static_cast<uint8_t>(microseconds == 0 ? kFullyOff : end >> 8),
    };
    return tell(message, sizeof message);
  }

  void send(const uint8_t* bytes, size_t count) override {
    uart_write_bytes(UART_NUM_0, bytes, count);
  }

  void own_number(uint8_t* six_bytes) override { esp_efuse_mac_get_default(six_bytes); }

 private:
  static ledc_mode_t half(size_t output) {
    return output < 8 ? LEDC_HIGH_SPEED_MODE : LEDC_LOW_SPEED_MODE;
  }
  static ledc_channel_t channel(size_t output) { return static_cast<ledc_channel_t>(output % 8); }

  bool connect() {
    if (servo_board_) return true;
    i2c_master_bus_config_t cable = {};
    cable.i2c_port = I2C_NUM_0;
    cable.sda_io_num = static_cast<gpio_num_t>(ropaca::kSda);
    cable.scl_io_num = static_cast<gpio_num_t>(ropaca::kScl);
    cable.clk_source = I2C_CLK_SRC_DEFAULT;
    cable.glitch_ignore_cnt = 7;
    cable.flags.enable_internal_pullup = true;
    if (!cable_ && i2c_new_master_bus(&cable, &cable_) != ESP_OK) return false;
    i2c_device_config_t device = {};
    device.dev_addr_length = I2C_ADDR_BIT_LEN_7;
    device.device_address = kAddress;
    device.scl_speed_hz = 400'000;
    return i2c_master_bus_add_device(cable_, &device, &servo_board_) == ESP_OK;
  }

  // All off, and then 50 pulses a second. It only takes a new rate while it sleeps.
  bool reset() {
    constexpr uint8_t rate = (kOscillator + kCounts * kHertz / 2) / (kCounts * kHertz) - 1;
    const uint8_t off[] = {kAllOff, kFullyOff}, sleep[] = {kMode1, kSleep | kAutoIncrement},
                  prescale[] = {kPrescale, rate}, wake[] = {kMode1, kAutoIncrement};
    const bool awake = tell(off, 2) && tell(sleep, 2) && tell(prescale, 2) && tell(wake, 2);
    vTaskDelay(pdMS_TO_TICKS(2));  // its oscillator needs half a millisecond
    return awake;
  }

  bool tell(const uint8_t* bytes, size_t count) {
    return i2c_master_transmit(servo_board_, bytes, count, kPatienceMs) == ESP_OK;
  }

  ropaca::Output outputs_[ropaca::kOutputs];
  i2c_master_bus_handle_t cable_ = nullptr;
  i2c_master_dev_handle_t servo_board_ = nullptr;
};

uint32_t now() { return static_cast<uint32_t>(esp_timer_get_time()); }

}  // namespace

extern "C" void app_main() {
  uart_config_t cable = {};
  cable.baud_rate = 115'200;
  cable.data_bits = UART_DATA_8_BITS;
  cable.parity = UART_PARITY_DISABLE;
  cable.stop_bits = UART_STOP_BITS_1;
  cable.flow_ctrl = UART_HW_FLOWCTRL_DISABLE;
  cable.source_clk = UART_SCLK_DEFAULT;
  ESP_ERROR_CHECK(uart_driver_install(UART_NUM_0, 1024, 1024, 0, nullptr, 0));
  ESP_ERROR_CHECK(uart_param_config(UART_NUM_0, &cable));

  static Esp32 chip;
  static ropaca::Board board(chip);
  chip.begin();
  const uint8_t end = 0;  // of whatever the chip said while it started
  uart_write_bytes(UART_NUM_0, &end, 1);

  for (;;) {
    uint8_t bytes[64];
    size_t waiting = 0;
    uart_get_buffered_data_len(UART_NUM_0, &waiting);
    // One byte if there is nothing yet, or this would wait until all 64 are there.
    const size_t most = waiting == 0 ? 1 : waiting < sizeof bytes ? waiting : sizeof bytes;
    const int count = uart_read_bytes(UART_NUM_0, bytes, most, pdMS_TO_TICKS(2));
    for (int i = 0; i < count; ++i) board.receive(bytes[i], now());
    board.tick(now());
  }
}
