idf_component_register(
  SRCS "main.cpp" "../lib/board/board.cpp"
  INCLUDE_DIRS "../lib/board"
  REQUIRES esp_driver_uart esp_driver_ledc esp_driver_i2c esp_timer)
