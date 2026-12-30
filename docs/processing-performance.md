# Processing performance

These desktop measurements isolate `process()` using the simulated color chart
and seed 42. They exclude acquisition, UI, framing, JPEG encoding and display
transfer. The [camera baseline](benchmark-baseline.txt) includes those camera
stages separately. For the camera benchmark run
`python -m grain.camera_test --simulate --benchmark 10 --all-presets`.

Each pair used the same input, alternating the old and new implementations
after one warmup. The table shows medians in milliseconds over 30 previews
(320×240) and five stills (1280×960). Polaroids used the center square.

| Preset | Preview before | Preview after | Still before | Still after |
| --- | ---: | ---: | ---: | ---: |
| modern-digicam | 22.946 | 13.374 | 311.885 | 261.046 |
| sony-cyber-shot | 17.533 | 9.467 | 308.097 | 235.712 |
| tungsten-800 | 19.249 | 9.576 | 385.337 | 301.739 |
| cinematic-dream | 23.363 | 11.707 | 372.798 | 328.756 |
| polaroid | 12.585 | 7.273 | 216.552 | 171.609 |
| polaroid-bw | 4.114 | 4.058 | 89.208 | 90.183 |
| polaroid-expired | 12.903 | 7.805 | 243.07 | 201.224 |
| raw | 0.949 | 0.001 | 24.716 | 0.001 |

Raw returns the input array directly. Writing a Raw JPEG still takes time.
The small change in Polaroid B&W still time is inconclusive with five samples.
The noise cache stores at most four sets of seeded preview fields (4.7 MiB
of pixel data). Brightness modulation runs on every frame. Larger images
and unseeded renders bypass that cache.

All eight presets produced identical RGB bytes before and after optimization
on the preview chart, full chart and a non-contiguous random crop with seed 42.
