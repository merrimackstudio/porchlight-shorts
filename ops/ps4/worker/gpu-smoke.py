import bpy, math, time
s=bpy.context.scene
s.render.engine='BLENDER_EEVEE'
s.eevee.taa_render_samples=8
s.render.resolution_x=320;s.render.resolution_y=568;s.render.resolution_percentage=100
s.render.fps=24
s.render.image_settings.file_format='PNG'
s.render.filepath='//frame_'
s.frame_start=1;s.frame_end=4
o=bpy.data.objects['Cube'];o.rotation_euler=(0,0,0);o.keyframe_insert(data_path='rotation_euler',frame=1)
o.rotation_euler=(.12,.18,.48);o.keyframe_insert(data_path='rotation_euler',frame=4)
s.camera.data.lens=42
bpy.ops.wm.save_as_mainfile(filepath='smoke.blend')
