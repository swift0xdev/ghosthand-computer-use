"""Fast block-grid frame diffing, dirty rectangle extraction, and perceptual dHash."""

from __future__ import annotations

from PIL import Image, ImageChops

from ghosthand.types import FrameDiffResult, Rect


def compute_dhash(image: Image.Image, hash_size: int = 8) -> int:
    """Compute a 64-bit difference hash (dHash) for fast perceptual frame comparison."""
    resized = image.convert("L").resize(
        (hash_size + 1, hash_size), Image.Resampling.BILINEAR
    )
    pixels = resized.tobytes()
    bits = 0
    for row in range(hash_size):
        row_offset = row * (hash_size + 1)
        for col in range(hash_size):
            bits = (bits << 1) | (1 if pixels[row_offset + col] > pixels[row_offset + col + 1] else 0)
    return bits


def hamming_distance(hash_a: int, hash_b: int) -> int:
    return (hash_a ^ hash_b).bit_count()


def diff_frames(
    before: Image.Image,
    after: Image.Image,
    *,
    block_size: int = 32,
    pixel_threshold: int = 12,
    change_ratio_threshold: float = 0.002,
    origin_offset: tuple[int, int] = (0, 0),
) -> FrameDiffResult:
    """Compare two frames and return dirty bounding boxes + change ratio + dHash distance."""
    if before.size != after.size:
        after_cmp = after.resize(before.size, Image.Resampling.BILINEAR)
    else:
        after_cmp = after

    gray_a = before.convert("L")
    gray_b = after_cmp.convert("L")
    diff_img = ImageChops.difference(gray_a, gray_b)

    w, h = diff_img.size
    hist = diff_img.histogram()
    total_pixels = max(1, w * h)
    changed_pixels = sum(hist[pixel_threshold:])
    weighted_sum = sum(i * count for i, count in enumerate(hist))
    mean_abs_diff = weighted_sum / total_pixels
    change_ratio = changed_pixels / total_pixels

    ox, oy = origin_offset
    dirty_rects: list[Rect] = []
    if changed_pixels > 0:
        lut = [0] * min(256, max(0, pixel_threshold)) + [255] * max(0, 256 - max(0, pixel_threshold))
        mask = diff_img.point(lut)
        bbox = mask.getbbox()
        if bbox is not None:
            start_y = (bbox[1] // block_size) * block_size
            end_y = min(h, bbox[3])
            start_x = (bbox[0] // block_size) * block_size
            end_x = min(w, bbox[2])
            for by in range(start_y, end_y, block_size):
                y2 = min(h, by + block_size)
                for bx in range(start_x, end_x, block_size):
                    x2 = min(w, bx + block_size)
                    if mask.crop((bx, by, x2, y2)).getbbox() is not None:
                        dirty_rects.append(
                            Rect(left=ox + bx, top=oy + by, right=ox + x2, bottom=oy + y2)
                        )

    merged = _merge_adjacent_rects(dirty_rects, gap=4)
    dhash_dist = hamming_distance(compute_dhash(before), compute_dhash(after_cmp))
    changed = (change_ratio >= change_ratio_threshold) or (len(merged) > 0 and mean_abs_diff >= 0.4)

    return FrameDiffResult(
        changed=changed,
        change_ratio=round(change_ratio, 6),
        mean_abs_diff=round(mean_abs_diff, 4),
        dirty_rects=tuple(merged[:64]),
        dhash_distance=dhash_dist,
    )


def _merge_adjacent_rects(rects: list[Rect], gap: int = 4) -> list[Rect]:
    if not rects:
        return []
    merged: list[Rect] = list(rects)
    did_merge = True
    while did_merge and len(merged) > 1:
        did_merge = False
        next_pass: list[Rect] = []
        used = [False] * len(merged)
        for i, r1 in enumerate(merged):
            if used[i]:
                continue
            cur = r1
            used[i] = True
            for j in range(i + 1, len(merged)):
                if used[j]:
                    continue
                r2 = merged[j]
                if (
                    cur.left - gap <= r2.right
                    and cur.right + gap >= r2.left
                    and cur.top - gap <= r2.bottom
                    and cur.bottom + gap >= r2.top
                ):
                    cur = Rect(
                        left=min(cur.left, r2.left),
                        top=min(cur.top, r2.top),
                        right=max(cur.right, r2.right),
                        bottom=max(cur.bottom, r2.bottom),
                    )
                    used[j] = True
                    did_merge = True
            next_pass.append(cur)
        merged = next_pass
    return merged
