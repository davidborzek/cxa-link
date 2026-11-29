use rppal::gpio::{Gpio, OutputPin};
use spin_sleep::SpinSleeper;
use std::time::Duration;

const RC5_PERIOD_US: u64 = 889;

pub struct RC5Sender {
    pin: OutputPin,
    sleeper: SpinSleeper,
    address: u8,
}

impl RC5Sender {
    pub fn new(pin_number: u8, address: u8) -> Result<Self, rppal::gpio::Error> {
        let gpio = Gpio::new()?;
        let pin = gpio.get(pin_number)?.into_output();
        let sleeper = SpinSleeper::default();
        Ok(RC5Sender {
            pin,
            sleeper,
            address,
        })
    }

    fn manchester_bit(&mut self, bit: bool) {
        let delay = Duration::from_micros(RC5_PERIOD_US);

        if bit {
            self.pin.set_low();
            self.sleeper.sleep(delay);
            self.pin.set_high();
            self.sleeper.sleep(delay);
        } else {
            self.pin.set_high();
            self.sleeper.sleep(delay);
            self.pin.set_low();
            self.sleeper.sleep(delay);
        }
    }

    pub fn send(&mut self, command: u8, repeat: u8) {
        let start: u16 = if command < 64 { 0b110 } else { 0b100 };
        let msg: u16 =
            (start << 11) | ((self.address as u16 & 0x1F) << 6) | (command as u16 & 0x3F);
        let gap = Duration::from_millis(114);

        for _ in 0..repeat.max(1) {
            for i in (0..14).rev() {
                self.manchester_bit((msg >> i) & 1 == 1);
            }
            self.pin.set_low();
            self.sleeper.sleep(gap);
        }
    }
}
