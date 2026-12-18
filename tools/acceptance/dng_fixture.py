"""生成最小的无压缩 Bayer DNG，供 LibRaw 真解码与原件保护回归。"""
import struct


def make_dng(path, width=192, height=128):
    header = bytearray(b"II*\0\x08\0\0\0")
    payload = bytearray()
    entries = {}
    def tag(key, kind, *values):
        fmt = {1:"B",2:"B",3:"H",4:"I",5:"I",10:"i"}[kind]
        count = len(values)//2 if kind in (5,10) else len(values)
        data = struct.pack("<"+str(len(values))+fmt,*values)
        entries[key] = (kind,count,data)
    tag(254,4,0)
    tag(256,4,width)
    tag(257,4,height)
    tag(258,3,16)
    tag(259,3,1)
    tag(262,3,32803)
    tag(271,2,*b"PixelFlow\0")
    tag(272,2,*b"Fixture\0")
    tag(273,4,0)
    tag(274,3,1)
    tag(277,3,1)
    tag(278,4,height)
    tag(279,4,width*height*2)
    tag(284,3,1)
    tag(33421,3,2,2)
    tag(33422,1,0,1,1,2)
    tag(50706,1,1,4,0,0)
    tag(50707,1,1,1,0,0)
    tag(50708,2,*b"PixelFlow QA Fixture\0")
    tag(50710,1,0,1,2)
    tag(50711,3,1)
    tag(50714,4,0)
    tag(50717,4,4095)
    tag(50721,10,1,1,0,1,0,1,0,1,1,1,0,1,0,1,0,1,1,1)
    tag(50728,5,1,1,1,1,1,1)
    tag(50778,3,21)
    size = 8+2+12*len(entries)+4
    tag(273,4,size+sum(len(raw)+len(raw)%2 for _,_,raw in entries.values() if len(raw)>4))
    header.extend(struct.pack("<H",len(entries)))
    for key,(kind,count,data) in sorted(entries.items()):
        header.extend(struct.pack("<HHI",key,kind,count))
        if len(data)<=4:
            header.extend(data.ljust(4,b"\0"))
        else:
            header.extend(struct.pack("<I",size+len(payload)))
            payload.extend(data)
            if len(data)%2:
                payload.append(0)
    header.extend(b"\0"*4)
    for y in range(height):
        for x in range(width):
            value = (120+x*3500//width if not (y%2 or x%2) else
                     256+y*2910//height if y%2 and x%2 else 640+(x+y)*950//(width+height))
            payload.extend(struct.pack("<H",value))
    path.write_bytes(header+payload)
    return path
