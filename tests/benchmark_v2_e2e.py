#!/usr/bin/env python3
"""End-to-end synthetic v1 vs v2 benchmark (transport, multi-device farm, tri-layer diff).

All timings are local synthetic/mock measurements on loopback and local Node/Python;
real Figma Desktop and physical emulator timings vary by host hardware and app complexity.
"""
from __future__ import annotations

import asyncio
import base64
import json
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import blob_store
import design_device_diff
import device_farm
import ff_rpc
import figma_control
import figma_daemon
import figma_workspace
import local_endpoint
import schema_ids


def _draw_test_png(width: int = 390, height: int = 844, delta: bool = False) -> bytes:
    buf = bytearray((248, 250, 252, 255)) * (width * height)
    # Status bar header (y=0..44) + hero card (y=120..260) + CTA (y=720..776)
    rects = [
        ((0, 0, width, 44), (15, 23, 42, 255)),
        ((24, 120, width - 24, 260), (226, 232, 240, 255)),
        ((24, 720, width - 24, 776), (220, 38, 38, 255) if delta else (37, 99, 235, 255)),
    ]
    for (x1, y1, x2, y2), rgba in rects:
        raw_px = bytes(rgba)
        for y in range(y1, y2):
            off = y * width * 4
            buf[off + x1 * 4:off + x2 * 4] = raw_px * (x2 - x1)
    return design_device_diff.encode_png_rgba(width, height, buf)


def benchmark_diff_engine() -> dict:
    figma_png = _draw_test_png(390, 844, delta=False)
    device_png = _draw_test_png(390, 844, delta=True)
    figma_frame = {
        'id': '10:20',
        'name': 'Checkout',
        'screen': [390, 844],
        'nodes': [
            {
                'id': '10:21', 'semanticKey': 'cta.pay', 'text': '결제하기',
                'bounds': [24, 720, 366, 776],
                'style': {'background_hex': '#2563EB', 'color_hex': '#FFFFFF', 'font_size_px': 16},
            }
        ],
    }
    device_obs = {
        'run_id': 'ios-16-pro',
        'platform': 'ios',
        'screen': [390, 844],
        'chrome_masks': [[0, 0, 390, 44]],
        'tree_status': 'observed',
        'nodes': [
            {
                'index': 0, 'id': 'cta.pay', 'semantic_id': 'cta.pay', 'text': '결제하기',
                'bounds': [24, 720, 366, 776], 'visible': True, 'clickable': True,
                'computed_style': {'background_hex': '#DC2626', 'color_hex': '#FFFFFF', 'font_size_px': 16},
            }
        ],
        'issues': [],
    }
    with tempfile.TemporaryDirectory() as ws:
        # Note: pass Pillow decoded or pure PNG bytes; measure full compare including heatmap blob write.
        samples_ms: list[float] = []
        for _ in range(10):
            t0 = time.perf_counter()
            res = design_device_diff.compare_design_and_device(
                ws, figma_frame=figma_frame, device_observation=device_obs,
                figma_png=figma_png, device_png=device_png,
            )
            samples_ms.append((time.perf_counter() - t0) * 1000.0)
        return {
            'samples': len(samples_ms),
            'median_ms': round(statistics.median(samples_ms), 2),
            'p90_ms': round(sorted(samples_ms)[8], 2),
            'status': res['status'],
            'mean_ssim': res['visual']['mean_ssim'],
            'diff_boxes': len(res['visual']['diff_boxes']),
        }


def benchmark_multi_device_farm() -> dict:
    png = _draw_test_png(390, 844, delta=False)
    delay_per_capture_sec = 0.03

    class SimDriver(device_farm.BaseDeviceDriver):
        driver_mode = 'simulated-persistent'

        def observe(self):
            time.sleep(delay_per_capture_sec)
            return {
                'nodes': [{'id': 'cta.pay', 'text': '결제하기', 'bounds': [24, 720, 366, 776], 'parent_bounds': [0, 0, 390, 844], 'clickable': True}],
                'png': png,
                'screen': (390, 844),
                'keyboard_bounds': None,
                'safe_area_insets': {'top': 44, 'bottom': 34, 'left': 0, 'right': 0},
            }

    manifest = {
        'schema': schema_ids.ID['deviceMatrix'],
        'name': '6-Target Matrix',
        'targets': [
            {'id': f'target-{i}', 'platform': 'ios' if i % 2 == 0 else 'android', 'device': f'SIM-{i}'}
            for i in range(6)
        ],
        'steps': [
            {'action': 'launch', 'checks': {'expect_text': ['결제하기'], 'check_touch_targets': True}},
            {'action': 'capture', 'checks': {'expect_text': ['결제하기']}},
        ],
    }
    plan = device_farm.plan_matrix(manifest)
    with tempfile.TemporaryDirectory() as ws:
        t0 = time.perf_counter()
        serial_rep = device_farm.run_matrix_sync(
            ws, manifest, approval_sha256=plan['approval_sha256'],
            driver_factory=lambda _t: SimDriver(_t), max_parallel=1,
        )
        serial_ms = (time.perf_counter() - t0) * 1000.0

        t1 = time.perf_counter()
        parallel_rep = device_farm.run_matrix_sync(
            ws, manifest, approval_sha256=plan['approval_sha256'],
            driver_factory=lambda _t: SimDriver(_t), max_parallel=6,
        )
        parallel_ms = (time.perf_counter() - t1) * 1000.0

        return {
            'runs': parallel_rep['run_count'],
            'serial_ms': round(serial_ms, 2),
            'parallel_ms': round(parallel_ms, 2),
            'speedup_x': round(serial_ms / max(0.01, parallel_ms), 2),
            'unique_blobs_stored': blob_store.stat_store(ws)['blobs'],
        }


def main() -> int:
    diff_bench = benchmark_diff_engine()
    farm_bench = benchmark_multi_device_farm()
    phase1_proc = subprocess.run([sys.executable, '-B', str(ROOT / 'tests' / 'benchmark_v2_phase1.py')], capture_output=True, text=True)
    phase1_json = json.loads(phase1_proc.stdout) if phase1_proc.returncode == 0 else {'error': phase1_proc.stderr}
    summary = {
        'benchmark': 'figma-flow-v2-e2e-synthetic',
        'phase1_transport_and_reader': phase1_json,
        'phase2_multi_device_farm': farm_bench,
        'phase3_tri_layer_diff': diff_bench,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if phase1_proc.returncode == 0 else 1


if __name__ == '__main__':
    raise SystemExit(main())
