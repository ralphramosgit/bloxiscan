# Bloxiscan data results

The same tables as `bloxiscan_results.xlsx`. Fill in the Excel file, save it, then run `.venv/bin/python experiments/sheet_to_md.py` to update this page.

## Objects

| Object             | Name to type on the site | What it tests                                             | What I expect                                                                                                                         | Real height (cm) | Real width (cm) | Real depth (cm) | Scans | Last result | Cameras placed | Reprojection error (px) | Model width (cm) | Width error | Model depth (cm) | Depth error | Texture seen | Watertight | Shape score (1 to 5) | Works in Roblox? | What happened                       |
|--------------------|--------------------------|-----------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------|------------------|-----------------|-----------------|-------|-------------|----------------|-------------------------|------------------|-------------|------------------|-------------|--------------|------------|----------------------|------------------|-------------------------------------|
| Conditioner bottle | conditioner_bottle       | Plain, smooth surface with almost nothing to match        | Carving from outlines works; building from matched points alone doesn't                                                               | 14.61            |                 |                 | 2     | Done        | 100%           | 0.97                    | 6.2              |             | 6.2              |             | 88%          | Yes        |                      |                  | Second video, carved from outlines. |
| Plush toy          | plush_toy                | Soft, rounded, furry                                      | Good overall shape; gaps between the tail and the body fill in                                                                        | 12.00            |                 |                 | 1     | Done        | 100%           | 0.70                    | 13.1             |             | 14.5             |             | 85%          | Yes        |                      |                  | Carved from outlines.               |
| Shoes              | shoe                     | Deep opening, laces, uneven shape                         | Outside shape good; the opening gets filled in                                                                                        |                  |                 |                 | 0     |             |                |                         |                  |             |                  |             |              |            |                      |                  |                                     |
| Wired headphones   | wired_headphones         | Very thin parts                                           | The cable breaks up or vanishes, since it is only a voxel or two thick                                                                |                  |                 |                 | 0     |             |                |                         |                  |             |                  |             |              |            |                      |                  |                                     |
| Mug                | mug                      | Hole in the handle, hollow inside                         | The handle hole may close up, as on the Hydro Flask, unless the mug fills the frame; the inside comes out solid                       |                  |                 |                 | 0     |             |                |                         |                  |             |                  |             |              |            |                      |                  |                                     |
| Jacket             | jacket                   | Flat, soft, no fixed shape                                | Weak: a low object sets a poor scale and is hard to cut off the table                                                                 |                  |                 |                 | 0     |             |                |                         |                  |             |                  |             |              |            |                      |                  |                                     |
| Clear water bottle | clear_water_bottle       | See-through                                               | Cameras fine, outline is the risk; the texture shows the table through the bottle                                                     |                  |                 |                 | 0     |             |                |                         |                  |             |                  |             |              |            |                      |                  |                                     |
| Hydro Flask        | hydroflask               | Failure example: hole in the handle, dents, poor lighting | Already scanned: the hole closed up. The masking step painted over it in most frames (results/figures/hydroflask_handle_outlines.jpg) |                  |                 |                 | 0     |             |                |                         |                  |             |                  |             |              |            |                      |                  |                                     |

Width and depth are the sides of the tightest rectangle around the model seen from above, shorter side first. Height has no error column, because the height typed on the site sets the model's scale.

## Scans

| Scan ID | Date             | Object             | Result | Frames sampled | Frames kept | Cameras placed | Reprojection error (px) | 3D points | Height (cm) | Width (cm) | Depth (cm) | Triangles before | Triangles after | Watertight | Texture seen | Size set from   | Time (s) | Error | Width error | Depth error | Cameras placed (%) | Shape score (1 to 5) | Works in Roblox? | What happened                                                                                            |
|---------|------------------|--------------------|--------|----------------|-------------|----------------|-------------------------|-----------|-------------|------------|------------|------------------|-----------------|------------|--------------|-----------------|----------|-------|-------------|-------------|--------------------|----------------------|------------------|----------------------------------------------------------------------------------------------------------|
| mac-1   | 2026-11-26 19:13 | conditioner_bottle | Done   | 377            | 171         | 171            | 0.77                    | 21,751    | 14.6        | 25.8       | 28.3       | 30,090           | 20,000          | No         |              | height 14.61 cm |          |       |             |             | 100%               |                      |                  | First video, before outline carving: built from matched points only, so most of the surface was guessed. |
| mac-2   | 2026-11-26 20:40 | conditioner_bottle | Done   | 411            | 199         | 199            | 0.97                    | 14,538    | 14.6        | 6.2        | 6.2        | 53,388           | 20,000          | Yes        | 88%          | height 14.61 cm |          |       |             |             | 100%               |                      |                  | Second video, carved from outlines.                                                                      |
| mac-3   | 2026-12-01 16:28 | plush_toy          | Done   | 396            | 193         | 193            | 0.70                    | 73,744    | 12.0        | 13.1       | 14.5       | 93,760           | 20,000          | Yes        | 85%          | height 12 cm    |          |       |             |             | 100%               |                      |                  | Carved from outlines.                                                                                    |

