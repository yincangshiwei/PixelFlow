//! 透明缩放、蒙版和放大图通道的可选内核。重采样仍使用 Pillow。
//! 独立编译 rustc --edition=2021 -O --crate-type cdylib pixels.rs
use std::slice;
mod matting_pixels;
mod upscale_pixels;

/// # Safety
/// The caller provides non-overlapping contiguous buffers for n RGBA inputs
/// and n RGB outputs. The buffers remain alive for the duration of this call.
#[no_mangle]
pub unsafe extern "C" fn premultiply(src: *const u8, dst: *mut u8, n: usize) -> bool {
    if src.is_null() || dst.is_null() || n > isize::MAX as usize / 4 {
        return false;
    }
    let rgba = unsafe { slice::from_raw_parts(src, n * 4) };
    let rgb = unsafe { slice::from_raw_parts_mut(dst, n * 3) };
    for (pixel, out) in rgba.chunks_exact(4).zip(rgb.chunks_exact_mut(3)) {
        let alpha = pixel[3] as f32 / 255.0;
        for c in 0..3 {
            out[c] = (pixel[c] as f32 * alpha) as u8;
        }
    }
    true
}

/// # Safety
/// The caller provides non-overlapping contiguous buffers holding n RGB
/// pixels, n alpha bytes and room for n RGBA outputs.
#[no_mangle]
pub unsafe extern "C" fn unpremultiply(src: *const u8, mask: *const u8, dst: *mut u8, n: usize) -> bool {
    if src.is_null() || mask.is_null() || dst.is_null() || n > isize::MAX as usize / 4 {
        return false;
    }
    let rgb = unsafe { slice::from_raw_parts(src, n * 3) };
    let alpha = unsafe { slice::from_raw_parts(mask, n) };
    let rgba = unsafe { slice::from_raw_parts_mut(dst, n * 4) };
    for ((pixel, &a), out) in rgb.chunks_exact(3).zip(alpha).zip(rgba.chunks_exact_mut(4)) {
        if a == 0 {
            out.fill(0);
            continue;
        }
        let fraction = a as f32 / 255.0;
        for c in 0..3 {
            // Rust float-to-u8 saturates at 255, rounding toward zero as in the Python reference.
            out[c] = (pixel[c] as f32 / fraction) as u8;
        }
        out[3] = a;
    }
    true
}
