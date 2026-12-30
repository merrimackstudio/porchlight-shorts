import time,subprocess,math,json
from porchlight.art import engine,clay_night
clay_night.install_clay_renderer()
g=engine.Renderer(270,480,"clay")
t=time.monotonic()
f=48
p=subprocess.Popen(["ffmpeg","-hide_banner","-loglevel","error","-y","-f","rawvideo","-pix_fmt","rgb24","-s","270x480","-r","24","-i","-","-c:v","libx264","-threads","1","-preset","veryfast","-pix_fmt","yuv420p","benchmark.mp4"],stdin=subprocess.PIPE)
for i in range(f):
    s,_,_=clay_night.clay_stage(4,i/(f-1),i/24,2.0)
    im=g.render(s)
    p.stdin.write(im.convert("RGB").tobytes())
p.stdin.close()
assert p.wait()==0
elapsed=time.monotonic()-t
print(json.dumps({"frames":f,"elapsed_seconds":elapsed,"fps":f/elapsed,"renderer":g.g.info["GL_RENDERER"]}))
g.close()
