"""用独立参考实现校验扫描段八连通和分块预乘。"""
from collections import deque
import unittest

import numpy as np
from PIL import Image

from core.image_processor import _EdgeRuns, _edge_connects_to_seeds, _resize_rgba_premultiplied


def reference_points(content,seeds):
    h,w=content.shape
    seen=set()
    queue=deque(zip(*np.where(seeds & content)))
    while queue:
        y,x=queue.popleft()
        if (y,x) in seen:
            continue
        seen.add((y,x))
        for ny in range(max(0,y-1),min(h,y+2)):
            for nx in range(max(0,x-1),min(w,x+2)):
                if (ny,nx) not in seen and content[ny,nx]:
                    queue.append((ny,nx))
    return [any(x==0 for _,x in seen),any(x==w-1 for _,x in seen),
            any(y==0 for y,_ in seen),any(y==h-1 for y,_ in seen)]


def reference_resize(im, size, resample):
    src=np.asarray(im,dtype=np.float32)
    a=src[:,:,3]/255.0
    premul=Image.fromarray((src[:,:,:3]*a[...,None]).astype(np.uint8)).resize(size,resample)
    alpha=im.getchannel("A").resize(size,resample)
    x=np.asarray(alpha,dtype=np.float32)/255.0
    color=np.asarray(premul,dtype=np.float32)/np.maximum(x,1e-6)[...,None]
    color[x<=1e-6]=0
    image=Image.fromarray(np.clip(color,0,255).astype(np.uint8))
    image.putalpha(alpha)
    return image


class KernelTests(unittest.TestCase):
    def test_seed_connectivity_for_sparse_and_dense_edges_in_any_order(self):
        rng=np.random.default_rng(2916)
        sides=["left","right","top","bottom"]
        for shape in ((1,1),(1,17),(18,1),(15,20),(22,17)):
            for density in (0,.01,.18,.42,.68,.84,1):
                for _ in range(6):
                    mask=rng.random(shape)<density
                    seeds=rng.random(shape)<.08
                    expected=reference_points(mask,seeds)
                    memo=_EdgeRuns()
                    for i in rng.permutation(4):
                        self.assertEqual(_edge_connects_to_seeds(mask,seeds,sides[i],memo),expected[i])

    def test_resize_matches_whole_float_arrays_across_chunk_boundaries(self):
        rng=np.random.default_rng(7621)
        for shape,size,filter_ in [((3,7),(850,501),Image.Resampling.BILINEAR),
                                   ((702,441),(120,165),Image.Resampling.LANCZOS),
                                   ((257,1074),(566,539),Image.Resampling.BICUBIC)]:
            raw=rng.integers(0,256,(*shape,4),dtype=np.uint8)
            for alpha in (None,0,255):
                if alpha is not None:
                    raw[:,:,3]=alpha
                image=Image.fromarray(raw)
                before=image.tobytes()
                scaled=_resize_rgba_premultiplied(image,size,filter_)
                self.assertEqual(scaled.tobytes(),reference_resize(image,size,filter_).tobytes())
                self.assertEqual(before,image.tobytes())
