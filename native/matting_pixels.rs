//! 单通道 Alpha 的八连通扫描。屏障占位 1，每次搜索单独占一位。
use std::{collections::VecDeque, slice};

const LEFT: u8 = 1;
const RIGHT: u8 = 2;
const TOP: u8 = 4;
const BOTTOM: u8 = 8;

// 从选中的边界出发，整段标记后再向相邻行各多查一个像素，包含对角线。
// 若一段已到达可信区域，裁边可提前结束。内部保护则遍历所有外部背景。
fn flood(
    mask: &mut [u8],
    width: usize,
    edges: u8,
    blocked: u8,
    mark: u8,
    reached: impl Fn(usize, usize, usize) -> bool,
) -> Result<bool, ()> {
    let height = mask.len() / width;
    let mut queue = VecDeque::new();
    let mut scan = |y: usize, start: usize, end: usize, queue: &mut VecDeque<_>| {
        let row = &mut mask[y * width..(y + 1) * width];
        let skip = blocked | mark;
        let mut x = start;
        while x < end {
            if row[x] & skip != 0 {
                x += 1;
                continue;
            }
            let mut left = x;
            while left > 0 && row[left - 1] & skip == 0 {
                left -= 1;
            }
            while x < width && row[x] & skip == 0 {
                x += 1;
            }
            if reached(y, left, x) {
                return Ok(true);
            }
            row[left..x].fill(mark);
            queue.try_reserve(1).map_err(|_| ())?;
            queue.push_back((y, left.saturating_sub(1), (x + 1).min(width)));
            x += 1;
        }
        Ok(false)
    };
    if edges & TOP != 0 && scan(0, 0, width, &mut queue)?
        || edges & BOTTOM != 0 && scan(height - 1, 0, width, &mut queue)?
    {
        return Ok(true);
    }
    if edges & (LEFT | RIGHT) != 0 {
        for y in 0..height {
            if edges & LEFT != 0 && scan(y, 0, 1, &mut queue)?
                || edges & RIGHT != 0 && scan(y, width - 1, width, &mut queue)?
            {
                return Ok(true);
            }
        }
    }
    while let Some((y, left, right)) = queue.pop_front() {
        if y > 0 && scan(y - 1, left, right, &mut queue)?
            || y + 1 < height && scan(y + 1, left, right, &mut queue)?
        {
            return Ok(true);
        }
    }
    Ok(false)
}

// 同时统计横向连续长度和每列连续满足条件的行数。结果写回已读完的行，
// 每像素仅处理一次，不需要转置、拷贝或为每次收缩新建全图。
fn erode(mask: &mut [u8], width: usize, radius: usize) -> Result<(), ()> {
    if radius == 0 {
        for v in mask {
            *v = (*v != 2) as u8;
        }
        return Ok(());
    }
    let diameter = 2 * radius + 1;
    let mut vertical = Vec::new();
    vertical.try_reserve_exact(width).map_err(|_| ())?;
    vertical.resize(width, 0_u8);
    for y in 0..mask.len() / width {
        let mut run = 0;
        for (&pixel, count) in mask[y * width..(y + 1) * width].iter().zip(&mut vertical) {
            run = if pixel == 2 { 0 } else { run + 1 };
            *count = if run >= diameter {
                count.saturating_add(1)
            } else {
                0
            };
        }
        if y >= radius {
            let row = &mut mask[(y - radius) * width..(y - radius + 1) * width];
            for (out, &count) in row.iter_mut().zip(&vertical[radius..]) {
                *out = (count as usize >= diameter) as u8;
            }
            row[width - radius..].fill(0);
        }
    }
    let bottom = mask.len() - radius * width;
    mask[bottom..].fill(0);
    Ok(())
}

fn valid(src: *const u8, dst: *mut u8, len: usize, w: usize, h: usize) -> bool {
    !src.is_null()
        && !dst.is_null()
        && len > 0
        && len <= isize::MAX as usize
        && w.checked_mul(h) == Some(len)
}

/// # Safety
/// src and dst are disjoint arrays of len bytes. dst is writable for this call.
#[no_mangle]
pub unsafe extern "C" fn matting_mask(
    src: *const u8,
    dst: *mut u8,
    len: usize,
    w: usize,
    h: usize,
    radius: usize,
) -> bool {
    if !valid(src, dst, len, w, h) || radius > 12 {
        return false;
    }
    let alpha = unsafe { slice::from_raw_parts(src, len) };
    let mask = unsafe { slice::from_raw_parts_mut(dst, len) };
    if w.min(h) <= radius * 2 {
        mask.fill(0);
        return true;
    }
    for (v, &a) in mask.iter_mut().zip(alpha) {
        *v = (a >= 128) as u8;
    }
    flood(mask, w, LEFT | RIGHT | TOP | BOTTOM, 1, 2, |_, _, _| false).is_ok()
        && erode(mask, w, radius).is_ok()
}

/// # Safety
/// src and scratch are disjoint arrays of len bytes. scratch is writable.
/// Return a bitset of edges connected to trusted seeds, or 255 on failure.
#[no_mangle]
pub unsafe extern "C" fn matting_edges(
    src: *const u8,
    scratch: *mut u8,
    len: usize,
    w: usize,
    h: usize,
    threshold: usize,
    x0: usize,
    y0: usize,
    x1: usize,
    y1: usize,
) -> u8 {
    if !valid(src, scratch, len, w, h) || threshold >= 255 || x0 >= x1 || x1 > w || y0 >= y1 || y1 > h {
        return 255;
    }
    let alpha = unsafe { slice::from_raw_parts(src, len) };
    let mask = unsafe { slice::from_raw_parts_mut(scratch, len) };
    let cutoff = threshold.max(8) as u8;
    let trusted = threshold.max(64) as u8;
    for (v, &a) in mask.iter_mut().zip(alpha) {
        *v = (a <= cutoff) as u8;
    }
    let reached = |y, left: usize, right: usize| {
        let lo = left.max(x0);
        let hi = right.min(x1);
        y0 <= y && y < y1 && lo < hi && alpha[y * w + lo..y * w + hi].iter().any(|&v| v > trusted)
    };
    let mut result = 0;
    let mut blocked = 1;
    for edge in [LEFT, RIGHT, TOP, BOTTOM] {
        let mark = edge << 1;
        match flood(mask, w, edge, blocked, mark, reached) {
            Ok(true) => result |= edge,
            // 完整查过的非连通区也不可能从另一条边抵达主体。
            Ok(false) => blocked |= mark,
            Err(()) => return 255,
        }
    }
    result
}
