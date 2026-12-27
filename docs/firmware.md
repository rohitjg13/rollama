# How ropaca talks to the board of a homemade arm

For contributors. You don't need this page to build an arm. **All of this is untested on hardware.**

An arm made of hobby servos needs a small board, an ESP32, that keeps making the pulses which the servos want. Our program for it
lives in [firmware](../firmware). The board knows nothing about arms. It has numbered outputs, and each gets a
pulse of some length. Which joint that is, and which angle, only the computer knows.

## A message

It goes over the USB cable at 115,200 baud, 8 bits, no parity, one stop bit. Before it is wrapped up, it looks like this:

| Bytes | |
|---|---|
| 1 | The version of this format, now 1 |
| 1 | What kind of message it is |
| 1 | Its number. The computer counts up, from 255 to 0 again. An answer has the number of its question |
| 0 to 129 | What it says, see below |
| 2 | A checksum of all bytes before it: CRC-16 with the polynomial 0x1021, beginning at 0xFFFF |

Then [COBS](https://en.wikipedia.org/wiki/Consistent_Overhead_Byte_Stuffing) replaces every zero byte in it, and a zero byte ends it.
So whoever starts to listen in the middle only has to wait for the next zero. Numbers with two bytes have the lower one
first, also the checksum. A message that is damaged, or of an unknown version, gets no answer, with one exception: a board
always answers `HELLO`, whatever its version. That is how ropaca notices that a board needs an update.

## What the computer says

| Kind | | What it says | The board's answer |
|---|---|---|---|
| 1 | `HELLO` | nothing | Three bytes for the firmware's version, one for the chip (1 is the ESP32), one for the highest number of outputs, six for the board's own number |
| 2 | `CONFIGURE` | How many outputs there are (one byte), and then for each: its kind (0 is a pin, 1 a channel on a PCA9685), its number, the shortest pulse, the longest pulse, and by how much the pulse may change in a second | A state |
| 3 | `ENABLE` | An output, counted from 0, and the pulse that it starts with. Or 255 and any pulse, which means "go on" after a stop | A state |
| 4 | `SET_TARGETS` | A pulse for each output | A state |
| 5 | `GET_STATE` | nothing | A state |
| 6 | `STOP` | 0 to hold, 1 to let go | A state |
| 7 | `HEARTBEAT` | nothing | nothing but the kind and the number |

Pulses are in microseconds and have two bytes. An answer has the kind of its question plus 128. If something is wrong,
the answer is kind 255 instead: one byte says what, and one says at which output (255 if none).

A state has these bytes:

| Bytes | |
|---|---|
| 1 | 0: not configured. 1: configured, all outputs off. 2: moving is allowed. 3: stopped |
| 1 | Why it stopped. 0: it didn't. 1: it was told to. 2: it heard nothing from the computer. 3: the PCA9685 doesn't answer any more |
| 2 | Which outputs are on, one bit for each, with output 0 as the lowest |
| 1 | How many outputs there are |
| 2 each | The pulse that each output gets **now**, which can still be on its way to its target |

That is what the board sends to the servos. Hobby servos never say where they are, so nobody knows whether they got there.

## What the board makes sure of

The computer checks every movement. The board also checks, in case the computer or the cable is what went wrong:

- After power-up all outputs are off, until it was configured and each output was enabled on its own.
- An output never gets a pulse outside its limits, and the pulse never changes faster than configured. A target outside the limits is
  an error, and then no output gets a new target.
- If it hears no valid message for 250 ms, it stops: every pulse stays as it is. After that it refuses targets until it
  hears `ENABLE` with 255.
- If the cable to a PCA9685 comes loose, it stops as well. The servos on the PCA9685 keep their last pulse, and the board can't
  switch them off then.
- It refuses pins that can keep an ESP32 from starting (0, 2, 5, 12 and 15), that belong to its memory (6 to 11), that
  can't make a pulse (34 to 39), that the USB cable uses (1 and 3), or that the PCA9685 is connected to (21 and 22) if there is one.
- While outputs are on, it only accepts the settings that it already has. So a program can take over an arm that still
  holds itself since the last time.

## Errors

| | |
|---|---|
| 1 | It doesn't know this kind of message |
| 2 | The message has the wrong length |
| 3 | It isn't configured |
| 4 | Outputs are on, so it can't get other settings |
| 5 | This pin can't be used |
| 6 | Two outputs use the same pin or channel, or a channel doesn't exist |
| 7 | These limits make no sense |
| 8 | There is no such output |
| 9 | This pulse is outside the limits |
| 10 | It has stopped. Send `ENABLE` with 255 to go on |
| 11 | The PCA9685 doesn't answer, so a servo on it can't be switched on or off |

## Building it

`ropaca flash` needs no compiler, because ropaca comes with the finished file, `src/ropaca/firmware/esp32.bin`. After a change
to the firmware, build it again:

```
uv run scripts/build_firmware.py
```

The first time, this fetches Espressif's compiler and libraries through PlatformIO, about 3 GB. CI builds it too and fails
if it gets anything else, apart from a few checksums that depend on the folder.

The part that decides anything, [lib/board](../firmware/lib/board), is plain C++ without any of Espressif's functions. So the
tests can run it on your computer, and don't have to wait for a chip. Two more tests start the finished file in
[Espressif's emulator](https://github.com/espressif/qemu/releases), if `ROPACA_EMULATOR` says where that is. No test can say
whether a real board, a real PCA9685 or a real servo behaves the same way.

## Examples

[messages.json](../firmware/messages.json) has one of each kind, with its bytes. The tests of both sides, the Python and
the C++ one, read that file. If you change the format, change the examples first.
