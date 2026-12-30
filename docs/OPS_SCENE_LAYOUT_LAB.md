# Scene Layout Lab

A reusable local JSON geometry planner for original PlotRoar sets. It checks static topology, clearances, physical prop fit and camera occupancy before the animator spends time on blocking/rendering. It complements, rather than replaces, the asset catalog (provenance/version/rights), Animation Director (per-frame motion and contacts), and visual QA. It is not a building safety code, architectural approval, Blender collision simulation or filmmaking-quality predictor. All numbers are editorial planning heuristics with explicit geometry and meter scale.

Python 3.10+ standard library only. No downloads, paid services, employee data, rendering, or publishing. Geometry is newly authored original parametric boxes. Templates contain placeholder asset IDs that identify those boxes, not actual registered or rights-reviewed Blender models.

## Quick start

```sh
python -m porchlight.ops.scene_layout_lab template supermarket > private-supermarket.json
python -m porchlight.ops.scene_layout_lab audit private-supermarket.json > private-audit.json
```

Also available: `apartment` and `office`. All three make separate connected rooms, meter-sized fixtures with editable coordinates, a physically traversable shared doorway, clear aisle zones, a complete walking path, measured prop dimensions, varied categories, and a 9:16 perspective composition. The apartment includes a supported TV on its own stand; supermarket features shelves, coolers, checkout, storage; office includes multiple workstations, meeting table, archive and copier. Layouts are abstract block-outs, not polished or animated scenes. Increase or vary props, architecture, lighting, dimensions and story-specific geography before production.

The auditor outputs PASS (all declared checks pass), WARN (evidence gaps or composition heuristics), or FAIL (geometric error). Exit 2 signals FAIL or invalid input; a WARN still needs creative review. Report includes input SHA-256 when run via CLI. Keep production plans and reports private; only source code and generic templates belong in the public repo.

## Schema

All positions are world X/Y/Z meters, Z up. Axis-aligned boxes use `[xmin,ymin,zmin,xmax,ymax,zmax]`. Rectangles use `[xmin,ymin,xmax,ymax]`. IDs are unique per collection. Required root is `{"units":"m","rooms":[...]}`; a full plan should include props, door and stair topology, aisles, paths, shots, and optional anchor bindings.

| Record | Fields |
|---|---|
| Rooms | `id, box`. Shared faces may touch; overlapping interior volumes fail. |
| Props | `id, room, box, category, obstacle, asset_id, expected_dimensions_m` [x,y,z], optional `dimension_tolerance_m` default .02, `support` = floor or another prop ID, `anchors` = map of named world XYZ points. Missing fit/category/obstacle/asset/support metadata warns. Unknown asset IDs are not looked up; independently validate in private catalog. |
| Anchor bindings | `a: [prop_id,anchor_id], b: [...] , tolerance_m` default .015. Checks static distance between known anchor points; missing bindings warn, gaps fail. |
| Doors | `id, rooms:[id,id], axis:x or y, plane` wall position; `span:[lo,hi]` along other horizontal axis; `height_m`, optional `min_width_m` default .9 and `approach_depth_m` default .7. |
| Stairs | `id, rooms:[lower,upper], bottom:[x,y,z], top:[x,y,z], width_m, steps, headroom_m`. Only straight axis-aligned flight and flat floor endpoints supported. Step rise 0.12–0.20m; tread >= .23m; width >= .90m; headroom >= 2m. These are practical planning thresholds, not code claims. |
| Aisles | `id, room, rect, min_width_m` default .9, `height_m` default 1.8. Shorter edge is width. Keep obstacle volumes clear within footprint and specified height. |
| Paths | `id, radius_m, height_m, points:[{"room":id,"xyz":[x,y,z]},...]`. Avatar clearance uses a conservative square-radius footprint. Segments within a room occupy a convex rectangle; transitions must physically cross a clear connecting door with radius+height margin or follow a verified stair endpoint pair. |
| Shots | `id, camera:{room,position,target,up?,aspect,vertical_fov_deg,near_m?}, visible_props:[id,...]`. Camera position/target/up are XYZ; default up is Z and near plane .05m. List candidate geometry IDs by editorial framing plan, not claims of visibility. |

### Geometry behavior
- Prop extents must fall inside the room. Solid volume intersections fail; face/edge touches are allowed. A floor-supported object's bottom must be within 1.5cm of the floor. Supported objects must rest on an explicitly named same-room prop with fit and vertical clearance; no intersecting model envelopes. The check is conservative; intentionally interlocked or concave meshes need Blender-scale detailed geometry review.
- Door opens only on an actual shared face, matching floor elevations, with a span within both rooms and clear approach. A doorway label by itself cannot connect disconnected rooms. Paths cannot jump between rooms through an opaque wall.
- Stair checks require floor endpoint fit, a supported projected corridor within one room footprint, valid rise/run, stated headroom and absence of modeled obstruction. The plan does **not** model slab openings, detailed stair meshes, railing collisions, or physically simulated head trajectories. Explicitly verify stair holes/landings and real rendered geometry in Blender. Unknown headroom fails; this prevents a supposed staircase from silently connecting to a wall.
- Path collision tests use continuous segment intersections against expanded prop XY bounds and overlapping vertical extents. This detects obstacles between widely spaced waypoints without frame sampling. AABB-only conservative coverage is not rotated/polygon/mesh collision; exact tangency may not be counted. Obstacles marked false are deliberately excluded from walk clearance; only use when genuinely decorative/nonblocking.
- Room density is union footprint divided by floor area (no stacked double count) and category count; sparse (<5% or <2 categories) and crowded (>65%) flag review. A giant room with a few props can still have useful story composition; do not use these thresholds as targets independent of script.
- Camera projection transforms all AABB corners and intersects near-plane-crossing edges before projecting perspective. Reports union screen rectangle occupancy, category occupancy, projected object count and distance span in meters. It detects sparse (<12% geometry coverage or <2 categories) compositions, but **no actual mesh occlusion or wall visibility is measured**. This conservative projection may overestimate coverage, so always inspect the rendered sequence. 
- This starter does not model dynamic door swings, floor/ceiling meshes, lighting, occlusion, animation frames, implementation safety, or polished object silhouettes. Use Animation Director with evaluated Blender per-frame evidence for dynamic collisions, hand grips, walk contacts, camera framing and continuity.

## Example modifications

To model a narrow passage, reduce its width and rerun audit; the doorway and transition should fail. To catch a clipping shelf, place an obstacle across the path, not only at a waypoint. For imported model dimensions, measure actual metric AABB in Blender, set `expected_dimensions_m` from creator-reviewed dimensions, and map named grip anchors to world positions. An unknown or unmeasured anchor is not proof of contact.

```sh
python -m unittest discover -s tests -p test_ops_scene_layout_lab.py -v
```

The tests create actual geometric fixtures for all three starters, continuous path collisions, stairs connecting floors vs terminating outside the destination, narrow and blocked door/aisle, misplaced/floating prop, anchor gap, exact pinhole projection, union footprint, missing metadata and real JSON CLI round trip.
