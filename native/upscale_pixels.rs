//! Restore a resampled alpha channel in the DLSS worker's owned RGBA buffer.
use std::slice;

/// # Safety
/// The caller owns a writable buffer of 4 * count bytes and a separate
/// readable mask of count bytes for the duration of this call.
#[no_mangle]
pub unsafe extern "C" fn upscale_alpha(
    rgba: *mut u8,
    mask: *const u8,
    count: usize,
    protect: bool,
) -> bool {
    if rgba.is_null() || mask.is_null() || count > isize::MAX as usize / 4 {
        return false;
    }
    let pixels = unsafe { slice::from_raw_parts_mut(rgba, count * 4) };
    let alpha = unsafe { slice::from_raw_parts(mask, count) };
    for (pixel, &a) in pixels.chunks_exact_mut(4).zip(alpha) {
        if protect && a == 0 {
            pixel.fill(0);
        } else {
            pixel[3] = a;
        }
    }
    true
}
