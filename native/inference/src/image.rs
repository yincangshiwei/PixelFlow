//! RGB8 PNG → Lanczos4 → ImageNet CHW。最后用半像素中心双线性插值回原图。
use crate::ben3::Result;
use png::{BitDepth, ColorType};
use std::{
    f64::consts::PI,
    fs::File,
    io::{BufReader, BufWriter, Write},
    path::Path,
};

pub const SIDE: usize = 1024;
const SCALE: i32 = 2048;

struct Tap {
    at: [usize; 8],
    weight: [i32; 8],
}

// 8 个相邻像素，边界延拓。两轴分别把归一化权重舍入为 11 位定点数。
fn lanczos(src: usize) -> Vec<Tap> {
    (0..SIDE)
        .map(|i| {
            let p = ((i as f64 + 0.5) * src as f64 / SIDE as f64 - 0.5) as f32;
            let first = p.floor() as i32 - 3;
            let at = std::array::from_fn(|k| (first + k as i32).clamp(0, src as i32 - 1) as usize);
            let mut values = [0f32; 8];
            for (k, v) in values.iter_mut().enumerate() {
                let x = PI * (p as f64 - (first + k as i32) as f64);
                *v = if x == 0.0 {
                    1.0
                } else {
                    (4.0 * x.sin() * (x / 4.0).sin() / (x * x)) as f32
                };
            }
            let norm = SCALE as f32 / values.iter().sum::<f32>();
            Tap {
                at,
                weight: values.map(|v| (v * norm).round_ties_even() as i32),
            }
        })
        .collect()
}

fn prepare(rgb: &[u8], w: usize, h: usize) -> Vec<f32> {
    let x_taps = lanczos(w);
    let mut planes = vec![0.0; 3 * SIDE * SIDE];
    let mut rows = vec![[0i32; 3]; SIDE * 8];
    let mut tags = [usize::MAX; 8];
    for (y, ty) in lanczos(h).iter().enumerate() {
        // 缓存最近的 8 行水平采样，避免为整张大图额外分配浮点像素。
        for &sy in &ty.at {
            let slot = sy % 8;
            if tags[slot] == sy {
                continue;
            }
            tags[slot] = sy;
            for (x, tx) in x_taps.iter().enumerate() {
                let mut sums = [0; 3];
                for k in 0..8 {
                    let start = (sy * w + tx.at[k]) * 3;
                    for c in 0..3 {
                        sums[c] += (rgb[start + c] as i32) * tx.weight[k];
                    }
                }
                rows[slot * SIDE + x] = sums;
            }
        }
        for x in 0..SIDE {
            let mut sums = [1i64 << 21; 3];
            for k in 0..8 {
                let row = rows[(ty.at[k] % 8) * SIDE + x];
                for c in 0..3 {
                    sums[c] += row[c] as i64 * ty.weight[k] as i64;
                }
            }
            for c in 0..3 {
                let v = (sums[c] >> 22).clamp(0, 255) as f32 / 255.;
                planes[(c * SIDE + y) * SIDE + x] =
                    (v - [0.485, 0.456, 0.406][c]) / [0.229, 0.224, 0.225][c];
            }
        }
    }
    planes
}

pub fn read_image(path: &Path, normalize: bool) -> Result<(usize, usize, Vec<f32>)> {
    let mut reader = png::Decoder::new(BufReader::new(File::open(path)?)).read_info()?;
    let info = reader.info();
    let (w, h) = (info.width as usize, info.height as usize);
    if info.color_type != ColorType::Rgb
        || info.bit_depth != BitDepth::Eight
        || info.trns.is_some()
        || info.animation_control.is_some()
        || w * h > 32_000_000
    {
        return Err("验证程序仅支持 3200 万像素以内的 RGB8 静态 PNG".into());
    }
    if !normalize {
        return Ok((w, h, Vec::new()));
    }
    let mut pixels = vec![0; w * h * 3];
    reader.next_frame(&mut pixels)?;
    Ok((w, h, prepare(&pixels, w, h)))
}

fn axis(dst: usize) -> Vec<(usize, usize, f32)> {
    let step = SIDE as f32 / dst as f32;
    (0..dst)
        .map(|i| {
            let p = ((i as f32 + 0.5) * step - 0.5).clamp(0., (SIDE - 1) as f32);
            (p as usize, (p as usize + 1).min(SIDE - 1), p.fract())
        })
        .collect()
}

pub fn restore(mask: &[f32], w: usize, h: usize) -> Vec<u8> {
    let mut out = Vec::with_capacity(w * h);
    let xs = axis(w);
    for (a, b, v) in axis(h) {
        for &(l, r, t) in &xs {
            let row = |i| mask[i * SIDE + l] * (1. - t) + mask[i * SIDE + r] * t;
            out.push(((row(a) * (1. - v) + row(b) * v) * 255.).round_ties_even() as u8);
        }
    }
    out
}

pub fn save_alpha(path: &Path, w: usize, h: usize, pixels: &[u8]) -> Result<()> {
    let mut output = BufWriter::new(File::create_new(path)?);
    let mut encoder = png::Encoder::new(&mut output, w as u32, h as u32);
    encoder.set_color(ColorType::Grayscale);
    encoder.set_depth(BitDepth::Eight);
    let mut writer = encoder.write_header()?;
    writer.write_image_data(pixels)?;
    writer.finish()?;
    output.flush()?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn no_resample_and_round_to_even() {
        let t = lanczos(SIDE);
        assert_eq!(t[0].weight, [0, 0, 0, SCALE, 0, 0, 0, 0]);
        assert_eq!(t[SIDE - 1].at[3], SIDE - 1);
        let alpha = vec![0.5; SIDE * SIDE];
        assert_eq!(restore(&alpha, 3, 2), [128; 6]);
    }
}
