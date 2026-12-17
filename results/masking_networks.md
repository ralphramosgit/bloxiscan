# Why the cloud scan lost the pump head, and the fix

The same conditioner bottle video gave a good model on the Mac and a model with a mangled pump head
in the cloud. The rest of the pipeline is the same. The Mac traces the object with Apple Vision,
which doesn't run on Linux, so the cloud used a different network, IS-Net.

IS-Net missed more than half of the pump head in 11 of the 100 outlines, all in one part of the orbit
(frames 1290 to 1490, where a light, patterned cloth is right behind the top of the pump). Carving keeps
a voxel when 90% of the outlines that see it agree, so 11 bad outlines in 100 were enough to remove it.

![photo, Mac outlines, cloud outlines at 90%, cloud outlines at 85%](figures/masking_network_pump.jpg)

Outline error is the mean distance between the model's outline and the traced outline, in frames that
weren't used for carving. Apple Vision's outlines are the reference, which favors the first row.

| Conditioner bottle, 100 outlines | Agreement | IoU | Outline error | Pump head width |
|---|---|---|---|---|
| Apple Vision (Mac) | 90% | 0.956 | 0.68 mm | 47 mm |
| Apple Vision (Mac) | 87.5% | 0.952 | 0.75 mm | 47 mm |
| Apple Vision (Mac) | 85% | 0.946 | 0.84 mm | 48 mm |
| IS-Net (cloud, before) | 90% | 0.887 | 2.07 mm | 27 mm |

## What wasn't the cause

- **The height typed in.** It only scales the finished model.
- **Fewer outlines.** The cloud carves from 100 frames, the Mac from 174. Apple Vision with the same
  100 frames gave 0.68 mm against 0.67 mm with 174.
- **Cropping closer and tracing again with IS-Net.** This was worse: 18 of 100 outlines lost the pump.

## How much agreement to ask for

Outline error in mm, carving from IS-Net's outlines:

| Agreement | 70% | 75% | 80% | 85% | 87.5% | 90% |
|---|---|---|---|---|---|---|
| Conditioner bottle | 1.84 | 1.37 | 1.08 | 0.99 | 1.02 | 2.07 |
| Plush toy | 3.52 | 2.47 | 1.72 | 1.23 | 1.12 | 1.16 |

87.5% brings the pump back even with the bad outlines, and costs 0.07 mm when the outlines are good.

## What changed

1. The cloud traces with BiRefNet (general, lite). It kept the pump head in all 11 of the frames where
   IS-Net lost it. On the Hydro Flask, the hole in the handle was open in 7 of 9 outlines, against 2 of 9
   with IS-Net.
2. Carving asks for 87.5% agreement instead of 90%.
3. IS-Net stays in the worker image and takes over if BiRefNet can't run.

## Before and after

![photo, Mac, cloud before, cloud now](figures/masking_network_fix.jpg)

All three models come from the same 34 frames, 11 of them the ones IS-Net got wrong. That is a bigger share
of bad frames than in a real scan (11 of 100), so IS-Net does worse here than in the table above. "Match with
Vision" is the average IoU between each network's outlines and Apple Vision's.

| Conditioner bottle, 34 outlines | Match with Vision | Agreement | IoU | Outline error | Pump head width |
|---|---|---|---|---|---|
| Apple Vision (Mac) | - | 90% | 0.952 | 0.75 mm | 46 mm |
| IS-Net (cloud, before) | 0.957 | 90% | 0.883 | 2.22 mm | 35 mm (the collar, the pump is gone) |
| BiRefNet | 0.987 | 90% | 0.951 | 0.75 mm | 46 mm |
| BiRefNet (cloud, now) | 0.987 | 87.5% | 0.947 | 0.83 mm | 46 mm |

BiRefNet was run on a CPU for this test. Its speed on the cloud's GPU was not measured here.
