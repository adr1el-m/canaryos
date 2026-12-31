# January 3 · Barnaby bench sheet

**Start with the motor supply disconnected, the line off the spool and no load.** Use the protocol 2 sketch in this checkout. Earlier versions assign D7 and D8 to different components. Remove the old relay and buzzer wiring before connecting USB. Never put hands, animals or anything fragile under the prop.

## Gather before assembly

- Uno R3, USB data cable, 5 V 28BYJ-48 stepper with matching ULN2003 board, separate regulated 5 V motor supply rated for the driver and load, accessible power disconnect, jumper wires and meter.
- **Two lever microswitches with COM, NO and NC contacts** and one normally open momentary hold button. Verify the contact pairs with a meter. A two-leg normally open button cannot substitute for the lower NC circuit.
- LDR, 10 kΩ resistor, fixed light source, LM35, ball switch. Optional red and green LEDs with individual 330 Ω resistors.
- Rigid frame, spool with side flanges, line, guide, very light foam prop, independent short safety tether, two mechanical stops and a dummy perch. The tether must keep the prop clear even with a slack winch line. Test it with motor power off.
- For the later deployment, Pi 5 with its own power supply, spare microSD and USB cable. The HDMI screen, camera, printer, servo and second device can wait. Keep the Pi card used for other projects separate.

## Wire with power off

| Uno connection | Other end | Check |
| --- | --- | --- |
| D2, D3, D4, D5 | ULN2003 IN1, IN2, IN3, IN4 respectively | Motor plugs into the keyed driver socket |
| GND | Driver ground and motor supply negative | Common ground only. Motor supply positive goes to driver +5 V only |
| D7 | Hold button NO, other side GND | Press and hold for motion. Release to retract |
| D8 | Upper switch NO, COM to GND | Pressed at the top only, home = 1 |
| A4 | Lower switch NC, COM to GND | Pressed or disconnected gives limit_hit = 1 |
| A0 | Junction of LDR to Uno 5 V and 10 kΩ to GND | Darker gives a lower number |
| A1 | LM35 output | Check the pinout of your package. Power from Uno 5 V and GND |
| A5 | Ball switch to GND | Count changes when gently tapped |
| A2, A3 | Red, green LED anodes through separate 330 Ω resistors | Cathodes to GND |
| D6 optional | Servo signal only | Leave disconnected for calibration. Use a separately rated supply and common ground |
| D0, D1 | Leave free | USB serial at 115200 baud |

Power the Uno by USB. Never power the winch or servo from the Pi or Uno supply pins. Check driver polarity and motor voltage before applying power. Keep D9–D13 free. The core sketch needs no RFID module or relay. Use an accessible physical power cut and a tether even if the software passes.

## Check inputs first

1. Open [the Uno sketch](../firmware/arduino_uno_canary/arduino_uno_canary.ino) in Arduino IDE. Choose Arduino Uno, select its port, keep `TRAVEL_STEPS 0` and `USE_HEAD 0`, then upload. Open Serial Monitor at **115200**, line ending **Newline**. Expect JSON with protocol 2 and stroke 0. The station cannot drive this firmware.
2. Confirm both end switches read 0 at mid-travel. Press D8 alone for home = 1. Release it. Press the lower switch alone, then disconnect its wire. Both tests must give limit_hit = 1. Reconnect. If both switches are active, correct the wiring and reset the Uno. Never bridge a switch to silence a fault.
3. At home with the lower switch clear, press and release D7. Check armed goes 1 then 0. Keep the button released at startup. A fault locks the motor until inspection and reset.
4. Record light values in the final lighting. The highest blocked reading must be lower than the lowest clear reading. Use their midpoint as DANGER_LDR_THRESHOLD. Reposition or shade the sensor if the ranges overlap. Check LM35 against room temperature and count perch taps. The default limits are 210 ADC, four hits per two-second interval and 55 °C. Treat readings below 5 °C as invalid.

## Measure travel

1. With no line and no prop, mark the spool. Place the upper mechanism at home. Connect motor power with the disconnect in reach. Send `JOG 32` once, then hold D7. The motor moves at most 32 half-steps. Release D7. A jog is single-use. Confirm the direction pays out line. If reversed, disconnect power and correct winding before proceeding. With the top switch still pressed this test will not wind back.
2. Disconnect motor power. Mount the guide and line without the prop. Set top position so D8 opens within 64 steps of moving down. Fit the lower switch well before the physical stop. Keep a second stop and tether beyond the switch, above the perch. Restore power only after securing the frame.
3. Start with `JOG 64`. Hold D7 and check the line. Release early to confirm reversal. Increase in small measured increments from home. The command is an absolute distance from home, up to 12000 half-steps. Each jog needs a new command. Release after each test. Never leave the motor holding unattended.
4. Record **peak** when the lower switch opens and the winch retracts. Repeat three times. Use the smallest repeatable count as `TRAVEL_STEPS`. Stop if the string slips, binds or layers unevenly. A failed return permits only 32 extra steps before lockout. If the controller resets away from home, isolate power, support the mechanism and realign it by hand before restarting.
5. Set the measured value in the sketch and upload again. Close Serial Monitor before starting the Pi service. A positive stroke disables JOG. In operation, the normal trip is 84% of this count and the firmware target is capped at 87%. Confirm enough measured clearance for both. Travel is estimated, so retain the independent stops.

| Measurement | Run 1 | Run 2 | Run 3 |
| --- | --- | --- | --- |
| Peak at lower switch, steps | | | |
| Clear light minimum | | | |
| Blocked light maximum | | | |
| Lowest clearance, mm | | | |
| Returned to D8, yes/no | | | |

## First Pi run

- Use the baseline configuration first. In **both** Compose files set SIMULATE_HARDWARE to "false", SERIAL_PORT to the actual Uno device, and change the volume name in both places to `bench-data`. Set the measured light threshold under environment as a quoted integer. Do not share a simulation volume with the physical rig. Use only one serial reader.
- Boot with D7 released, D8 engaged and the lower circuit closed. Verify **Physical rig**, HTTP 200 and the expected stroke. BENCH_MODE means the sketch still has zero travel. UNO_OFFLINE means stop and check the cable, port and protocol, then restart the service. No live telemetry means no physical drill.
- After the baseline has passed probation, hold D7 to run an unloaded drill. Release early once, then try a full cycle. The controller commands return on a trip. Release D7 for the system to finish. Require a real top switch indication and zero steps. Check three consecutive runs. Test loss of controller commands on an unloaded rig with the Uno still powered. A lost USB power supply cannot retract the winch.
- Add only the tethered foam prop. Repeat the clearance and return checks. Stop for missed steps, unexpected motion, hot parts, unstable power or failure to home. Never adjust a powered winch.
- For the fault configuration, release the button before deploy. Press and hold after the new version appears, within probation. Release on trip. Preserve the Admiral workload history and incident file. A board reset in transit requires manual inspection.
- Add camera, optional head, sound and printing one at a time. For the head, install Servo and set USE_HEAD to 1 only after checking movement from 60° to 120° unloaded. Set PRINTER_ENABLED to "true" only after a CUPS queue test. A queued job does not prove paper emerged. The PDF is available even without the printer.

References · [Uno pinout](https://docs.arduino.cc/hardware/uno-rev3/) · [Arduino pull-ups](https://docs.arduino.cc/tutorials/generic/digital-input-pullup/) · [LM35 datasheet](https://www.ti.com/product/LM35)
