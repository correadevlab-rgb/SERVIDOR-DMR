use std::io::{self, Read, Write};

use blip25_mbe::vocoder::{Rate, Vocoder};

const DMR72_BYTES: usize = 9;

fn main() -> io::Result<()> {
    let mut vocoder = Vocoder::new(Rate::AmbePlus2_3600x2450);
    let mut stdin = io::stdin().lock();
    let mut stdout = io::stdout().lock();
    let mut frame = [0u8; DMR72_BYTES];

    loop {
        match stdin.read_exact(&mut frame) {
            Ok(()) => {
                let pcm = vocoder.decode_bits(&frame).map_err(|err| {
                    io::Error::new(io::ErrorKind::InvalidData, format!("decode failed: {err}"))
                })?;
                for sample in pcm {
                    stdout.write_all(&sample.to_le_bytes())?;
                }
                stdout.flush()?;
            }
            Err(err) if err.kind() == io::ErrorKind::UnexpectedEof => return Ok(()),
            Err(err) => return Err(err),
        }
    }
}
