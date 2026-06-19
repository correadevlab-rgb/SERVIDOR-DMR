use std::io::{self, Read, Write};

use blip25_mbe::vocoder::{Rate, Vocoder};

const PCM_BYTES: usize = 320;
const PCM_SAMPLES: usize = 160;

fn main() -> io::Result<()> {
    let mut vocoder = Vocoder::new(Rate::AmbePlus2_3600x2450);
    let mut stdin = io::stdin().lock();
    let mut stdout = io::stdout().lock();
    let mut frame = [0u8; PCM_BYTES];

    loop {
        match stdin.read_exact(&mut frame) {
            Ok(()) => {
                let mut pcm = [0i16; PCM_SAMPLES];
                for (sample, bytes) in pcm.iter_mut().zip(frame.chunks_exact(2)) {
                    *sample = i16::from_le_bytes([bytes[0], bytes[1]]);
                }

                let encoded = vocoder.encode_pcm(&pcm).map_err(|err| {
                    io::Error::new(io::ErrorKind::InvalidData, format!("encode failed: {err}"))
                })?;
                stdout.write_all(&encoded)?;
                stdout.flush()?;
            }
            Err(err) if err.kind() == io::ErrorKind::UnexpectedEof => return Ok(()),
            Err(err) => return Err(err),
        }
    }
}
