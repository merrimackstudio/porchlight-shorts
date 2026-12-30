# Reusable Character Performance and Pose Library

This is an additive original block-character performance authoring and retarget system. It uses the existing Motion Rig Lab analytic two-link IK rather than duplicating skeletal math, applies it across four canonical arm/leg chains and animated root translation, and exports pose samples compatible with a tightly scoped native Blender armature clone. It is not a CloudRig install or a replacement for current production rigs.

The workflow follows the Blender 4.0 official [Pose Library manual](https://docs.blender.org/manual/en/4.0/animation/armatures/posing/editing/pose_library.html), where a pose is stored as a single-frame Action asset, and the [Blender Studio CloudRig introduction](https://studio.blender.org/tools/addons/cloudrig/introduction), which separates reusable rig components and control workflows. [CloudRig's native rig UI workflow](https://studio.blender.org/tools/addons/cloudrig/rig-ui) discusses preserving a pose through IK/FK switching using snap/bake operations. This tool uses explicit semantics, native actions, measured baking and fail-closed compatibility rather than downloading a studio rig, pretending full CloudRig integration or installing any add-on. Native testing was Blender 4.3.2, not 4.0.x.

## Authored original performance and user motion retargeting

    python -m porchlight.ops.performance_library --action offer_parcel --scale 1.2       --duration 1.5 --fps 24 --output offer.json
    python -m porchlight.ops.performance_library --action double_take --scale 1.2 --output react.json
    python -m porchlight.ops.performance_library --action accuse --rig explicit-rig.json --output accuse.json

Three original performances: a timed two-handed offering with real planned grip points, an anticipatory bracing and recoil double take, and a decisive accusation gesture. All have distinct root and arm staging, planted foot intervals and eased neutral exits; no face or spoken material is copied. Five reusable normalized arm pose definitions underlie the clips. The recipes are authored performance plans, not artist-approved acting.

Users can supply reviewed normalized motion in the explicit plotroar-performance-v1 format via --input. Portable source uses 12–60 fps, contiguous 1-based frames, normalized root_offset, reference_proportions (upper/total length ratio for each of left_arm, right_arm, left_leg, right_leg), and exactly those four semantic channels per frame. Each channel supplies target (normalized by target limb length), anchor (explicit target-world point label or null), and anchor_weight 0–1. An authored clip's schema and reference proportions can be inspected using authored_clip(). This format avoids unverified automatic mapping of external mocap or guessed axes; users must provide the explicit semantics in correctly converted Blender XYZ metre coordinates.

Target rig JSON takes root_origin_m, root_scale_m, chains (four exact semantic names, offset_m from root, upper_m, lower_m, pole direction), anchors (named fixed world points in metres), optional max_end_speed_mps. standard_rig(scale) generates an original reference proportion example; supply actual production measurements instead of assuming the reference size. Target limb ratios must match within explicit tolerance. Root displacement scales to the target body; endpoints scale to actual limb lengths. World anchors do not scale automatically: the producer specifies actual target floor, grip or prop points. Target-space contact weight blends into an anchor using IK so limbs cannot simply shrink. Full-weight world foot/hand contacts are checked against explicit reachable points; clamp and speed discontinuities fail rather than pass. Source recipe exits return to compatible neutral. A failed plan or ambiguous/missing semantics cannot be baked.

## Native Blender pose assets and action library

Use a trusted saved scene, explicit mapping and one to twelve successful retargeted JSON clips at uniform FPS. Native adapter requires exactly nine bones (one unparented root plus four two-bone branches with disconnected upper child and connected lower), unparented unit-scale armature, no constraints/drivers/NLA on the source, exact measured rest lengths, root origin and shoulder/hip offsets. The original source may have an ordinary Action; its existing keyframes are fingerprinted and preserved. Rig rotation must align with explicit mapped world rest offsets. This is deliberately not a generic control/deform rig, skinning, finger rig, stylized Roblox-specific asset importer or arbitrary mocap solver.

    blender -b --disable-autoexec --python-exit-code 1 -t 2 source.blend       -P tools/blender_performance_library.py -- --mapping rig-map.json       --clips offer.json react.json --output performance-library.blend --report measured.json

Map example (names must exactly match the saved source):

    {
      "rig":"Actor","root":"Root",
      "chains":{
        "left_arm":{"upper":"left_arm_up","lower":"left_arm_lo"},
        "right_arm":{"upper":"right_arm_up","lower":"right_arm_lo"},
        "left_leg":{"upper":"left_leg_up","lower":"left_leg_lo"},
        "right_leg":{"upper":"right_leg_up","lower":"right_leg_lo"}
      },
      "skin_meshes":["TorsoMesh"],
      "contact_surfaces":{"foot_L":"Floor","foot_R":"Floor","grip_L":"Parcel","grip_R":"Parcel"},
      "max_surface_gap_m":0.002
    }

Skin mesh copies are optional and explicitly mapped clean unparented meshes with exactly one bound source Armature modifier and known vertex-group names. The adapter copies rig, data and those meshes, rebinds copied modifiers to the duplicate, disables original mesh visibility only in the NEW output file to avoid duplicate mesh overlap, and never clears original animation. Duplicate rig source gets an independent editable native Action for each clip, with dense fixed-length quaternion pose keys and hemisphere continuity. Neutral and middle-key point poses are copied as Blender single-frame Action assets. Nonoverlapping sequential NLA strips share one boundary sample, with endpoint/joint/root and quaternion continuity required (within 2 mm, 0.03 rad). Different user clip exits must get an authored transition first; no automatic crossfade that floats anchored feet. Clips and single-frame assets can be retimed/stashed/blended manually in Blender's own editors and reevaluated. No actual CloudRig generated controls or NLA blending effects are tested beyond sequential strip playback.

The native evidence independently evaluates every sample after NLA composition, including root, limb heads/tails, seam continuity and every full-weight anchored endpoint. If contact_surfaces is present for an anchor, nearest actual evaluated named mesh surface is measured via native BVH from the evaluated bone endpoint. Missing surface mapping is UNKNOWN, and exceeding tolerance rejects the output. This is scoped bone-end point-to-surface distance, not full skin/foot shape contact, prop ownership, collision containment, actual rendered visuals or a guarantee of physical balance. Source and output SHA plus original Action signature are recorded. Artistic/release authorization always false. Run the original animation director exporter, collision/occlusion audits and media QC against actual production output independently.

## Tests

    python -m unittest discover -s tests -p test_ops_performance_library.py -v

Five tests cover three unique performances retargeted to two different proportion scales, all fixed-length limbs and anchored feet/grips, neutral clip exits, explicit incompatible/unreachable/ambiguous mapping failure, user-supplied canonical motion CLI and native Blender. The isolated Blender fixture is a wholly original 9-bone/9 weighted-mesh block character; two retargeted 19-frame clips compose into a native NLA sequence and four pose assets. It checks evaluated pose errors within 0.1 mm, required grip/foot surface gap against original local parcel/floor meshes, and preserves the original source Action and file checksum. All Blender assets in the test are generated locally and disposable; no production renders or external motion assets are used. Blender integration explicitly skips when Blender is absent.
