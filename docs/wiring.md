# Wiring a homemade arm

For an arm with hobby servos and an ESP32 board. **Nobody has tried this with ropaca on a real arm yet: it is untested on
hardware.** Go through it with the power off, and check each wire twice before you switch it on. If you are under 18, do it
together with an adult.

You need:

- an ESP32 board of the first kind (often sold as "ESP32 DevKit" or "ESP32-WROOM-32"). The ESP32-S2, S3 and C3 don't work yet
- a power supply for the servos, usually 5 or 6 V. See [below](#how-much-power) for how strong it has to be. **Take a closed one with a
  plug for the wall**, like that of a laptop. Some strong ones are open, with screws for the wires from the wall. Touching those can
  kill you, so let someone connect and cover them who has learned that
- a switch and a fuse for that supply
- an electrolytic capacitor
- better, but not required: a servo board with the chip PCA9685, which has a plug for each servo

## Five rules

1. **The servos get a power supply of their own.** A single one can take more than a USB port or the ESP32's 5 V pin can
   give. Then the board restarts in the middle of a movement, or something gets hot.
2. **All grounds are connected**: the supply's minus, the ESP32's GND and the servo board's GND. Without that, the servos
   don't understand the board, and twitch.
3. **A switch cuts the servos' plus**, and you can reach it without reaching over the arm. It is the only thing that always
   stops an arm. The switch of a power strip is no replacement, because the supply can go on for a moment after it.
4. **A fuse sits in the servos' plus**, close to the supply. A stuck servo or a wire that has come loose can start a fire. A supply that
   limits its current by itself only does the same job if its limit is below what your thinnest wire can take.
5. **A capacitor sits next to the servos**, between plus and ground. It helps when several of them start at once.
   Adafruit [suggests](https://learn.adafruit.com/16-channel-pwm-servo-driver/hooking-it-up) 100 µF for each servo, so 470 µF or more for
   five. Its stripe goes to ground. The other way round, it can burst. It has to be made for more volts than your supply gives.

## With a servo board

```text
 power supply for the servos                      servo board (PCA9685)

      plus  ----[ switch ]----[ fuse ]----+-----  V+   (screw terminal)
                                          |
                                     [ capacitor ]
                                          |
      minus ------------------------------+-----  GND  (screw terminal)


 ESP32                                            servo board, the pins at its side

      3V3   ------------------------------------  VCC
      GND   ------------------------------------  GND
      21    ------------------------------------  SDA
      22    ------------------------------------  SCL

      USB   ------  your computer
```

- **VCC goes to the ESP32's 3V3, and never to 5 V.** It only powers the chip. With 5 V there, the chip expects signals of at least
  3.5 V ([its datasheet](https://www.nxp.com/docs/en/data-sheet/PCA9685.pdf) says 0.7 times VCC), and an ESP32 gives 3.3 V. The
  5 V would also reach the ESP32's pins, which aren't made for it.
- **Never connect VCC and V+.** They sit side by side on many boards, and mixing them up
  [can destroy the board](https://learn.adafruit.com/16-channel-pwm-servo-driver/pinouts).
- The servos go into channels 0, 1, 2 and so on, in this order: base, shoulder, elbow, wrist, hand, gripper. Another order works
  too, and `ropaca setup` asks for it.
- On most servos, the brown or black wire is ground, the red one is plus, and the orange, yellow or white one is the signal.

## Directly on the ESP32

```text
 power supply for the servos                      every servo

      plus  ----[ switch ]----[ fuse ]----+-----  plus     (red)
                                          |
                                     [ capacitor ]
                                          |
      minus ---------+--------------------+-----  ground   (brown or black)
                     |
 ESP32               |
                     |
      GND   ---------+
      13, 14, 25 ...  --------------------------  signal   (orange, yellow or white), one pin for each servo

      USB   ------  your computer
```

These pins work: 4, 13, 14, 16, 17, 18, 19, 21, 22, 23, 25, 26, 27, 32 and 33. The others decide how the ESP32 starts, belong to its memory or its
USB cable, or can only listen. If your ESP32 has extra memory (its name has "WROVER" in it), leave out 16 and 17 too. ropaca
suggests 13, 14, 25, 26, 27, 32 and 33.

## How much power

A servo takes the most when it is stuck, or when it only just can't lift something. It can take that for as long as it is held back.

| Servo | Stuck | Where the number comes from |
|---|---|---|
| SG90, plastic gears, 9 g | 0.36 A | [measured by a shop](https://protosupplies.com/product/servo-motor-micro-sg90/) |
| MG90S, metal gears, 13 g | 0.7 A | [measured by a shop](https://protosupplies.com/product/servo-motor-micro-mg90s/) |
| MG996R, 55 g | 2.5 A at 6 V | [a copy of its datasheet](https://people.ece.cornell.edu/land/courses/ece4760/FinalProjects/f2017/kmv48_rp625/kmv48_rp625/kmv48_rp625/MG996RTowerPro.pdf). Some shops say 1.4 A |

Many servos with these names are copies, and yours may take more. For others, look for "stall current" in what the shop says.

Add up all your servos. A supply that can give that much is always enough. The fuse has to blow before your wires get hot,
so choose it to fit your thinnest wire in the servos' supply.

If the supply is too weak, its voltage drops when several servos push at once. Then the board restarts, or the arm falls.

For example, four MG996R and two MG90S take up to 4 × 2.5 + 2 × 0.7 = 11.4 A. That can be more than a
servo board and its thin wires are made for. So the big servos get their power past the servo board, and only their signal
from it:

```text
 power supply for the servos                      thick wires, and terminal blocks to split them

      plus  ----[ switch ]----[ fuse ]----+-----  a fuse for each big servo  -----  its red wire
                                          |
                                          +-----  V+   (screw terminal of the servo board, for the small servos)

      minus ------------------------------+-----  the brown or black wire of each big servo
                                          |
                                          +-----  GND  (screw terminal of the servo board)

 servo board, channel of a big servo:  only the signal pin  -----  its orange, yellow or white wire
```

The first fuse has to let 11.4 A through, which is too much for the thin wires of a servo. That is why each big servo gets a
small one of its own: it lets through what the servo takes when it is stuck, and less than its wires can take. The capacitor goes
between plus and minus after the first fuse, as above.

## Before you switch it on

- [ ] The supply's voltage is one that all your servos are made for. Many small ones take at most 6 V.
- [ ] Plus and minus are the right way round at the supply, the capacitor and every servo.
- [ ] All grounds are connected.
- [ ] Nothing connects the servos' plus with the ESP32's 5 V or 3V3.
- [ ] The switch really cuts the servos' power. Try it.
- [ ] If you have a multimeter: with the power off, it beeps between all grounds, and it doesn't beep between plus and ground. With the
      power on and no servo plugged in, it shows your supply's voltage between V+ and GND, without a minus sign.
- [ ] No wire can get caught when a joint turns.

**The USB cable is also the ESP32's power.** If you pull it out, the servos get no signal any more, and most arms fall down.

Then go on with the [checklist for the first test](hardware-checklist-homemade.md).