## What each setting does

One setting changed at a time on two videos already filmed; the rest stayed at what the site uses. No cloud scans were used.

Outline error: how far the model's edge is from the object's edge, in mm, measured in frames that were kept out of the carving. Lower is better. The site's setting is in bold.

These scores can't show a mistake the outlines make themselves, such as a handle hole that the masking step painted over.

### 1. How the shape is built

Carving is 0.7 to 1.0 mm off. Building from COLMAP's matched points alone is about 11 mm off and leaves holes.

| Method                  | Conditioner bottle | Plush toy |
|-------------------------|--------------------|-----------|
| **Carve from outlines** | **0.7**            | **1.0**   |
| Matched points only     | 10.8               | 10.8      |

### 2. How many outlines to carve with

15 well-spread outlines get within 0.1 mm of using all of them (174 and 169). 10 is too few for the plush toy.

| Outlines | Conditioner bottle | Plush toy |
|----------|--------------------|-----------|
| 10       | 0.76               | 1.64      |
| 15       | 0.70               | 1.09      |
| 30       | 0.69               | 1.08      |
| 60       | 0.68               | 1.01      |
| **All**  | **0.67**           | **1.02**  |

### 3. How fine the voxel grid is

The setting that matters most. 160 is where it levels off: 240 gains about 0.14 mm but takes 3 to 4 times as long.

| Voxels along the longest side | Conditioner bottle | Plush toy |
|-------------------------------|--------------------|-----------|
| 40                            | 4.45               | 4.25      |
| 80                            | 1.38               | 1.77      |
| **160**                       | **0.67**           | **1.02**  |
| 240                           | 0.55               | 0.87      |

### 4. How many outlines must agree to keep a voxel

90% is best on both objects. Lower leaves extra material on; at 100%, one bad outline is enough to cut into the object.

| Share that must agree | Conditioner bottle | Plush toy |
|-----------------------|--------------------|-----------|
| 70%                   | 1.97               | 4.10      |
| 80%                   | 1.09               | 1.99      |
| **90%**               | **0.67**           | **1.02**  |
| 95%                   | 0.74               | 1.05      |
| 100%                  | 7.45               | 12.20     |

### 5. How many triangles to keep

Nothing measurable is lost at Roblox's 20,000 limit: the gap is the same as the measurement's own noise (0.18 and 0.27 mm).

| Triangles  | Conditioner bottle | Plush toy |
|------------|--------------------|-----------|
| 500        | 0.234              | 0.402     |
| 1,000      | 0.201              | 0.323     |
| 2,000      | 0.188              | 0.290     |
| 5,000      | 0.184              | 0.277     |
| 10,000     | 0.182              | 0.273     |
| **20,000** | **0.182**          | **0.272** |

### Same test with Open3D's simplifier

Our simplifier keeps more of the shape at 2,000 triangles and below, but takes about 14 times as long.

| Triangles | Conditioner bottle | Plush toy |
|-----------|--------------------|-----------|
| 500       | 0.338              | 0.661     |
| 1,000     | 0.238              | 0.424     |
| 2,000     | 0.200              | 0.324     |
| 5,000     | 0.186              | 0.283     |
| 10,000    | 0.183              | 0.275     |
| 20,000    | 0.182              | 0.273     |

### 6. Texture size, scored against real frames

PSNR in dB against real frames kept out of the texture, higher is better. 512 scores the same as 1024, so texture size isn't the limit.

| Texture size | Conditioner bottle | Plush toy |
|--------------|--------------------|-----------|
| 512          | 24.8               | 17.3      |
| **1,024**    | **24.9**           | **17.3**  |

Every run is in [settings_tests.csv](settings_tests.csv).

## Figures

**conditioner bottle2 photo vs model**

![conditioner bottle2 photo vs model](figures/conditioner_bottle2_photo_vs_model.jpg)

**hydroflask handle outlines**

![hydroflask handle outlines](figures/hydroflask_handle_outlines.jpg)

**plush toy photo vs model**

![plush toy photo vs model](figures/plush_toy_photo_vs_model.jpg)
